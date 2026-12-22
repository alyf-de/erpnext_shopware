"""Links every shop Item to its Shopware product and imports the parts ERPNext maintains from the shop.

Read-only towards the shop. Safe to run again: a stored ID is replaced only when the shop no longer
has it, a text is never overwritten.
"""

import csv
import io
from collections import Counter

import frappe
import requests
from erpnext.controllers.item_variant import get_fields_excluded_from_variant_copy
from frappe import _
from frappe.model import no_value_fields
from frappe.utils import now_datetime, strip_html

from erpnext_shopware.shopware import category, client, media
from erpnext_shopware.shopware.client import search
from erpnext_shopware.shopware.translation import (
	comparable_text,
	default_locale,
	is_empty,
	language_ids,
	source_text,
	supported_languages,
)

TEXT_FIELDS = {"name": "item_name", "description": "description"}
FAMILY_SAVEPOINT = "shopware_variant_family"
IMAGES_SAVEPOINT = "shopware_item_images"


def run():
	user = frappe.session.user
	try:
		counts = link_products()
	except Exception:
		# not after the commit: the job rolls back, which drops after-commit callbacks
		frappe.publish_realtime(
			"msgprint", _("Linking the shop products failed, see the Error Log."), user=user
		)
		raise

	summary = "<br>".join(f"{label}: {count}" for label, count in counts.items())
	frappe.publish_realtime(
		"msgprint",
		_("Shop products linked. The result file is attached to the Shopware Settings.")
		+ "<br><br>"
		+ summary,
		user=user,
		after_commit=True,
	)


def link_products() -> Counter:
	"""Also imports the parts ERPNext maintains and attaches the result file."""
	settings = client.get_settings()
	languages = language_ids()
	rows = _import_delivery_times()
	attribute_rows, options = _link_attributes(languages)
	rows += attribute_rows
	products = search(
		"product",
		{
			"associations": {
				"translations": {},
				"properties": {},
				"options": {},
				"crossSellings": {"associations": {"translations": {}, "assignedProducts": {}}},
				"media": {"associations": {"media": {"associations": {"translations": {}}}}},
			},
			"includes": {
				"product": [
					"id",
					"productNumber",
					"parentId",
					"childCount",
					"translations",
					"properties",
					"options",
					"crossSellings",
					"coverId",
					"media",
				],
				"product_translation": ["languageId", "name", "description"],
				"property_group_option": ["id"],
				"product_cross_selling": [
					"id",
					"type",
					"active",
					"position",
					"translations",
					"assignedProducts",
				],
				"product_cross_selling_translation": ["languageId", "name"],
				"product_cross_selling_assigned_products": ["id", "productId", "position"],
				"product_media": ["id", "mediaId", "position", "media"],
				"media": ["id", "fileName", "fileExtension", "fileHash", "path", "url", "translations"],
				"media_translation": ["languageId", "alt", "title"],
			},
		},
	)
	by_number = {product["productNumber"]: product for product in products}

	id_owners = dict(
		frappe.get_all(
			"Item", {"custom_shopware_id": ("is", "set")}, ["custom_shopware_id", "name"], as_list=True
		)
	)
	items = frappe.get_all(
		"Item",
		filters={"custom_is_shop_item": 1},
		fields=["name", "item_code", "custom_shop_product_number", "custom_shopware_id"],
		order_by="name",
	)
	with_properties = set(frappe.get_all("Item Shop Property", {"parenttype": "Item"}, pluck="parent"))

	with_item, linked = set(), {}
	for item in items:
		number = item.custom_shop_product_number
		product = by_number.get(number)
		if not product:
			rows.append((_("Item without shop product"), item.item_code, "", ""))
			continue
		with_item.add(number)

		if item.custom_shopware_id and item.custom_shopware_id != product["id"]:
			note = _("Stored on the Item: {0}").format(item.custom_shopware_id)
			rows.append((_("ID mismatch, not changed"), item.item_code, product["id"], note))
			continue

		owner = id_owners.setdefault(product["id"], item.name)
		if owner != item.name:
			note = _("ID already on Item {0}").format(owner)
			rows.append((_("ID mismatch, not changed"), item.item_code, product["id"], note))
			continue

		if item.custom_shopware_id:
			rows.append((_("Already linked"), item.item_code, product["id"], ""))
		else:
			frappe.db.set_value("Item", item.name, "custom_shopware_id", product["id"])
			rows.append((_("Linked"), item.item_code, product["id"], ""))
		linked[number] = item

		translations = {t["languageId"]: t for t in product["translations"]}
		for key, fieldname in TEXT_FIELDS.items():
			if key != "name" and not settings.maintain_texts:
				continue
			texts = {
				locale: translations.get(language, {}).get(key) or ""
				for locale, language in languages.items()
			}
			rows += _import_translations(
				frappe._dict(doctype="Item", name=item.name),
				fieldname,
				texts,
				product["id"],
				label=fieldname,
				item_code=item.item_code,
			)

		# a variant's own options become its attribute values
		own_options = {option["id"] for option in product["options"]}
		shop_properties = [option for option in product["properties"] if option["id"] not in own_options]
		if settings.maintain_properties and shop_properties and item.name not in with_properties:
			rows.append(_import_properties(item, {**product, "properties": shop_properties}, options))

	for number, product in sorted(by_number.items()):
		if number not in with_item:
			rows.append((_("Shop product without Item"), "", product["id"], number))

	rows += _convert_families(by_number, linked, options)
	if settings.maintain_cross_selling:
		rows += _import_cross_selling(by_number, linked, languages)
	if settings.maintain_images:
		rows += _import_images(by_number, linked, languages)
	if settings.maintain_category_tree:
		rows += _import_category_texts(languages)

	attach_result("shopware-link", [_("Result"), _("Item Code"), _("Shopware ID"), _("Note")], rows)
	return Counter(row[0] for row in rows)


