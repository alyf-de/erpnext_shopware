from unittest.mock import patch

import frappe
import requests
from erpnext.selling.doctype.sales_order.sales_order import make_delivery_note, update_status
from frappe.tests import UnitTestCase

from erpnext_shopware.shopware import client
from erpnext_shopware.shopware.order import sync_orders, transitions
from erpnext_shopware.shopware.sales_order import reject
from erpnext_shopware.shopware.tests.test_shopware import ShopwareTestCase, _make_shop_item
from erpnext_shopware.shopware.tests.test_shopware_log import _rows
from erpnext_shopware.shopware.tests.test_shopware_order import OrderShop, _local, _order
from erpnext_shopware.shopware.tests.utils import COMPANY, make_company, make_customer

PROCESS, COMPLETE, CANCEL = ("order", "process"), ("order", "complete"), ("order", "cancel")
SHIP, SHIP_PARTIALLY = ("order_delivery", "ship"), ("order_delivery", "ship_partially")
CANCEL_DELIVERY = ("order_delivery", "cancel")
ERROR_TITLE = "Shopware: status transfer of order 10021 failed"


class TestShopwareWriteBackTable(UnitTestCase):
	def test_transitions(self):
		cases = [
			# status, order state, delivery state, % delivered: transitions
			(("New", "open", "open", 0), []),
			(("Sales Order Created", "open", "open", 0), []),
			(("Confirmed", "open", "open", 0), [PROCESS]),
			(("Confirmed", "open", "open", 50), [PROCESS, SHIP_PARTIALLY]),
			(("Confirmed", "in_progress", "shipped_partially", 50), []),
			(("Completed", "open", "open", 100), [PROCESS, SHIP, COMPLETE]),
			(("Completed", "in_progress", "shipped_partially", 100), [SHIP, COMPLETE]),
			# Sales Order closed
			(("Completed", "in_progress", "open", 0), [COMPLETE]),
			(("Completed", "in_progress", "open", 50), [SHIP_PARTIALLY, COMPLETE]),
			(("Rejected", "open", "open", 0), [CANCEL_DELIVERY, CANCEL]),
			(("Rejected", "in_progress", "shipped", 0), [CANCEL]),
			# the shop is ahead, the order was cancelled in the shop, a return
			(("Confirmed", "completed", "shipped", 100), []),
			(("Confirmed", "cancelled", "open", 50), []),
			(("Rejected", "cancelled", "open", 0), []),
			(("Completed", "completed", "returned", 100), []),
			(("Completed", "completed", "shipped_partially", 100), []),
			(("Confirmed", "completed", "open", 50), []),
		]
		for args, expected in cases:
			with self.subTest(args=args):
				self.assertEqual(transitions(*args), expected)


