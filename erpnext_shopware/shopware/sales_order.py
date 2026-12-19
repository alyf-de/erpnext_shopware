"""Turns a Shopware Order into a draft Sales Order, compares the two and follows the Sales Order's status.

Never calls the shop.
"""

from contextlib import contextmanager

import erpnext
import frappe
from babel import Locale
from erpnext.accounts.party import get_payment_terms_template
from frappe import _
from frappe.utils import cstr, flt, fmt_money, getdate, today

from erpnext_shopware.shopware.product import shop_prices

# a Sales Order exists; Shopware Order keeps no Link to it, so a draft deletes from its form alone
LINKED_STATUSES = ("Sales Order Created", "Confirmed", "Completed")
MAPPING_FIELDS = ("customer", "billing_address", "shipping_address")
PAID_STATES = ("paid", "authorized")
# what makes two addresses the same, with the fields the `shopware_address_fields` hooks add
ADDRESS_LINES = ("address_line1", "address_line2", "pincode", "city", "country")


def prefill(order):
	"""Items from the products, the Customer from the shop customer's last earlier order."""
	for row in order.items:
		row.item_code = _find_item(row) or row.item_code
	# a guest gets a new shop customer ID with every order, so a guest order never matches
	if not order.shop_customer_id:
		return
	customer = frappe.db.get_value(
		"Shopware Order",
		{
			"shop_customer_id": order.shop_customer_id,
			"customer": ("is", "set"),
			"order_date": ("<", order.order_date),
		},
		"customer",
		order_by="order_date desc",
	)
	if customer and not frappe.db.get_value("Customer", customer, "disabled"):
		order.customer = customer


def _find_item(row) -> str | None:
	"""The Item of the line's product, else the shop Item with its product number.

	A line imported before the product ID was stored has the number only.
	"""
	if row.product_id:
		item = frappe.db.get_value("Item", {"custom_shopware_id": row.product_id, "disabled": 0})
		if item:
			return item
	if not row.product_number:
		return None
	return frappe.db.get_value(
		"Item", {"custom_shop_product_number": row.product_number, "custom_is_shop_item": 1, "disabled": 0}
	)


def matching_address(order, prefix: str) -> str | None:
	if not order.customer:
		return None
	added = added_address_fields(order, prefix)
	lines = (*ADDRESS_LINES, *added)
	wanted = _address_key({**shop_address(order, prefix), **added}, lines)
	addresses = frappe.get_all(
		"Address",
		filters=[
			["Dynamic Link", "link_doctype", "=", "Customer"],
			["Dynamic Link", "link_name", "=", order.customer],
			["Address", "disabled", "=", 0],
		],
		fields=["name", *lines],
		order_by="creation",
	)
	return next((address.name for address in addresses if _address_key(address, lines) == wanted), None)


def added_address_fields(order, prefix: str) -> dict:
	"""The further Address fields the functions of the `shopware_address_fields` hook return.

	Each gets `order` and `prefix`, "billing" or "shipping", by keyword. The fields are set on a new
	Address, take part in finding an existing one and are compared.
	"""
	fields = {}
	for method in frappe.get_hooks("shopware_address_fields"):
		fields.update(frappe.get_attr(method)(order=order, prefix=prefix))
	return fields


def shop_address(order, prefix: str) -> dict:
	def get(field):
		return order.get(f"{prefix}_{field}")

	def joined(separator, *fields):
		return separator.join(get(field) for field in fields if get(field))

	return {
		"address_title": get("company") or get("name"),
		"address_line1": get("street"),
		"address_line2": joined(", ", "additional_line_1", "additional_line_2"),
		"pincode": get("postal_code"),
		"city": get("city"),
		"country": frappe.db.get_value("Country", {"code": cstr(get("country")).lower()}),
		"phone": get("phone"),
	}


def _address_key(address: dict, lines: tuple) -> tuple:
	return tuple(_normal(address.get(field)) for field in lines)