def _import_delivery_times() -> list[tuple]:
	"""A Shopware Delivery Time for each of the shop's delivery times not linked yet, found by name in any case."""
	shop_times = search("delivery-time", {"includes": {"delivery_time": ["id", "name"]}})
	live = {delivery_time["id"] for delivery_time in shop_times}
	records = frappe.get_all("Shopware Delivery Time", fields=["name", "shopware_id"])
	linked = {record.shopware_id for record in records} & live
	by_name = {record.name.casefold(): record for record in records}
	rows = []
	for delivery_time in shop_times:
		if delivery_time["id"] in linked:
			continue
		name = delivery_time["name"]
		record = by_name.get(name.casefold())
		if not record:
			frappe.get_doc(
				{
					"doctype": "Shopware Delivery Time",
					"delivery_time_name": name,
					"shopware_id": delivery_time["id"],
				}
			).insert(ignore_permissions=True)
			rows.append((_("Delivery time created"), "", delivery_time["id"], name))
		# an ID the shop no longer has: the delivery time was deleted and created again
		elif record.shopware_id not in live:
			frappe.db.set_value("Shopware Delivery Time", record.name, "shopware_id", delivery_time["id"])
			rows.append((_("Delivery time linked"), "", delivery_time["id"], record.name))
	return rows


