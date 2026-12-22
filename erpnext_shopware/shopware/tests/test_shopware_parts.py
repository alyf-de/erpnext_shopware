import csv
import io
from unittest.mock import patch

import frappe

from erpnext_shopware.shopware import client
from erpnext_shopware.shopware.link import link_products
from erpnext_shopware.shopware.product import build_payloads, compare, push
from erpnext_shopware.shopware.tests.test_shopware import (
	CHANNEL,
	DE,
	FakeShop,
	ProductTestCase,
	_group,
	_group_id,
	_make_attribute,
	_make_category,
	_make_sellable_item,
	_make_shop_item,
	_option,
	_option_id,
	_product,
	_shop_product,
	_translations,
	_upserts,
)
from erpnext_shopware.shopware.tests.test_shopware_cross_selling import _list
from erpnext_shopware.shopware.tests.test_shopware_images import (
	MediaShop,
	_by_operation,
	_make_file,
	_md5,
	_png,
	_shop_media,
)
from erpnext_shopware.shopware.tests.test_shopware_variants import (
	BLUE,
	GROUPS,
	JACK,
	_make_template,
	_make_variant,
)

PARTS = ("images", "cross_selling", "categories", "properties", "texts")
# what each part adds to a payload
KEYS = {
	"images": {"media", "coverId"},
	"cross_selling": {"crossSellings"},
	"categories": {"categories"},
	"properties": {"properties"},
	"texts": set(),
}
TEXTS = {"description", "metaTitle", "metaDescription"}


def _product_syncs(shop):
	"""The sync requests for products; the Item Attributes go in requests of their own."""
	return [
		request for request in shop.syncs() if any(operation["entity"] == "product" for operation in request)
	]