def _normal(value) -> str:
	return " ".join(cstr(value).split()).casefold()


def build_sales_order(order):
	"""The draft Sales Order for the order's current mapping, not saved. Inserts the missing Addresses."""
	settings = frappe.get_single("Shopware Settings")
	billing = order.billing_address or _address(order, "billing", "Billing")
	# the same lines in both: one new Address, or the one `_address` just found or inserted
	shipping = order.shipping_address or _address(order, "shipping", "Shipping")

	so = frappe.new_doc("Sales Order")
	so.update(
		{
			"company": erpnext.get_default_company(),
			"customer": order.customer,
			"customer_address": billing,
			"shipping_address_name": shipping,
			"transaction_date": today(),
			"delivery_date": today(),
			"po_no": order.order_number,
			"po_date": getdate(order.order_date),
			"language": order.language.split("-")[0],
			"currency": order.currency,
			"selling_price_list": settings.price_list,
			"payment_terms_template": _payment_method(order, settings).get("payment_terms_template"),
			"ignore_pricing_rule": 1,
			"custom_shopware_order": order.name,
		}
	)
	lines = [row for row in order.items if row.type != "promotion" and row.item_code]
	prices = shop_prices(settings.price_list, [row.item_code for row in lines])
	for row in lines:
		# the unit of the price, as the product sync sends it; none or several are a refusal reason,
		# the preview takes ERPNext's default
		units = list(prices.get(row.item_code, {}))
		so.append(
			"items",
			{
				"item_code": row.item_code,
				"qty": row.quantity,
				"uom": units[0] if len(units) == 1 else None,
				"delivery_date": today(),
			},
		)
	if order.shipping_cost and settings.shipping_item:
		so.append("items", {"item_code": settings.shipping_item, "qty": 1, "delivery_date": today()})
	# brings the taxes ERPNext's Tax Rules pick for this customer and address
	so.set_missing_values()

	_set_prices(so, order, lines, gross=False)
	# a 0 % row can still tax through an Item Tax Template: only the computed tax tells
	if order.tax_status == "gross" and so.total_taxes_and_charges:
		_set_prices(so, order, lines, gross=True)
	return so


def _set_prices(so, order, lines, gross: bool):
	for tax in so.taxes:
		tax.included_in_print_rate = int(gross)
	amounts = [_shop_amount(order, row.amount, row.tax_amount, gross) for row in lines]
	if len(so.items) > len(lines):
		amounts.append(_shop_amount(order, order.shipping_cost, order.shipping_tax, gross))
	for item, amount in zip(so.items, amounts, strict=True):
		# the list price stays: ERPNext keeps the difference as margin or discount on it, and the
		# form, which re-reads the list price when a quantity changes, then keeps the shop's price
		item.rate = amount / item.qty
		# without a rate ERPNext takes the list price
		item.discount_percentage = 0 if item.rate else 100

	so.apply_discount_on = "Grand Total" if gross else "Net Total"
	so.discount_amount = -_promotions(order, gross)
	so.calculate_taxes_and_totals()


def _address(order, prefix: str, address_type: str) -> str:
	return matching_address(order, prefix) or (
		frappe.get_doc(
			{
				"doctype": "Address",
				**shop_address(order, prefix),
				**added_address_fields(order, prefix),
				"address_type": address_type,
				"email_id": order.email,
				"links": [{"link_doctype": "Customer", "link_name": order.customer}],
			}
		)
		.insert()
		.name
	)


def _shop_amount(order, amount: float, tax: float, gross: bool) -> float:
	"""A shop amount in the basis the Sales Order carries: gross or net."""
	shop_gross = order.tax_status == "gross"
	if gross == shop_gross:
		return flt(amount)
	return flt(amount) - flt(tax) if shop_gross else flt(amount) + flt(tax)


