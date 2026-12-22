// "Duplicate" copies the link to the shop order, which may have only one Sales Order; an
// amendment keeps it. The server refuses a second one either way.
frappe.ui.form.on("Sales Order", {
	refresh(frm) {
		// the shop's prices carry its discounts; the server ticks it again on every save
		frm.set_df_property(
			"ignore_pricing_rule",
			"read_only",
			frm.doc.custom_shopware_order ? 1 : 0
		);
	},

	onload(frm) {
		if (frm.is_new() && frm.doc.custom_shopware_order && !frm.doc.amended_from) {
			// directly: ERPNext's handler would apply the Pricing Rules before the form is set up
			frm.doc.ignore_pricing_rule = 0;
			frm.set_value({ custom_shopware_order: null, po_no: null, po_date: null });
		}
	},

	// what differs from the shop order is submitted knowingly
	before_submit(frm) {
		if (!frm.doc.custom_shopware_order) {
			return;
		}
		return frappe
			.xcall("erpnext_shopware.shopware.sales_order.get_differences", {
				sales_order: frm.doc.name,
			})
			.then((rows) => rows.length && confirm_differences(frm, rows));
	},
});

function confirm_differences(frm, rows) {
	const cell = (value) => frappe.utils.escape_html(value).replace(/\n/g, "<br>");
	const body = rows
		.map(
			(row) => `<tr>
				<td>${cell(`${row.block}: ${row.label}`)}</td>
				<td>${cell(row.shop)}</td>
				<td>${cell(row.erpnext)}</td>
			</tr>`
		)
		.join("");
	const message = `<p>${__("The Sales Order differs from Shopware Order {0}:", [
		frm.doc.custom_shopware_order,
	])}</p>
		<table class="table table-bordered table-sm">
			<thead><tr><th></th><th>Shopware</th><th>${__("Sales Order")}</th></tr></thead>
			<tbody>${body}</tbody>
		</table>
		<p>${__("Submit anyway?")}</p>`;
	// a "No" or a closed dialog stops the submission
	return new Promise((resolve) =>
		frappe.confirm(message, resolve, () => {
			frappe.validated = false;
			resolve();
		})
	);
}
