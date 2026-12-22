import csv
import io
import json
from unittest.mock import patch

import frappe
import requests
from frappe.deferred_insert import queue_prefix
from frappe.desk.notifications import get_open_count
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, today

from erpnext_shopware.shopware import client
from erpnext_shopware.shopware.link import link_products
from erpnext_shopware.shopware.product import (
	build_payloads,
	compare,
	push,
	queued_push,
	scheduled_push,
	transfer_item,
)
from erpnext_shopware.shopware.tests.utils import make_customer, make_sales_taxes
from erpnext_shopware.shopware.translation import get_rows, save_rows

EN, FR, DE, ES = "e" * 32, "f" * 32, "d" * 32, "5" * 32
CHANNEL, OTHER_CHANNEL = "c" * 32, "c0" * 16
TAX_19, TAX_7, DELIVERY_TIME, EUR = "19" * 16, "07" * 16, "13" * 16, "e0" * 16
LOG_QUEUE = f"{queue_prefix}Integration Request"


def _response(status: int, body) -> requests.Response:
	response = requests.Response()
	response.status_code = status
	response._content = json.dumps(body).encode()
	return response


class FakeShop:
	"""Stands in for `client._send`: answers by path and records every request."""

	def __init__(self, products=(), token_status=200, rejected=(), groups=()):
		self.products = list(products)
		self.groups = list(groups)
		self.token_status = token_status
		self.rejected = set(rejected)
		self.calls = []
		self.expired = set()
		self.delivery_times = [{"id": DELIVERY_TIME, "name": "1-3 Tage"}]

	def __call__(self, method, url, json=None, headers=None, data=None):
		path = url.split("/api/", 1)[1]
		self.calls.append((method, path, json))
		if path == "oauth/token":
			if self.token_status != 200:
				return _response(self.token_status, {"errors": [{"detail": "Access key is invalid."}]})
			return _response(200, {"access_token": f"token-{len(self.calls)}"})
		if headers["Authorization"].removeprefix("Bearer ") in self.expired:
			return _response(401, {"errors": [{"detail": "expired"}]})
		if path == "_info/version":
			return _response(200, {"version": "6.7.16.1"})
		if path == "search/sales-channel":
			found = json["ids"] == [CHANNEL]
			return _response(200, {"data": [{"name": "Test Channel"}] if found else []})
		if path == "search/language":
			ids = {"de-DE": DE, "en-GB": EN, "fr-FR": FR, "es-ES": ES}
			return _response(200, {"data": [{"id": ids[json["filter"][0]["value"]]}]})
		if path == "search/tax":
			return _response(200, {"data": [{"id": TAX_19, "taxRate": 19}, {"id": TAX_7, "taxRate": 7}]})
		if path == "search/delivery-time":
			return _response(200, {"data": self.delivery_times})
		if path == "search/currency":
			return _response(200, {"data": [{"id": EUR}] if json["filter"][0]["value"] == "EUR" else []})
		if path == "search/product":
			if "ids" in json:
				# as the shop does: every requested row, whatever limit and page say
				assert json.get("page", 1) < 10, "endless paging"
				return _response(200, {"data": [p for p in self.products if p["id"] in json["ids"]]})
			rows = self.products
			for condition in json.get("filter", []):
				values = {value.casefold() for value in condition["value"]}
				rows = [p for p in rows if p[condition["field"]].casefold() in values]
			start = (json["page"] - 1) * json["limit"]
			return _response(200, {"data": rows[start : start + json["limit"]]})
		if path == "search/property-group":
			start = (json["page"] - 1) * json["limit"]
			return _response(200, {"data": self.groups[start : start + json["limit"]]})
		if path == "_action/sync":
			if any(row.get("id") in self.rejected for operation in json for row in operation["payload"]):
				error = {"detail": "This value should not be blank.", "source": {"pointer": "/0/name"}}
				return _response(400, {"errors": [error]})
			return _response(200, {})
		raise AssertionError(f"unexpected request {method} {path}")

	def paths(self):
		return [path for _method, path, _json in self.calls]

	def syncs(self):
		return [json for _method, path, json in self.calls if path == "_action/sync"]


def _product(
	number,
	id,
	parent_id=None,
	child_count=0,
	properties=(),
	options=(),
	cross_sellings=(),
	media=(),
	cover_id=None,
	**texts,
):
	"""`texts` like `en_name="..."`; a German row is always there, as in the shop."""
	translations = [{"languageId": DE, "name": "Deutscher Name", "description": "<p>Deutsch</p>"}]
	for lang, language_id in (("en", EN), ("fr", FR)):
		name, description = texts.get(f"{lang}_name"), texts.get(f"{lang}_description")
		if name or description:
			translations.append({"languageId": language_id, "name": name, "description": description})
	return {
		"id": id,
		"productNumber": number,
		"parentId": parent_id,
		"childCount": child_count,
		"translations": translations,
		"properties": [{"id": option_id} for option_id in properties],
		"options": [{"id": option_id} for option_id in options],
		"crossSellings": list(cross_sellings),
		"media": list(media),
		"coverId": cover_id,
	}


def replaced_hooks(**hooks):
	"""`frappe.get_hooks` with the given hooks replaced."""
	get_hooks = frappe.get_hooks
	return patch.object(
		frappe,
		"get_hooks",
		lambda hook=None, *args, **kwargs: hooks[hook] if hook in hooks else get_hooks(hook, *args, **kwargs),
	)


def _make_shop_item(code, **values):
	return frappe.get_doc(
		{
			"doctype": "Item",
			"item_code": code,
			"item_name": "Testartikel",
			"item_group": frappe.db.get_value("Item Group", {"is_group": 0}, "name"),
			"stock_uom": frappe.db.get_value("UOM", {}, "name"),
			"is_stock_item": 0,
			"custom_is_shop_item": 1,
			**values,
		}
	).insert(ignore_permissions=True)


def _make_attribute(name, *values, **fields):
	"""`values` as text, or as dicts of Item Attribute Value fields."""
	rows = [{"attribute_value": value} if isinstance(value, str) else value for value in values]
	return frappe.get_doc(
		{
			"doctype": "Item Attribute",
			"attribute_name": name,
			"item_attribute_values": [{"abbr": row["attribute_value"].upper(), **row} for row in rows],
			**fields,
		}
	).insert(ignore_permissions=True)


def _names(de, en, fr):
	"""Shop translations; a language without a row has none."""
	return [
		{"languageId": language, "name": name} for language, name in ((DE, de), (EN, en), (FR, fr)) if name
	]


def _group(id, names, options):
	return {"id": id, "translations": _names(*names), "options": options}


def _option(id, names):
	return {"id": id, "translations": _names(*names)}


def _group_id(attribute):
	creation = frappe.db.get_value("Item Attribute", attribute.name, "creation")
	return client.shopware_id("property_group", f"{attribute.name}:{creation}")


def _option_id(attribute, value):
	row = frappe.db.get_value("Item Attribute Value", {"parent": attribute.name, "attribute_value": value})
	return client.shopware_id("property_group_option", row)


def _make_translation(doc, fieldname, language, translation):
	return frappe.get_doc(
		{
			"doctype": "Shopware Translation",
			"reference_doctype": doc.doctype,
			"reference_name": doc.name,
			"fieldname": fieldname,
			"language": language,
			"translation": translation,
		}
	).insert(ignore_permissions=True)


def _translations(*docs):
	return {
		(row.reference_doctype, row.reference_name, row.fieldname, row.language): row.translation
		for row in frappe.get_all(
			"Shopware Translation",
			{"reference_name": ("in", [doc.name for doc in docs])},
			["reference_doctype", "reference_name", "fieldname", "language", "translation"],
		)
	}


class ShopwareTestCase(IntegrationTestCase):
	def setUp(self):
		frappe.db.savepoint("shopware")
		# the integration as it ships, without what other installed apps hook into it
		hooks = replaced_hooks(
			shopware_product_payloads=[], shopware_address_fields=[], shopware_order_comparison=[]
		)
		hooks.start()
		self.addCleanup(hooks.stop)
		settings = frappe.get_single("Shopware Settings")
		settings.update(
			{
				"enabled": 1,
				"push_products": 0,
				"shop_url": "https://shop.example/",
				"access_key_id": "key",
				"secret": "secret",
				"sales_channel_id": CHANNEL,
				"price_list": "Standard Selling",
				"maintain_images": 1,
				"maintain_cross_selling": 1,
				"maintain_categories": 1,
				"maintain_properties": 1,
				"maintain_texts": 1,
				# ticked only by the tests of the category tree: it adds requests to every full transfer
				"maintain_category_tree": 0,
				"taxes": [{"tax_rate": 19}],
				"languages": [
					{"language": "de", "locale": "de-DE", "is_default": 1},
					{"language": "en", "locale": "en-GB"},
					{"language": "fr", "locale": "fr-FR"},
				],
			}
		)
		settings.save(ignore_permissions=True)
		self.settings = settings
		if not frappe.db.exists("Shopware Delivery Time", "1-3 Tage"):
			frappe.get_doc({"doctype": "Shopware Delivery Time", "delivery_time_name": "1-3 Tage"}).insert()
		frappe.cache.delete_value(client.TOKEN_CACHE_KEY)
		frappe.cache.delete_value(LOG_QUEUE)
		# rows a scheduler inserted from an interrupted run
		frappe.db.delete("Integration Request", {"integration_request_service": "Shopware"})

	def tearDown(self):
		frappe.db.rollback(save_point="shopware")
		frappe.cache.delete_value(client.TOKEN_CACHE_KEY)
		# left in the queue, the site's scheduler would insert the test's log rows
		frappe.cache.delete_value(LOG_QUEUE)


