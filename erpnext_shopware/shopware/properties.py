"""Pushes Item Attributes to Shopware as property groups, their values as the groups' options.

An attribute goes with all its values and their Shopware Translations, and only when its hash
changed. Nothing is deleted in the shop; display, sorting, filter and position stay the shop's.
"""

import hashlib
import json

import frappe
from frappe import _

from erpnext_shopware.shopware import client
from erpnext_shopware.shopware.translation import get_translations, shop_translations


def build_attributes(languages: dict[str, str]) -> list[frappe._dict]:
	"""Every attribute the shop gets, with its `payload` (group, options) and `hash`.

	Those with a Shopware ID and those a shop Item uses, as property or as variant; never numeric
	ones, they have no values.
	"""
	used = set()
	for table in ("custom_shop_properties", "attributes"):
		used.update(
			row.attribute
			for row in frappe.get_all(
				"Item",
				filters={"custom_is_shop_item": 1},
				fields=[f"{table}.attribute"],
				distinct=True,
			)
		)
	attributes = [
		attribute
		for attribute in frappe.get_all(
			"Item Attribute",
			filters={"numeric_values": 0},
			fields=["name", "creation", "attribute_name", "custom_shopware_id", "custom_shop_sync_hash"],
			order_by="name",
		)
		if attribute.custom_shopware_id or attribute.name in used
	]
	values = {}
	for value in frappe.get_all(
		"Item Attribute Value",
		filters={"parenttype": "Item Attribute", "parent": ("in", [a.name for a in attributes])},
		fields=["name", "parent", "attribute_value", "custom_shopware_id"],
		order_by="idx",
	):
		values.setdefault(value.parent, []).append(value)
	translations = get_translations(
		[attribute.name for attribute in attributes]
		+ [value.name for rows in values.values() for value in rows]
	)

	for attribute in attributes:
		# from keys never used again: a name can come back after a rename, a creation time cannot
		group_id = attribute.custom_shopware_id or client.shopware_id(
			"property_group", f"{attribute.name}:{attribute.creation}"
		)
		attribute.value_rows = values.get(attribute.name, [])
		for value in attribute.value_rows:
			value.id = value.custom_shopware_id or client.shopware_id("property_group_option", value.name)
		attribute.payload = {
			"group": {
				"id": group_id,
				"translations": shop_translations(
					"Item Attribute", attribute, {"name": "attribute_name"}, languages, translations
				),
			},
			"options": [
				{
					"id": value.id,
					"groupId": group_id,
					"translations": shop_translations(
						"Item Attribute Value", value, {"name": "attribute_value"}, languages, translations
					),
				}
				for value in attribute.value_rows
			],
		}
		attribute.hash = hashlib.sha256(json.dumps(attribute.payload, sort_keys=True).encode()).hexdigest()
	return attributes


def option_ids(attributes: list[frappe._dict]) -> dict[tuple[str, str], str]:
	return {
		(attribute.name, value.attribute_value): value.id
		for attribute in attributes
		for value in attribute.value_rows
	}


def push_attributes(attributes: list[frappe._dict], force: set[str] = frozenset()):
	"""Send each changed attribute in a request of its own, before the products that use it.

	Those in `force` also unchanged: their group or options may have been deleted in the shop. A
	rejected attribute stops the run, like a network error: its products would be rejected too.
	"""
	for attribute in attributes:
		if attribute.hash == attribute.custom_shop_sync_hash and attribute.name not in force:
			continue
		operations = [
			{"entity": "property_group", "action": "upsert", "payload": [attribute.payload["group"]]}
		]
		if attribute.payload["options"]:
			operations.append(
				{
					"entity": "property_group_option",
					"action": "upsert",
					"payload": attribute.payload["options"],
				}
			)
		with client.log_as("Item", "Item Attribute", attribute.name):
			try:
				client.sync(operations)
			except client.ShopwareError as e:
				frappe.throw(
					_("Item Attribute {0} could not be transferred to the shop: {1}").format(
						attribute.name, str(e)
					)
				)

		frappe.db.set_value(
			"Item Attribute",
			attribute.name,
			{"custom_shopware_id": attribute.payload["group"]["id"], "custom_shop_sync_hash": attribute.hash},
			update_modified=False,
		)
		for value in attribute.value_rows:
			if not value.custom_shopware_id:
				frappe.db.set_value(
					"Item Attribute Value", value.name, "custom_shopware_id", value.id, update_modified=False
				)
		# the shop has taken it: keep the record even if a later attribute stops the run
		frappe.db.commit()  # nosemgrep
