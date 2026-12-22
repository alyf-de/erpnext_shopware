// Copyright (c) 2026, ALYF GmbH and contributors
// For license information, please see license.txt

frappe.ui.form.on("Shopware Cross-Selling Group", {
	refresh(frm) {
		erpnext_shopware.shopware_translations.setup_fields(frm);
	},
});
