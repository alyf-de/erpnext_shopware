"""Pushes the tree of Shop Categories to the shop's categories, and lists the differences without writing.

Every run reads all of the shop's categories and sends only what differs. The description is the
exception: the shop rewrites HTML, so it is sent when it changed in ERPNext since the last transfer.
Of a category only the shop has, nothing but its place among its siblings is ever changed. Nothing
is deleted.
"""

import hashlib
import json
from collections import Counter

import frappe
from frappe import _
from frappe.utils.nestedset import get_descendants_of

from erpnext_shopware.shopware import client
from erpnext_shopware.shopware.translation import comparable_text, get_translations, shop_translations

CHUNK_SIZE = 25
TEXT_FIELDS = {
	"name": "category_name",
	"description": "description",
	"metaTitle": "meta_title",
	"metaDescription": "meta_description",
	"keywords": "keywords",
}
SCALAR_FIELDS = ("parentId", "afterCategoryId", "active", "visible")


def read_shop(ids: list[str] | None = None) -> dict[str, dict]:
	"""Every category of the shop with its translations, by ID; with `ids` only those."""
	categories = client.search(
		"category",
		{
			**({"ids": ids} if ids else {}),
			"associations": {"translations": {}},
			"includes": {
				"category": ["id", *SCALAR_FIELDS, "translations"],
				"category_translation": ["languageId", *TEXT_FIELDS],
			},
		},
	)
	return {category["id"]: category for category in categories}


def push(languages: dict[str, str]):
	"""Send what differs; a rejected request is retried category by category.

	A category moved to another parent has its Items and those of its subcategories sent again by the
	product transfer that follows.
	"""
	records = _records()
	shop = read_shop()
	for record in records:
		# created by a run that ended before it could store the ID
		if not record.shopware_id and record.id in shop:
			frappe.db.set_value("Shop Category", record.name, "shopware_id", record.id, update_modified=False)

	entries = differences(records, shop, languages)
	for entry in entries:
		# before the move is sent: if the shop's reply never arrives, the next run sees no move
		if entry.record and not entry.new and "parentId" in entry.payload:
			_resend_items(entry.record.name)
	frappe.db.commit()  # nosemgrep
	errors, rejected = {}, set()
	for start in range(0, len(entries), CHUNK_SIZE):
		chunk = entries[start : start + CHUNK_SIZE]
		try:
			_sync(chunk, rejected)
		except client.ShopwareError:
			for entry in chunk:
				try:
					_sync([entry], rejected)
				except client.ShopwareError as e:
					_fail(entry, str(e), errors)
					if entry.new:
						rejected.add(entry.id)
				else:
					_mark_sent(entry)
		else:
			for entry in chunk:
				_mark_sent(entry)
		# the shop has taken the chunk: keep the IDs of the new categories even if the job dies later
		frappe.db.commit()  # nosemgrep

	for record in records:
		error = errors.get(record.name)
		values = {"sync_error": error}
		if not error:
			values["description_hash"] = record.new_description_hash
		if values != {key: record[key] for key in values}:
			frappe.db.set_value("Shop Category", record.name, values, update_modified=False)


def compare(languages: dict[str, str]) -> tuple[list[tuple], Counter]:
	"""The rows of the comparison file and the counts for the summary. Writes nothing to the shop."""
	rows, counts = [], Counter()
	for entry in differences(_records(), read_shop(), languages):
		name = entry.record.name if entry.record else ""
		for field, ours, theirs in entry.rows:
			changes_address = field == "parentId" or field.startswith("name ")
			rows.append(
				(name, entry.id, field, _cell(ours), _cell(theirs), _("Yes") if changes_address else "")
			)
			if changes_address:
				counts[_("Category differences that change an address")] += 1
		counts[_("New categories") if entry.new else _("Categories with differences")] += 1
	return rows, counts


def differences(records: list[frappe._dict], shop: dict[str, dict], languages: dict[str, str]) -> list:
	"""Each category that differs, parents and earlier siblings first, so that the shop can write them in turn.

	Each with `id`, `record` (None for a category only the shop has), `new`, `payload` (what differs;
	a new category in full) and `rows`: (field, ERPNext's value, the shop's) of each difference.
	"""
	by_name = {record.name: record for record in records}
	known = {record.id for record in records}
	translations = get_translations(list(by_name))
	children = {}
	for record in records:
		record.parent_id = by_name[record.parent_shop_category].id if record.parent_shop_category else None
		children.setdefault(record.parent_id, []).append(record)
	shop_children = {}
	for category in shop.values():
		shop_children.setdefault(category["parentId"], []).append(category)

	# ERPNext's children by position and name, then the ones only the shop has, as the shop shows them
	chains = {}
	for parent_id, siblings in children.items():
		ours = sorted(siblings, key=lambda record: (record.position or 0, record.category_name.casefold()))
		chain = [frappe._dict(id=record.id, record=record) for record in ours]
		chain += [
			frappe._dict(id=category["id"], record=None)
			for category in shop_order(shop_children.get(parent_id, []))
			if category["id"] not in known
		]
		after = None
		for node in chain:
			node.after, after = after, node.id
		chains[parent_id] = chain

	entries = []

	def walk(parent_id):
		for node in chains.get(parent_id, []):
			entry = _difference(node, shop.get(node.id), languages, translations)
			if entry:
				entries.append(entry)
			if node.record:
				walk(node.id)

	walk(None)
	return entries