def _promotions(order, gross: bool) -> float:
	return sum(
		_shop_amount(order, row.amount, row.tax_amount, gross)
		for row in order.items
		if row.type == "promotion"
	)


def _payment_method(order, settings) -> dict:
	return next(
		(row.as_dict() for row in settings.payment_methods if row.payment_method == order.payment_method), {}
	)


@contextmanager
def _preview(order):
	"""The Sales Order as creation would build it; the Addresses it inserts are rolled back afterwards."""
	frappe.db.savepoint("shopware_preview")
	# the rollback cannot take back what an insert has queued for the global search
	previous = frappe.local.conf.get("disable_global_search")
	frappe.local.conf.disable_global_search = True
	try:
		yield build_sales_order(order)
	finally:
		frappe.local.conf.disable_global_search = previous
		frappe.db.rollback(save_point="shopware_preview")


def refusal_reasons(order) -> list[str]:
	settings = frappe.get_single("Shopware Settings")
	method = _payment_method(order, settings)
	reasons = []
	if order.status != "New":
		reasons.append(_("The status is {0}.").format(_(order.status)))
	if not order.customer:
		reasons.append(_("No Customer is set."))
	reasons += [
		_("Row {0} in Assign Items: no Item is set.").format(row.idx)
		for row in order.items
		if row.type != "promotion" and not row.item_code
	]
	lines = [row for row in order.items if row.type != "promotion" and row.item_code]
	prices = shop_prices(settings.price_list, [row.item_code for row in lines])
	reasons += [
		_("Row {0} in Assign Items: Item {1} needs exactly one price valid today in price list {2}.").format(
			row.idx, row.item_code, settings.price_list
		)
		for row in lines
		if len(prices.get(row.item_code, {})) != 1
	]
	if order.order_state == "cancelled":
		reasons.append(_("The order is cancelled in the shop."))
	if not method:
		reasons.append(
			_("Payment method {0} is missing from the Shopware Settings.").format(order.payment_method)
		)
	elif method.paid_in_shop and order.payment_state not in PAID_STATES:
		reasons.append(_("The payment is {0}, not paid or authorized.").format(order.payment_state_name))
	if order.shipping_cost and not settings.shipping_item:
		reasons.append(_("The order has shipping costs, but the Shopware Settings have no Shipping Item."))
	return reasons


