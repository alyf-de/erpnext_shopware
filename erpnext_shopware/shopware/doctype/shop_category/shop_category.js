// Copyright (c) 2026, ALYF GmbH and contributors
// For license information, please see license.txt

const SHOP_CATEGORY_METHODS = "erpnext_shopware.shopware.doctype.shop_category.shop_category";

frappe.ui.form.on("Shop Category", {
	refresh(frm) {
		erpnext_shopware.shopware_translations.setup_fields(frm);
		// can be entered to take over a category of the shop, fixed once saved
		frm.set_df_property("shopware_id", "read_only", frm.doc.shopware_id ? 1 : 0);
		frm.trigger("shopware_render_items");
	},

	async shopware_render_items(frm) {
		const wrapper = frm.get_field("items_html").$wrapper;
		wrapper.empty();
		if (frm.is_new()) {
			return;
		}
		await frappe.model.with_doctype("Item");
		const items = await frappe.db.get_list("Item", {
			filters: [["Item Shop Category", "category", "=", frm.doc.name]],
			fields: ["name", "item_name", "custom_is_shop_item", "custom_shop_active"],
			order_by: "name asc",
			limit: 0,
		});
		const can_write = frappe.model.can_write("Item");
		const label = (fieldname) => __(frappe.meta.get_label("Item", fieldname));
		const check = (value) => (value ? frappe.utils.icon("tick", "xs") : "");

		const $buttons = $('<div class="mb-3"></div>').appendTo(wrapper);
		if (can_write) {
			$(`<button class="btn btn-xs btn-default mr-2">${__("Add Items")}</button>`)
				.appendTo($buttons)
				.on("click", () => frm.trigger("shopware_add_items"));
			$(`<button class="btn btn-xs btn-default">${__("Remove")}</button>`)
				.appendTo($buttons)
				.on("click", () => {
					const checked = wrapper
						.find("input.shopware-item:checked")
						.map((_i, input) => input.dataset.item)
						.get();
					if (checked.length) {
						frm.events.shopware_change_items(frm, "remove_items", checked);
					}
				});
		}

		const rows = items
			.map(
				(item) => `<tr>
					<td>${
						can_write
							? `<input type="checkbox" class="shopware-item" data-item="${frappe.utils.escape_html(
									item.name
							  )}">`
							: ""
					}</td>
					<td><a href="${frappe.utils.get_form_link("Item", item.name)}">${frappe.utils.escape_html(
					item.name
				)}</a></td>
					<td>${frappe.utils.escape_html(item.item_name || "")}</td>
					<td>${check(item.custom_is_shop_item)}</td>
					<td>${check(item.custom_shop_active)}</td>
				</tr>`
			)
			.join("");
		$(`<table class="table table-bordered table-sm">
			<thead><tr>
				<th style="width: 30px"></th>
				<th>${label("item_code")}</th>
				<th>${label("item_name")}</th>
				<th>${label("custom_is_shop_item")}</th>
				<th>${label("custom_shop_active")}</th>
			</tr></thead>
			<tbody>${rows || `<tr><td colspan="5" class="text-muted">${__("No Items")}</td></tr>`}</tbody>
		</table>`).appendTo(wrapper);
	},

	shopware_add_items(frm) {
		frappe.db
			.get_list("Item", {
				filters: [["Item Shop Category", "category", "=", frm.doc.name]],
				limit: 0,
			})
			.then((rows) => {
				const assigned = rows.map((row) => row.name);
				const dialog = new frappe.ui.form.MultiSelectDialog({
					doctype: "Item",
					target: frm,
					setters: { item_name: null },
					primary_action_label: __("Add Items"),
					get_query: () => ({
						filters: { custom_is_shop_item: 1, name: ["not in", assigned] },
					}),
					action(selections) {
						if (selections.length) {
							frm.events.shopware_change_items(frm, "add_items", selections);
						}
						dialog.dialog.hide();
					},
				});
			});
	},

	shopware_change_items(frm, method, items) {
		frappe
			.call({
				method: `${SHOP_CATEGORY_METHODS}.${method}`,
				args: { category: frm.doc.name, items },
				freeze: true,
			})
			.then(() => frm.trigger("shopware_render_items"));
	},
});
