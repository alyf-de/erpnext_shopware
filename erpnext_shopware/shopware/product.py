"""Pushes shop Items to their Shopware products, and compares both without writing (dry run).

Every payload is built in bulk, hashed, and sent only when the hash changed since the last
successful transfer. Nothing in the shop is deleted except the relations listed in `_operations`.
"""

import hashlib
import json
from collections import Counter

import frappe
from frappe import _
from frappe.utils import flt, getdate, now_datetime

from erpnext_shopware.shopware import category, client, media, properties
from erpnext_shopware.shopware.link import attach_result
from erpnext_shopware.shopware.translation import (
	comparable_text,
	default_locale,
	get_translations,
	language_ids,
	shop_translations,
)

CHUNK_SIZE = 25
PUSH_JOB_ID = "shopware_push_products"
# listed, found by search and reachable by link
VISIBLE_EVERYWHERE = 30
TEXT_FIELDS = {
	"name": "item_name",
	"description": "description",
	"metaTitle": "custom_shop_meta_title",
	"metaDescription": "custom_shop_meta_description",
}
SCALAR_FIELDS = (
	"productNumber",
	"active",
	"taxId",
	"deliveryTimeId",
	"restockTime",
	"isCloseout",
	"maxPurchase",
)


def scheduled_push():
	"""On the long queue: the first push sends every Item."""
	if _push_is_on():
		frappe.enqueue(
			"erpnext_shopware.shopware.product.queued_push",
			queue="long",
			job_id=PUSH_JOB_ID,
			deduplicate=True,
		)


def queued_push():
	"""Asks again: the switch may have been turned off while the job waited."""
	if _push_is_on():
		push()


def _push_is_on() -> bool:
	settings = frappe.get_single("Shopware Settings")
	return bool(settings.enabled and settings.push_products and settings.site_name == frappe.local.site)


@frappe.whitelist(methods=["POST"])
def transfer_item(item: str):
	"""The Item button: send this Item now, changed or not; a variant with its template."""
	frappe.has_permission("Item", "write", item, throw=True)
	# the template's choices have to offer the variant, or stop offering it
	template = frappe.db.get_value("Item", item, "variant_of")
	push([item, template] if template else [item], force=True)
	errors = [frappe.db.get_value("Item", item, "custom_shop_sync_error")]
	if template:
		template_error = frappe.db.get_value("Item", template, "custom_shop_sync_error")
		errors.append(template_error and f"{template}: {template_error}")
	errors = [error for error in errors if error]
	if errors:
		frappe.msgprint("<br>".join(errors), title=_("Transfer to the shop failed"), indicator="red")
	else:
		frappe.msgprint(_("Transferred to the shop."), indicator="green", alert=True)


@frappe.whitelist()
def log_id(item: str) -> str:
	"""The product ID in an Item's log rows; before the first accepted transfer none is stored."""
	frappe.has_permission("Item", "read", item, throw=True)
	return frappe.db.get_value("Item", item, "custom_shopware_id") or client.shopware_id("item", item)


@client.log_as("Item")
def push(item_names: list[str] | None = None, force: bool = False):
	"""Send every Item whose payload changed since its last transfer.

	The changed Item Attributes go first. A rejected request is retried Item by Item, so one bad
	Item cannot hold back the others. A network error or a rejected attribute aborts the run; the
	next one retries. A run of all Items first brings the category tree in line, if ERPNext maintains it.
	"""
	languages = language_ids()
	if item_names is None and frappe.db.get_single_value("Shopware Settings", "maintain_category_tree"):
		category.push(languages)
	attributes = properties.build_attributes(languages)
	forced = set()
	if force:
		for doctype in ("Item Shop Property", "Item Variant Attribute"):
			forced.update(
				frappe.get_all(
					doctype, {"parenttype": "Item", "parent": ("in", item_names)}, pluck="attribute"
				)
			)
	properties.push_attributes(attributes, forced)
	items = build_payloads(item_names, languages, attributes)
	for item in items:
		if item.payload:
			item.hash = hashlib.sha256(json.dumps(item.payload, sort_keys=True).encode()).hexdigest()
	pending = [
		item
		for item in items
		if item.payload and (force or item.custom_shop_sync_error or item.hash != item.custom_shop_sync_hash)
	]
	_check_numbers(pending)
	products = _read_products([item.payload["id"] for item in pending if item.payload])
	_check_products(pending, products)
	_check_templates(pending)
	_record_errors(items)

	pending = [item for item in pending if item.payload]
	for item in pending:
		item.operations = _operations(item, products.get(item.payload["id"]))
	shop_media = media.read_shop_media(pending)
	for item in pending:
		try:
			media.upload(item, shop_media)
		except (client.ShopwareError, FileNotFoundError) as e:
			_fail(item, str(e))
			item.payload = None
	pending = [item for item in pending if item.payload]

	# a variant's parent product has to exist before it
	_send([item for item in pending if not item.variant_of])
	variants = [item for item in pending if item.variant_of]
	# again: a new template the shop has just rejected is still not there
	_check_templates(variants)
	_record_errors(variants)
	_send([item for item in variants if item.payload])


