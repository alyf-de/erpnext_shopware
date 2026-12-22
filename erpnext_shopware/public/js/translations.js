// A globe beside each translated field's label, and with `table` beside the table's, opens the
// Shopware Translations. `edit_field` serves the page Shopware Translation Overview too.

frappe.provide("erpnext_shopware.shopware_translations");

function rows_of(frm, table, rows) {
	const own = new Map(frm.doc[table].map((row) => [row.name, row]));
	return rows
		.filter((row) => own.has(row.reference_name))
		.map((row) => {
			const source = own.get(row.reference_name);
			// an image has two texts, and both may be empty: name them by row, file and field
			if (!source.image) {
				return row;
			}
			const df = frappe.meta.get_docfield(row.reference_doctype, row.fieldname);
			const label = __("Row {0}, {1}: {2}", [
				source.idx,
				// the dialog's grid shows the label as HTML
				frappe.utils.escape_html(source.image.split("/").pop()),
				__(df.label, null, df.parent),
			]);
			return { ...row, label };
		});
}

function pivot(rows) {
	const languages = [...new Set(rows.map((row) => row.language))];
	const texts = new Map();
	for (const { language, translation, ...text } of rows) {
		const key = [text.reference_doctype, text.reference_name, text.fieldname].join("|");
		if (!texts.has(key)) {
			texts.set(key, text);
		}
		texts.get(key)[language] = translation;
	}
	return { languages, texts: [...texts.values()] };
}

// loads the rows again: the globe's can be old, and the grid writes into the objects it is given
async function edit(frm, table) {
	const args = { doctype: frm.doc.doctype, name: frm.doc.name };
	const all_rows = await frappe.xcall("erpnext_shopware.shopware.translation.get_rows", args);
	const rows = rows_of(frm, table, all_rows);
	const { languages, texts } = pivot(rows);
	const labelled = texts.some((text) => text.label);
	const read_only = !frappe.model.can_write("Shopware Translation");
	const label_column = {
		fieldname: "label",
		label: __("Text"),
		fieldtype: "Data",
		read_only: 1,
		in_list_view: 1,
		columns: 3,
	};
	const dialog = new frappe.ui.Dialog({
		title: __("Shopware Translations"),
		size: "large",
		fields: [
			{
				fieldname: "texts",
				fieldtype: "Table",
				cannot_add_rows: true,
				cannot_delete_rows: true,
				in_place_edit: true,
				data: texts,
				fields: [
					...(labelled ? [label_column] : []),
					{
						fieldname: "source_text",
						label: __("Source Text"),
						fieldtype: "Data",
						read_only: 1,
						in_list_view: 1,
						columns: labelled ? 3 : 4,
					},
					...languages.map((language) => ({
						fieldname: language,
						label: language.toUpperCase(),
						fieldtype: "Data",
						in_list_view: 1,
						columns: Math.max(1, Math.floor((labelled ? 4 : 6) / languages.length)),
						read_only,
					})),
				],
			},
		],
	});
	dialog.show();
	if (!read_only) {
		dialog.set_primary_action(__("Save"), (values) => {
			const rows = values.texts.flatMap((text) =>
				languages.map((language) => ({
					reference_doctype: text.reference_doctype,
					reference_name: text.reference_name,
					fieldname: text.fieldname,
					language,
					translation: text[language],
				}))
			);
			frappe
				.xcall("erpnext_shopware.shopware.translation.save_rows", { ...args, rows })
				.then(() => {
					dialog.hide();
					frappe.show_alert({ message: __("Saved"), indicator: "green" });
					erpnext_shopware.shopware_translations.setup_fields(frm, table);
				});
		});
	}
}

function globe(languages) {
	return $(`<a class="shopware-translation-button no-decoration text-muted"
		title="${frappe.utils.escape_html(__("Shopware Translations"))}">
		${frappe.utils.icon("globe", "sm")}
		${frappe.utils.escape_html(languages.join(" "))}
	</a>`);
}

