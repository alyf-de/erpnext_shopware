"""Imports the open shop orders as Shopware Orders and keeps their shop states current.

With Transfer Order Status Automatically, the same run writes the states the orders reached in
ERPNext to the shop. There is no cursor: "open and not yet known" is the whole rule, so a missed
run heals itself.
"""

from datetime import datetime
from zoneinfo import ZoneInfo

import frappe
from frappe import _
from frappe.utils import (
	convert_utc_to_system_timezone,
	create_batch,
	flt,
	get_datetime,
	get_system_timezone,
)

from erpnext_shopware.shopware import client, payment, sales_order

FINAL_STATUSES = ("Completed", "Rejected", "Cancelled in Shop")
ORDER_TARGETS = {"Confirmed": "in_progress", "Completed": "completed", "Rejected": "cancelled"}
# (shop state, state called for): the transitions, as the shop's state machines allow them
ORDER_PATHS = {
	("open", "in_progress"): ["process"],
	("open", "completed"): ["process", "complete"],
	("in_progress", "completed"): ["complete"],
	("open", "cancelled"): ["cancel"],
	("in_progress", "cancelled"): ["cancel"],
}
DELIVERY_PATHS = {
	("open", "shipped_partially"): ["ship_partially"],
	("open", "shipped"): ["ship"],
	("shipped_partially", "shipped"): ["ship"],
	("open", "cancelled"): ["cancel"],
}
REACHED = {
	"process": "in_progress",
	"complete": "completed",
	"cancel": "cancelled",
	"ship_partially": "shipped_partially",
	"ship": "shipped",
}
# never the sales channel association: it carries the channel's access key
CRITERIA = {
	"associations": {
		"lineItems": {"sort": [{"field": "position", "order": "ASC"}]},
		"deliveries": {
			"associations": {
				"shippingMethod": {},
				"shippingOrderAddress": {"associations": {"country": {}}},
				"stateMachineState": {},
			}
		},
		"transactions": {"associations": {"paymentMethod": {}, "stateMachineState": {}}},
		"billingAddress": {"associations": {"country": {}}},
		"orderCustomer": {"associations": {"salutation": {}, "customer": {}}},
		"currency": {},
		"language": {"associations": {"locale": {}}},
		"stateMachineState": {},
	}
}
# what the refresh follows, see `_shop_states`; everything else stays as imported
REFRESH_CRITERIA = {
	"associations": {
		"deliveries": {"associations": {"stateMachineState": {}}},
		"transactions": {"associations": {"paymentMethod": {}, "stateMachineState": {}}},
		"stateMachineState": {},
	},
	"includes": {
		"order": [
			"id",
			"stateMachineState",
			"deliveries",
			"transactions",
			"primaryOrderDeliveryId",
			"primaryOrderTransactionId",
		],
		"order_delivery": ["id", "stateMachineState"],
		"order_transaction": ["id", "paymentMethod", "stateMachineState", "customFields", "amount"],
		"payment_method": ["technicalName", "name"],
		"state_machine_state": ["technicalName", "name"],
	},
}
CHUNK = 200
# enough to tell which open orders are worth reading in full
LIGHT_CRITERIA = {
	"associations": {
		"primaryOrderTransaction": {"associations": {"paymentMethod": {}, "stateMachineState": {}}}
	},
	"includes": {
		"order": ["id", "primaryOrderTransaction"],
		"order_transaction": ["paymentMethod", "stateMachineState"],
		"payment_method": ["technicalName"],
		"state_machine_state": ["technicalName"],
	},
}


def scheduled_sync():
	settings = frappe.get_single("Shopware Settings")
	if not (settings.enabled and settings.import_orders_from and settings.site_name == frappe.local.site):
		return
	try:
		sync_orders()
	except Exception:
		# a failed cron job leaves no Error Log; what the run did until then is kept
		frappe.log_error("Shopware: order import failed")