def _record_errors(items: list[frappe._dict]):
	for item in items:
		if item.error and item.error != item.custom_shop_sync_error:
			frappe.db.set_value(
				"Item", item.name, "custom_shop_sync_error", item.error, update_modified=False
			)


def _send(items: list[frappe._dict]):
	for start in range(0, len(items), CHUNK_SIZE):
		chunk = items[start : start + CHUNK_SIZE]
		try:
			_sync(chunk)
		except client.ShopwareError:
			for item in chunk:
				_send_alone(item)
		else:
			for item in chunk:
				_mark_sent(item)
		# the shop has taken the chunk: keep its record even if the job dies later
		frappe.db.commit()  # nosemgrep


def build_payloads(
	item_names: list[str] | None = None,
	languages: dict[str, str] | None = None,
	attributes: list[frappe._dict] | None = None,
) -> list[frappe._dict]:
	"""Every Item that is or was in the shop, with the `payload` to send or the `error` that keeps it out."""
	items = frappe.get_all(
		"Item",
		filters={"name": ("in", item_names)} if item_names else {},
		or_filters={"custom_is_shop_item": 1, "custom_shopware_id": ("is", "set")},
		fields=[
			"name",
			"item_code",
			"custom_shop_product_number",
			"item_group",
			"disabled",
			"has_variants",
			"variant_of",
			"custom_is_shop_item",
			"custom_shop_active",
			"custom_shopware_id",
			"custom_shop_sync_hash",
			"custom_shop_sync_error",
			"custom_shop_delivery_time",
			"custom_shop_restock_days",
			"custom_shop_closeout",
			"custom_shop_max_purchase",
			*TEXT_FIELDS.values(),
		],
		order_by="name",
	)
	if not items:
		return []

	if languages is None:
		languages = language_ids()
	if attributes is None:
		attributes = properties.build_attributes(languages)
	context = _context(languages, attributes, [item.name for item in items])
	for item in items:
		item.payload, item.error = _payload(item, context)
	_run_payload_hooks(items, context)
	return items


def _run_payload_hooks(items: list[frappe._dict], context: frappe._dict):
	"""Call each function of the `shopware_product_payloads` hook in any app's hooks.py.

	Once per run: for the transfer before the payloads are hashed, and for the comparison. By keyword
	`items`, the Items sent in full (no error, not only switched off), and `context`, what `_context`
	read for all of them. A function changes `item.payload` in place. To keep an Item out, it sets
	`item.error`, which shows on the Item, and `item.payload` to None. An exception is not caught:
	it aborts the run.

	A product's custom fields are translated in the shop: a function adds its keys under
	`item.payload["translations"][language_id]["customFields"]`. The shop writes custom fields key
	by key, so one nobody sends keeps its value. The comparison does not list what a function adds.
	"""
	for method in frappe.get_hooks("shopware_product_payloads"):
		full = [item for item in items if item.payload and not _deactivation_only(item.payload)]
		frappe.get_attr(method)(items=full, context=context)


