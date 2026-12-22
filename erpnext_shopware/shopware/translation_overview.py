"""The page Shopware Translation Overview: every translated text, one column per language."""

import operator
from functools import reduce

import frappe
from frappe import _
from frappe.query_builder.functions import Count
from pypika.terms import NullValue, ValueWrapper

from erpnext_shopware.shopware.translation import (
	get_translations,
	source_text,
	supported_languages,
	translated_fields,
)

PAGE_LENGTH = 100
# what `is_empty` calls empty: nothing but tags and white space, and no image
EMPTY_TEXT = "^(<[^>]*>|[[:space:]])*$"


def _fields() -> list[frappe._dict]:
	fields = translated_fields()
	for field in fields:
		df = frappe.get_meta(field.reference_doctype).get_field(field.fieldname)
		field.update(label=_(df.label), fieldtype=df.fieldtype)
	return fields


def _select(field: frappe._dict, position: int):
	"""The texts of one field, as a part of the union in `get_texts`."""
	table = frappe.qb.DocType(field.reference_doctype)
	query = frappe.qb.from_(table)
	# of the records the user may read, as a list view shows them
	permitted = frappe.qb.get_query(
		field.doctype,
		fields=["name"],
		filters={"custom_is_shop_item": 1} if field.doctype == "Item" else {},
		ignore_permissions=False,
	)
	if field.table:
		document, title, idx = table.parent, NullValue(), table.idx
		query = query.where((table.parenttype == field.doctype) & (table.parentfield == field.table))
	else:
		title_field = frappe.get_meta(field.doctype).title_field
		document, title, idx = table.name, table[title_field] if title_field else NullValue(), ValueWrapper(0)
	return query.where(document.isin(permitted)).select(
		ValueWrapper(field.doctype).as_("doctype"),
		document.as_("document"),
		title.as_("title"),
		ValueWrapper(field.reference_doctype).as_("reference_doctype"),
		table.name.as_("reference_name"),
		ValueWrapper(field.fieldname).as_("fieldname"),
		table[field.fieldname].as_("text"),
		ValueWrapper(position).as_("position"),
		idx.as_("idx"),
	)


@frappe.whitelist()
def get_texts(
	doctype: str | None = None,
	fieldname: str | None = None,
	search: str | None = None,
	missing: str | None = None,
	start: int = 0,
) -> dict:
	"""A page of non-empty texts with their translations by language.

	`search` looks in the document's name and title; `missing` is a language, or "any" for a text
	that lacks a translation in at least one language.
	"""
	frappe.has_permission("Shopware Translation", "read", throw=True)
	languages = list(supported_languages().values())
	fields = [field for field in _fields() if frappe.has_permission(field.doctype, "read")]
	selected = [
		(field, position)
		for position, field in enumerate(fields)
		if (not doctype or field.doctype == doctype) and (not fieldname or field.fieldname == fieldname)
	]
	result = {
		"languages": languages,
		"fields": [{key: field[key] for key in ("doctype", "fieldname", "label")} for field in fields],
		"rows": [],
		"has_more": False,
	}
	if not selected or (missing and not languages):
		return result

	texts = reduce(operator.add, (_select(field, position) for field, position in selected)).as_("texts")
	query = (
		frappe.qb.from_(texts)
		.select(texts.star)
		.where(texts.text.like("%<img%") | texts.text.regexp(EMPTY_TEXT).negate())
		.orderby(texts.doctype, texts.document, texts.position, texts.idx)
		.limit(PAGE_LENGTH + 1)
		.offset(start)
	)
	if search:
		query = query.where(texts.document.like(f"%{search}%") | texts.title.like(f"%{search}%"))
	if missing:
		wanted = languages if missing == "any" else [missing]
		translation = frappe.qb.DocType("Shopware Translation")
		translated = (
			frappe.qb.from_(translation)
			.select(Count("*"))
			.where(translation.reference_name == texts.reference_name)
			.where(translation.reference_doctype == texts.reference_doctype)
			.where(translation.fieldname == texts.fieldname)
			.where(translation.language.isin(wanted))
		)
		query = query.where(translated < len(wanted))
	rows = query.run(as_dict=True)
	result["has_more"] = len(rows) > PAGE_LENGTH
	rows = rows[:PAGE_LENGTH]

	translations = get_translations([row.reference_name for row in rows])
	for row in rows:
		field = fields[row.pop("position")]
		key = (row.reference_doctype, row.reference_name, row.fieldname)
		idx = row.pop("idx")
		row.update(
			# a row of a child table by its number: two rows can hold the same text
			label=_("Row {0}: {1}").format(idx, field.label) if idx else field.label,
			fieldtype=field.fieldtype,
			source_text=source_text(row.reference_doctype, row.fieldname, row.pop("text")),
			translations={
				language: source_text(
					row.reference_doctype, row.fieldname, translations.get((*key, language))
				)
				for language in languages
			},
		)
	result["rows"] = rows
	return result
