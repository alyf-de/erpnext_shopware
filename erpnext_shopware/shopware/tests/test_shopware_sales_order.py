import copy
from unittest.mock import patch

import frappe
from erpnext.selling.doctype.sales_order.sales_order import (
	make_delivery_note,
	make_sales_invoice,
	update_status,
)
from erpnext.stock.doctype.delivery_note.delivery_note import (
	make_sales_invoice as make_invoice_from_delivery_note,
)
from frappe.cache_manager import clear_defaults_cache
from frappe.desk.form.linked_with import get_linked_docs_to_delete
from frappe.desk.form.save import savedocs

from erpnext_shopware.shopware import client
from erpnext_shopware.shopware import order as shop_order
from erpnext_shopware.shopware.sales_order import (
	build_sales_order,
	compare,
	create_customer,
	create_sales_order,
	current_sales_order,
	get_comparison,
	get_differences,
	matching_address,
	prefill,
	refusal_reasons,
	reject,
)
from erpnext_shopware.shopware.tests.test_shopware import ShopwareTestCase, replaced_hooks
from erpnext_shopware.shopware.tests.test_shopware_order import OrderShop, _order
from erpnext_shopware.shopware.tests.utils import (
	COMPANY,
	DOMESTIC,
	INVOICE_TERMS,
	OTHER_TERMS,
	PAYPAL,
	PAYPAL_DESCRIPTION,
	PREPAYMENT,
	REVERSE_CHARGE,
	TAXED_GROUP,
	make_customer,
	make_payment_terms,
	make_sales_taxes,
)

ITEMS = ("TST-2002", "TST-2003", "TST-2001")
SHIPPING_ITEM = "_Test Shop Shipping"
PAID_IN_SHOP = {"payment_invoicepayment": 0, "payment_prepayment": 0, "swag_paypal_paypal": 1}
SALES_USER = "shopware-sales@example.com"
OUTSIDER = "shopware-outsider@example.com"
PACK = "_Test Shop Pack"
PACK_ITEM = "_Test Shop Pack Item"
UNTAXED_GROUP = "_Test Shop Untaxed"
UNTAXED_ITEM = "_Test Shop Untaxed Item"


def county_from_department(order, prefix):
	return {"county": order.get(f"{prefix}_department")}


def without_email_with_note(rows, order, sales_order):
	rows[:] = [row for row in rows if row["key"] != "email"]
	rows.append(
		{"key": "note", "block": "Notes", "label": "Note", "shop": order.name, "erpnext": "", "differs": True}
	)


def make_shop_records():
	"""Company, taxes, payment terms, the shop's Items with prices, the test users."""
	make_sales_taxes()
	make_payment_terms()
	for item_code in (*ITEMS, SHIPPING_ITEM):
		if not frappe.db.exists("Item", item_code):
			frappe.get_doc(
				{
					"doctype": "Item",
					"item_code": item_code,
					"item_group": TAXED_GROUP,
					"stock_uom": frappe.db.get_value("UOM", {}, "name"),
					"is_stock_item": 0,
					"custom_is_shop_item": item_code in ITEMS,
				}
			).insert()
	for item_code in ITEMS:
		frappe.get_doc("Item", item_code).update({"custom_is_shop_item": 1}).save()
		if not frappe.db.exists("Item Price", {"item_code": item_code, "price_list": price_list()}):
			make_price(item_code)
	if not frappe.db.exists("UOM", PACK):
		frappe.get_doc({"doctype": "UOM", "uom_name": PACK}).insert()
	if not frappe.db.exists("User", OUTSIDER):
		frappe.get_doc(
			{
				"doctype": "User",
				"email": OUTSIDER,
				"first_name": "Outsider",
				"roles": [{"role": "Accounts User"}],
			}
		).insert()
	if not frappe.db.exists("User", SALES_USER):
		frappe.get_doc(
			{
				"doctype": "User",
				"email": SALES_USER,
				"first_name": "Sales",
				"roles": [{"role": "Sales User"}],
			}
		).insert()