def compare(order, so=None) -> list[dict]:
	"""Shop and Sales Order side by side, as rows grouped in blocks; money in the Sales Order's basis.

	Without a Sales Order, before a Customer is set, the shop side alone in the shop's basis.
	Each function of the `shopware_order_comparison` hook then gets `rows`, `order` and `sales_order`
	by keyword and may change, drop or add rows in place. A row is a dict: `key` names it, e.g.
	"billing_address_title" or "line_1", then `block`, `label`, `shop`, `erpnext` and `differs`.
	"""
	shop_only = so is None
	# an empty one reads every Sales Order value as blank
	so = so or frappe.new_doc("Sales Order")
	gross = order.tax_status == "gross" if shop_only else _gross(so)
	settings = frappe.get_single("Shopware Settings")
	rows = []

	def add(key, block, label, shop, erpnext, differs=None):
		if differs is None:
			differs = _normal(shop) != _normal(erpnext)
		rows.append(
			{
				"key": key,
				"block": block,
				"label": label,
				"shop": cstr(shop),
				"erpnext": cstr(erpnext),
				"differs": differs,
			}
		)

	def add_money(key, block, label, shop, erpnext):
		differs = flt(shop, 2) != flt(erpnext, 2)
		add(key, block, label, _money(shop, order.currency), _money(erpnext, so.currency), differs)

	block = _("Customer")
	add(
		"customer_name",
		block,
		_("Name"),
		order.company_name or f"{order.first_name} {order.last_name}",
		so.customer_name,
	)
	add("email", block, _("E-Mail"), order.email, so.contact_email)
	add(
		"tax_id",
		block,
		_("VAT ID"),
		order.vat_ids,
		so.customer and frappe.db.get_value("Customer", so.customer, "tax_id"),
	)
	territories = Locale.parse(frappe.local.lang, sep="-").territories
	address_meta = frappe.get_meta("Address")

	for block, prefix, name in (
		(_("Billing Address"), "billing", so.customer_address),
		(_("Shipping Address"), "shipping", so.shipping_address_name),
	):
		shop = shop_address(order, prefix)
		added = added_address_fields(order, prefix)
		erpnext = (
			name
			and frappe.db.get_value("Address", name, ["address_title", *ADDRESS_LINES, *added], as_dict=True)
		) or frappe._dict()
		add(f"{prefix}_address_title", block, _("Recipient"), shop["address_title"], erpnext.address_title)
		for field, value in added.items():
			add(
				f"{prefix}_{field}",
				block,
				address_meta.get_translated_label(field),
				value,
				erpnext.get(field),
			)
		add(f"{prefix}_address_line1", block, _("Street"), shop["address_line1"], erpnext.address_line1)
		add(
			f"{prefix}_address_line2",
			block,
			_("Additional Lines"),
			shop["address_line2"],
			erpnext.address_line2,
		)
		add(
			f"{prefix}_pincode_city",
			block,
			_("Postal Code and City"),
			f"{shop['pincode']} {shop['city']}",
			f"{cstr(erpnext.pincode)} {cstr(erpnext.city)}",
		)
		shop_country = cstr(order.get(f"{prefix}_country")).upper()
		country = cstr(erpnext.country and frappe.db.get_value("Country", erpnext.country, "code")).upper()
		add(
			f"{prefix}_country",
			block,
			_("Country"),
			territories.get(shop_country, shop_country),
			territories.get(country, country),
			differs=shop_country != country,
		)

	shipping_rows = [item for item in so.items if item.item_code == settings.shipping_item]
	for number, (row, item) in enumerate(_pair_lines(order, so, shipping_rows), 1):
		shop = erpnext = None
		if row:
			total = _shop_amount(order, row.amount, row.tax_amount, gross)
			shop = (row.item_code, flt(row.quantity), flt(total / row.quantity, 2), flt(total, 2))
		if item:
			erpnext = (item.item_code, flt(item.qty), flt(item.rate, 2), flt(item.amount, 2))
		add(
			f"line_{number}",
			_("Lines"),
			_("Line {0}").format(number),
			row and _line(f"{row.product_number or ''} · {row.label}", *shop[1:], order.currency),
			item and _line(f"{item.item_code} · {item.item_name}", *erpnext[1:], so.currency, item.uom),
			differs=shop != erpnext,
		)

	block = _("Totals")
	add_money(
		"shipping",
		block,
		_("Shipping"),
		_shop_amount(order, order.shipping_cost, order.shipping_tax, gross),
		sum(item.amount for item in shipping_rows),
	)
	add_money("discount", block, _("Discount"), -_promotions(order, gross), so.discount_amount)
	rows.append(_tax_template(order, so))
	rows += _totals(order, so)
	add(
		"payment_terms",
		block,
		_("Payment Terms"),
		f"{order.payment_method_name} ({order.payment_state_name})",
		so.payment_terms_template,
		differs=not shop_only and payment_terms_differ(order, so),
	)
	mode_of_payment = _payment_method(order, settings).get("mode_of_payment")
	if mode_of_payment and order.payment_amount:
		rows.append(_payment(order, so, mode_of_payment))
	for method in frappe.get_hooks("shopware_order_comparison"):
		frappe.get_attr(method)(rows=rows, order=order, sales_order=so)
	if shop_only:
		for row in rows:
			row.update(erpnext="", differs=False)
	return [row for row in rows if row["shop"] or row["erpnext"]]


def _gross(so) -> bool:
	return any(tax.included_in_print_rate for tax in so.taxes)