class TestShopwareConnection(ShopwareTestCase):
	def test_enabling_stores_the_site(self):
		self.assertEqual(self.settings.site_name, frappe.local.site)
		self.assertEqual(self.settings.shop_url, "https://shop.example")

	def test_connection_succeeds(self):
		shop = FakeShop()
		with patch.object(client, "_send", shop):
			message = self.settings.check_connection()
		self.assertIn("6.7.16.1", message)
		self.assertIn("Test Channel", message)

	def test_wrong_credentials_give_a_readable_message(self):
		with patch.object(client, "_send", FakeShop(token_status=401)):
			with self.assertRaisesRegex(frappe.ValidationError, "HTTP 401: Access key is invalid."):
				self.settings.check_connection()

	def test_unknown_sales_channel_fails(self):
		self.settings.db_set("sales_channel_id", "0" * 32)
		with patch.object(client, "_send", FakeShop()):
			self.assertRaises(frappe.ValidationError, self.settings.check_connection)

	def test_no_request_leaves_another_site(self):
		self.settings.db_set("site_name", "copy.example")
		shop = FakeShop()
		with patch.object(client, "_send", shop):
			self.assertRaises(frappe.ValidationError, self.settings.check_connection)
			self.assertRaises(frappe.ValidationError, self.settings.link_products)
			self.assertRaises(frappe.ValidationError, client.search, "product", {})
		self.assertEqual(shop.calls, [])

	def test_token_is_reused_and_renewed_after_401(self):
		shop = FakeShop()
		with patch.object(client, "_send", shop):
			client.request("GET", "_info/version")
			client.request("GET", "_info/version")
			self.assertEqual(shop.paths().count("oauth/token"), 1)

			shop.expired.add(frappe.cache.get_value(client.TOKEN_CACHE_KEY))
			self.assertEqual(client.request("GET", "_info/version"), {"version": "6.7.16.1"})
		self.assertEqual(shop.paths().count("oauth/token"), 2)

	def test_search_pages_until_a_short_page(self):
		shop = FakeShop(products=[{"id": str(i)} for i in range(client.PAGE_SIZE + 3)])
		with patch.object(client, "_send", shop):
			rows = client.search("product", {})
		self.assertEqual(len(rows), client.PAGE_SIZE + 3)
		self.assertEqual([json["page"] for _m, path, json in shop.calls if path == "search/product"], [1, 2])

	def test_search_by_ids_asks_once(self):
		products = [{"id": str(i)} for i in range(client.PAGE_SIZE + 3)]
		shop = FakeShop(products=products)
		with patch.object(client, "_send", shop):
			rows = client.search("product", {"ids": [p["id"] for p in products]})
		self.assertEqual(len(rows), client.PAGE_SIZE + 3)
		self.assertEqual(shop.paths().count("search/product"), 1)

	def test_shopware_id_is_stable_hex(self):
		self.assertEqual(client.shopware_id("item", "T-1"), client.shopware_id("item", "T-1"))
		self.assertNotEqual(client.shopware_id("item", "T-1"), client.shopware_id("customer", "T-1"))
		self.assertRegex(client.shopware_id("item", "T-1"), r"^[0-9a-f]{32}$")


class TestLinkProducts(ShopwareTestCase):
	def test_item_holding_the_id_keeps_its_product(self):
		holder = _make_shop_item("T0000010", custom_shopware_id="b" * 32)
		other = _make_shop_item("T0000010X")
		# a duplicate number saved before numbers were checked
		frappe.db.set_value("Item", other.name, "custom_shop_product_number", "T0000010")
		products = [_product("T0000010", "b" * 32, en_name="Name")]

		with patch.object(client, "_send", FakeShop(products)):
			counts = link_products()

		self.assertEqual(_translations(holder), {("Item", holder.name, "item_name", "en"): "Name"})
		self.assertFalse(frappe.db.get_value("Item", other.name, "custom_shopware_id"))
		self.assertEqual(counts["Already linked"], 1)
		self.assertEqual(counts["ID mismatch, not changed"], 1)
		self.assertEqual(counts["Shop product without Item"], 0)

	def test_link_and_import_texts(self):
		new = _make_shop_item("T0000001")
		_make_translation(new, "item_name", "en", "Kept name")
		linked = _make_shop_item("T0000002", custom_shopware_id="2" * 32)
		mismatch = _make_shop_item("T0000003", custom_shopware_id="9" * 32)
		missing = _make_shop_item("T0000004")
		variant = _make_shop_item("T0000005-GR")
		too_long = _make_shop_item("T0000007")
		eighth = _make_shop_item("T0000008")
		taken = _make_shop_item("T0000009")
		holder = _make_shop_item("T-HOLDER", custom_is_shop_item=0, custom_shopware_id="a" * 32)
		products = [
			_product(
				"T0000001",
				"1" * 32,
				en_name="Shop name",
				en_description="<p>English</p>",
				fr_name="Nom",
			),
			_product("T0000002", "2" * 32, fr_description="<p>Français</p>"),
			_product("T0000003", "3" * 32),
			_product("T0000005", "4" * 32, child_count=1),
			_product("T0000005-GR", "5" * 32, parent_id="4" * 32),
			_product("T0000006", "6" * 32),
			# as long as the shop allows: a translation has no length limit
			_product("T0000007", "7" * 32, en_name="Fits", fr_name="x" * 300, fr_description="<p>FR</p>"),
			_product("T0000008", "8" * 32),
			_product("T0000009", "a" * 32),
		]

		shop = FakeShop(products)
		with patch.object(client, "_send", shop):
			counts = link_products()

		new.reload()
		self.assertEqual(new.custom_shopware_id, "1" * 32)
		self.assertEqual(frappe.db.get_value("Item", linked.name, "custom_shopware_id"), "2" * 32)
		self.assertEqual(
			_translations(new, linked, too_long),
			{
				("Item", new.name, "item_name", "en"): "Kept name",
				("Item", new.name, "description", "en"): "<p>English</p>",
				# no French description in the shop: the German one must not stand in for it
				("Item", new.name, "item_name", "fr"): "Nom",
				("Item", linked.name, "description", "fr"): "<p>Français</p>",
				("Item", too_long.name, "item_name", "en"): "Fits",
				("Item", too_long.name, "item_name", "fr"): "x" * 300,
				("Item", too_long.name, "description", "fr"): "<p>FR</p>",
			},
		)

		self.assertEqual(frappe.db.get_value("Item", mismatch.name, "custom_shopware_id"), "9" * 32)
		self.assertFalse(frappe.db.get_value("Item", missing.name, "custom_shopware_id"))
		# linked like any product; its parent has no Item, so the family stays as it is
		self.assertEqual(frappe.db.get_value("Item", variant.name, "custom_shopware_id"), "5" * 32)
		self.assertFalse(frappe.db.get_value("Item", variant.name, "variant_of"))
		self.assertFalse(frappe.db.get_value("Item", taken.name, "custom_shopware_id"))
		self.assertEqual(frappe.db.get_value("Item", holder.name, "custom_shopware_id"), "a" * 32)
		self.assertEqual(frappe.db.get_value("Item", eighth.name, "custom_shopware_id"), "8" * 32)

		self.assertEqual(counts["Linked"], 4)
		self.assertEqual(counts["Already linked"], 1)
		self.assertEqual(counts["ID mismatch, not changed"], 2)
		self.assertEqual(counts["Text imported"], 6)
		self.assertEqual(counts["Text kept"], 1)
		self.assertEqual(counts["Variants not converted"], 1)
		self.assertGreaterEqual(counts["Item without shop product"], 1)
		self.assertEqual(counts["Shop product without Item"], 2)

		file = frappe.get_last_doc("File", {"attached_to_doctype": "Shopware Settings"})
		content = file.get_content()
		self.assertIn(f"Shop product without Item,,{'6' * 32},T0000006", content)
		self.assertIn(
			f"Variants not converted,,{'4' * 32},No linked shop Item for product number T0000005", content
		)
		self.assertIn(f"Item without shop product,{missing.item_code}", content)
		self.assertIn(f"Text imported,T0000007,{'7' * 32},item_name: fr-FR", content)
		self.assertIn(
			f'Text kept,T0000001,{"1" * 32},"item_name: en-GB (ERPNext: Kept name, shop: Shop name;',
			content,
		)
		self.assertIn(
			f'"ID mismatch, not changed",T0000009,{"a" * 32},ID already on Item {holder.name}', content
		)
		self.assertTrue(all(p == "oauth/token" or p.startswith("search/") for p in shop.paths()))

		names = [i.name for i in (new, linked, mismatch, missing, variant, too_long, eighth, taken)]
		before = frappe.get_all("Item", {"name": ("in", names)}, ["*"], order_by="name")
		translations = _translations(new, linked, too_long)
		with patch.object(client, "_send", FakeShop(products)):
			counts = link_products()
		self.assertEqual(frappe.get_all("Item", {"name": ("in", names)}, ["*"], order_by="name"), before)
		self.assertEqual(_translations(new, linked, too_long), translations)
		self.assertEqual(counts["Already linked"], 5)
		self.assertNotIn("Linked", counts)
		self.assertNotIn("Text imported", counts)