class TestShopwareWriteBack(ShopwareTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		make_company()
		cls.customer = make_customer("_Test Write Back Customer", "Germany", None)

	def setUp(self):
		super().setUp()
		self.settings.update({"import_orders_from": _local(2026, 11, 1), "push_order_status": 1})
		self.settings.set("payment_methods", [{"payment_method": "payment_invoicepayment"}])
		self.settings.save(ignore_permissions=True)
		self.item = _make_shop_item("T3700001")
		self.order = _order("10021")
		self.shop = OrderShop(self.order)
		self.sync()

	def sync(self) -> list[tuple[str, str]]:
		"""One order run; the transitions it requested."""
		self.shop.calls.clear()
		with patch.object(client, "_send", self.shop):
			sync_orders()
		return self.shop.transitions()

	def sales_order(self):
		so = frappe.get_doc(
			{
				"doctype": "Sales Order",
				"company": COMPANY,
				"customer": self.customer,
				"delivery_date": frappe.utils.today(),
				"custom_shopware_order": "10021",
				"items": [{"item_code": self.item.name, "qty": 2, "rate": 10}],
			}
		).insert()
		so.submit()
		return so

	def deliver(self, so, qty):
		delivery_note = make_delivery_note(so.name)
		delivery_note.items[0].qty = qty
		delivery_note.insert()
		delivery_note.submit()

	def record(self) -> tuple:
		return frappe.db.get_value(
			"Shopware Order", "10021", ["status", "order_state", "delivery_state", "status_error"]
		)

	def shop_states(self) -> tuple[str, str]:
		return (
			self.order["stateMachineState"]["technicalName"],
			self.order["deliveries"][0]["stateMachineState"]["technicalName"],
		)

	def errors_logged(self) -> int:
		# Error Logs outlive the test's rollback
		return frappe.db.count("Error Log", {"method": ERROR_TITLE})

	def test_submit_partial_and_final_delivery(self):
		so = self.sales_order()
		self.assertEqual(self.sync(), [PROCESS])
		self.assertEqual(self.record(), ("Confirmed", "in_progress", "open", None))
		self.assertEqual(self.sync(), [])

		self.deliver(so, 1)
		self.assertEqual(self.sync(), [SHIP_PARTIALLY])
		self.assertEqual(self.shop_states(), ("in_progress", "shipped_partially"))

		self.deliver(so, 1)
		self.assertEqual(self.sync(), [SHIP, COMPLETE])
		self.assertEqual(self.record(), ("Completed", "completed", "shipped", None))
		self.assertEqual(self.shop_states(), ("completed", "shipped"))

		# finished in the shop: no longer read
		self.sync()
		self.assertEqual(self.shop.refreshed(), [])

	def test_writes_are_logged_with_the_order(self):
		self.sales_order()
		self.sync()
		[row] = [row for row in _rows() if "/state/" in row.url]
		self.assertEqual(
			(row.status, row.url, row.request_description, row.reference_doctype, row.reference_docname),
			(
				"Completed",
				f"POST _action/order/{self.order['id']}/state/process",
				"Order",
				"Shopware Order",
				"10021",
			),
		)

	def test_closed_sales_order_with_nothing_delivered_completes_only(self):
		so = self.sales_order()
		self.sync()
		update_status("Closed", so.name)
		self.assertEqual(self.sync(), [COMPLETE])
		self.assertEqual(self.shop_states(), ("completed", "open"))

	def test_reject_cancels_delivery_and_order(self):
		reject("10021", "Test")
		self.assertEqual(self.sync(), [CANCEL_DELIVERY, CANCEL])
		self.assertEqual(self.record(), ("Rejected", "cancelled", "cancelled", None))
		self.sync()
		self.assertEqual(self.shop.refreshed(), [])

	def test_cancel_and_amend_write_nothing(self):
		so = self.sales_order()
		self.sync()
		so.reload()
		so.cancel()
		self.assertEqual(self.sync(), [])

		amended = frappe.copy_doc(so)
		amended.update({"docstatus": 0, "amended_from": so.name})
		amended.insert()
		self.assertEqual(self.sync(), [])
		amended.submit()
		self.assertEqual(self.sync(), [])
		self.assertEqual(self.record(), ("Confirmed", "in_progress", "open", None))

	def test_order_cancelled_in_the_shop_is_left_alone(self):
		so = self.sales_order()
		self.order["stateMachineState"]["technicalName"] = "cancelled"
		self.deliver(so, 1)
		self.assertEqual(self.sync(), [])
		self.assertEqual(self.record(), ("Confirmed", "cancelled", "open", None))

	def test_switch_off_writes_nothing_and_on_brings_the_order_up_to_date(self):
		self.settings.db_set("push_order_status", 0)
		so = self.sales_order()
		self.assertEqual(self.sync(), [])
		self.deliver(so, 2)
		self.assertEqual(self.sync(), [])
		self.assertEqual(self.shop.refreshed(), [])

		self.settings.db_set("push_order_status", 1)
		self.assertEqual(self.sync(), [PROCESS, SHIP, COMPLETE])
		self.assertEqual(self.record(), ("Completed", "completed", "shipped", None))

	def test_refused_transition_shows_and_is_retried(self):
		logged = self.errors_logged()
		so = self.sales_order()
		self.deliver(so, 2)
		self.shop.refused = {"ship"}

		self.assertEqual(self.sync(), [PROCESS, SHIP])
		status, order_state, delivery_state, error = self.record()
		self.assertEqual((status, order_state, delivery_state), ("Completed", "in_progress", "open"))
		self.assertEqual(error, 'HTTP 400: Illegal transition "ship" from state "open".')
		self.assertEqual(self.errors_logged(), logged + 1)

		self.assertEqual(self.sync(), [SHIP])
		self.assertEqual(self.errors_logged(), logged + 1)

		self.shop.refused = set()
		self.assertEqual(self.sync(), [SHIP, COMPLETE])
		self.assertEqual(self.record(), ("Completed", "completed", "shipped", None))

	def test_a_failed_refresh_writes_nothing(self):
		self.sales_order()
		self.order["primaryOrderDeliveryId"] = "unknown"
		self.assertEqual(self.sync(), [])

	def test_an_accepted_transition_is_not_repeated_after_a_rollback(self):
		so = self.sales_order()
		self.deliver(so, 2)

		def shop_dropping_ship(method, url, **kwargs):
			if url.endswith("/state/ship"):
				raise requests.ConnectionError("connection lost")
			return self.shop(method, url, **kwargs)

		with patch.object(client, "_send", shop_dropping_ship):
			sync_orders()
		self.assertEqual(self.shop.transitions(), [PROCESS])
		self.assertEqual(self.sync(), [SHIP, COMPLETE])
