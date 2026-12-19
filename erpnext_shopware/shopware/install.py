"""Installs the Custom Fields of the Shopware integration and the Property Setter they need."""

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
from frappe.custom.doctype.property_setter.property_setter import make_property_setter
from frappe.utils import now_datetime

from erpnext_shopware.shopware.custom_fields import get_custom_fields


def make_custom_fields():
	"""Create or update the declared fields; also on every migrate, so the code stays the source."""
	create_custom_fields(get_custom_fields(), ignore_validate=True)
	# Custom Field has no column for it; the description sits behind an info icon
	make_property_setter("Item", "custom_shop_product_number", "show_description_on_click", 1, "Check")


def before_tests():
	"""CI installs a bare site: finish the setup wizard there."""
	if frappe.get_all("Company", limit=1):
		return

	from frappe.desk.page.setup_wizard.setup_wizard import setup_complete

	year = now_datetime().year
	setup_complete(
		{
			"currency": "EUR",
			"full_name": "Test User",
			"company_name": "Test Company",
			"company_abbr": "TC",
			"timezone": "Europe/Berlin",
			"country": "Germany",
			"language": "english",
			"fy_start_date": f"{year}-01-01",
			"fy_end_date": f"{year}-12-31",
			"email": "test@example.com",
			"password": "test",
		}
	)
	frappe.db.commit()  # nosemgrep
