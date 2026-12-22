// A cell saves when it changes; a Text Editor's cell opens the dialog the form's globe opens.

frappe.pages["shopware-translation-overview"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Shopware Translation Overview"),
		single_column: true,
	});
	new TranslationOverview(page);
};

class TranslationOverview {
	constructor(page) {
		this.can_write = frappe.model.can_write("Shopware Translation");
		// a Data filter also reports a change when it loses focus, which would redraw the rows
		// under an open dialog
		const refresh = () => {
			const values = JSON.stringify(this.values());
			if (values !== this.loaded) {
				this.loaded = values;
				this.load(0);
			}
		};
		this.filters = {
			doctype: page.add_field({
				fieldname: "doctype",
				label: __("DocType"),
				fieldtype: "Select",
				change: () => {
					this.set_field_options();
					refresh();
				},
			}),
			fieldname: page.add_field({
				fieldname: "fieldname",
				label: __("Field"),
				fieldtype: "Select",
				change: refresh,
			}),
			search: page.add_field({
				fieldname: "search",
				label: __("Document"),
				fieldtype: "Data",
				change: refresh,
			}),
			missing: page.add_field({
				fieldname: "missing",
				label: __("Translation Missing"),
				fieldtype: "Select",
				change: refresh,
			}),
		};
		this.$table = $(`<table class="table table-bordered table-sm">`).appendTo(
			$(`<div class="translation-overview">`).appendTo(page.main)
		);
		this.$more = $(`<button class="btn btn-default btn-sm">${__("Load More")}</button>`)
			.appendTo(page.main)
			.on("click", () => this.load(this.count))
			.hide();
		refresh();
	}

	async load(start) {
		// a slower answer to an older filter must not overwrite this one
		const call = (this.call = {});
		const response = await frappe.xcall(
			"erpnext_shopware.shopware.translation_overview.get_texts",
			{
				...this.values(),
				start,
			}
		);
		if (call !== this.call) {
			return;
		}
		if (!this.languages) {
			this.setup(response);
		}
		if (!start) {
			this.render_head();
		}
		const $body = this.$table.find("tbody");
		for (const row of response.rows) {
			$body.append(this.render_row(row));
		}
		if (!response.rows.length && !start) {
			$body.append(
				`<tr><td colspan="${3 + this.languages.length}" class="text-muted">
					${__("No texts match the filters.")}
				</td></tr>`
			);
		}
		this.count = start + response.rows.length;
		this.$more.toggle(response.has_more);
	}

	values() {
		return Object.fromEntries(
			Object.entries(this.filters).map(([key, control]) => [key, control.get_value()])
		);
	}

	setup({ languages, fields }) {
		this.languages = languages;
		this.fields = fields;
		const doctypes = [...new Set(fields.map((field) => field.doctype))];
		this.filters.doctype.df.options = [
			"",
			...doctypes.map((doctype) => ({ label: __(doctype), value: doctype })),
		];
		this.filters.doctype.refresh();
		this.filters.missing.df.options = [
			"",
			{ label: __("Missing in Any Language"), value: "any" },
			...languages.map((language) => ({
				label: __("Missing in {0}", [language.toUpperCase()]),
				value: language,
			})),
		];
		this.filters.missing.refresh();
	}

	set_field_options() {
		const doctype = this.filters.doctype.get_value();
		this.filters.fieldname.df.options = [
			"",
			...this.fields
				.filter((field) => field.doctype === doctype)
				.map((field) => ({ label: field.label, value: field.fieldname })),
		];
		this.filters.fieldname.set_value("");
		this.filters.fieldname.refresh();
	}

	// keep 200px in step with the stylesheet's sticky left
	render_head() {
		const languages = this.languages.map(
			(language) => `<th>${frappe.utils.escape_html(language.toUpperCase())}</th>`
		);
		this.$table.css("min-width", `${200 + 140 + 240 * (1 + this.languages.length)}px`).html(`
			<colgroup>
				<col style="width: 200px"><col style="width: 140px">
				${"<col>".repeat(1 + this.languages.length)}
			</colgroup>
			<thead><tr>
				<th>${__("Document")}</th>
				<th>${__("Field")}</th>
				<th>${__("Source Text")}</th>
				${languages.join("")}
			</tr></thead>
			<tbody></tbody>
		`);
	}

	render_row(row) {
		const escape = frappe.utils.escape_html;
		const title =
			row.title && row.title !== row.document
				? `<div class="text-muted small">${escape(row.title)}</div>`
				: "";
		const $row = $(`<tr>
			<td>
				<div class="text-muted small">${escape(__(row.doctype))}</div>
				<a href="${frappe.utils.get_form_link(row.doctype, row.document)}">
					${escape(row.document)}
				</a>
				${title}
			</td>
			<td>${escape(row.label)}</td>
			<td style="white-space: pre-wrap">${escape(row.source_text || "")}</td>
		</tr>`);
		for (const language of this.languages) {
			$("<td>").append(this.render_cell(row, language, $row)).appendTo($row);
		}
		return $row;
	}

	render_cell(row, language, $row) {
		const text = row.translations[language] || "";
		if (row.fieldtype === "Text Editor") {
			return $(`<a style="white-space: pre-wrap; text-decoration: underline dotted">`)
				.text(text || __("Add"))
				.on("click", () => this.edit_text(row, $row));
		}
		if (!this.can_write) {
			return $(`<span style="white-space: pre-wrap">`).text(text);
		}
		// the shop's limit for a text of one line, as in the dialog
		const $input =
			row.fieldtype === "Data"
				? $(`<input class="form-control input-xs" maxlength="255">`)
				: $(`<textarea class="form-control input-xs" rows="2">`);
		return $input.val(text).on("change", () => this.save(row, language, $input.val()));
	}

	save(row, language, translation) {
		const { reference_doctype, reference_name, fieldname } = row;
		// one after the other: of two edits of a cell the later one must arrive last
		this.saving = (this.saving || Promise.resolve())
			.catch(() => {})
			.then(() =>
				frappe.xcall("erpnext_shopware.shopware.translation.save_rows", {
					doctype: row.doctype,
					name: row.document,
					rows: [
						{ reference_doctype, reference_name, fieldname, language, translation },
					],
				})
			)
			.then(() => frappe.show_alert({ message: __("Saved"), indicator: "green" }));
	}

	async edit_text(row, $row) {
		await frappe.model.with_doctype(row.doctype);
		const { message } = await frappe.db.get_value(row.doctype, row.document, row.fieldname);
		const doc = { doctype: row.doctype, name: row.document, ...message };
		erpnext_shopware.shopware_translations.edit_field(doc, row.fieldname, (values) => {
			for (const language of this.languages) {
				const text = frappe.utils.html2text(values[language] || "").trim();
				row.translations[language] = text.length > 140 ? `${text.slice(0, 138)} …` : text;
			}
			$row.replaceWith(this.render_row(row));
		});
	}
}
