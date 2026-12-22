"""Records the shop tests share: a German company, sales taxes, payment terms and customers."""

import frappe

COMPANY = "_Test Shopware Company"
ABBR = "TSWC"

DOMESTIC = "_Test Shop Domestic"
REVERSE_CHARGE = "_Test Shop Reverse Charge"
# Item Group whose Items carry 19 % for a domestic customer
TAXED_GROUP = "_Test Shop Taxed"

INVOICE_TERMS = "_Test Shop 14 Days"
OTHER_TERMS = "_Test Shop 30 Days"
PREPAYMENT = "_Test Shop Prepayment"
PAYPAL = "_Test Shop PayPal"
PAYPAL_DESCRIPTION = "Payment received (PayPal)"

# (template and its single term, credit days, mode of payment, printed description)
PAYMENT_TERMS = (
	(INVOICE_TERMS, 14, None, "14 days net"),
	(OTHER_TERMS, 30, None, "30 days net"),
	(PREPAYMENT, 0, PREPAYMENT, "Payable before delivery"),
	(PAYPAL, 0, PAYPAL, PAYPAL_DESCRIPTION),
)


def make_company():
	"""On SKR03, for which ERPNext creates the Item Tax Templates "19 %" and "7 %" and the sales
	templates the Tax Rules below point at."""
	if frappe.db.exists("Company", COMPANY):
		return

	frappe.get_doc(
		{
			"doctype": "Company",
			"company_name": COMPANY,
			"abbr": ABBR,
			"country": "Germany",
			"default_currency": "EUR",
			"chart_of_accounts": "SKR03 mit Kontonummern",
		}
	).insert()


def make_sales_taxes():
	"""A Tax Rule per Tax Category: domestic customers get 19 % on `TAXED_GROUP`, reverse charge none."""
	make_company()
	rules = (
		(DOMESTIC, "Lieferung oder sonstige Leistung im Inland"),
		(REVERSE_CHARGE, "Lieferung an Unternehmen in der EU"),
	)
	for category, template in rules:
		if not frappe.db.exists("Tax Category", category):
			frappe.get_doc({"doctype": "Tax Category", "title": category}).insert()
		if frappe.db.exists("Tax Rule", {"company": COMPANY, "tax_category": category}):
			continue

		# without it `insert()` narrows the rule down with the Global Defaults
		in_import = frappe.flags.in_import
		frappe.flags.in_import = True
		try:
			frappe.get_doc(
				{
					"doctype": "Tax Rule",
					"tax_type": "Sales",
					"tax_category": category,
					"sales_tax_template": f"{template} - {ABBR}",
					"company": COMPANY,
				}
			).insert()
		finally:
			frappe.flags.in_import = in_import

	if not frappe.db.exists("Item Group", TAXED_GROUP):
		frappe.get_doc(
			{
				"doctype": "Item Group",
				"item_group_name": TAXED_GROUP,
				"parent_item_group": "All Item Groups",
				"taxes": [{"item_tax_template": f"19 % - {ABBR}", "tax_category": DOMESTIC}],
			}
		).insert()

	# the domestic template's rows carry 0 %, the Item Tax Template supplies the rate
	frappe.db.set_single_value(
		"Accounts Settings",
		{"add_taxes_from_item_tax_template": 0, "add_taxes_from_taxes_and_charges_template": 1},
	)


def make_payment_terms():
	for name, days, mode, description in PAYMENT_TERMS:
		if mode and not frappe.db.exists("Mode of Payment", mode):
			frappe.get_doc(
				{"doctype": "Mode of Payment", "mode_of_payment": mode, "type": "General"}
			).insert()
		if not frappe.db.exists("Payment Term", name):
			frappe.get_doc(
				{
					"doctype": "Payment Term",
					"payment_term_name": name,
					"invoice_portion": 100,
					"due_date_based_on": "Day(s) after invoice date",
					"credit_days": days,
					"mode_of_payment": mode,
					"description": description,
				}
			).insert()
		if not frappe.db.exists("Payment Terms Template", name):
			frappe.get_doc(
				{
					"doctype": "Payment Terms Template",
					"template_name": name,
					"terms": [{"payment_term": name}],
				}
			).insert()


def customer_named(name: str) -> str | None:
	"""The Customer's document name, which is its name only if Customers are named by Customer Name."""
	return frappe.db.get_value("Customer", {"customer_name": name})


def make_customer(name: str, country: str, tax_category: str | None, tax_id: str | None = None) -> str:
	"""A Customer with a primary billing Address in `country`; returns its document name."""
	docname = customer_named(name)
	if not docname:
		docname = (
			frappe.get_doc(
				{
					"doctype": "Customer",
					"customer_name": name,
					"customer_group": frappe.db.get_value("Customer Group", {"is_group": 0}),
					"tax_category": tax_category,
					"tax_id": tax_id,
				}
			)
			.insert()
			.name
		)

	if not frappe.db.exists("Address", {"address_title": name}):
		frappe.get_doc(
			{
				"doctype": "Address",
				"address_title": name,
				"address_type": "Billing",
				"address_line1": "Teststraße 1",
				"city": "Teststadt",
				"country": country,
				"is_primary_address": 1,
				"links": [{"link_doctype": "Customer", "link_name": docname}],
			}
		).insert()

	return docname
