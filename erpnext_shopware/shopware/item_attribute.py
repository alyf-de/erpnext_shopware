"""Keeps the shop properties of the Items in step with the values of their Item Attribute."""

import frappe
from erpnext.controllers.item_variant import get_attribute_value_renames
from frappe import _
from frappe.query_builder import Case


def validate_values_in_use(doc, method=None):
	"""A value an Item carries in its shop properties cannot be removed; a renamed one is not removed.

	A row counts by its name: one removed while another is renamed to its text is still removed.
	"""
	before = doc.get_doc_before_save()
	if not before:
		return

	rows = {row.name for row in doc.item_attribute_values}
	removed = [row.attribute_value for row in before.item_attribute_values if row.name not in rows]
	if not removed:
		return

	used = frappe.get_all(
		"Item Shop Property",
		{"parenttype": "Item", "attribute": doc.name, "attribute_value": ("in", removed)},
		["parent", "attribute_value"],
		limit=1,
	)
	if used:
		frappe.throw(
			_("Value {0} cannot be removed: Item {1} carries it in its shop properties.").format(
				frappe.bold(used[0].attribute_value), frappe.bold(used[0].parent)
			)
		)


def carry_renamed_values(doc, method=None):
	"""A renamed value follows into the shop properties, as ERPNext's `update_variant_attribute_values` does for variants."""
	renames = get_attribute_value_renames(doc)
	if not renames:
		return

	table = frappe.qb.DocType("Item Shop Property")
	# one statement, so that values swapped in one save do not overwrite each other
	new_value = Case()
	for old, new in renames.items():
		new_value = new_value.when(table.attribute_value == old, new)
	(
		frappe.qb.update(table)
		.set(table.attribute_value, new_value.else_(table.attribute_value))
		.where(table.parenttype == "Item")
		.where(table.attribute == doc.name)
		.where(table.attribute_value.isin(list(renames)))
	).run()
