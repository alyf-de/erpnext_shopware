import copy
import json
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

import frappe
from frappe.utils import convert_utc_to_system_timezone

from erpnext_shopware.shopware import client
from erpnext_shopware.shopware.order import parse, scheduled_sync, sync_orders
from erpnext_shopware.shopware.tests.test_shopware import FakeShop, ShopwareTestCase, _response

ORDERS = json.loads((Path(__file__).parent / "fixtures" / "shopware_orders.json").read_text())


def _order(key: str) -> dict:
	return copy.deepcopy(ORDERS[key])


def _local(*utc) -> datetime:
	return convert_utc_to_system_timezone(datetime(*utc, tzinfo=UTC)).replace(tzinfo=None)


# the shop's state machines, as far as the write-back uses them: (state, transition) -> new state
SHOP_TRANSITIONS = {
	"order": {
		("open", "process"): "in_progress",
		("open", "cancel"): "cancelled",
		("in_progress", "complete"): "completed",
		("in_progress", "cancel"): "cancelled",
	},
	"order_delivery": {
		("open", "ship"): "shipped",
		("open", "ship_partially"): "shipped_partially",
		("open", "cancel"): "cancelled",
		("shipped_partially", "ship"): "shipped",
		("shipped_partially", "cancel"): "cancelled",
		("shipped", "cancel"): "cancelled",
	},
}


class OrderShop(FakeShop):
	"""Adds the order search: filtered with the primary transaction only, or by ID.

	By ID with a field list it returns the states only, as the shop does. State transitions change
	the stored order; one the state machine does not allow, or one in `refused`, is refused.
	`paid_at` holds the time of a transaction's last transition to "paid", as the state history
	answers it.
	"""

	def __init__(self, *orders):
		super().__init__()
		self.orders = {order["id"]: order for order in orders}
		self.refused = set()
		self.paid_at = {}

	def put(self, order):
		self.orders[order["id"]] = order

	def __call__(self, method, url, json=None, headers=None):
		if "/api/_action/order" in url:
			return self._transition(method, url.split("/api/", 1)[1], json)
		if url.endswith("/api/search/state-machine-history"):
			self.calls.append((method, "search/state-machine-history", json))
			conditions = {c["field"]: c["value"] for c in json["filter"]}
			paid_at = self.paid_at.get(conditions["referencedId"])
			return _response(200, {"data": [{"createdAt": paid_at}] if paid_at else []})
		if not url.endswith("/api/search/order"):
			return super().__call__(method, url, json=json, headers=headers)
		self.calls.append((method, "search/order", json))
		if "ids" in json:
			found = [self.orders[i] for i in json["ids"] if i in self.orders]
			return _response(200, {"data": [_slim(o) for o in found] if "includes" in json else found})
		found = [o for o in self.orders.values() if all(_matches(o, c) for c in json["filter"])]
		response = _response(200, {"data": [_light(order) for order in found]})
		self.after_light_search()
		return response

	def after_light_search(self):
		pass

	def _transition(self, method, path, json):
		self.calls.append((method, path, json))
		_action, entity, row_id, _state, transition = path.split("/")
		rows = self.orders.values()
		if entity == "order_delivery":
			rows = [delivery for order in rows for delivery in order["deliveries"]]
		state = next(row for row in rows if row["id"] == row_id)["stateMachineState"]
		new_state = SHOP_TRANSITIONS[entity].get((state["technicalName"], transition))
		if not new_state or transition in self.refused:
			detail = f'Illegal transition "{transition}" from state "{state["technicalName"]}".'
			return _response(
				400, {"errors": [{"code": "SYSTEM__ILLEGAL_STATE_TRANSITION", "detail": detail}]}
			)
		state["technicalName"] = new_state
		return _response(200, {"data": {"technicalName": new_state}})

	def transitions(self) -> list[tuple[str, str]]:
		"""The transitions requested, as (entity, transition)."""
		return [
			(path.split("/")[1], path.split("/")[-1])
			for _method, path, _json in self.calls
			if path.startswith("_action/order")
		]

	def read_in_full(self) -> list[str]:
		return self._read_by_id(slim=False)

	def refreshed(self) -> list[str]:
		return self._read_by_id(slim=True)

	def _read_by_id(self, slim: bool) -> list[str]:
		return [
			i
			for _method, path, json in self.calls
			if path == "search/order" and ("includes" in json) == slim
			for i in json.get("ids", [])
		]