@client.log_as("Order")
def sync_orders():
	"""Import the open orders not yet known, refresh the unfinished ones and write their states back.

	One order that fails goes to the Error Log and is tried again on the next run.
	"""
	settings = client.get_settings()
	paid_in_shop = {row.payment_method: row.paid_in_shop for row in settings.payment_methods}
	since = get_datetime(settings.import_orders_from).replace(tzinfo=ZoneInfo(get_system_timezone()))
	# lists every order still open in the shop on each run, an abandoned provider checkout forever
	open_orders = client.search(
		"order",
		{
			"filter": [
				{"type": "equals", "field": "salesChannelId", "value": settings.sales_channel_id},
				{"type": "equals", "field": "stateMachineState.technicalName", "value": "open"},
				{"type": "range", "field": "orderDateTime", "parameters": {"gte": since.isoformat()}},
			],
			**LIGHT_CRITERIA,
		},
	)
	known = {
		record.shopware_id: record
		for record in frappe.get_all(
			"Shopware Order",
			{"shopware_id": ("in", [order["id"] for order in open_orders])},
			["shopware_id", "name", "status"],
		)
	}
	new_ids = []
	for order in open_orders:
		record = known.get(order["id"])
		if record:
			if record.status == "Cancelled in Shop":
				_isolated(record.name, _reopen, record.name)
		elif not _waits_for_payment(order["primaryOrderTransaction"], paid_in_shop):
			new_ids.append(order["id"])

	unfinished = dict(
		frappe.get_all(
			"Shopware Order",
			{"status": ("not in", FINAL_STATUSES)},
			["shopware_id", "name"],
			as_list=True,
		)
	)
	# finished here, not yet in the shop. A rejected order also without the transfer: cancelling it
	# in the shop by hand changes the stock there
	lagging = ("Completed", "Rejected") if settings.push_order_status else ("Rejected",)
	unfinished |= dict(
		frappe.get_all(
			"Shopware Order",
			{"status": ("in", lagging), "order_state": ("in", ("open", "in_progress"))},
			["shopware_id", "name"],
			as_list=True,
		)
	)
	for ids in create_batch(new_ids, CHUNK):
		for order in client.search("order", {**CRITERIA, "ids": ids}):
			_isolated(order["orderNumber"], _import, order, paid_in_shop, delivered=order)

	# all chunks first: an order counts as vanished only when the shop answered for every chunk
	refreshed = []
	for ids in create_batch(list(unfinished), CHUNK):
		refreshed += client.search("order", {**REFRESH_CRITERIA, "ids": ids})
	for order in refreshed:
		name = unfinished[order["id"]]
		refreshed_now = _isolated(name, _refresh, name, order, paid_in_shop, delivered=order)
		# only from states just read: a stale one could call for a transition that is wrong by now
		if refreshed_now and settings.push_order_status:
			_isolated(name, _write_back, name, delivered=order)

	answered = {order["id"] for order in refreshed}
	for shopware_id, name in unfinished.items():
		if shopware_id not in answered:
			_isolated(name, _mark_vanished, name)


def _isolated(order_number: str, method, *args, delivered: dict | None = None) -> bool:
	"""Run one order's change; if it fails, log it with the `delivered` order and leave the others alone."""
	frappe.db.savepoint("shopware_order")
	try:
		method(*args)
		return True
	except Exception as e:
		frappe.db.rollback(save_point="shopware_order")
		frappe.log_error(
			f"Shopware: order {order_number} failed",
			reference_doctype="Shopware Order",
			reference_name=order_number,
		)
		# the link is validated on insert: one to a missing record would drop the row
		existing = frappe.db.exists("Shopware Order", order_number)
		client.log(
			"Failed",
			output=client.readable(delivered),
			error=f"Order {order_number} failed: {e!r}",
			reference_doctype=existing and "Shopware Order",
			reference_docname=existing,
		)
		return False


