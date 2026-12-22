import csv
import hashlib
import io
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

import frappe
import requests
from PIL import Image

from erpnext_shopware.shopware import client
from erpnext_shopware.shopware.link import _shown_names, link_products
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
	_product,
	_response,
	_shop_product,
	_translations,
)
from erpnext_shopware.shopware.tests.test_shopware_log import _rows as _log_rows
from erpnext_shopware.shopware.tests.test_shopware_variants import _make_template, _make_variant
from erpnext_shopware.shopware.translation import get_rows
from erpnext_shopware.shopware.translation_overview import get_texts

FOLDER = "f0" * 16
URL = "https://cdn.example/bilder/seite.jpg"


def _png(color):
	content = io.BytesIO()
	Image.new("RGB", (2, 2), color).save(content, "PNG")
	return content.getvalue()


def _make_file(name, color):
	return frappe.get_doc(
		{"doctype": "File", "file_name": f"{name}.png", "content": _png(color), "is_private": 0}
	).insert(ignore_permissions=True)


def _md5(content):
	return hashlib.md5(content).hexdigest()


def _media_id(product_id, key):
	return client.shopware_id("media", f"{product_id}:{key}")


def _row_id(product_id, media_id):
	return client.shopware_id("product_media", f"{product_id}:{media_id}")


def _shop_media(row_id, media_id, position, file_hash=None, path=None, users=(), texts=None):
	"""A product_media row as the shop reads it; `users` the products besides its own, `texts`
	by language ID as (alt, title)."""
	return {
		"id": row_id,
		"mediaId": media_id,
		"position": position,
		"media": {
			"id": media_id,
			"fileHash": file_hash,
			"path": path,
			"translations": [
				{"languageId": language, "alt": alt, "title": title}
				for language, (alt, title) in (texts or {}).items()
			],
			"productMedia": [{"productId": product_id} for product_id in users],
		},
	}


def _empty(status=204):
	response = requests.Response()
	response.status_code = status
	response._content = b""
	return response


class MediaShop(FakeShop):
	"""FakeShop that also answers the media requests and serves `downloads` by URL.

	`media`: hasFile by media ID, as the shop has them; a path starting with one of `failing` is
	rejected.
	"""

	def __init__(self, products=(), media=None, failing=(), downloads=None):
		super().__init__(products)
		self.media = dict(media or {})
		self.failing = failing
		self.downloads = downloads or {}

	def __call__(self, method, url, json=None, headers=None, data=None):
		if "/api/" not in url:
			self.calls.append((method, url, None))
			if url not in self.downloads:
				return _response(404, {})
			response = _empty(200)
			response._content = self.downloads[url]
			return response

		path = url.split("/api/", 1)[1]
		if not path.startswith(("_action/media", "media", "search/media")):
			return super().__call__(method, url, json, headers, data)
		self.calls.append((method, path, json if data is None else data))
		if path.startswith(self.failing):
			error = {"code": "CONTENT__MEDIA_DUPLICATED_FILE_NAME", "detail": "A file with this name exists."}
			return _response(400, {"errors": [error]})
		if path == "search/media":
			rows = [{"id": id, "hasFile": self.media[id]} for id in json["ids"] if id in self.media]
			return _response(200, {"data": rows})
		if path == "search/media-default-folder":
			return _response(200, {"data": [{"folder": {"id": FOLDER}}]})
		if path == "media":
			self.media[json["id"]] = False
			return _empty()
		if path.startswith("_action/media/provide-name"):
			return _response(200, {"fileName": parse_qs(urlparse(path).query)["fileName"][0]})
		if path == "_action/media/external-link":
			self.media[json["id"]] = True
			return _response(200, {"id": json["id"]})
		media_id = path.split("/")[2]
		self.media[media_id] = True
		return _empty()

	def media_calls(self):
		return [
			(method, path, body)
			for method, path, body in self.calls
			if "media" in path and not path.startswith("https://")
		]