def _context(languages: dict[str, str], attributes: list[frappe._dict], items: list[str]) -> frappe._dict:
	"""What the payloads need from ERPNext and the shop, read once for all Items."""
	settings = client.get_settings()
	price_list = settings.price_list
	currency = frappe.db.get_value("Price List", price_list, "currency")
	today = getdate()
	prices = shop_prices(price_list)

	tax_rates = {row.item_tax_template: row.tax_rate for row in settings.taxes if row.item_tax_template}
	tax_templates = {}
	for row in frappe.get_all(
		"Item Tax",
		{"item_tax_template": ("in", list(tax_rates))},
		["parenttype", "parent", "item_tax_template", "valid_from"],
		# the latest row already in force wins, undated rows come last
		order_by="valid_from desc, idx",
	):
		if not row.valid_from or row.valid_from <= today:
			tax_templates.setdefault((row.parenttype, row.parent), row.item_tax_template)
	group_parents = dict(frappe.get_all("Item Group", fields=["name", "parent_item_group"], as_list=True))

	categories = {}
	for row in frappe.get_all(
		"Item Shop Category", {"parenttype": "Item"}, ["parent", "category"], order_by="idx"
	):
		categories.setdefault(row.parent, []).append(row.category)

	item_properties = {}
	for row in frappe.get_all(
		"Item Shop Property", {"parenttype": "Item"}, ["parent", "attribute", "attribute_value"]
	):
		item_properties.setdefault(row.parent, []).append((row.attribute, row.attribute_value))

	# all of them, also for a run of a few Items: a template's options come from its variants
	option_ids = properties.option_ids(attributes)
	variants = frappe.get_all(
		"Item", {"variant_of": ("is", "set")}, ["name", "variant_of", "custom_is_shop_item"]
	)
	variant_attributes = {}
	for row in frappe.get_all(
		"Item Variant Attribute",
		{"parenttype": "Item", "parent": ("in", [variant.name for variant in variants])},
		["parent", "attribute", "attribute_value"],
		order_by="idx",
	):
		variant_attributes.setdefault(row.parent, []).append((row.attribute, row.attribute_value))
	offered = {}
	for variant in variants:
		if variant.custom_is_shop_item:
			offered.setdefault(variant.variant_of, set()).update(
				option_ids[pair] for pair in variant_attributes.get(variant.name, []) if pair in option_ids
			)

	cross_selling = {}
	for row in frappe.get_all(
		"Item Shop Cross-Selling",
		{"parenttype": "Item"},
		["parent", "cross_selling_group", "item"],
		order_by="idx",
	):
		cross_selling.setdefault(row.parent, []).append((row.cross_selling_group, row.item))
	cross_selling_groups = {
		group.name: group
		for group in frappe.get_all("Shopware Cross-Selling Group", ["name", "group_name", "position"])
	}

	images = media.read_rows(items)

	templates = {
		template.name: template
		for template in frappe.get_all(
			"Item", {"has_variants": 1}, ["name", "custom_is_shop_item", "custom_shopware_id"]
		)
	}
	# ERPNext refuses an Item Price for a template: it goes with the lowest of its variants'
	variant_prices = {}
	for variant in variants:
		if variant.custom_is_shop_item:
			priced = [price for price in prices.get(variant.name, {}).items() if price[1]]
			variant_prices.setdefault(variant.variant_of, []).extend(priced)
	for template in templates:
		by_unit = variant_prices.get(template)
		prices[template] = dict([min(by_unit, key=lambda price: price[1])]) if by_unit else {}

	currencies = client.search(
		"currency",
		{
			"filter": [{"type": "equals", "field": "isoCode", "value": currency}],
			"includes": {"currency": ["id"]},
		},
	)
	if not currencies:
		frappe.throw(_("The shop has no currency {0}.").format(currency))

	return frappe._dict(
		price_list=price_list,
		prices=prices,
		tax_rates=tax_rates,
		default_tax_rate=next((row.tax_rate for row in settings.taxes if not row.item_tax_template), None),
		tax_templates=tax_templates,
		group_parents=group_parents,
		categories=categories,
		category_ids=dict(frappe.get_all("Shop Category", fields=["name", "shopware_id"], as_list=True)),
		item_properties=item_properties,
		option_ids=option_ids,
		variant_attributes=variant_attributes,
		offered=offered,
		templates=templates,
		cross_selling=cross_selling,
		cross_selling_groups=cross_selling_groups,
		product_ids=dict(
			frappe.get_all(
				"Item", {"custom_shopware_id": ("is", "set")}, ["name", "custom_shopware_id"], as_list=True
			)
		),
		settings=settings,
		channel=settings.sales_channel_id,
		currency_id=currencies[0]["id"],
		languages=languages,
		images=images,
		translations=get_translations(
			items + list(cross_selling_groups) + [row.name for rows in images.values() for row in rows]
		),
		shop_taxes={
			flt(tax["taxRate"]): tax["id"]
			for tax in client.search("tax", {"includes": {"tax": ["id", "taxRate"]}})
		},
		# a record's ID before the shop's name: a delivery time can be renamed in the shop
		delivery_times={
			**{
				delivery_time["name"]: delivery_time["id"]
				for delivery_time in client.search(
					"delivery-time", {"includes": {"delivery_time": ["id", "name"]}}
				)
			},
			**dict(
				frappe.get_all(
					"Shopware Delivery Time",
					{"shopware_id": ("is", "set")},
					["name", "shopware_id"],
					as_list=True,
				)
			),
		},
	)