def _link_attributes(languages: dict[str, str]) -> tuple[list[tuple], dict[str, tuple[str, str]]]:
	"""Find or create the Item Attribute of each property group, and the value of each option.

	Returns the result rows and, by option ID, the (attribute, value) it stands for.
	"""
	groups = search(
		"property-group",
		{
			"associations": {"options": {"associations": {"translations": {}}}, "translations": {}},
			"includes": {
				"property_group": ["id", "translations", "options"],
				"property_group_translation": ["languageId", "name"],
				"property_group_option": ["id", "translations"],
				"property_group_option_translation": ["languageId", "name"],
			},
		},
	)
	by_id = dict(
		frappe.get_all(
			"Item Attribute",
			{"custom_shopware_id": ("is", "set")},
			["custom_shopware_id", "name"],
			as_list=True,
		)
	)
	name_length = (
		frappe.get_meta("Item Attribute").get_field("attribute_name").length or frappe.db.VARCHAR_LEN
	)
	value_length = (
		frappe.get_meta("Item Attribute Value").get_field("attribute_value").length or frappe.db.VARCHAR_LEN
	)

	rows, options = [], {}
	default = default_locale()
	for group in groups:
		names = _names(group, languages)
		shop_name = names[default]
		name = by_id.get(group["id"]) or frappe.db.exists("Item Attribute", shop_name)
		if not name and len(shop_name) > name_length:
			rows.append((_("Text too long"), "", group["id"], shop_name))
			continue
		attribute = frappe.get_doc("Item Attribute", name) if name else frappe.new_doc("Item Attribute")
		if attribute.custom_shopware_id and attribute.custom_shopware_id != group["id"]:
			note = _("Stored on Item Attribute {0}: {1}").format(name, attribute.custom_shopware_id)
			rows.append((_("ID mismatch, not changed"), "", group["id"], note))
			continue
		if attribute.numeric_values:
			rows.append((_("Skipped: numeric Item Attribute"), "", group["id"], name))
			continue

		changed = not attribute.custom_shopware_id
		if not name:
			attribute.attribute_name = shop_name
			rows.append((_("Item Attribute created"), "", group["id"], shop_name))
		elif changed:
			rows.append((_("Item Attribute linked"), "", group["id"], _renamed(name, name, shop_name)))
		else:
			rows.append(
				(_("Item Attribute already linked"), "", group["id"], _renamed(name, name, shop_name))
			)
		attribute.custom_shopware_id = group["id"]

		linked = []
		for option in group["options"]:
			option_names = _names(option, languages)
			value = _find_value(attribute, option["id"], option_names[default])
			if not value and len(option_names[default]) > value_length:
				rows.append((_("Text too long"), "", option["id"], option_names[default]))
				continue
			if not value:
				value = attribute.append(
					"item_attribute_values",
					{
						"attribute_value": option_names[default],
						"abbr": _abbr(attribute, option_names[default]),
					},
				)
				result = _("Attribute value created")
			elif value.custom_shopware_id == option["id"]:
				result = _("Attribute value already linked")
			elif value.custom_shopware_id:
				note = _("Stored on value {0} of Item Attribute {1}: {2}").format(
					value.attribute_value, attribute.attribute_name, value.custom_shopware_id
				)
				rows.append((_("ID mismatch, not changed"), "", option["id"], note))
				continue
			else:
				result = _("Attribute value linked")
			note = _renamed(
				f"{attribute.attribute_name}: {value.attribute_value}",
				value.attribute_value,
				option_names[default],
			)
			rows.append((result, "", option["id"], note))

			if value.custom_shopware_id != option["id"]:
				value.custom_shopware_id = option["id"]
				changed = True
			linked.append((option, option_names, value))

		if changed:
			attribute.save(ignore_permissions=True)
		# a new record has its name only now
		rows += _import_translations(
			attribute, "attribute_name", names, group["id"], label=attribute.attribute_name
		)
		for option, option_names, value in linked:
			options[option["id"]] = (attribute.name, value.attribute_value)
			rows += _import_translations(
				value, "attribute_value", option_names, option["id"], label=value.attribute_value
			)

	return rows, options


def _renamed(note: str, ours: str, theirs: str) -> str:
	if ours == theirs:
		return note
	return _("{0} (in the shop: {1}; the next transfer renames it in the shop)").format(note, theirs)


def _find_value(attribute, option_id: str, shop_name: str):
	"""The value row by its Shopware ID, else by its text, which ERPNext keeps unique regardless of case."""
	for row in attribute.item_attribute_values:
		if row.custom_shopware_id == option_id:
			return row
	for row in attribute.item_attribute_values:
		if row.attribute_value.casefold() == shop_name.casefold():
			return row
	return None


def _names(entity: dict, languages: dict[str, str]) -> dict[str, str | None]:
	names = {translation["languageId"]: translation["name"] for translation in entity["translations"]}
	return {locale: names.get(language) for locale, language in languages.items()}


