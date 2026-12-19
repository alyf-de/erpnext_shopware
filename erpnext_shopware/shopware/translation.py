"""Texts of ERPNext records in the shop's other languages, one Shopware Translation each.

The record's own text is in the default language of the Supported Languages in Shopware
Settings; the other languages there can have a translation. A translation refers to the record
that holds the text, a child row included, so it survives a rename of the text.
"""

import html
import re
import textwrap

import frappe
from frappe import _
from frappe.utils import strip_html

from erpnext_shopware.shopware import client

# DocType: its translated fields, and per child table the translated fields of the rows
TRANSLATED = {
	"Item": (
		(
			"item_name",
			"description",
			"custom_shop_meta_title",
			"custom_shop_meta_description",
			"custom_shop_keywords",
		),
		{"custom_shop_images": ("alt", "title")},
	),
	"Shop Category": (("category_name", "description", "meta_title", "meta_description", "keywords"), {}),
	"Item Attribute": (("attribute_name",), {"item_attribute_values": ("attribute_value",)}),
	"Shopware Cross-Selling Group": (("group_name",), {}),
}
EXCERPT_LENGTH = 140
# an empty element shows nothing
EMPTY_DIV = re.compile(r"<div[^>]*>\s*</div>")
WHITESPACE = re.compile(r"\s+")
LINE_BREAK = re.compile(r" ?<br\s*/?> ?")
EDGE_LINE_BREAKS = re.compile(r"^(<br>)+|(<br>)+$")


def supported_languages() -> dict[str, str]:
	"""Shop locale: Language, of the languages a text can be translated into."""
	settings = frappe.get_cached_doc("Shopware Settings")
	return {row.locale: row.language for row in settings.languages if not row.is_default}


def default_locale() -> str:
	"""Shop locale of the language the records' own texts are in."""
	settings = frappe.get_cached_doc("Shopware Settings")
	locales = [row.locale for row in settings.languages if row.is_default]
	if not locales:
		frappe.throw(_("Supported Languages in Shopware Settings has no default language."))
	return locales[0]


def language_ids() -> dict[str, str]:
	"""Shop language ID by locale of the Supported Languages, the default one first."""
	return {locale: client.language_id(locale) for locale in (default_locale(), *supported_languages())}


def shop_translations(
	doctype: str, record: dict, fields: dict[str, str], languages: dict[str, str], translations: dict
) -> dict[str, dict]:
	"""The `translations` of a record for the shop, by language ID.

	`fields`: shop field to fieldname. The default language gets the record's own text, another one
	its translation or null, so the shop shows the default language.
	"""
	result = {
		languages[default_locale()]: {
			key: None if is_empty(record[fieldname]) else record[fieldname]
			for key, fieldname in fields.items()
		}
	}
	for locale, language in supported_languages().items():
		result[languages[locale]] = {
			key: translations.get((doctype, record["name"], fieldname, language))
			for key, fieldname in fields.items()
		}
	return result


def is_empty(text: str | None) -> bool:
	"""Shows nothing: no text and no image, like Frappe's check of a mandatory Text Editor."""
	text = text or ""
	return not strip_html(text).strip() and "<img" not in text


def comparable_text(value: str | None) -> str | None:
	"""The text as a browser shows it: entities resolved, whitespace collapsed, line breaks at the edges dropped.

	Empty and missing are the same.
	"""
	if is_empty(value):
		return None
	value = WHITESPACE.sub(" ", html.unescape(EMPTY_DIV.sub("", value or ""))).strip()
	return EDGE_LINE_BREAKS.sub("", LINE_BREAK.sub("<br>", value)) or None


def source_text(doctype: str, fieldname: str, text: str | None) -> str | None:
	"""The source text a translation shows: of a Text Editor a plain, shortened excerpt."""
	if frappe.get_meta(doctype).get_field(fieldname).fieldtype != "Text Editor":
		return text
	plain = html.unescape(strip_html(text or ""))
	return textwrap.shorten(" ".join(plain.split()), EXCERPT_LENGTH, placeholder=" …")


def translated_fields() -> list[frappe._dict]:
	"""Each field that can have a Shopware Translation, in the order of `TRANSLATED`.

	`doctype` is the record's, `reference_doctype` that of the text: of a child `table` its rows'.
	"""
	fields = []
	for doctype, (fieldnames, tables) in TRANSLATED.items():
		meta = frappe.get_meta(doctype)
		fields += [
			frappe._dict(doctype=doctype, reference_doctype=doctype, fieldname=fieldname, table=None)
			for fieldname in fieldnames
		]
		fields += [
			frappe._dict(
				doctype=doctype,
				reference_doctype=meta.get_field(table).options,
				fieldname=fieldname,
				table=table,
			)
			for table, table_fieldnames in tables.items()
			for fieldname in table_fieldnames
		]
	return fields