def _operations(sync_request):
	return [(operation["entity"], operation["action"]) for operation in sync_request]


def _by_operation(sync_request):
	return {(op["entity"], op["action"]): op["payload"] for op in sync_request}


class ImagesTestCase(ProductTestCase):
	def setUp(self):
		super().setUp()
		# push commits after each chunk; a real commit would end the test's savepoint
		patch.object(frappe.db, "commit").start()
		self.addCleanup(patch.stopall)
		self.red, self.blue = _make_file("_test_rot", (201, 0, 0)), _make_file("_test_blau", (0, 0, 202))

	def _payload(self, item, shop=None):
		with patch.object(client, "_send", shop or FakeShop()):
			[built] = build_payloads([item.name])
		return built


class TestImagePayload(ImagesTestCase):
	def test_rows_in_order_row_1_the_cover_texts_per_language(self):
		item = _make_sellable_item(
			"T6700001",
			custom_shop_images=[
				{"image": self.red.file_url, "alt": "Vorne", "title": " "},
				{"image": URL, "title": "Seite"},
				{"image": self.blue.file_url},
				# the same image again goes once
				{"image": f"{URL}"},
			],
		)
		item.reload()
		self.assertEqual(len(item.custom_shop_images), 3)
		first = item.custom_shop_images[0]
		_make_translation(first, "alt", "en", "Front")
		_make_translation(first, "title", "fr", "Devant")

		payload = self._payload(item).payload

		product_id = payload["id"]
		red, link, blue = (
			_media_id(product_id, key) for key in (self.red.content_hash, URL, self.blue.content_hash)
		)
		self.assertEqual(payload["coverId"], _row_id(product_id, red))

		def row(media_id, position, translations):
			return {
				"id": _row_id(product_id, media_id),
				"mediaId": media_id,
				"position": position,
				"media": {"id": media_id, "translations": translations},
			}

		empty = {"alt": None, "title": None}
		self.assertEqual(
			payload["media"],
			[
				row(
					red,
					0,
					{
						DE: {"alt": "Vorne", "title": None},
						EN: {"alt": "Front", "title": None},
						FR: {"alt": None, "title": "Devant"},
					},
				),
				row(link, 1, {DE: {"alt": None, "title": "Seite"}, EN: empty, FR: empty}),
				row(blue, 2, {DE: empty, EN: empty, FR: empty}),
			],
		)

	def test_a_variant_without_rows_sends_none_one_with_rows_its_own(self):
		colour = _make_attribute("_Test Farbe", "blau", "gelb")
		template = _make_template("T6700010", colour, custom_shop_images=[{"image": self.red.file_url}])
		blue = _make_variant(template, colour, "blau", custom_shop_images=[{"image": self.blue.file_url}])
		yellow = _make_variant(template, colour, "gelb")

		with patch.object(client, "_send", FakeShop()):
			payloads = {i.name: i.payload for i in build_payloads([template.name, blue.name, yellow.name])}

		def keys(name):
			return [row["mediaId"] for row in payloads[name]["media"]]

		self.assertEqual(
			keys(template.name), [_media_id(payloads[template.name]["id"], self.red.content_hash)]
		)
		self.assertEqual(keys(blue.name), [_media_id(payloads[blue.name]["id"], self.blue.content_hash)])
		self.assertEqual((payloads[yellow.name]["media"], payloads[yellow.name]["coverId"]), ([], None))

	def test_a_new_site_does_not_copy_a_templates_images_to_its_variants(self):
		settings = frappe.get_doc("Item Variant Settings")
		settings.set_default_fields()
		self.assertNotIn("custom_shop_images", [row.field_name for row in settings.fields])

	def test_an_image_the_shop_cannot_take_keeps_the_item_out(self):
		for code, image, error in (
			("T6700020", "/files/_test_nicht_da.png", "is neither a File of this site nor a web address"),
			("T6700021", "bilder/vorne.png", "is neither a File of this site nor a web address"),
			("T6700022", "https://cdn.example/bild", "cannot be told from its address"),
		):
			item = _make_sellable_item(code, custom_shop_images=[{"image": image}])
			built = self._payload(item)
			self.assertIsNone(built.payload)
			self.assertTrue(built.error.startswith("Shop Images, row 1: "))
			self.assertIn(image, built.error)
			self.assertIn(error, built.error)

	def test_a_repeated_image_is_removed_on_save(self):
		item = _make_shop_item("T6700030")
		for image in (self.red.file_url, self.blue.file_url, self.red.file_url):
			item.append("custom_shop_images", {"image": image})
		frappe.clear_messages()
		item.save()
		self.assertEqual(
			[(row.idx, row.image) for row in item.reload().custom_shop_images],
			[(1, self.red.file_url), (2, self.blue.file_url)],
		)
		self.assertIn("repeated images were removed", str(frappe.message_log))

	def test_a_private_file_goes_in_only_from_a_user_who_may_read_it(self):
		secret = frappe.get_doc(
			{"doctype": "File", "file_name": "_test_geheim.png", "content": _png((1, 2, 3)), "is_private": 1}
		).insert()
		item = _make_shop_item("T6700040", custom_shop_images=[{"image": self.red.file_url}])
		# row 1 would attach the file to the Item, which its readers may read
		other = _make_shop_item(
			"T6700041", custom_shop_images=[{"image": self.blue.file_url}, {"image": secret.file_url}]
		)
		user = "shop-images-item-manager@example.com"
		frappe.get_doc(
			{
				"doctype": "User",
				"email": user,
				"first_name": "Item",
				"send_welcome_email": 0,
				"roles": [{"role": "Item Manager"}],
			}
		).insert(ignore_permissions=True)
		frappe.set_user(user)
		self.addCleanup(frappe.set_user, "Administrator")

		# a row that was there is not checked again
		other = frappe.get_doc("Item", other.name)
		other.item_name = "Anderer Name"
		other.save()

		item = frappe.get_doc("Item", item.name)
		item.append("custom_shop_images", {"image": secret.file_url})
		self.assertRaises(frappe.PermissionError, item.save)


