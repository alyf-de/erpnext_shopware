from unittest.mock import patch

import frappe
from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
from erpnext.selling.doctype.sales_order.sales_order import make_delivery_note, make_sales_invoice
from erpnext.stock.doctype.delivery_note.delivery_note import (
	make_sales_invoice as make_invoice_from_delivery_note,
)
from frappe.cache_manager import clear_defaults_cache
from frappe.utils import getdate

from erpnext_shopware.shopware import client
from erpnext_shopware.shopware.order import parse, sync_orders
from erpnext_shopware.shopware.payment import record_payment
from erpnext_shopware.shopware.sales_order import create_sales_order, get_comparison
from erpnext_shopware.shopware.tests.test_shopware import ShopwareTestCase
from erpnext_shopware.shopware.tests.test_shopware_order import OrderShop, _local, _order
from erpnext_shopware.shopware.tests.test_shopware_sales_order import (
	SALES_USER,
	SHIPPING_ITEM,
	make_shop_records,
)
from erpnext_shopware.shopware.tests.utils import (
	ABBR,
	COMPANY,
	DOMESTIC,
	INVOICE_TERMS,
	PAYPAL,
	PREPAYMENT,
	make_customer,
)

CLEARING = f"1100 - Postbank - {ABBR}"
PAID_AT = "2026-12-01T11:53:10.000+00:00"
CAPTURE_ID = "8AB12345CD678901E"