def _get_doc(doctype: str, name: str, permission: str):
	if doctype not in TRANSLATED:
		frappe.throw(_("{0} has no Shopware Translations.").format(doctype))
	doc = frappe.get_doc(doctype, name)
	doc.check_permission(permission)
	return doc


def texts(doc) -> list[frappe._dict]:
	fieldnames, tables = TRANSLATED[doc.doctype]
	result = [_text(doc, fieldname) for fieldname in fieldnames]
	for table, row_fieldnames in tables.items():
		result += [_text(row, fieldname) for row in doc.get(table) for fieldname in row_fieldnames]
	return result


def _text(doc, fieldname: str) -> frappe._dict:
	return frappe._dict(
		reference_doctype=doc.doctype,
		reference_name=doc.name,
		fieldname=fieldname,
		source_text=source_text(doc.doctype, fieldname, doc.get(fieldname)),
	)


def get_translations(reference_names: list[str]) -> dict[tuple[str, str, str, str], str]:
	"""By (reference DocType, reference name, fieldname, language), for many records in one query."""
	if not reference_names:
		return {}
	return {
		(row.reference_doctype, row.reference_name, row.fieldname, row.language): row.translation
		for row in frappe.get_all(
			"Shopware Translation",
			filters={"reference_name": ("in", reference_names)},
			fields=["reference_doctype", "reference_name", "fieldname", "language", "translation"],
		)
	}


@frappe.whitelist()
def get_rows(doctype: str, name: str) -> list[dict]:
	records = texts(_get_doc(doctype, name, "read"))
	translations = get_translations([text.reference_name for text in records])
	return [
		{
			**text,
			"language": language,
			"translation": translations.get(
				(text.reference_doctype, text.reference_name, text.fieldname, language)
			),
		}
		for text in records
		for language in supported_languages().values()
	]


@frappe.whitelist(methods=["POST"])
def save_rows(doctype: str, name: str, rows: str | list):
	"""Create or change the translations of the rows; an emptied one is deleted."""
	doc = _get_doc(doctype, name, "write")
	own = {(text.reference_doctype, text.reference_name, text.fieldname) for text in texts(doc)}
	for row in frappe.parse_json(rows):
		key = {
			field: row[field] for field in ("reference_doctype", "reference_name", "fieldname", "language")
		}
		if (row["reference_doctype"], row["reference_name"], row["fieldname"]) not in own or row[
			"language"
		] not in supported_languages().values():
			frappe.throw(_("Not a text of {0} {1}.").format(doctype, name))

		translation = (row.get("translation") or "").strip()
		existing = frappe.db.get_value("Shopware Translation", key, ["name", "translation"], as_dict=True)
		if existing and is_empty(translation):
			frappe.delete_doc("Shopware Translation", existing.name)
		elif existing and existing.translation != translation:
			record = frappe.get_doc("Shopware Translation", existing.name)
			record.translation = translation
			record.save()
		elif not existing and not is_empty(translation):
			frappe.get_doc({"doctype": "Shopware Translation", **key, "translation": translation}).insert()


def delete_translations(doc, method=None):
	_delete(texts(doc))


def delete_translations_before_merge(doc, method, old, new, merge=False):
	"""Before a merge: the record that stays keeps its own translations, these would double them."""
	if merge and frappe.db.exists(doc.doctype, new):
		delete_translations(doc)


def update_translations(doc, method=None):
	"""On update: a removed row takes its translations along, a changed text shows in theirs."""
	before = doc.get_doc_before_save()
	if not before:
		return
	current, previous = texts(doc), texts(before)
	names = {text.reference_name for text in current}
	_delete([text for text in previous if text.reference_name not in names])
	source_before = {
		(text.reference_doctype, text.reference_name, text.fieldname): text.source_text for text in previous
	}
	for text in current:
		key = (text.reference_doctype, text.reference_name, text.fieldname)
		if source_before.get(key, text.source_text) != text.source_text:
			record = {"reference_doctype": key[0], "reference_name": key[1], "fieldname": key[2]}
			frappe.db.set_value(
				"Shopware Translation", record, "source_text", text.source_text, update_modified=False
			)


def _delete(records: list[frappe._dict]):
	by_doctype = {}
	for text in records:
		by_doctype.setdefault(text.reference_doctype, []).append(text.reference_name)
	for doctype, names in by_doctype.items():
		frappe.db.delete(
			"Shopware Translation", {"reference_doctype": doctype, "reference_name": ("in", names)}
		)