def _basis(so) -> str:
	if _gross(so):
		return _("Prices and amounts are gross, as on the Sales Order.")
	return _("Prices and amounts are net, as on the Sales Order.")


def _tax_template(order, so) -> dict:
	"""Not comparable, but it tells why tax and total differ."""
	return {
		"key": "tax_template",
		"block": _("Totals"),
		"label": _("Tax Template"),
		"shop": _(order.tax_status),
		"erpnext": cstr(so.taxes_and_charges),
		"differs": False,
	}


def _payment(order, so, mode_of_payment: str) -> dict:
	from erpnext_shopware.shopware import payment

	pe = frappe.db.get_value(
		"Payment Entry",
		{"custom_shopware_order": order.name},
		["name", "docstatus", "paid_amount"],
		as_dict=True,
		order_by="creation desc",
	)
	if pe and pe.docstatus == 2:
		erpnext, differs = _("{0}, cancelled").format(pe.name), True
	elif pe and pe.docstatus == 0:
		erpnext, differs = _("{0}, draft").format(pe.name), True
	elif pe:
		erpnext = f"{pe.name}: {_money(pe.paid_amount, order.currency)}"
		differs = flt(pe.paid_amount, 2) != flt(order.payment_amount, 2)
	elif so.customer and (account := payment.foreign_account(order, so, mode_of_payment)):
		erpnext = _("Not recorded: the payment is in {0}, the account {1} in {2}.").format(
			order.currency, account, payment._currency(account)
		)
		differs = True
	elif order.payment_state != "paid":
		erpnext, differs = _("Is recorded once the shop reports the payment as paid."), False
	elif so.docstatus != 1:
		erpnext, differs = _("Is recorded when the Sales Order is submitted."), False
	else:
		erpnext, differs = _("Not recorded."), True
	return {
		"key": "payment",
		"block": _("Totals"),
		"label": _("Payment"),
		"shop": f"{_money(order.payment_amount, order.currency)} ({order.payment_state_name})",
		"erpnext": erpnext,
		"differs": differs,
	}


def _differing_totals(order, so) -> list[dict]:
	return [row for row in _totals(order, so) if row["differs"]]


def _totals(order, so) -> list[dict]:
	return [
		{
			"key": key,
			"block": _("Totals"),
			"label": label,
			"shop": _money(shop, order.currency),
			"erpnext": _money(erpnext, so.currency),
			"differs": flt(shop, 2) != flt(erpnext, 2),
		}
		for key, label, shop, erpnext in (
			("tax", _("Tax"), order.total_taxes, so.total_taxes_and_charges),
			("grand_total", _("Grand Total"), order.grand_total, so.grand_total),
		)
	]


def _line(title: str, quantity: float, rate: float, amount: float, currency: str, unit: str = "") -> str:
	count = f"{quantity:g} {_(unit)}" if unit else f"{quantity:g}"
	return f"{title}\n{count} \N{MULTIPLICATION SIGN} {_money(rate, currency)} = {_money(amount, currency)}"


def _money(value, currency: str) -> str:
	return "" if value is None else fmt_money(value, currency=currency)


def _pair_lines(order, so, shipping_rows) -> list[tuple]:
	"""Shop lines with the Sales Order rows of the same Item, in order; the rest unpaired."""
	remaining = [item for item in so.items if item not in shipping_rows]
	pairs = []
	for row in order.items:
		if row.type == "promotion":
			continue
		item = next((item for item in remaining if row.item_code and item.item_code == row.item_code), None)
		if item:
			remaining.remove(item)
		pairs.append((row, item))
	return pairs + [(None, item) for item in remaining]


def payment_terms_differ(order, so) -> bool:
	"""The Sales Order's terms are not those of the payment method; empty there means the customer's."""
	method = _payment_method(order, frappe.get_single("Shopware Settings"))
	expected = method.get("payment_terms_template") or get_payment_terms_template(
		so.customer, "Customer", so.company
	)
	return not method or expected != so.payment_terms_template


