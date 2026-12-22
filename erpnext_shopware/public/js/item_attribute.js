frappe.ui.form.on("Item Attribute", {
	refresh(frm) {
		erpnext_shopware.shopware_translations.setup_fields(frm, "item_attribute_values");
	},
});
