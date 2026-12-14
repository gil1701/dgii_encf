frappe.ui.form.on("ECF Minor Expense", {
	company(frm) {
		refresh_ecf_fields_visibility(frm);
	},
	setup(frm) {
		frm.set_query("payment_account", () => ({
			filters: {
				company: frm.doc.company,
				is_group: 0,
				disabled: 0,
				root_type: ["in", ["Asset", "Liability"]],
				account_currency: "DOP",
			},
		}));

		frm.set_query("expense_account", "items", () => ({
			filters: {
				company: frm.doc.company,
				is_group: 0,
				disabled: 0,
				root_type: "Expense",
				account_currency: "DOP",
			},
		}));

		frm.set_query("cost_center", "items", () => ({
			filters: {
				company: frm.doc.company,
				is_group: 0,
				disabled: 0,
			},
		}));
	},
	refresh(frm) {
		refresh_ecf_fields_visibility(frm);
	},
});

function refresh_ecf_fields_visibility(frm) {
	const company = frm.doc.company;
	const has_ecf_record = Boolean(frm.doc.dgii_encf);
	const fields = ["section_break_ecf", "dgii_ecf_type", "dgii_encf"];
	frm.toggle_display(fields, has_ecf_record);
	frm.set_df_property("dgii_ecf_type", "read_only", true);
	if (!company) return;
	frappe.call({
		method: "dgii_encf.dgii_encf.doctype.ecf_settings.ecf_settings.get_electronic_invoicing_status",
		args: { company },
	}).then((response) => {
		if (frm.doc.company !== company) return;
		const enabled = response.message?.enabled === true;
		frm.toggle_display(fields, enabled || has_ecf_record);
		frm.set_df_property("dgii_ecf_type", "read_only", !enabled || Boolean(frm.doc.docstatus));
	}).catch(() => frm.toggle_display(fields, has_ecf_record));
}