class TestShopwarePayment(ShopwareTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		make_shop_records()
		cls.customer = make_customer("_Test Shop DE", "Germany", DOMESTIC)
		paypal = frappe.get_doc("Mode of Payment", PAYPAL)
		if not paypal.get("accounts", {"company": COMPANY}):
			paypal.append("accounts", {"company": COMPANY, "default_account": CLEARING})
			paypal.save()

	def setUp(self):
		super().setUp()
		frappe.defaults.set_global_default("company", COMPANY)
		self.settings.update({"shipping_item": SHIPPING_ITEM, "import_orders_from": _local(2026, 11, 1)})
		self.settings.set(
			"payment_methods",
			[
				{"payment_method": "payment_invoicepayment", "payment_terms_template": INVOICE_TERMS},
				{"payment_method": "payment_prepayment", "payment_terms_template": PREPAYMENT},
				{
					"payment_method": "swag_paypal_paypal",
					"paid_in_shop": 1,
					"payment_terms_template": PAYPAL,
					"mode_of_payment": PAYPAL,
				},
			],
		)
		self.settings.save(ignore_permissions=True)
		# 10031: PayPal, 19.75 gross, paid
		self.order = _order("10031")
		self.transaction = self.order["transactions"][0]
		self.shop = OrderShop(self.order)
		self.shop.paid_at[self.transaction["id"]] = PAID_AT

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()
		clear_defaults_cache()

	def sync(self):
		with patch.object(client, "_send", self.shop):
			sync_orders()

	def set_payment_state(self, state: str):
		self.transaction["stateMachineState"].update(technicalName=state, name=state.title())

	def sales_order(self, number: str = "10031", submit: bool = True):
		order = frappe.get_doc("Shopware Order", number)
		order.customer = self.customer
		order.save(ignore_permissions=True)
		so = frappe.get_doc("Sales Order", create_sales_order(order.name, confirmed=True)["sales_order"])
		if submit:
			so.submit()
		return so

	def payment_entries(self, number: str = "10031") -> list:
		return [
			frappe.get_doc("Payment Entry", name)
			for name in frappe.get_all(
				"Payment Entry", {"custom_shopware_order": number}, pluck="name", order_by="creation"
			)
		]

	def payment_row(self, number: str = "10031") -> dict | None:
		return next((row for row in get_comparison(number)["rows"] if row["label"] == "Payment"), None)

	def test_submit_creates_one_payment_entry_allocated_to_the_sales_order(self):
		self.sync()
		so = self.sales_order()

		[pe] = self.payment_entries()
		paid_on = getdate(_local(2026, 12, 1, 11, 53, 10))
		self.assertEqual(
			(pe.docstatus, pe.payment_type, pe.company, pe.party_type, pe.party, pe.mode_of_payment),
			(1, "Receive", COMPANY, "Customer", self.customer, PAYPAL),
		)
		self.assertEqual((pe.paid_to, pe.paid_amount, pe.received_amount), (CLEARING, 19.75, 19.75))
		self.assertEqual((pe.posting_date, pe.reference_date), (paid_on, paid_on))
		self.assertEqual((pe.reference_no, pe.custom_shopware_order), ("2TE00002ST000002P", "10031"))
		self.assertEqual(
			[(r.reference_doctype, r.reference_name, r.allocated_amount) for r in pe.references],
			[("Sales Order", so.name, 19.75)],
		)
		self.assertEqual(pe.unallocated_amount, 0)
		self.assertEqual(frappe.db.get_value("Sales Order", so.name, "advance_paid"), 19.75)
		# the document the form gets back from the submit
		self.assertEqual((so.advance_paid, so.advance_payment_status), (19.75, "Fully Paid"))

		record_payment("10031")
		self.assertEqual(len(self.payment_entries()), 1)

	def test_invoice_takes_the_advance_directly_and_through_the_delivery_note(self):
		self.sync()
		so = self.sales_order()

		invoice = make_sales_invoice(so.name).insert()
		self.assertEqual(invoice.allocate_advances_automatically, 1)
		# right after the first save, as the employee sees the draft
		self.assertEqual((invoice.total_advance, invoice.outstanding_amount), (19.75, 0))
		invoice.submit()
		self.assertEqual(frappe.db.get_value("Sales Invoice", invoice.name, "outstanding_amount"), 0)

		invoice.reload()
		invoice.cancel()
		delivery_note = make_delivery_note(so.name).insert()
		delivery_note.submit()
		from_delivery_note = make_invoice_from_delivery_note(delivery_note.name).insert()
		self.assertEqual(
			(from_delivery_note.total_advance, from_delivery_note.outstanding_amount), (19.75, 0)
		)
		from_delivery_note.submit()
		self.assertEqual(
			frappe.db.get_value("Sales Invoice", from_delivery_note.name, "outstanding_amount"), 0
		)

	def test_two_partial_invoices_share_the_advance(self):
		self.sync()
		so = self.sales_order()
		outstanding = []
		for keep in ("product", "shipping"):
			invoice = make_sales_invoice(so.name)
			invoice.items = [
				item for item in invoice.items if (item.item_code == SHIPPING_ITEM) == (keep == "shipping")
			]
			invoice.insert()
			invoice.submit()
			outstanding.append((invoice.total_advance, invoice.outstanding_amount))
		self.assertEqual(outstanding, [(11.6, 0), (8.15, 0)])

	def test_pos_invoice_leaves_the_advance_alone(self):
		self.sync()
		invoice = make_sales_invoice(self.sales_order().name)
		invoice.is_pos = 1
		invoice.set("payments", [{"mode_of_payment": PAYPAL, "amount": invoice.grand_total}])
		invoice.insert()
		self.assertEqual((invoice.advances, invoice.outstanding_amount), ([], 0))

	def test_other_invoices_are_untouched(self):
		self.order = _order("10021")
		self.shop.put(self.order)
		self.sync()
		so = self.sales_order("10021")
		invoice = make_sales_invoice(so.name).insert()
		self.assertEqual((invoice.allocate_advances_automatically, invoice.outstanding_amount), (0, 28.15))

	def test_amounts_above_and_below_the_sales_order(self):
		self.transaction["amount"]["totalPrice"] = 25
		self.sync()
		so = self.sales_order()
		[pe] = self.payment_entries()
		self.assertEqual(
			(pe.paid_amount, pe.references[0].allocated_amount, pe.unallocated_amount), (25, 19.75, 5.25)
		)
		self.assertEqual(make_sales_invoice(so.name).insert().outstanding_amount, 0)

	def test_amount_below_the_sales_order_leaves_the_rest_on_the_invoice(self):
		self.transaction["amount"]["totalPrice"] = 15
		self.sync()
		so = self.sales_order()
		[pe] = self.payment_entries()
		self.assertEqual((pe.references[0].allocated_amount, pe.unallocated_amount), (15, 0))
		self.assertEqual(make_sales_invoice(so.name).insert().outstanding_amount, 4.75)

	def test_order_without_paid_time_is_dated_on_the_order_date(self):
		self.shop.paid_at.clear()
		self.sync()
		self.assertIsNone(frappe.db.get_value("Shopware Order", "10031", "paid_on"))
		self.sales_order()
		[pe] = self.payment_entries()
		order_date = getdate(_local(2026, 12, 1, 11, 52, 29, 317000))
		self.assertEqual((pe.posting_date, pe.reference_date), (order_date, order_date))

	def test_sales_user_submits_the_sales_order(self):
		self.sync()
		so = self.sales_order(submit=False)
		frappe.set_user(SALES_USER)
		frappe.get_doc("Sales Order", so.name).submit()
		frappe.set_user("Administrator")
		[pe] = self.payment_entries()
		self.assertEqual(pe.docstatus, 1)

	def test_payment_entry_that_cannot_be_created_stops_the_submit(self):
		self.sync()
		so = self.sales_order(submit=False)
		frappe.db.set_value("Company", COMPANY, "accounts_frozen_till_date", "2026-12-05")
		# what a request does with a failed submit
		frappe.db.savepoint("submit")
		with self.assertRaisesRegex(frappe.ValidationError, "not authorized"):
			frappe.get_doc("Sales Order", so.name).submit()
		frappe.db.rollback(save_point="submit")
		self.assertEqual(frappe.db.get_value("Sales Order", so.name, "docstatus"), 0)
		self.assertEqual(self.payment_entries(), [])

	def test_mode_of_payment_that_lost_its_account_stops_the_submit(self):
		self.sync()
		so = self.sales_order(submit=False)
		frappe.db.delete("Mode of Payment Account", {"parent": PAYPAL, "company": COMPANY})
		with self.assertRaisesRegex(frappe.ValidationError, "Mode of Payment"):
			so.submit()

	def test_order_without_collected_amount_gets_none(self):
		self.transaction["amount"]["totalPrice"] = 0
		self.sync()
		self.sales_order()
		self.assertEqual(self.payment_entries(), [])
		self.assertIsNone(self.payment_row())

	def test_account_in_another_currency_gets_none(self):
		frappe.db.set_value("Account", CLEARING, "account_currency", "USD")
		self.addCleanup(frappe.clear_document_cache, "Account", CLEARING)
		self.sync()
		so = self.sales_order(submit=False)
		not_recorded = (f"Not recorded: the payment is in EUR, the account {CLEARING} in USD.", True)
		payment = self.payment_row()
		self.assertEqual((payment["erpnext"], payment["differs"]), not_recorded)

		so.submit()
		self.assertEqual(self.payment_entries(), [])
		payment = self.payment_row()
		self.assertEqual((payment["erpnext"], payment["differs"]), not_recorded)

	def test_duplicate_of_the_payment_entry_drops_the_shop_order(self):
		self.sync()
		self.sales_order()
		[pe] = self.payment_entries()
		self.assertIsNone(frappe.copy_doc(pe, ignore_no_copy=False).custom_shopware_order)

	def test_order_that_turns_paid_after_the_submit_gets_it_on_the_next_run(self):
		self.set_payment_state("authorized")
		self.sync()
		so = self.sales_order()
		self.assertEqual(self.payment_entries(), [])

		self.set_payment_state("paid")
		self.sync()
		[pe] = self.payment_entries()
		self.assertEqual([r.reference_name for r in pe.references], [so.name])
		self.assertEqual(
			frappe.db.get_value("Shopware Order", "10031", "paid_on"), _local(2026, 12, 1, 11, 53, 10)
		)

	def test_order_paid_after_it_was_invoiced_gets_an_unallocated_payment(self):
		self.set_payment_state("authorized")
		self.sync()
		so = self.sales_order()
		make_sales_invoice(so.name).insert().submit()

		self.set_payment_state("paid")
		self.sync()
		[pe] = self.payment_entries()
		self.assertEqual((pe.docstatus, pe.references, pe.unallocated_amount), (1, [], 19.75))

	def test_order_paid_after_a_partial_invoice_gets_an_unallocated_payment(self):
		self.set_payment_state("authorized")
		self.sync()
		so = self.sales_order()
		products = make_sales_invoice(so.name)
		products.items = [item for item in products.items if item.item_code != SHIPPING_ITEM]
		products.insert().submit()

		self.set_payment_state("paid")
		self.sync()
		[pe] = self.payment_entries()
		self.assertEqual((pe.references, pe.unallocated_amount), ([], 19.75))
		self.assertEqual(make_sales_invoice(so.name).insert().outstanding_amount, 0)

	def test_another_advance_on_the_order_lowers_the_allocation(self):
		self.set_payment_state("authorized")
		self.sync()
		so = self.sales_order()
		by_hand = get_payment_entry("Sales Order", so.name, party_amount=3)
		by_hand.update(
			{"paid_to": CLEARING, "reference_no": "by hand", "reference_date": so.transaction_date}
		)
		by_hand.insert().submit()

		self.set_payment_state("paid")
		self.sync()
		[pe] = self.payment_entries()
		self.assertEqual((pe.references[0].allocated_amount, pe.unallocated_amount), (16.75, 3))
		make_sales_invoice(so.name).insert().submit()
		left_on_the_order = frappe.get_all(
			"Payment Entry Reference", {"reference_name": so.name, "docstatus": 1}, pluck="allocated_amount"
		)
		self.assertEqual(left_on_the_order, [])

	def test_closed_sales_order_gets_an_unallocated_payment(self):
		self.set_payment_state("authorized")
		self.sync()
		so = self.sales_order()
		so.update_status("Closed")

		# a run follows a closed order only until the shop has its state
		frappe.db.set_value("Shopware Order", "10031", "payment_state", "paid")
		record_payment("10031")
		[pe] = self.payment_entries()
		self.assertEqual((pe.docstatus, pe.references, pe.unallocated_amount), (1, [], 19.75))

	def test_failure_in_the_run_is_logged_and_retried(self):
		self.set_payment_state("authorized")
		self.sync()
		self.sales_order()
		frappe.db.set_value("Company", COMPANY, "accounts_frozen_till_date", "2026-12-05")
		self.set_payment_state("paid")
		self.sync()
		self.assertEqual(self.payment_entries(), [])
		self.assertEqual(frappe.db.get_value("Shopware Order", "10031", "payment_state"), "authorized")
		self.assertTrue(frappe.db.exists("Error Log", {"method": "Shopware: order 10031 failed"}))

		frappe.db.set_value("Company", COMPANY, "accounts_frozen_till_date", None)
		self.sync()
		self.assertEqual(len(self.payment_entries()), 1)

	def test_authorized_invoice_prepayment_and_unswitched_orders_get_none(self):
		self.set_payment_state("authorized")
		self.sync()
		self.sales_order()
		for number, method in (("10027", "payment_invoicepayment"), ("10023", "payment_prepayment")):
			data = _order(number)
			data["transactions"][0]["stateMachineState"].update(technicalName="paid", name="Bezahlt")
			self.assertEqual(data["transactions"][0]["paymentMethod"]["technicalName"], method)
			self.shop.put(data)
		self.sync()
		self.assertEqual(self.payment_entries(), [])
		for number in ("10027", "10023"):
			self.sales_order(number)
			with self.subTest(number=number):
				self.assertEqual(self.payment_entries(number), [])
				self.assertIsNone(self.payment_row(number))

	def test_method_without_mode_of_payment_gets_none(self):
		self.settings.payment_methods[2].mode_of_payment = None
		self.settings.save(ignore_permissions=True)
		self.sync()
		self.sales_order()
		self.assertEqual(self.payment_entries(), [])
		self.assertIsNone(self.payment_row())

	def test_cancelled_and_amended_sales_order_gets_no_second_one(self):
		self.sync()
		so = self.sales_order()
		so.reload()
		so.cancel()
		[pe] = self.payment_entries()
		# ERPNext's unlink: the money stays as credit of the customer
		self.assertEqual((pe.docstatus, pe.references, pe.unallocated_amount), (1, [], 19.75))

		amended = frappe.copy_doc(so)
		amended.update({"docstatus": 0, "amended_from": so.name})
		amended.insert()
		amended.submit()
		self.assertEqual(len(self.payment_entries()), 1)
		self.assertEqual(make_sales_invoice(amended.name).insert().outstanding_amount, 0)

	def test_cancelled_payment_entry_is_not_created_again(self):
		self.sync()
		so = self.sales_order()
		[pe] = self.payment_entries()
		pe.cancel()
		so.reload()
		so.cancel()
		amended = frappe.copy_doc(so)
		amended.update({"docstatus": 0, "amended_from": so.name})
		amended.insert()
		amended.submit()
		record_payment("10031")
		self.assertEqual([pe.docstatus for pe in self.payment_entries()], [2])

	def test_payment_amount_and_paid_time_from_the_shop(self):
		self.sync()
		self.assertEqual(
			frappe.db.get_value("Shopware Order", "10031", ["payment_amount", "paid_on"]),
			(19.75, _local(2026, 12, 1, 11, 53, 10)),
		)
		[request] = [json for _m, path, json in self.shop.calls if path == "search/state-machine-history"]
		self.assertIn(
			{"type": "equals", "field": "referencedId", "value": self.transaction["id"]}, request["filter"]
		)

		# followed by the refresh; the history is read again only for a new paid transaction
		self.shop.calls.clear()
		self.transaction["amount"]["totalPrice"] = 20
		self.sync()
		self.assertEqual(frappe.db.get_value("Shopware Order", "10031", "payment_amount"), 20)
		self.assertNotIn("search/state-machine-history", self.shop.paths())

		self.transaction["id"] = self.order["primaryOrderTransactionId"] = "f" * 32
		self.shop.paid_at["f" * 32] = "2026-12-02T08:00:00.000+00:00"
		self.sync()
		self.assertEqual(
			frappe.db.get_value("Shopware Order", "10031", "paid_on"), _local(2026, 12, 2, 8, 0, 0)
		)

		self.set_payment_state("refunded")
		self.sync()
		self.assertIsNone(frappe.db.get_value("Shopware Order", "10031", "paid_on"))

	def test_unpaid_order_asks_no_history(self):
		self.shop.put(_order("10027"))
		self.shop.orders.pop(self.order["id"])
		self.sync()
		self.sync()
		self.assertTrue(frappe.db.exists("Shopware Order", "10027"))
		self.assertNotIn("search/state-machine-history", self.shop.paths())

	def test_provider_reference(self):
		cases = [
			(
				{"swag_paypal_order_id": "2TE00002ST000002P", "swag_paypal_resource_id": CAPTURE_ID},
				CAPTURE_ID,
			),
			({"swag_paypal_order_id": "2TE00002ST000002P"}, "2TE00002ST000002P"),
			({"stripe_payment_context": {"payment": {"payment_intent_id": "pi_3Abc"}}}, "pi_3Abc"),
			({"stripe_payment_context": {"payment": None}}, None),
			({"stripe_payment_context": "unexpected"}, None),
			(None, None),
		]
		for custom_fields, reference in cases:
			with self.subTest(custom_fields=custom_fields):
				self.transaction["customFields"] = custom_fields
				self.assertEqual(parse(self.order)["payment_reference"], reference)

	def test_reference_falls_back_to_the_order_number(self):
		self.transaction["customFields"] = None
		self.sync()
		self.sales_order()
		self.assertEqual(self.payment_entries()[0].reference_no, "10031")

	def test_settings_refuse_a_mode_of_payment_that_cannot_work(self):
		self.settings.payment_methods[0].mode_of_payment = PAYPAL
		with self.assertRaisesRegex(frappe.ValidationError, "Paid in Shop"):
			self.settings.save(ignore_permissions=True)

		self.settings.reload()
		self.settings.payment_methods[2].mode_of_payment = PREPAYMENT
		with self.assertRaisesRegex(frappe.ValidationError, PREPAYMENT):
			self.settings.save(ignore_permissions=True)

	def test_payment_row_in_each_situation(self):
		def row():
			payment = self.payment_row()
			return payment["erpnext"], payment["differs"]

		self.set_payment_state("authorized")
		self.sync()
		so = self.sales_order(submit=False)
		self.assertIn("19,75", self.payment_row()["shop"])
		self.assertEqual(row(), ("Is recorded once the shop reports the payment as paid.", False))

		self.set_payment_state("paid")
		self.sync()
		self.assertEqual(row(), ("Is recorded when the Sales Order is submitted.", False))

		so.submit()
		[pe] = self.payment_entries()
		text, differs = row()
		self.assertEqual((pe.name in text, "19,75" in text, differs), (True, True, False))
		frappe.db.set_value("Shopware Order", "10031", "payment_amount", 20)
		self.assertTrue(row()[1])

		pe.cancel()
		text, differs = row()
		self.assertEqual((pe.name in text, "cancelled" in text, differs), (True, True, True))

		amended = frappe.copy_doc(pe)
		amended.update({"docstatus": 0, "amended_from": pe.name})
		amended.insert()
		self.assertEqual(row(), (f"{amended.name}, draft", True))
		amended.submit()
		text, differs = row()
		self.assertEqual((amended.name in text, "19,75" in text, differs), (True, True, True))

	def test_payment_row_when_nothing_was_recorded(self):
		self.settings.payment_methods[2].mode_of_payment = None
		self.settings.save(ignore_permissions=True)
		self.sync()
		self.sales_order()
		self.settings.payment_methods[2].mode_of_payment = PAYPAL
		self.settings.save(ignore_permissions=True)
		payment = self.payment_row()
		self.assertEqual((payment["erpnext"], payment["differs"]), ("Not recorded.", True))
