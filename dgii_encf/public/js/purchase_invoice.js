frappe.ui.form.on("Purchase Invoice", {
	refresh(frm) {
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

		if (frm.doc.docstatus !== 1 || !frm.doc.dgii_generated_encf) {
			return;
		}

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
	},
});