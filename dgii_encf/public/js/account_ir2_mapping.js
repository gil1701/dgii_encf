function load_ir2_mapping_version(frm, clear_classification = false) {
	if (!frm.doc.dgii_ir2_account_mapping) {
		frm.__ir2_form_version = null;
		return Promise.resolve();
	}

	return frappe.db
		.get_value("DGII IR2 Account Mapping", frm.doc.dgii_ir2_account_mapping, "form_version")
		.then(({ message }) => {
			frm.__ir2_form_version = message && message.form_version;
			if (clear_classification) {
				return frm.set_value({
					dgii_ir2_annex_code: "",
					dgii_ir2_catalog_line: "",
					dgii_ir2_line_code: "",
					dgii_ir2_line_label: "",
				});
			}
		});
}

frappe.ui.form.on("Account", {
	setup(frm) {
		frm.set_query("dgii_ir2_account_mapping", () => ({
			filters: { company: frm.doc.company },
		}));
		frm.set_query("dgii_ir2_catalog_line", () => ({
			filters: {
				form_version: frm.__ir2_form_version || "__select_mapping__",
				annex_code: frm.doc.dgii_ir2_annex_code || "__select_annex__",
			},
		}));
	},
	refresh(frm) {
		load_ir2_mapping_version(frm);
	},
	dgii_ir2_account_mapping(frm) {
		load_ir2_mapping_version(frm, true);
	},
	dgii_ir2_annex_code(frm) {
		frm.set_value({
			dgii_ir2_catalog_line: "",
			dgii_ir2_line_code: "",
			dgii_ir2_line_label: "",
		});
	},
	dgii_ir2_catalog_line(frm) {
		if (!frm.doc.dgii_ir2_catalog_line) {
			return;
		}

		frappe.db
			.get_value(
				"DGII IR2 Catalog Line",
				frm.doc.dgii_ir2_catalog_line,
				["form_version", "annex_code", "line_code", "line_label"]
			)
			.then(({ message }) => {
				if (
					!message ||
					message.form_version !== frm.__ir2_form_version ||
					message.annex_code !== frm.doc.dgii_ir2_annex_code
				) {
					frm.set_value("dgii_ir2_catalog_line", "");
					frappe.msgprint(__("La partida debe pertenecer a la versión y el anexo seleccionados."));
					return;
				}
				frm.set_value({
					dgii_ir2_line_code: message.line_code,
					dgii_ir2_line_label: message.line_label,
				});
			});
	},
});