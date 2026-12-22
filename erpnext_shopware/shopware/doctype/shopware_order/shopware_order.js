// Copyright (c) 2026, ALYF GmbH and contributors
// For license information, please see license.txt

const METHODS = "erpnext_shopware.shopware.sales_order";
// the right column before a Sales Order exists: what "Create Sales Order" would build
const preview = () => __("(Preview)");
// the server has shown its message already
const shown = () => {};

frappe.dom.set_style(
	`.shopware-comparison .comparison-block th { background: var(--subtle-fg); }
	.shopware-comparison tr.differs td { background: var(--bg-red); }
	.shopware-comparison tr.differs td:first-child { box-shadow: inset 4px 0 0 var(--outline-red-5); }
	.shopware-comparison-summary.differs { color: var(--ink-red-7); font-weight: 600; }`,
	"shopware-comparison"
);

frappe.ui.form.on("Shopware Order", {
	setup(frm) {
		for (const field of ["billing_address", "shipping_address"]) {
			frm.set_query(field, () => ({
				query: "frappe.contacts.doctype.address.address.address_query",
				filters: { link_doctype: "Customer", link_name: frm.doc.customer },
			}));
		}
		frm.set_query("item_code", "items", () => ({
			filters: { disabled: 0, is_sales_item: 1 },
		}));
		// the Connections box lists the Sales Orders and Payment Entries; they come from the app only
		frm.can_make_methods = { "Sales Order": () => false, "Payment Entry": () => false };
	},

	refresh(frm) {
		frm.set_df_property("items", "cannot_add_rows", true);
		frm.set_df_property("items", "cannot_delete_rows", true);
		if (["Sales Order Created", "Confirmed", "Completed"].includes(frm.doc.status)) {
			frm.disable_save();
		} else if (frm.has_perm("write")) {
			add_buttons(frm);
		}
		if (frappe.user.has_role("System Manager")) {
			frm.add_custom_button(__("Shop Log"), () =>
				frappe.set_route("List", "Integration Request", {
					integration_request_service: "Shopware",
					reference_doctype: "Shopware Order",
					reference_docname: frm.doc.name,
				})
			);
		}
		if (frm.is_dirty()) {
			show_save_hint(frm);
		} else {
			load_comparison(frm);
		}
	},

	customer: show_save_hint,
	billing_address: show_save_hint,
	shipping_address: show_save_hint,

	create_customer(frm) {
		const dialog = new frappe.ui.Dialog({
			title: __("Create Customer"),
			fields: [
				{
					fieldname: "customer_name",
					fieldtype: "Data",
					label: __("Customer Name"),
					reqd: 1,
					default: frm.doc.company_name || `${frm.doc.first_name} ${frm.doc.last_name}`,
				},
				{
					fieldname: "customer_type",
					fieldtype: "Select",
					label: __("Customer Type"),
					options: "Company\nIndividual",
					reqd: 1,
					default: frm.doc.company_name ? "Company" : "Individual",
				},
				{
					fieldname: "customer_group",
					fieldtype: "Link",
					options: "Customer Group",
					label: __("Customer Group"),
					reqd: 1,
					default: frappe.defaults.get_default("customer_group"),
				},
				{
					fieldname: "tax_id",
					fieldtype: "Data",
					label: __("VAT ID"),
					default: (frm.doc.vat_ids || "").split(",")[0].trim(),
				},
				{
					fieldname: "tax_category",
					fieldtype: "Link",
					options: "Tax Category",
					label: __("Tax Category"),
					description: __("Decides, with the address, which tax ERPNext applies."),
				},
			],
			primary_action_label: __("Create"),
			async primary_action(values) {
				if (frm.is_dirty()) {
					await frm.save();
				}
				frappe
					.xcall(`${METHODS}.create_customer`, { name: frm.doc.name, ...values })
					.then(() => {
						dialog.hide();
						frm.reload_doc();
					})
					.catch(shown);
			},
		});
		dialog.show();
	},
});

frappe.ui.form.on("Shopware Order Item", {
	item_code: show_save_hint,
});

function add_buttons(frm) {
	if (frm.doc.status === "New") {
		frm.add_custom_button(__("Create Sales Order"), () => create_sales_order(frm).catch(shown))
			.removeClass("btn-default")
			.addClass("btn-primary");
	}
	if (["New", "Cancelled in Shop"].includes(frm.doc.status)) {
		frm.add_custom_button(__("Reject", null, "Shopware Order"), () => reject(frm));
	}
}

async function create_sales_order(frm, confirmed = false) {
	if (frm.is_dirty()) {
		await frm.save();
	}
	const result = await frappe.xcall(
		`${METHODS}.create_sales_order`,
		{ name: frm.doc.name, confirmed },
		"POST",
		{ freeze: true }
	);
	if (result.differences) {
		frappe.confirm(
			`<p>${__("ERPNext calculates differently from the shop:")}</p>
			${summary_html(result.differences)}${comparison_html(result.differences, "", preview())}
			<p>${__("Create the Sales Order with ERPNext's values?")}</p>`,
			() => create_sales_order(frm, true).catch(shown)
		);
		return;
	}
	// coming back, the form shows the new status
	await frm.reload_doc();
	frappe.set_route("Form", "Sales Order", result.sales_order);
}

