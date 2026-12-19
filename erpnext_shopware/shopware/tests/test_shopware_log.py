import json
from unittest.mock import patch

import frappe
import requests
from frappe.deferred_insert import save_to_db
from frappe.tests import freeze_time
from frappe.utils import get_datetime

from erpnext_shopware.shopware import client, product, stock
from erpnext_shopware.shopware.order import sync_orders
from erpnext_shopware.shopware.tests.test_shopware import (
	FakeShop,
	ProductTestCase,
	ShopwareTestCase,
	_make_sellable_item,
)
from erpnext_shopware.shopware.tests.test_shopware_order import OrderShop, _local, _order
from erpnext_shopware.shopware.tests.utils import COMPANY

UPSERT = [{"entity": "product", "action": "upsert", "payload": [{"id": "a" * 32, "stock": 3}]}]


def _rows() -> list[frappe._dict]:
	"""Flush the queue as the scheduler does, then read the Shopware rows, oldest first."""
	save_to_db()
	return frappe.get_all(
		"Integration Request",
		{"integration_request_service": "Shopware"},
		["*"],
		order_by="creation",
	)


class TestShopwareLog(ShopwareTestCase):
	def full_mode(self):
		self.settings.log_all_requests = 1
		self.settings.save(ignore_permissions=True)

	def test_an_accepted_write_leaves_a_row(self):
		with patch.object(client, "_send", FakeShop()), client.log_as("Stock"):
			client.sync(UPSERT)
		[row] = _rows()
		self.assertEqual(row.status, "Completed")
		self.assertEqual(row.request_description, "Stock")
		self.assertEqual(row.url, "POST _action/sync")
		self.assertEqual(json.loads(row.data), UPSERT)
		self.assertEqual(row.output, "{}")
		self.assertEqual(row.is_remote_request, 1)
		self.assertIsNone(row.error)

	def test_text_is_stored_as_sent(self):
		payload = [
			{"entity": "product", "action": "upsert", "payload": [{"name": "Testartikel", "id": "b" * 32}]}
		]
		with patch.object(client, "_send", FakeShop()):
			client.sync(payload)
		[row] = _rows()
		self.assertIn("Testartikel", row.data)
		self.assertLess(row.data.index('"name"'), row.data.index('"id"'))

	def test_the_type_is_other_outside_a_transfer_and_restored_after_it(self):
		@client.log_as("Item")
		def transfer():
			with client.log_as("Order"):
				client.sync(UPSERT)
			client.sync(UPSERT)

		with patch.object(client, "_send", FakeShop()):
			transfer()
			client.sync(UPSERT)
		self.assertEqual([row.request_description for row in _rows()], ["Order", "Item", "Other"])

	def test_a_failed_request_keeps_its_row_after_a_rollback(self):
		frappe.db.savepoint("before_request")
		with patch.object(client, "_send", FakeShop(rejected=["a" * 32])):
			self.assertRaises(client.ShopwareError, client.sync, UPSERT)
		frappe.db.rollback(save_point="before_request")
		[row] = _rows()
		self.assertEqual(row.status, "Failed")
		self.assertEqual(row.error, "HTTP 400: /0/name: This value should not be blank.")
		self.assertIn("This value should not be blank.", json.loads(row.output)["errors"][0]["detail"])
		self.assertEqual(json.loads(row.data), UPSERT)

	def test_a_network_error_leaves_a_row_without_answer(self):
		shop = FakeShop()

		def unreachable(method, url, **kwargs):
			if url.endswith("oauth/token"):
				return shop(method, url, **kwargs)
			raise requests.ConnectionError("shop unreachable")

		with patch.object(client, "_send", unreachable):
			self.assertRaises(requests.ConnectionError, client.request, "GET", "_info/version")
		[row] = _rows()
		self.assertEqual(
			(row.status, row.url, row.error), ("Failed", "GET _info/version", "shop unreachable")
		)
		self.assertIsNone(row.output)

	def test_a_rejected_token_request_is_filed_under_its_request(self):
		self.settings.secret = "very-secret-value"
		with patch.object(client, "_send", FakeShop(token_status=401)):
			self.assertRaises(client.ShopwareError, client.sync, UPSERT)
		[row] = _rows()
		self.assertEqual(
			(row.status, row.url, row.error),
			("Failed", "POST _action/sync", "HTTP 401: Access key is invalid."),
		)
		self.assertIsNone(row.output)
		self.assertNotIn("very-secret-value", str(row.values()))

	def test_a_successful_fetch_is_logged_in_full_mode_only(self):
		with patch.object(client, "_send", FakeShop()):
			client.request("GET", "_info/version")
			client.search("tax", {})
		self.assertEqual(_rows(), [])

		self.full_mode()
		with patch.object(client, "_send", FakeShop()):
			client.request("GET", "_info/version")
			client.search("tax", {})
		rows = _rows()
		self.assertEqual([row.url for row in rows], ["GET _info/version", "POST search/tax"])
		self.assertEqual(json.loads(rows[0].output), {"version": "6.7.16.1"})
		self.assertEqual(
			json.loads(rows[1].output)["data"],
			[{"id": "19" * 16, "taxRate": 19}, {"id": "07" * 16, "taxRate": 7}],
		)

	def test_an_answer_is_stored_readable(self):
		self.settings.import_orders_from = _local(2026, 12, 1, 11, 51)
		self.settings.log_all_requests = 1
		self.settings.set("payment_methods", [{"payment_method": "payment_invoicepayment"}])
		self.settings.save(ignore_permissions=True)
		with patch.object(client, "_send", OrderShop(_order("10026"))):
			sync_orders()
		answers = [row.output for row in _rows() if "München" in row.output]
		# the shop escapes umlauts and answers in one line
		self.assertTrue(answers)
		self.assertIn("\n", answers[0])

	def test_an_answer_that_is_not_json_is_stored_as_it_came(self):
		def proxy(method, url, **kwargs):
			response = FakeShop()(method, url, **kwargs)
			if not url.endswith("oauth/token"):
				response.status_code, response._content = 502, b"<html>Bad Gateway</html>"
			return response

		with patch.object(client, "_send", proxy):
			self.assertRaises(client.ShopwareError, client.sync, UPSERT)
		[row] = _rows()
		self.assertEqual(row.output, "<html>Bad Gateway</html>")

	def test_a_page_instead_of_an_answer_is_a_failure(self):
		def proxy(method, url, **kwargs):
			response = FakeShop()(method, url, **kwargs)
			if not url.endswith("oauth/token"):
				response._content = b"<html>Maintenance</html>"
			return response

		with patch.object(client, "_send", proxy):
			self.assertRaises(requests.RequestException, client.sync, UPSERT)
			self.assertRaises(requests.RequestException, client.search, "tax", {})
		rows = _rows()
		self.assertEqual(
			[(row.status, row.url) for row in rows],
			[("Failed", "POST _action/sync"), ("Failed", "POST search/tax")],
		)
		self.assertEqual(rows[0].output, "<html>Maintenance</html>")
		self.assertTrue(rows[0].error)

	def test_a_renewed_token_gives_one_row(self):
		shop = FakeShop()
		with patch.object(client, "_send", shop):
			client.request("GET", "_info/version")
			shop.expired.add(frappe.cache.get_value(client.TOKEN_CACHE_KEY))
			client.sync(UPSERT)
		self.assertEqual(shop.paths().count("_action/sync"), 2)
		self.assertEqual([row.url for row in _rows()], ["POST _action/sync"])

	def test_neither_token_nor_secret_is_logged(self):
		self.settings.secret = "very-secret-value"
		self.full_mode()
		shop = FakeShop(rejected=["a" * 32])
		with patch.object(client, "_send", shop):
			client.request("GET", "_info/version")
			self.assertRaises(client.ShopwareError, client.sync, UPSERT)
		token = frappe.cache.get_value(client.TOKEN_CACHE_KEY)
		rows = _rows()
		self.assertEqual(len(rows), 2)
		for row in rows:
			self.assertNotIn("oauth", row.url)
			self.assertIsNone(row.request_headers)
			for value in row.values():
				self.assertNotIn(token, str(value))
				self.assertNotIn("very-secret-value", str(value))

	def test_an_error_while_logging_does_not_stop_the_transfer(self):
		shop = FakeShop()
		with (
			patch.object(client, "_send", shop),
			patch("frappe.deferred_insert.deferred_insert", side_effect=RuntimeError("Redis is down")),
		):
			client.sync(UPSERT)
		self.assertEqual(shop.syncs(), [UPSERT])
		self.assertEqual(_rows(), [])

	def test_a_row_is_dated_at_its_request(self):
		with patch.object(client, "_send", FakeShop()), freeze_time("2026-12-01 10:00:00"):
			client.sync(UPSERT)
		[row] = _rows()
		self.assertEqual(row.creation, get_datetime("2026-12-01 10:00:00"))

	def test_a_failed_order_leaves_the_delivered_order(self):
		self.settings.import_orders_from = _local(2026, 12, 1, 11, 51)
		self.settings.set("payment_methods", [{"payment_method": "payment_invoicepayment"}])
		self.settings.save(ignore_permissions=True)
		broken = _order("10026")
		del broken["billingAddress"]
		shop = OrderShop(broken, _order("10027"))
		with patch.object(client, "_send", shop):
			sync_orders()

		self.assertTrue(frappe.db.exists("Error Log", {"method": "Shopware: order 10026 failed"}))
		[row] = [row for row in _rows() if row.status == "Failed"]
		self.assertEqual(row.request_description, "Order")
		self.assertIn("10026", row.error)
		self.assertEqual(json.loads(row.output), broken)
		self.assertNotIn("\\u00", row.output)
		# the import rolled back: there is no record to link
		self.assertEqual((row.reference_doctype, row.reference_docname), (None, None))

		# a refresh of a known order that fails links it
		changed = _order("10027")
		changed["primaryOrderDeliveryId"] = "0" * 32
		shop.put(changed)
		with patch.object(client, "_send", shop):
			sync_orders()
		[row] = [row for row in _rows() if row.status == "Failed" and "10027" in row.error]
		self.assertEqual((row.reference_doctype, row.reference_docname), ("Shopware Order", "10027"))


