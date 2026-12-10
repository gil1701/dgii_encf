function showFiscalReport606Errors(result) {
	const diagnostics = (result.validation_errors || []).map((error) => {
		const location = error.row
			? [__("Fila #{0}", [error.row]), error.ncf ? `NCF ${error.ncf}` : "", error.source_document ? `${__("Documento")} ${error.source_document}` : ""]
				.filter(Boolean).join(" — ")
			: __("Error general del reporte");
		return `<li class="margin-bottom"><strong>${frappe.utils.escape_html(String(location))}</strong><br><strong>${__("Tipo de error")}:</strong> ${frappe.utils.escape_html(String(error.category || ""))}<br>${frappe.utils.escape_html(String(error.message || ""))}<br><strong>${__("Posible solución")}:</strong> ${frappe.utils.escape_html(String(error.suggestion || ""))}</li>`;
	}).join("");
	frappe.msgprint({
		title: __("No se generó el archivo TXT 606"),
		indicator: "red",
		message: `<p>${__("Corrija los problemas indicados y vuelva a generar el reporte.")}</p><ul>${diagnostics}</ul>`,
	});
}

frappe.ui.form.on("DGII Fiscal Report 606", {
	refresh(frm) {
		if (frm.is_new() || frm.is_dirty()) return;

		frm.add_custom_button(__("Cargar facturas del período"), () => {
			frappe.confirm(
				__("Se reemplazará el detalle actual por las facturas de compra y gastos contabilizados del período. ¿Continuar?"),
				() => frappe.call({
					method: "dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report_606.dgii_fiscal_report_606.load_report_documents_606",
					args: { name: frm.doc.name },
					freeze: true,
					freeze_message: __("Cargando compras contabilizadas..."),
				}).then((response) => {
					const result = response.message || {};
					frappe.show_alert({
						message: __("606: {0} registros cargados; {1} sin NCF y {2} e-CF omitidos por estado/ambiente.", [result.loaded || 0, result.ignored || 0, result.unaccepted_ecf || 0]),
						indicator: result.ignored || result.unaccepted_ecf ? "orange" : "green",
					});
					return frm.reload_doc();
				}),
			);
		}, __("Acciones"));

		frm.add_custom_button(__("Generar archivo TXT 606"), () => {
			frappe.call({
				method: "dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report_606.dgii_fiscal_report_606.generate_report_txt_606",
				args: { name: frm.doc.name },
				freeze: true,
				freeze_message: __("Validando el formato 606 y generando el TXT..."),
			}).then((response) => {
				const result = response.message || {};
				if (result.validation_errors) {
					showFiscalReport606Errors(result);
					return;
				}
				if (result.file_url) {
					window.open(result.file_url, "_blank", "noopener");
					return frm.reload_doc();
				}
			});
		}, __("Acciones"));

		frm.add_custom_button(__("Generar PDF de revisión 606"), () => {
			frappe.call({
				method: "dgii_encf.dgii_fiscal_reports.fiscal_report_pdf.generate_review_pdf_606",
				args: { name: frm.doc.name },
				freeze: true,
				freeze_message: __("Generando el PDF privado de revisión..."),
			}).then((response) => {
				const result = response.message || {};
				if (!result.file_url) return;
				frm.reload_doc();
				const previewUrl = new URL(frappe.utils.get_url(result.file_url));
				previewUrl.searchParams.set("_", Date.now());
				window.open(previewUrl.toString(), "_blank", "noopener");
			});
		});
	},
});