frappe.ui.form.on("Purchase Invoice", {
	company(frm) {
		refresh_purchase_invoice_ecf_controls(frm);
	},
	refresh(frm) {
		refresh_purchase_invoice_ecf_controls(frm);
	},
});

function refresh_purchase_invoice_ecf_controls(frm) {
	const company = frm.doc.company;
	const has_ecf_record = Boolean(frm.doc.dgii_received_document || frm.doc.dgii_generated_encf || frm.doc.dgii_encf);
	const fields = [
		"dgii_ecf_type",
		"dgii_encf",
		"dgii_received_document",
		"dgii_received_ecf_total",
		"dgii_received_ecf_itbis",
		"dgii_supplier_created_from_ecf",
		"dgii_generate_ecf_type",
		"dgii_generated_encf",
	];
	frm.toggle_display(fields, has_ecf_record);
	frappe.call({
		method: "dgii_encf.dgii_encf.doctype.ecf_settings.ecf_settings.get_electronic_invoicing_status",
		args: { company },
	}).then((response) => {
		if (frm.doc.company !== company) return;
		const enabled = response.message?.enabled !== false;
		frm._dgii_electronic_invoicing_enabled = enabled;
		frm.toggle_display(fields, enabled || has_ecf_record);
		fields.forEach((fieldname) => {
			frm.set_df_property(fieldname, "read_only", !enabled || frm.doc.docstatus !== 0);
		});
		if (frm.doc.dgii_supplier_created_from_ecf) {
			frm.set_intro(
				__("Este proveedor fue creado desde los datos del e-CF recibido. Verifica el RNC/cédula, la razón social y los datos comerciales antes de contabilizar la factura."),
				"yellow"
			);
		}
		if (frm.doc.dgii_received_document) {
			frm.add_custom_button(__("Abrir e-CF recibido"), () => {
				frappe.set_route("Form", "ECF Received Document", frm.doc.dgii_received_document);
			}, __("e-CF"));
		}
		if (frm.doc.docstatus === 1 && frm.doc.dgii_generated_encf) {
			frm.add_custom_button(__("Abrir e-CF"), () => {
				frappe.db
					.get_value("ECF Document", { purchase_invoice: frm.doc.name }, "name")
					.then((response) => {
						const name = response.message && response.message.name;
						if (!name) {
							frappe.msgprint(__("No se encontró un e-CF generado asociado a esta factura."));
							return;
						}
						frappe.set_route("Form", "ECF Document", name);
					});
			}, __("e-CF"));
		}
	});
}