function showFiscalReport607Errors(result) {
	const diagnostics = (result.validation_errors || []).map((error) => {
		const location = error.row
			? [__("Fila #{0}", [error.row]), error.ncf ? `NCF ${error.ncf}` : "", error.source_document ? `${__("Documento")} ${error.source_document}` : ""]
				.filter(Boolean).join(" — ")
			: __("Error general del reporte");
		return `<li class="margin-bottom"><strong>${frappe.utils.escape_html(String(location))}</strong><br><strong>${__("Tipo de error")}:</strong> ${frappe.utils.escape_html(String(error.category || ""))}<br>${frappe.utils.escape_html(String(error.message || ""))}<br><strong>${__("Posible solución")}:</strong> ${frappe.utils.escape_html(String(error.suggestion || ""))}</li>`;
	}).join("");
	frappe.msgprint({
		title: __("No se generó el archivo TXT 607"),
		indicator: "red",
		message: `<p>${__("Corrija los problemas indicados y vuelva a generar el reporte.")}</p><ul>${diagnostics}</ul>`,
	});
}

function showFiscalReport607PaymentRepair(frm, result) {
	if (!result.candidate_count) {
		frappe.msgprint({
			title: __("Revisión de pagos POS"),
			indicator: result.missing_mapping ? "orange" : "green",
			message: __("No hay pagos POS reparables. Filas revisadas: {0}; ya clasificadas: {1}; sin mapeo DGII válido: {2}; sin monto: {3}.", [result.payment_rows_scanned || 0, result.already_classified || 0, result.missing_mapping || 0, result.zero_amount || 0]),
		});
		return;
	}
	const rows = (result.details || []).map((row) => `<tr><td>${frappe.utils.escape_html(String(row.invoice || ""))}</td><td>${frappe.utils.escape_html(String(row.payment_row || ""))}</td><td>${frappe.utils.escape_html(String(row.mode_of_payment || ""))}</td><td>${frappe.utils.escape_html(String(row.method || ""))}</td><td class="text-right">${frappe.utils.escape_html(String(row.amount || "0"))}</td></tr>`).join("");
	const warning = result.missing_mapping ? `<p class="text-warning">${__("Hay {0} filas sin un mapeo DGII válido; no se modificarán.", [result.missing_mapping])}</p>` : "";
	const dialog = new frappe.ui.Dialog({
		title: __("Vista previa de reparación de pagos POS"),
		fields: [{ fieldtype: "HTML", fieldname: "preview" }],
		primary_action_label: __("Aplicar clasificación"),
		primary_action() {
			dialog.hide();
			frappe.call({
				method: "dgii_encf.dgii_fiscal_reports.payment_repair.repair_pos_payment_classifications",
				args: { report_name: frm.doc.name, apply_changes: 1, candidate_rows: result.candidate_ids },
				freeze: true,
				freeze_message: __("Aplicando solo las clasificaciones que continúan vacías..."),
			}).then((response) => {
				const applied = response.message || {};
				const skipped = (applied.not_eligible || 0) + (applied.unchanged_during_apply || 0);
				frappe.msgprint({
					title: __("Reparación de pagos POS"),
					indicator: skipped ? "orange" : "green",
					message: __("Se actualizaron {0} filas. Ahora vuelva a cargar el período para refrescar el detalle; la recarga reemplaza los datos editados manualmente.", [applied.updated || 0]),
				});
			});
		},
	});
	dialog.fields_dict.preview.$wrapper.html(`<p>${__("Empresa")}: ${frappe.utils.escape_html(String(result.company || ""))}; ${__("período")}: ${frappe.utils.escape_html(String(result.fiscal_period || ""))}.</p><p>${__("Se completarán {0} clasificaciones vacías desde los mapeos explícitos. No se modificarán montos ni movimientos contables.", [result.candidate_count])}</p>${warning}<table class="table table-bordered table-condensed"><thead><tr><th>${__("Factura")}</th><th>${__("Fila de pago")}</th><th>${__("Modo de pago")}</th><th>${__("Clasificación DGII")}</th><th class="text-right">${__("Monto")}</th></tr></thead><tbody>${rows}</tbody></table>`);
	dialog.show();
}

frappe.ui.form.on("DGII Fiscal Report 607", {
	refresh(frm) {
		if (frm.is_new() || frm.is_dirty()) return;

		frm.add_custom_button(__("Cargar facturas del período"), () => {
			frappe.confirm(
				__("Se reemplazará el detalle actual por las facturas de venta contabilizadas del período. ¿Continuar?"),
				() => frappe.call({
					method: "dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report_607.dgii_fiscal_report_607.load_report_documents_607",
					args: { name: frm.doc.name },
					freeze: true,
					freeze_message: __("Cargando ventas contabilizadas..."),
				}).then((response) => {
					const result = response.message || {};
					const audit = result.include_ecf_for_audit ? __(" Auditoría interna: no presentar a DGII.") : "";
					frappe.show_alert({
						message: __("607: {0} registros cargados; {1} sin NCF; {2} e-CF omitidos; consumo OFV: {3} ({4} DOP).{5}", [result.loaded || 0, result.ignored || 0, result.unaccepted_ecf || 0, result.consumer_summary_count || 0, result.consumer_summary_total || "0.00", audit]),
						indicator: result.ignored || result.unaccepted_ecf || result.include_ecf_for_audit ? "orange" : "green",
					});
					return frm.reload_doc();
				}),
			);
		}, __("Acciones"));

		frm.add_custom_button(__("Reparar clasificaciones de pagos POS"), () => {
			frappe.call({
				method: "dgii_encf.dgii_fiscal_reports.payment_repair.repair_pos_payment_classifications",
				args: { report_name: frm.doc.name, apply_changes: 0 },
				freeze: true,
				freeze_message: __("Buscando pagos POS sin clasificación..."),
			}).then((response) => showFiscalReport607PaymentRepair(frm, response.message || {}));
		}, __("Acciones"));

		frm.add_custom_button(__("Generar archivo TXT 607"), () => {
			const generateTxt = () => frappe.call({
				method: "dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report_607.dgii_fiscal_report_607.generate_report_txt_607",
				args: { name: frm.doc.name },
				freeze: true,
				freeze_message: __("Validando el formato 607 y generando el TXT..."),
			}).then((response) => {
				const result = response.message || {};
				if (result.validation_errors) {
					showFiscalReport607Errors(result);
					return;
				}
				if (result.file_url) {
					window.open(result.file_url, "_blank", "noopener");
					return frm.reload_doc();
				}
			});
			if (frm.doc.include_ecf_for_audit) {
				frappe.confirm(__("Este TXT 607 incluye e-CF y es solo para auditoría interna. No debe presentarse a DGII. ¿Generar de todos modos?"), generateTxt);
			} else {
				generateTxt();
			}
		}, __("Acciones"));

		frm.add_custom_button(__("Generar PDF de revisión 607"), () => {
			frappe.call({
				method: "dgii_encf.dgii_fiscal_reports.fiscal_report_pdf.generate_review_pdf_607",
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