def shop_prices(price_list: str, items: list[str] | None = None) -> dict[str, dict[str, float]]:
	"""The prices valid today, by Item and unit; the shop sells in the unit of the price."""
	today = getdate()
	filters = {
		"price_list": price_list,
		"customer": ("is", "not set"),
		"batch_no": ("is", "not set"),
		"packing_unit": 0,
	}
	if items is not None:
		filters["item_code"] = ("in", items)
	prices = {}
	for row in frappe.get_all(
		"Item Price",
		filters=filters,
		fields=["item_code", "uom", "price_list_rate", "valid_from", "valid_upto"],
		# the latest valid price wins, the name decides a tie
		order_by="valid_from asc, name asc",
	):
		if (row.valid_from or today) <= today <= (row.valid_upto or today):
			prices.setdefault(row.item_code, {})[row.uom] = row.price_list_rate
	return prices


def _payload(item, context) -> tuple[dict | None, str | None]:
	product_id = item.custom_shopware_id or client.shopware_id("item", item.name)
	deactivation = {"id": product_id, "active": False}
	if not item.custom_is_shop_item:
		return deactivation, None
	active = bool(item.custom_shop_active and not item.disabled)

	errors = []
	prices = context.prices.get(item.name, {})
	net = next(iter(prices.values()), None)
	if not net and item.has_variants:
		errors.append(
			_("No variant that is a shop Item has a price in price list {0}.").format(context.price_list)
		)
	elif not net:
		errors.append(_("No price in price list {0}.").format(context.price_list))
	elif len(prices) > 1:
		errors.append(
			_("Prices in more than one unit in price list {0}: {1}.").format(
				context.price_list, ", ".join(str(uom) for uom in prices)
			)
		)

	# like ERPNext: the Item's own template, else the nearest Item Group up the tree that has one
	template = context.tax_templates.get(("Item", item.name))
	group = item.item_group
	while not template and group:
		template = context.tax_templates.get(("Item Group", group))
		group = context.group_parents.get(group)
	rate = context.tax_rates[template] if template else context.default_tax_rate
	tax_id = context.shop_taxes.get(rate)
	if rate is None:
		errors.append(
			_(
				"Taxes in the Shopware Settings has no row for an Item Tax Template of the Item or its Item Groups, and none without a template."
			)
		)
	elif not tax_id:
		errors.append(_("The shop has no tax rate of {0} %.").format(rate))

	# without one the shop keeps the product's
	delivery_time_id = None
	if item.custom_shop_delivery_time:
		delivery_time_id = context.delivery_times.get(item.custom_shop_delivery_time)
		if not delivery_time_id:
			errors.append(_("The shop has no delivery time {0}.").format(item.custom_shop_delivery_time))

	structure = {}
	if item.has_variants:
		structure["configuratorSettings"] = [
			{
				"id": client.shopware_id("product_configurator_setting", f"{product_id}:{option_id}"),
				"optionId": option_id,
			}
			for option_id in sorted(context.offered.get(item.name, []))
		]
	if item.variant_of:
		parent = context.templates[item.variant_of]
		if not parent.custom_is_shop_item:
			errors.append(_("Its template {0} is not a shop Item.").format(item.variant_of))
		pairs = context.variant_attributes.get(item.name, [])
		if not pairs:
			errors.append(_("The variant has no attributes."))
		variant_options = []
		for attribute, value in pairs:
			if (attribute, value) in context.option_ids:
				variant_options.append(context.option_ids[attribute, value])
			else:
				errors.append(
					_("Item Attribute {0} is numeric; the shop has no options for it.").format(attribute)
				)
		structure["parentId"] = parent.custom_shopware_id or client.shopware_id("item", item.variant_of)
		structure["options"] = [{"id": option_id} for option_id in sorted(variant_options)]

	# a part the shop maintains is left out: the shop keeps a field that is not sent
	settings, parts = context.settings, {}
	if settings.maintain_categories:
		category_ids = []
		for category in context.categories.get(item.name, []):
			if context.category_ids.get(category):
				category_ids.append(context.category_ids[category])
			else:
				errors.append(_("Shop Category {0} has no Shopware ID.").format(category))
		parts["categories"] = [{"id": category_id} for category_id in sorted(category_ids)]
	if settings.maintain_properties:
		property_ids = {context.option_ids[key] for key in context.item_properties.get(item.name, [])}
		# the shop's filters find a variant by its properties
		property_ids.update(option["id"] for option in structure.get("options", []))
		parts["properties"] = [{"id": option_id} for option_id in sorted(property_ids)]
	if settings.maintain_cross_selling:
		parts["crossSellings"] = _cross_sellings(item, product_id, context)
	item.images = []
	if settings.maintain_images:
		images, image_errors = media.payload(item, product_id, context)
		parts.update(images)
		errors += image_errors

	if errors:
		# an inactive Item only has to be switched off in the shop, which needs none of this
		if not active and item.custom_shopware_id:
			return deactivation, None
		return None, " ".join(errors)

	payload = {
		"id": product_id,
		"productNumber": item.custom_shop_product_number,
		"active": active,
		"price": [
			{
				"currencyId": context.currency_id,
				"net": net,
				"gross": flt(net * (100 + rate) / 100, 6),
				"linked": True,
			}
		],
		"taxId": tax_id,
		"restockTime": item.custom_shop_restock_days,
		"isCloseout": bool(item.custom_shop_closeout),
		"maxPurchase": item.custom_shop_max_purchase or None,
		"translations": _translations(item, context),
		"visibilities": [{"salesChannelId": context.channel, "visibility": VISIBLE_EVERYWHERE}],
		**structure,
		**parts,
	}
	if delivery_time_id:
		payload["deliveryTimeId"] = delivery_time_id
	return payload, None


