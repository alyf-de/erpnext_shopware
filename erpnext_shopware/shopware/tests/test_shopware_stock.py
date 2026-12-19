from unittest.mock import patch

import frappe
import requests
from frappe.utils.file_lock import LockTimeoutError
from frappe.utils.synchronization import filelock

from erpnext_shopware.shopware import client, product, sales_order, stock
from erpnext_shopware.shopware import order as shop_order
from erpnext_shopware.shopware.schedule import run_due
from erpnext_shopware.shopware.stock import push, run_full_push, scheduled_push
from erpnext_shopware.shopware.tests.test_shopware import (
	FakeShop,
	ShopwareTestCase,
	_make_attribute,
	_make_shop_item,
	_response,
)
from erpnext_shopware.shopware.tests.test_shopware_order import OrderShop, _local, _order
from erpnext_shopware.shopware.tests.utils import COMPANY, make_company, make_customer

PAID_IN_SHOP = {"payment_invoicepayment": 0}
PACK = "_Test Shop Pack"


class TestShopwareStock(ShopwareTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		make_company()
		root = frappe.db.get_value("Warehouse", {"company": COMPANY, "is_group": 1}, "name")
		cls.group = _warehouse("_Test Stock Group", root, is_group=1)
		cls.shelf = _warehouse("_Test Stock Shelf", cls.group)
		cls.other = _warehouse("_Test Stock Other", root)
		cls.customer = make_customer("_Test Stock Customer", "Germany", None)
		cls.unit = frappe.db.get_value("UOM", {"must_be_whole_number": 0}, "name")
		if not frappe.db.exists("UOM", PACK):
			frappe.get_doc({"doctype": "UOM", "uom_name": PACK}).insert()

	def setUp(self):
		super().setUp()
		self.settings.update(
			{
				"push_stock": 0,
				"import_orders_from": _local(2026, 12, 1, 11, 51),
				"shop_warehouses": [{"warehouse": self.group}],
			}
		)
		self.settings.save(ignore_permissions=True)
		self.shop_orders = []
		# push commits after each chunk; a real commit would end the test's savepoint
		patch.object(frappe.db, "commit").start()
		self.addCleanup(patch.stopall)

	def item(self, code, price_unit=None, pack=None, **values):
		"""A linked stock Item priced in `price_unit` (default the stock unit); `pack` is its factor."""
		item = _make_shop_item(
			code,
			**{
				"is_stock_item": 1,
				"stock_uom": self.unit,
				"custom_shopware_id": client.shopware_id("item", code),
				"uoms": [{"uom": PACK, "conversion_factor": pack}] if pack else [],
				**values,
			},
		)
		if price_unit is not False:
			_price(item.name, price_unit or self.unit)
		return item

	def receive(self, item, qty, warehouse=None):
		entry = frappe.get_doc(
			{
				"doctype": "Stock Entry",
				"company": COMPANY,
				"stock_entry_type": "Material Receipt",
				"items": [
					{
						"item_code": item.name,
						"qty": qty,
						"basic_rate": 10,
						"t_warehouse": warehouse or self.shelf,
					}
				],
			}
		).insert()
		entry.submit()

	def sales_order(self, item, qty, **values):
		return frappe.get_doc(
			{
				"doctype": "Sales Order",
				"company": COMPANY,
				"customer": self.customer,
				"delivery_date": frappe.utils.today(),
				"items": [{"item_code": item.name, "qty": qty, "rate": 10, "warehouse": self.shelf}],
				**values,
			}
		).insert()

	def shop_order(self, item, quantity):
		data = _order("10021")
		data["lineItems"][0]["quantity"] = quantity
		shop_order._import(data, PAID_IN_SHOP)
		self.shop_orders.append(data)
		order = frappe.get_doc("Shopware Order", data["orderNumber"])
		order.items[0].item_code = item.name
		order.save(ignore_permissions=True)
		return order

	def sent(self, rejected=()) -> dict[str, int]:
		"""Run the push; the numbers it sent, by Item."""
		shop = OrderShop(*self.shop_orders)
		shop.rejected = set(rejected)
		with patch.object(client, "_send", shop):
			push()
		return _stock_rows(shop)

	def test_only_stock_in_the_shop_warehouses_counts(self):
		item = self.item("T5000001")
		modified = frappe.db.get_value("Item", item.name, "modified")
		self.receive(item, 5)
		self.receive(item, 3, self.other)
		self.assertEqual(self.sent(), {item.name: 5})
		self.assertEqual(frappe.db.get_value("Item", item.name, "custom_shop_stock_sent"), "5")
		self.assertEqual(frappe.db.get_value("Item", item.name, "modified"), modified)

		self.assertEqual(self.sent(), {})
		self.receive(item, 4, self.other)
		self.assertEqual(self.sent(), {})
		self.receive(item, 2)
		self.assertEqual(self.sent(), {item.name: 7})

	def test_warehouses_below_a_listed_one_count_once(self):
		item = self.item("T5000002")
		self.receive(item, 4)
		self.settings.set("shop_warehouses", [{"warehouse": self.shelf}])
		self.settings.save(ignore_permissions=True)
		self.assertEqual(self.sent(), {item.name: 4})

		# the group and its child listed together
		self.settings.set("shop_warehouses", [{"warehouse": self.group}, {"warehouse": self.shelf}])
		self.settings.save(ignore_permissions=True)
		self.receive(item, 1)
		self.assertEqual(self.sent(), {item.name: 5})

	def test_orders_lower_the_number_once(self):
		item = self.item("T5000003")
		self.receive(item, 10)
		self.assertEqual(self.sent(), {item.name: 10})

		order = self.shop_order(item, 2)
		self.assertEqual(self.sent(), {item.name: 8})

		so = self.sales_order(item, 2, custom_shopware_order=order.name)
		self.assertEqual(frappe.db.get_value("Shopware Order", order.name, "status"), "Sales Order Created")
		self.assertEqual(self.sent(), {})

		so.submit()
		self.assertEqual(frappe.db.get_value("Shopware Order", order.name, "status"), "Confirmed")
		self.assertEqual(self.sent(), {})

		self.sales_order(item, 3).submit()
		self.assertEqual(self.sent(), {item.name: 5})

	def test_a_rejected_order_gives_its_quantity_back(self):
		item = self.item("T5000019")
		self.receive(item, 10)
		order = self.shop_order(item, 2)
		self.assertEqual(self.sent(), {item.name: 8})

		sales_order.reject(order.name, "not deliverable")
		self.assertEqual(self.sent(), {item.name: 10})

	def test_the_stock_of_a_rejected_order_is_sent_again_after_its_cancel(self):
		item = self.item("T5000020")
		self.receive(item, 10)
		order = self.shop_order(item, 2)
		self.assertEqual(self.sent(), {item.name: 8})
		sales_order.reject(order.name, "not deliverable")
		self.assertEqual(self.sent(), {item.name: 10})

		# the shop hands the quantity back when it cancels the order
		self.settings.db_set("push_order_status", 1)
		self.assertEqual(self.sent(), {item.name: 10})
		self.assertEqual(self.shop_orders[0]["stateMachineState"]["technicalName"], "cancelled")

	def test_a_rejected_order_cancelled_in_the_shop_by_hand_is_sent_again(self):
		item = self.item("T5000039")
		self.receive(item, 10)
		order = self.shop_order(item, 2)
		self.assertEqual(self.sent(), {item.name: 8})
		sales_order.reject(order.name, "not deliverable")
		self.assertEqual(self.sent(), {item.name: 10})
		self.assertEqual(self.sent(), {})

		# without the status transfer; the shop hands the quantity back a second time
		self.shop_orders[0]["stateMachineState"]["technicalName"] = "cancelled"
		self.assertEqual(self.sent(), {item.name: 10})
		self.assertEqual(self.sent(), {})

	def test_an_order_cancelled_or_reopened_in_the_shop_is_sent_again(self):
		item = self.item("T5000021")
		self.receive(item, 10)
		order = self.shop_order(item, 2)
		self.sales_order(item, 2, custom_shopware_order=order.name).submit()
		self.assertEqual(self.sent(), {item.name: 8})
		self.assertEqual(self.sent(), {})

		state = self.shop_orders[0]["stateMachineState"]
		state["technicalName"] = "cancelled"
		self.assertEqual(self.sent(), {item.name: 8})
		state["technicalName"] = "open"
		self.assertEqual(self.sent(), {item.name: 8})

	def test_pack_priced_item_counts_whole_packs(self):
		item = self.item("T5000004", price_unit=PACK, pack=10)
		self.receive(item, 35)
		self.assertEqual(self.sent(), {item.name: 3})

		# one pack ordered in the shop: 25 pieces left, two whole packs
		self.shop_order(item, 1)
		self.assertEqual(self.sent(), {item.name: 2})

	def test_never_below_zero_and_zero_is_sent_once(self):
		empty = self.item("T5000005")
		short = self.item("T5000006")
		self.receive(short, 1)
		self.shop_order(short, 2)
		self.assertIsNone(frappe.db.get_value("Item", empty.name, "custom_shop_stock_sent"))

		self.assertEqual(self.sent(), {empty.name: 0, short.name: 0})
		self.assertEqual(frappe.db.get_value("Item", empty.name, "custom_shop_stock_sent"), "0")
		self.assertEqual(self.sent(), {})

	def test_items_without_a_clear_shop_unit_are_skipped(self):
		good = self.item("T5000007")
		self.item("T5000008", price_unit=False)
		two_units = self.item("T5000009", pack=10)
		_price(two_units.name, PACK)
		# ERPNext refuses a price in a unit without a conversion, but not removing the conversion later
		no_conversion = self.item("T5000010", price_unit=PACK, pack=10)
		frappe.db.delete("UOM Conversion Detail", {"parent": no_conversion.name, "uom": PACK})
		self.item("T5000011", is_stock_item=0)
		unlinked = _make_shop_item("T5000012", is_stock_item=1, stock_uom=self.unit)
		_price(unlinked.name, self.unit)

		self.assertEqual(self.sent(), {good.name: 0})

	def test_a_template_has_no_stock_of_its_own(self):
		colour = _make_attribute("_Test Farbe", "blau")
		template = self.item("T5000040")
		template.has_variants = 1
		template.set("attributes", [{"attribute": colour.name}])
		template.save()
		variant = self.item(
			"T5000040-BL",
			variant_of=template.name,
			attributes=[{"attribute": colour.name, "attribute_value": "blau"}],
		)

		self.assertEqual(self.sent(), {variant.name: 0})

	def test_a_rejected_item_does_not_hold_back_the_others(self):
		good = self.item("T5000013")
		rejected = self.item("T5000014")
		rejected_id = client.shopware_id("item", rejected.name)
		self.receive(rejected, 3)
		self.assertEqual(self.sent(), {good.name: 0, rejected.name: 3})
		self.receive(good, 2)
		self.receive(rejected, 2)
		# Error Logs outlive the test's rollback
		logged = frappe.db.count("Error Log", {"reference_name": rejected.name})

		self.assertEqual(self.sent(rejected=[rejected_id]), {good.name: 2})
		self.assertEqual(frappe.db.get_value("Item", good.name, "custom_shop_stock_sent"), "2")
		self.assertEqual(frappe.db.get_value("Item", rejected.name, "custom_shop_stock_sent"), "3")
		self.assertEqual(
			frappe.db.get_value("Item", rejected.name, "custom_shop_stock_error"),
			"HTTP 400: /0/name: This value should not be blank.",
		)
		self.assertEqual(frappe.db.count("Error Log", {"reference_name": rejected.name}), logged + 1)
		logged += 1

		self.assertEqual(self.sent(rejected=[rejected_id]), {})
		self.assertEqual(frappe.db.count("Error Log", {"reference_name": rejected.name}), logged)

		# back at the number last sent: sent all the same, which clears the error
		self.sales_order(rejected, 2).submit()
		self.assertEqual(self.sent(), {rejected.name: 3})
		self.assertIsNone(frappe.db.get_value("Item", rejected.name, "custom_shop_stock_error"))

	def test_a_server_error_stops_the_run(self):
		item = self.item("T5000018")
		shop = OrderShop()

		def unavailable(method, url, **kwargs):
			if url.endswith("_action/sync"):
				return _response(503, {})
			return shop(method, url, **kwargs)

		with patch.object(client, "_send", unavailable), self.assertRaises(client.ShopwareError):
			push()
		self.assertIsNone(frappe.db.get_value("Item", item.name, "custom_shop_stock_error"))

	def test_a_server_error_on_the_single_retries_stops_the_run(self):
		item = self.item("T5000020")
		shop = OrderShop()
		sync_requests = []

		def goes_down(method, url, **kwargs):
			if url.endswith("_action/sync"):
				sync_requests.append(url)
				# the chunk is rejected, then the shop is gone
				return _response(400 if len(sync_requests) == 1 else 503, {})
			return shop(method, url, **kwargs)

		with patch.object(client, "_send", goes_down), self.assertRaises(client.ShopwareError):
			push()
		self.assertIsNone(frappe.db.get_value("Item", item.name, "custom_shop_stock_error"))

	def test_a_failed_order_import_stops_the_run(self):
		# without the new orders their stock would be handed back
		self.item("T5000021")
		self.switch_all_on()
		shop = FakeShop()

		def no_orders(method, url, **kwargs):
			if url.endswith("search/order"):
				return _response(503, {})
			return shop(method, url, **kwargs)

		with patch.object(client, "_send", no_orders), self.assertRaises(client.ShopwareError):
			push()
		self.assertEqual(shop.syncs(), [])

	def test_the_switch_needs_warehouses_and_the_order_import(self):
		self.settings.update(
			{"push_stock": 1, "shop_warehouses": [], "import_orders_from": _local(2026, 12, 1, 11, 51)}
		)
		with self.assertRaisesRegex(frappe.ValidationError, "Shop Warehouses"):
			self.settings.save(ignore_permissions=True)

		self.settings.reload()
		self.settings.update({"push_stock": 1, "import_orders_from": None})
		with self.assertRaisesRegex(frappe.ValidationError, "Import Orders"):
			self.settings.save(ignore_permissions=True)

	def test_a_network_error_is_logged_and_retried(self):
		item = self.item("T5000016")

		def unreachable(*args, **kwargs):
			raise requests.ConnectionError("shop unreachable")

		failures = {"method": "Shopware: stock transfer failed"}
		logged = frappe.db.count("Error Log", failures)
		with patch.object(client, "_send", unreachable):
			scheduled_push()
		self.assertEqual(frappe.db.count("Error Log", failures), logged + 1)
		self.assertIsNone(frappe.db.get_value("Item", item.name, "custom_shop_stock_sent"))
		self.assertEqual(self.sent(), {item.name: 0})

	def test_button_sends_every_number(self):
		item = self.item("T5000017")
		self.receive(item, 4)
		self.sent()

		with patch.object(frappe, "enqueue") as enqueue:
			self.settings.transfer_stock()
		self.assertEqual(enqueue.call_args.args, ("erpnext_shopware.shopware.stock.run_full_push",))

		shop = OrderShop()
		with patch.object(client, "_send", shop), patch.object(frappe, "publish_realtime") as message:
			run_full_push()
		self.assertEqual(_stock_rows(shop)[item.name], 4)
		self.assertIn("Stock transferred", message.call_args.args[1])

		self.settings.set("shop_warehouses", [])
		self.settings.save(ignore_permissions=True)
		with self.assertRaisesRegex(frappe.ValidationError, "Shop Warehouses"):
			self.settings.transfer_stock()

	def test_no_transfer_without_the_order_import(self):
		# it would hand back what the shop has deducted for orders ERPNext does not know
		self.settings.import_orders_from = None
		self.settings.save(ignore_permissions=True)
		with self.assertRaisesRegex(frappe.ValidationError, "Import Orders"):
			self.settings.transfer_stock()
		# a job queued before the setting was emptied
		shop = OrderShop()
		with (
			patch.object(client, "_send", shop),
			self.assertRaisesRegex(frappe.ValidationError, "Import Orders"),
		):
			push(force=True)
		self.assertEqual(shop.syncs(), [])

	def test_one_transfer_at_a_time(self):
		self.item("T5000022")
		shop = OrderShop()
		with (
			patch.object(client, "_send", shop),
			patch.object(stock, "LOCK_SECONDS", 0),
			filelock("shopware_stock"),
			self.assertRaises(LockTimeoutError),
		):
			push()
		self.assertEqual(shop.syncs(), [])

	def switch_all_on(self, **values):
		self.settings.update(
			{
				"push_stock": 1,
				"push_products": 1,
				"import_orders_from": _local(2026, 12, 1, 11, 51),
				"payment_methods": [{"payment_method": "payment_invoicepayment"}],
				"orders_interval": 5,
				"products_interval": 30,
				"stock_interval": 15,
				**values,
			}
		)
		self.settings.save(ignore_permissions=True)

	def last_ran(self, **minutes_ago):
		for job, minutes in minutes_ago.items():
			frappe.db.set_single_value(
				"Shopware Settings",
				f"{job}_last_run",
				frappe.utils.add_to_date(None, minutes=-minutes),
				update_modified=False,
			)

	def run_due(self) -> list[str]:
		"""The transfers one run of the scheduled job starts, in their order."""
		started = []
		with (
			patch.object(shop_order, "scheduled_sync", lambda: started.append("orders")),
			patch.object(stock, "scheduled_push", lambda: started.append("stock")),
			patch.object(product, "scheduled_push", lambda: started.append("products")),
		):
			run_due()
		return started

	def test_each_transfer_runs_when_its_interval_has_passed(self):
		self.switch_all_on()
		self.assertEqual(self.run_due(), ["stock", "products"])
		self.assertEqual(self.run_due(), [])

		self.last_ran(orders=2, stock=12, products=27)
		self.assertEqual(self.run_due(), [])
		# the scheduler wakes every 4 minutes: waiting for the full 5 would make it 8
		self.last_ran(orders=4)
		self.assertEqual(self.run_due(), ["orders"])
		self.last_ran(orders=1, products=30)
		self.assertEqual(self.run_due(), ["products"])

		# the stock transfer imports the orders itself: they are not started a second time
		self.last_ran(orders=20, stock=14)
		self.assertEqual(self.run_due(), ["stock"])
		self.assertEqual(self.run_due(), [])

	def test_an_interval_is_a_multiple_of_five(self):
		for interval in (7, 0):
			self.settings.reload()
			self.settings.stock_interval = interval
			with self.assertRaisesRegex(frappe.ValidationError, "multiple of 5"):
				self.settings.save(ignore_permissions=True)

	def test_only_what_is_switched_on_runs(self):
		self.switch_all_on(push_stock=0, push_products=0, import_orders_from=None)
		self.assertEqual(self.run_due(), [])
		self.assertFalse(frappe.get_single("Shopware Settings").stock_last_run)

		self.switch_all_on()
		self.settings.db_set("site_name", "copy.example")
		self.assertEqual(self.run_due(), [])

	def test_orders_are_imported_before_the_stock_is_counted(self):
		# the shop has deducted the order already: counted without it, its quantity would go back
		item = self.item("TST-2001")
		self.receive(item, 10)
		self.switch_all_on(push_products=0)
		self.last_ran(orders=1)

		shop = OrderShop(_order("10027"))
		with patch.object(client, "_send", shop):
			run_due()
		self.assertEqual(_stock_rows(shop), {item.name: 9})


def _warehouse(name: str, parent: str, is_group: int = 0) -> str:
	existing = frappe.db.get_value("Warehouse", {"warehouse_name": name, "company": COMPANY})
	if existing:
		return existing
	return (
		frappe.get_doc(
			{
				"doctype": "Warehouse",
				"warehouse_name": name,
				"company": COMPANY,
				"parent_warehouse": parent,
				"is_group": is_group,
			}
		)
		.insert()
		.name
	)


def _price(item_code: str, uom: str):
	frappe.get_doc(
		{
			"doctype": "Item Price",
			"item_code": item_code,
			"price_list": "Standard Selling",
			"uom": uom,
			"price_list_rate": 10,
		}
	).insert(ignore_permissions=True)


def _stock_rows(shop: FakeShop) -> dict[str, int]:
	"""The stock in the requests the shop took, by Item."""
	items = dict(
		frappe.get_all(
			"Item", {"custom_shopware_id": ("is", "set")}, ["custom_shopware_id", "name"], as_list=True
		)
	)
	taken = [
		request
		for request in shop.syncs()
		if not any(row["id"] in shop.rejected for operation in request for row in operation["payload"])
	]
	return {
		items[row["id"]]: row["stock"]
		for request in taken
		for operation in request
		for row in operation["payload"]
	}
