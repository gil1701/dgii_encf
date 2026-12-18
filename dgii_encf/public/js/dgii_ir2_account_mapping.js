frappe.ui.form.on("DGII IR2 Account Mapping", {
	setup(frm) {
		frm.set_query("account", "accounts", () => ({
			filters: {
				company: frm.doc.company,
				is_group: 0,
			},
		}));
		frm.set_query("line_catalog", "accounts", (doc, cdt, cdn) => {
			const row = locals[cdt][cdn];
			return {
				filters: {
					form_version: doc.catalog_version || doc.form_version || "__unsupported__",
					annex_code: row.annex_code || "__select_annex__",
				},
			};
		});
	},
});

frappe.ui.form.on("DGII IR2 Account Mapping Line", {
	annex_code(frm, cdt, cdn) {
		frappe.model.set_value(cdt, cdn, "line_catalog", "");
		frappe.model.set_value(cdt, cdn, "line_code", "");
		frappe.model.set_value(cdt, cdn, "line_label", "");
	},
	line_catalog(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		if (!row.line_catalog) {
			return;
		}

		frappe.db
			.get_value("DGII IR2 Catalog Line", row.line_catalog, ["form_version", "annex_code", "line_code", "line_label"])
			.then(({ message }) => {
				if (
					!message ||
					message.form_version !== (frm.doc.catalog_version || frm.doc.form_version) ||
					message.annex_code !== row.annex_code
				) {
					frappe.model.set_value(cdt, cdn, "line_catalog", "");
					frappe.model.set_value(cdt, cdn, "line_code", "");
					frappe.model.set_value(cdt, cdn, "line_label", "");
					frappe.msgprint(__("La partida debe pertenecer a la versión y el anexo seleccionados."));
					return;
				}
				frappe.model.set_value(cdt, cdn, "line_code", message.line_code);
				frappe.model.set_value(cdt, cdn, "line_label", message.line_label);
			});
	},
});