const IR2_FIELDS = [
	"dgii_ir2_section",
	"dgii_ir2_account_mapping",
	"dgii_ir2_catalog_line",
	"dgii_ir2_annex_code",
	"dgii_ir2_line_code",
	"dgii_ir2_line_label",
];
const IR1_FIELDS = [
	"dgii_ir1_section",
	"dgii_ir1_account_mapping",
	"dgii_ir1_annex_code",
	"dgii_ir1_catalog_line",
	"dgii_ir1_line_code",
	"dgii_ir1_line_label",
];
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

function get_ir1_catalog_filters(version, annex) {
	const filters = {
		form_version: version || "__select_mapping__",
		annex_code: annex || "__select_annex__",
	};
	const calculatedLines = IR1_FORMULA_LINES[version]?.[annex] || [];
	if (calculatedLines.length) filters.line_code = ["not in", calculatedLines];
	return filters;
}

function toggle_ir2_fields(frm, visible) {
	IR2_FIELDS.forEach((fieldname) => frm.toggle_display(fieldname, visible));
}

function toggle_ir1_fields(frm, visible) {
	IR1_FIELDS.forEach((fieldname) => frm.toggle_display(fieldname, visible));
}

function load_ir1_mapping_version(frm) {
	const mapping = frm.doc.dgii_ir1_account_mapping;
	if (!mapping) {
		frm.__ir1_form_version = null;
		return Promise.resolve();
	}

	return frappe.db
		.get_value("DGII IR1 Account Mapping", mapping, ["catalog_version", "form_version"])
		.then(({ message }) => {
			if (mapping === frm.doc.dgii_ir1_account_mapping) {
				frm.__ir1_form_version = message && (message.catalog_version || message.form_version);
			}
		});
}

function update_account_mapping_options(frm) {
	const company = frm.doc.company;
	const request = (frm.__account_mapping_request || 0) + 1;
	frm.__account_mapping_request = request;
	frm.remove_custom_button(__("Mapeo de cuentas IR-1"), __("Reportes Fiscales"));
	toggle_ir2_fields(frm, false);
	toggle_ir1_fields(frm, false);

	if (!company || frm.doc.is_group) {
		return;
	}

	return frappe.db
		.get_value("Company", company, "tax_id")
		.then(({ message }) => {
			if (request !== frm.__account_mapping_request || company !== frm.doc.company) {
				return;
			}

			const identifier = String((message && message.tax_id) || "").replace(/[\s.-]/g, "");
			if (/^\d{11}$/.test(identifier)) {
				toggle_ir1_fields(frm, true);
			} else if (/^\d{9}$/.test(identifier)) {
				toggle_ir2_fields(frm, true);
			}
		});
}

function load_ir1_mapping_line(frm) {
	const mapping = frm.doc.dgii_ir1_account_mapping;
	const account = frm.doc.name;
	const request = (frm.__ir1_mapping_request || 0) + 1;
	frm.__ir1_mapping_request = request;

	const clear = frm.set_value({
		dgii_ir1_annex_code: "",
		dgii_ir1_catalog_line: "",
		dgii_ir1_line_code: "",
		dgii_ir1_line_label: "",
	});
	if (!mapping || !account || frm.is_new()) {
		return Promise.resolve(clear).then(() => load_ir1_mapping_version(frm));
	}

	return Promise.resolve(clear)
		.then(() => load_ir1_mapping_version(frm))
		.then(() =>
			frappe.db.get_list("DGII IR1 Account Mapping Line", {
				filters: { parent: mapping, account },
				fields: ["annex_code", "line_catalog", "line_code", "line_label"],
				limit: 1,
			})
		)
		.then((rows) => {
			if (request !== frm.__ir1_mapping_request || mapping !== frm.doc.dgii_ir1_account_mapping) {
				return;
			}
			const row = rows && rows[0];
			if (row) {
				frm.__setting_ir1_mapping_line = true;
				return frm
					.set_value({
						dgii_ir1_annex_code: row.annex_code,
						dgii_ir1_catalog_line: row.line_catalog,
						dgii_ir1_line_code: row.line_code,
						dgii_ir1_line_label: row.line_label,
					})
					.then(() => {
						frm.__setting_ir1_mapping_line = false;
					})
					.catch((error) => {
						frm.__setting_ir1_mapping_line = false;
						throw error;
					});
			}
		});
}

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
		frm.set_query("dgii_ir1_account_mapping", () => ({
			filters: { company: frm.doc.company || "__select_company__" },
		}));
		frm.set_query("dgii_ir1_catalog_line", () => ({
			filters: get_ir1_catalog_filters(frm.__ir1_form_version, frm.doc.dgii_ir1_annex_code),
		}));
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
		load_ir1_mapping_version(frm);
		update_account_mapping_options(frm);
	},
	company(frm) {
		update_account_mapping_options(frm);
	},
	is_group(frm) {
		update_account_mapping_options(frm);
	},
	dgii_ir2_account_mapping(frm) {
		load_ir2_mapping_version(frm, true);
	},
	dgii_ir1_account_mapping(frm) {
		load_ir1_mapping_line(frm);
	},
	dgii_ir1_annex_code(frm) {
		if (frm.__setting_ir1_mapping_line) {
			return;
		}
		return frm.set_value({
			dgii_ir1_catalog_line: "",
			dgii_ir1_line_code: "",
			dgii_ir1_line_label: "",
		});
	},
	dgii_ir1_catalog_line(frm) {
		if (frm.__setting_ir1_mapping_line) {
			return;
		}
		if (!frm.doc.dgii_ir1_catalog_line) {
			return frm.set_value({ dgii_ir1_line_code: "", dgii_ir1_line_label: "" });
		}

		return frappe.db
			.get_value(
				"DGII IR1 Catalog Line",
				frm.doc.dgii_ir1_catalog_line,
				["form_version", "annex_code", "line_code", "line_label"]
			)
			.then(({ message }) => {
				if (
					!message ||
					message.form_version !== frm.__ir1_form_version ||
					message.annex_code !== frm.doc.dgii_ir1_annex_code
				) {
					frm.set_value("dgii_ir1_catalog_line", "");
					frappe.msgprint(__("La partida debe pertenecer a la versión y el anexo seleccionados."));
					return;
				}
				return frm.set_value({
					dgii_ir1_line_code: message.line_code,
					dgii_ir1_line_label: message.line_label,
				});
			});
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