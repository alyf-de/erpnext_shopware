import csv
import io
from unittest.mock import patch

import frappe
from frappe.utils import today

from erpnext_shopware.shopware import client
from erpnext_shopware.shopware.link import link_products
from erpnext_shopware.shopware.product import build_payloads, compare, push, transfer_item
from erpnext_shopware.shopware.tests.test_shopware import (
	CHANNEL,
	DE,
	FakeShop,
	ProductTestCase,
	ShopwareTestCase,
	_group,
	_group_id,
	_make_attribute,
	_make_sellable_item,
	_make_shop_item,
	_option,
	_option_id,
	_product,
	_shop_product,
	_translations,
	_upserts,
)

COLOUR_GROUP, BLUE, YELLOW, PLUG_GROUP, JACK = "b1" * 16, "c1" * 16, "c2" * 16, "b2" * 16, "c3" * 16
GROUPS = [
	_group(
		COLOUR_GROUP,
		("_Test Farbe", None, None),
		[_option(BLUE, ("blau", None, None)), _option(YELLOW, ("gelb", None, None))],
	),
	_group(PLUG_GROUP, ("_Test Stecker", None, None), [_option(JACK, ("Typ A", None, None))]),
]


def _attributes(name):
	return [(row.attribute, row.attribute_value) for row in frappe.get_doc("Item", name).attributes]


def _properties(name):
	return [
		(row.attribute, row.attribute_value) for row in frappe.get_doc("Item", name).custom_shop_properties
	]


def _result_rows(result):
	content = frappe.get_last_doc("File", {"attached_to_doctype": "Shopware Settings"}).get_content()
	return [row for row in csv.reader(io.StringIO(content)) if row[0] == result]


