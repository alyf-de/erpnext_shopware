from unittest.mock import patch

import frappe
from frappe.permissions import add_user_permission

from erpnext_shopware.shopware.tests.test_shopware import (
	ShopwareTestCase,
	_make_attribute,
	_make_shop_item,
	_make_translation,
)
from erpnext_shopware.shopware.translation_overview import get_texts


def _texts(**filters):
	return [
		(row["document"], row["fieldname"], row["source_text"], row["translations"])
		for row in get_texts(**filters)["rows"]
	]


class TestTranslationOverview(ShopwareTestCase):
	def setUp(self):
		super().setUp()
		self.item = _make_shop_item(
			"TST-1001",
			item_name="Übersichtsartikel",
			description='<div class="ql-editor read-mode"><p>Eine <b>lange</b> Beschreibung</p></div>',
			custom_shop_meta_title="Titel",
		)
		_make_translation(self.item, "item_name", "en", "Overview item")
		_make_translation(self.item, "item_name", "fr", "Article")
		_make_translation(self.item, "description", "en", "<p>A <b>long</b> description</p>")
		_make_shop_item(
			"TST-1002",
			item_name="Zweiter Übersichtsartikel",
			description='<div class="ql-editor read-mode"><p><br></p></div>',
		)
		_make_shop_item("TST-1003", item_name="Kein Shopartikel", custom_is_shop_item=0)

	def test_one_row_per_text_with_a_column_per_language(self):
		result = get_texts(search="TST-10")
		self.assertEqual(result["languages"], ["en", "fr"])
		self.assertIn(
			{"doctype": "Shop Category", "fieldname": "category_name", "label": "Category Name"},
			result["fields"],
		)
		self.assertEqual(
			_texts(search="TST-10"),
			[
				("TST-1001", "item_name", "Übersichtsartikel", {"en": "Overview item", "fr": "Article"}),
				# of a Text Editor the plain text, an empty one is no text
				(
					"TST-1001",
					"description",
					"Eine lange Beschreibung",
					{"en": "A long description", "fr": ""},
				),
				("TST-1001", "custom_shop_meta_title", "Titel", {"en": None, "fr": None}),
				("TST-1002", "item_name", "Zweiter Übersichtsartikel", {"en": None, "fr": None}),
			],
		)
		row = result["rows"][0]
		self.assertEqual(
			(row["doctype"], row["title"], row["label"], row["fieldtype"]),
			("Item", "Übersichtsartikel", "Item Name", "Data"),
		)

	def test_filters(self):
		self.assertEqual(
			[row[:2] for row in _texts(doctype="Item", fieldname="item_name", search="übersichtsartikel")],
			[("TST-1001", "item_name"), ("TST-1002", "item_name")],
		)
		self.assertEqual(_texts(doctype="Shop Category", search="TST-10"), [])

		self.assertEqual(
			[row[:2] for row in _texts(search="TST-10", missing="any")],
			[
				("TST-1001", "description"),
				("TST-1001", "custom_shop_meta_title"),
				("TST-1002", "item_name"),
			],
		)
		self.assertEqual(
			[row[:2] for row in _texts(search="TST-10", missing="en")],
			[("TST-1001", "custom_shop_meta_title"), ("TST-1002", "item_name")],
		)

	def test_the_values_of_an_attribute_belong_to_it(self):
		colour = _make_attribute("_Test Übersichtsfarbe", "rot")
		red = colour.item_attribute_values[0]
		_make_translation(red, "attribute_value", "fr", "rouge")
		rows = get_texts(doctype="Item Attribute", search="Übersichtsfarbe")["rows"]
		self.assertEqual(
			[(row["document"], row["reference_doctype"], row["reference_name"]) for row in rows],
			[
				(colour.name, "Item Attribute", colour.name),
				(colour.name, "Item Attribute Value", red.name),
			],
		)
		self.assertEqual(rows[1]["translations"], {"en": None, "fr": "rouge"})

	def test_pages(self):
		with patch("erpnext_shopware.shopware.translation_overview.PAGE_LENGTH", 3):
			first = get_texts(search="TST-10")
			second = get_texts(search="TST-10", start=3)
		self.assertEqual(len(first["rows"]), 3)
		self.assertTrue(first["has_more"])
		self.assertEqual([row["document"] for row in second["rows"]], ["TST-1002"])
		self.assertFalse(second["has_more"])

	def test_languages_come_from_the_settings(self):
		self.settings.append("languages", {"language": "es", "locale": "es-ES"})
		self.settings.save()
		result = get_texts(search="TST-1001", fieldname="item_name", missing="any")
		self.assertEqual(result["languages"], ["en", "fr", "es"])
		self.assertEqual(
			result["rows"][0]["translations"], {"en": "Overview item", "fr": "Article", "es": None}
		)

	def test_nothing_is_missing_without_a_language_to_translate_into(self):
		self.settings.languages = [row for row in self.settings.languages if row.is_default]
		self.settings.save()
		self.assertEqual(get_texts(search="TST-10", missing="any")["rows"], [])

	def test_the_excerpt_shows_special_characters_as_text(self):
		self.item.description = "<p>Text &amp; Bild&nbsp;Ton</p>"
		self.item.save()
		rows = _texts(search="TST-1001", fieldname="description")
		self.assertEqual(rows[0][2], "Text & Bild Ton")

	def test_a_merged_item_leaves_its_translations_behind(self):
		other = frappe.get_doc("Item", "TST-1002")
		_make_translation(other, "item_name", "en", "Second overview item")
		frappe.rename_doc("Item", other.name, self.item.name, merge=True)
		self.assertEqual(
			frappe.get_all(
				"Shopware Translation",
				{"reference_name": self.item.name, "fieldname": "item_name", "language": "en"},
				pluck="translation",
			),
			["Overview item"],
		)

	def test_only_the_items_the_user_may_read(self):
		user = "shopware-overview-items@example.com"
		frappe.get_doc(
			{
				"doctype": "User",
				"email": user,
				"first_name": "Items",
				"send_welcome_email": 0,
				"roles": [{"role": "Item Manager"}],
			}
		).insert(ignore_permissions=True)
		add_user_permission("Item", self.item.name, user)
		frappe.set_user(user)
		self.addCleanup(frappe.set_user, "Administrator")
		self.assertEqual({row["document"] for row in get_texts(doctype="Item")["rows"]}, {self.item.name})

	def test_only_who_reads_translations(self):
		user = "shopware-overview-sales@example.com"
		frappe.get_doc(
			{
				"doctype": "User",
				"email": user,
				"first_name": "Sales",
				"send_welcome_email": 0,
				"roles": [{"role": "Sales User"}],
			}
		).insert(ignore_permissions=True)
		frappe.set_user(user)
		self.addCleanup(frappe.set_user, "Administrator")
		self.assertRaises(frappe.PermissionError, get_texts)
