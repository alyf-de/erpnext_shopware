import csv
import io
import re
from unittest.mock import patch

import frappe
import requests

from erpnext_shopware.shopware import client
from erpnext_shopware.shopware.category import shop_order
from erpnext_shopware.shopware.doctype.shop_category.shop_category import (
	ShopCategory,
	add_items,
	delete_without_shop,
	remove_items,
)
from erpnext_shopware.shopware.link import link_products
from erpnext_shopware.shopware.product import compare, push
from erpnext_shopware.shopware.tests.test_shopware import (
	DE,
	EN,
	FR,
	FakeShop,
	ProductTestCase,
	_make_sellable_item,
	_make_shop_item,
	_make_translation,
	_response,
	_translations,
	_upserts,
)

QUOTED_STYLE = re.compile(r' style="[^"]*&quot;[^"]*"')


class CategoryShop(FakeShop):
	"""FakeShop that also keeps categories: answers their search and applies their upserts.

	Like the shop's HTML sanitiser, it stores `<br>` as `<br />` and `&nbsp;` as the character, and
	drops a `style` with a quoted value. Like the shop, it refuses a category placed after one it
	does not have.
	"""

	def __init__(self, categories=(), products=(), rejected=(), token_status=200):
		super().__init__(products, token_status=token_status, rejected=rejected)
		self.categories = {category["id"]: category for category in categories}

	def __call__(self, method, url, json=None, headers=None, data=None):
		path = url.split("/api/", 1)[1]
		if path == "search/category":
			self.calls.append((method, path, json))
			if "ids" in json:
				return _response(
					200, {"data": [self.categories[i] for i in json["ids"] if i in self.categories]}
				)
			rows = sorted(self.categories.values(), key=lambda category: category["id"])
			start = (json["page"] - 1) * json["limit"]
			return _response(200, {"data": rows[start : start + json["limit"]]})
		if path == "_action/sync":
			known = set(self.categories)
			for operation in json:
				for row in operation["payload"] if operation["entity"] == "category" else []:
					if row.get("afterCategoryId") not in {None, *known}:
						self.calls.append((method, path, json))
						return _response(400, {"errors": [{"detail": "afterCategoryId not found"}]})
					known.add(row["id"])
		response = super().__call__(method, url, json, headers, data)
		if path == "_action/sync" and response.ok:
			for operation in json:
				if operation["entity"] == "category":
					for row in operation["payload"]:
						self._write(row)
		return response

	def _write(self, row):
		category = self.categories.setdefault(
			row["id"],
			{
				"id": row["id"],
				"parentId": None,
				"afterCategoryId": None,
				"active": False,
				"visible": True,
				"translations": [],
			},
		)
		for key in ("parentId", "afterCategoryId", "active", "visible"):
			if key in row:
				category[key] = row[key]
		for language_id, texts in row.get("translations", {}).items():
			translation = next((t for t in category["translations"] if t["languageId"] == language_id), None)
			if not translation:
				translation = {"languageId": language_id}
				category["translations"].append(translation)
			for key, text in texts.items():
				translation[key] = text and QUOTED_STYLE.sub("", text.replace("<br>", "<br />")).replace(
					"&nbsp;", "\xa0"
				)

	def category_upserts(self):
		return [
			row
			for request in self.syncs()
			for operation in request
			if operation["entity"] == "category"
			for row in operation["payload"]
		]


def _shop_category(id, name, parent_id=None, after=None, active=True, visible=True, **texts):
	"""`texts` like `en_name="..."` or `de_description="..."`."""
	translations = {DE: {"languageId": DE, "name": name}}
	for key, text in texts.items():
		lang, field = key.split("_", 1)
		language_id = {"de": DE, "en": EN, "fr": FR}[lang]
		translations.setdefault(language_id, {"languageId": language_id})[field] = text
	return {
		"id": id,
		"parentId": parent_id,
		"afterCategoryId": after,
		"active": active,
		"visible": visible,
		"translations": list(translations.values()),
	}


def _category(name, parent=None, shopware_id=None, **values):
	return frappe.get_doc(
		{
			"doctype": "Shop Category",
			"category_name": name,
			"parent_shop_category": parent and parent.name,
			"shopware_id": shopware_id,
			**values,
		}
	).insert(ignore_permissions=True)