class TestLinkProperties(ShopwareTestCase):
	def test_groups_values_and_assignments_are_imported(self):
		# found by its German name; its abbreviation takes the one "blau" would get
		by_name = _make_attribute(
			"_Test Farbe",
			{"attribute_value": "rot", "abbr": "BLAU"},
			{"attribute_value": "grün", "custom_shopware_id": "9b" * 16},
		)
		# found by its ID: name and texts stay as they are
		by_id = _make_attribute(
			"_Test Stecker alt",
			{"attribute_value": "Typ A", "custom_shopware_id": "a2" * 16},
			custom_shopware_id="a1" * 16,
		)
		other_id = _make_attribute("_Test Seite", "links", custom_shopware_id="9a" * 16)
		numeric = frappe.get_doc(
			{
				"doctype": "Item Attribute",
				"attribute_name": "_Test Länge",
				"numeric_values": 1,
				"from_range": 1,
				"to_range": 10,
				"increment": 1,
			}
		).insert(ignore_permissions=True)
		filled = _make_shop_item(
			"T5000001", custom_shop_properties=[{"attribute": by_name.name, "attribute_value": "rot"}]
		)
		empty = _make_shop_item("T5000002")
		partly = _make_shop_item("T5000003")
		too_long = "x" * 141
		groups = [
			_group(
				"b1" * 16,
				("_Test Farbe", None, None),
				[
					_option("c1" * 16, ("Rot", None, None)),
					_option("c2" * 16, ("blau", None, None)),
					# the value with this text holds another ID
					_option("c5" * 16, ("grün", None, None)),
				],
			),
			_group("a1" * 16, ("_Test Stecker", None, None), [_option("a2" * 16, ("Typ A neu", None, None))]),
			_group(
				"b2" * 16,
				("_Test Durchmesser", None, None),
				[_option("c3" * 16, ("6,5 mm", None, None)), _option("c6" * 16, (too_long, None, None))],
			),
			_group("b3" * 16, ("_Test Seite", None, None), [_option("c4" * 16, ("links", None, None))]),
			_group("b4" * 16, ("_Test Länge", None, None), []),
			_group("b5" * 16, (too_long, None, None), []),
		]
		products = [
			_product("T5000001", "d1" * 16, properties=["c2" * 16]),
			_product("T5000002", "d2" * 16, properties=["c3" * 16, "c2" * 16, "c1" * 16]),
			_product("T5000003", "d3" * 16, properties=["c1" * 16, "c4" * 16]),
		]

		shop = FakeShop(products, groups=groups)
		with patch.object(client, "_send", shop):
			counts = link_products()

		by_name.reload()
		self.assertEqual(by_name.custom_shopware_id, "b1" * 16)
		red, green, blue = by_name.item_attribute_values
		self.assertEqual((red.attribute_value, red.custom_shopware_id), ("rot", "c1" * 16))
		self.assertEqual(green.custom_shopware_id, "9b" * 16)
		self.assertEqual(
			(blue.attribute_value, blue.abbr, blue.custom_shopware_id), ("blau", "BLAU-2", "c2" * 16)
		)

		by_id.reload()
		self.assertEqual(by_id.attribute_name, "_Test Stecker alt")
		[jack] = by_id.item_attribute_values
		self.assertEqual(jack.attribute_value, "Typ A")

		created = frappe.get_doc("Item Attribute", "_Test Durchmesser")
		self.assertEqual(created.custom_shopware_id, "b2" * 16)
		self.assertFalse(created.numeric_values)
		[diameter] = created.item_attribute_values
		self.assertEqual((diameter.attribute_value, diameter.abbr), ("6,5 mm", "6,5 MM"))

		other_id.reload()
		self.assertEqual(other_id.custom_shopware_id, "9a" * 16)
		self.assertFalse(other_id.item_attribute_values[0].custom_shopware_id)
		self.assertFalse(frappe.db.get_value("Item Attribute", numeric.name, "custom_shopware_id"))
		self.assertFalse(frappe.db.exists("Item Attribute", too_long))

		def properties():
			return {
				item.name: [
					(row.attribute, row.attribute_value)
					for row in frappe.get_doc("Item", item.name).custom_shop_properties
				]
				for item in (filled, empty, partly)
			}

		expected = {
			filled.name: [("_Test Farbe", "rot")],
			empty.name: [("_Test Durchmesser", "6,5 mm"), ("_Test Farbe", "blau"), ("_Test Farbe", "rot")],
			# its other option has no value in ERPNext
			partly.name: [("_Test Farbe", "rot")],
		}
		self.assertEqual(properties(), expected)

		self.assertEqual(counts["Item Attribute created"], 1)
		self.assertEqual(counts["Item Attribute linked"], 1)
		self.assertEqual(counts["Item Attribute already linked"], 1)
		self.assertEqual(counts["Attribute value created"], 2)
		self.assertEqual(counts["Attribute value linked"], 1)
		self.assertEqual(counts["Attribute value already linked"], 1)
		self.assertEqual(counts["ID mismatch, not changed"], 2)
		self.assertEqual(counts["Skipped: numeric Item Attribute"], 1)
		self.assertEqual(counts["Text too long"], 2)
		self.assertEqual(counts["Shop properties imported"], 1)
		self.assertEqual(counts["Shop properties incomplete"], 1)
		self.assertTrue(all(p == "oauth/token" or p.startswith("search/") for p in shop.paths()))

		content = frappe.get_last_doc("File", {"attached_to_doctype": "Shopware Settings"}).get_content()
		self.assertEqual(content.count("the next transfer renames it in the shop"), 3)
		self.assertIn(f"Stored on value grün of Item Attribute _Test Farbe: {'9b' * 16}", content)
		self.assertIn(f"Shop properties incomplete,T5000003,{'d3' * 16},", content)
		self.assertIn("c4" * 16, content)

		names = [by_name.name, by_id.name, other_id.name, created.name]

		def attributes():
			return [frappe.get_doc("Item Attribute", name).as_dict() for name in names]

		before = attributes()
		with patch.object(client, "_send", FakeShop(products, groups=groups)):
			counts = link_products()
		self.assertEqual(attributes(), before)
		self.assertEqual(properties(), expected)
		self.assertEqual(counts["Item Attribute already linked"], 3)
		self.assertNotIn("Item Attribute created", counts)
		self.assertNotIn("Shop properties imported", counts)

	def test_english_and_french_names_are_imported(self):
		colour = _make_attribute("_Test Farbe", "rot")
		[red] = colour.item_attribute_values
		_make_translation(red, "attribute_value", "fr", "rouge existant")
		groups = [
			_group(
				"b1" * 16,
				("_Test Farbe", "Colour", "_Test Farbe"),
				[_option("c1" * 16, ("rot", "red", "rouge")), _option("c2" * 16, ("blau", "blue", "blau"))],
			)
		]

		with patch.object(client, "_send", FakeShop(groups=groups)):
			counts = link_products()

		content = frappe.get_last_doc("File", {"attached_to_doctype": "Shopware Settings"}).get_content()
		self.assertIn("shop: rouge; the next transfer sends the text from ERPNext", content)
		blue = frappe.get_doc("Item Attribute", colour.name).item_attribute_values[1]
		self.assertEqual(
			_translations(colour, red, blue),
			{
				("Item Attribute", colour.name, "attribute_name", "en"): "Colour",
				("Item Attribute Value", red.name, "attribute_value", "en"): "red",
				("Item Attribute Value", red.name, "attribute_value", "fr"): "rouge existant",
				("Item Attribute Value", blue.name, "attribute_value", "en"): "blue",
			},
		)
		self.assertEqual(counts["Text imported"], 3)

		with patch.object(client, "_send", FakeShop(groups=groups)):
			counts = link_products()
		self.assertNotIn("Text imported", counts)


class TestShopProperties(ShopwareTestCase):
	def test_an_item_carries_values_of_its_attributes_only(self):
		colour = _make_attribute("_Test Farbe", "rot", "blau")
		numeric = frappe.get_doc(
			{
				"doctype": "Item Attribute",
				"attribute_name": "_Test Länge",
				"numeric_values": 1,
				"from_range": 1,
				"to_range": 10,
				"increment": 1,
			}
		).insert(ignore_permissions=True)
		item = _make_shop_item(
			"T4000001",
			custom_shop_properties=[
				{"attribute": colour.name, "attribute_value": "rot"},
				{"attribute": colour.name, "attribute_value": "blau"},
			],
		)

		for row, message in (
			({"attribute": colour.name, "attribute_value": "grün"}, "not a value"),
			({"attribute": colour.name, "attribute_value": "rot"}, "twice"),
			# ERPNext keeps no values for a numeric attribute
			({"attribute": numeric.name, "attribute_value": "5"}, "not a value"),
		):
			item.reload()
			item.append("custom_shop_properties", row)
			self.assertRaisesRegex(frappe.ValidationError, message, item.save)

	def test_a_value_an_item_carries_is_renamed_there_and_cannot_go(self):
		colour = _make_attribute("_Test Farbe", "rot", "blau", "grün")
		item = _make_shop_item(
			"T4000002",
			custom_shop_properties=[
				{"attribute": colour.name, "attribute_value": "rot"},
				{"attribute": colour.name, "attribute_value": "blau"},
			],
		)

		colour.item_attribute_values[0].attribute_value = "blau"
		colour.item_attribute_values[1].attribute_value = "rot"
		colour.save()
		item.reload()
		self.assertEqual([row.attribute_value for row in item.custom_shop_properties], ["blau", "rot"])
		item.save()

		colour.reload()
		colour.remove(colour.item_attribute_values[2])
		colour.save()
		colour.remove(colour.item_attribute_values[0])
		self.assertRaisesRegex(frappe.ValidationError, "T4000002", colour.save)

	def test_a_removed_value_is_not_replaced_by_a_rename(self):
		colour = _make_attribute("_Test Farbe", "rot", "blau")
		_make_shop_item(
			"T4000003",
			custom_shop_properties=[
				{"attribute": colour.name, "attribute_value": "rot"},
				{"attribute": colour.name, "attribute_value": "blau"},
			],
		)

		# the Item would carry "rot" twice
		red, blue = colour.item_attribute_values
		colour.remove(red)
		blue.attribute_value = "rot"
		self.assertRaisesRegex(frappe.ValidationError, "T4000003", colour.save)