class TestParts(ProductTestCase):
	def setUp(self):
		super().setUp()
		# push commits after each chunk; a real commit would end the test's savepoint
		patch.object(frappe.db, "commit").start()
		self.addCleanup(patch.stopall)

	def _maintain(self, *parts):
		self.settings.update({f"maintain_{part}": int(part in parts) for part in PARTS})
		self.settings.save(ignore_permissions=True)

	def _full_item(self, code, **values):
		colour = _make_attribute(f"_Test Farbe {code}", "rot")
		return _make_sellable_item(
			code,
			description="<p>Text</p>",
			custom_shop_meta_title="Titel",
			custom_shop_categories=[{"category": _make_category("c1" * 16).name}],
			custom_shop_properties=[{"attribute": colour.name, "attribute_value": "rot"}],
			custom_shop_images=[{"image": _make_file("_test_teil", (203, 0, 0)).file_url}],
			**values,
		)

	def _shop_product_with_more(self, item):
		"""The Item's product, with content in every part that ERPNext does not have."""
		with patch.object(client, "_send", FakeShop()):
			[built] = build_payloads([item.name])
		product = _shop_product(
			built.payload,
			categories=["c9" * 16],
			properties=["e9" * 16],
			visibilities=[("71" * 16, CHANNEL)],
			media=[_shop_media("a9" * 16, "b9" * 16, 0, file_hash="f9" * 16)],
		)
		product["crossSellings"] = [_list("d9" * 16, ("_Test Liste", None, None), [(1, "9" * 32)])]
		translations = {row["languageId"]: row for row in product["translations"]}
		translations[DE]["description"] = "<p>Text aus dem Shop</p>"
		return product

	def test_a_part_the_shop_maintains_is_neither_sent_nor_deleted(self):
		item = self._full_item("T6800001", custom_shopware_id="80" * 16)
		product = self._shop_product_with_more(item)

		self._maintain()
		shop = MediaShop([product])
		with patch.object(client, "_send", shop):
			push([item.name], force=True)

		[request] = _product_syncs(shop)
		self.assertEqual([(op["entity"], op["action"]) for op in request], [("product", "upsert")])
		[payload] = _upserts(request)
		self.assertFalse(payload.keys() & set().union(*KEYS.values()))
		self.assertEqual(payload["translations"][DE].keys(), {"name"})
		self.assertEqual(shop.media_calls(), [])
		self.assertFalse(frappe.db.get_value("Item", item.name, "custom_shop_sync_error"))

	def test_ticking_a_part_sends_every_item_again_also_one_without_data(self):
		item = _make_sellable_item("T6800010")
		self._maintain()
		shop = MediaShop()
		with patch.object(client, "_send", shop):
			push()
		[payload] = _upserts(shop.syncs()[0])
		product = _shop_product(
			{**payload, "categories": [], "properties": [], "crossSellings": []},
			visibilities=[("71" * 16, CHANNEL)],
		)

		ticked = []
		for part in PARTS:
			with self.subTest(part=part):
				shop = MediaShop([product])
				with patch.object(client, "_send", shop):
					push()
				self.assertEqual(shop.syncs(), [], "unchanged settings send nothing")

				ticked.append(part)
				self._maintain(*ticked)
				with patch.object(client, "_send", shop):
					push()
				[request] = shop.syncs()
				[payload] = _upserts(request)
				self.assertEqual(payload["id"], client.shopware_id("item", item.name))
				self.assertLessEqual(KEYS[part], payload.keys())
				if part == "texts":
					self.assertLessEqual(TEXTS, payload["translations"][DE].keys())

		self.assertEqual((payload["media"], payload["coverId"]), ([], None))
		self.assertEqual(
			(payload["categories"], payload["properties"], payload["crossSellings"]), ([], [], [])
		)
		self.assertIsNone(payload["translations"][DE]["description"])

	def test_unticking_a_part_sends_every_item_once_without_it(self):
		item = self._full_item("T6800020", custom_shopware_id="82" * 16)
		product = self._shop_product_with_more(item)
		shop = MediaShop([product], media={"b9" * 16: True})
		with patch.object(client, "_send", shop):
			push()
		self.assertEqual(len(_product_syncs(shop)), 1)

		self._maintain("cross_selling", "categories", "properties", "texts")
		shop = MediaShop([product])
		with patch.object(client, "_send", shop):
			push()
		[request] = _product_syncs(shop)
		self.assertNotIn("media", _upserts(request)[0])
		self.assertFalse({("product_media", "delete"), ("media", "delete")} & _by_operation(request).keys())
		self.assertEqual(shop.media_calls(), [])

		shop = MediaShop([product])
		with patch.object(client, "_send", shop):
			push()
		self.assertEqual(_product_syncs(shop), [])

	def test_an_error_in_a_part_the_shop_maintains_does_not_keep_the_item_out(self):
		category = _make_category("c3" * 16)
		category.db_set("shopware_id", None)
		item = _make_sellable_item(
			"T6800030",
			custom_shop_images=[{"image": "/files/_test_nicht_da.png"}],
			custom_shop_categories=[{"category": category.name}],
		)
		with patch.object(client, "_send", FakeShop()):
			[built] = build_payloads([item.name])
		self.assertIn("Shop Images, row 1", built.error)
		self.assertIn("has no Shopware ID", built.error)

		self._maintain("cross_selling", "properties", "texts")
		with patch.object(client, "_send", FakeShop()):
			[built] = build_payloads([item.name])
		self.assertIsNone(built.error)
		self.assertFalse(built.payload.keys() & {"media", "categories"})

	def test_variants_and_their_options_go_whatever_erpnext_maintains(self):
		colour = _make_attribute("_Test Farbe Teil", "blau", "gelb")
		template = _make_template("T6800060", colour)
		blue = _make_variant(template, colour, "blau")
		blue_id = _option_id(colour, "blau")

		self._maintain()
		shop = FakeShop()
		with patch.object(client, "_send", shop):
			push()
		attribute_request, template_request, variant_request = shop.syncs()
		self.assertEqual(attribute_request[0]["payload"][0]["id"], _group_id(colour))
		[template_payload] = _upserts(template_request)
		self.assertEqual([row["optionId"] for row in template_payload["configuratorSettings"]], [blue_id])
		[payload] = _upserts(variant_request)
		self.assertEqual(payload["parentId"], template_payload["id"])
		self.assertEqual(payload["options"], [{"id": blue_id}])
		self.assertNotIn("properties", payload)

		# an option that is not the variant's goes, the shop's properties stay
		product = _shop_product(
			{**payload, "categories": [], "properties": [], "crossSellings": []},
			properties=["e9" * 16],
			visibilities=[("71" * 16, CHANNEL)],
		)
		product["options"] = [*payload["options"], {"id": "0f" * 16}]
		shop = FakeShop([product])
		with patch.object(client, "_send", shop):
			push([blue.name], force=True)
		[request] = _product_syncs(shop)
		operations = _by_operation(request)
		self.assertEqual(
			operations["product_option", "delete"], [{"productId": payload["id"], "optionId": "0f" * 16}]
		)
		self.assertNotIn(("product_property", "delete"), operations)

	def test_the_link_run_converts_variants_whatever_erpnext_maintains(self):
		template, blue = _make_shop_item("T6800070"), _make_shop_item("T6800070-BL")
		products = [
			_product("T6800070", "87" * 16, child_count=1),
			_product("T6800070-BL", "88" * 16, parent_id="87" * 16, options=[BLUE], properties=[BLUE, JACK]),
		]

		self._maintain()
		with patch.object(client, "_send", FakeShop(products, groups=GROUPS)):
			counts = link_products()

		self.assertEqual(counts["Converted to template and variants"], 1)
		variant = frappe.get_doc("Item", blue.name)
		self.assertEqual(variant.variant_of, template.name)
		self.assertEqual(
			[(row.attribute, row.attribute_value) for row in variant.attributes], [("_Test Farbe", "blau")]
		)
		self.assertEqual(variant.custom_shop_properties, [])

	def test_a_part_the_shop_maintains_is_not_compared(self):
		item = self._full_item("T6800040", custom_shopware_id="84" * 16)
		product = self._shop_product_with_more(item)

		def fields():
			with patch.object(client, "_send", FakeShop([product])):
				counts = compare()
			content = frappe.get_last_doc("File", {"attached_to_doctype": "Shopware Settings"}).get_content()
			rows = [row for row in csv.reader(io.StringIO(content)) if row[0] == item.item_code]
			return [row[2] for row in rows], counts

		self.assertEqual(
			fields()[0],
			["categories", "properties", "crossSellings", "images", "cover", "description de-DE"],
		)
		self._maintain()
		differing, counts = fields()
		self.assertEqual(differing, [])
		self.assertEqual(counts["Items without differences"], 1)

	def test_the_link_run_imports_only_what_erpnext_maintains(self):
		colour = _make_attribute(
			"_Test Farbe Teil", {"attribute_value": "rot", "custom_shopware_id": "c1" * 16}
		)
		colour.db_set("custom_shopware_id", "b1" * 16)
		item, other = _make_shop_item("T6800050"), _make_shop_item("T6800051")
		content = _png((204, 0, 0))
		media = _shop_media("a1" * 16, "b2" * 16, 0, file_hash=_md5(content), path="media/1/teil.png")
		media["media"].update(
			fileName="_test_teil", fileExtension="png", url="https://shop.example/media/1/teil.png"
		)
		products = [
			_product(
				"T6800050",
				"85" * 16,
				properties=["c1" * 16],
				cross_sellings=[_list("d1" * 16, ("_Test Zubehör Teil", None, None), [(1, "86" * 16)])],
				media=[media],
				cover_id="a1" * 16,
				en_name="English name",
				en_description="<p>English</p>",
			),
			_product("T6800051", "86" * 16),
		]

		def link():
			shop = MediaShop(products, downloads={media["media"]["url"]: content})
			shop.groups = [
				_group("b1" * 16, (colour.name, None, None), [_option("c1" * 16, ("rot", None, None))])
			]
			with patch.object(client, "_send", shop):
				link_products()
			return frappe.get_doc("Item", item.name), shop

		self._maintain()
		doc, shop = link()
		self.assertEqual(doc.custom_shopware_id, "85" * 16)
		self.assertEqual(_translations(doc), {("Item", item.name, "item_name", "en"): "English name"})
		self.assertEqual(
			(doc.custom_shop_properties, doc.custom_shop_cross_selling, doc.custom_shop_images), ([], [], [])
		)
		self.assertNotIn(media["media"]["url"], shop.paths())
		self.assertFalse(
			frappe.db.exists("Shopware Cross-Selling Group", {"group_name": "_Test Zubehör Teil"})
		)

		self._maintain(*PARTS)
		doc, shop = link()
		self.assertEqual(_translations(doc)["Item", item.name, "description", "en"], "<p>English</p>")
		self.assertEqual([row.attribute_value for row in doc.custom_shop_properties], ["rot"])
		self.assertEqual([row.item for row in doc.custom_shop_cross_selling], [other.name])
		self.assertEqual(len(doc.custom_shop_images), 1)