def _waits_for_payment(transaction: dict | None, paid_in_shop: dict[str, int]) -> bool:
	"""A provider payment that has not gone through: an abandoned checkout leaves an open order."""
	if not transaction:
		# read it in full, so that it fails alone and shows in the Error Log
		return False
	payment_method = transaction["paymentMethod"]["technicalName"]
	payment_state = transaction["stateMachineState"]["technicalName"]
	return bool(paid_in_shop.get(payment_method)) and payment_state not in sales_order.PAID_STATES


def _reopen(name: str):
	"""The shop lists a cancelled order as open again."""
	doc = frappe.get_doc("Shopware Order", name)
	doc.status = "New"
	doc.save(ignore_permissions=True)
	doc.add_comment("Info", _("The order is open in the shop again."))


def _mark_vanished(name: str):
	error = _("The order no longer exists in the shop.")
	doc = frappe.get_doc("Shopware Order", name)
	if doc.sync_error != error:
		doc.sync_error = error
		doc.save(ignore_permissions=True)


def _import(order: dict, paid_in_shop: dict[str, int]):
	values = parse(order)
	# cancelled or switched to an unpaid provider payment since the light search
	if values["order_state"] != "open" or _waits_for_payment(
		_by_id(order["transactions"], order["primaryOrderTransactionId"]), paid_in_shop
	):
		return
	if values["payment_state"] == "paid":
		values["paid_on"] = _paid_on(values["transaction_id"])
	doc = frappe.get_doc(
		{
			"doctype": "Shopware Order",
			**values,
			"sync_error": _payment_error(values["payment_method"], paid_in_shop),
			"raw_order": frappe.as_json(order),
		}
	)
	sales_order.prefill(doc)
	doc.insert(ignore_permissions=True)


def _refresh(name: str, order: dict, paid_in_shop: dict[str, int]):
	"""Follow the shop's states. The raw order stays the one imported, like the other fields."""
	doc = frappe.get_doc("Shopware Order", name)
	values = _shop_states(order)
	values["sync_error"] = _payment_error(values["payment_method"], paid_in_shop)
	if values["payment_state"] != "paid":
		values["paid_on"] = None
	elif (doc.payment_state, doc.transaction_id) != ("paid", values["transaction_id"]):
		values["paid_on"] = _paid_on(values["transaction_id"])
	changed = {field for field, value in values.items() if doc.get(field) != value}
	if not changed:
		return

	comments = []
	if "payment_method" in changed:
		comments.append(
			_("The payment method was changed in the shop from {0} to {1}.").format(
				doc.payment_method_name, values["payment_method_name"]
			)
		)
	if "order_state" in changed and values["order_state"] == "cancelled":
		comments.append(_("The order was cancelled in the shop."))
		if doc.status == "New":
			doc.status = "Cancelled in Shop"
	if "order_state" in changed and "cancelled" in (doc.order_state, values["order_state"]):
		_forget_stock_sent(doc)

	doc.update(values)
	doc.save(ignore_permissions=True)
	so = sales_order.current_sales_order(doc.name)
	for comment in comments:
		doc.add_comment("Info", comment)
		if so:
			frappe.get_doc("Sales Order", so.name).add_comment("Info", comment)
	# collected after the order was confirmed: a later switch to a provider, a later capture
	if "payment_state" in changed and values["payment_state"] == "paid":
		payment.record_payment(doc.name)


def transitions(
	status: str, order_state: str, delivery_state: str, per_delivered: float
) -> list[tuple[str, str]]:
	"""The (entity, transition) steps that bring the shop order to what its Shopware Order says.

	`process` first, then the delivery, the transition that closes the order last.
	"""
	# closed in the shop: whatever is missing there stays manual
	if order_state in ("cancelled", "completed"):
		return []
	if status == "Rejected":
		delivery_target = "cancelled"
	elif per_delivered >= 100:
		delivery_target = "shipped"
	elif per_delivered > 0:
		delivery_target = "shipped_partially"
	else:
		delivery_target = None
	order_steps = ORDER_PATHS.get((order_state, ORDER_TARGETS.get(status)), [])
	delivery_steps = DELIVERY_PATHS.get((delivery_state, delivery_target), [])
	return (
		[("order", step) for step in order_steps if step == "process"]
		+ [("order_delivery", step) for step in delivery_steps]
		+ [("order", step) for step in order_steps if step != "process"]
	)