class TestTransferLog(ProductTestCase):
	def setUp(self):
		super().setUp()
		# the transfers commit after each chunk; a real commit would end the test's savepoint
		patch.object(frappe.db, "commit").start()
		self.addCleanup(patch.stopall)

	def test_a_product_transfer_logs_its_write_as_item(self):
		item = _make_sellable_item("T6000001")
		with patch.object(client, "_send", FakeShop()):
			product.push([item.name])
		[row] = _rows()
		self.assertEqual((row.request_description, row.url), ("Item", "POST _action/sync"))
		self.assertIn(client.shopware_id("item", item.name), row.data)
		self.assertEqual(row.output, "{}")

	def test_the_log_id_of_an_item_never_transferred(self):
		new = _make_sellable_item("T6000003")
		linked = _make_sellable_item("T6000004", custom_shopware_id="c" * 32)
		self.assertEqual(product.log_id(new.name), client.shopware_id("item", new.name))
		self.assertEqual(product.log_id(linked.name), "c" * 32)

	def test_a_stock_run_files_the_order_import_under_order(self):
		root = frappe.db.get_value("Warehouse", {"company": COMPANY, "is_group": 1}, "name")
		self.settings.update(
			{
				"log_all_requests": 1,
				"import_orders_from": _local(2026, 12, 1, 11, 51),
				"payment_methods": [{"payment_method": "payment_invoicepayment"}],
				"shop_warehouses": [{"warehouse": root}],
			}
		)
		self.settings.save(ignore_permissions=True)
		_make_sellable_item(
			"T6000002", is_stock_item=1, custom_shopware_id=client.shopware_id("item", "T6000002")
		)

		with patch.object(client, "_send", OrderShop(_order("10027"))):
			stock.push()
		rows = _rows()
		types = {(row.url, row.request_description) for row in rows}
		self.assertEqual(types, {("POST search/order", "Order"), ("POST _action/sync", "Stock")})
		[write] = [row for row in rows if row.request_description == "Stock"]
		self.assertIn(client.shopware_id("item", "T6000002"), write.data)
