// Not a stylesheet of the app: browsers keep that for hours.
const SHOP_IMAGE_STYLE = `
	.shop-image-thumb {
		height: 24px;
		width: 24px;
		object-fit: contain;
		margin-right: var(--margin-xs);
	}
	.shop-image-full {
		display: none;
		position: fixed;
		top: 50%;
		left: 50%;
		transform: translate(-50%, -50%);
		z-index: 1100;
		width: 380px;
		height: 380px;
		object-fit: contain;
		padding: var(--padding-sm);
		background: var(--popover-bg);
		border-radius: var(--border-radius-lg);
		box-shadow: var(--shadow-lg);
		pointer-events: none;
	}
	.shop-image-thumb:hover + .shop-image-full {
		display: block;
	}
	/* Frappe's preview of an attached image: placed wrongly while its size is unknown */
	body[data-route^="Form/Item/"] .popover img[width="150px"] {
		height: 150px;
		object-fit: contain;
	}
`;

// The values of the row's Item Attribute as suggestions, like ERPNext's dialog for variants.
function offer_attribute_values(input) {
	const row = $(input).closest(".grid-row").data("doc");
	if (!input.awesomplete) {
		input.awesomplete = new Awesomplete(input, { minChars: 0, maxItems: 99, list: [] });
		// the control takes a value on change; picking a suggestion only fills the input
		$(input).on("awesomplete-selectcomplete", () => $(input).trigger("change"));
	}
	input.awesomplete.list = [];
	if (!row.attribute) {
		return;
	}
	frappe
		.xcall("erpnext.stock.doctype.item.item.get_item_attribute", { parent: row.attribute })
		.then((values) => {
			input.awesomplete.list = values.map((value) => value.attribute_value);
			input.awesomplete.evaluate();
		});
}

frappe.ui.form.on("Item", {
	setup(frm) {
		frappe.dom.set_style(SHOP_IMAGE_STYLE, "shopware-shop-images");

		// Frappe confines the preview of an attached image to its table, where it covers the file
		// name under the cursor and flickers
		$(frm.wrapper).on("show.bs.popover", ".attached-file-link", (event) => {
			$(event.target).data("bs.popover").config.boundary = "viewport";
		});

		// the grid makes a row's inputs only when it is edited: listen on the form instead
		$(frm.wrapper).on(
			"focus",
			'[data-fieldname="custom_shop_properties"] input[data-fieldname="attribute_value"]',
			(event) => offer_attribute_values(event.target)
		);

		frappe.meta.get_docfield("Item Shop Image", "image").formatter = (value) => {
			if (!value) {
				return "";
			}
			const src = frappe.utils.escape_html(value);
			return `<img class="shop-image-thumb" src="${src}"><img class="shop-image-full" src="${src}">
				${frappe.form.formatters.AttachImage(value)}`;
		};
	},

	refresh(frm) {
		frm.trigger("shopware_shop_button");
		frm.trigger("shopware_shop_log_button");
		frm.trigger("shopware_table_hints");
		erpnext_shopware.shopware_translations.setup_fields(frm, "custom_shop_images");
	},

	// a table's description behind an info icon; Frappe's own option covers input fields only
	shopware_table_hints(frm) {
		for (const fieldname of ["custom_shop_cross_selling", "custom_shop_images"]) {
			const field = frm.get_field(fieldname);
			field.$wrapper.find(".grid-description").hide();
			const $label = field.$wrapper.find(".control-label").first();
			if ($label.find(".shopware-hint").length) {
				continue;
			}
			const icon = frappe.utils.icon("info", "xs");
			$(`<span class="shopware-hint text-muted ml-1">${icon}</span>`)
				.attr("title", __(field.df.description))
				.appendTo($label)
				.tooltip();
		}
	},

	shopware_shop_log_button(frm) {
		const is_shop_item = frm.doc.custom_is_shop_item || frm.doc.custom_shopware_id;
		if (frm.is_new() || !is_shop_item || !frappe.user.has_role("System Manager")) {
			return;
		}
		frm.add_custom_button(__("Shop Log"), () =>
			frappe
				.xcall("erpnext_shopware.shopware.product.log_id", { item: frm.doc.name })
				.then((product_id) =>
					frappe.set_route("List", "Integration Request", {
						integration_request_service: "Shopware",
						data: ["like", `%${product_id}%`],
					})
				)
		);
	},

	shopware_shop_button(frm) {
		if (frm.is_new() || !(frm.doc.custom_is_shop_item || frm.doc.custom_shopware_id)) {
			return;
		}
		frm.add_custom_button(__("Transfer to Shop Now"), () => {
			if (frm.is_dirty()) {
				frappe.throw(__("Please save first"));
			}
			frappe
				.call({
					method: "erpnext_shopware.shopware.product.transfer_item",
					args: { item: frm.doc.name },
					freeze: true,
				})
				.then(() => frm.reload_doc());
		});
	},
});