def _import_translations(
	doc, fieldname: str, texts: dict[str, str | None], shopware_id: str, label: str, item_code: str = ""
) -> list[tuple]:
	"""A Shopware Translation for each of the shop's `texts` by locale that differs from the default one.

	One already there is kept; where it differs from the shop's text, the note says so.
	"""
	rows = []
	for locale, language in supported_languages().items():
		key = {
			"reference_doctype": doc.doctype,
			"reference_name": doc.name,
			"fieldname": fieldname,
			"language": language,
		}
		text = texts[locale]
		note = f"{label}: {locale}"
		kept = frappe.db.get_value("Shopware Translation", key, "translation")
		if kept is not None:
			if comparable_text(kept) != comparable_text(text) and not is_empty(text):
				note = _(
					"{0} (ERPNext: {1}, shop: {2}; the next transfer sends the text from ERPNext)"
				).format(
					note,
					source_text(doc.doctype, fieldname, kept),
					source_text(doc.doctype, fieldname, text),
				)
				rows.append((_("Text kept"), item_code, shopware_id, note))
			continue
		if is_empty(text) or text == texts[default_locale()]:
			continue
		translation = frappe.get_doc({"doctype": "Shopware Translation", **key, "translation": text})
		translation.flags.from_shop = True
		translation.insert(ignore_permissions=True)
		rows.append((_("Text imported"), item_code, shopware_id, note))
	return rows


def _import_category_texts(languages: dict[str, str]) -> list[tuple]:
	shop = category.read_shop()
	rows = []
	for record in frappe.get_all(
		"Shop Category",
		{"shopware_id": ("is", "set")},
		["name", "shopware_id", *category.TEXT_FIELDS.values()],
		order_by="lft",
	):
		shop_category = shop.get(record.shopware_id)
		if not shop_category:
			rows.append((_("Shop category not found"), "", record.shopware_id, record.name))
			continue
		rows += import_category_texts(record, shop_category, languages)
	return rows


def import_category_texts(record, shop_category: dict, languages: dict[str, str]) -> list[tuple]:
	"""Only where the Shop Category has no text yet."""
	default = default_locale()
	rows = []
	translations = {row["languageId"]: row for row in shop_category["translations"]}
	for key, fieldname in category.TEXT_FIELDS.items():
		texts = {locale: translations.get(language, {}).get(key) for locale, language in languages.items()}
		label = _("Shop Category {0}, {1}").format(record.name, fieldname)
		ours, theirs = record.get(fieldname), texts[default]
		note = f"{label}: {default}"
		if is_empty(ours) and not is_empty(theirs):
			# before the translations: they take their source text from the record
			frappe.db.set_value("Shop Category", record.name, fieldname, theirs)
			rows.append((_("Text imported"), "", record.shopware_id, note))
		elif not is_empty(theirs) and comparable_text(ours) != comparable_text(theirs):
			note = _("{0} (ERPNext: {1}, shop: {2}; the next transfer sends the text from ERPNext)").format(
				note,
				source_text("Shop Category", fieldname, ours),
				source_text("Shop Category", fieldname, theirs),
			)
			rows.append((_("Text kept"), "", record.shopware_id, note))
		rows += _import_translations(
			frappe._dict(doctype="Shop Category", name=record.name),
			fieldname,
			texts,
			record.shopware_id,
			label=label,
		)
	return rows


def _abbr(attribute, value: str) -> str:
	"""ERPNext requires an abbreviation unique within the attribute: the value in capitals, numbered if taken."""
	taken = {row.abbr.casefold() for row in attribute.item_attribute_values}
	abbr, number = value.upper(), 1
	while abbr.casefold() in taken:
		number += 1
		abbr = f"{value.upper()}-{number}"
	return abbr