class TestImageTransfer(ImagesTestCase):
	def test_images_the_product_has_keep_the_shops_ids_others_are_deleted(self):
		item = _make_sellable_item(
			"T6710001",
			custom_shopware_id="71" * 16,
			custom_shop_images=[{"image": URL, "alt": "Seite"}, {"image": self.red.file_url}],
		)
		product_id = "71" * 16
		payload = self._payload(item).payload
		shop_media = [
			# the old cover, its media used by another product too
			_shop_media("a1" * 16, "b1" * 16, 0, file_hash="00" * 16, users=[product_id, "99" * 16]),
			_shop_media("a2" * 16, "b2" * 16, 1, file_hash=self.red.content_hash, users=[product_id]),
			_shop_media("a3" * 16, "b3" * 16, 2, path=URL, users=[product_id]),
			_shop_media("a4" * 16, "b4" * 16, 3, file_hash="01" * 16, users=[product_id]),
		]
		shop = MediaShop([_shop_product(payload, media=shop_media)])
		with patch.object(client, "_send", shop):
			push([item.name], force=True)

		self.assertEqual(shop.media_calls(), [])
		[request] = shop.syncs()
		operations = _by_operation(request)
		self.assertEqual(operations["product_media", "delete"], [{"id": "a1" * 16}, {"id": "a4" * 16}])
		self.assertEqual(operations["media", "delete"], [{"id": "b4" * 16}])
		[sent] = operations["product", "upsert"]
		self.assertEqual(sent["coverId"], "a3" * 16)
		self.assertEqual(
			[(row["id"], row["mediaId"], row["position"], row["media"]["id"]) for row in sent["media"]],
			[("a3" * 16, "b3" * 16, 0, "b3" * 16), ("a2" * 16, "b2" * 16, 1, "b2" * 16)],
		)
		self.assertEqual(sent["media"][0]["media"]["translations"][DE], {"alt": "Seite", "title": None})

	def test_an_image_another_product_shows_too_gets_its_own_media(self):
		product_id = "7a" * 16
		item = _make_sellable_item(
			"T6710005",
			custom_shopware_id=product_id,
			custom_shop_images=[{"image": self.red.file_url, "alt": "Rot"}],
		)
		payload = self._payload(item).payload
		shared = _shop_media(
			"a1" * 16, "b1" * 16, 0, file_hash=self.red.content_hash, users=[product_id, "99" * 16]
		)
		shop = MediaShop([_shop_product(payload, media=[shared])])
		with patch.object(client, "_send", shop):
			push([item.name], force=True)

		media_id = _media_id(product_id, self.red.content_hash)
		self.assertIn(("POST", "media", {"id": media_id, "mediaFolderId": FOLDER}), shop.media_calls())
		[request] = shop.syncs()
		operations = _by_operation(request)
		self.assertEqual(operations["product_media", "delete"], [{"id": "a1" * 16}])
		self.assertNotIn(("media", "delete"), operations)
		[sent] = operations["product", "upsert"]
		self.assertEqual(
			[(row["mediaId"], row["media"]["id"]) for row in sent["media"]], [(media_id, media_id)]
		)

	def test_the_deletes_go_before_every_upsert_of_the_request(self):
		"""A product_media row deleted after the upsert would clear the new cover."""
		new = _make_sellable_item("T6710010")
		changed = _make_sellable_item(
			"T6710011", custom_shopware_id="72" * 16, custom_shop_images=[{"image": self.red.file_url}]
		)
		payload = self._payload(changed).payload
		old_cover = _shop_media("a1" * 16, "b1" * 16, 0, file_hash="00" * 16, users=["72" * 16])
		shop = MediaShop([_shop_product(payload, media=[old_cover])])
		with patch.object(client, "_send", shop):
			push([new.name, changed.name], force=True)

		[request] = shop.syncs()
		self.assertEqual(
			_operations(request)[:3],
			[("product_media", "delete"), ("media", "delete"), ("product", "upsert")],
		)
		self.assertEqual(len(_by_operation(request)["product", "upsert"]), 2)

	def test_a_new_image_is_created_and_uploaded_before_the_product(self):
		item = _make_sellable_item("T6710020", custom_shop_images=[{"image": self.red.file_url}])
		shop = MediaShop()
		with patch.object(client, "_send", shop):
			push([item.name])

		media_id = _media_id(client.shopware_id("item", item.name), self.red.content_hash)
		stem = self.red.file_name.removesuffix(".png")
		self.assertEqual(
			shop.media_calls(),
			[
				("POST", "search/media", {"ids": [media_id], "includes": {"media": ["id", "hasFile"]}}),
				(
					"POST",
					"search/media-default-folder",
					{
						"filter": [{"type": "equals", "field": "entity", "value": "product"}],
						"associations": {"folder": {}},
						"sort": [{"field": "id"}],
						"limit": client.PAGE_SIZE,
						"page": 1,
					},
				),
				("POST", "media", {"id": media_id, "mediaFolderId": FOLDER}),
				(
					"GET",
					f"_action/media/provide-name?fileName={stem}&extension=png&mediaId={media_id}",
					None,
				),
				(
					"POST",
					f"_action/media/{media_id}/upload?extension=png&fileName={stem}",
					_png((201, 0, 0)),
				),
			],
		)
		self.assertEqual(shop.paths()[-1], "_action/sync")
		self.assertTrue(frappe.db.get_value("Item", item.name, "custom_shopware_id"))
		upload = next(row for row in _log_rows() if row.url.endswith(f"fileName={stem}"))
		self.assertEqual(
			frappe.parse_json(upload.data), {"fileName": f"{stem}.png", "size": len(_png((201, 0, 0)))}
		)

	def test_a_media_left_without_file_is_uploaded_again_a_complete_one_not(self):
		incomplete = _make_sellable_item("T6710030", custom_shop_images=[{"image": self.red.file_url}])
		complete = _make_sellable_item("T6710031", custom_shop_images=[{"image": self.blue.file_url}])
		incomplete_id = _media_id(client.shopware_id("item", incomplete.name), self.red.content_hash)
		complete_id = _media_id(client.shopware_id("item", complete.name), self.blue.content_hash)
		shop = MediaShop(media={incomplete_id: False, complete_id: True})
		with patch.object(client, "_send", shop):
			push([incomplete.name, complete.name])

		self.assertEqual(
			[(method, path.split("?")[0]) for method, path, _body in shop.media_calls()[2:]],
			[("GET", "_action/media/provide-name"), ("POST", f"_action/media/{incomplete_id}/upload")],
		)
		self.assertEqual(len(_upserts_of(shop)), 2)

	def test_a_failed_upload_keeps_its_item_out_the_others_go_on(self):
		failing = _make_sellable_item("T6710040", custom_shop_images=[{"image": self.red.file_url}])
		other = _make_sellable_item("T6710041")
		shop = MediaShop(
			failing=(
				"_action/media/" + _media_id(client.shopware_id("item", failing.name), self.red.content_hash),
			)
		)
		with patch.object(client, "_send", shop):
			push([failing.name, other.name])

		self.assertEqual([row["id"] for row in _upserts_of(shop)], [client.shopware_id("item", other.name)])
		error = frappe.db.get_value("Item", failing.name, "custom_shop_sync_error")
		self.assertIn("HTTP 400", error)
		self.assertIn("A file with this name exists.", error)
		self.assertFalse(frappe.db.get_value("Item", failing.name, "custom_shopware_id"))
		self.assertTrue(
			frappe.db.exists("Error Log", {"reference_doctype": "Item", "reference_name": failing.name})
		)
		self.assertTrue(frappe.db.get_value("Item", other.name, "custom_shopware_id"))

	def test_an_item_only_switched_off_uploads_nothing(self):
		item = _make_sellable_item(
			"T6710045",
			price=None,
			custom_shop_active=0,
			custom_shopware_id="74" * 16,
			custom_shop_images=[{"image": self.red.file_url}],
		)
		self.assertEqual(self._payload(item).payload, {"id": "74" * 16, "active": False})
		shop = MediaShop([{"id": "74" * 16}])
		with patch.object(client, "_send", shop):
			push([item.name], force=True)

		self.assertEqual(shop.media_calls(), [])
		self.assertEqual(_upserts_of(shop), [{"id": "74" * 16, "active": False}])

	def test_an_image_of_another_site_is_linked(self):
		item = _make_sellable_item("T6710050", custom_shop_images=[{"image": URL}])
		shop = MediaShop()
		with patch.object(client, "_send", shop):
			push([item.name])

		media_id = _media_id(client.shopware_id("item", item.name), URL)
		self.assertEqual(
			shop.media_calls()[2:],
			[
				(
					"POST",
					"_action/media/external-link",
					{
						"url": URL,
						"id": media_id,
						"fileName": "seite.jpg",
						"mimeType": "image/jpeg",
						"mediaFolderId": FOLDER,
					},
				)
			],
		)
		self.assertEqual(len(_upserts_of(shop)), 1)

	def test_an_encoded_address_is_known_as_the_shop_stores_it(self):
		url = "https://cdn.example/bilder/vorne%20%26%20hinten.jpg"
		decoded = "https://cdn.example/bilder/vorne & hinten.jpg"
		item = _make_sellable_item("T6710060", custom_shop_images=[{"image": url}])
		payload = self._payload(item).payload
		shop = MediaShop()
		with patch.object(client, "_send", shop):
			push([item.name])

		product_id = payload["id"]
		link = shop.media_calls()[-1][2]
		self.assertEqual(
			(link["url"], link["id"], link["fileName"]),
			(url, _media_id(product_id, decoded), "vorne - hinten.jpg"),
		)

		# the shop has it under the decoded address: nothing to link
		row = _shop_media("a1" * 16, "b1" * 16, 0, path=decoded, users=[product_id])
		shop = MediaShop([_shop_product(payload, media=[row])])
		with patch.object(client, "_send", shop):
			push([item.name], force=True)
		self.assertEqual(shop.media_calls(), [])
		self.assertEqual(_upserts_of(shop)[0]["media"][0]["mediaId"], "b1" * 16)

	def test_a_file_name_the_shop_refuses_is_sent_with_hyphens(self):
		file = frappe.get_doc(
			{"doctype": "File", "file_name": "_test 50% & mehr.png", "content": _png((7, 7, 7))}
		).insert(ignore_permissions=True)
		item = _make_sellable_item("T6710061", custom_shop_images=[{"image": file.file_url}])
		shop = MediaShop()
		with patch.object(client, "_send", shop):
			push([item.name])

		stem = file.file_name.removesuffix(".png")
		self.assertIn("%", stem)
		upload = shop.media_calls()[-1][1]
		self.assertEqual(
			parse_qs(urlparse(upload).query)["fileName"], [stem.replace("%", "-").replace("&", "-")]
		)

	def test_a_network_error_while_uploading_ends_the_run(self):
		item = _make_sellable_item("T6710062", custom_shop_images=[{"image": self.red.file_url}])

		def down(method, url, **kwargs):
			if "/_action/media/" in url:
				raise requests.ConnectionError("shop down")
			return shop(method, url, **kwargs)

		shop = MediaShop()
		with patch.object(client, "_send", down), self.assertRaises(requests.ConnectionError):
			push([item.name])
		self.assertFalse(frappe.db.get_value("Item", item.name, "custom_shop_sync_error"))

	def test_the_comparison_shows_images_cover_and_texts(self):
		item = _make_sellable_item(
			"T6710060",
			custom_shopware_id="76" * 16,
			custom_shop_images=[{"image": self.red.file_url, "alt": "Vorne"}, {"image": URL}],
		)
		payload = self._payload(item).payload
		red = _shop_media(
			"a1" * 16, "b1" * 16, 0, file_hash=self.red.content_hash, texts={DE: ("Vorne", None)}
		)
		link = _shop_media("a2" * 16, "b2" * 16, 1, path=URL, texts={DE: (None, ""), EN: (None, None)})
		product = _shop_product(payload, visibilities=[("71" * 16, CHANNEL)], media=[red, link])

		def compared():
			with patch.object(client, "_send", FakeShop([product])):
				compare()
			content = frappe.get_last_doc("File", {"attached_to_doctype": "Shopware Settings"}).get_content()
			return [row[2:] for row in csv.reader(io.StringIO(content)) if row[0] == item.item_code]

		self.assertEqual(compared(), [])

		red["position"], link["position"] = 1, 0
		product["coverId"] = "a2" * 16
		link["media"]["translations"] = [{"languageId": EN, "alt": "Side", "title": None}]
		ours = f"{self.red.content_hash}, {URL}"
		self.assertEqual(
			compared(),
			[
				["images", ours, f"{URL}, {self.red.content_hash}"],
				["cover", self.red.content_hash, URL],
				["image alt de-DE", "1: Vorne", "2: Vorne"],
				["image alt en-GB", "", "1: Side"],
			],
		)