def _id(category):
	return frappe.db.get_value("Shop Category", category.name, "shopware_id")


def _generated_id(category):
	return client.shopware_id("shop_category", category.name)


class CategoryTestCase(ProductTestCase):
	def setUp(self):
		super().setUp()
		self.settings.maintain_category_tree = 1
		self.settings.save(ignore_permissions=True)
		# a Shop Category created with an ID would read the shop
		self.no_take_over = patch.object(ShopCategory, "take_over")
		self.no_take_over.start()
		# push commits after each chunk; a real commit would end the test's savepoint
		patch.object(frappe.db, "commit").start()
		self.addCleanup(patch.stopall)

	def _push(self, shop):
		with patch.object(client, "_send", shop):
			push()
		return shop

	def _children(self, shop, parent):
		return [category for category in shop.categories.values() if category["parentId"] == _id(parent)]

	def _tree(self):
		"""A root with two children, transferred: the shop has them as ERPNext does."""
		root = _category("_Test Wurzel", is_group=1)
		first = _category("_Test Erste", root, position=1, is_group=1)
		second = _category("_Test Zweite", root, position=2, is_group=1)
		shop = self._push(CategoryShop())
		return shop, root, first, second


class TestCategoryTransfer(CategoryTestCase):
	def test_nothing_differs_nothing_is_written(self):
		root = _category("_Test Wurzel", shopware_id="a1" * 16, is_group=1)
		child = _category("_Test Kind", root, shopware_id="a2" * 16, description="<p>Text</p>")
		child.db_set("sync_error", "an old error")
		_make_translation(child, "category_name", "en", "Child")
		shop = CategoryShop(
			[
				_shop_category("a1" * 16, "_Test Wurzel"),
				_shop_category(
					"a2" * 16,
					"_Test Kind",
					parent_id="a1" * 16,
					de_description="<p>Text</p>",
					en_name="Child",
					# empty is the same as none
					fr_name="",
				),
			]
		)
		self._push(shop)
		self.assertIn("search/category", shop.paths())
		self.assertEqual(shop.category_upserts(), [])
		self.assertIsNone(frappe.db.get_value("Shop Category", child.name, "sync_error"))

	def test_new_categories_are_created_as_pages_parents_first(self):
		root = _category("_Test Wurzel", is_group=1)
		child = _category("_Test Kind", root, keywords="eins, zwei")
		_category("_Test Übernommen", shopware_id="a3" * 16)
		shop = self._push(CategoryShop())

		[request] = [r for r in shop.syncs() if r[0]["entity"] == "category"]
		upserts = _upserts(request)
		self.assertEqual(
			[row["id"] for row in upserts], [_generated_id(root), _generated_id(child), "a3" * 16]
		)
		self.assertTrue(all(row["type"] == "page" for row in upserts))
		self.assertEqual(upserts[1]["parentId"], _generated_id(root))
		self.assertEqual(
			upserts[1]["translations"][DE],
			{
				"name": "_Test Kind",
				"description": None,
				"metaTitle": None,
				"metaDescription": None,
				"keywords": "eins, zwei",
			},
		)
		# no translation: empty, so the shop shows the default language
		self.assertIsNone(upserts[1]["translations"][EN]["name"])
		self.assertEqual((_id(root), _id(child)), (_generated_id(root), _generated_id(child)))

	def test_rename_and_text_change_send_only_that(self):
		shop, _root, first, _second = self._tree()
		first.reload()
		first.category_name = "_Test Erste neu"
		first.meta_title = "Titel"
		frappe.local.message_log = []
		first.save()
		self.assertIn("address", frappe.message_log[-1].message)

		shop.calls = []
		self._push(shop)
		self.assertEqual(
			shop.category_upserts(),
			[{"id": _id(first), "translations": {DE: {"name": "_Test Erste neu", "metaTitle": "Titel"}}}],
		)

	def test_a_category_type_is_never_sent_for_an_existing_one(self):
		shop, _root, first, _second = self._tree()
		first.db_set("shop_active", 0)
		shop.calls = []
		self._push(shop)
		self.assertEqual(shop.category_upserts(), [{"id": _id(first), "active": False}])

	def test_order_follows_erpnext_then_the_shops_own(self):
		parent = _category("_Test Eltern", shopware_id="b0" * 16, is_group=1)
		known = _category("_Test Bekannt", parent, shopware_id="b1" * 16, position=2)
		new = _category("_Test Neu", parent, position=1)
		shop = CategoryShop(
			[
				_shop_category("b0" * 16, "_Test Eltern"),
				# only the shop has it; it comes first in the shop
				_shop_category("b9" * 16, "Nur im Shop", parent_id="b0" * 16, active=False),
				_shop_category("b1" * 16, "_Test Bekannt", parent_id="b0" * 16, after="b9" * 16),
			]
		)
		self._push(shop)
		after = {row["id"]: row["afterCategoryId"] for row in shop.category_upserts()}
		self.assertEqual(
			after, {_generated_id(new): None, "b1" * 16: _generated_id(new), "b9" * 16: "b1" * 16}
		)
		self.assertEqual(
			[row for row in shop.category_upserts() if row["id"] == "b9" * 16],
			[{"id": "b9" * 16, "afterCategoryId": "b1" * 16}],
		)
		self.assertIsNone(frappe.db.get_value("Shop Category", known.name, "sync_error"))

		shop.calls = []
		self._push(shop)
		self.assertEqual(shop.category_upserts(), [])

	def test_a_category_only_the_shop_has_is_not_changed(self):
		parent = _category("_Test Eltern", shopware_id="b0" * 16, is_group=1)
		_category("_Test Bekannt", parent, shopware_id="b1" * 16)
		shop = CategoryShop(
			[
				_shop_category("b0" * 16, "_Test Eltern"),
				_shop_category("b1" * 16, "_Test Bekannt", parent_id="b0" * 16),
				_shop_category("b9" * 16, "Nur im Shop", parent_id="b0" * 16, after="b1" * 16, active=False),
				# below a category only the shop has, with a broken chain
				_shop_category("c1" * 16, "Unten", parent_id="b9" * 16, after="ff" * 16),
				_shop_category("c2" * 16, "Auch unten", parent_id="b9" * 16, after="ff" * 16),
			]
		)
		self._push(shop)
		self.assertEqual(shop.category_upserts(), [])

	def test_the_shop_reads_a_broken_chain_on_from_the_next_one(self):
		rows = [
			{"id": "1", "afterCategoryId": "3"},
			{"id": "2", "afterCategoryId": None},
			{"id": "3", "afterCategoryId": "gone"},
			{"id": "4", "afterCategoryId": "2"},
		]
		self.assertEqual([row["id"] for row in shop_order(rows)], ["2", "4", "1", "3"])

	def test_a_move_sends_the_items_of_the_subtree_again(self):
		shop, _root, first, second = self._tree()
		below = _category("_Test Darunter", first)
		moved_item = _make_sellable_item("TST-4001", custom_shop_categories=[{"category": below.name}])
		other_item = _make_sellable_item("TST-4002", custom_shop_categories=[{"category": second.name}])
		self._push(shop)
		shop.calls = []
		self._push(shop)
		self.assertEqual(shop.syncs(), [])

		first.reload()
		first.parent_shop_category = second.name
		first.save()
		shop.calls = []
		self._push(shop)
		self.assertEqual(
			shop.category_upserts(),
			[{"id": _id(second), "afterCategoryId": None}, {"id": _id(first), "parentId": _id(second)}],
		)
		product_ids = [
			row["id"]
			for request in shop.syncs()
			for operation in request
			if operation["entity"] == "product"
			for row in operation["payload"]
		]
		self.assertEqual(product_ids, [frappe.db.get_value("Item", moved_item.name, "custom_shopware_id")])
		self.assertNotIn(frappe.db.get_value("Item", other_item.name, "custom_shopware_id"), product_ids)

	def test_a_move_whose_reply_never_arrives_still_sends_the_items_again(self):
		shop, _root, first, second = self._tree()
		item = _make_sellable_item("TST-4003", custom_shop_categories=[{"category": first.name}])
		self._push(shop)
		first.reload()
		first.parent_shop_category = second.name
		first.save()

		def applied_without_reply(method, url, **kwargs):
			response = shop(method, url, **kwargs)
			if url.endswith("_action/sync"):
				# marked for good before the move went out
				self.assertTrue(frappe.db.commit.called)
				raise requests.Timeout
			return response

		frappe.db.commit.reset_mock()
		with patch.object(client, "_send", applied_without_reply), self.assertRaises(requests.Timeout):
			push()
		self.assertEqual(shop.categories[_id(first)]["parentId"], _id(second))

		shop.calls = []
		self._push(shop)
		product_ids = [
			row["id"]
			for request in shop.syncs()
			for operation in request
			if operation["entity"] == "product"
			for row in operation["payload"]
		]
		self.assertEqual(product_ids, [frappe.db.get_value("Item", item.name, "custom_shopware_id")])

	def test_a_move_sends_an_item_again_that_was_transferred_while_the_move_was_on_its_way(self):
		shop, _root, first, second = self._tree()
		item = _make_sellable_item("TST-4004", custom_shop_categories=[{"category": first.name}])
		self._push(shop)
		sent_hash = frappe.db.get_value("Item", item.name, "custom_shop_sync_hash")
		first.reload()
		first.parent_shop_category = second.name
		first.save()

		def transferred_meanwhile(method, url, **kwargs):
			if url.endswith("_action/sync") and kwargs["json"][0]["entity"] == "category":
				# a transfer of the Item alone, before the shop has moved the category
				frappe.db.set_value(
					"Item", item.name, "custom_shop_sync_hash", sent_hash, update_modified=False
				)
			return shop(method, url, **kwargs)

		shop.calls = []
		with patch.object(client, "_send", transferred_meanwhile):
			push()
		product_ids = [
			row["id"]
			for request in shop.syncs()
			for operation in request
			if operation["entity"] == "product"
			for row in operation["payload"]
		]
		self.assertEqual(product_ids, [frappe.db.get_value("Item", item.name, "custom_shopware_id")])

	def test_unticked_the_shop_categories_are_neither_read_nor_written(self):
		_category("_Test Wurzel")
		self.settings.maintain_category_tree = 0
		self.settings.save(ignore_permissions=True)
		shop = self._push(CategoryShop())
		with patch.object(client, "_send", shop):
			compare()
		self.assertNotIn("search/category", shop.paths())
		self.assertEqual(shop.category_upserts(), [])

	def test_a_single_item_transfer_leaves_the_categories(self):
		item = _make_sellable_item("TST-4010")
		_category("_Test Wurzel")
		shop = CategoryShop()
		with patch.object(client, "_send", shop):
			push([item.name], force=True)
		self.assertNotIn("search/category", shop.paths())

	def test_an_error_shows_on_the_category_and_the_others_go_through(self):
		bad = _category("_Test Schlecht")
		good = _category("_Test Gut")
		shop = self._push(CategoryShop(rejected=[_generated_id(bad)]))

		self.assertIn("HTTP 400", frappe.db.get_value("Shop Category", bad.name, "sync_error"))
		self.assertFalse(_id(bad))
		self.assertEqual(_id(good), _generated_id(good))
		self.assertTrue(
			frappe.db.exists("Error Log", {"reference_doctype": "Shop Category", "reference_name": bad.name})
		)

		shop.rejected = set()
		self._push(shop)
		self.assertIsNone(frappe.db.get_value("Shop Category", bad.name, "sync_error"))
		self.assertEqual(_id(bad), _generated_id(bad))

	def test_a_description_is_sent_when_it_changed_in_erpnext(self):
		"""The shop rewrites HTML, so its description cannot be compared with ours run after run."""
		styled = '<p style="font-family:&quot;Arial&quot;">Text</p>'
		category = _category("_Test Wurzel", description=styled)
		shop = self._push(CategoryShop())
		in_shop = shop.categories[_id(category)]["translations"][0]
		self.assertEqual(in_shop["description"], "<p>Text</p>")

		shop.calls = []
		self._push(shop)
		self.assertEqual(shop.category_upserts(), [])

		# changed in the shop: the description stays, the name is put back
		in_shop.update(description="<p>Im Shop</p>", name="Im Shop")
		self._push(shop)
		[upsert] = shop.category_upserts()
		self.assertEqual(upsert["translations"], {DE: {"name": "_Test Wurzel"}})
		self.assertEqual(in_shop["description"], "<p>Im Shop</p>")

		category.reload()
		category.description = "<p>Neu</p>"
		category.save()
		self._push(shop)
		self.assertEqual(in_shop["description"], "<p>Neu</p>")

	def test_a_description_the_shop_did_not_take_is_sent_again(self):
		"""Neither a comparison nor a rejected transfer counts as sent."""
		shop, _root, first, _second = self._tree()
		frappe.db.set_value("Shop Category", first.name, "description", "<p>Neu</p>")
		with patch.object(client, "_send", shop):
			compare()
		shop.rejected = {_id(first)}
		self._push(shop)
		self.assertTrue(frappe.db.get_value("Shop Category", first.name, "sync_error"))

		shop.rejected = set()
		shop.calls = []
		self._push(shop)
		[upsert] = shop.category_upserts()
		self.assertEqual(upsert["translations"], {DE: {"description": "<p>Neu</p>"}})

	def test_a_translation_the_shop_has_as_the_default_text_is_no_difference(self):
		category = _category("_Test Wurzel")
		shop = CategoryShop(
			[
				_shop_category(
					_generated_id(category), "_Test Wurzel", en_name="_Test Wurzel", fr_name="Racine"
				)
			]
		)
		self._push(shop)
		[upsert] = shop.category_upserts()
		self.assertEqual(upsert["translations"], {FR: {"name": None}})

	def test_a_rejected_new_category_does_not_hold_back_its_siblings(self):
		shop, root, _first, second = self._tree()
		bad = _category("_Test Schlecht", root, position=3)
		behind = _category("_Test Dahinter", root, position=4)
		shop.rejected = {_generated_id(bad)}
		shop.calls = []
		self._push(shop)

		self.assertTrue(frappe.db.get_value("Shop Category", bad.name, "sync_error"))
		self.assertIsNone(frappe.db.get_value("Shop Category", behind.name, "sync_error"))
		self.assertEqual(_id(behind), _generated_id(behind))
		self.assertNotIn(_generated_id(bad), shop.categories)

		shop.rejected = set()
		self._push(shop)
		self.assertEqual(
			[category["id"] for category in shop_order(self._children(shop, root))],
			[_id(_first), _id(second), _id(bad), _id(behind)],
		)

	def test_a_category_the_shop_already_has_gets_its_id_without_a_write(self):
		"""The run that created it ended before it could store the ID."""
		category = _category("_Test Wurzel", shop_active=1)
		shop = self._push(CategoryShop([_shop_category(_generated_id(category), "_Test Wurzel")]))

		self.assertEqual(shop.category_upserts(), [])
		self.assertEqual(_id(category), _generated_id(category))

	def test_a_second_run_after_the_shop_rewrote_the_html_sends_nothing(self):
		category = _category("_Test Wurzel", description="<p>Eins<br>Zwei&nbsp;Drei</p>")
		shop = self._push(CategoryShop())
		self.assertEqual(
			shop.categories[_id(category)]["translations"][0]["description"],
			"<p>Eins<br />Zwei\xa0Drei</p>",
		)
		shop.calls = []
		self._push(shop)
		self.assertEqual(shop.category_upserts(), [])