def customer_suggestions(order) -> list[dict]:
	"""Customers whose Contact has exactly the order's e-mail address."""
	customers = frappe.get_all(
		"Contact",
		filters=[
			["Contact Email", "email_id", "=", order.email],
			["Dynamic Link", "link_doctype", "=", "Customer"],
		],
		pluck="links.link_name",
		distinct=True,
	)
	return frappe.get_all(
		"Customer", {"name": ("in", customers), "disabled": 0}, ["name", "customer_name"], order_by="name"
	)


@frappe.whitelist()
def get_comparison(name: str) -> dict:
	"""What the form shows: the comparison, the refusal reasons, suggestions and warnings."""
	order = frappe.get_doc("Shopware Order", name)
	order.check_permission("read")
	result = {"rows": [], "basis": "", "reasons": [], "suggestions": [], "warnings": [], "sales_order": None}
	if current := current_sales_order(name):
		so = frappe.get_doc("Sales Order", current.name)
		so.check_permission("read")
		result.update(
			rows=compare(order, so),
			basis=_basis(so),
			sales_order={"name": so.name, "status": _(so.status)},
		)
		if order.order_state == "cancelled":
			result["warnings"].append(_("The order was cancelled in the shop."))
		if payment_terms_differ(order, so):
			result["warnings"].append(
				_("The payment terms do not fit the payment method {0}.").format(order.payment_method_name)
			)
		return result

	if order.status == "New":
		result["reasons"] = refusal_reasons(order)
	if not order.customer:
		basis = (
			_("Prices and amounts are gross, as sent by the shop.")
			if order.tax_status == "gross"
			else _("Prices and amounts are net, as sent by the shop.")
		)
		result.update(rows=compare(order), basis=basis, suggestions=customer_suggestions(order))
		return result
	with _preview(order) as so:
		result.update(rows=compare(order, so), basis=_basis(so))
	return result


@frappe.whitelist()
def get_differences(sales_order: str) -> list[dict]:
	so = frappe.get_doc("Sales Order", sales_order)
	so.check_permission("read")
	order = frappe.get_doc("Shopware Order", so.custom_shopware_order)
	order.check_permission("read")
	return [row for row in compare(order, so) if row["differs"]]


@frappe.whitelist(methods=["POST"])
def create_sales_order(name: str, confirmed: bool = False) -> dict:
	"""Insert the draft Sales Order. A tax or total that differs from the shop's needs `confirmed`."""
	order = frappe.get_doc("Shopware Order", name, for_update=True)
	order.check_permission("write")
	if reasons := refusal_reasons(order):
		frappe.throw(reasons, title=_("No Sales Order created"), as_list=True)

	if not confirmed:
		with _preview(order) as so:
			if differences := _differing_totals(order, so):
				return {"differences": [_tax_template(order, so), *differences]}

	so = build_sales_order(order)
	so.insert()
	if differences := _differing_totals(order, so):
		order.add_comment(
			"Info",
			_("Sales Order {0} was created although it differs from the shop: {1}").format(
				so.name,
				"; ".join(
					_("{0} shop {1}, ERPNext {2}").format(row["label"], row["shop"], row["erpnext"])
					for row in differences
				),
			),
		)
	return {"sales_order": so.name}


@frappe.whitelist(methods=["POST"])
def reject(name: str, reason: str):
	order = frappe.get_doc("Shopware Order", name)
	order.check_permission("write")
	if order.status not in ("New", "Cancelled in Shop"):
		frappe.throw(_("An order with the status {0} cannot be rejected.").format(_(order.status)))
	if not reason.strip():
		frappe.throw(_("Give a reason for the rejection."))
	order.status = "Rejected"
	order.reject_reason = reason.strip()
	order.save(ignore_permissions=True)