def _matches(order: dict, condition: dict) -> bool:
	value = order
	for key in condition["field"].split("."):
		value = value[key]
	if condition["type"] == "equals":
		return value == condition["value"]
	return datetime.fromisoformat(value) >= datetime.fromisoformat(condition["parameters"]["gte"])


def _light(order: dict) -> dict:
	transactions = [t for t in order["transactions"] if t["id"] == order["primaryOrderTransactionId"]]
	return {
		"id": order["id"],
		"primaryOrderTransaction": {
			"paymentMethod": {"technicalName": transactions[0]["paymentMethod"]["technicalName"]},
			"stateMachineState": {"technicalName": transactions[0]["stateMachineState"]["technicalName"]},
		}
		if transactions
		else None,
	}


def _slim(order: dict) -> dict:
	def state(row):
		return {"technicalName": row["stateMachineState"]["technicalName"]}

	return {
		"id": order["id"],
		"stateMachineState": state(order),
		"primaryOrderDeliveryId": order["primaryOrderDeliveryId"],
		"primaryOrderTransactionId": order["primaryOrderTransactionId"],
		"deliveries": [{"id": d["id"], "stateMachineState": state(d)} for d in order["deliveries"]],
		"transactions": [
			{
				"id": t["id"],
				"paymentMethod": {
					"technicalName": t["paymentMethod"]["technicalName"],
					"name": t["paymentMethod"]["name"],
				},
				"stateMachineState": {**state(t), "name": t["stateMachineState"]["name"]},
				"customFields": t["customFields"],
				"amount": t["amount"],
			}
			for t in order["transactions"]
		],
	}