class SalesOrderTestCase(ShopwareTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		make_shop_records()
		cls.inland = make_customer("_Test Shop DE", "Germany", DOMESTIC)
		cls.untaxed = make_customer("_Test Shop DE none", "Germany", None)
		cls.reverse_charge = make_customer("_Test Shop AT", "Austria", REVERSE_CHARGE, tax_id="ATU12345678")

	def setUp(self):
		super().setUp()
		frappe.defaults.set_global_default("company", COMPANY)
		self.settings.update({"shipping_item": SHIPPING_ITEM})
		self.settings.set(
			"payment_methods",
			[
				{"payment_method": "payment_invoicepayment", "payment_terms_template": INVOICE_TERMS},
				{"payment_method": "payment_prepayment", "payment_terms_template": PREPAYMENT},
				{
					"payment_method": "swag_paypal_paypal",
					"paid_in_shop": 1,
					"payment_terms_template": PAYPAL,
				},
			],
		)
		self.settings.save(ignore_permissions=True)

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()
		clear_defaults_cache()

	def make_order(self, key: str, customer: str | None = None, **values):
		data = _order(key)
		# a paid order asks the shop when it was paid
		with patch.object(client, "_send", OrderShop()):
			shop_order._import(data, PAID_IN_SHOP)
		order = frappe.get_doc("Shopware Order", data["orderNumber"])
		if customer or values:
			order.update({"customer": customer, **values})
			order.save(ignore_permissions=True)
		return order

	def create(self, order, confirmed=False):
		result = create_sales_order(order.name, confirmed)
		order.reload()
		return frappe.get_doc("Sales Order", result["sales_order"]) if "sales_order" in result else result

	def differing(self, order) -> list[tuple]:
		return [
			(row["block"], row["label"])
			for row in get_comparison(order.name)["rows"]
			if row["differs"] and row["block"] != "Customer"
		]


class TestShopwareSalesOrder(SalesOrderTestCase):
	def test_gross_order_equals_the_shop_to_the_cent(self):
		order = self.make_order("10021", self.inland)
		self.assertEqual(self.differing(order), [])

		so = self.create(order)
		self.assertEqual((so.docstatus, so.customer, so.company), (0, self.inland, COMPANY))
		self.assertEqual((so.grand_total, so.total_taxes_and_charges), (28.15, 4.49))
		self.assertTrue(all(tax.included_in_print_rate for tax in so.taxes))
		self.assertEqual(
			[(i.item_code, i.qty, i.rate) for i in so.items], [(ITEMS[0], 2, 10), (SHIPPING_ITEM, 1, 8.15)]
		)
		self.assertEqual((so.po_no, str(so.po_date), so.language), ("10021", "2026-12-01", "de"))
		self.assertEqual((so.custom_shopware_order, so.ignore_pricing_rule), ("10021", 1))
		self.assertEqual(so.payment_terms_template, INVOICE_TERMS)
		self.assertEqual(status(order), ("Sales Order Created", so.name))
		self.assertEqual(self.differing(order), [])

	def test_net_order_with_promotion_as_discount(self):
		order = self.make_order("10025", self.inland)
		so = self.create(order)
		self.assertFalse(any(tax.included_in_print_rate for tax in so.taxes))
		self.assertEqual((so.apply_discount_on, so.discount_amount), ("Net Total", 7.97))
		self.assertEqual((so.net_total, so.total_taxes_and_charges, so.grand_total), (54.88, 10.43, 65.31))
		self.assertEqual(
			[(i.item_code, i.qty, i.rate) for i in so.items][:2], [(ITEMS[0], 4, 8.4), (ITEMS[1], 2, 9.75)]
		)

	def test_gross_order_untaxed_by_a_zero_rate_row_gets_net_rates(self):
		"""The domestic template's rows carry 0 %; an Item without an Item Tax Template stays untaxed."""
		frappe.get_doc(
			{
				"doctype": "Item Group",
				"item_group_name": UNTAXED_GROUP,
				"parent_item_group": "All Item Groups",
			}
		).insert()
		frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": UNTAXED_ITEM,
				"item_group": UNTAXED_GROUP,
				"stock_uom": frappe.db.get_value("UOM", {}, "name"),
				"is_stock_item": 0,
			}
		).insert()
		make_price(UNTAXED_ITEM)
		self.settings.db_set("shipping_item", UNTAXED_ITEM)
		order = self.make_order("10021", self.inland)
		order.items[0].item_code = UNTAXED_ITEM
		order.save(ignore_permissions=True)

		result = self.create(order)
		self.assertEqual(
			[row["label"] for row in result["differences"]], ["Tax Template", "Tax", "Grand Total"]
		)
		so = self.create(order, confirmed=True)
		self.assertTrue(so.taxes)
		self.assertFalse(any(tax.included_in_print_rate for tax in so.taxes))
		# the shop's net totals 20.00 - 3.19 and 8.15 - 1.30; 16.81 for two loses a cent in the rate
		self.assertEqual([item.amount for item in so.items], [16.8, 6.85])
		self.assertEqual((so.total_taxes_and_charges, so.grand_total), (0, 23.65))

	def test_pack_priced_item_gets_the_unit_of_its_price(self):
		"""The shop sells in the unit of the Item's price, here a pack of 100."""
		frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": PACK_ITEM,
				"item_group": TAXED_GROUP,
				"stock_uom": frappe.db.get_value("Item", ITEMS[0], "stock_uom"),
				"is_stock_item": 0,
				"uoms": [{"uom": PACK, "conversion_factor": 100}],
			}
		).insert()
		make_price(PACK_ITEM, PACK, 27.35)
		order = self.make_order("10027", self.inland)
		order.items[0].item_code = PACK_ITEM
		order.save(ignore_permissions=True)

		so = self.create(order)
		line = so.items[0]
		self.assertEqual((line.uom, line.qty, line.stock_qty, line.rate), (PACK, 1, 100, 32.55))
		self.assertEqual(so.grand_total, 40.7)
		row = next(row for row in get_comparison(order.name)["rows"] if row["label"] == "Line 1")
		self.assertIn(f"1 {PACK} \N{MULTIPLICATION SIGN}", row["erpnext"])
		self.assertFalse(row["differs"])

	def test_shop_price_is_stored_on_the_list_price(self):
		"""The form re-reads the list price when a quantity changes and keeps a margin or discount on it."""
		frappe.db.set_value(
			"Item Price", {"item_code": ITEMS[0], "price_list": price_list()}, "price_list_rate", 8.4
		)
		above = self.create(self.make_order("10021", self.inland)).items[0]
		self.assertEqual(
			(above.price_list_rate, above.rate, above.margin_type, above.margin_rate_or_amount),
			(8.4, 10, "Amount", 1.6),
		)
		below = self.create(self.make_order("10025", self.inland)).items[1]
		self.assertEqual((below.price_list_rate, below.rate, below.discount_amount), (10, 9.75, 0.25))

	def test_prices_come_from_the_price_list_in_the_settings(self):
		frappe.get_doc(
			{"doctype": "Price List", "price_list_name": "_Test Shop Prices", "selling": 1, "currency": "EUR"}
		).insert()
		self.settings.price_list = "_Test Shop Prices"
		self.settings.save(ignore_permissions=True)
		order = self.make_order("10021", self.inland)
		self.assertIn("_Test Shop Prices", " ".join(refusal_reasons(order)))

		make_price(ITEMS[0], rate=8.4)
		so = self.create(order)
		self.assertEqual(
			(so.selling_price_list, so.items[0].price_list_rate, so.items[0].rate),
			("_Test Shop Prices", 8.4, 10),
		)

	def test_line_at_zero_does_not_take_the_list_price(self):
		order = self.make_order("10021", self.inland)
		order.items[0].update({"amount": 0, "tax_amount": 0})
		order.save(ignore_permissions=True)
		self.assertEqual(build_sales_order(order).items[0].rate, 0)

	def test_gross_order_with_promotion(self):
		"""A Grand Total discount is spread before rounding: the total agrees, the tax may be a cent off."""
		data = _order("10021")
		promotion = copy.deepcopy(data["lineItems"][0])
		promotion.update(
			id="p" * 32,
			type="promotion",
			label="3 € Rabatt",
			payload={},
			quantity=1,
			unitPrice=-3,
			totalPrice=-3,
			price={"calculatedTaxes": [{"tax": -0.48, "taxRate": 19, "price": -3}]},
		)
		data["lineItems"].append(promotion)
		data.update(amountTotal=25.15, amountNet=21.14)
		data["price"]["calculatedTaxes"] = [{"tax": 4.01, "taxRate": 19, "price": 25.15}]
		shop_order._import(data, PAID_IN_SHOP)
		order = frappe.get_doc("Shopware Order", "10021")
		order.customer = self.inland
		order.save(ignore_permissions=True)

		result = self.create(order)
		self.assertEqual([row["label"] for row in result["differences"]], ["Tax Template", "Tax"])
		so = self.create(order, confirmed=True)
		self.assertEqual((so.apply_discount_on, so.discount_amount), ("Grand Total", 3))
		self.assertEqual((so.grand_total, so.total_taxes_and_charges), (25.15, 4.02))

	def test_free_shipping_needs_no_shipping_item(self):
		self.settings.db_set("shipping_item", None)
		order = self.make_order("10021", self.inland, shipping_cost=0, shipping_tax=0)
		self.assertEqual(refusal_reasons(order), [])
		so = self.create(order, confirmed=True)
		self.assertEqual([item.item_code for item in so.items], [ITEMS[0]])

	def test_tax_free_order(self):
		order = self.make_order("10023", self.reverse_charge)
		so = self.create(order)
		self.assertEqual((so.taxes, so.total_taxes_and_charges, so.grand_total), ([], 0, 33.8))

	def test_differently_taxed_customer_needs_confirmation(self):
		order = self.make_order("10027", self.untaxed)
		self.assertEqual(self.differing(order), [("Totals", "Tax"), ("Totals", "Grand Total")])

		result = self.create(order)
		# the tax template row says why
		self.assertEqual(
			[row["label"] for row in result["differences"]], ["Tax Template", "Tax", "Grand Total"]
		)
		self.assertFalse(frappe.db.exists("Sales Order", {"custom_shopware_order": order.name}))
		# the preview leaves no Address behind
		self.assertFalse(frappe.db.exists("Address", {"address_line1": "Rechnungsallee 1"}))

		so = self.create(order, confirmed=True)
		# net rates from the shop's net line totals: 32.55 gross, 5.20 tax
		self.assertEqual((so.total_taxes_and_charges, so.grand_total), (0, 34.2))
		comments = frappe.get_all(
			"Comment", {"reference_doctype": "Shopware Order", "reference_name": order.name}, pluck="content"
		)
		self.assertIn(so.name, comments[0])
		self.assertIn("40,70", comments[0])

	def test_pricing_rule_is_not_applied_down_the_chain(self):
		rule = frappe.get_doc(
			{
				"doctype": "Pricing Rule",
				"title": "_Test Shop 10 %",
				"apply_on": "Item Code",
				"items": [{"item_code": ITEMS[0]}],
				"selling": 1,
				"company": COMPANY,
				"currency": "EUR",
				"rate_or_discount": "Discount Percentage",
				"discount_percentage": 10,
			}
		).insert()
		# the rule applies to an ordinary Sales Order
		plain = frappe.get_doc(
			{
				"doctype": "Sales Order",
				"company": COMPANY,
				"customer": self.inland,
				"delivery_date": frappe.utils.today(),
				"items": [{"item_code": ITEMS[0], "qty": 1, "price_list_rate": 10}],
			}
		).insert()
		self.assertEqual(plain.items[0].discount_percentage, 10)

		so = self.create(self.make_order("10025", self.inland))
		# the flag is copied along anyway; unticked by hand it has to come back
		so.ignore_pricing_rule = 0
		so.save()
		so.submit()
		delivery_note = make_delivery_note(so.name)
		delivery_note.ignore_pricing_rule = 0
		delivery_note.insert()
		delivery_note.submit()
		invoice = make_sales_invoice(so.name)
		invoice.ignore_pricing_rule = 0
		invoice.insert()
		from_delivery_note = make_invoice_from_delivery_note(delivery_note.name)
		from_delivery_note.ignore_pricing_rule = 0
		from_delivery_note.insert()
		for doc in (so, delivery_note, invoice, from_delivery_note):
			with self.subTest(doctype=doc.doctype):
				self.assertEqual((doc.custom_shopware_order, doc.ignore_pricing_rule), ("10025", 1))
				self.assertNotIn(rule.name, doc.items[0].pricing_rules or "")
				self.assertEqual((doc.items[0].rate, doc.items[0].discount_percentage), (8.4, 0))
				self.assertEqual(doc.grand_total, 65.31)

	@ShopwareTestCase.change_settings("Accounts Settings", automatically_fetch_payment_terms=1)
	def test_provider_payment_prints_payment_received(self):
		so = self.create(self.make_order("10031", self.inland))
		self.assertEqual(so.payment_terms_template, PAYPAL)
		so.submit()
		invoice = make_sales_invoice(so.name).insert()
		self.assertEqual(invoice.payment_terms_template, PAYPAL)
		self.assertEqual(invoice.payment_schedule[0].description, PAYPAL_DESCRIPTION)

	@ShopwareTestCase.change_settings("Accounts Settings", automatically_fetch_payment_terms=0)
	def test_payment_terms_reach_the_invoice_through_the_delivery_note(self):
		so = self.create(self.make_order("10031", self.inland))
		so.submit()
		delivery_note = make_delivery_note(so.name).insert()
		delivery_note.submit()
		invoice = make_invoice_from_delivery_note(delivery_note.name).insert()
		self.assertEqual(invoice.payment_terms_template, PAYPAL)
		self.assertEqual(invoice.payment_schedule[0].description, PAYPAL_DESCRIPTION)

	def test_empty_payment_terms_leave_the_customers(self):
		self.settings.payment_methods[0].payment_terms_template = None
		self.settings.save(ignore_permissions=True)
		frappe.db.set_value("Customer", self.inland, "payment_terms", OTHER_TERMS)
		so = self.create(self.make_order("10021", self.inland))
		self.assertEqual(so.payment_terms_template, OTHER_TERMS)

	def test_second_order_of_a_shop_customer_is_prefilled(self):
		first = self.make_order("10021", self.inland)
		self.create(first)
		second = self.make_order("10038")
		self.assertEqual(second.customer, self.inland)
		self.assertEqual(second.items[0].item_code, ITEMS[0])
		# the same lines as the Address the first Sales Order created
		self.assertEqual(second.billing_address, first.billing_address)

	def test_disabled_customer_is_not_prefilled(self):
		self.make_order("10021", self.inland)
		frappe.db.set_value("Customer", self.inland, "disabled", 1)
		self.assertIsNone(self.make_order("10038").customer)

	def test_address_picked_with_the_customer_is_kept(self):
		order = self.make_order("10021")
		picked = make_address(self.inland)
		order.update({"customer": self.inland, "billing_address": picked})
		order.save(ignore_permissions=True)
		self.assertEqual(order.billing_address, picked)
		addresses = address_count(self.inland)

		so = self.create(order, confirmed=True)
		self.assertEqual(so.customer_address, picked)
		# only the shipping Address is new
		self.assertEqual(address_count(self.inland), addresses + 1)

	def test_order_without_shop_customer_id_is_not_prefilled(self):
		for key, number in (("10021", "49221"), ("10038", "49238")):
			data = _order(key)
			data.update(id=number * 4 + "0" * 12, orderNumber=number)
			data["orderCustomer"]["customerId"] = None
			shop_order._import(data, PAID_IN_SHOP)
		frappe.db.set_value("Shopware Order", "49221", "customer", self.inland)
		data = _order("10027")
		data.update(id="5" * 32, orderNumber="49227", orderDateTime="2026-12-02T10:00:00.000+00:00")
		data["orderCustomer"]["customerId"] = None
		shop_order._import(data, PAID_IN_SHOP)
		self.assertIsNone(frappe.db.get_value("Shopware Order", "49227", "customer"))

	def test_disabled_item_is_not_prefilled(self):
		frappe.db.set_value("Item", ITEMS[0], "disabled", 1)
		self.assertIsNone(self.make_order("10021").items[0].item_code)

	def test_item_found_by_product_id_then_by_number(self):
		def item(code, **values):
			return frappe.get_doc(
				{
					"doctype": "Item",
					"item_code": code,
					"item_group": TAXED_GROUP,
					"stock_uom": frappe.db.get_value("UOM", {}, "name"),
					"is_stock_item": 0,
					**values,
				}
			).insert()

		by_code = item("TST-3001", custom_is_shop_item=1)
		by_field = item("TST-3002", custom_is_shop_item=1, custom_shop_product_number="N-3002")
		by_id = item("TST-3003", custom_shopware_id="a9" * 16)
		item("TST-3004", custom_shopware_id="a8" * 16, disabled=1)
		# outside the shop: neither its number nor its code counts
		item("TST-3005", custom_shop_product_number="N-3005")
		order = frappe.get_doc(
			{
				"doctype": "Shopware Order",
				"items": [
					{"product_id": "a9" * 16, "product_number": "N-3002"},
					# imported before the product ID was stored
					{"product_number": "N-3002"},
					{"product_number": "TST-3001"},
					{"product_id": "a8" * 16, "product_number": "TST-3001"},
					{"product_id": "a7" * 16, "product_number": "TST-3999"},
					{"product_number": "N-3005"},
					{"product_number": "TST-3005"},
				],
			}
		)
		prefill(order)
		self.assertEqual(
			[row.item_code for row in order.items],
			[by_id.name, by_field.name, by_code.name, by_code.name, None, None, None],
		)

	def test_guest_order_is_not_prefilled(self):
		self.make_order("10026", self.inland)
		data = _order("10026")
		data.update(id="9" * 32, orderNumber="49226", orderDateTime="2026-12-02T10:00:00.000+00:00")
		# what the shop does for every guest checkout
		data["orderCustomer"]["customerId"] = "8" * 32
		shop_order._import(data, PAID_IN_SHOP)
		self.assertIsNone(frappe.db.get_value("Shopware Order", "49226", "customer"))

	def test_same_recipient_at_the_same_street_shares_the_address(self):
		so = self.create(self.make_order("10021", self.inland))
		self.assertEqual(so.customer_address, so.shipping_address_name)

	def test_address_fields_come_from_the_hooks(self):
		with replaced_hooks(
			shopware_address_fields=[f"{__name__}.county_from_department"], shopware_order_comparison=[]
		):
			order = self.make_order("10027", self.inland)
			so = self.create(order, confirmed=True)
			billing = frappe.get_doc("Address", so.customer_address)
			self.assertEqual(billing.county, "Buchhaltung")
			self.assertEqual(matching_address(order, "billing"), billing.name)

			# the added field decides the match and is compared
			frappe.db.set_value("Address", billing.name, "county", "Zentrale")
			self.assertIsNone(matching_address(order, "billing"))
			rows = {(row["block"], row["label"]): row for row in compare(order, so)}
		county = rows["Billing Address", "County"]
		self.assertEqual(
			(county["shop"], county["erpnext"], county["differs"]), ("Buchhaltung", "Zentrale", True)
		)
		recipient = rows["Billing Address", "Recipient"]
		self.assertEqual((recipient["shop"], recipient["differs"]), (order.billing_company, False))

	def test_the_comparison_hook_changes_the_rows(self):
		order = self.make_order("10021", self.inland)
		so = self.create(order, confirmed=True)
		with replaced_hooks(shopware_order_comparison=[f"{__name__}.without_email_with_note"]):
			rows = compare(order, so)
			differing = get_differences(so.name)
		self.assertNotIn("email", [row["key"] for row in rows])
		self.assertEqual(rows[-1]["key"], "note")
		self.assertIn("note", [row["key"] for row in differing])

	def test_existing_identical_address_is_used(self):
		order = self.make_order("10021")
		address = frappe.get_doc(
			{
				"doctype": "Address",
				"address_title": "Privat",
				"address_line1": order.billing_street.upper() + "  ",
				"pincode": order.billing_postal_code,
				"city": order.billing_city,
				"country": "Germany",
				"links": [{"link_doctype": "Customer", "link_name": self.inland}],
			}
		).insert()
		order.customer = self.inland
		order.save(ignore_permissions=True)
		self.assertEqual((order.billing_address, order.shipping_address), (address.name, address.name))

	def test_create_customer_with_contact(self):
		order = self.make_order("10027")
		group = frappe.get_doc(
			{"doctype": "Customer Group", "customer_group_name": "_Test Shop Group"}
		).insert()
		name = create_customer(
			order.name,
			"Beispiel AG",
			"Company",
			group.name,
			tax_id="DE111111111",
			tax_category=DOMESTIC,
		)
		customer = frappe.get_doc("Customer", name)
		# what the employee typed wins over the shop's VAT ID and the default group
		self.assertEqual(
			(customer.tax_id, customer.tax_category, customer.customer_group),
			("DE111111111", DOMESTIC, group.name),
		)
		self.assertEqual(frappe.db.get_value("Shopware Order", order.name, "customer"), name)
		customer_rows = {row["label"]: row["differs"] for row in get_comparison(order.name)["rows"][:3]}
		self.assertEqual(customer_rows, {"Name": False, "E-Mail": False, "VAT ID": True})
		# an emptied VAT ID field leaves the Customer without one
		second = create_customer(order.name, "Beispiel Zwei AG", "Company", group.name)
		self.assertIsNone(frappe.db.get_value("Customer", second, "tax_id"))

		# a later order with the same e-mail address suggests it, without assigning it
		data = _order("10027")
		data.update(id="7" * 32, orderNumber="49227")
		data["orderCustomer"]["customerId"] = "6" * 32
		shop_order._import(data, PAID_IN_SHOP)
		comparison = get_comparison("49227")
		self.assertIn(name, [s.name for s in comparison["suggestions"]])
		self.assertIsNone(frappe.db.get_value("Shopware Order", "49227", "customer"))

	def test_refusal_reasons(self):
		order = self.make_order("10021", self.inland)
		self.assertEqual(refusal_reasons(order), [])
		cases = {
			"status": {"status": "Rejected"},
			"Customer": {"customer": None},
			"in Assign Items: no Item": {"items": [{**order.items[0].as_dict(), "item_code": None}]},
			"cancelled": {"order_state": "cancelled"},
			"missing from the Shopware Settings": {"payment_method": "payment_cashpayment"},
			"not paid or authorized": {
				"payment_method": "swag_paypal_paypal",
				"payment_state": "unconfirmed",
				"payment_state_name": "Unbestätigt",
			},
		}
		for words, values in cases.items():
			with self.subTest(words=words):
				changed = frappe.copy_doc(order)
				changed.update(values)
				self.assertTrue(any(words in reason for reason in refusal_reasons(changed)))

		frappe.db.delete("Item Price", {"item_code": ITEMS[0]})
		self.assertTrue(any("exactly one price" in reason for reason in refusal_reasons(order)))
		make_price(ITEMS[0])
		item = frappe.get_doc("Item", ITEMS[0])
		item.append("uoms", {"uom": PACK, "conversion_factor": 100})
		item.save()
		make_price(ITEMS[0], PACK)
		self.assertTrue(any("exactly one price" in reason for reason in refusal_reasons(order)))

		self.settings.db_set("shipping_item", None)
		self.assertTrue(any("Shipping Item" in reason for reason in refusal_reasons(order)))
		with self.assertRaisesRegex(frappe.ValidationError, "Shipping Item"):
			create_sales_order(order.name)

	def test_link_to_the_shopware_order_cannot_change(self):
		so = self.create(self.make_order("10021", self.inland))
		so.custom_shopware_order = None
		with self.assertRaisesRegex(frappe.ValidationError, "cannot be changed"):
			so.save()

		rejected = self.make_order("10025", self.inland)
		reject(rejected.name, "Test")
		so.reload()
		so.custom_shopware_order = rejected.name
		with self.assertRaisesRegex(frappe.ValidationError, "cannot be changed"):
			so.save()

	def test_whitelisted_methods_need_access_to_the_order(self):
		order = self.make_order("10021", self.inland)
		frappe.set_user(OUTSIDER)
		for call in (
			lambda: get_comparison(order.name),
			lambda: create_sales_order(order.name),
			lambda: reject(order.name, "Test"),
			lambda: create_customer(order.name, "Fremd", "Company", "All Customer Groups"),
		):
			with self.assertRaises(frappe.PermissionError):
				call()

	def test_comparison_needs_access_to_the_sales_order(self):
		order = self.make_order("10021", self.inland)
		self.create(order)
		frappe.get_doc(
			{
				"doctype": "User Permission",
				"user": SALES_USER,
				"allow": "Customer",
				"for_value": self.untaxed,
				"apply_to_all_doctypes": 0,
				"applicable_for": "Sales Order",
			}
		).insert()
		frappe.set_user(SALES_USER)
		with self.assertRaises(frappe.PermissionError):
			get_comparison(order.name)

	def test_second_active_sales_order_is_refused(self):
		so = self.create(self.make_order("10021", self.inland))
		with self.assertRaisesRegex(frappe.ValidationError, "already has a Sales Order"):
			frappe.copy_doc(so).insert()

	def test_status_of_a_concurrent_creation_refuses_another_sales_order(self):
		"""Its Sales Order is not visible yet, its status after the lock wait is."""
		order = self.make_order("10021", self.inland)
		frappe.db.set_value("Shopware Order", order.name, "status", "Sales Order Created")
		with self.assertRaisesRegex(frappe.ValidationError, "already has a Sales Order"):
			build_sales_order(order).insert()

	def test_changed_draft_shows_as_difference(self):
		order = self.make_order("10021", self.inland)
		so = self.create(order)
		so.items[0].qty = 3
		so.items[0].rate = 9
		so.save()
		self.assertEqual(
			[label for _block, label in self.differing(order)],
			["Line 1", "Tax", "Grand Total"],
		)

	def test_differences_asked_before_submitting_are_the_marked_rows(self):
		order = self.make_order("10021", self.inland)
		so = self.create(order)
		so.items[0].qty = 3
		so.save()
		differences = get_differences(so.name)
		self.assertIn("Line 1", [row["label"] for row in differences])
		self.assertEqual(differences, [row for row in get_comparison(order.name)["rows"] if row["differs"]])

	def test_shop_changes_while_a_sales_order_exists(self):
		order = self.make_order("10036_before_cancel", self.inland)
		so = self.create(order)
		cancelled = _order("10036")
		cancelled["transactions"][0]["paymentMethod"]["technicalName"] = "payment_prepayment"
		shop_order._refresh(order.name, cancelled, PAID_IN_SHOP)

		self.assertEqual(frappe.db.get_value("Shopware Order", order.name, "status"), "Sales Order Created")
		comments = frappe.get_all(
			"Comment", {"reference_doctype": "Sales Order", "reference_name": so.name}, pluck="content"
		)
		self.assertEqual(len(comments), 2)
		self.assertEqual(len(get_comparison(order.name)["warnings"]), 2)

	def test_switch_to_a_method_with_the_customers_terms(self):
		order = self.make_order("10031", self.inland)
		self.create(order)
		self.settings.payment_methods[0].payment_terms_template = None
		self.settings.save(ignore_permissions=True)
		switched = _order("10031")
		switched["transactions"][0]["paymentMethod"].update(
			technicalName="payment_invoicepayment", name="Rechnung"
		)
		shop_order._refresh(order.name, switched, PAID_IN_SHOP)

		comparison = get_comparison(order.name)
		payment = next(row for row in comparison["rows"] if row["label"] == "Payment Terms")
		self.assertTrue(payment["differs"])
		self.assertEqual(len(comparison["warnings"]), 1)

	def test_status_follows_the_sales_order(self):
		order = self.make_order("10021", self.inland)
		so = self.create(order)
		self.assertEqual(status(order), ("Sales Order Created", so.name))

		so.submit()
		self.assertEqual(status(order), ("Confirmed", so.name))
		update_status("Closed", so.name)
		self.assertEqual(status(order), ("Completed", so.name))
		update_status("Draft", so.name)
		self.assertEqual(status(order), ("Confirmed", so.name))

		make_delivery_note(so.name).submit()
		self.assertEqual(status(order), ("Completed", so.name))

	def test_cancel_amend_and_create_again(self):
		order = self.make_order("10021", self.inland)
		so = self.create(order)
		so.submit()
		so.reload()
		so.cancel()
		self.assertEqual(status(order), ("New", None))

		amended = frappe.copy_doc(so)
		amended.update({"docstatus": 0, "amended_from": so.name})
		amended.insert()
		self.assertEqual(amended.custom_shopware_order, order.name)
		self.assertEqual(status(order), ("Sales Order Created", amended.name))

		frappe.delete_doc("Sales Order", amended.name)
		self.assertEqual(status(order), ("New", None))
		again = self.create(order)
		self.assertEqual(status(order), ("Sales Order Created", again.name))

	def test_delete_correct_and_create_again(self):
		order = self.make_order("10021", self.inland)
		so = self.create(order)
		addresses = address_count(self.inland)

		frappe.delete_doc("Sales Order", so.name)
		order.reload()
		self.assertEqual(status(order), ("New", None))
		# the mapping is editable again, and keeps what the Sales Order had
		self.assertEqual(order.customer, self.inland)
		self.create(order)
		self.assertEqual(address_count(self.inland), addresses)

		frappe.delete_doc("Sales Order", status(order)[1])
		order.reload()
		order.customer = self.untaxed
		order.save(ignore_permissions=True)
		self.assertEqual(self.create(order, confirmed=True).customer, self.untaxed)

	def test_form_deletes_a_draft_without_touching_the_shop_order(self):
		"""The form's Delete offers to delete every document linking to the draft first."""
		order = self.make_order("10021", self.inland)
		so = self.create(order)
		self.assertEqual(get_linked_docs_to_delete("Sales Order", so.name)["docs"], [])

	def test_comparison_without_customer_shows_the_shop_side(self):
		order = self.make_order("10025")
		comparison = get_comparison(order.name)
		self.assertIn("Rabatt Handel GmbH", [row["shop"] for row in comparison["rows"]])
		self.assertFalse(any(row["erpnext"] or row["differs"] for row in comparison["rows"]))
		# empty on both sides
		self.assertNotIn("Additional Lines", [row["label"] for row in comparison["rows"]])
		self.assertIn("as sent by the shop", comparison["basis"])

	def test_country_in_the_users_language_compared_by_code(self):
		order = self.make_order("10023", self.reverse_charge)
		countries = [row for row in get_comparison(order.name)["rows"] if row["label"] == "Country"]
		self.assertEqual(
			[(row["shop"], row["erpnext"], row["differs"]) for row in countries],
			[("Austria", "Austria", False)] * 2,
		)

	def test_deleted_sales_order_of_a_shop_cancelled_order(self):
		order = self.make_order("10036_before_cancel", self.inland)
		so = self.create(order)
		shop_order._refresh(order.name, _order("10036"), PAID_IN_SHOP)
		frappe.delete_doc("Sales Order", so.name)
		self.assertEqual(status(order), ("Cancelled in Shop", None))

	def test_customer_corrected_on_the_draft_is_mirrored(self):
		order = self.make_order("10021", self.inland)
		so = self.create(order)
		so.customer = self.untaxed
		so.customer_address = so.shipping_address_name = make_address(self.untaxed)
		so.save()
		order.reload()
		self.assertEqual((order.customer, order.billing_address), (self.untaxed, so.customer_address))
		self.assertEqual(self.make_order("10038").customer, self.untaxed)

	def test_reject(self):
		order = self.make_order("10021", self.inland)
		with self.assertRaisesRegex(frappe.ValidationError, "reason"):
			reject(order.name, "  ")
		reject(order.name, "Testbestellung")
		order.reload()
		self.assertEqual((order.status, order.reject_reason), ("Rejected", "Testbestellung"))

		# the reason stays the first one
		with self.assertRaisesRegex(frappe.ValidationError, "cannot be rejected"):
			reject(order.name, "zweiter Grund")
		with self.assertRaisesRegex(frappe.ValidationError, "new order"):
			create_customer(order.name, "Abgelehnt", "Company", "All Customer Groups")

		other = self.make_order("10025", self.inland)
		self.create(other)
		with self.assertRaisesRegex(frappe.ValidationError, "cannot be rejected"):
			reject(other.name, "zu spät")
		with self.assertRaisesRegex(frappe.ValidationError, "new order"):
			create_customer(other.name, "Verknüpft", "Company", "All Customer Groups")

	def test_sales_user_may_change_only_the_mapping(self):
		order = self.make_order("10021")
		frappe.set_user(SALES_USER)

		def save(**values):
			doc = frappe.get_doc("Shopware Order", order.name).as_dict()
			doc.update(values)
			savedocs(frappe.as_json(doc), "Save")

		save(customer=self.inland, items=[{**order.items[0].as_dict(), "item_code": ITEMS[1]}])
		self.assertEqual(frappe.db.get_value("Shopware Order", order.name, "customer"), self.inland)

		with self.assertRaisesRegex(frappe.ValidationError, "E-Mail"):
			save(email="other@example.com")
		with self.assertRaisesRegex(frappe.ValidationError, "Items"):
			save(items=[])
		with self.assertRaisesRegex(frappe.ValidationError, "Unit Price"):
			save(items=[{**order.items[0].as_dict(), "unit_price": 1}])

		frappe.set_user("Administrator")
		self.create(order)
		frappe.set_user(SALES_USER)
		with self.assertRaisesRegex(frappe.ValidationError, "once a Sales Order exists"):
			save(customer=self.untaxed)


def status(order) -> tuple:
	so = current_sales_order(order.name)
	return frappe.db.get_value("Shopware Order", order.name, "status"), so and so.name


def price_list() -> str:
	# on a fresh site the settings are empty until the first `setUp`
	return frappe.get_single("Shopware Settings").price_list or "Standard Selling"


def make_price(item_code: str, uom: str | None = None, rate: float = 10):
	frappe.get_doc(
		{
			"doctype": "Item Price",
			"item_code": item_code,
			"price_list": price_list(),
			"uom": uom or frappe.db.get_value("Item", item_code, "stock_uom"),
			"price_list_rate": rate,
		}
	).insert()


def address_count(customer: str) -> int:
	return len(frappe.get_all("Address", [["Dynamic Link", "link_name", "=", customer]]))


def make_address(customer: str) -> str:
	return (
		frappe.get_doc(
			{
				"doctype": "Address",
				"address_title": "Korrektur",
				"address_line1": "Korrekturweg 1",
				"city": "Berlin",
				"country": "Germany",
				"links": [{"link_doctype": "Customer", "link_name": customer}],
			}
		)
		.insert()
		.name
	)