class TestCategoryDelete(CategoryTestCase):
	def test_delete_switches_the_category_off_in_the_shop(self):
		category = _category("_Test Wurzel", shopware_id="d1" * 16)
		shop = CategoryShop()
		with patch.object(client, "_send", shop):
			category.delete()
		self.assertEqual(shop.category_upserts(), [{"id": "d1" * 16, "active": False}])
		self.assertFalse(frappe.db.exists("Shop Category", category.name))

	def test_delete_with_the_shop_unreachable_offers_delete_anyway(self):
		category = _category("_Test Wurzel", shopware_id="d1" * 16)
		with patch.object(client, "_send", CategoryShop(token_status=500)):
			self.assertRaises(frappe.ValidationError, category.delete)
		message = frappe.message_log[-1]
		self.assertIn("HTTP 500", message.message)
		self.assertEqual(
			message.primary_action["server_action"],
			"erpnext_shopware.shopware.doctype.shop_category.shop_category.delete_without_shop",
		)
		self.assertTrue(frappe.db.exists("Shop Category", category.name))

		shop = CategoryShop()
		with patch.object(client, "_send", shop):
			delete_without_shop(**message.primary_action["args"])
		self.assertEqual(shop.calls, [])
		self.assertFalse(frappe.db.exists("Shop Category", category.name))

	def test_unticked_delete_sends_nothing(self):
		category = _category("_Test Wurzel", shopware_id="d1" * 16)
		self.settings.maintain_category_tree = 0
		self.settings.save(ignore_permissions=True)
		shop = CategoryShop()
		with patch.object(client, "_send", shop):
			category.delete()
		self.assertEqual(shop.calls, [])


