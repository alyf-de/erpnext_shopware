# Copyright (c) 2026, ALYF GmbH and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from erpnext_shopware.shopware.category import note_address_change
from erpnext_shopware.shopware.translation import source_text, supported_languages, translated_fields


class ShopwareTranslation(Document):
	def validate(self):
		# before reading the text: the reference could be any record a user can name
		translated = {(field.reference_doctype, field.fieldname) for field in translated_fields()}
		if (self.reference_doctype, self.fieldname) not in translated or self.language not in (
			supported_languages().values()
		):
			frappe.throw(
				_("{0} {1} in language {2} cannot be translated for the shop.").format(
					self.reference_doctype, self.fieldname, self.language
				)
			)
		self.source_text = source_text(
			self.reference_doctype,
			self.fieldname,
			frappe.db.get_value(self.reference_doctype, self.reference_name, self.fieldname),
		)
		duplicate = frappe.db.exists(
			"Shopware Translation",
			{
				"reference_doctype": self.reference_doctype,
				"reference_name": self.reference_name,
				"fieldname": self.fieldname,
				"language": self.language,
				"name": ("!=", self.name),
			},
		)
		if duplicate:
			frappe.throw(
				_("{0} already has a translation into {1}: {2}.").format(
					frappe.bold(self.source_text), self.language, duplicate
				),
				frappe.DuplicateEntryError,
			)

	def on_update(self):
		if self.has_value_changed("translation"):
			self.note_address_change()

	def on_trash(self):
		self.note_address_change()

	def note_address_change(self):
		"""A category's name in any language is part of its address in the shop."""
		if (
			not self.flags.from_shop
			and self.reference_doctype == "Shop Category"
			and self.fieldname == "category_name"
			and frappe.db.get_value("Shop Category", self.reference_name, "shopware_id")
			and frappe.db.get_single_value("Shopware Settings", "maintain_category_tree")
		):
			note_address_change()
