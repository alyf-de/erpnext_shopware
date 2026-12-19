// Copyright (c) 2026, ALYF GmbH and contributors
// For license information, please see license.txt

frappe.ui.form.on("Shopware Settings", {
	refresh(frm) {
		if (frm.doc.enabled && frm.doc.site_name !== frappe.boot.sitename) {
			frm.set_intro(
				__(
					"Enabled on site {0}, not on this one ({1}). No request is sent to the shop. To use it here, untick Enabled, save, tick it again and save.",
					[frm.doc.site_name, frappe.boot.sitename]
				),
				"red"
			);
		}

		frm.add_custom_button(__("Translation Overview"), () =>
			frappe.set_route("shopware-translation-overview")
		);

		if (!frm.doc.enabled) {
			return;
		}

		frm.add_custom_button(__("Check Connection"), () =>
			frm
				.call({ method: "check_connection", doc: frm.doc, freeze: true })
				.then(({ message }) => frappe.msgprint({ message, indicator: "green" }))
		);
		frm.add_custom_button(__("Link Existing Products"), () =>
			frm
				.call({ method: "link_products", doc: frm.doc })
				.then(() =>
					frappe.show_alert(__("Linking started. You get a message when it is done."), 5)
				)
		);
		frm.add_custom_button(__("Compare Products with Shop"), () =>
			frm
				.call({ method: "compare_products", doc: frm.doc })
				.then(() =>
					frappe.show_alert(
						__("Comparison started. You get a message when it is done."),
						5
					)
				)
		);
		frm.add_custom_button(__("Transfer Stock Now"), () =>
			frm
				.call({ method: "transfer_stock", doc: frm.doc })
				.then(() =>
					frappe.show_alert(
						__("Stock transfer started. You get a message when it is done."),
						5
					)
				)
		);
	},

	show_log() {
		frappe.set_route("List", "Integration Request", {
			integration_request_service: "Shopware",
		});
	},
});
