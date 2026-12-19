"""Checks an Item's shop images, product number, properties and cross-selling; mirrors mutual cross-selling."""

import frappe
from frappe import _


def validate_shop_images(doc, method=None):
	"""Refuse a private file its user may not read; drop a repeated image, with a note."""
	rows = doc.get("custom_shop_images")
	before = doc.get_doc_before_save()
	known = {row.image for row in before.get("custom_shop_images")} if before else set()
	for row in rows:
		if row.image not in known:
			# the shop shows the file to everyone
			frappe.get_doc(doctype="File", file_url=row.image).validate_private_file_access()

	kept, seen = [], set()
	for row in rows:
		if row.image not in seen:
			seen.add(row.image)
			kept.append(row)
	if len(kept) == len(rows):
		return

	for idx, row in enumerate(kept, start=1):
		row.idx = idx
	doc.set("custom_shop_images", kept)
	frappe.msgprint(_("Shop Images: repeated images were removed."), alert=True)


def validate_shop_item(doc, method=None):
	"""Without the checkbox the shop tab is hidden, and with it the switch that deactivates the Item."""
	if doc.custom_shop_active and not doc.custom_is_shop_item:
		frappe.throw(
			_("{0} requires {1}.").format(
				frappe.bold(_("Active in the Shop")), frappe.bold(_("Is Shopware Item"))
			)
		)


def set_shop_product_number(doc, method=None):
	"""Before save, after every app's validate: an empty product number becomes the Item Code, once.

	A rename later keeps the number.
	"""
	if not doc.custom_is_shop_item:
		return
	if not doc.custom_shop_product_number:
		doc.custom_shop_product_number = doc.item_code
	number = doc.custom_shop_product_number
	other = frappe.db.get_value(
		"Item",
		{"custom_is_shop_item": 1, "name": ("!=", doc.name), "custom_shop_product_number": number},
	)
	if other:
		frappe.throw(_("Item {0} already has the product number {1} in the shop.").format(other, number))


def validate_shop_properties(doc, method=None):
	"""Each row a value of its Item Attribute, none twice. A numeric attribute has no values in ERPNext."""
	rows = doc.get("custom_shop_properties")
	if not rows:
		return

	values = set(
		frappe.get_all(
			"Item Attribute Value",
			{"parenttype": "Item Attribute", "parent": ("in", {row.attribute for row in rows})},
			["parent", "attribute_value"],
			as_list=True,
		)
	)
	seen = set()
	for row in rows:
		key = (row.attribute, row.attribute_value)
		if key not in values:
			frappe.throw(
				_("Shop Properties, row {0}: {1} is not a value of Item Attribute {2}.").format(
					row.idx, frappe.bold(row.attribute_value), frappe.bold(row.attribute)
				)
			)
		if key in seen:
			frappe.throw(
				_("Shop Properties, row {0}: {1} {2} is there twice.").format(
					row.idx, row.attribute, frappe.bold(row.attribute_value)
				)
			)
		seen.add(key)


def validate_shop_cross_selling(doc, method=None):
	"""Drop a row listing the Item itself and a repeated (group, Item) row, with a note.

	A merge of Items or groups rewrites the links in the database and can leave such rows behind;
	the next save must not fail on them.
	"""
	rows = doc.get("custom_shop_cross_selling")
	kept, seen = [], set()
	for row in rows:
		key = (row.cross_selling_group, row.item)
		if row.item != doc.name and key not in seen:
			seen.add(key)
			kept.append(row)
	if len(kept) == len(rows):
		return

	for idx, row in enumerate(kept, start=1):
		row.idx = idx
	doc.set("custom_shop_cross_selling", kept)
	frappe.msgprint(
		_("Shop Cross-Selling: duplicate rows and rows listing the Item itself were removed."), alert=True
	)


def mirror_shop_cross_selling(doc, method=None):
	"""In a mutual group, an Item added here lists this Item too, and one removed here no longer does."""
	before = doc.get_doc_before_save()
	old = (
		{(row.cross_selling_group, row.item) for row in before.custom_shop_cross_selling} if before else set()
	)
	new = {(row.cross_selling_group, row.item) for row in doc.custom_shop_cross_selling}
	# a row listing the Item itself has just been dropped, the Item is not to be saved again
	changed = {(group, item) for group, item in old ^ new if item != doc.name}
	if not changed:
		return

	mutual = set(
		frappe.get_all(
			"Shopware Cross-Selling Group",
			{"name": ("in", list({group for group, _item in changed})), "mutual": 1},
			pluck="name",
		)
	)
	for group, item in sorted(changed):
		if group not in mutual:
			continue
		other = frappe.get_doc("Item", item)
		# a template's save re-saves its variants, the one being saved here among them
		other.flags.dont_update_variants = True
		mirrored = next(
			(
				row
				for row in other.custom_shop_cross_selling
				if (row.cross_selling_group, row.item) == (group, doc.name)
			),
			None,
		)
		if (group, item) in new and not mirrored:
			other.append("custom_shop_cross_selling", {"cross_selling_group": group, "item": doc.name})
			other.save()
		elif (group, item) in old and mirrored:
			other.remove(mirrored)
			other.save()
