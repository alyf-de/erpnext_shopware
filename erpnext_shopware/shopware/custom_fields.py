"""Declares the Custom Fields of the Shopware integration; installed by `shopware.install`."""


def _(text: str) -> str:
	"""Marks a label for `bench generate-pot-file`; Frappe translates it at render time."""
	return text


def _shop_fields() -> list[dict]:
	return [
		{
			"fieldname": "custom_is_shop_item",
			"label": _("Is Shopware Item"),
			"fieldtype": "Check",
			"insert_after": "is_stock_item",
			"in_standard_filter": 1,
		},
		{
			"fieldname": "custom_shop_tab",
			"label": _("Shopware"),
			"fieldtype": "Tab Break",
			# Frappe moves a Tab Break to the end of the tab its target is in: behind Pricing
			"insert_after": "prices_html",
			"depends_on": "eval:doc.custom_is_shop_item",
		},
		{
			"fieldname": "custom_shop_status_section",
			"label": _("Shop Status"),
			"fieldtype": "Section Break",
			"insert_after": "custom_shop_tab",
		},
		{
			"fieldname": "custom_shop_active",
			"label": _("Active in the Shop"),
			"fieldtype": "Check",
			"insert_after": "custom_shop_status_section",
			"in_list_view": 1,
			"in_standard_filter": 1,
		},
		{
			"fieldname": "custom_shop_status_column",
			"fieldtype": "Column Break",
			"insert_after": "custom_shop_active",
		},
		{
			"fieldname": "custom_shopware_id",
			"label": _("Shopware Product ID"),
			"fieldtype": "Data",
			"insert_after": "custom_shop_status_column",
			"read_only": 1,
			"no_copy": 1,
			"unique": 1,
		},
		{
			"fieldname": "custom_shop_product_number",
			"label": _("Shop Product Number"),
			"fieldtype": "Data",
			"insert_after": "custom_shopware_id",
			"no_copy": 1,
			"description": _("Product number in the shop; set to the Item Code if left empty."),
		},
		{
			"fieldname": "custom_shop_last_sync",
			"label": _("Last Transferred to Shop"),
			"fieldtype": "Datetime",
			"insert_after": "custom_shop_product_number",
			"read_only": 1,
			"no_copy": 1,
		},
		{
			"fieldname": "custom_shop_sync_error",
			"label": _("Shop Transfer Error"),
			"fieldtype": "Small Text",
			"insert_after": "custom_shop_last_sync",
			"read_only": 1,
			"no_copy": 1,
		},
		{
			"fieldname": "custom_shop_sync_hash",
			"fieldtype": "Data",
			"insert_after": "custom_shop_sync_error",
			"hidden": 1,
			"read_only": 1,
			"no_copy": 1,
		},
		{
			"fieldname": "custom_shop_stock_error",
			"label": _("Shop Stock Transfer Error"),
			"fieldtype": "Small Text",
			"insert_after": "custom_shop_sync_hash",
			"depends_on": "eval:doc.custom_shop_stock_error",
			"read_only": 1,
			"no_copy": 1,
		},
		{
			# Data, not Int: an Int column cannot tell "never sent" from 0
			"fieldname": "custom_shop_stock_sent",
			"fieldtype": "Data",
			"insert_after": "custom_shop_stock_error",
			"hidden": 1,
			"read_only": 1,
			"no_copy": 1,
		},
		{
			"fieldname": "custom_shop_categories_section",
			"label": _("Categories"),
			"fieldtype": "Section Break",
			"insert_after": "custom_shop_stock_sent",
		},
		{
			"fieldname": "custom_shop_categories",
			"label": _("Shop Categories"),
			"fieldtype": "Table MultiSelect",
			"options": "Item Shop Category",
			"insert_after": "custom_shop_categories_section",
		},
		{
			"fieldname": "custom_shop_categories_column",
			"fieldtype": "Column Break",
			"insert_after": "custom_shop_categories",
		},
		{
			"fieldname": "custom_shop_properties_section",
			"label": _("Properties"),
			"fieldtype": "Section Break",
			"insert_after": "custom_shop_categories",
		},
		{
			"fieldname": "custom_shop_properties",
			"label": _("Shop Properties"),
			"fieldtype": "Table",
			"options": "Item Shop Property",
			"insert_after": "custom_shop_properties_section",
		},
		{
			"fieldname": "custom_shop_cross_selling_section",
			"label": _("Cross-Selling"),
			"fieldtype": "Section Break",
			"insert_after": "custom_shop_properties",
		},
		{
			"fieldname": "custom_shop_cross_selling",
			"label": _("Shop Cross-Selling"),
			"fieldtype": "Table",
			"options": "Item Shop Cross-Selling",
			"insert_after": "custom_shop_cross_selling_section",
			"description": _("The order of the rows is the order in the shop."),
			# keeps it out of the fields a new site copies from a template to its variants
			"no_copy": 1,
		},
		{
			"fieldname": "custom_shop_delivery_section",
			"label": _("Availability"),
			"fieldtype": "Section Break",
			"insert_after": "custom_shop_cross_selling",
		},
		{
			"fieldname": "custom_shop_delivery_time",
			"label": _("Delivery Status"),
			"fieldtype": "Link",
			"options": "Shopware Delivery Time",
			"insert_after": "custom_shop_delivery_section",
		},
		{
			"fieldname": "custom_shop_restock_days",
			"label": _("Restock Time in Days"),
			"fieldtype": "Int",
			"non_negative": 1,
			"insert_after": "custom_shop_delivery_time",
		},
		{
			"fieldname": "custom_shop_delivery_column",
			"fieldtype": "Column Break",
			"insert_after": "custom_shop_restock_days",
		},
		{
			"fieldname": "custom_shop_closeout",
			"label": _("Closeout"),
			"fieldtype": "Check",
			"insert_after": "custom_shop_delivery_column",
		},
		{
			"fieldname": "custom_shop_max_purchase",
			"label": _("Max. Purchase Quantity"),
			"fieldtype": "Int",
			"non_negative": 1,
			"insert_after": "custom_shop_closeout",
			"description": _("0 = unlimited"),
		},
		{
			"fieldname": "custom_shop_images_section",
			"label": _("Images"),
			"fieldtype": "Section Break",
			"insert_after": "custom_shop_max_purchase",
		},
		{
			"fieldname": "custom_shop_images",
			"label": _("Shop Images"),
			"fieldtype": "Table",
			"options": "Item Shop Image",
			"insert_after": "custom_shop_images_section",
			"description": _("Row 1 is the main image."),
			# keeps it out of the fields a new site copies from a template to its variants
			"no_copy": 1,
		},
		{
			"fieldname": "custom_shop_seo_section",
			"label": _("SEO and Search"),
			"fieldtype": "Section Break",
			"collapsible": 1,
			"insert_after": "custom_shop_images",
		},
		{
			"fieldname": "custom_shop_meta_title",
			"label": _("Meta Title"),
			"fieldtype": "Data",
			"insert_after": "custom_shop_seo_section",
		},
		{
			"fieldname": "custom_shop_meta_description",
			"label": _("Meta Description"),
			"fieldtype": "Small Text",
			"insert_after": "custom_shop_meta_title",
		},
		{
			"fieldname": "custom_shop_seo_column",
			"fieldtype": "Column Break",
			"insert_after": "custom_shop_meta_description",
		},
		{
			"fieldname": "custom_shop_keywords",
			"label": _("Search Keywords"),
			"fieldtype": "Small Text",
			"insert_after": "custom_shop_seo_column",
		},
	]


