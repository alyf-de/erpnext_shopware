"""The Shop Images of an Item as the media of its Shopware product.

An image is known by its key: the content hash of its File, or the URL of an image on another
site, which the shop only links. Each product has media of its own; an image the product already
has with the same content or URL keeps the shop's IDs.
"""

import mimetypes
import os
import re
from urllib.parse import unquote_plus, urlencode, urlparse

import frappe
from frappe import _

from erpnext_shopware.shopware import client
from erpnext_shopware.shopware.translation import shop_translations

TEXT_FIELDS = {"alt": "alt", "title": "title"}
WEB_ADDRESSES = ("http://", "https://")
# Shopware refuses a file name with one of these
FORBIDDEN_IN_NAME = re.compile(r"""[\\/?*%&:|"'<>$#{}]""")
READ_ASSOCIATIONS = {"media": {"associations": {"translations": {}, "productMedia": {}}}}
READ_INCLUDES = {
	"product_media": ["id", "productId", "mediaId", "position", "media"],
	"media": ["id", "fileHash", "path", "translations", "productMedia"],
	"media_translation": ["languageId", "alt", "title"],
}


def read_rows(items: list[str]) -> dict[str, list[frappe._dict]]:
	"""The image rows by Item in order, each with the `key` of its image, and the `file` of a site file.

	Without a key, the image is neither a File of this site nor a web address.
	"""
	rows = frappe.get_all(
		"Item Shop Image",
		{"parenttype": "Item", "parent": ("in", items)},
		["name", "parent", "idx", "image", "alt", "title"],
		order_by="idx",
	)
	files = {
		file.file_url: file
		for file in frappe.get_all(
			"File",
			{"file_url": ("in", [row.image for row in rows]), "content_hash": ("is", "set")},
			["name", "file_url", "file_name", "content_hash"],
		)
	}
	by_item = {}
	for row in rows:
		if row.image.startswith(WEB_ADDRESSES):
			# as the shop stores the address it links
			row.key = unquote_plus(row.image)
		elif row.image in files:
			row.file = files[row.image]
			row.key = row.file.content_hash
		by_item.setdefault(row.parent, []).append(row)
	return by_item


def shop_key(media: dict) -> str | None:
	"""The key of a shop media: its file's hash, or the URL it links."""
	return media["fileHash"] or media["path"]


def mime_type(url: str) -> str | None:
	return mimetypes.guess_type(urlparse(url).path)[0]


def shop_file_name(name: str) -> str:
	return FORBIDDEN_IN_NAME.sub("-", name)


def payload(item, product_id: str, context) -> tuple[dict, list[str]]:
	"""`coverId` and `media` of the product, row 1 the cover, and the errors.

	Keeps the rows sent, each with its `media_id`, as `item.images`; the same image twice goes once.
	"""
	errors, images = [], {}
	for row in context.images.get(item.name, []):
		if not row.key:
			errors.append(
				_("Shop Images, row {0}: {1} is neither a File of this site nor a web address.").format(
					row.idx, row.image
				)
			)
		elif row.image.startswith(WEB_ADDRESSES) and not mime_type(row.image):
			errors.append(
				_("Shop Images, row {0}: the file type of {1} cannot be told from its address.").format(
					row.idx, row.image
				)
			)
		else:
			row.media_id = client.shopware_id("media", f"{product_id}:{row.key}")
			images.setdefault(row.media_id, row)
	item.images = list(images.values())

	media = [
		{
			"id": client.shopware_id("product_media", f"{product_id}:{row.media_id}"),
			"mediaId": row.media_id,
			"position": position,
			"media": {
				"id": row.media_id,
				"translations": shop_translations(
					"Item Shop Image", row, TEXT_FIELDS, context.languages, context.translations
				),
			},
		}
		for position, row in enumerate(item.images)
	]
	return {"coverId": media[0]["id"] if media else None, "media": media}, errors