def _import_properties(item, product: dict, options: dict[str, tuple[str, str]]) -> tuple:
	"""Write the product's properties to the Item; an option without Item Attribute value is reported."""
	pairs = sorted(options[option["id"]] for option in product["properties"] if option["id"] in options)
	for idx, (attribute, value) in enumerate(pairs, start=1):
		frappe.get_doc(
			{
				"doctype": "Item Shop Property",
				"parent": item.name,
				"parenttype": "Item",
				"parentfield": "custom_shop_properties",
				"idx": idx,
				"attribute": attribute,
				"attribute_value": value,
			}
		).db_insert()

	unknown = [option["id"] for option in product["properties"] if option["id"] not in options]
	if unknown:
		note = _("{0} imported; options without Item Attribute value: {1}").format(
			len(pairs), ", ".join(unknown)
		)
		return (_("Shop properties incomplete"), item.item_code, product["id"], note)
	return (_("Shop properties imported"), item.item_code, product["id"], len(pairs))


def _import_cross_selling(
	products: dict[str, dict], items: dict[str, dict], languages: dict[str, str]
) -> list[tuple]:
	"""Write the manual lists of each product to its Item, if that has no cross-selling rows.

	A list goes to the Shopware Cross-Selling Group of its name in the default language, created if
	there is none and a row of the list is imported. Inactive lists and lists whose name cannot be a
	group's are reported. `products` and the linked `items` by product number.
	"""
	default = default_locale()
	targets = {
		item.custom_shopware_id: item
		for item in frappe.get_all(
			"Item",
			{"custom_shopware_id": ("is", "set")},
			["name", "item_code", "item_name", "custom_shopware_id"],
		)
	}
	with_rows = set(frappe.get_all("Item Shop Cross-Selling", {"parenttype": "Item"}, pluck="parent"))
	position = max(frappe.get_all("Shopware Cross-Selling Group", pluck="position"), default=0)

	rows, translated = [], set()
	for number, item in sorted(items.items()):
		product = products[number]
		lists = [list_ for list_ in product["crossSellings"] if list_["type"] == "productList"]
		if item.name in with_rows or not lists:
			continue

		imported, without_item, itself = {}, [], False
		for list_ in sorted(lists, key=lambda list_: list_["position"]):
			names = {locale: (name or "").strip() for locale, name in _names(list_, languages).items()}
			name = names[default]
			not_imported = (_("Cross-selling list not imported"), item.item_code, list_["id"])
			if not list_["active"]:
				rows.append((*not_imported, _("Inactive in the shop: {0}").format(name)))
				continue
			if not name or len(name) > frappe.db.VARCHAR_LEN or "<" in name or ">" in name:
				rows.append((*not_imported, _("Name empty, too long or with < or >: {0}").format(name)))
				continue

			assigned = list_["assignedProducts"]
			itself = itself or any(row["productId"] == product["id"] for row in assigned)
			without_item += [row["productId"] for row in assigned if row["productId"] not in targets]
			found = [
				row for row in assigned if row["productId"] in targets and row["productId"] != product["id"]
			]
			if not found:
				continue

			group = frappe.db.get_value("Shopware Cross-Selling Group", {"group_name": name})
			if not group:
				position += 1
				new_group = frappe.get_doc(
					{"doctype": "Shopware Cross-Selling Group", "group_name": name, "position": position}
				).insert(ignore_permissions=True)
				group = new_group.name
			if group not in translated:
				translated.add(group)
				rows += _import_translations(
					frappe._dict(doctype="Shopware Cross-Selling Group", name=group),
					"group_name",
					names,
					list_["id"],
					label=name,
					item_code=item.item_code,
				)
			for row in sorted(found, key=lambda row: (row["position"], targets[row["productId"]].item_code)):
				target = targets[row["productId"]]
				imported.setdefault((group, target.name), target.item_name)

		for idx, ((group, target), item_name) in enumerate(imported.items(), start=1):
			frappe.get_doc(
				{
					"doctype": "Item Shop Cross-Selling",
					"parent": item.name,
					"parenttype": "Item",
					"parentfield": "custom_shop_cross_selling",
					"idx": idx,
					"cross_selling_group": group,
					"item": target,
					"item_name": item_name,
				}
			).db_insert()

		left_out = []
		if without_item:
			left_out.append(_("products without Item: {0}").format(", ".join(without_item)))
		if itself:
			left_out.append(_("the product itself"))
		if left_out:
			note = _("{0} imported; left out: {1}").format(len(imported), "; ".join(left_out))
			rows.append((_("Shop cross-selling incomplete"), item.item_code, product["id"], note))
		else:
			rows.append((_("Shop cross-selling imported"), item.item_code, product["id"], len(imported)))
	return rows


