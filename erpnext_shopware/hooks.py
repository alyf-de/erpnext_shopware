app_name = "erpnext_shopware"
app_title = "ERPNext Shopware"
app_publisher = "ALYF GmbH"
app_description = "Shopware Integration for ERPNext"
app_email = "hallo@alyf.de"
app_license = "gpl-3.0"

required_apps = ["frappe/erpnext"]

docs_canonical_language = "de"

page_js = {"shopware-translation-overview": "public/js/translations.js"}
doctype_js = {
	"Item": ["public/js/translations.js", "public/js/item.js"],
	"Shop Category": "public/js/translations.js",
	"Shopware Cross-Selling Group": "public/js/translations.js",
	"Item Attribute": ["public/js/translations.js", "public/js/item_attribute.js"],
	"Sales Order": "public/js/sales_order.js",
}
doctype_list_js = {"Item": "public/js/item_list.js"}

after_install = "erpnext_shopware.shopware.install.make_custom_fields"
after_migrate = "erpnext_shopware.shopware.install.make_custom_fields"
before_tests = "erpnext_shopware.shopware.install.before_tests"

doc_events = {
	"Sales Invoice": {
		"before_validate": "erpnext_shopware.shopware.payment.allocate_advances",
	},
	"Item": {
		"validate": [
			"erpnext_shopware.shopware.item.validate_shop_images",
			"erpnext_shopware.shopware.item.validate_shop_item",
			"erpnext_shopware.shopware.item.validate_shop_properties",
			"erpnext_shopware.shopware.item.validate_shop_cross_selling",
		],
		"before_save": "erpnext_shopware.shopware.item.set_shop_product_number",
		"on_update": [
			"erpnext_shopware.shopware.translation.update_translations",
			"erpnext_shopware.shopware.item.mirror_shop_cross_selling",
		],
		"on_trash": "erpnext_shopware.shopware.translation.delete_translations",
		"before_rename": "erpnext_shopware.shopware.translation.delete_translations_before_merge",
	},
	("Shop Category", "Shopware Cross-Selling Group"): {
		"on_update": "erpnext_shopware.shopware.translation.update_translations",
		"on_trash": "erpnext_shopware.shopware.translation.delete_translations",
		"before_rename": "erpnext_shopware.shopware.translation.delete_translations_before_merge",
	},
	"Item Attribute": {
		"validate": "erpnext_shopware.shopware.item_attribute.validate_values_in_use",
		"on_update": [
			"erpnext_shopware.shopware.item_attribute.carry_renamed_values",
			"erpnext_shopware.shopware.translation.update_translations",
		],
		"on_trash": "erpnext_shopware.shopware.translation.delete_translations",
		"before_rename": "erpnext_shopware.shopware.translation.delete_translations_before_merge",
	},
	("Sales Order", "Delivery Note", "Sales Invoice"): {
		"before_validate": "erpnext_shopware.shopware.sales_order.ignore_pricing_rules",
	},
	"Sales Order": {
		# before ERPNext's own check on the same `po_no`, whose message names a setting instead
		"before_validate": "erpnext_shopware.shopware.sales_order.validate_single_sales_order",
		"on_submit": "erpnext_shopware.shopware.payment.on_sales_order_submit",
		# `on_change` also follows `db_set`, which is how ERPNext moves a Sales Order's status
		"on_change": "erpnext_shopware.shopware.sales_order.on_sales_order_change",
	},
}

scheduler_events = {
	# every wake-up of the scheduler, 4 minutes apart
	"all": ["erpnext_shopware.shopware.schedule.run_due"],
}

ignore_translatable_strings_from = ["frappe", "erpnext"]