def _write_back(name: str):
	"""Send the transitions the status calls for; a refused one stops the rest until the next run."""
	doc = frappe.get_doc("Shopware Order", name)
	so = sales_order.current_sales_order(name)
	steps = transitions(doc.status, doc.order_state, doc.delivery_state, so.per_delivered if so else 0)
	values = {"status_error": None}
	with client.log_as("Order", "Shopware Order", name):
		for entity, transition in steps:
			if entity == "order":
				row_id, field = doc.shopware_id, "order_state"
			else:
				row_id, field = doc.delivery_id, "delivery_state"
			try:
				client.post(f"_action/{entity}/{row_id}/state/{transition}")
			except client.ShopwareError as e:
				values["status_error"] = str(e)
				# a refusal the shop keeps giving is logged once, not on every run
				if values["status_error"] != doc.status_error:
					frappe.log_error(
						f"Shopware: status transfer of order {name} failed",
						reference_doctype="Shopware Order",
						reference_name=name,
					)
				break
			values[field] = REACHED[transition]

	if values.get("order_state") == "cancelled":
		_forget_stock_sent(doc)
	changed = {field: value for field, value in values.items() if doc.get(field) != value}
	if changed:
		doc.db_set(changed)


def _forget_stock_sent(doc):
	"""The shop changes the stock itself when it cancels or reopens an order: send the numbers again."""
	for item_code in {row.item_code for row in doc.items if row.item_code}:
		frappe.db.set_value("Item", item_code, "custom_shop_stock_sent", None, update_modified=False)


def _payment_error(payment_method: str, paid_in_shop: dict[str, int]) -> str | None:
	if payment_method not in paid_in_shop:
		return _("Payment method {0} is missing from the Shopware Settings.").format(payment_method)


def parse(order: dict) -> dict:
	"""The Shopware Order fields of one shop order, read with `CRITERIA`."""
	customer = order["orderCustomer"]
	delivery = _by_id(order["deliveries"], order["primaryOrderDeliveryId"])
	salutation = (customer["salutation"] or {}).get("salutationKey")
	return {
		"order_number": order["orderNumber"],
		"shopware_id": order["id"],
		"order_date": _system_time(order["orderDateTime"]),
		"language": order["language"]["locale"]["code"],
		"currency": order["currency"]["isoCode"],
		"tax_status": order["taxStatus"],
		"net_total": order["amountNet"],
		"total_taxes": _tax(order["price"]),
		"grand_total": order["amountTotal"],
		"shipping_cost": order["shippingTotal"],
		"shipping_tax": _tax(delivery["shippingCosts"]),
		"customer_comment": order["customerComment"],
		"shop_customer_id": customer["customerId"],
		"customer_number": customer["customerNumber"],
		# the customer record is gone once the shop deletes the customer
		"is_guest": int(bool((customer["customer"] or {}).get("guest"))),
		"email": customer["email"],
		"company_name": customer["company"],
		"salutation": None if salutation == "not_specified" else salutation,
		"first_name": customer["firstName"],
		"last_name": customer["lastName"],
		"vat_ids": ", ".join(customer["vatIds"] or []),
		**_address("billing", order["billingAddress"]),
		**_address("shipping", delivery["shippingOrderAddress"]),
		"shipping_method": delivery["shippingMethod"]["technicalName"],
		"shipping_method_name": delivery["shippingMethod"]["name"],
		**_shop_states(order),
		# nested lines are part of their parent line's total
		"items": [_item(line) for line in order["lineItems"] if not line["parentId"]],
	}


