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
	EN,
	FR,
	FakeShop,
	ProductTestCase,
	ShopwareTestCase,
	_make_attribute,
	_make_sellable_item,
	_make_shop_item,
	_make_translation,
	_names,
	_product,
	_shop_product,
	_translations,
)
from erpnext_shopware.shopware.tests.test_shopware_variants import _make_template, _make_variant
from erpnext_shopware.shopware.translation_overview import get_texts

GROUP = "Shopware Cross-Selling Group"


def _make_group(name, position=0, mutual=0):
	return frappe.get_doc(
		{"doctype": GROUP, "group_name": name, "position": position, "mutual": mutual}
	).insert(ignore_permissions=True)


def _rows(item):
	return [
		(row.cross_selling_group, row.item)
		for row in frappe.get_doc("Item", item.name).custom_shop_cross_selling
	]


def _list_id(product_id, group):
	return client.shopware_id("product_cross_selling", f"{product_id}:{group.name}")


def _row_id(list_id, product_id):
	return client.shopware_id("product_cross_selling_assigned_products", f"{list_id}:{product_id}")


def _operations(sync_request):
	return {(op["entity"], op["action"]): op["payload"] for op in sync_request}


class TestCrossSellingRules(ShopwareTestCase):
	def setUp(self):
		super().setUp()
		self.mutual = _make_group("_Test Gruppe gegenseitig", mutual=1)
		self.one_way = _make_group("_Test Gruppe einseitig")
		self.first, self.second, self.third = (_make_shop_item(f"T6600{n:03}") for n in (1, 2, 3))

	def test_a_repeated_row_is_dropped_and_the_first_kept(self):
		item = self.first
		for group, target in (
			(self.one_way, self.second),
			(self.one_way, self.third),
			(self.one_way, self.second),
			# the same Item in another group stays
			(self.mutual, self.second),
		):
			item.append("custom_shop_cross_selling", {"cross_selling_group": group.name, "item": target.name})
		frappe.clear_messages()
		item.save()

		self.assertEqual(
			[(row.idx, row.cross_selling_group, row.item) for row in item.reload().custom_shop_cross_selling],
			[
				(1, self.one_way.name, self.second.name),
				(2, self.one_way.name, self.third.name),
				(3, self.mutual.name, self.second.name),
			],
		)
		self.assertIn("were removed", str(frappe.message_log))
		self.assertEqual(_rows(self.second), [(self.mutual.name, item.name)])

	def test_a_row_listing_the_item_itself_is_dropped(self):
		item = self._add(self.first, self.mutual, self.second)
		# as a merge of the listed Item into this one leaves it
		frappe.db.set_value("Item Shop Cross-Selling", {"parent": item.name}, "item", item.name)
		second_modified = frappe.db.get_value("Item", self.second.name, "modified")

		item = frappe.get_doc("Item", item.name)
		frappe.clear_messages()
		item.save()

		self.assertEqual(_rows(item), [])
		self.assertIn("were removed", str(frappe.message_log))
		self.assertEqual(frappe.db.get_value("Item", self.second.name, "modified"), second_modified)

	def test_an_item_left_with_a_duplicate_by_a_merge_is_saved_by_the_mirror(self):
		listing = self._add(self.third, self.one_way, self.first)
		self._add(listing, self.one_way, self.second)
		frappe.rename_doc("Item", self.second.name, self.first.name, merge=True)
		self.assertEqual(_rows(listing), [(self.one_way.name, self.first.name)] * 2)

		other = _make_shop_item("T6600004")
		self._add(other, self.mutual, listing)

		self.assertEqual(
			_rows(listing), [(self.one_way.name, self.first.name), (self.mutual.name, other.name)]
		)

	def _add(self, item, group, target):
		item = frappe.get_doc("Item", item.name)
		item.append("custom_shop_cross_selling", {"cross_selling_group": group.name, "item": target.name})
		item.save()
		return item

	def test_a_mutual_group_mirrors_added_and_removed_items(self):
		item = self._add(self.first, self.mutual, self.second)
		self._add(item, self.one_way, self.third)

		self.assertEqual(_rows(self.second), [(self.mutual.name, item.name)])
		self.assertEqual(_rows(self.third), [])
		self.assertEqual(
			frappe.db.get_value("Item Shop Cross-Selling", {"parent": self.second.name}, "item_name"),
			"Testartikel",
		)

		# ticking it later completes nothing by itself
		self.one_way.mutual = 1
		self.one_way.save()
		self._add(item, self.mutual, self.third)
		self.assertEqual(_rows(self.third), [(self.mutual.name, item.name)])

		item.reload()
		item.set("custom_shop_cross_selling", [])
		item.save()
		self.assertEqual(_rows(self.second), [])
		self.assertEqual(_rows(self.third), [])

	def test_an_item_already_listing_the_other_one_is_not_saved_again(self):
		self.mutual.db_set("mutual", 0)
		self._add(self.second, self.mutual, self.first)
		self.mutual.db_set("mutual", 1)
		modified = frappe.db.get_value("Item", self.second.name, "modified")

		self._add(self.first, self.mutual, self.second)

		self.assertEqual(_rows(self.second), [(self.mutual.name, self.first.name)])
		self.assertEqual(frappe.db.get_value("Item", self.second.name, "modified"), modified)

	def test_a_variant_listing_its_template_leaves_the_other_variants_alone(self):
		colour = _make_attribute("_Test Farbe", "blau", "gelb")
		template = _make_shop_item("T6600010", has_variants=1, attributes=[{"attribute": colour.name}])
		blue, yellow = (
			_make_shop_item(
				f"T6600010-{value.upper()}",
				variant_of=template.name,
				attributes=[{"attribute": colour.name, "attribute_value": value}],
			)
			for value in ("blau", "gelb")
		)
		modified = frappe.db.get_value("Item", yellow.name, "modified")

		blue = self._add(blue, self.mutual, template)

		self.assertEqual(_rows(template), [(self.mutual.name, blue.name)])
		self.assertEqual(frappe.db.get_value("Item", yellow.name, "modified"), modified)
		blue.save()