@frappe.whitelist(methods=["POST"])
def create_customer(
	name: str,
	customer_name: str,
	customer_type: str,
	customer_group: str,
	tax_id: str | None = None,
	tax_category: str | None = None,
) -> str:
	"""A Customer with a Contact for the person who ordered, mapped to the order."""
	order = frappe.get_doc("Shopware Order", name)
	order.check_permission("write")
	if order.status != "New":
		frappe.throw(_("A Customer can only be created for a new order."))
	customer = frappe.get_doc(
		{
			"doctype": "Customer",
			"customer_name": customer_name,
			"customer_type": customer_type,
			"customer_group": customer_group,
			"tax_id": tax_id,
			"tax_category": tax_category,
		}
	).insert()
	frappe.get_doc(
		{
			"doctype": "Contact",
			"first_name": order.first_name,
			"last_name": order.last_name,
			"is_primary_contact": 1,
			"email_ids": [{"email_id": order.email, "is_primary": 1}],
			"phone_nos": [{"phone": order.billing_phone, "is_primary_phone": 1}]
			if order.billing_phone
			else [],
			"links": [{"link_doctype": "Customer", "link_name": customer.name}],
		}
	).insert()
	order.customer = customer.name
	order.save()
	return customer.name


def ignore_pricing_rules(doc, method=None):
	"""The shop's prices already carry its discounts."""
	if doc.custom_shopware_order:
		doc.ignore_pricing_rule = 1


def validate_single_sales_order(doc, method=None):
	# the Shopware Order's status would no longer follow this Sales Order
	before = doc.get_doc_before_save()
	if before and (before.custom_shopware_order or None) != (doc.custom_shopware_order or None):
		frappe.throw(_("The Shopware Order of a Sales Order cannot be changed."))
	if not doc.custom_shopware_order:
		return
	# the lock waits for a concurrent creation, and the locking read sees its status
	linked = (
		doc.is_new()
		and frappe.db.get_value("Shopware Order", doc.custom_shopware_order, "status", for_update=True)
		in LINKED_STATUSES
	)
	if linked or current_sales_order(doc.custom_shopware_order, other_than=doc.name):
		frappe.throw(_("Shopware Order {0} already has a Sales Order.").format(doc.custom_shopware_order))


def on_sales_order_change(doc, method=None):
	if doc.custom_shopware_order:
		sync_status(doc.custom_shopware_order, other_than=doc.name if doc.flags.in_delete else None)


def current_sales_order(name: str, other_than: str | None = None) -> dict | None:
	"""The order's Sales Order that is not cancelled; there is at most one."""
	return frappe.db.get_value(
		"Sales Order",
		{"custom_shopware_order": name, "docstatus": ("<", 2), "name": ("!=", other_than or "")},
		[
			"name",
			"docstatus",
			"status",
			"per_delivered",
			"customer",
			"customer_address",
			"shipping_address_name",
		],
		as_dict=True,
	)


def sync_status(name: str, other_than: str | None = None):
	so = current_sales_order(name, other_than)
	current = frappe.db.get_value(
		"Shopware Order", name, ["status", "order_state", *MAPPING_FIELDS], as_dict=True
	)
	values = {}
	if so:
		# the mapping follows corrections on the Sales Order, for a re-creation and the next pre-fill
		values = {
			"status": _status(so),
			"customer": so.customer,
			"billing_address": so.customer_address,
			"shipping_address": so.shipping_address_name,
		}
	elif current.status in LINKED_STATUSES:
		values["status"] = "Cancelled in Shop" if current.order_state == "cancelled" else "New"

	if any(current[field] != value for field, value in values.items()):
		frappe.db.set_value("Shopware Order", name, values)


def _status(so) -> str:
	if so.docstatus == 0:
		return "Sales Order Created"
	if so.status in ("Completed", "Closed") or so.per_delivered >= 100:
		return "Completed"
	return "Confirmed"