def _import_images(
	products: dict[str, dict], items: dict[str, dict], languages: dict[str, str]
) -> list[tuple]:
	"""Download each product's images into its Item if that has none, and import the images' texts.

	A text is imported where ERPNext has none, into rows of the same image and into the images just
	downloaded. `products` and the linked `items` by product number.
	"""
	image_rows = media.read_rows([item.name for item in items.values()])
	by_id = {product["id"]: product for product in products.values()}
	rows = []
	for number, item in sorted(items.items()):
		product = products[number]
		if not product["media"]:
			continue
		if item.name in image_rows:
			shop_media = {}
			for shop_row in product["media"]:
				shop_media.setdefault(media.shop_key(shop_row["media"]), shop_row["media"])
			pairs = [
				(row, shop_media[row.key])
				for row in image_rows[item.name]
				if row.key and row.key in shop_media
			]
		else:
			pairs, result = _download_images(item, product)
			rows.append(result)
		names = _shown_names(product, by_id.get(product["parentId"]), languages)
		rows += _import_image_texts(item, names, pairs, languages)
	return rows


def _shown_names(product: dict, parent: dict | None, languages: dict[str, str]) -> dict[str, str | None]:
	"""The name the storefront shows by locale: a variant's own or its parent's, else the default language's."""
	names = {}
	for source in (parent, product):
		if source:
			names.update({row["languageId"]: row["name"] for row in source["translations"] if row["name"]})
	default = names.get(languages[default_locale()])
	return {locale: names.get(language) or default for locale, language in languages.items()}


def _download_images(item, product: dict) -> tuple[list[tuple], tuple]:
	"""The product's images as rows of the Item, the cover first; all or none.

	Returns the pairs of row and shop media, and the result row. An image the shop only links stays
	a link. A download that fails or a file ERPNext refuses is reported.
	"""
	shop_rows = sorted(product["media"], key=lambda row: (row["id"] != product["coverId"], row["position"]))
	try:
		contents = [
			None
			# a media left without file has no path; its download fails
			if (row["media"]["path"] or "").startswith(media.WEB_ADDRESSES)
			else client.download(row["media"]["url"])
			for row in shop_rows
		]
	except requests.RequestException as e:
		return [], (_("Shop images not imported"), item.item_code, product["id"], str(e))

	frappe.db.savepoint(IMAGES_SAVEPOINT)
	try:
		pairs = _insert_images(item, shop_rows, contents)
	except frappe.ValidationError as e:
		frappe.db.rollback(save_point=IMAGES_SAVEPOINT)
		return [], (_("Shop images not imported"), item.item_code, product["id"], strip_html(str(e)))
	frappe.db.release_savepoint(IMAGES_SAVEPOINT)
	# as a save would: row 1 is the main image
	frappe.db.set_value("Item", item.name, "image", pairs[0][0].image, update_modified=False)
	return pairs, (_("Shop images imported"), item.item_code, product["id"], len(pairs))


def _insert_images(item, shop_rows: list[dict], contents: list[bytes | None]) -> list[tuple]:
	pairs = []
	for idx, (shop_row, content) in enumerate(zip(shop_rows, contents, strict=True), start=1):
		shop_media = shop_row["media"]
		image = shop_media["path"]
		if content is not None:
			image = (
				frappe.get_doc(
					{
						"doctype": "File",
						"file_name": f"{shop_media['fileName']}.{shop_media['fileExtension']}",
						"attached_to_doctype": "Item",
						"attached_to_name": item.name,
						"is_private": 0,
						"content": content,
					}
				)
				.insert(ignore_permissions=True)
				.file_url
			)
		row = frappe.get_doc(
			{
				"doctype": "Item Shop Image",
				"parent": item.name,
				"parenttype": "Item",
				"parentfield": "custom_shop_images",
				"idx": idx,
				"image": image,
			}
		)
		row.db_insert()
		pairs.append((row, shop_media))
	return pairs