def _cross_sellings(item, product_id: str, context) -> list[dict]:
	"""One manual list per group, groups by position.

	A variant with rows of its own lists its template's rows first; one without gets none and
	shows its parent's lists in the shop. A listed Item not in the shop yet is left out.
	"""
	rows = context.cross_selling.get(item.name, [])
	if rows and item.variant_of:
		rows = context.cross_selling.get(item.variant_of, []) + rows
	targets = {}
	for group, target in rows:
		target_id = context.product_ids.get(target)
		if target_id and target_id != product_id:
			targets.setdefault(group, {})[target_id] = None

	lists = []
	groups = sorted(
		(context.cross_selling_groups[name] for name in targets),
		key=lambda group: (group.position, group.group_name),
	)
	for group in groups:
		list_id = client.shopware_id("product_cross_selling", f"{product_id}:{group.name}")
		lists.append(
			{
				"id": list_id,
				"type": "productList",
				"active": True,
				"position": group.position,
				"translations": shop_translations(
					"Shopware Cross-Selling Group",
					group,
					{"name": "group_name"},
					context.languages,
					context.translations,
				),
				"assignedProducts": [
					{
						"id": client.shopware_id(
							"product_cross_selling_assigned_products", f"{list_id}:{target_id}"
						),
						"productId": target_id,
						"position": position,
					}
					for position, target_id in enumerate(targets[group.name], start=1)
				],
			}
		)
	return lists


def _translations(item, context) -> dict[str, dict]:
	fields = _text_fields(context.settings)
	return shop_translations("Item", item, fields, context.languages, context.translations)


def _text_fields(settings) -> dict[str, str]:
	return TEXT_FIELDS if settings.maintain_texts else {"name": TEXT_FIELDS["name"]}


def _check_numbers(items: list[frappe._dict]):
	"""Keep an Item without a stored ID out when the shop has its number under another ID.

	That product is not linked yet; creating ours would duplicate it.
	"""
	# the shop compares product numbers regardless of case
	unlinked = {
		item.payload["productNumber"].casefold(): item
		for item in items
		if item.payload and not item.custom_shopware_id
	}
	if not unlinked:
		return

	numbers = [item.payload["productNumber"] for item in unlinked.values()]
	taken = client.search(
		"product",
		{
			"filter": [{"type": "equalsAny", "field": "productNumber", "value": numbers}],
			"includes": {"product": ["id", "productNumber"]},
		},
	)
	for product in taken:
		item = unlinked[product["productNumber"].casefold()]
		if product["id"] != item.payload["id"]:
			item.payload = None
			item.error = _(
				"The shop already has product number {0} under another ID: a product not linked yet. It is not created a second time; Link Existing Products links it."
			).format(product["productNumber"])


def _check_products(items: list[frappe._dict], products: dict[str, dict]):
	"""Keep out an Item whose product is built differently in the shop, or is gone though only to be switched off.

	Switching a product off writes no structure and goes through.
	"""
	for item in items:
		if not item.payload:
			continue
		product = products.get(item.payload["id"])
		if not product:
			if _deactivation_only(item.payload):
				item.payload = None
		elif not _deactivation_only(item.payload):
			error = _structure_error(item, product)
			if error:
				item.payload, item.error = None, error


def _structure_error(item, product: dict) -> str | None:
	"""Parent and variants in the shop have to be template and variants in ERPNext."""
	if item.variant_of:
		if product["childCount"]:
			return _("In the shop the product is a parent product, in ERPNext a variant of {0}.").format(
				item.variant_of
			)
		if product["parentId"] and product["parentId"] != item.payload["parentId"]:
			return _("In the shop the product is a variant of another parent product than {0}.").format(
				item.variant_of
			)
	elif item.has_variants:
		if product["parentId"]:
			return _("In the shop the product is a variant, in ERPNext a template.")
	elif product["parentId"] or product["childCount"]:
		return _(
			"In the shop the product is a variant or a parent product, in ERPNext neither. Link Existing Products converts the shop's variants."
		)
	return None