class TestShopwareOrderParsing(ShopwareTestCase):
	def test_gross_order_with_separate_shipping_address(self):
		values = parse(_order("10027"))
		items = values.pop("items")
		self.assertEqual(
			values,
			{
				"order_number": "10027",
				"shopware_id": "01a23172911c774f9c0bf71fae9b7031",
				"order_date": _local(2026, 12, 1, 11, 52, 1, 563000),
				"language": "de-DE",
				"currency": "EUR",
				"tax_status": "gross",
				"net_total": 34.2,
				"total_taxes": 6.5,
				"grand_total": 40.7,
				"shipping_cost": 8.15,
				"shipping_tax": 1.3,
				"customer_comment": "Bitte an den Wareneingang liefern",
				"shop_customer_id": "01a231728b6f761c9b2a2c08149831f0",
				"customer_number": "TEST-B04",
				"is_guest": 0,
				"email": "c6.adressen@example.com",
				"company_name": "Beispiel AG",
				# the shop's "not_specified" is no salutation
				"salutation": None,
				"first_name": "Berta",
				"last_name": "Buchhaltung",
				"vat_ids": "DE833333333",
				"billing_company": "Beispiel AG",
				"billing_department": "Buchhaltung",
				"billing_name": "Berta Buchhaltung",
				"billing_street": "Rechnungsallee 1",
				"billing_additional_line_1": "Haus B, 2. OG",
				"billing_additional_line_2": "Postfach 1234",
				"billing_postal_code": "70173",
				"billing_city": "Stuttgart",
				"billing_country": "DE",
				"billing_phone": "+49 711 0000007",
				"shipping_company": "Beispiel AG Lager",
				"shipping_department": "Wareneingang",
				"shipping_name": "Willi Wareneingang",
				"shipping_street": "Lieferweg 99",
				"shipping_additional_line_1": "Tor 3",
				"shipping_additional_line_2": "Rampe hinten",
				"shipping_postal_code": "04109",
				"shipping_city": "Leipzig",
				"shipping_country": "DE",
				"shipping_phone": "+49 341 0000008",
				"shipping_method": "standard_shipping",
				"shipping_method_name": "Standardversand",
				"payment_method": "payment_invoicepayment",
				"payment_method_name": "Rechnung",
				"payment_state": "open",
				"payment_state_name": "Offen",
				"payment_reference": None,
				"payment_amount": 40.7,
				"order_state": "open",
				"delivery_state": "open",
				"delivery_id": "01a23172911c74f99c0bf71fad2536eb",
				"transaction_id": "01a23172911c76d09c0bf71fae243c32",
			},
		)
		self.assertEqual(
			items,
			[
				{
					"type": "product",
					"product_number": "TST-2001",
					"product_id": "a3" * 16,
					"label": "Testprodukt B",
					"quantity": 1,
					"unit_price": 32.55,
					"amount": 32.55,
					"tax_rate": 19,
					"tax_amount": 5.2,
				}
			],
		)
		self.assertEqual(parse(_order("10026"))["salutation"], "mr")

	def test_lines_taxes_and_shipping_reconcile_with_the_shop_totals(self):
		for key, order in ORDERS.items():
			values = parse(copy.deepcopy(order))
			lines = sum(item["amount"] for item in values["items"])
			line_taxes = sum(item["tax_amount"] for item in values["items"])
			# gross orders carry gross prices, net and tax-free orders net prices
			priced_total = values["grand_total"] if values["tax_status"] == "gross" else values["net_total"]
			with self.subTest(order=key, tax_status=values["tax_status"]):
				self.assertAlmostEqual(lines, order["positionPrice"])
				self.assertAlmostEqual(lines + values["shipping_cost"], priced_total)
				self.assertAlmostEqual(line_taxes + values["shipping_tax"], values["total_taxes"])
				self.assertAlmostEqual(values["net_total"] + values["total_taxes"], values["grand_total"])

	def test_promotion_is_its_own_negative_row(self):
		values = parse(_order("10025"))
		self.assertEqual(values["tax_status"], "net")
		promotion = values["items"][-1]
		self.assertEqual(promotion["type"], "promotion")
		self.assertEqual(promotion["label"], "15% Testrabatt")
		self.assertIsNone(promotion["product_number"])
		self.assertEqual((promotion["amount"], promotion["tax_amount"]), (-7.97, -1.51))

	def test_tax_rates_come_from_the_order(self):
		tax_free = parse(_order("10023"))
		self.assertEqual((tax_free["tax_status"], tax_free["total_taxes"]), ("tax-free", 0))
		self.assertEqual({item["tax_rate"] for item in tax_free["items"]}, {0})
		# Austrian rate charged on products that carry 19 % in the shop
		self.assertEqual({item["tax_rate"] for item in parse(_order("10041"))["items"]}, {20})

	def test_guest_and_deleted_customer(self):
		self.assertEqual(parse(_order("10026"))["is_guest"], 1)
		# recorded without the customer association, as when the shop customer is deleted
		self.assertEqual(parse(_order("10036_before_cancel"))["is_guest"], 0)

	def test_current_transaction_after_payment_method_switch(self):
		order = _order("10038")
		self.assertEqual(len(order["transactions"]), 2)
		values = parse(order)
		self.assertEqual(values["payment_method"], "payment_prepayment")
		self.assertEqual(values["transaction_id"], order["primaryOrderTransactionId"])

	def test_provider_reference(self):
		self.assertEqual(parse(_order("10029"))["payment_reference"], "1TE00001ST000001P")