class TestLinkVariants(ShopwareTestCase):
	def test_a_family_becomes_template_and_variants(self):
		# as one family in the shop: the template neither stock nor sales Item, its variants both
		template = _make_shop_item("T9000001", is_sales_item=0)
		blue = _make_shop_item("T9000001-BL", is_stock_item=1)
		yellow = _make_shop_item("T9000001-GE", is_stock_item=1)
		products = [
			_product("T9000001", "91" * 16, child_count=2, en_name="Parent"),
			_product(
				"T9000001-BL",
				"92" * 16,
				parent_id="91" * 16,
				options=[BLUE],
				properties=[BLUE, JACK],
				en_name="Blue",
			),
			_product("T9000001-GE", "93" * 16, parent_id="91" * 16, options=[YELLOW], properties=[YELLOW]),
		]

		shop = FakeShop(products, groups=GROUPS)
		with patch.object(client, "_send", shop):
			counts = link_products()

		template.reload()
		self.assertEqual((template.has_variants, template.variant_based_on), (1, "Item Attribute"))
		self.assertEqual(_attributes(template.name), [("_Test Farbe", None)])
		self.assertEqual((template.is_stock_item, template.is_sales_item), (1, 1))
		for variant, value in ((blue, "blau"), (yellow, "gelb")):
			self.assertEqual(frappe.db.get_value("Item", variant.name, "variant_of"), template.name)
			self.assertEqual(_attributes(variant.name), [("_Test Farbe", value)])
		self.assertEqual(
			[frappe.db.get_value("Item", i.name, "custom_shopware_id") for i in (template, blue, yellow)],
			["91" * 16, "92" * 16, "93" * 16],
		)
		# the option is its attribute value, not a property too
		self.assertEqual(_properties(blue.name), [("_Test Stecker", "Typ A")])
		self.assertEqual(_properties(yellow.name), [])
		self.assertEqual(
			_translations(template, blue),
			{
				("Item", template.name, "item_name", "en"): "Parent",
				("Item", blue.name, "item_name", "en"): "Blue",
			},
		)
		self.assertEqual(counts["Converted to template and variants"], 1)
		[row] = _result_rows("Converted to template and variants")
		self.assertEqual(row[1:3], [template.item_code, "91" * 16])
		self.assertIn("is_stock_item", row[3])
		self.assertIn("is_sales_item", row[3])
		self.assertTrue(all(p == "oauth/token" or p.startswith("search/") for p in shop.paths()))

		# the template's next save copies its values to the variants: they stay stock and sales Items
		template.save()
		for variant in (blue, yellow):
			self.assertEqual(
				frappe.db.get_value("Item", variant.name, ["is_stock_item", "is_sales_item"]), (1, 1)
			)

		names = [template.name, blue.name, yellow.name]
		before = frappe.get_all("Item", {"name": ("in", names)}, ["*"], order_by="name")
		with patch.object(client, "_send", FakeShop(products, groups=GROUPS)):
			counts = link_products()
		self.assertEqual(frappe.get_all("Item", {"name": ("in", names)}, ["*"], order_by="name"), before)
		self.assertEqual(counts["Already converted"], 1)
		self.assertNotIn("Converted to template and variants", counts)

	def test_a_family_that_cannot_be_converted_stays_as_it_is(self):
		plug = _make_attribute("_Test Stecker", "Typ A")

		def family(number, *options, **template_values):
			"""Shop parent and variants, with an Item each; returns the Items."""
			parent_id = client.shopware_id("test", number)
			items = [_make_shop_item(f"{number}", **template_values)]
			products = [_product(number, parent_id, child_count=len(options))]
			for idx, option in enumerate(options):
				code = f"{number}-{idx}"
				items.append(_make_shop_item(f"{code}"))
				products.append(
					_product(code, client.shopware_id("test", code), parent_id=parent_id, options=[option])
				)
			return items, products

		unknown, unknown_products = family("T9100001", BLUE, "99" * 16)
		stocked, stocked_products = family("T9100002", BLUE)
		# the same option twice: ERPNext refuses the second variant
		twice, twice_products = family("T9100003", BLUE, BLUE)
		other, other_products = family(
			"T9100004", BLUE, has_variants=1, attributes=[{"attribute": plug.name}]
		)
		good, good_products = family("T9100005", BLUE, YELLOW)
		# its template carries the ID of another product
		mismatch, mismatch_products = family("T9100006", BLUE, custom_shopware_id="f9" * 16)
		frappe.get_doc(
			{
				"doctype": "Stock Ledger Entry",
				"item_code": stocked[1].name,
				"warehouse": frappe.db.get_value("Warehouse", {"is_group": 0}, "name"),
				"posting_date": today(),
				"is_cancelled": 0,
			}
		).db_insert()
		products = (
			unknown_products
			+ stocked_products
			+ twice_products
			+ other_products
			+ good_products
			+ mismatch_products
		)

		with patch.object(client, "_send", FakeShop(products, groups=GROUPS)):
			counts = link_products()

		rows = {row[1]: row[3] for row in _result_rows("Variants not converted")}
		self.assertIn("99" * 16, rows[unknown[0].item_code])
		self.assertIn(stocked[1].name, rows[stocked[0].item_code])
		self.assertIn("exists with same attributes", rows[twice[0].item_code])
		self.assertIn("T9100006", rows[""])
		[(_result, code, _id, note)] = _result_rows("Converted differently, not changed")
		self.assertEqual(code, other[0].item_code)
		self.assertIn(other[0].name, note)
		self.assertEqual(counts["Converted to template and variants"], 1)

		for item in unknown + stocked + twice + other[1:] + mismatch:
			self.assertEqual(
				frappe.db.get_value("Item", item.name, ["has_variants", "variant_of"]), (0, None), item.name
			)
			self.assertEqual(_attributes(item.name), [])
		self.assertEqual(_attributes(other[0].name), [("_Test Stecker", None)])
		# rolled back alone: the family after it is converted
		self.assertEqual(frappe.db.get_value("Item", good[2].name, "variant_of"), good[0].name)


def _make_template(code, attribute, **values):
	"""Priced while still a plain Item, as the converted ones are: ERPNext refuses a price for a template."""
	template = _make_sellable_item(code, **values)
	template.has_variants = 1
	template.set("attributes", [{"attribute": attribute.name}])
	template.save()
	return template


def _make_variant(template, attribute, value, **values):
	return _make_sellable_item(
		f"{template.name}-{value.upper()}",
		variant_of=template.name,
		attributes=[{"attribute": attribute.name, "attribute_value": value}],
		**values,
	)


def _unknown_delivery_time():
	return (
		frappe.get_doc({"doctype": "Shopware Delivery Time", "delivery_time_name": "_Test Unbekannt"})
		.insert()
		.name
	)


def _setting_id(product_id, option_id):
	return client.shopware_id("product_configurator_setting", f"{product_id}:{option_id}")


def _without_stock(payload):
	return {key: value for key, value in payload.items() if key != "stock"}