def _check_templates(items: list[frappe._dict]):
	"""Keep out a variant whose template is neither in the shop nor sent in this run."""
	sent = {item.name for item in items if item.payload}
	in_shop = set(
		frappe.get_all("Item", {"has_variants": 1, "custom_shopware_id": ("is", "set")}, pluck="name")
	)
	for item in items:
		if item.payload and "parentId" in item.payload and item.variant_of not in sent | in_shop:
			item.payload = None
			item.error = _("Its template {0} is not in the shop yet. Transfer the template first.").format(
				item.variant_of
			)


def _deactivation_only(payload: dict) -> bool:
	return payload.keys() == {"id", "active"}


def _read_products(ids: list[str]) -> dict[str, dict]:
	if not ids:
		return {}
	products = client.search(
		"product",
		{
			"ids": ids,
			"associations": {
				"translations": {},
				"categories": {},
				"visibilities": {},
				"prices": {},
				"properties": {},
				"options": {},
				"configuratorSettings": {},
				"crossSellings": {"associations": {"translations": {}, "assignedProducts": {}}},
				"media": {"associations": media.READ_ASSOCIATIONS},
			},
			"includes": {
				"product": [
					"id",
					"parentId",
					"childCount",
					*SCALAR_FIELDS,
					"price",
					"translations",
					"categories",
					"visibilities",
					"prices",
					"properties",
					"options",
					"configuratorSettings",
					"crossSellings",
					"coverId",
					"media",
				],
				"product_translation": ["languageId", *TEXT_FIELDS],
				"category": ["id"],
				"property_group_option": ["id"],
				"product_visibility": ["id", "salesChannelId", "visibility"],
				"product_price": ["id"],
				"product_configurator_setting": ["id", "optionId"],
				"product_cross_selling": ["id", "type", "translations", "assignedProducts"],
				"product_cross_selling_translation": ["languageId", "name"],
				"product_cross_selling_assigned_products": ["id", "productId"],
				**media.READ_INCLUDES,
			},
		},
	)
	return {product["id"]: product for product in products}


def _operations(item, product: dict | None) -> dict[tuple[str, str], list[dict]]:
	"""The upsert plus the deletes for what an upsert never removes, by (entity, action)."""
	payload = item.payload
	if not product:
		# Shopware requires stock on create; the stock sync owns it afterwards
		return {("product", "upsert"): [{**payload, "stock": 0}]}
	if _deactivation_only(payload):
		return {("product", "upsert"): [payload]}

	channel = payload["visibilities"][0]["salesChannelId"]
	visibilities = {visibility["salesChannelId"]: visibility["id"] for visibility in product["visibilities"]}
	if channel in visibilities:
		# by its ID, so the upsert updates the row: a second one for the channel breaks a unique key
		payload = {**payload, "visibilities": [{**payload["visibilities"][0], "id": visibilities[channel]}]}
	setting_ids = {setting["optionId"]: setting["id"] for setting in product["configuratorSettings"]}
	if "configuratorSettings" in payload:
		# the shop's rows by their IDs, like the visibility
		payload = {
			**payload,
			"configuratorSettings": [
				{**setting, "id": setting_ids.get(setting["optionId"], setting["id"])}
				for setting in payload["configuratorSettings"]
			],
		}

	kept_options = {option["id"] for option in payload.get("options", [])}
	offered = {setting["optionId"] for setting in payload.get("configuratorSettings", [])}
	deletes = {
		("product_option", "delete"): [
			{"productId": product["id"], "optionId": option["id"]}
			for option in product["options"]
			if option["id"] not in kept_options
		],
		("product_configurator_setting", "delete"): [
			{"id": setting_id} for option_id, setting_id in setting_ids.items() if option_id not in offered
		],
		("product_visibility", "delete"): [
			{"id": visibility_id}
			for sales_channel, visibility_id in visibilities.items()
			if sales_channel != channel
		],
		# one price per product: a rule price would override it for its customer group
		("product_price", "delete"): [{"id": price["id"]} for price in product["prices"]],
	}
	if "categories" in payload:
		kept_categories = {category["id"] for category in payload["categories"]}
		deletes["product_category", "delete"] = [
			{"productId": product["id"], "categoryId": category["id"]}
			for category in product["categories"]
			if category["id"] not in kept_categories
		]
	if "properties" in payload:
		kept_properties = {option["id"] for option in payload["properties"]}
		deletes["product_property", "delete"] = [
			{"productId": product["id"], "optionId": option["id"]}
			for option in product["properties"]
			if option["id"] not in kept_properties
		]
	if "crossSellings" in payload:
		payload, list_deletes = _cross_selling_operations(payload, product)
		deletes.update(list_deletes)
	media_deletes = {}
	if "media" in payload:
		payload, media_deletes = media.operations(item, payload, product)
	return {**media_deletes, ("product", "upsert"): [payload], **deletes}