def _upserts_of(shop):
	return [
		row
		for request in shop.syncs()
		for operation in request
		if operation["action"] == "upsert"
		for row in operation["payload"]
	]


class TestImageTranslations(ShopwareTestCase):
	def setUp(self):
		super().setUp()
		self.red, self.blue = _make_file("_test_rot", (203, 0, 0)), _make_file("_test_blau", (0, 0, 204))

	def test_alt_text_and_title_of_each_row_are_texts_of_the_item(self):
		item = _make_shop_item(
			"T6720001",
			custom_shop_images=[
				{"image": self.red.file_url, "alt": "Vorne", "title": "Rot"},
				{"image": self.blue.file_url},
			],
		)
		first, second = item.custom_shop_images
		image_rows = [
			row for row in get_rows("Item", item.name) if row["reference_doctype"] == "Item Shop Image"
		]
		self.assertEqual(
			[
				(row["reference_name"], row["fieldname"], row["source_text"], row["language"])
				for row in image_rows
			],
			[
				(first.name, "alt", "Vorne", "en"),
				(first.name, "alt", "Vorne", "fr"),
				(first.name, "title", "Rot", "en"),
				(first.name, "title", "Rot", "fr"),
				# an empty text is listed too: the form names its row
				(second.name, "alt", None, "en"),
				(second.name, "alt", None, "fr"),
				(second.name, "title", None, "en"),
				(second.name, "title", None, "fr"),
			],
		)

		_make_translation(first, "alt", "en", "Front")
		_make_translation(second, "title", "en", "Blue")
		# the overview lists a text with a source text only
		self.assertEqual(
			[
				(row["reference_name"], row["fieldname"], row["translations"]["en"])
				for row in get_texts(doctype="Item", search="T6720001")["rows"]
				if row["reference_doctype"] == "Item Shop Image"
			],
			[(first.name, "alt", "Front"), (first.name, "title", None)],
		)
		self.assertEqual(
			[row["label"] for row in get_texts(doctype="Item", search="T6720001", fieldname="alt")["rows"]],
			["Row 1: Alt Text"],
		)

		item.reload()
		item.custom_shop_images[0].alt = "Vorderseite"
		item.remove(item.custom_shop_images[1])
		item.save()
		self.assertEqual(
			_translations(first, second), {("Item Shop Image", first.name, "alt", "en"): "Front"}
		)
		self.assertEqual(
			frappe.db.get_value("Shopware Translation", {"reference_name": first.name}, "source_text"),
			"Vorderseite",
		)