def operations(item, payload: dict, product: dict) -> tuple[dict, dict]:
	"""The payload with the shop's IDs for the images the product has, and the deletes of the others.

	Marks the rows the product has as `matched`. A media another product uses too is neither
	deleted nor kept: its texts are that product's as well, so this one gets its own.
	"""
	shop_rows = {}
	for row in product["media"]:
		shop_rows.setdefault(shop_key(row["media"]), row)
	media = []
	for row, image in zip(payload["media"], item.images, strict=True):
		shop_row = shop_rows.get(image.key)
		if shop_row and _only_user(product, shop_row):
			image.matched = True
			row = {
				**row,
				"id": shop_row["id"],
				"mediaId": shop_row["mediaId"],
				"media": {**row["media"], "id": shop_row["mediaId"]},
			}
		media.append(row)
	payload = {**payload, "coverId": media[0]["id"] if media else None, "media": media}

	kept_rows = {row["id"] for row in media}
	kept_media = {row["mediaId"] for row in media}
	stale = [row for row in product["media"] if row["id"] not in kept_rows]
	return payload, {
		("product_media", "delete"): [{"id": row["id"]} for row in stale],
		("media", "delete"): [
			{"id": media_id}
			for media_id in dict.fromkeys(
				row["mediaId"]
				for row in stale
				if row["mediaId"] not in kept_media and _only_user(product, row)
			)
		],
	}


def _only_user(product: dict, row: dict) -> bool:
	return all(other["productId"] == product["id"] for other in row["media"]["productMedia"])


def _unmatched(item) -> list[frappe._dict]:
	"""The images of the payload the product does not have; a deactivation sends none."""
	if "media" not in item.payload:
		return []
	return [image for image in item.images if not image.matched]


def read_shop_media(items: list[frappe._dict]) -> frappe._dict:
	"""Which of the media to send the shop has, and with a file; the folder for new ones."""
	ids = [image.media_id for item in items for image in _unmatched(item)]
	if not ids:
		return frappe._dict(existing=set(), complete=set())
	found = client.search("media", {"ids": ids, "includes": {"media": ["id", "hasFile"]}})
	folders = client.search(
		"media-default-folder",
		{
			"filter": [{"type": "equals", "field": "entity", "value": "product"}],
			"associations": {"folder": {}},
		},
	)
	return frappe._dict(
		existing={media["id"] for media in found},
		complete={media["id"] for media in found if media["hasFile"]},
		folder=folders[0]["folder"]["id"],
	)


def upload(item, shop_media: frappe._dict):
	"""Create, upload or link each media of the Item the shop is missing.

	A media left without file by an earlier failure is uploaded again under its ID.
	"""
	for image in _unmatched(item):
		if image.media_id in shop_media.complete:
			continue
		if image.image.startswith(WEB_ADDRESSES):
			path = urlparse(image.image).path
			client.post(
				"_action/media/external-link",
				{
					"url": image.image,
					"id": image.media_id,
					"fileName": shop_file_name(unquote_plus(os.path.basename(path))),
					"mimeType": mime_type(image.image),
					"mediaFolderId": shop_media.folder,
				},
			)
			continue

		if image.media_id not in shop_media.existing:
			client.post("media", {"id": image.media_id, "mediaFolderId": shop_media.folder})
		stem, extension = os.path.splitext(image.file.file_name)
		stem, extension = shop_file_name(stem), extension.removeprefix(".")
		# a name the shop has for another media would leave this one without file
		name = client.get(
			"_action/media/provide-name?"
			+ urlencode({"fileName": stem, "extension": extension, "mediaId": image.media_id})
		)["fileName"]
		# no encodings: bytes, also of a text file such as an SVG
		content = frappe.get_doc("File", image.file.name).get_content(encodings=[])
		client.upload(
			f"_action/media/{image.media_id}/upload?" + urlencode({"extension": extension, "fileName": name}),
			f"{name}.{extension}",
			content,
		)