def _cross_selling_operations(payload: dict, product: dict) -> tuple[dict, dict]:
	"""The payload with the shop's IDs for the rows its lists have, and the deletes of the others."""
	# the shop's dynamic lists stay
	shop_lists = [
		cross_selling for cross_selling in product["crossSellings"] if cross_selling["type"] == "productList"
	]
	row_ids = {
		(cross_selling["id"], row["productId"]): row["id"]
		for cross_selling in shop_lists
		for row in cross_selling["assignedProducts"]
	}
	# the shop's rows by their IDs, like the visibility: a list takes a product once
	payload = {
		**payload,
		"crossSellings": [
			{
				**cross_selling,
				"assignedProducts": [
					{**row, "id": row_ids.get((cross_selling["id"], row["productId"]), row["id"])}
					for row in cross_selling["assignedProducts"]
				],
			}
			for cross_selling in payload["crossSellings"]
		],
	}
	kept_lists = {
		cross_selling["id"]: {row["id"] for row in cross_selling["assignedProducts"]}
		for cross_selling in payload["crossSellings"]
	}
	return payload, {
		("product_cross_selling", "delete"): [
			{"id": cross_selling["id"]}
			for cross_selling in shop_lists
			if cross_selling["id"] not in kept_lists
		],
		("product_cross_selling_assigned_products", "delete"): [
			{"id": row["id"]}
			for cross_selling in shop_lists
			if cross_selling["id"] in kept_lists
			for row in cross_selling["assignedProducts"]
			if row["id"] not in kept_lists[cross_selling["id"]]
		],
	}


def _sync(items: list[frappe._dict]):
	# deleted after the upsert, the old cover's row would take the new cover along
	merged = {("product_media", "delete"): [], ("media", "delete"): []}
	for item in items:
		for key, rows in item.operations.items():
			merged.setdefault(key, []).extend(rows)
	client.sync(
		[
			{"entity": entity, "action": action, "payload": rows}
			for (entity, action), rows in merged.items()
			if rows
		]
	)


def _send_alone(item):
	try:
		_sync([item])
	except client.ShopwareError as e:
		_fail(item, str(e))
	else:
		_mark_sent(item)


def _fail(item, error: str):
	"""Called in the `except` block: the Error Log gets the traceback, once while the error stays."""
	if error != item.custom_shop_sync_error:
		frappe.log_error(
			f"Shopware: transfer of {item.name} failed",
			reference_doctype="Item",
			reference_name=item.name,
		)
	frappe.db.set_value("Item", item.name, "custom_shop_sync_error", error, update_modified=False)


def _mark_sent(item):
	values = {
		"custom_shopware_id": item.payload["id"],
		"custom_shop_sync_hash": item.hash,
		"custom_shop_last_sync": now_datetime(),
		"custom_shop_sync_error": None,
	}
	if "stock" in item.operations["product", "upsert"][0]:
		# created with stock 0, whatever the stock sync sent to an earlier product
		values["custom_shop_stock_sent"] = "0"
	frappe.db.set_value("Item", item.name, values, update_modified=False)


def run_compare():
	user = frappe.session.user
	try:
		counts = compare()
	except Exception:
		# not after the commit: the job rolls back, which drops after-commit callbacks
		frappe.publish_realtime(
			"msgprint", _("The comparison with the shop failed, see the Error Log."), user=user
		)
		raise

	summary = "<br>".join(f"{label}: {count}" for label, count in counts.items())
	frappe.publish_realtime(
		"msgprint",
		_("Comparison with the shop done. The result file is attached to the Shopware Settings.")
		+ "<br><br>"
		+ summary,
		user=user,
		after_commit=True,
	)


