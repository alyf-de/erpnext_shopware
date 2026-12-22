# Copyright (c) 2026, ALYF GmbH and contributors
# For license information, please see license.txt

import re

import frappe
import requests
from frappe import _
from frappe.model.delete_doc import check_if_doc_is_dynamically_linked, check_if_doc_is_linked
from frappe.utils.nestedset import NestedSet

from erpnext_shopware.shopware import client
from erpnext_shopware.shopware.category import deactivate, note_address_change, read_shop
from erpnext_shopware.shopware.link import import_category_texts
from erpnext_shopware.shopware.translation import language_ids

SHOPWARE_ID = re.compile(r"[0-9a-f]{32}")


class ShopCategory(NestedSet):
	def validate(self):
		self.keep_what_the_transfer_stored()
		self.validate_shopware_id()
		self.validate_sibling_names()

	def keep_what_the_transfer_stored(self):
		"""A form opened before a transfer does not know what the transfer stored since."""
		before = self.get_doc_before_save()
		if not before:
			return
		self.shopware_id = self.shopware_id or before.shopware_id
		self.description_hash = before.description_hash
		self.sync_error = before.sync_error

	def validate_shopware_id(self):
		before = self.get_doc_before_save()
		if before and before.shopware_id and before.shopware_id != self.shopware_id:
			frappe.throw(_("The Shopware Category ID cannot be changed once it is set."))
		if not self.shopware_id:
			return
		if not SHOPWARE_ID.fullmatch(self.shopware_id):
			frappe.throw(_("A Shopware Category ID has 32 characters, each 0-9 or a-f."))
		other = frappe.db.exists(
			"Shop Category", {"shopware_id": self.shopware_id, "name": ("!=", self.name)}
		)
		if other:
			frappe.throw(_("Shop Category {0} already has this Shopware Category ID.").format(other))

	def validate_sibling_names(self):
		siblings = frappe.get_all(
			"Shop Category",
			{
				"parent_shop_category": self.parent_shop_category or ("is", "not set"),
				"name": ("!=", self.name),
			},
			["name", "category_name"],
		)
		own = self.category_name.strip().casefold()
		for sibling in siblings:
			if sibling.category_name.strip().casefold() == own:
				frappe.throw(
					_("Shop Category {0} has the same name and the same parent category.").format(
						sibling.name
					)
				)

	def on_update(self):
		super().on_update()
		if not self.shopware_id or not _maintains_tree():
			return
		before = self.get_doc_before_save()
		if not (before and before.shopware_id):
			self.take_over()
		elif self.has_value_changed("category_name") or self.has_value_changed("parent_shop_category"):
			note_address_change()

	def take_over(self):
		"""The ID was entered by hand: the shop's texts come over where the record has none."""
		try:
			languages = language_ids()
			shop = read_shop([self.shopware_id])
		except (client.ShopwareError, requests.RequestException) as e:
			frappe.throw(_("The category could not be read from the shop: {0}").format(str(e)))
		if not shop:
			frappe.throw(_("The shop has no category with this Shopware Category ID."))
		import_category_texts(self, shop[self.shopware_id], languages)
		self.reload()

	def on_trash(self):
		if self.shopware_id and not self.flags.keep_in_shop and _maintains_tree():
			self.deactivate_in_shop()
		super().on_trash()

	def deactivate_in_shop(self):
		# the shop is changed at once: first what would still stop the delete
		self.validate_if_child_exists()
		if not self.flags.force_delete:
			check_if_doc_is_linked(self)
			check_if_doc_is_dynamically_linked(self)
		try:
			# no reference: the record it would point to is about to be gone
			with client.log_as("Item"):
				deactivate(self.shopware_id)
		except frappe.ValidationError as e:
			# the connection is off or set up for another site; its message is in the one below
			frappe.clear_last_message()
			self.cannot_deactivate(str(e))
		except (client.ShopwareError, requests.RequestException) as e:
			self.cannot_deactivate(str(e))

	def cannot_deactivate(self, reason: str):
		frappe.msgprint(
			_(
				"The category could not be switched off in the shop: {0}<br><br>Delete Anyway deletes it in ERPNext only. The category then stays in the shop as it is."
			).format(frappe.utils.escape_html(reason)),
			title=_("Shop not reached"),
			raise_exception=frappe.ValidationError,
			primary_action={
				"label": _("Delete Anyway"),
				"server_action": "erpnext_shopware.shopware.doctype.shop_category.shop_category.delete_without_shop",
				"args": {"name": self.name},
				"hide_on_success": True,
			},
		)


def _maintains_tree() -> bool:
	return bool(frappe.db.get_single_value("Shopware Settings", "maintain_category_tree"))


@frappe.whitelist(methods=["POST"])
def delete_without_shop(name: str):
	frappe.delete_doc("Shop Category", name, flags={"keep_in_shop": True})


@frappe.whitelist(methods=["POST"])
def add_items(category: str, items: str | list):
	"""Add the Shop Category to each Item; one the user may not edit is skipped and named."""
	_change_items(category, frappe.parse_json(items), add=True)


@frappe.whitelist(methods=["POST"])
def remove_items(category: str, items: str | list):
	"""Remove the Shop Category from each Item; one the user may not edit is skipped and named."""
	_change_items(category, frappe.parse_json(items), add=False)


def _change_items(category: str, items: list[str], add: bool):
	frappe.has_permission("Shop Category", "read", category, throw=True)
	skipped = []
	for name in items:
		if not frappe.has_permission("Item", "write", doc=name):
			skipped.append(name)
			continue
		item = frappe.get_doc("Item", name)
		rows = [row for row in item.custom_shop_categories if row.category == category]
		if add == bool(rows):
			continue
		if add:
			item.append("custom_shop_categories", {"category": category})
		for row in rows:
			item.remove(row)
		try:
			item.save()
		except frappe.ValidationError:
			frappe.msgprint(_("Item {0} could not be saved. No Item was changed.").format(name))
			raise
	if skipped:
		frappe.msgprint(
			_("Not changed, you may not edit these Items: {0}").format(", ".join(skipped)),
			indicator="orange",
		)
