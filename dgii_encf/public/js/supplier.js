frappe.ui.form.on("Supplier", {
	refresh(frm) {
		const dgiiFields = ["dgii_not_registered", "dgii_commercial_approval_url", "dgii_commercial_approval_token"];
		const supplierName = frm.doc.name;
		frm.toggle_display(dgiiFields, false);
		frappe.call({
			method: "dgii_encf.dgii_encf.doctype.ecf_settings.ecf_settings.get_electronic_invoicing_status",
		}).then((response) => {
			if (frm.doc.name !== supplierName) return;
			frm.toggle_display(dgiiFields, response.message?.enabled === true);
		}, () => {
			if (frm.doc.name === supplierName) frm.toggle_display(dgiiFields, false);
		});
	},
});