function reject(frm) {
	const in_shop = frm.doc.__onload?.push_order_status
		? __("The shop order is cancelled on the next transfer and the shop informs the customer.")
		: __("Nothing changes in the shop: cancel the order there by hand.");
	const dialog = new frappe.ui.Dialog({
		title: __("Reject Shop Order"),
		fields: [
			{
				fieldtype: "HTML",
				options: `<p>${__(
					"The order is then rejected and cannot be reopened."
				)} ${in_shop} ${__("A payment is not refunded.")}</p>`,
			},
			{ fieldname: "reason", fieldtype: "Small Text", label: __("Reason"), reqd: 1 },
		],
		primary_action_label: __("Reject", null, "Shopware Order"),
		primary_action({ reason }) {
			frappe
				.xcall(`${METHODS}.reject`, { name: frm.doc.name, reason })
				.then(() => {
					dialog.hide();
					frm.reload_doc();
				})
				.catch(shown);
		},
	});
	dialog.get_primary_btn().removeClass("btn-primary").addClass("btn-danger");
	dialog.show();
}

function show_save_hint(frm) {
	frm.get_field("comparison_html").$wrapper.html(
		`<p class="text-muted">${__("Save to update the comparison.")}</p>`
	);
}

async function load_comparison(frm) {
	const name = frm.doc.name;
	const { rows, basis, reasons, suggestions, warnings, sales_order } = await frappe.xcall(
		`${METHODS}.get_comparison`,
		{ name },
		"GET"
	);
	// the form may show another order or unsaved changes by now
	if (frm.doc.name !== name || frm.is_dirty()) {
		return;
	}
	if (warnings.length) {
		frm.dashboard.set_headline_alert(
			warnings.map(frappe.utils.escape_html).join("<br>"),
			"orange"
		);
	}
	render_suggestions(frm, suggestions);
	frm.get_field("comparison_html").$wrapper.html(
		sales_order_html(sales_order) +
			summary_html(rows) +
			reasons_html(reasons) +
			comparison_html(rows, basis, sales_order?.name || (frm.doc.customer ? preview() : ""))
	);
}

function sales_order_html(sales_order) {
	if (!sales_order) {
		return "";
	}
	const link = frappe.utils.get_form_link("Sales Order", sales_order.name, true);
	return `<p>${__("Sales Order")}: ${link} · ${frappe.utils.escape_html(
		sales_order.status
	)}</p>`;
}

function render_suggestions(frm, suggestions) {
	const wrapper = frm.get_field("customer_suggestions").$wrapper.empty();
	if (!suggestions.length) {
		return;
	}
	wrapper.append(`<p class="text-muted small">${__("Customers with this e-mail address:")}</p>`);
	for (const customer of suggestions) {
		$(`<button class="btn btn-xs btn-default mr-2 mb-2"></button>`)
			.text(`${customer.customer_name} (${customer.name})`)
			.on("click", () => frm.set_value("customer", customer.name).then(() => frm.save()))
			.appendTo(wrapper);
	}
}

function reasons_html(reasons) {
	if (!reasons.length) {
		return "";
	}
	const items = reasons.map((reason) => `<li>${frappe.utils.escape_html(reason)}</li>`).join("");
	return `<div class="alert alert-warning">${__(
		"No Sales Order can be created yet:"
	)}<ul class="mb-0">${items}</ul></div>`;
}

function comparison_html(rows, basis, sales_order) {
	const cell = (value) => frappe.utils.escape_html(value).replace(/\n/g, "<br>");
	let block;
	let body = "";
	for (const row of rows) {
		if (row.block !== block) {
			block = row.block;
			body += `<tr class="comparison-block"><th colspan="3">${cell(block)}</th></tr>`;
		}
		body += `<tr class="${row.differs ? "differs" : ""}">
			<td>${cell(row.label)}</td>
			<td>${cell(row.shop)}</td>
			<td>${cell(row.erpnext)}</td>
		</tr>`;
	}
	const shop = "Shopware";
	const caption = basis
		? `<p class="text-muted small">${frappe.utils.escape_html(basis)}</p>`
		: "";
	return `${caption}
	<table class="table table-bordered table-sm shopware-comparison">
		<thead><tr>
			<th style="width: 20%"></th>
			<th style="width: 40%">${shop}</th>
			<th style="width: 40%">${__("Sales Order")} ${frappe.utils.escape_html(sales_order)}</th>
		</tr></thead>
		<tbody>${body}</tbody>
	</table>`;
}

function summary_html(rows) {
	// without a Customer there is nothing to compare yet
	if (!rows.some((row) => row.erpnext)) {
		return "";
	}
	const labels = rows.filter((row) => row.differs).map((row) => row.label);
	if (!labels.length) {
		return `<p class="shopware-comparison-summary">${__("No differences.")}</p>`;
	}
	const text =
		labels.length === 1
			? __("1 difference: {0}", [labels[0]])
			: __("{0} differences: {1}", [labels.length, labels.join(", ")]);
	return `<p class="shopware-comparison-summary differs">${frappe.utils.escape_html(text)}</p>`;
}