class TestCrossSellingPush(ProductTestCase):
	def setUp(self):
		super().setUp()
		# push commits after each chunk; a real commit would end the test's savepoint
		patch.object(frappe.db, "commit").start()
		self.addCleanup(patch.stopall)
		self.accessories = _make_group("_Test Zubehör", position=2)
		self.spares = _make_group("_Test Ersatzteile", position=1)
		self.first = _make_shop_item("T6610001", custom_shopware_id="61" * 16)
		self.second = _make_shop_item("T6610002", custom_shopware_id="62" * 16)
		self.unsent = _make_shop_item("T6610003")

	def _cross_selling(self, *rows):
		return [{"cross_selling_group": group.name, "item": item.name} for group, item in rows]

	def test_one_list_per_group_in_the_order_of_groups_and_rows(self):
		_make_translation(self.accessories, "group_name", "en", "Accessories")
		item = _make_sellable_item(
			"T6610010",
			custom_shop_cross_selling=self._cross_selling(
				(self.accessories, self.second),
				(self.spares, self.first),
				(self.accessories, self.unsent),
				(self.accessories, self.first),
			),
		)

		with patch.object(client, "_send", FakeShop()):
			[payload] = [i.payload for i in build_payloads([item.name])]

		product_id = payload["id"]
		spares_id, accessories_id = _list_id(product_id, self.spares), _list_id(product_id, self.accessories)
		self.assertEqual(
			payload["crossSellings"],
			[
				{
					"id": spares_id,
					"type": "productList",
					"active": True,
					"position": 1,
					"translations": {
						DE: {"name": "_Test Ersatzteile"},
						EN: {"name": None},
						FR: {"name": None},
					},
					"assignedProducts": [
						{"id": _row_id(spares_id, "61" * 16), "productId": "61" * 16, "position": 1}
					],
				},
				{
					"id": accessories_id,
					"type": "productList",
					"active": True,
					"position": 2,
					"translations": {
						DE: {"name": "_Test Zubehör"},
						EN: {"name": "Accessories"},
						FR: {"name": None},
					},
					# the Item not in the shop yet is left out
					"assignedProducts": [
						{"id": _row_id(accessories_id, "62" * 16), "productId": "62" * 16, "position": 1},
						{"id": _row_id(accessories_id, "61" * 16), "productId": "61" * 16, "position": 2},
					],
				},
			],
		)

		texts = get_texts(doctype=GROUP)["rows"]
		self.assertIn(
			("_Test Zubehör", "Accessories"),
			[(row["source_text"], row["translations"]["en"]) for row in texts],
		)

	def test_an_item_without_rows_sends_an_empty_list(self):
		item = _make_sellable_item("T6610011")
		with patch.object(client, "_send", FakeShop()):
			[payload] = [i.payload for i in build_payloads([item.name])]
		self.assertEqual(payload["crossSellings"], [])

	def test_a_variant_with_rows_lists_its_templates_first_one_without_inherits(self):
		colour = _make_attribute("_Test Farbe", "blau", "gelb")
		template = _make_template("T6610020", colour)
		blue = _make_variant(template, colour, "blau", custom_shopware_id="6b" * 16)
		yellow = _make_variant(template, colour, "gelb")
		template.reload()
		template.set(
			"custom_shop_cross_selling",
			# a row listing the variant itself is left out of its own list
			self._cross_selling((self.accessories, self.first), (self.accessories, blue)),
		)
		template.save()
		blue.reload()
		blue.set(
			"custom_shop_cross_selling",
			self._cross_selling((self.accessories, self.second), (self.accessories, self.first)),
		)
		blue.save()

		with patch.object(client, "_send", FakeShop()):
			payloads = {i.name: i.payload for i in build_payloads([template.name, blue.name, yellow.name])}

		def listed(name):
			return [
				[row["productId"] for row in cross_selling["assignedProducts"]]
				for cross_selling in payloads[name]["crossSellings"]
			]

		self.assertEqual(listed(template.name), [["61" * 16, "6b" * 16]])
		self.assertEqual(listed(blue.name), [["61" * 16, "62" * 16]])
		self.assertEqual(listed(yellow.name), [])

	def test_a_new_site_does_not_copy_a_templates_rows_to_its_variants(self):
		settings = frappe.get_doc("Item Variant Settings")
		settings.set_default_fields()
		self.assertNotIn("custom_shop_cross_selling", [row.field_name for row in settings.fields])

	def test_lists_and_rows_not_in_erpnext_are_deleted_dynamic_lists_stay(self):
		item = _make_sellable_item(
			"T6610030",
			custom_shopware_id="6c" * 16,
			custom_shop_cross_selling=self._cross_selling((self.accessories, self.first)),
		)
		with patch.object(client, "_send", FakeShop()):
			[payload] = [i.payload for i in build_payloads([item.name])]
		product = _shop_product(payload)
		[ours] = product["crossSellings"]
		ours["assignedProducts"].append({"id": "e4" * 16, "productId": "69" * 16, "position": 2})
		product["crossSellings"] += [
			{
				"id": "e1" * 16,
				"type": "productList",
				"translations": [],
				"assignedProducts": [{"id": "e2" * 16, "productId": "61" * 16}],
			},
			{"id": "e3" * 16, "type": "productStream", "translations": [], "assignedProducts": []},
		]

		shop = FakeShop([product])
		with patch.object(client, "_send", shop):
			push([item.name])

		operations = _operations(shop.syncs()[-1])
		self.assertEqual(operations["product_cross_selling", "delete"], [{"id": "e1" * 16}])
		self.assertEqual(operations["product_cross_selling_assigned_products", "delete"], [{"id": "e4" * 16}])

	def test_a_row_the_shop_has_under_another_id_is_updated_in_place(self):
		item = _make_sellable_item(
			"T6610031",
			custom_shopware_id="6d" * 16,
			custom_shop_cross_selling=self._cross_selling((self.accessories, self.first)),
		)
		with patch.object(client, "_send", FakeShop()):
			[payload] = [i.payload for i in build_payloads([item.name])]
		product = _shop_product(payload)
		# a list takes a product once: a second row for it would be rejected
		product["crossSellings"][0]["assignedProducts"][0]["id"] = "e5" * 16

		shop = FakeShop([product])
		with patch.object(client, "_send", shop):
			push([item.name], force=True)

		operations = _operations(shop.syncs()[-1])
		[sent] = operations["product", "upsert"]
		self.assertEqual(
			sent["crossSellings"][0]["assignedProducts"],
			[{"id": "e5" * 16, "productId": "61" * 16, "position": 1}],
		)
		self.assertNotIn(("product_cross_selling_assigned_products", "delete"), operations)

	def test_the_comparison_shows_lists_by_name_and_products(self):
		item = _make_sellable_item(
			"T6610040",
			custom_shopware_id="6d" * 16,
			custom_shop_cross_selling=self._cross_selling(
				(self.accessories, self.first), (self.accessories, self.second)
			),
		)
		with patch.object(client, "_send", FakeShop()):
			[payload] = [i.payload for i in build_payloads([item.name])]
		product = _shop_product(payload, visibilities=[("71" * 16, CHANNEL)])
		# another order and position are no difference, a dynamic list is not compared
		[ours] = product["crossSellings"]
		ours["position"] = 7
		ours["assignedProducts"].reverse()
		product["crossSellings"].append(
			{"id": "e3" * 16, "type": "productStream", "translations": [], "assignedProducts": []}
		)

		def compared():
			with patch.object(client, "_send", FakeShop([product])):
				compare()
			content = frappe.get_last_doc("File", {"attached_to_doctype": "Shopware Settings"}).get_content()
			return [row[2:] for row in csv.reader(io.StringIO(content)) if row[0] == item.item_code]

		self.assertEqual(compared(), [])

		product["crossSellings"] += [
			{
				"id": "e1" * 16,
				"type": "productList",
				"translations": [{"languageId": DE, "name": "Fremd"}],
				"assignedProducts": [{"id": "e2" * 16, "productId": "61" * 16}],
			},
			# without a name in the default language
			{"id": "e4" * 16, "type": "productList", "translations": [], "assignedProducts": []},
		]
		ours_value = [("_Test Zubehör", sorted(["61" * 16, "62" * 16]))]
		theirs_value = sorted([*ours_value, ("Fremd", ["61" * 16]), ("", [])])
		self.assertEqual(compared(), [["crossSellings", str(ours_value), str(theirs_value)]])