class TestCategoryValidation(CategoryTestCase):
	def test_siblings_need_different_names(self):
		root = _category("_Test Wurzel", is_group=1)
		_category("_Test Kind", root)
		self.assertRaises(frappe.ValidationError, _category, " _test kind ", root)
		# the same name under another parent is fine
		_category("_Test Kind")

	def test_shopware_id_format(self):
		self.assertRaises(frappe.ValidationError, _category, "_Test Wurzel", shopware_id="A1" * 16)
		self.assertRaises(frappe.ValidationError, _category, "_Test Wurzel", shopware_id="a1" * 15)

	def test_shopware_id_can_be_entered_once(self):
		category = _category("_Test Wurzel")
		category.shopware_id = "e1" * 16
		category.save()
		category.shopware_id = "e2" * 16
		self.assertRaises(frappe.ValidationError, category.save)

	def test_a_form_opened_before_the_transfer_keeps_what_the_transfer_stored(self):
		category = _category("_Test Wurzel", description="<p>Text</p>")
		self._push(CategoryShop())
		# as the form sends it: without the ID and the hash the transfer stored meanwhile
		category.meta_title = "Titel"
		category.save()
		stored = frappe.db.get_value(
			"Shop Category", category.name, ["shopware_id", "description_hash"], as_dict=True
		)
		self.assertEqual(stored.shopware_id, _generated_id(category))
		self.assertTrue(stored.description_hash)

	def test_shopware_id_only_once(self):
		_category("_Test Wurzel", shopware_id="e1" * 16)
		self.assertRaisesRegex(
			frappe.ValidationError, "already has", _category, "_Test Andere", shopware_id="e1" * 16
		)

	def test_an_entered_id_takes_the_texts_of_the_shop_category(self):
		self.no_take_over.stop()
		frappe.local.message_log = []
		shop = CategoryShop(
			[
				_shop_category(
					"e3" * 16, "Im Shop", de_description="<p>Aus dem Shop</p>", en_name="In the shop"
				)
			]
		)
		with patch.object(client, "_send", shop):
			category = _category("_Test Wurzel", shopware_id="e3" * 16, meta_title="Unser Titel")
			self.assertRaisesRegex(
				frappe.ValidationError, "no category", _category, "_Test Andere", shopware_id="e4" * 16
			)
		self.no_take_over.start()

		# the name translation is the shop's own: no address changes
		self.assertFalse([m for m in frappe.message_log if "address" in m.message])
		self.assertEqual(category.description, "<p>Aus dem Shop</p>")
		self.assertEqual((category.category_name, category.meta_title), ("_Test Wurzel", "Unser Titel"))
		self.assertEqual(
			_translations(category)["Shop Category", category.name, "category_name", "en"], "In the shop"
		)
		self.assertEqual(shop.category_upserts(), [])

	def test_a_changed_name_translation_tells_about_the_address(self):
		category = _category("_Test Wurzel", shopware_id="e1" * 16)
		frappe.local.message_log = []
		_make_translation(category, "description", "en", "<p>Text</p>")
		self.assertEqual(frappe.message_log, [])
		_make_translation(category, "category_name", "en", "Root")
		self.assertIn("address", frappe.message_log[-1].message)