erpnext_shopware.shopware_translations.setup_fields = function (frm, table) {
	const remove = () => $(frm.wrapper).find(".shopware-translation-button").remove();
	remove();
	// only the latest call draws: an answer can come late, also one for a record the form has left
	frm.shopware_translations_call = (frm.shopware_translations_call || 0) + 1;
	const call = frm.shopware_translations_call;
	if (frm.is_new()) {
		return;
	}
	const args = { doctype: frm.doc.doctype, name: frm.doc.name };
	frappe.xcall("erpnext_shopware.shopware.translation.get_rows", args).then((rows) => {
		if (call !== frm.shopware_translations_call) {
			return;
		}
		const translated = new Map();
		for (const row of own_rows(frm.doc, rows)) {
			if (!translated.has(row.fieldname)) {
				translated.set(row.fieldname, []);
			}
			if (row.translation) {
				translated.get(row.fieldname).push(row.language);
			}
		}
		for (const [fieldname, languages] of translated) {
			globe(languages)
				.appendTo(frm.get_field(fieldname).$wrapper.find(".clearfix"))
				.on("click", () =>
					edit_field(frm.doc, fieldname, () =>
						erpnext_shopware.shopware_translations.setup_fields(frm, table)
					)
				);
		}
		if (!table) {
			return;
		}
		const { languages, texts } = pivot(rows_of(frm, table, rows));
		if (!texts.length) {
			return;
		}
		const with_source = texts.filter((text) => text.source_text);
		const complete = languages.filter(
			(language) => with_source.length && with_source.every((text) => text[language])
		);
		globe(complete)
			.insertAfter(frm.get_field(table).$wrapper.find(".control-label").first())
			.on("click", () => edit(frm, table));
	});
};

function own_rows(doc, rows) {
	return rows.filter(
		(row) => row.reference_doctype === doc.doctype && row.reference_name === doc.name
	);
}

// `doc`: doctype, name and the field's text, of a DocType whose meta is loaded; `after_save` gets
// the values by language. Loads the rows again, like `edit`: the globe's can be old
async function edit_field(doc, fieldname, after_save) {
	const args = { doctype: doc.doctype, name: doc.name };
	const rows = own_rows(
		doc,
		await frappe.xcall("erpnext_shopware.shopware.translation.get_rows", args)
	).filter((row) => row.fieldname === fieldname);
	const df = frappe.meta.get_docfield(doc.doctype, fieldname);
	const read_only = !frappe.model.can_write("Shopware Translation");
	const dialog = new frappe.ui.Dialog({
		title: __("Shopware Translations: {0}", [__(df.label, null, df.parent)]),
		size: df.fieldtype === "Text Editor" ? "large" : "",
		fields: [
			{
				fieldname: "source_text",
				label: __("Source Text"),
				fieldtype: df.fieldtype,
				read_only: 1,
			},
			...rows.map((row) => ({
				fieldname: row.language,
				label: frappe.utils.escape_html(row.language.toUpperCase()),
				fieldtype: df.fieldtype,
				// the shop's limit for a text of one line; a Data input stops at 140 otherwise
				length: 255,
				read_only,
			})),
		],
	});
	if (df.fieldtype === "Text Editor") {
		// a read-only Text Editor has no editor, and focusing it throws
		dialog.focus_on_first_input = () => {};
	}
	await dialog.set_values({
		source_text: doc[fieldname],
		...Object.fromEntries(rows.map((row) => [row.language, row.translation])),
	});
	// what the inputs return untouched: the editor rewraps the HTML it is given
	const loaded = dialog.get_values(true);
	dialog.show();
	if (!read_only) {
		dialog.set_primary_action(__("Save"), (values) => {
			const changed = rows
				.filter((row) => values[row.language] !== loaded[row.language])
				.map((row) => ({ ...row, translation: values[row.language] }));
			frappe
				.xcall("erpnext_shopware.shopware.translation.save_rows", {
					...args,
					rows: changed,
				})
				.then(() => {
					dialog.hide();
					frappe.show_alert({ message: __("Saved"), indicator: "green" });
					after_save(values);
				});
		});
	}
}

erpnext_shopware.shopware_translations.edit_field = edit_field;