def _shop_states(order: dict) -> dict:
	"""What the refresh follows, from an order read with `CRITERIA` or `REFRESH_CRITERIA`."""
	delivery = _by_id(order["deliveries"], order["primaryOrderDeliveryId"])
	# not the first transaction: switching the payment method cancels it and adds a new one
	transaction = _by_id(order["transactions"], order["primaryOrderTransactionId"])
	return {
		"order_state": order["stateMachineState"]["technicalName"],
		"delivery_state": delivery["stateMachineState"]["technicalName"],
		"delivery_id": delivery["id"],
		"payment_method": transaction["paymentMethod"]["technicalName"],
		"payment_method_name": transaction["paymentMethod"]["name"],
		"payment_state": transaction["stateMachineState"]["technicalName"],
		"payment_state_name": transaction["stateMachineState"]["name"],
		"payment_reference": _reference(transaction),
		"payment_amount": transaction["amount"]["totalPrice"],
		"transaction_id": transaction["id"],
	}


def _paid_on(transaction_id: str) -> datetime | None:
	"""The time of the transaction's last transition to "paid": the shop keeps it in the state history only."""
	history = client.post(
		"search/state-machine-history",
		{
			"filter": [
				{"type": "equals", "field": "entityName", "value": "order_transaction"},
				{"type": "equals", "field": "referencedId", "value": transaction_id},
				{"type": "equals", "field": "toStateMachineState.technicalName", "value": "paid"},
			],
			"sort": [{"field": "createdAt", "order": "DESC"}],
			"limit": 1,
			"includes": {"state_machine_history": ["createdAt"]},
		},
	)["data"]
	return _system_time(history[0]["createdAt"]) if history else None


def _system_time(shop_time: str) -> datetime:
	return convert_utc_to_system_timezone(datetime.fromisoformat(shop_time)).replace(tzinfo=None)


def _tax(price: dict) -> float:
	return flt(sum(tax["tax"] for tax in price["calculatedTaxes"]), 2)


def _by_id(rows: list[dict], row_id: str) -> dict:
	return next(row for row in rows if row["id"] == row_id)


def _address(prefix: str, address: dict) -> dict:
	return {
		f"{prefix}_company": address["company"],
		f"{prefix}_department": address["department"],
		f"{prefix}_name": f"{address['firstName']} {address['lastName']}",
		f"{prefix}_street": address["street"],
		f"{prefix}_additional_line_1": address["additionalAddressLine1"],
		f"{prefix}_additional_line_2": address["additionalAddressLine2"],
		f"{prefix}_postal_code": address["zipcode"],
		f"{prefix}_city": address["city"],
		f"{prefix}_country": address["country"]["iso"],
		f"{prefix}_phone": address["phoneNumber"],
	}


def _item(line: dict) -> dict:
	taxes = line["price"]["calculatedTaxes"]
	return {
		"type": line["type"] if line["type"] in ("product", "promotion") else "other",
		"product_number": (line["payload"] or {}).get("productNumber"),
		"product_id": line["productId"],
		"label": line["label"],
		"quantity": line["quantity"],
		"unit_price": line["unitPrice"],
		"amount": line["totalPrice"],
		# the order's rate, not the product's: a tax plugin may charge the destination country's
		"tax_rate": max((tax["taxRate"] for tax in taxes), default=0),
		"tax_amount": _tax(line["price"]),
	}


def _reference(transaction: dict) -> str | None:
	"""PayPal's capture ID, else its order ID, else Stripe's payment intent ID.

	From the custom fields of Shopware's PayPal plugin and of the Stripe app.
	"""
	custom_fields = transaction["customFields"] or {}
	# its shape is known from a third party only
	stripe = custom_fields.get("stripe_payment_context")
	stripe_payment = stripe.get("payment") if isinstance(stripe, dict) else None
	intent_id = stripe_payment.get("payment_intent_id") if isinstance(stripe_payment, dict) else None
	return (
		custom_fields.get("swag_paypal_resource_id")
		or custom_fields.get("swag_paypal_order_id")
		or (intent_id if isinstance(intent_id, str) else None)
	)