class TestCategoryLinkAndCompare(CategoryTestCase):
	def test_link_imports_only_where_erpnext_has_none(self):
		category = _category(
			"_Test Wurzel",
			shopware_id="f1" * 16,
			meta_title="Unser Titel",
			meta_description="Eins<br>Zwei",
		)
		_make_translation(category, "category_name", "en", "Kept")
		missing = _category("_Test Fehlt", shopware_id="f2" * 16)
		shop = CategoryShop(
			[
				_shop_category(
					"f1" * 16,
					"Name im Shop",
					de_description="<p>Aus dem Shop</p>",
					de_metaTitle="Titel im Shop",
					de_metaDescription="Eins<br />Zwei",
					en_name="Shop name",
					en_description="<p>From the shop</p>",
				),
				_shop_category("f3" * 16, "Nur im Shop"),
			]
		)
		count = frappe.db.count("Shop Category")
		with patch.object(client, "_send", shop):
			counts = link_products()

		category.reload()
		self.assertEqual(category.description, "<p>Aus dem Shop</p>")
		self.assertEqual((category.category_name, category.meta_title), ("_Test Wurzel", "Unser Titel"))
		self.assertEqual(
			_translations(category),
			{
				("Shop Category", category.name, "category_name", "en"): "Kept",
				("Shop Category", category.name, "description", "en"): "<p>From the shop</p>",
			},
		)
		self.assertEqual(frappe.db.count("Shop Category"), count)
		self.assertEqual(shop.category_upserts(), [])

		content = frappe.get_last_doc("File", {"attached_to_doctype": "Shopware Settings"}).get_content()
		kept = [row[3] for row in csv.reader(io.StringIO(content)) if row[0] == "Text kept"]
		self.assertEqual(len(kept), 3, kept)
		self.assertTrue(all("meta_description" not in note for note in kept))
		self.assertIn(f"Shop category not found,,{'f2' * 16},{missing.name}", content)
		self.assertEqual(counts["Text imported"], 2)

	def test_compare_lists_the_differences_and_marks_address_changes(self):
		shop, root, first, second = self._tree()
		first.reload()
		first.category_name = "_Test Erste neu"
		first.parent_shop_category = None
		first.save()
		frappe.db.set_value("Shop Category", second.name, "description", "<p>Neu</p>")
		new = _category("_Test Neu", root)
		shop.calls = []

		with patch.object(client, "_send", shop):
			counts = compare()

		self.assertEqual(shop.syncs(), [])
		content = frappe.get_last_doc(
			"File",
			{
				"attached_to_doctype": "Shopware Settings",
				"file_name": ("like", "shopware-compare-categories%"),
			},
		).get_content()
		rows = {(row[0], row[2]): row[5] for row in csv.reader(io.StringIO(content))}
		self.assertEqual(rows[first.name, "name de-DE"], "Yes")
		self.assertEqual(rows[first.name, "parentId"], "Yes")
		self.assertEqual(rows[second.name, "description de-DE"], "")
		self.assertEqual(rows[new.name, "New category"], "")
		self.assertEqual(counts["New categories"], 1)
		self.assertEqual(counts["Category differences that change an address"], 2)