class TestVariantPush(ProductTestCase):
	def setUp(self):
		super().setUp()
		# push commits after each chunk; a real commit would end the test's savepoint
		patch.object(frappe.db, "commit").start()
		self.addCleanup(patch.stopall)
		self.colour = _make_attribute("_Test Farbe", "blau", "gelb", "rot")
		self.blue_id, self.yellow_id, self.red_id = (
			_option_id(self.colour, value) for value in ("blau", "gelb", "rot")
		)

	def test_template_goes_before_its_variants(self):
		plug = _make_attribute("_Test Stecker", "Typ A")
		template = _make_template("T8000001", self.colour)
		blue = _make_variant(
			template,
			self.colour,
			"blau",
			custom_shop_properties=[{"attribute": plug.name, "attribute_value": "Typ A"}],
		)
		yellow = _make_variant(template, self.colour, "gelb")
		# not on offer
		_make_variant(template, self.colour, "rot", custom_is_shop_item=0, custom_shop_active=0)

		shop = FakeShop()
		with patch.object(client, "_send", shop):
			push()

		colour_request, _plug_request, template_request, variant_request = shop.syncs()
		# used by variants only, and sent all the same
		self.assertEqual(colour_request[0]["payload"][0]["id"], _group_id(self.colour))
		template_id = client.shopware_id("item", template.name)
		[template_payload] = _upserts(template_request)
		self.assertEqual(template_payload["id"], template_id)
		self.assertNotIn("parentId", template_payload)
		self.assertEqual(
			template_payload["configuratorSettings"],
			[
				{"id": _setting_id(template_id, option_id), "optionId": option_id}
				for option_id in sorted((self.blue_id, self.yellow_id))
			],
		)
		blue_payload, yellow_payload = _upserts(variant_request)
		self.assertEqual(blue_payload["productNumber"], "T8000001-BLAU")
		self.assertEqual(blue_payload["parentId"], template_id)
		self.assertEqual(blue_payload["options"], [{"id": self.blue_id}])
		self.assertEqual(
			blue_payload["properties"],
			[{"id": option_id} for option_id in sorted((self.blue_id, _option_id(plug, "Typ A")))],
		)
		self.assertEqual(yellow_payload["options"], [{"id": self.yellow_id}])
		self.assertEqual(blue_payload["translations"], yellow_payload["translations"])
		self.assertEqual(frappe.db.get_value("Item", yellow.name, "custom_shopware_id"), yellow_payload["id"])

		shop = FakeShop(
			[
				_shop_product(_without_stock(payload))
				for payload in (template_payload, blue_payload, yellow_payload)
			]
		)
		with patch.object(client, "_send", shop):
			push()
		self.assertEqual(shop.syncs(), [])
		self.assertFalse(frappe.db.get_value("Item", blue.name, "custom_shop_sync_error"))

	def test_template_goes_with_the_lowest_price_of_its_shop_variants(self):
		# its own price dates from before the conversion: ERPNext refuses to change it
		template = _make_template("T8000007", self.colour, price=99)
		_make_variant(template, self.colour, "blau", price=12)
		yellow = _make_variant(template, self.colour, "gelb", price=11)
		_make_variant(template, self.colour, "rot", price=5, custom_is_shop_item=0, custom_shop_active=0)

		with patch.object(client, "_send", FakeShop()):
			[payload] = [item.payload for item in build_payloads([template.name])]
		self.assertEqual(payload["price"][0]["net"], 11)

		# a price of zero counts as none, as on the variant itself
		frappe.db.set_value("Item Price", {"item_code": yellow.name}, "price_list_rate", 0)
		with patch.object(client, "_send", FakeShop()):
			[payload] = [item.payload for item in build_payloads([template.name])]
		self.assertEqual(payload["price"][0]["net"], 12)

		frappe.db.delete("Item Price", {"item_code": ("like", f"{template.name}-%")})
		with patch.object(client, "_send", FakeShop()):
			[item] = build_payloads([template.name])
		self.assertIsNone(item.payload)
		self.assertIn("No variant", item.error)

	def test_an_emptied_description_goes_as_no_text(self):
		# without a text of its own a variant shows its parent product's
		template = _make_template("T8000009", self.colour)
		blue = _make_variant(
			template, self.colour, "blau", description='<div class="ql-editor read-mode"><p><br></p></div>'
		)
		with patch.object(client, "_send", FakeShop()):
			[payload] = [item.payload for item in build_payloads([blue.name])]
		self.assertIsNone(payload["translations"][DE]["description"])

	def test_shop_rows_keep_their_ids_and_rows_no_longer_on_offer_go(self):
		template = _make_template("T8000002", self.colour, custom_shopware_id="81" * 16)
		blue = _make_variant(template, self.colour, "blau", custom_shopware_id="82" * 16)
		_make_variant(template, self.colour, "gelb")
		with patch.object(client, "_send", FakeShop()):
			payloads = {i.name: i.payload for i in build_payloads([template.name, blue.name])}
		template_product = {
			**_shop_product(payloads[template.name], visibilities=[("71" * 16, CHANNEL)]),
			"childCount": 2,
			"configuratorSettings": [
				{"id": "d1" * 16, "optionId": self.blue_id},
				{"id": "d9" * 16, "optionId": self.red_id},
			],
		}
		blue_product = _shop_product(payloads[blue.name], visibilities=[("72" * 16, CHANNEL)])
		blue_product["options"] = [{"id": self.blue_id}, {"id": self.red_id}]

		shop = FakeShop([template_product, blue_product])
		with patch.object(client, "_send", shop):
			push([template.name, blue.name])

		_attribute_request, template_request, variant_request = shop.syncs()
		operations = {(op["entity"], op["action"]): op["payload"] for op in template_request}
		[upsert] = operations["product", "upsert"]
		self.assertCountEqual(
			upsert["configuratorSettings"],
			[
				{"id": "d1" * 16, "optionId": self.blue_id},
				{"id": _setting_id("81" * 16, self.yellow_id), "optionId": self.yellow_id},
			],
		)
		self.assertEqual(operations["product_configurator_setting", "delete"], [{"id": "d9" * 16}])
		operations = {(op["entity"], op["action"]): op["payload"] for op in variant_request}
		self.assertEqual(
			operations["product_option", "delete"], [{"productId": "82" * 16, "optionId": self.red_id}]
		)

		# the shop's IDs are not part of the hash
		shop.calls.clear()
		with patch.object(client, "_send", shop):
			push([template.name, blue.name])
		self.assertEqual(shop.syncs(), [])

	def test_a_structure_other_than_in_the_shop_is_not_written(self):
		plain = _make_sellable_item("T8000010", custom_shopware_id="a0" * 16)
		template = _make_template("T8000011", self.colour, custom_shopware_id="a1" * 16)
		elsewhere = _make_variant(template, self.colour, "blau", custom_shopware_id="a2" * 16)
		parent = _make_variant(template, self.colour, "gelb", custom_shopware_id="a3" * 16)
		items = (plain, template, elsewhere, parent)
		with patch.object(client, "_send", FakeShop()):
			payloads = {i.name: i.payload for i in build_payloads([i.name for i in items])}
		products = [
			{**_shop_product(payloads[plain.name]), "childCount": 1},
			{**_shop_product(payloads[template.name]), "parentId": "9f" * 16},
			{**_shop_product(payloads[elsewhere.name]), "parentId": "9f" * 16},
			{**_shop_product(payloads[parent.name]), "childCount": 1},
		]

		shop = FakeShop(products)
		with patch.object(client, "_send", shop):
			push([i.name for i in items])

		self.assertEqual([op for request in shop.syncs() for op in request if op["entity"] == "product"], [])
		errors = {i.name: frappe.db.get_value("Item", i.name, "custom_shop_sync_error") for i in items}
		self.assertIn("in ERPNext neither", errors[plain.name])
		self.assertIn("in ERPNext a template", errors[template.name])
		self.assertIn("another parent product", errors[elsewhere.name])
		self.assertIn("is a parent product", errors[parent.name])

	def test_a_variant_needs_its_template_and_attribute_values_in_the_shop(self):
		outside = _make_template("T8000020", self.colour, custom_is_shop_item=0, custom_shop_active=0)
		of_outside = _make_variant(outside, self.colour, "blau")
		failing = _make_template("T8000021", self.colour, custom_shop_delivery_time=_unknown_delivery_time())
		of_failing = _make_variant(failing, self.colour, "blau")
		length = frappe.get_doc(
			{
				"doctype": "Item Attribute",
				"attribute_name": "_Test Länge",
				"numeric_values": 1,
				"from_range": 1,
				"to_range": 10,
				"increment": 1,
			}
		).insert(ignore_permissions=True)
		numeric = _make_sellable_item("T8000022")
		numeric.has_variants = 1
		numeric.append(
			"attributes",
			{"attribute": length.name, "numeric_values": 1, "from_range": 1, "to_range": 10, "increment": 1},
		)
		numeric.save()
		of_numeric = _make_sellable_item(
			"T8000022-5",
			variant_of=numeric.name,
			attributes=[{"attribute": length.name, "attribute_value": "5"}],
		)
		by_manufacturer = _make_sellable_item(
			"T8000023", price=None, has_variants=1, variant_based_on="Manufacturer"
		)
		without_attributes = _make_sellable_item(
			"T8000023-1", variant_of=by_manufacturer.name, variant_based_on="Manufacturer"
		)

		shop = FakeShop()
		with patch.object(client, "_send", shop):
			push()

		def error(item):
			return frappe.db.get_value("Item", item.name, "custom_shop_sync_error")

		self.assertIn(f"template {outside.name} is not a shop Item", error(of_outside))
		self.assertIn("no delivery time", error(failing))
		self.assertIn(f"template {failing.name} is not in the shop yet", error(of_failing))
		self.assertIn("_Test Länge is numeric", error(of_numeric))
		self.assertIn("no attributes", error(without_attributes))
		sent = {row["id"] for request in shop.syncs() for row in _upserts(request)}
		for item in (of_outside, of_failing, of_numeric, without_attributes):
			self.assertNotIn(client.shopware_id("item", item.name), sent)

	def test_variants_wait_while_the_shop_rejects_their_new_template(self):
		template = _make_template("T8000040", self.colour)
		blue = _make_variant(template, self.colour, "blau")
		template_id = client.shopware_id("item", template.name)

		shop = FakeShop(rejected=[template_id])
		with patch.object(client, "_send", shop):
			push()

		sent = {row["id"] for request in shop.syncs() for row in _upserts(request)}
		self.assertNotIn(client.shopware_id("item", blue.name), sent)
		self.assertIn(
			"is not in the shop yet", frappe.db.get_value("Item", blue.name, "custom_shop_sync_error")
		)

	def test_transfer_item_sends_a_variant_with_its_template(self):
		template = _make_template("T8000030", self.colour, custom_shopware_id="b0" * 16)
		blue = _make_variant(template, self.colour, "blau")
		_make_variant(template, self.colour, "gelb")

		shop = FakeShop()
		with patch.object(client, "_send", shop):
			transfer_item(blue.name)
		attribute_request, template_request, variant_request = shop.syncs()
		self.assertEqual(attribute_request[0]["payload"][0]["id"], _group_id(self.colour))
		# the template too: its choices have to offer the variant
		[payload] = _upserts(template_request)
		self.assertEqual(payload["id"], "b0" * 16)
		self.assertIn(self.blue_id, [setting["optionId"] for setting in payload["configuratorSettings"]])
		[payload] = _upserts(variant_request)
		self.assertEqual(
			(payload["id"], payload["parentId"]), (client.shopware_id("item", blue.name), "b0" * 16)
		)

		shop = FakeShop()
		with patch.object(client, "_send", shop):
			transfer_item(template.name)
		_attribute_request, product_request = shop.syncs()
		[payload] = _upserts(product_request)
		self.assertEqual(
			[setting["optionId"] for setting in payload["configuratorSettings"]],
			sorted((self.blue_id, self.yellow_id)),
		)

		# a template that failed is reported on the variant's form too
		frappe.db.set_value("Item", template.name, "custom_shop_delivery_time", _unknown_delivery_time())
		with patch.object(client, "_send", FakeShop()), patch.object(frappe, "msgprint") as msgprint:
			transfer_item(blue.name)
		self.assertIsNone(frappe.db.get_value("Item", blue.name, "custom_shop_sync_error"))
		self.assertIn(f"{template.name}: ", msgprint.call_args.args[0])
		self.assertEqual(msgprint.call_args.kwargs["indicator"], "red")

	def test_compare_lists_parent_options_and_configurator(self):
		template = _make_template("T8000040", self.colour, custom_shopware_id="c0" * 16)
		blue = _make_variant(template, self.colour, "blau", custom_shopware_id="c1" * 16)
		with patch.object(client, "_send", FakeShop()):
			payloads = {i.name: i.payload for i in build_payloads([template.name, blue.name])}
		template_product = {
			**_shop_product(payloads[template.name], visibilities=[("71" * 16, CHANNEL)]),
			"configuratorSettings": [],
		}
		# a plain product in the shop yet
		blue_product = {
			**_shop_product(payloads[blue.name], visibilities=[("72" * 16, CHANNEL)]),
			"parentId": None,
			"options": [],
		}

		with patch.object(client, "_send", FakeShop([template_product, blue_product])):
			compare()

		content = frappe.get_last_doc("File", {"attached_to_doctype": "Shopware Settings"}).get_content()
		rows = list(csv.reader(io.StringIO(content)))
		self.assertEqual(
			[row[2:] for row in rows if row[0] == template.name],
			[["configuratorSettings", str([self.blue_id]), "[]"]],
		)
		self.assertEqual(
			[row[2:] for row in rows if row[0] == blue.name],
			[["parentId", "c0" * 16, ""], ["options", str([self.blue_id]), "[]"]],
		)