def _shopware_order(insert_after: str) -> dict:
	"""Not `no_copy`: mapping and amending carry it on, and with it `ignore_pricing_rule`."""
	return {
		"fieldname": "custom_shopware_order",
		"label": _("Shopware Order"),
		"fieldtype": "Link",
		"options": "Shopware Order",
		"insert_after": insert_after,
		"read_only": 1,
		"in_list_view": 1,
		"in_standard_filter": 1,
		"search_index": 1,
	}


def get_custom_fields():
	return {
		"Item": _shop_fields(),
		# the master of the shop's property groups
		"Item Attribute": [
			{
				"fieldname": "custom_shopware_id",
				"label": _("Shopware ID"),
				"fieldtype": "Data",
				"insert_after": "attribute_name",
				"read_only": 1,
				"unique": 1,
				"no_copy": 1,
			},
			{
				"fieldname": "custom_shop_sync_hash",
				"fieldtype": "Data",
				"insert_after": "custom_shopware_id",
				"hidden": 1,
				"no_copy": 1,
			},
		],
		"Item Attribute Value": [
			{
				"fieldname": "custom_shopware_id",
				"label": _("Shopware ID"),
				"fieldtype": "Data",
				"insert_after": "abbr",
				"read_only": 1,
				"no_copy": 1,
			},
		],
		"Sales Order": [_shopware_order("po_date")],
		"Delivery Note": [_shopware_order("po_date")],
		"Sales Invoice": [_shopware_order("po_date")],
		# a duplicate is another payment; amending keeps the link all the same
		"Payment Entry": [{**_shopware_order("reference_date"), "no_copy": 1}],
	}