def _import_image_texts(
	item, names: dict[str, str | None], pairs: list[tuple], languages: dict[str, str]
) -> list[tuple]:
	"""The alt text and title of each shop media into its row, where ERPNext has none.

	Only a text that differs from the product's name in its language (`names` by locale), which the
	storefront shows for an empty one.
	"""
	default = default_locale()
	rows = []
	for row, shop_media in pairs:
		translations = {translation["languageId"]: translation for translation in shop_media["translations"]}
		for fieldname in media.TEXT_FIELDS.values():
			texts = {}
			for locale, language in languages.items():
				text = translations.get(language, {}).get(fieldname)
				texts[locale] = None if is_empty(text) or text == names[locale] else text
			label = _("Image {0}, {1}").format(row.idx, fieldname)
			if texts[default] and not row.get(fieldname):
				frappe.db.set_value("Item Shop Image", row.name, fieldname, texts[default])
				rows.append((_("Text imported"), item.item_code, shop_media["id"], f"{label}: {default}"))
			rows += _import_translations(
				frappe._dict(doctype="Item Shop Image", name=row.name),
				fieldname,
				texts,
				shop_media["id"],
				label=label,
				item_code=item.item_code,
			)
	return rows


def _convert_families(products: dict[str, dict], items: dict[str, dict], options: dict) -> list[tuple]:
	"""Make each shop parent and its variants an ERPNext template with variants, a result row each.

	`products` and the linked `items` by product number, `options` as `_link_attributes` returns them.
	"""
	children = {}
	for product in products.values():
		if product["parentId"]:
			children.setdefault(product["parentId"], []).append(product)
	return [
		_convert_family(parent, children.get(parent["id"], []), items, options)
		for _number, parent in sorted(products.items())
		if parent["childCount"]
	]


def _convert_family(parent: dict, children: list[dict], items: dict, options: dict) -> tuple:
	"""Convert one family, all or nothing; one already converted the same way stays as it is."""
	not_converted = _("Variants not converted")
	missing = [p["productNumber"] for p in (parent, *children) if p["productNumber"] not in items]
	if missing:
		note = _("No linked shop Item for product number {0}").format(", ".join(missing))
		return (not_converted, "", parent["id"], note)

	template = items[parent["productNumber"]]
	unknown = [
		option["id"] for child in children for option in child["options"] if option["id"] not in options
	]
	if unknown:
		note = _("Options without Item Attribute value: {0}").format(", ".join(unknown))
		return (not_converted, template.item_code, parent["id"], note)

	variants = {
		items[child["productNumber"]].name: sorted(options[option["id"]] for option in child["options"])
		for child in sorted(children, key=lambda child: child["productNumber"])
	}
	attributes = sorted({pair[0] for pairs in variants.values() for pair in pairs})
	expected = {
		template.name: (1, None, tuple((attribute, "") for attribute in attributes)),
		**{name: (0, template.name, tuple(pairs)) for name, pairs in variants.items()},
	}
	state = _family_state(list(expected))
	if state == expected:
		return (_("Already converted"), template.item_code, parent["id"], "")
	if state != {name: (0, None, ()) for name in expected}:
		differing = [name for name in expected if state[name] != expected[name]]
		note = _("Template or variant in ERPNext already, differently: {0}").format(", ".join(differing))
		return (_("Converted differently, not changed"), template.item_code, parent["id"], note)

	with_stock = frappe.get_all(
		"Stock Ledger Entry",
		{"item_code": ("in", list(expected)), "is_cancelled": 0},
		pluck="item_code",
		distinct=True,
	)
	if with_stock:
		note = _("Stock ledger entries exist for {0}").format(", ".join(sorted(with_stock)))
		return (not_converted, template.item_code, parent["id"], note)

	frappe.db.savepoint(FAMILY_SAVEPOINT)
	try:
		taken, differing = _make_variants(template.name, variants, attributes)
	except frappe.ValidationError as e:
		frappe.db.rollback(save_point=FAMILY_SAVEPOINT)
		# a savepoint rollback leaves the cached documents as they were saved
		for name in expected:
			frappe.clear_document_cache("Item", name)
		return (not_converted, template.item_code, parent["id"], strip_html(str(e)))
	frappe.db.release_savepoint(FAMILY_SAVEPOINT)

	note = _("Variants: {0}").format(", ".join(variants))
	if taken:
		note += "; " + _("taken by the template from its variants: {0}").format(", ".join(taken))
	if differing:
		note += "; " + _(
			"differs between the variants, the next save of the template overwrites it: {0}"
		).format(", ".join(differing))
	return (_("Converted to template and variants"), template.item_code, parent["id"], note)