class TestShopwareTranslation(ShopwareTestCase):
	def test_the_dialog_reads_and_saves_the_translations(self):
		colour = _make_attribute("_Test Farbe", "rot", "blau")
		red, blue = colour.item_attribute_values

		rows = get_rows("Item Attribute", colour.name)
		self.assertEqual(
			[(row["source_text"], row["language"], row["translation"]) for row in rows],
			[
				("_Test Farbe", "en", None),
				("_Test Farbe", "fr", None),
				("rot", "en", None),
				("rot", "fr", None),
				("blau", "en", None),
				("blau", "fr", None),
			],
		)

		rows[0]["translation"] = "Colour"
		rows[3]["translation"] = " rouge "
		save_rows("Item Attribute", colour.name, json.dumps(rows))
		self.assertEqual(
			_translations(colour, red, blue),
			{
				("Item Attribute", colour.name, "attribute_name", "en"): "Colour",
				("Item Attribute Value", red.name, "attribute_value", "fr"): "rouge",
			},
		)
		record = frappe.get_last_doc("Shopware Translation")
		self.assertEqual((record.source_text, record.fieldname), ("rot", "attribute_value"))

		rows = get_rows("Item Attribute", colour.name)
		self.assertEqual((rows[0]["translation"], rows[3]["translation"]), ("Colour", "rouge"))
		rows[0]["translation"] = "Color"
		rows[3]["translation"] = ""
		save_rows("Item Attribute", colour.name, rows)
		self.assertEqual(
			_translations(colour, red, blue),
			{("Item Attribute", colour.name, "attribute_name", "en"): "Color"},
		)

		other = _make_attribute("_Test Stecker", "Typ A")
		foreign = get_rows("Item Attribute", other.name)[0]
		foreign["translation"] = "Plug"
		self.assertRaises(frappe.ValidationError, save_rows, "Item Attribute", colour.name, [foreign])

		self.assertRaisesRegex(frappe.ValidationError, "no Shopware Translations", get_rows, "User", "x")
		self.assertRaisesRegex(frappe.ValidationError, "no Shopware Translations", save_rows, "User", "x", [])

	def test_only_item_managers_touch_translations(self):
		colour = _make_attribute("_Test Farbe", "rot")
		record = _make_translation(colour, "attribute_name", "en", "Colour")
		rows = get_rows("Item Attribute", colour.name)
		user = "shopware-translation-sales@example.com"
		frappe.get_doc(
			{
				"doctype": "User",
				"email": user,
				"first_name": "Sales",
				"send_welcome_email": 0,
				"roles": [{"role": "Sales User"}, {"role": "Stock User"}],
			}
		).insert(ignore_permissions=True)

		frappe.set_user(user)
		self.addCleanup(frappe.set_user, "Administrator")
		new = {
			"doctype": "Shopware Translation",
			"reference_doctype": "Item Attribute",
			"reference_name": colour.name,
			"fieldname": "attribute_name",
			"language": "fr",
			"translation": "Couleur",
		}
		self.assertRaises(frappe.PermissionError, frappe.get_doc(new).insert)
		record = frappe.get_doc("Shopware Translation", record.name)
		record.translation = "Color"
		self.assertRaises(frappe.PermissionError, record.save)
		self.assertRaises(frappe.PermissionError, frappe.delete_doc, "Shopware Translation", record.name)
		self.assertRaises(frappe.PermissionError, get_rows, "Item Attribute", colour.name)
		self.assertRaises(frappe.PermissionError, save_rows, "Item Attribute", colour.name, rows)

	def test_only_the_translated_fields_and_languages(self):
		colour = _make_attribute("_Test Farbe", "rot")
		for reference_doctype, reference_name, fieldname, language in (
			("User", "Administrator", "api_key", "en"),
			("Item Attribute", colour.name, "custom_shopware_id", "en"),
			("Item Attribute", colour.name, "attribute_name", "de"),
		):
			record = frappe.get_doc(
				{
					"doctype": "Shopware Translation",
					"reference_doctype": reference_doctype,
					"reference_name": reference_name,
					"fieldname": fieldname,
					"language": language,
					"translation": "x",
				}
			)
			self.assertRaisesRegex(frappe.ValidationError, "cannot be translated", record.insert)
			self.assertFalse(record.source_text)

	def test_one_translation_per_text_and_language(self):
		colour = _make_attribute("_Test Farbe", "rot")
		_make_translation(colour, "attribute_name", "en", "Colour")
		_make_translation(colour, "attribute_name", "fr", "Couleur")
		self.assertRaises(
			frappe.DuplicateEntryError, _make_translation, colour, "attribute_name", "en", "Color"
		)

	def test_translations_go_with_their_text(self):
		colour = _make_attribute("_Test Farbe", "rot", "blau")
		red, blue = colour.item_attribute_values
		for doc, fieldname in (
			(colour, "attribute_name"),
			(red, "attribute_value"),
			(blue, "attribute_value"),
		):
			_make_translation(doc, fieldname, "en", "x")

		colour.remove(blue)
		colour.save()
		self.assertEqual(
			set(_translations(colour, red, blue)),
			{
				("Item Attribute", colour.name, "attribute_name", "en"),
				("Item Attribute Value", red.name, "attribute_value", "en"),
			},
		)

		colour.item_attribute_values[0].attribute_value = "rosa"
		colour.save()
		self.assertEqual(
			frappe.db.get_value("Shopware Translation", {"reference_name": red.name}, "source_text"), "rosa"
		)

		colour.delete()
		self.assertEqual(_translations(colour, red), {})

	def test_the_texts_of_an_item(self):
		long_text = "Ein <b>langer</b> Text, " + "der weiter geht " * 10 + "bis hier."
		item = _make_shop_item(
			"T6000001",
			description=f'<div class="ql-editor read-mode"><p>{long_text}</p></div>',
			custom_shop_meta_title="Titel",
		)
		rows = get_rows("Item", item.name)
		fieldnames = (
			"item_name",
			"description",
			"custom_shop_meta_title",
			"custom_shop_meta_description",
			"custom_shop_keywords",
		)
		self.assertEqual(
			[(row["fieldname"], row["language"]) for row in rows],
			[(fieldname, language) for fieldname in fieldnames for language in ("en", "fr")],
		)
		excerpt = rows[2]["source_text"]
		self.assertTrue(excerpt.startswith("Ein langer Text, der weiter geht"))
		self.assertTrue(excerpt.endswith(" …"))
		self.assertLessEqual(len(excerpt), 140)
		self.assertEqual(rows[4]["source_text"], "Titel")

		empty_editor = '<div class="ql-editor read-mode"><p><br></p></div>'
		rows[0]["translation"] = "Test item"
		rows[2]["translation"] = '<div class="ql-editor read-mode"><p>A long text</p></div>'
		rows[3]["translation"] = "<p>Un texte</p>"
		rows[5]["translation"] = "Titre"
		rows[7]["translation"] = empty_editor
		save_rows("Item", item.name, rows)
		self.assertEqual(
			_translations(item),
			{
				("Item", item.name, "item_name", "en"): "Test item",
				(
					"Item",
					item.name,
					"description",
					"en",
				): '<div class="ql-editor read-mode"><p>A long text</p></div>',
				("Item", item.name, "description", "fr"): "<p>Un texte</p>",
				("Item", item.name, "custom_shop_meta_title", "fr"): "Titre",
			},
		)
		self.assertEqual(
			frappe.db.get_value(
				"Shopware Translation",
				{"reference_name": item.name, "fieldname": "description", "language": "en"},
				"source_text",
			),
			excerpt,
		)

		# the editor's empty value is no translation
		rows = get_rows("Item", item.name)
		rows[2]["translation"] = empty_editor
		save_rows("Item", item.name, rows)
		self.assertNotIn(("Item", item.name, "description", "en"), _translations(item))

		item.reload()
		item.description = "<div><p>Neu <b>und</b> kurz</p></div>"
		item.save()
		self.assertEqual(
			frappe.db.get_value(
				"Shopware Translation",
				{"reference_name": item.name, "fieldname": "description"},
				"source_text",
			),
			"Neu und kurz",
		)

		item.delete()
		self.assertEqual(_translations(item), {})

	def test_the_texts_of_a_shop_category(self):
		category = _make_category("cb" * 16)
		rows = get_rows("Shop Category", category.name)
		self.assertEqual(
			[row["fieldname"] for row in rows],
			[
				"category_name",
				"category_name",
				"description",
				"description",
				"meta_title",
				"meta_title",
				"meta_description",
				"meta_description",
				"keywords",
				"keywords",
			],
		)
		rows[1]["translation"] = "Catégorie"
		save_rows("Shop Category", category.name, rows)
		self.assertEqual(
			_translations(category), {("Shop Category", category.name, "category_name", "fr"): "Catégorie"}
		)

		category.category_name = "Neue Kategorie"
		category.save()
		self.assertEqual(
			frappe.db.get_value("Shopware Translation", {"reference_name": category.name}, "source_text"),
			"Neue Kategorie",
		)
		category.delete()
		self.assertEqual(_translations(category), {})


def _make_sellable_item(code, price=10, **values):
	"""A shop Item with everything a payload needs: price and delivery time; the tax is the default row's."""
	item = _make_shop_item(
		code, **{"custom_shop_active": 1, "custom_shop_delivery_time": "1-3 Tage", **values}
	)
	if price is not None:
		frappe.get_doc(
			{
				"doctype": "Item Price",
				"item_code": item.name,
				"price_list": "Standard Selling",
				"price_list_rate": price,
			}
		).insert(ignore_permissions=True)
	return item


def _make_category(shopware_id):
	return frappe.get_doc(
		{
			"doctype": "Shop Category",
			"category_name": f"Kategorie {shopware_id[:4]}",
			"shopware_id": shopware_id,
		}
	).insert(ignore_permissions=True)


def _shop_product(payload, categories=(), visibilities=(), prices=(), properties=(), media=()):
	"""The payload as the shop returns it after a create, plus extra relations; `media` as the shop reads it."""
	return {
		**payload,
		"parentId": payload.get("parentId"),
		"childCount": 0,
		"options": payload.get("options", []),
		"configuratorSettings": payload.get("configuratorSettings", []),
		"translations": [
			{"languageId": language, **row} for language, row in payload["translations"].items()
		],
		"categories": payload["categories"] + [{"id": id} for id in categories],
		"visibilities": [
			{"id": id, "salesChannelId": channel, "visibility": 30} for id, channel in visibilities
		],
		"prices": [{"id": id} for id in prices],
		"properties": payload["properties"] + [{"id": id} for id in properties],
		"crossSellings": [
			{
				**cross_selling,
				"translations": [
					{"languageId": language, **row} for language, row in cross_selling["translations"].items()
				],
			}
			for cross_selling in payload["crossSellings"]
		],
		"media": list(media),
		"coverId": media[0]["id"] if media else None,
	}


def _upserts(sync_request):
	return [
		row for operation in sync_request if operation["action"] == "upsert" for row in operation["payload"]
	]