def shop_order(siblings: list[dict]) -> list[dict]:
	"""The siblings in the order the shop shows them, as Shopware's `AfterSort` reads the chain.

	Those without a predecessor first; then the one after the last, or the next remaining one where the chain breaks.
	"""
	remaining = sorted(siblings, key=lambda category: category["afterCategoryId"] is not None)
	ordered = []
	while remaining:
		last_id = ordered[-1]["id"] if ordered else None
		follower = next(
			(category for category in remaining if ordered and category["afterCategoryId"] == last_id),
			remaining[0],
		)
		remaining.remove(follower)
		ordered.append(follower)
	return ordered


def deactivate(shopware_id: str):
	client.sync(
		[{"entity": "category", "action": "upsert", "payload": [{"id": shopware_id, "active": False}]}]
	)


def note_address_change():
	"""Tell the user that the next transfer changes the category's address in the shop, once per request."""
	message = _(
		"With the next transfer, the address of this category and its subcategories changes in the shop. The old address redirects to the new one."
	)
	if message not in [entry.get("message") for entry in frappe.message_log]:
		frappe.msgprint(message, indicator="blue")


def _records() -> list[frappe._dict]:
	records = frappe.get_all(
		"Shop Category",
		fields=[
			"name",
			"parent_shop_category",
			"position",
			"shop_active",
			"shop_visible",
			"shopware_id",
			"sync_error",
			"description_hash",
			*TEXT_FIELDS.values(),
		],
		order_by="lft",
	)
	for record in records:
		record.id = record.shopware_id or client.shopware_id("shop_category", record.name)
	return records


def _difference(node, category: dict | None, languages: dict[str, str], translations: dict):
	if not node.record:
		if category["afterCategoryId"] == node.after:
			return None
		return frappe._dict(
			id=node.id,
			record=None,
			new=False,
			payload={"id": node.id, "afterCategoryId": node.after},
			rows=[("afterCategoryId", node.after, category["afterCategoryId"])],
		)

	record = node.record
	ours = {
		"parentId": record.parent_id,
		"afterCategoryId": node.after,
		"active": bool(record.shop_active),
		"visible": bool(record.shop_visible),
	}
	texts = shop_translations("Shop Category", record, TEXT_FIELDS, languages, translations)
	descriptions = {language_id: text["description"] for language_id, text in texts.items()}
	record.new_description_hash = hashlib.sha256(
		json.dumps(descriptions, sort_keys=True).encode()
	).hexdigest()
	if not category:
		return frappe._dict(
			id=node.id,
			record=record,
			new=True,
			payload={"id": node.id, "type": "page", **ours, "translations": texts},
			rows=[(_("New category"), record.category_name, None)],
		)

	payload, rows = {}, []
	for key, value in ours.items():
		if value != category[key]:
			payload[key] = value
			rows.append((key, value, category[key]))
	shop_texts = {row["languageId"]: row for row in category["translations"]}
	default_texts = texts[next(iter(languages.values()))]
	for locale, language_id in languages.items():
		for key, text in texts[language_id].items():
			if key == "description" and record.new_description_hash == record.description_hash:
				continue
			ours_text = comparable_text(text)
			theirs_text = comparable_text(shop_texts.get(language_id, {}).get(key))
			# without a translation the shop shows the default language: the same text there is no difference
			if ours_text is None and theirs_text == comparable_text(default_texts[key]):
				continue
			if ours_text != theirs_text:
				payload.setdefault("translations", {}).setdefault(language_id, {})[key] = text
				rows.append((f"{key} {locale}", ours_text, theirs_text))
	if not payload:
		return None
	return frappe._dict(id=node.id, record=record, new=False, payload={"id": node.id, **payload}, rows=rows)


def _sync(entries: list[frappe._dict], rejected: set[str]):
	"""`rejected`: the new categories the shop refused in this run; no sibling can be placed after one."""
	payloads = []
	for entry in entries:
		payload = entry.payload
		if payload.get("afterCategoryId") in rejected:
			payload = {key: value for key, value in payload.items() if key != "afterCategoryId"}
		if len(payload) > 1:
			payloads.append(payload)
	if payloads:
		client.sync([{"entity": "category", "action": "upsert", "payload": payloads}])


def _fail(entry, error: str, errors: dict):
	"""Called in the `except` block: the Error Log gets the traceback, once while the error stays."""
	record = entry.record
	if record:
		errors[record.name] = error
	if not record or error != record.sync_error:
		frappe.log_error(
			f"Shopware: transfer of category {record.name if record else entry.id} failed",
			reference_doctype="Shop Category" if record else None,
			reference_name=record.name if record else None,
		)


def _mark_sent(entry):
	record = entry.record
	if not record:
		return
	if entry.new:
		frappe.db.set_value("Shop Category", record.name, "shopware_id", entry.id, update_modified=False)
	elif "parentId" in entry.payload:
		# again: an Item transferred alone while the move was on its way is no longer marked
		_resend_items(record.name)


def _resend_items(category: str):
	"""The shop refreshes a product's category path only when the product is written."""
	categories = [category, *get_descendants_of("Shop Category", category, ignore_permissions=True)]
	items = frappe.get_all(
		"Item Shop Category",
		{"parenttype": "Item", "category": ("in", categories)},
		pluck="parent",
		distinct=True,
	)
	if items:
		frappe.db.set_value(
			"Item", {"name": ("in", items)}, "custom_shop_sync_hash", None, update_modified=False
		)


def _cell(value) -> str:
	return "" if value is None else str(value)