class TestShopwareOrderImport(ShopwareTestCase):
	def setUp(self):
		super().setUp()
		self.settings.import_orders_from = _local(2026, 12, 1, 11, 51)
		self.settings.set(
			"payment_methods",
			[
				{"payment_method": "payment_invoicepayment"},
				{"payment_method": "swag_paypal_paypal", "paid_in_shop": 1},
			],
		)
		self.settings.save(ignore_permissions=True)

	def sync(self, shop):
		with patch.object(client, "_send", shop):
			sync_orders()

	def imported(self) -> set[str]:
		return set(frappe.get_all("Shopware Order", pluck="name"))

	def comments(self, name) -> list[str]:
		return frappe.get_all(
			"Comment", {"reference_doctype": "Shopware Order", "reference_name": name}, pluck="content"
		)

	def test_import_rules(self):
		unpaid = _order("10031_before_paid")
		shop = OrderShop(
			_order("10021"),  # placed before the start
			_order("10027"),  # invoice
			_order("10023"),  # prepayment, missing from the table
			unpaid,  # PayPal, not paid yet
			_order("10036"),  # cancelled before it was imported
		)
		self.sync(shop)
		self.assertEqual(self.imported(), {"10027", "10023"})

		invoice = frappe.get_doc("Shopware Order", "10027")
		self.assertEqual(invoice.status, "New")
		self.assertIsNone(invoice.sync_error)
		self.assertEqual(len(invoice.items), 1)
		self.assertEqual(json.loads(invoice.raw_order)["orderNumber"], "10027")
		self.assertIn("payment_prepayment", frappe.db.get_value("Shopware Order", "10023", "sync_error"))

		self.sync(shop)
		self.assertEqual(self.imported(), {"10027", "10023"})
		# decided from the light search: an unpaid provider order is never read in full
		self.assertNotIn(unpaid["id"], shop.read_in_full())

		shop.put(_order("10031"))
		self.sync(shop)
		self.assertEqual(self.imported(), {"10027", "10023", "10031"})
		self.assertEqual(
			frappe.db.get_value("Shopware Order", "10031", "payment_reference"), "2TE00002ST000002P"
		)

	def test_authorized_provider_payment_is_imported(self):
		order = _order("10031_before_paid")
		order["transactions"][0]["stateMachineState"]["technicalName"] = "authorized"
		self.sync(OrderShop(order))
		self.assertEqual(self.imported(), {"10031"})

	def test_long_shop_text_fits(self):
		order = _order("10027")
		order["billingAddress"]["department"] = "Zentraleinkauf " * 12
		self.sync(OrderShop(order))
		self.assertEqual(
			frappe.db.get_value("Shopware Order", "10027", "billing_department"),
			"Zentraleinkauf " * 12,
		)

	def test_refresh_follows_the_shop(self):
		shop = OrderShop(_order("10036_before_cancel"), _order("10038_before_switch"))
		self.sync(shop)
		self.assertEqual(
			frappe.db.get_value("Shopware Order", "10038", "payment_method"), "payment_invoicepayment"
		)
		modified = frappe.db.get_value("Shopware Order", "10038", "modified")

		self.sync(shop)
		self.assertEqual(frappe.db.get_value("Shopware Order", "10038", "modified"), modified)

		shop.put(_order("10036"))
		shop.put(_order("10038"))
		self.sync(shop)

		cancelled = frappe.get_doc("Shopware Order", "10036")
		self.assertEqual((cancelled.status, cancelled.order_state), ("Cancelled in Shop", "cancelled"))
		switched = frappe.get_doc("Shopware Order", "10038")
		self.assertEqual(switched.payment_method, "payment_prepayment")
		self.assertEqual(switched.payment_method_name, "Vorauszahlung per Banküberweisung")
		self.assertEqual(switched.transaction_id, _order("10038")["primaryOrderTransactionId"])
		# prepayment is not in the table
		self.assertIn("payment_prepayment", switched.sync_error)
		self.assertEqual(self.comments("10036"), ["The order was cancelled in the shop."])
		self.assertEqual(
			self.comments("10038"),
			[
				"The payment method was changed in the shop from Rechnung to Vorauszahlung per Banküberweisung."
			],
		)

		# a finished record is no longer read, an unfinished one never in full again
		shop.calls.clear()
		self.sync(shop)
		self.assertEqual((shop.read_in_full(), shop.refreshed()), ([], [_order("10038")["id"]]))

		self.settings.append("payment_methods", {"payment_method": "payment_prepayment"})
		self.settings.save(ignore_permissions=True)
		self.sync(shop)
		self.assertIsNone(frappe.db.get_value("Shopware Order", "10038", "sync_error"))

	def test_refresh_keeps_the_payment_state_name_current(self):
		order = _order("10027")
		shop = OrderShop(order)
		self.sync(shop)
		self.assertEqual(frappe.db.get_value("Shopware Order", "10027", "payment_state_name"), "Offen")
		order["transactions"][0]["stateMachineState"].update(technicalName="paid", name="Bezahlt")
		self.sync(shop)
		self.assertEqual(
			frappe.db.get_value("Shopware Order", "10027", ["payment_state", "payment_state_name"]),
			("paid", "Bezahlt"),
		)

	def test_cancellation_after_new_leaves_the_status(self):
		shop = OrderShop(_order("10036_before_cancel"))
		self.sync(shop)
		frappe.db.set_value("Shopware Order", "10036", "status", "Confirmed")

		shop.put(_order("10036"))
		self.sync(shop)
		record = frappe.get_doc("Shopware Order", "10036")
		self.assertEqual((record.status, record.order_state), ("Confirmed", "cancelled"))
		self.assertEqual(self.comments("10036"), ["The order was cancelled in the shop."])

	def test_reopened_order_is_new_again(self):
		shop = OrderShop(_order("10036_before_cancel"))
		self.sync(shop)
		shop.put(_order("10036"))
		self.sync(shop)
		self.assertEqual(frappe.db.get_value("Shopware Order", "10036", "status"), "Cancelled in Shop")

		shop.put(_order("10036_before_cancel"))
		self.sync(shop)
		record = frappe.get_doc("Shopware Order", "10036")
		self.assertEqual((record.status, record.order_state), ("New", "open"))
		self.assertIn("The order is open in the shop again.", self.comments("10036"))

	def test_vanished_order_gets_a_sync_error(self):
		order = _order("10027")
		shop = OrderShop(order)
		self.sync(shop)
		del shop.orders[order["id"]]

		self.sync(shop)
		self.assertEqual(
			frappe.db.get_value("Shopware Order", "10027", "sync_error"),
			"The order no longer exists in the shop.",
		)
		modified = frappe.db.get_value("Shopware Order", "10027", "modified")
		self.sync(shop)
		self.assertEqual(frappe.db.get_value("Shopware Order", "10027", "modified"), modified)

	def test_refresh_in_chunks_marks_only_the_missing_order_vanished(self):
		# two that stay, so one of them is outside the last chunk whatever the order
		gone, there = _order("10026"), [_order("10025"), _order("10027")]
		shop = OrderShop(gone, *there)
		self.sync(shop)
		del shop.orders[gone["id"]]

		shop.calls.clear()
		with patch("erpnext_shopware.shopware.order.CHUNK", 1):
			self.sync(shop)
		self.assertEqual(sorted(shop.refreshed()), sorted(o["id"] for o in [gone, *there]))
		self.assertEqual(
			frappe.db.get_value("Shopware Order", "10026", "sync_error"),
			"The order no longer exists in the shop.",
		)
		self.assertFalse(frappe.db.get_value("Shopware Order", "10025", "sync_error"))
		self.assertFalse(frappe.db.get_value("Shopware Order", "10027", "sync_error"))

	def test_one_broken_order_does_not_stop_the_others(self):
		broken = _order("10026")
		del broken["billingAddress"]
		shop = OrderShop(broken, _order("10027"))
		self.sync(shop)
		self.assertEqual(self.imported(), {"10027"})
		self.assertTrue(frappe.db.exists("Error Log", {"method": "Shopware: order 10026 failed"}))

	def test_an_order_that_changes_before_the_full_read_is_not_imported(self):
		cancelled, unpaid = _order("10026"), _order("10027")
		shop = OrderShop(cancelled, unpaid)

		def change():
			cancelled["stateMachineState"]["technicalName"] = "cancelled"
			transaction = unpaid["transactions"][0]
			transaction["paymentMethod"]["technicalName"] = "swag_paypal_paypal"
			transaction["stateMachineState"]["technicalName"] = "unconfirmed"

		shop.after_light_search = change
		self.sync(shop)
		self.assertEqual(self.imported(), set())

	def test_an_order_without_payment_does_not_stop_the_others(self):
		broken = _order("10026")
		broken["transactions"], broken["primaryOrderTransactionId"] = [], None
		shop = OrderShop(broken, _order("10027"))
		self.sync(shop)
		self.assertEqual(self.imported(), {"10027"})
		self.assertTrue(frappe.db.exists("Error Log", {"method": "Shopware: order 10026 failed"}))

	def test_scheduled_sync_needs_a_start(self):
		self.settings.db_set("import_orders_from", None)
		shop = OrderShop(_order("10027"))
		with patch.object(client, "_send", shop):
			scheduled_sync()
		self.assertEqual(shop.calls, [])
