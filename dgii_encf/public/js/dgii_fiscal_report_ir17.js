frappe.ui.form.on("DGII Fiscal Report IR17", {
	refresh(frm) {
		if (frm.is_new()) return;

		frm.add_custom_button(__("Obtener facturas y pagos del período"), () => {
			frappe.call({
				method: "dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report_ir17.dgii_fiscal_report_ir17.load_ir17_period_sources",
				args: { name: frm.doc.name },
				freeze: true,
				freeze_message: __("Cargando facturas y pagos clasificados…"),
				callback: (response) => {
					if (!response.message) return;
					frm.reload_doc();
					frappe.show_alert({
						message: __(
							"Cargadas {0} facturas y {1} asignaciones de pago clasificadas. Omitidas: {2} facturas sin clasificación, {3} pagos sin método y {4} e-CF no aceptados.",
							[
								response.message.invoice_records,
								response.message.payment_records,
								response.message.unclassified_invoices,
								response.message.unclassified_payments,
								response.message.unaccepted_ecf,
							],
						),
						type: "info",
					});
				},
			});
		}, __("Acciones"));

		frm.add_custom_button(__("Generar PDF privado"), () => {
			frappe.call({
				method: "dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report_ir17.dgii_fiscal_report_ir17.generate_ir17_workpaper_pdf",
				args: { name: frm.doc.name },
				freeze: true,
				freeze_message: __("Generando el papel de trabajo PDF…"),
				callback: (response) => {
					if (!response.message || !response.message.file_url) return;
					frm.reload_doc();
					window.open(frappe.utils.get_url(response.message.file_url), "_blank");
				},
			});
		}, __("Acciones"));
	},
});