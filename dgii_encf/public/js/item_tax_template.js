frappe.ui.form.on("Item Tax Template", {
	company(frm) {
		refresh_dgii_tax_indicator_visibility(frm);
	},
	refresh(frm) {
		refresh_dgii_tax_indicator_visibility(frm);
	},
});

function refresh_dgii_tax_indicator_visibility(frm) {
	const company = frm.doc.company;
	frm.toggle_display("dgii_tax_indicator", false);
	if (!company) return;
	frappe.call({
		method: "dgii_encf.dgii_encf.doctype.ecf_settings.ecf_settings.get_electronic_invoicing_status",
		args: { company },
	}).then((response) => {
		if (frm.doc.company !== company) return;
		frm.toggle_display("dgii_tax_indicator", response.message?.enabled === true);
	}).catch(() => frm.toggle_display("dgii_tax_indicator", false));
}