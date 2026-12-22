import frappe
from frappe.desk.doctype.dock.dock import get_app_entry_set
from frappe.desk.doctype.number_card.number_card import get_result
from frappe.tests import IntegrationTestCase

from erpnext_shopware.shopware.tests.test_shopware import _make_shop_item


def _make_user(*roles: str) -> str:
	user = frappe.get_doc(
		{
			"doctype": "User",
			"email": f"{frappe.generate_hash(length=8)}@example.com",
			"first_name": "Test",
			"send_welcome_email": 0,
			"roles": [{"role": role} for role in roles],
		}
	)
	return user.insert(ignore_permissions=True).name


class TestShopwareNavigation(IntegrationTestCase):
	def sees_dock_entry(self, user: str) -> bool:
		with self.set_user(user):
			return ("Workspace", "Shopware") in [
				(entry["link_type"], entry["link_to"]) for entry in get_app_entry_set("erpnext")
			]

	def test_only_shop_roles_see_the_dock_entry(self):
		stock_user = _make_user("Stock User")
		self.assertTrue(frappe.has_permission("Item", user=stock_user))
		self.assertFalse(self.sees_dock_entry(stock_user))
		for role in ("Sales User", "Sales Manager", "Item Manager", "System Manager"):
			with self.subTest(role):
				self.assertTrue(self.sees_dock_entry(_make_user(role)))

	def count(self, card: str, documents: list[str]) -> int:
		card = frappe.get_doc("Number Card", card)
		only_these = [card.document_type, "name", "in", documents]
		return get_result(card, [*frappe.parse_json(card.filters_json), only_these])

	def test_error_cards_count_only_documents_with_an_error(self):
		items = [_make_shop_item(f"TST-NAV-{number}").name for number in range(3)]
		orders = [
			frappe.get_doc(
				{
					"doctype": "Shopware Order",
					"order_number": f"TST-NAV-{number}",
					"shopware_id": frappe.generate_hash(length=32),
				}
			)
			.insert(ignore_permissions=True)
			.name
			for number in range(3)
		]
		cards = (
			("Shop Item Transfer Errors", items, "custom_shop_sync_error"),
			("Shop Stock Transfer Errors", items, "custom_shop_stock_error"),
			("Shop Order Import Errors", orders, "sync_error"),
			("Shop Order Status Errors", orders, "status_error"),
		)
		for card, documents, fieldname in cards:
			with self.subTest(card):
				doctype = frappe.db.get_value("Number Card", card, "document_type")
				for name, value in zip(documents, ("No price", "", None), strict=True):
					frappe.db.set_value(doctype, name, fieldname, value)
				self.assertEqual(self.count(card, documents), 1)

		# a finished order keeps its error, but nobody has to act on it
		frappe.db.set_value("Shopware Order", orders[0], "status", "Rejected")
		self.assertEqual(self.count("Shop Order Import Errors", orders), 0)
