# Copyright (c) 2026, ALYF GmbH and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model import table_fields
from frappe.model.document import Document

from erpnext_shopware.shopware.sales_order import LINKED_STATUSES, MAPPING_FIELDS, matching_address


class ShopwareOrder(Document):
	def onload(self):
		# for the reject dialog: the form's users cannot read the settings
		self.set_onload(
			"push_order_status", frappe.db.get_single_value("Shopware Settings", "push_order_status")
		)

	def validate(self):
		# the app's own saves pass `ignore_permissions`; Frappe does not enforce `read_only` on the server
		if not (self.is_new() or self.flags.ignore_permissions):
			self.allow_only_mapping_changes()
		if self.has_value_changed("customer"):
			for prefix in ("billing", "shipping"):
				# an address picked in the same save stays
				if self.is_new() or not self.has_value_changed(f"{prefix}_address"):
					self.set(f"{prefix}_address", matching_address(self, prefix))

	def allow_only_mapping_changes(self):
		before = self.get_doc_before_save()
		locked = before.status in LINKED_STATUSES
		changed = [
			_(df.label)
			for df in self.meta.fields
			if df.fieldtype not in table_fields
			and (locked or df.fieldname not in MAPPING_FIELDS)
			and self.has_value_changed(df.fieldname)
		]
		old_rows = {row.name: row for row in before.items}
		if [row.name for row in self.items] != list(old_rows):
			changed.append(_("Items"))
		else:
			changed += [
				_("Row {0}: {1}").format(row.idx, _(df.label))
				for row in self.items
				for df in row.meta.fields
				if (locked or df.fieldname != "item_code")
				and (row.get(df.fieldname) or None) != (old_rows[row.name].get(df.fieldname) or None)
			]

		if changed:
			message = (
				_("Nothing can be changed once a Sales Order exists.")
				if locked
				else _("Only Customer, Billing Address, Shipping Address and the Items can be changed.")
			)
			frappe.throw(f"{message}<br>{', '.join(changed)}")
