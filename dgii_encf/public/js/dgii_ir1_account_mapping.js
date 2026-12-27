const IR1_FORMULA_LINES = {
	"IR-1-2018": {
		IRA: ["17", "21", "28"],
		IRB: ["14", "20", "27", "36", "45", "51", "55", "63", "66", "67"],
	},
	"IR-1-2017": {
		IRA: ["17", "21", "28"],
		IRB: ["9", "14", "15", "21", "28", "37", "46", "52", "56", "64", "68", "69"],
	},
};

function get_ir1_line_filters(version, annex) {
	const filters = {
		form_version: version || "__unsupported__",
		annex_code: annex || "__select_annex__",
	};
	const calculatedLines = IR1_FORMULA_LINES[version]?.[annex] || [];
	if (calculatedLines.length) filters.line_code = ["not in", calculatedLines];
	return filters;
}

frappe.ui.form.on("DGII IR1 Account Mapping", {
	setup(frm) {
		frm.set_query("account", "accounts", () => ({
			filters: {
				company: frm.doc.company || "__select_company__",
				is_group: 0,
			},
		}));
		frm.set_query("line_catalog", "accounts", (doc, cdt, cdn) => {
			const row = locals[cdt][cdn];
			return {
				filters: get_ir1_line_filters(doc.catalog_version || doc.form_version, row.annex_code),
			};
		});
	},
});

frappe.ui.form.on("DGII IR1 Account Mapping Line", {
	annex_code(frm, cdt, cdn) {
		frappe.model.set_value(cdt, cdn, "line_catalog", "");
		frappe.model.set_value(cdt, cdn, "line_code", "");
		frappe.model.set_value(cdt, cdn, "line_label", "");
	},
	line_catalog(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		if (!row.line_catalog) {
			frappe.model.set_value(cdt, cdn, "line_code", "");
			frappe.model.set_value(cdt, cdn, "line_label", "");
			return;
		}

		const selectedLine = row.line_catalog;
		const selectedVersion = frm.doc.catalog_version || frm.doc.form_version;
		const selectedAnnex = row.annex_code;
		frappe.db
			.get_value("DGII IR1 Catalog Line", selectedLine, ["form_version", "annex_code", "line_code", "line_label"])
			.then(({ message }) => {
				if (
					!message ||
					message.form_version !== selectedVersion ||
					message.annex_code !== selectedAnnex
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