class TestCategoryItems(CategoryTestCase):
	def test_add_and_remove_items(self):
		category = _category("_Test Wurzel")
		first, second = _make_shop_item("TST-4100"), _make_shop_item("TST-4101")

		add_items(category.name, [first.name, second.name])
		add_items(category.name, [first.name])
		self.assertEqual(
			frappe.get_all(
				"Item Shop Category", {"category": category.name}, pluck="parent", order_by="parent"
			),
			[first.name, second.name],
		)
		remove_items(category.name, [first.name])
		remove_items(category.name, [first.name])
		self.assertEqual(
			frappe.get_all("Item Shop Category", {"category": category.name}, pluck="parent"), [second.name]
		)

	def test_an_item_the_user_may_not_edit_is_skipped(self):
		category = _category("_Test Wurzel")
		allowed, other = _make_shop_item("TST-4110"), _make_shop_item("TST-4111")
		user = frappe.get_doc(
			{
				"doctype": "User",
				"email": "_test_kategorie@example.com",
				"first_name": "Kategorie",
				"send_welcome_email": 0,
				"roles": [{"role": "Item Manager"}],
			}
		).insert(ignore_permissions=True)
		frappe.get_doc(
			{"doctype": "User Permission", "user": user.name, "allow": "Item", "for_value": allowed.name}
		).insert(ignore_permissions=True)

		frappe.set_user(user.name)
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.local.message_log = []
		add_items(category.name, [allowed.name, other.name])

		self.assertEqual(
			frappe.get_all("Item Shop Category", {"category": category.name}, pluck="parent"), [allowed.name]
		)
		self.assertIn(other.name, frappe.message_log[-1].message)