class ProductTestCase(ShopwareTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		# the tax rows of the test Items, not left to whichever test class ran before
		make_sales_taxes()


class TestProductPush(ProductTestCase):
	def setUp(self):
		super().setUp()
		# push commits after each chunk; a real commit would end the test's savepoint
		self.commit = patch.object(frappe.db, "commit").start()
		self.addCleanup(patch.stopall)

	def test_new_item_is_created_once(self):
		category = _make_category("ca" * 16)
		item = _make_sellable_item(
			"T2000001",
			price=8.4,
			custom_shop_categories=[{"category": category.name}],
			# its product was deleted in the shop
			custom_shop_stock_sent="7",
		)
		_make_translation(item, "item_name", "en", "English name")
		modified = frappe.db.get_value("Item", item.name, "modified")

		shop = FakeShop()
		with patch.object(client, "_send", shop):
			push()

		[request] = shop.syncs()
		[payload] = _upserts(request)
		self.assertEqual(self.commit.call_count, 1)
		self.assertEqual(payload["id"], client.shopware_id("item", "T2000001"))
		self.assertEqual(payload["productNumber"], "T2000001")
		self.assertTrue(payload["active"])
		self.assertEqual(payload["stock"], 0)
		self.assertEqual(payload["price"], [{"currencyId": EUR, "net": 8.4, "gross": 9.996, "linked": True}])
		self.assertEqual(payload["taxId"], TAX_19)
		self.assertEqual(payload["deliveryTimeId"], DELIVERY_TIME)
		self.assertIsNone(payload["maxPurchase"])
		self.assertEqual(payload["categories"], [{"id": "ca" * 16}])
		self.assertEqual(payload["properties"], [])
		self.assertEqual(payload["visibilities"], [{"salesChannelId": CHANNEL, "visibility": 30}])
		self.assertEqual(payload["translations"][DE]["name"], "Testartikel")
		self.assertEqual(payload["translations"][EN]["name"], "English name")
		# empty: the shop falls back to German
		self.assertIsNone(payload["translations"][FR]["name"])

		item.reload()
		self.assertEqual(item.custom_shopware_id, payload["id"])
		self.assertTrue(item.custom_shop_sync_hash)
		self.assertTrue(item.custom_shop_last_sync)
		self.assertEqual(item.custom_shop_stock_sent, "0")
		self.assertEqual(item.modified, modified)

		shop = FakeShop([_shop_product({k: v for k, v in payload.items() if k != "stock"})])
		with patch.object(client, "_send", shop):
			push()
		self.assertEqual(shop.syncs(), [])

		frappe.db.set_value("Item Price", {"item_code": item.name}, "price_list_rate", 9)
		with patch.object(client, "_send", shop):
			push()
		[request] = shop.syncs()
		[payload] = _upserts(request)
		self.assertEqual(payload["price"][0]["net"], 9)
		self.assertNotIn("stock", payload)

	def test_item_texts_go_in_every_language(self):
		item = _make_sellable_item(
			"T2000050",
			description="<p>Deutsch</p>",
			custom_shop_meta_title="Titel",
			custom_shop_meta_description="Beschreibung",
		)
		english = _make_translation(item, "item_name", "en", "English name")
		_make_translation(item, "description", "fr", "<p>Français</p>")
		_make_translation(item, "custom_shop_meta_title", "en", "Title")

		shop = FakeShop()
		with patch.object(client, "_send", shop):
			push()
		[payload] = _upserts(shop.syncs()[0])
		self.assertEqual(
			{
				language: {key: value for key, value in texts.items() if key != "customFields"}
				for language, texts in payload["translations"].items()
			},
			{
				DE: {
					"name": "Testartikel",
					"description": "<p>Deutsch</p>",
					"metaTitle": "Titel",
					"metaDescription": "Beschreibung",
				},
				EN: {
					"name": "English name",
					"description": None,
					"metaTitle": "Title",
					"metaDescription": None,
				},
				FR: {
					"name": None,
					"description": "<p>Français</p>",
					"metaTitle": None,
					"metaDescription": None,
				},
			},
		)

		shop = FakeShop([_shop_product({k: v for k, v in payload.items() if k != "stock"})])

		def sent_translations():
			shop.calls.clear()
			with patch.object(client, "_send", shop):
				push()
			return [row["translations"] for request in shop.syncs() for row in _upserts(request)]

		self.assertEqual(sent_translations(), [])

		english.translation = "Other name"
		english.save()
		[translations] = sent_translations()
		self.assertEqual(translations[EN]["name"], "Other name")
		self.assertEqual(sent_translations(), [])

		_make_translation(item, "custom_shop_meta_description", "fr", "Description")
		[translations] = sent_translations()
		self.assertEqual(translations[FR]["metaDescription"], "Description")

		english.delete()
		[translations] = sent_translations()
		self.assertIsNone(translations[EN]["name"])
		self.assertEqual(sent_translations(), [])

	def test_relations_the_upsert_keeps_are_deleted(self):
		kept = _make_category("ca" * 16)
		item = _make_sellable_item(
			"T2000002", custom_shopware_id="b2" * 16, custom_shop_categories=[{"category": kept.name}]
		)
		with patch.object(client, "_send", FakeShop()):
			[payload] = [i.payload for i in build_payloads([item.name])]
		product = _shop_product(
			payload,
			categories=["0d" * 16],
			visibilities=[("71" * 16, CHANNEL), ("72" * 16, OTHER_CHANNEL)],
			prices=["81" * 16, "82" * 16],
		)

		shop = FakeShop([product])
		with patch.object(client, "_send", shop):
			push([item.name])

		[request] = shop.syncs()
		operations = {(op["entity"], op["action"]): op["payload"] for op in request}
		[upsert] = operations["product", "upsert"]
		self.assertNotIn("stock", upsert)
		# the existing row by its ID: a new one for the channel would break a unique key
		self.assertEqual(
			upsert["visibilities"], [{"id": "71" * 16, "salesChannelId": CHANNEL, "visibility": 30}]
		)
		self.assertEqual(
			operations["product_category", "delete"], [{"productId": "b2" * 16, "categoryId": "0d" * 16}]
		)
		self.assertEqual(operations["product_visibility", "delete"], [{"id": "72" * 16}])
		self.assertEqual(operations["product_price", "delete"], [{"id": "81" * 16}, {"id": "82" * 16}])

	def test_attributes_go_first_and_only_when_changed(self):
		colour = _make_attribute("_Test Farbe", "rot", "blau")
		# no Item uses it, but the shop has it
		linked = _make_attribute("_Test Stecker", custom_shopware_id="5e" * 16)
		_make_attribute("_Test Ungenutzt", "x")
		item = _make_sellable_item(
			"T2000040",
			custom_shop_properties=[
				{"attribute": colour.name, "attribute_value": "rot"},
				{"attribute": colour.name, "attribute_value": "blau"},
			],
		)

		shop = FakeShop()
		with patch.object(client, "_send", shop):
			push()
		self.assertEqual(shop.paths().count("search/language"), 3)

		group_id = _group_id(colour)
		red, blue = _option_id(colour, "rot"), _option_id(colour, "blau")
		colour_request, linked_request, product_request = shop.syncs()
		self.assertEqual(
			colour_request,
			[
				{
					"entity": "property_group",
					"action": "upsert",
					"payload": [
						{
							"id": group_id,
							"translations": {
								DE: {"name": "_Test Farbe"},
								EN: {"name": None},
								FR: {"name": None},
							},
						}
					],
				},
				{
					"entity": "property_group_option",
					"action": "upsert",
					"payload": [
						{
							"id": red,
							"groupId": group_id,
							"translations": {DE: {"name": "rot"}, EN: {"name": None}, FR: {"name": None}},
						},
						{
							"id": blue,
							"groupId": group_id,
							"translations": {DE: {"name": "blau"}, EN: {"name": None}, FR: {"name": None}},
						},
					],
				},
			],
		)
		self.assertEqual(
			[(op["entity"], [row["id"] for row in op["payload"]]) for op in linked_request],
			[("property_group", ["5e" * 16])],
		)
		[payload] = _upserts(product_request)
		self.assertEqual(payload["properties"], [{"id": id} for id in sorted((red, blue))])

		colour.reload()
		self.assertEqual(colour.custom_shopware_id, group_id)
		self.assertTrue(colour.custom_shop_sync_hash)
		self.assertEqual([row.custom_shopware_id for row in colour.item_attribute_values], [red, blue])
		self.assertTrue(frappe.db.get_value("Item Attribute", linked.name, "custom_shop_sync_hash"))
		self.assertFalse(frappe.db.get_value("Item Attribute", "_Test Ungenutzt", "custom_shopware_id"))

		shop = FakeShop([_shop_product({k: v for k, v in payload.items() if k != "stock"})])
		with patch.object(client, "_send", shop):
			push()
		self.assertEqual(shop.syncs(), [])

		colour.reload()
		colour.append("item_attribute_values", {"attribute_value": "grün", "abbr": "GRÜN"})
		colour.save()
		with patch.object(client, "_send", shop):
			push([item.name])
		[request] = shop.syncs()
		self.assertEqual([op["entity"] for op in request], ["property_group", "property_group_option"])
		self.assertEqual(len(request[1]["payload"]), 3)

	def test_english_and_french_names_go_with_their_attribute(self):
		colour = _make_attribute("_Test Farbe", "rot")
		[red] = colour.item_attribute_values
		_make_translation(colour, "attribute_name", "en", "Colour")
		item = _make_sellable_item(
			"T2000043", custom_shop_properties=[{"attribute": colour.name, "attribute_value": "rot"}]
		)

		shop = FakeShop()
		with patch.object(client, "_send", shop):
			push()
		group, option = shop.syncs()[0]
		self.assertEqual(
			group["payload"][0]["translations"],
			{DE: {"name": "_Test Farbe"}, EN: {"name": "Colour"}, FR: {"name": None}},
		)
		self.assertEqual(
			option["payload"][0]["translations"],
			{DE: {"name": "rot"}, EN: {"name": None}, FR: {"name": None}},
		)

		_make_translation(red, "attribute_value", "fr", "rouge")
		shop = FakeShop()
		with patch.object(client, "_send", shop):
			push([item.name])
		self.assertEqual(shop.syncs()[0][1]["payload"][0]["translations"][FR], {"name": "rouge"})

	def test_a_language_added_in_the_settings_is_translated_and_transferred(self):
		self.settings.append("languages", {"language": "es", "locale": "es-ES"})
		self.settings.save(ignore_permissions=True)
		colour = _make_attribute("_Test Farbe", "rot")
		_make_translation(colour, "attribute_name", "es", "Color")
		_make_sellable_item(
			"T2000046", custom_shop_properties=[{"attribute": colour.name, "attribute_value": "rot"}]
		)

		languages = [row["language"] for row in get_rows("Item Attribute", colour.name)]
		self.assertEqual(languages, ["en", "fr", "es"] * 2)

		shop = FakeShop()
		with patch.object(client, "_send", shop):
			push()
		self.assertEqual(shop.syncs()[0][0]["payload"][0]["translations"][ES], {"name": "Color"})

	def test_a_language_is_supported_once(self):
		for row in ({"language": "en", "locale": "en-US"}, {"language": "es", "locale": "fr-FR"}):
			self.settings.reload()
			self.settings.append("languages", row)
			self.assertRaisesRegex(frappe.ValidationError, "only once", self.settings.save)

	def test_the_default_language_comes_from_the_settings(self):
		german, english, _french = self.settings.languages
		german.is_default = 0
		self.assertRaisesRegex(frappe.ValidationError, "exactly one default", self.settings.save)
		self.settings.reload()
		german, english, _french = self.settings.languages
		german.is_default, english.is_default = 0, 1
		self.settings.save(ignore_permissions=True)
		colour = _make_attribute("_Test Farbe", "rot")
		_make_translation(colour, "attribute_name", "de", "Farbe")
		item = _make_sellable_item(
			"T2000047", custom_shop_properties=[{"attribute": colour.name, "attribute_value": "rot"}]
		)

		shop = FakeShop()
		with patch.object(client, "_send", shop):
			push()
		attributes, products = shop.syncs()
		self.assertEqual(
			attributes[0]["payload"][0]["translations"],
			{EN: {"name": "_Test Farbe"}, DE: {"name": "Farbe"}, FR: {"name": None}},
		)
		# the Item's own text is in the default language
		[product] = _upserts(products)
		self.assertEqual(product["translations"][EN]["name"], item.item_name)

	def test_ids_stay_apart_after_a_rename(self):
		colour = _make_attribute("_Test Farbe", "rot")
		item = _make_sellable_item(
			"T2000044", custom_shop_properties=[{"attribute": colour.name, "attribute_value": "rot"}]
		)
		with patch.object(client, "_send", FakeShop()):
			push()
		colour.reload()
		old_group, old_option = colour.custom_shopware_id, colour.item_attribute_values[0].custom_shopware_id

		colour.item_attribute_values[0].attribute_value = "rosa"
		colour.append("item_attribute_values", {"attribute_value": "rot", "abbr": "ROT-2"})
		colour.save()
		# the old name again is another attribute
		frappe.rename_doc("Item Attribute", colour.name, "_Test Farbe alt")
		again = _make_attribute("_Test Farbe", "rot")
		item.reload()
		item.append("custom_shop_properties", {"attribute": again.name, "attribute_value": "rot"})
		item.save()

		shop = FakeShop()
		with patch.object(client, "_send", shop):
			push()

		renamed = frappe.get_doc("Item Attribute", "_Test Farbe alt")
		self.assertEqual(renamed.custom_shopware_id, old_group)
		self.assertEqual(renamed.item_attribute_values[0].custom_shopware_id, old_option)
		ids = [row.custom_shopware_id for row in renamed.item_attribute_values]
		self.assertEqual(len(set(ids)), 2)
		self.assertNotEqual(
			frappe.db.get_value("Item Attribute", again.name, "custom_shopware_id"), old_group
		)
		option_ids = [
			row["id"]
			for request in shop.syncs()
			for op in request
			if op["entity"] == "property_group_option"
			for row in op["payload"]
		]
		self.assertEqual(len(option_ids), len(set(option_ids)))

	def test_a_property_the_item_no_longer_has_is_deleted(self):
		colour = _make_attribute("_Test Farbe", "rot")
		item = _make_sellable_item(
			"T2000041",
			custom_shopware_id="b5" * 16,
			custom_shop_properties=[{"attribute": colour.name, "attribute_value": "rot"}],
		)
		with patch.object(client, "_send", FakeShop()):
			[payload] = [i.payload for i in build_payloads([item.name])]

		shop = FakeShop([_shop_product(payload, properties=["0e" * 16])])
		with patch.object(client, "_send", shop):
			push([item.name])

		_attribute_request, request = shop.syncs()
		operations = {(op["entity"], op["action"]): op["payload"] for op in request}
		self.assertEqual(
			operations["product_property", "delete"], [{"productId": "b5" * 16, "optionId": "0e" * 16}]
		)

	def test_a_rejected_attribute_stops_the_run(self):
		colour = _make_attribute("_Test Farbe", "rot")
		_make_sellable_item(
			"T2000042", custom_shop_properties=[{"attribute": colour.name, "attribute_value": "rot"}]
		)

		shop = FakeShop(rejected=[_group_id(colour)])
		with patch.object(client, "_send", shop):
			self.assertRaisesRegex(frappe.ValidationError, "_Test Farbe.*HTTP 400", push)

		# no product sent without its options
		self.assertEqual(len(shop.syncs()), 1)
		self.assertFalse(frappe.db.get_value("Item Attribute", colour.name, "custom_shop_sync_hash"))

	def test_a_failing_item_does_not_hold_back_the_others(self):
		without_price = _make_sellable_item("T2000003", price=None)
		good = _make_sellable_item("T2000004")
		rejected = _make_sellable_item("T2000005")
		rejected_id = client.shopware_id("item", rejected.name)

		shop = FakeShop(rejected=[rejected_id])
		with patch.object(client, "_send", shop):
			push()

		self.assertIn("No price", frappe.db.get_value("Item", without_price.name, "custom_shop_sync_error"))
		self.assertFalse(frappe.db.get_value("Item", without_price.name, "custom_shopware_id"))
		self.assertTrue(frappe.db.get_value("Item", good.name, "custom_shop_sync_hash"))
		self.assertFalse(frappe.db.get_value("Item", good.name, "custom_shop_sync_error"))
		self.assertEqual(
			frappe.db.get_value("Item", rejected.name, "custom_shop_sync_error"),
			"HTTP 400: /0/name: This value should not be blank.",
		)
		self.assertFalse(frappe.db.get_value("Item", rejected.name, "custom_shop_sync_hash"))
		self.assertTrue(
			frappe.db.exists("Error Log", {"reference_doctype": "Item", "reference_name": rejected.name})
		)
		# the chunk, then each Item of it alone
		sent = [[row["id"] for row in _upserts(request)] for request in shop.syncs()]
		self.assertEqual(len(sent), 3)
		self.assertCountEqual(sent[0], [rejected_id, client.shopware_id("item", good.name)])

		logged = frappe.db.count("Error Log", {"reference_name": rejected.name})
		with patch.object(client, "_send", shop):
			push([rejected.name])
		self.assertEqual(frappe.db.count("Error Log", {"reference_name": rejected.name}), logged)

		shop.rejected.clear()
		with patch.object(client, "_send", shop):
			push([rejected.name])
		self.assertFalse(frappe.db.get_value("Item", rejected.name, "custom_shop_sync_error"))

	def test_a_taken_product_number_is_not_created_again(self):
		item = _make_sellable_item("T2000006")
		variant = {"id": "a6" * 16, "productNumber": "T2000006"}

		shop = FakeShop([variant])
		with patch.object(client, "_send", shop):
			push()

		self.assertEqual(shop.syncs(), [])
		self.assertIn("T2000006", frappe.db.get_value("Item", item.name, "custom_shop_sync_error"))
		self.assertFalse(frappe.db.get_value("Item", item.name, "custom_shopware_id"))

	def test_an_item_leaving_the_shop_is_deactivated_only(self):
		item = _make_shop_item("T2000007", custom_is_shop_item=0, custom_shopware_id="a7" * 16)

		shop = FakeShop([{"id": "a7" * 16, "active": True, "parentId": None, "childCount": 0}])
		with patch.object(client, "_send", shop):
			push([item.name])

		self.assertEqual(
			shop.syncs(),
			[[{"entity": "product", "action": "upsert", "payload": [{"id": "a7" * 16, "active": False}]}]],
		)

	def test_only_the_general_price_goes_to_the_shop(self):
		item = _make_sellable_item("T2000010", price=10)
		frappe.db.set_value("Item Price", {"item_code": item.name}, "valid_from", add_days(today(), -1))
		frappe.get_doc(
			{
				"doctype": "Item Price",
				"item_code": item.name,
				"price_list": "Standard Selling",
				"price_list_rate": 5,
				"customer": make_customer("_Test Shop Price Customer", "Germany", None),
			}
		).insert(ignore_permissions=True)

		with patch.object(client, "_send", FakeShop()):
			[built] = build_payloads([item.name])
		self.assertEqual(built.payload["price"][0]["net"], 10)

		# a price per pack is the shop price; one beside a price per piece leaves it unclear
		frappe.db.set_value(
			"Item Price", {"item_code": item.name, "customer": ("is", "not set")}, "uom", "Box"
		)
		with patch.object(client, "_send", FakeShop()):
			[built] = build_payloads([item.name])
		self.assertEqual(built.payload["price"][0]["net"], 10)

		frappe.get_doc(
			{
				"doctype": "Item Price",
				"item_code": item.name,
				"price_list": "Standard Selling",
				"price_list_rate": 1,
			}
		).insert(ignore_permissions=True)
		with patch.object(client, "_send", FakeShop()):
			[built] = build_payloads([item.name])
		self.assertIn("more than one unit", built.error)

	def set_taxes(self, *rows):
		"""Rows of the Taxes table as (template, rate); a template of None is the default row."""
		settings = frappe.get_single("Shopware Settings")
		settings.set("taxes", [{"item_tax_template": t, "tax_rate": rate} for t, rate in rows])
		settings.save(ignore_permissions=True)

	def test_tax_comes_from_the_item_group(self):
		template = frappe.db.get_value("Item Tax Template Detail", {"tax_rate": 7}, "parent")
		self.set_taxes((template, 7), (None, 19))
		untaxed = frappe.get_doc(
			{
				"doctype": "Item Group",
				"item_group_name": "_Test Shop Untaxed",
				"parent_item_group": "All Item Groups",
			}
		).insert(ignore_permissions=True)
		group = frappe.get_doc(
			{
				"doctype": "Item Group",
				"item_group_name": "_Test Shop Tax Group",
				"parent_item_group": frappe.db.get_value("Item Group", {"is_group": 1}, "name"),
				"taxes": [{"item_tax_template": template}],
			}
		).insert(ignore_permissions=True)
		item = _make_sellable_item("T2000015", item_group=group.name)
		other = _make_sellable_item("T2000019", item_group=untaxed.name)

		with patch.object(client, "_send", FakeShop()):
			built = {i.name: i.payload for i in build_payloads([item.name, other.name])}
		self.assertEqual(built[item.name]["taxId"], TAX_7)
		self.assertEqual(built[item.name]["price"][0]["gross"], 10.7)
		# no template of its own or of its groups: the default row
		self.assertEqual(built[other.name]["taxId"], TAX_19)

	def test_tax_comes_from_a_group_further_up(self):
		template = frappe.db.get_value("Item Tax Template Detail", {"tax_rate": 7}, "parent")
		unmapped = frappe.db.get_value("Item Tax Template Detail", {"tax_rate": 19}, "parent")
		self.set_taxes((template, 7))
		parent = frappe.get_doc(
			{
				"doctype": "Item Group",
				"item_group_name": "_Test Shop Tax Parent",
				"is_group": 1,
				"parent_item_group": frappe.db.get_value("Item Group", {"is_group": 1}, "name"),
				"taxes": [{"item_tax_template": template}],
			}
		).insert(ignore_permissions=True)
		child = frappe.get_doc(
			{
				"doctype": "Item Group",
				"item_group_name": "_Test Shop Tax Child",
				"parent_item_group": parent.name,
			}
		).insert(ignore_permissions=True)
		# a template the table does not have is passed over
		item = _make_sellable_item("T2000016", item_group=child.name, taxes=[{"item_tax_template": unmapped}])

		with patch.object(client, "_send", FakeShop()):
			[built] = build_payloads([item.name])
		self.assertEqual(built.payload["taxId"], TAX_7)

	def test_the_latest_tax_row_in_force_wins(self):
		standard = frappe.db.get_value("Item Tax Template Detail", {"tax_rate": 19}, "parent")
		reduced = frappe.db.get_value("Item Tax Template Detail", {"tax_rate": 7}, "parent")
		self.set_taxes((standard, 19), (reduced, 7))
		item = _make_sellable_item(
			"T2000017",
			taxes=[
				{"item_tax_template": reduced, "valid_from": add_days(today(), 30)},
				{"item_tax_template": standard},
			],
		)
		with patch.object(client, "_send", FakeShop()):
			[built] = build_payloads([item.name])
		self.assertEqual(built.payload["taxId"], TAX_19)

		# a dated row in force beats an undated one, whatever its tax category
		category = frappe.db.get_value("Tax Category", {}, "name")
		item.append(
			"taxes",
			{"item_tax_template": reduced, "tax_category": category, "valid_from": add_days(today(), -1)},
		)
		item.save()
		with patch.object(client, "_send", FakeShop()):
			[built] = build_payloads([item.name])
		self.assertEqual(built.payload["taxId"], TAX_7)

	def test_without_a_fitting_tax_row_the_item_stays_out(self):
		template = frappe.db.get_value("Item Tax Template Detail", {"tax_rate": 7}, "parent")
		self.set_taxes((template, 7))
		item = _make_sellable_item("T2000020")
		with patch.object(client, "_send", FakeShop()):
			[built] = build_payloads([item.name])
		self.assertIsNone(built.payload)
		self.assertIn("Taxes in the Shopware Settings", built.error)

		self.set_taxes((template, 7), (None, 16))
		with patch.object(client, "_send", FakeShop()):
			[built] = build_payloads([item.name])
		self.assertIn("no tax rate of 16.0 %", built.error)

	def test_the_taxes_table_takes_a_template_and_the_default_once(self):
		template = frappe.db.get_value("Item Tax Template Detail", {"tax_rate": 7}, "parent")
		self.assertRaisesRegex(
			frappe.ValidationError, "only once", self.set_taxes, (template, 7), (template, 7)
		)
		self.assertRaisesRegex(frappe.ValidationError, "only one row", self.set_taxes, (None, 7), (None, 19))

	def test_a_price_of_zero_or_not_valid_today_is_no_price(self):
		item = _make_sellable_item("T2000018", price=0)
		for validity in (
			{"valid_from": add_days(today(), 30)},
			{"valid_from": add_days(today(), -30), "valid_upto": add_days(today(), -1)},
		):
			frappe.get_doc(
				{
					"doctype": "Item Price",
					"item_code": item.name,
					"price_list": "Standard Selling",
					"price_list_rate": 5,
					**validity,
				}
			).insert(ignore_permissions=True)

		with patch.object(client, "_send", FakeShop()):
			[built] = build_payloads([item.name])
		self.assertIn("No price", built.error)

	def test_a_taken_product_number_in_other_case_is_taken(self):
		item = _make_sellable_item("T2000011X")

		shop = FakeShop([{"id": "a1" * 16, "productNumber": "t2000011x"}])
		with patch.object(client, "_send", shop):
			push([item.name])

		self.assertEqual(shop.syncs(), [])
		self.assertIn("t2000011x", frappe.db.get_value("Item", item.name, "custom_shop_sync_error"))

	def test_an_inactive_item_that_cannot_be_built_is_deactivated(self):
		item = _make_sellable_item("T2000012", price=None, custom_shop_active=0, custom_shopware_id="ac" * 16)

		shop = FakeShop([{"id": "ac" * 16, "active": True, "parentId": None, "childCount": 0}])
		with patch.object(client, "_send", shop):
			push([item.name])

		self.assertEqual(_upserts(shop.syncs()[0]), [{"id": "ac" * 16, "active": False}])
		self.assertFalse(frappe.db.get_value("Item", item.name, "custom_shop_sync_error"))

	def test_an_item_that_left_the_shop_without_product_is_skipped(self):
		item = _make_shop_item("T2000013", custom_is_shop_item=0, custom_shopware_id="ad" * 16)

		shop = FakeShop()
		with patch.object(client, "_send", shop):
			push([item.name])

		self.assertEqual(shop.syncs(), [])
		self.assertFalse(frappe.db.get_value("Item", item.name, "custom_shop_sync_error"))

	def test_a_stored_id_of_a_variant_is_not_written(self):
		item = _make_sellable_item("T2000014", custom_shopware_id="ae" * 16)

		shop = FakeShop([{"id": "ae" * 16, "parentId": "af" * 16, "childCount": 0}])
		with patch.object(client, "_send", shop):
			push([item.name])

		self.assertEqual(shop.syncs(), [])
		self.assertIn("variant", frappe.db.get_value("Item", item.name, "custom_shop_sync_error"))

	def test_transfer_item_sends_one_item_even_unchanged(self):
		item = _make_sellable_item("T2000016")
		other = _make_sellable_item("T2000017")

		shop = FakeShop()
		with patch.object(client, "_send", shop):
			transfer_item(item.name)
		[request] = shop.syncs()
		self.assertEqual([row["id"] for row in _upserts(request)], [client.shopware_id("item", item.name)])
		self.assertFalse(frappe.db.get_value("Item", other.name, "custom_shopware_id"))

		[payload] = _upserts(request)
		shop = FakeShop([_shop_product({k: v for k, v in payload.items() if k != "stock"})])
		with patch.object(client, "_send", shop):
			transfer_item(item.name)
		self.assertEqual(len(shop.syncs()), 1)

	def test_transfer_item_sends_its_attributes_even_unchanged(self):
		colour = _make_attribute("_Test Farbe", "rot")
		_make_attribute("_Test Stecker", "Typ A", custom_shopware_id="5e" * 16)
		item = _make_sellable_item(
			"T2000045", custom_shop_properties=[{"attribute": colour.name, "attribute_value": "rot"}]
		)
		with patch.object(client, "_send", FakeShop()):
			push()

		# its group or options may have been deleted in the shop
		shop = FakeShop()
		with patch.object(client, "_send", shop):
			transfer_item(item.name)
		attribute_request, _product_request = shop.syncs()
		self.assertEqual(attribute_request[0]["payload"][0]["id"], _group_id(colour))

	def test_scheduled_push_runs_only_where_it_is_switched_on(self):
		with patch.object(frappe, "enqueue") as enqueue:
			# connected, but the automatic transfer is still off: compare first, push later
			scheduled_push()
			self.assertEqual(enqueue.call_count, 0)

			self.settings.db_set("push_products", 1)
			scheduled_push()
			self.assertEqual(enqueue.call_count, 1)

			self.settings.db_set("site_name", "copy.example")
			scheduled_push()
			self.settings.db_set({"site_name": frappe.local.site, "enabled": 0})
			scheduled_push()
		self.assertEqual(enqueue.call_count, 1)

	def test_a_queued_push_asks_the_switch_again(self):
		_make_sellable_item("T2000030")
		shop = FakeShop()
		with patch.object(client, "_send", shop):
			# switched on when the job was queued, off again before it started
			queued_push()
			self.assertEqual(shop.syncs(), [])

			self.settings.db_set("push_products", 1)
			queued_push()
		self.assertEqual(len(shop.syncs()), 1)


class TestProductCompare(ProductTestCase):
	def test_lists_real_differences_only(self):
		first, second = _make_category("c1" * 16), _make_category("c2" * 16)
		item = _make_sellable_item(
			"T3000001",
			description="Zeile<br>Zeile",
			custom_shop_categories=[{"category": first.name}, {"category": second.name}],
			custom_shopware_id="b3" * 16,
		)
		_make_translation(item, "item_name", "fr", "Nom")
		new = _make_sellable_item("T3000002")
		gone = _make_shop_item("T3000003", custom_is_shop_item=0, custom_shopware_id="b4" * 16)
		with patch.object(client, "_send", FakeShop()):
			[payload] = [i.payload for i in build_payloads([item.name])]
		product = _shop_product(payload, prices=["81" * 16], visibilities=[("71" * 16, CHANNEL)])
		# equal in meaning: number format, category order, spelling of a line break, whitespace,
		# a trailing line break, empty markup, a missing translation for an empty text
		product["price"] = [{"currencyId": EUR, "net": 10, "gross": 11.900000000000002, "linked": True}]
		product["categories"].reverse()
		translations = {row["languageId"]: row for row in product["translations"]}
		translations[DE]["description"] = 'Zeile <br />\n Zeile<br><div class="marker"></div>'
		translations[EN] = {"languageId": EN}
		# real differences; writing the price drops the list price
		translations[FR]["name"] = "Autre nom"
		product["price"][0]["listPrice"] = {"currencyId": EUR, "net": 12, "gross": 14.28, "linked": True}
		product["translations"] = list(translations.values())

		shop = FakeShop([product])
		with patch.object(client, "_send", shop):
			counts = compare()

		content = frappe.get_last_doc("File", {"attached_to_doctype": "Shopware Settings"}).get_content()
		rows = [row for row in csv.reader(io.StringIO(content)) if row[0] == "T3000001"]
		self.assertEqual([row[2] for row in rows], ["listPrice", "rule prices", "name fr-FR"])
		self.assertEqual(rows[2][3:], ["Nom", "Autre nom"])
		self.assertIn(f"T3000002,{client.shopware_id('item', new.name)},New product", content)
		self.assertNotIn(gone.name, content)
		self.assertEqual(counts["rule prices"], 1)
		self.assertTrue(all(p == "oauth/token" or p.startswith("search/") for p in shop.paths()))

	def test_lists_different_properties(self):
		colour = _make_attribute("_Test Farbe", "rot")
		item = _make_sellable_item(
			"T3000010",
			custom_shopware_id="b6" * 16,
			custom_shop_properties=[{"attribute": colour.name, "attribute_value": "rot"}],
		)
		with patch.object(client, "_send", FakeShop()):
			[payload] = [i.payload for i in build_payloads([item.name])]

		product = _shop_product(
			{**payload, "properties": []}, visibilities=[("71" * 16, CHANNEL)], properties=["0e" * 16]
		)
		shop = FakeShop([product])
		with patch.object(client, "_send", shop):
			compare()

		content = frappe.get_last_doc("File", {"attached_to_doctype": "Shopware Settings"}).get_content()
		[row] = [row for row in csv.reader(io.StringIO(content)) if row[0] == "T3000010"]
		self.assertEqual(row[2:], ["properties", str([_option_id(colour, "rot")]), str(["0e" * 16])])


PAYLOAD_HOOK_CALLS = []


def add_test_field(items, context):
	PAYLOAD_HOOK_CALLS.append(sorted(item.name for item in items))
	for item in items:
		texts = item.payload["translations"][context.languages["de-DE"]]
		texts.setdefault("customFields", {})["test_field"] = item.name


def reject_marked(items, context):
	for item in items:
		if item.name.endswith("R"):
			item.payload, item.error = None, "Rejected by a hook"


class TestGenericProducts(ProductTestCase):
	"""Product number, payload hooks and delivery times."""

	def setUp(self):
		super().setUp()
		self.commit = patch.object(frappe.db, "commit").start()
		self.addCleanup(patch.stopall)
		PAYLOAD_HOOK_CALLS.clear()

	def test_an_empty_product_number_becomes_the_item_code_and_survives_a_rename(self):
		plain = _make_sellable_item("T9100001")
		numbered = _make_sellable_item("T9100002", custom_shop_product_number="N-9100002")
		self.assertEqual(plain.custom_shop_product_number, "T9100001")
		outside = _make_shop_item("T9100008", custom_is_shop_item=0)
		self.assertIsNone(outside.custom_shop_product_number)

		frappe.rename_doc("Item", plain.name, "T9100009", force=True)
		plain = frappe.get_doc("Item", "T9100009")
		self.assertEqual(plain.custom_shop_product_number, "T9100001")
		with patch.object(client, "_send", FakeShop()):
			built = {i.name: i.payload for i in build_payloads([plain.name, numbered.name])}
		self.assertEqual(built[plain.name]["productNumber"], "T9100001")
		self.assertEqual(built[numbered.name]["productNumber"], "N-9100002")

		with patch.object(client, "_send", FakeShop([_product("N-9100002", "92" * 16)])):
			link_products()
		self.assertEqual(frappe.db.get_value("Item", numbered.name, "custom_shopware_id"), "92" * 16)

	def test_a_product_number_belongs_to_one_shop_item(self):
		first = _make_shop_item("T9100003")
		numbered = _make_shop_item("T9100004", custom_shop_product_number="N-9100004")
		self.assertRaisesRegex(
			frappe.ValidationError,
			first.name,
			_make_shop_item,
			"T9100005",
			custom_shop_product_number="T9100003",
		)
		self.assertRaisesRegex(frappe.ValidationError, numbered.name, _make_shop_item, "N-9100004")
		# an Item outside the shop is not in the way
		_make_shop_item("T9100006", custom_is_shop_item=0, custom_shop_product_number="T9100003")
		first.custom_shop_product_number = "N-9100003"
		first.save()
		_make_shop_item("T9100007", custom_shop_product_number="T9100003")

	def test_payload_hooks_change_and_reject(self):
		changed = _make_sellable_item("T9200001")
		rejected = _make_sellable_item("T9200002R")
		without_price = _make_sellable_item("T9200003", price=None)
		leaving = _make_shop_item("T9200004", custom_is_shop_item=0, custom_shopware_id="94" * 16)
		hooks = [f"{__name__}.add_test_field", f"{__name__}.reject_marked"]

		shop = FakeShop(
			[
				{
					"id": "94" * 16,
					"productNumber": "T9200004",
					"active": True,
					"parentId": None,
					"childCount": 0,
				}
			]
		)
		with replaced_hooks(shopware_product_payloads=hooks), patch.object(client, "_send", shop):
			push([changed.name, rejected.name, without_price.name, leaving.name])

		# not the Item with an error, not the one only switched off
		self.assertEqual(PAYLOAD_HOOK_CALLS, [[changed.name, rejected.name]])
		sent = {row["id"]: row for request in shop.syncs() for row in _upserts(request)}
		payload = sent[client.shopware_id("item", changed.name)]
		self.assertEqual(payload["translations"][DE]["customFields"], {"test_field": changed.name})
		self.assertNotIn("customFields", payload["translations"][EN])
		self.assertNotIn(client.shopware_id("item", rejected.name), sent)
		self.assertEqual(
			frappe.db.get_value("Item", rejected.name, "custom_shop_sync_error"), "Rejected by a hook"
		)

		# what a hook adds is not compared
		product = _shop_product(payload, visibilities=[("71" * 16, CHANNEL)])
		for row in product["translations"]:
			row.pop("customFields", None)
		with (
			replaced_hooks(shopware_product_payloads=hooks),
			patch.object(client, "_send", FakeShop([product])),
		):
			compare()
		content = frappe.get_last_doc("File", {"attached_to_doctype": "Shopware Settings"}).get_content()
		rows = [row for row in csv.reader(io.StringIO(content)) if row[0] == changed.name]
		self.assertEqual(rows, [])

	def test_the_link_run_imports_the_shop_delivery_times(self):
		shop = FakeShop()
		shop.delivery_times.append({"id": "95" * 16, "name": "_Test Sofort"})
		with patch.object(client, "_send", shop):
			counts = link_products()
		self.assertEqual(
			frappe.db.get_value("Shopware Delivery Time", "1-3 Tage", "shopware_id"), DELIVERY_TIME
		)
		self.assertEqual(
			frappe.db.get_value("Shopware Delivery Time", "_Test Sofort", "shopware_id"), "95" * 16
		)
		self.assertEqual((counts["Delivery time linked"], counts["Delivery time created"]), (1, 1))
		self.assertTrue(all(p == "oauth/token" or p.startswith("search/") for p in shop.paths()))

		# renamed in the shop, or differing from a record only in case: no second record
		shop.delivery_times[0]["name"] = "1-3 Werktage"
		frappe.get_doc({"doctype": "Shopware Delivery Time", "delivery_time_name": "_Test Klein"}).insert()
		shop.delivery_times.append({"id": "96" * 16, "name": "_TEST KLEIN"})
		with patch.object(client, "_send", shop):
			counts = link_products()
		self.assertNotIn("Delivery time created", counts)
		self.assertEqual(counts["Delivery time linked"], 1)
		self.assertEqual(
			frappe.db.get_value("Shopware Delivery Time", "_Test Klein", "shopware_id"), "96" * 16
		)
		self.assertFalse(frappe.db.exists("Shopware Delivery Time", "1-3 Werktage"))

		# deleted in the shop and created again under the same name: the record gets the new ID
		shop.delivery_times[1]["id"] = "97" * 16
		with patch.object(client, "_send", shop):
			counts = link_products()
		self.assertEqual(counts["Delivery time linked"], 1)
		self.assertEqual(
			frappe.db.get_value("Shopware Delivery Time", "_Test Sofort", "shopware_id"), "97" * 16
		)

	def test_the_delivery_time_of_a_product(self):
		frappe.get_doc(
			{
				"doctype": "Shopware Delivery Time",
				"delivery_time_name": "_Test Umbenannt",
				"shopware_id": "96" * 16,
			}
		).insert()
		frappe.get_doc(
			{"doctype": "Shopware Delivery Time", "delivery_time_name": "_Test Unbekannt"}
		).insert()
		by_shop_name = _make_sellable_item("T9300001")
		by_record = _make_sellable_item("T9300002", custom_shop_delivery_time="_Test Umbenannt")
		unknown = _make_sellable_item("T9300003", custom_shop_delivery_time="_Test Unbekannt")
		without = _make_sellable_item("T9300004", custom_shopware_id="97" * 16)
		frappe.db.set_value("Item", without.name, "custom_shop_delivery_time", None)

		names = [by_shop_name.name, by_record.name, unknown.name, without.name]
		with patch.object(client, "_send", FakeShop()):
			built = {i.name: i for i in build_payloads(names)}
		self.assertEqual(built[by_shop_name.name].payload["deliveryTimeId"], DELIVERY_TIME)
		self.assertEqual(built[by_record.name].payload["deliveryTimeId"], "96" * 16)
		self.assertIn("no delivery time _Test Unbekannt", built[unknown.name].error)
		# the shop keeps the product's
		self.assertNotIn("deliveryTimeId", built[without.name].payload)

		product = _shop_product(built[without.name].payload, visibilities=[("71" * 16, CHANNEL)])
		product["deliveryTimeId"] = DELIVERY_TIME
		with patch.object(client, "_send", FakeShop([product])):
			counts = compare()
		self.assertNotIn("deliveryTimeId", counts)
		self.assertEqual(counts["Items without differences"], 1)


class TestShopItem(IntegrationTestCase):
	def test_only_a_shop_item_can_be_active_in_the_shop(self):
		item = _make_shop_item("T9500001", custom_is_shop_item=0)
		item.custom_shop_active = 1
		self.assertRaises(frappe.ValidationError, item.save, ignore_permissions=True)

		item.reload()
		item.custom_shop_active = item.custom_is_shop_item = 1
		item.save(ignore_permissions=True)


class TestShopCategories(IntegrationTestCase):
	def test_items_are_found_by_their_category(self):
		category = frappe.get_doc({"doctype": "Shop Category", "category_name": "Testkategorie"}).insert(
			ignore_permissions=True
		)
		item = _make_shop_item("T9500002", custom_is_shop_item=0)
		item.append("custom_shop_categories", {"category": category.name})
		item.save(ignore_permissions=True)

		links = get_open_count("Shop Category", category.name)["count"]["external_links_found"]
		self.assertEqual([(link["doctype"], link["count"]) for link in links], [("Item", 1)])
		self.assertEqual(frappe.get_all("Item", {"category": category.name}, pluck="name"), [item.name])
