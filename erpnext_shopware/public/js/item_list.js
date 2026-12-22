// Adds the checked Items to a Shop Category, or removes them from one; ERPNext's own list settings stay.

function change_shop_category(listview, title, method) {
	frappe.prompt(
		{
			fieldname: "category",
			fieldtype: "Link",
			options: "Shop Category",
			label: __("Shop Category"),
			reqd: 1,
		},
		({ category }) =>
			listview.call_for_selected_items(
				`erpnext_shopware.shopware.doctype.shop_category.shop_category.${method}`,
				{
					category,
					items: listview.get_checked_items(true),
				}
			),
		title
	);
}

const item_list_settings = frappe.listview_settings["Item"];
const erpnext_onload = item_list_settings.onload;

item_list_settings.onload = (listview) => {
	erpnext_onload?.(listview);
	if (!frappe.model.can_write("Item")) {
		return;
	}
	listview.page.add_action_item(__("Add to Shop Category"), () =>
		change_shop_category(listview, __("Add to Shop Category"), "add_items")
	);
	listview.page.add_action_item(__("Remove from Shop Category"), () =>
		change_shop_category(listview, __("Remove from Shop Category"), "remove_items")
	);
};