def _list(id, names, rows, position=1, type="productList", active=True):
	"""`rows` as (row position, product ID)."""
	return {
		"id": id,
		"type": type,
		"active": active,
		"position": position,
		"translations": _names(*names),
		"assignedProducts": [
			{
				"id": client.shopware_id("test", f"{id}:{product_id}"),
				"productId": product_id,
				"position": row_position,
			}
			for row_position, product_id in rows
		],
	}


class TestCrossSellingImport(ShopwareTestCase):
	def test_manual_lists_become_rows_of_items_without_cross_selling(self):
		existing = _make_group("_Test Zubehör", position=5)
		main = _make_shop_item("T6620001")
		# listed in the same position: by Item code
		late, early = _make_shop_item("T6620003"), _make_shop_item("T6620002")
		filled = _make_shop_item(
			"T6620004",
			custom_shop_cross_selling=[{"cross_selling_group": existing.name, "item": main.name}],
		)
		# mutual only now: the row above has made no mirror row
		existing.db_set("mutual", 1)
		main_id, early_id, late_id, filled_id, unknown_id, other_unknown_id = (f"{n}" * 32 for n in "123456")
		products = [
			_product(
				"T6620001",
				main_id,
				cross_sellings=[
					_list(
						"a1" * 16,
						("_test zubehör", "Accessories", None),
						[(2, filled_id), (1, late_id), (1, early_id), (3, unknown_id), (4, main_id)],
						position=2,
					),
					_list("a2" * 16, ("  _Test Ersatzteile ", None, None), [(1, filled_id)], position=1),
					_list("a3" * 16, ("_Test Dynamisch", None, None), [], type="productStream"),
					_list("a5" * 16, ("_Test Inaktiv", None, None), [(1, early_id)], active=False),
					_list("a6" * 16, ("<b>_Test</b>", None, None), [(1, early_id)]),
					_list("a7" * 16, (" ", None, None), [(1, early_id)]),
					# nothing to import: no group
					_list("a8" * 16, ("_Test Leer", None, None), [(1, other_unknown_id)]),
				],
			),
			# the group's translations come from its first list only
			_product(
				"T6620002",
				early_id,
				cross_sellings=[_list("a9" * 16, ("_Test Zubehör", "Other", None), [(1, late_id)])],
			),
			_product("T6620003", late_id),
			_product(
				"T6620004",
				filled_id,
				cross_sellings=[_list("a4" * 16, ("_Test Neu", None, None), [(1, early_id)])],
			),
		]

		shop = FakeShop(products)
		with patch.object(client, "_send", shop):
			counts = link_products()

		spares = frappe.db.get_value(GROUP, {"group_name": "_Test Ersatzteile"})
		self.assertEqual(
			_rows(main),
			[
				(spares, filled.name),
				(existing.name, early.name),
				(existing.name, late.name),
				(existing.name, filled.name),
			],
		)
		# no mirror, though the group is mutual; an Item with rows keeps its own
		self.assertEqual(_rows(early), [(existing.name, late.name)])
		self.assertEqual(_rows(late), [])
		self.assertEqual(_rows(filled), [(existing.name, main.name)])
		self.assertEqual(
			frappe.get_all(GROUP, ["group_name", "position", "mutual"], order_by="position"),
			[
				{"group_name": "_Test Zubehör", "position": 5, "mutual": 1},
				{"group_name": "_Test Ersatzteile", "position": 6, "mutual": 0},
			],
		)
		self.assertEqual(_translations(existing), {(GROUP, existing.name, "group_name", "en"): "Accessories"})
		self.assertEqual(counts["Shop cross-selling incomplete"], 1)
		self.assertEqual(counts["Shop cross-selling imported"], 1)
		self.assertEqual(counts["Cross-selling list not imported"], 3)
		self.assertNotIn("Text kept", counts)
		content = frappe.get_last_doc("File", {"attached_to_doctype": "Shopware Settings"}).get_content()
		results = list(csv.reader(io.StringIO(content)))
		self.assertIn(
			[
				"Shop cross-selling incomplete",
				"T6620001",
				main_id,
				f"4 imported; left out: products without Item: {other_unknown_id}, {unknown_id};"
				" the product itself",
			],
			results,
		)
		self.assertIn(
			[
				"Cross-selling list not imported",
				"T6620001",
				"a5" * 16,
				"Inactive in the shop: _Test Inaktiv",
			],
			results,
		)
		self.assertIn(
			[
				"Cross-selling list not imported",
				"T6620001",
				"a6" * 16,
				"Name empty, too long or with < or >: <b>_Test</b>",
			],
			results,
		)
		self.assertTrue(all(p == "oauth/token" or p.startswith("search/") for p in shop.paths()))

		before = (_rows(main), _rows(filled), frappe.get_all(GROUP, ["*"], order_by="name"))
		with patch.object(client, "_send", FakeShop(products)):
			counts = link_products()
		self.assertEqual((_rows(main), _rows(filled), frappe.get_all(GROUP, ["*"], order_by="name")), before)
		self.assertNotIn("Shop cross-selling incomplete", counts)
		self.assertNotIn("Cross-selling list not imported", counts)
		self.assertNotIn("Text imported", counts)