def compare() -> Counter:
	"""Write every difference between payload and shop product to a file. Writes nothing to the shop.

	With the category tree maintained, its differences go to a second file. Returns the number of
	Items per outcome and of differences per field.
	"""
	settings = client.get_settings()
	languages = language_ids()
	items = build_payloads(languages=languages)
	_check_numbers(items)
	products = _read_products([item.payload["id"] for item in items if item.payload])
	_check_products(items, products)
	_check_templates(items)

	rows, counts = [], Counter()
	for item in items:
		if item.error:
			rows.append((item.item_code, item.custom_shopware_id or "", _("Skipped"), item.error, ""))
			counts[_("Skipped")] += 1
			continue
		if not item.payload:
			continue

		product = products.get(item.payload["id"])
		if not product:
			rows.append((item.item_code, item.payload["id"], _("New product"), "", ""))
			counts[_("New product")] += 1
			continue

		if _deactivation_only(item.payload):
			ours, theirs = {"active": False}, {"active": product["active"]}
		else:
			image_keys = {image.media_id: image.key for image in item.images}
			ours = _fields(item.payload, languages, image_keys, settings)
			theirs = _fields(
				{
					**product,
					"translations": {row["languageId"]: row for row in product["translations"]},
					"crossSellings": [
						{
							**cross_selling,
							"translations": {row["languageId"]: row for row in cross_selling["translations"]},
						}
						for cross_selling in product["crossSellings"]
					],
					"media": [
						{
							**row,
							"media": {
								**row["media"],
								"translations": {
									translation["languageId"]: translation
									for translation in row["media"]["translations"]
								},
							},
						}
						for row in product["media"]
					],
				},
				languages,
				{row["mediaId"]: media.shop_key(row["media"]) for row in product["media"]},
				settings,
			)

		differences = [field for field in ours if ours[field] != theirs[field]]
		for field in differences:
			rows.append((item.item_code, product["id"], field, _cell(ours[field]), _cell(theirs[field])))
			counts[field] += 1
		counts[_("Items with differences") if differences else _("Items without differences")] += 1

	attach_result(
		"shopware-compare",
		[_("Item Code"), _("Shopware ID"), _("Field"), _("Value in ERPNext"), _("Value in the Shop")],
		rows,
	)
	if settings.maintain_category_tree:
		category_rows, category_counts = category.compare(languages)
		attach_result(
			"shopware-compare-categories",
			[
				_("Shop Category"),
				_("Shopware ID"),
				_("Field"),
				_("Value in ERPNext"),
				_("Value in the Shop"),
				_("Changes the Address"),
			],
			category_rows,
		)
		counts.update(category_counts)
	return counts


def _fields(product: dict, languages: dict[str, str], image_keys: dict[str, str], settings) -> dict:
	"""The compared fields of a payload or of a shop product in payload shape, normalised.

	`image_keys`: the key of each image by media ID. A part the shop maintains is not compared.
	"""
	# a field the payload leaves out is the shop's
	fields = {key: product[key] for key in SCALAR_FIELDS if key in product}
	fields["price"] = sorted(
		(price["currencyId"], flt(price["net"], 6), flt(price["gross"], 6), price["linked"])
		for price in product["price"]
	)
	# writing the price drops these: shown, so they are not lost unnoticed
	for key in ("listPrice", "regulationPrice"):
		fields[key] = [price[key] for price in product["price"] if price.get(key)]
	if settings.maintain_categories:
		fields["categories"] = sorted(category["id"] for category in product["categories"])
	if settings.maintain_properties:
		fields["properties"] = sorted(option["id"] for option in product["properties"])
	# a plain product's payload has none of these
	fields["parentId"] = product.get("parentId")
	fields["options"] = sorted(option["id"] for option in product.get("options", []))
	fields["configuratorSettings"] = sorted(
		setting["optionId"] for setting in product.get("configuratorSettings", [])
	)
	fields["visibilities"] = sorted(
		(visibility["salesChannelId"], visibility["visibility"]) for visibility in product["visibilities"]
	)
	fields["rule prices"] = len(product.get("prices", []))
	if settings.maintain_cross_selling:
		default_language = languages[default_locale()]
		# order and position are not compared
		fields["crossSellings"] = sorted(
			(
				cross_selling["translations"].get(default_language, {}).get("name") or "",
				sorted(row["productId"] for row in cross_selling["assignedProducts"]),
			)
			for cross_selling in product["crossSellings"]
			if cross_selling["type"] == "productList"
		)
	images = []
	if settings.maintain_images:
		images = sorted(product["media"], key=lambda row: row["position"])
		# a shop media without file has no key
		fields["images"] = ", ".join(str(image_keys[row["mediaId"]]) for row in images) or None
		fields["cover"] = next(
			(image_keys[row["mediaId"]] for row in images if row["id"] == product["coverId"]), None
		)
	for locale, language_id in languages.items():
		translation = product["translations"].get(language_id, {})
		for key in _text_fields(settings):
			fields[f"{key} {locale}"] = comparable_text(translation.get(key))
		if not settings.maintain_images:
			continue
		for key in media.TEXT_FIELDS:
			texts = [
				(number, comparable_text(row["media"]["translations"].get(language_id, {}).get(key)))
				for number, row in enumerate(images, start=1)
			]
			fields[f"image {key} {locale}"] = (
				"; ".join(f"{number}: {text}" for number, text in texts if text) or None
			)
	return fields


def _cell(value) -> str:
	return "" if value is None else str(value)