def _family_state(names: list[str]) -> dict[str, tuple]:
	"""(has_variants, variant_of, sorted attribute rows) by Item."""
	rows = {}
	for row in frappe.get_all(
		"Item Variant Attribute",
		{"parenttype": "Item", "parent": ("in", names)},
		["parent", "attribute", "attribute_value"],
	):
		rows.setdefault(row.parent, []).append((row.attribute, row.attribute_value or ""))
	return {
		item.name: (item.has_variants, item.variant_of, tuple(sorted(rows.get(item.name, []))))
		for item in frappe.get_all("Item", {"name": ("in", names)}, ["name", "has_variants", "variant_of"])
	}


def _make_variants(template_name: str, variants: dict[str, list], attributes: list[str]) -> tuple:
	"""Save the template, then each variant, so that ERPNext validates them; returns what `_take_shared_values` does."""
	template = frappe.get_doc("Item", template_name)
	docs = [frappe.get_doc("Item", name) for name in variants]
	shared = _take_shared_values(template, docs)
	template.has_variants = 1
	template.variant_based_on = "Item Attribute"
	template.set("attributes", [{"attribute": attribute} for attribute in attributes])
	template.flags.dont_update_variants = True
	template.save(ignore_permissions=True)

	for doc in docs:
		# set only once: a save refuses to set it on an existing Item
		frappe.db.set_value("Item", doc.name, "variant_of", template.name, update_modified=False)
		doc.variant_of = template.name
		doc.set(
			"attributes",
			[{"attribute": attribute, "attribute_value": value} for attribute, value in variants[doc.name]],
		)
		doc.save(ignore_permissions=True)
	return shared


def _take_shared_values(template, variants: list) -> tuple[list[str], list[str]]:
	"""Give the template each value all its variants share in a field its saves copy to them.

	Else the template's next save would overwrite them. Returns the fields changed, and those in
	which the variants differ from each other.
	"""
	# as ERPNext's `copy_attributes_to_variant` picks them, tables aside
	listed = set(frappe.get_all("Variant Field", pluck="field_name"))
	excluded = get_fields_excluded_from_variant_copy(template, variants[0])
	taken, differing = [], []
	for df in template.meta.fields:
		if df.fieldtype in no_value_fields or df.fieldname in excluded:
			continue
		if not (df.reqd or df.fieldname in listed):
			continue
		values = {variant.get(df.fieldname) for variant in variants}
		if len(values) > 1:
			differing.append(df.fieldname)
		elif template.get(df.fieldname) not in values:
			template.set(df.fieldname, values.pop())
			taken.append(df.fieldname)
	return taken, differing


def attach_result(file_prefix: str, header: list[str], rows: list[tuple]):
	"""Attached to the Shopware Settings, where the user started the job."""
	out = io.StringIO()
	writer = csv.writer(out)
	writer.writerow(header)
	writer.writerows(rows)
	frappe.get_doc(
		{
			"doctype": "File",
			"file_name": f"{file_prefix}-{now_datetime():%Y-%m-%d-%H%M%S}.csv",
			"attached_to_doctype": "Shopware Settings",
			"attached_to_name": "Shopware Settings",
			"is_private": 1,
			"content": out.getvalue(),
		}
	).insert(ignore_permissions=True)