class TestImageImport(ShopwareTestCase):
	def setUp(self):
		super().setUp()
		self.red_png, self.blue_png, self.green_png = (
			_png(color) for color in ((205, 0, 0), (0, 0, 206), (0, 207, 0))
		)

	def _shop_media(self, number, position, content=None, path=None, texts=None):
		media_id = f"b{number}" * 16
		row = _shop_media(
			f"a{number}" * 16,
			media_id,
			position,
			file_hash=content and _md5(content),
			path=path or f"media/{number}/bild-{number}.png",
			texts=texts,
		)
		row["media"].update(
			fileName=f"_test_bild-{number}",
			fileExtension="png",
			url=f"https://shop.example/media/{number}/bild-{number}.png?ts=1",
		)
		return row

	def test_an_item_without_images_gets_the_products_cover_first(self):
		item = _make_shop_item("T6730001")
		other = _make_shop_item("T6730002")
		media = [
			self._shop_media(
				1,
				0,
				self.red_png,
				texts={
					DE: ("Deutscher Name", "Titel"),
					EN: ("Front", "English name"),
					FR: ("Deutscher Name", None),
				},
			),
			self._shop_media(2, 1, self.blue_png),
			self._shop_media(3, 2, path=URL),
		]
		products = [
			_product("T6730001", "81" * 16, media=media, cover_id="a2" * 16, en_name="English name"),
			# its download fails
			_product(
				"T6730002", "82" * 16, media=[self._shop_media(4, 0, self.green_png)], cover_id="a4" * 16
			),
		]
		downloads = {
			media[0]["media"]["url"]: self.red_png,
			media[1]["media"]["url"]: self.blue_png,
		}
		with patch.object(client, "_send", MediaShop(products, downloads=downloads)):
			counts = link_products()

		item.reload()
		rows = item.custom_shop_images
		self.assertEqual(
			[frappe.db.get_value("File", {"file_url": row.image}, "content_hash") for row in rows[:2]],
			[_md5(content) for content in (self.blue_png, self.red_png)],
		)
		self.assertEqual(rows[2].image, URL)
		self.assertEqual(item.image, rows[0].image)
		self.assertEqual(
			frappe.db.get_value("File", {"file_url": rows[0].image}, ["attached_to_name", "is_private"]),
			(item.name, 0),
		)
		# the name the storefront shows anyway is no text
		self.assertEqual((rows[1].alt, rows[1].title), (None, "Titel"))
		self.assertEqual(_translations(*rows), {("Item Shop Image", rows[1].name, "alt", "en"): "Front"})
		self.assertEqual(counts["Shop images imported"], 1)
		self.assertEqual(counts["Shop images not imported"], 1)
		self.assertEqual(frappe.get_doc("Item", other.name).custom_shop_images, [])

		with patch.object(client, "_send", MediaShop(products, downloads=downloads)):
			counts = link_products()
		self.assertEqual(len(frappe.get_doc("Item", item.name).custom_shop_images), 3)
		self.assertNotIn("Shop images imported", counts)
		self.assertNotIn("Text imported", counts)

	def test_a_variant_without_name_shows_its_parents(self):
		languages = {"de-DE": DE, "en-GB": EN, "fr-FR": FR}
		parent = {
			"translations": [{"languageId": DE, "name": "Eltern"}, {"languageId": EN, "name": "Parent"}]
		}
		variant = {"translations": [{"languageId": DE, "name": None}, {"languageId": EN, "name": "Own"}]}
		self.assertEqual(
			_shown_names(variant, parent, languages), {"de-DE": "Eltern", "en-GB": "Own", "fr-FR": "Eltern"}
		)
		self.assertEqual(
			_shown_names(parent, None, languages), {"de-DE": "Eltern", "en-GB": "Parent", "fr-FR": "Eltern"}
		)

	def test_texts_go_into_rows_of_the_same_image_that_have_none(self):
		red = _make_file("_test_rot", (205, 0, 0))
		item = _make_shop_item(
			"T6730010",
			item_name="Testartikel",
			custom_shop_images=[{"image": red.file_url, "alt": "Eigen"}, {"image": URL}],
		)
		first, second = item.custom_shop_images
		_make_translation(first, "title", "fr", "Propre")
		# as long as the shop allows
		long_title = "T" * 255
		media = [
			self._shop_media(
				5,
				0,
				self.red_png,
				texts={DE: ("Shop", long_title), EN: ("English", "Testartikel"), FR: (None, "Shop FR")},
			),
			self._shop_media(6, 1, path=URL, texts={DE: (None, "Link")}),
		]
		# the product's German name is "Deutscher Name"; without an English one the German one shows
		products = [_product("T6730010", "83" * 16, media=media, cover_id="a5" * 16)]
		with patch.object(client, "_send", MediaShop(products)):
			counts = link_products()

		first.reload()
		second.reload()
		self.assertEqual((first.alt, first.title, second.title), ("Eigen", long_title, "Link"))
		self.assertEqual(
			_translations(first, second),
			{
				("Item Shop Image", first.name, "alt", "en"): "English",
				("Item Shop Image", first.name, "title", "en"): "Testartikel",
				("Item Shop Image", first.name, "title", "fr"): "Propre",
			},
		)
		self.assertEqual(counts["Text kept"], 1)
		self.assertNotIn("Shop images imported", counts)

		with patch.object(client, "_send", MediaShop(products)):
			counts = link_products()
		self.assertNotIn("Text imported", counts)
