const reportLineListColumnsByType = {
	"606": [
		"source_document", "supplier_tax_id", "expense_type", "ncf", "issue_date", "payment_date",
		"goods_amount", "services_amount", "source_amount", "gross_total", "payment_amount", "itbis_amount", "payment_method",
	],
	"607": [
		"source_document", "buyer_tax_id", "income_type", "ncf", "modified_ncf", "issue_date", "payment_date",
		"amount", "gross_total", "itbis_amount", "cash_amount", "bank_amount", "card_amount", "credit_amount",
	],
};

const reportLineListFields = [
	"source_doctype",
	"source_document",
	"supplier_tax_id",
	"buyer_tax_id",
	"identification_type",
	"ncf",
	"modified_ncf",
	"income_type",
	"expense_type",
	"issue_date",
	"payment_date",
	"retention_date",
	"source_amount",
	"gross_total",
	"services_amount",
	"goods_amount",
	"payment_amount",
	"amount",
	"itbis_amount",
	"itbis_withheld",
	"itbis_proportionality",
	"itbis_cost",
	"itbis_advance",
	"isr_retention_type",
	"isr_withheld",
	"isc_amount",
	"other_taxes",
	"legal_tip",
	"payment_method",
	"cash_amount",
	"bank_amount",
	"card_amount",
	"credit_amount",
	"gift_amount",
	"barter_amount",
	"other_payment_amount",
];

function update_report_line_list_columns(frm) {
	const grid = frm.fields_dict.rows?.grid;
	if (!grid) {
		return;
	}

	const reportType = String(frm.doc.report_type || "");
	const visibleFields = new Set(reportLineListColumnsByType[reportType] || []);
	reportLineListFields.forEach((fieldname) => {
		grid.update_docfield_property(fieldname, "in_list_view", visibleFields.has(fieldname) ? 1 : 0);
	});
	grid.update_docfield_property("payment_date", "read_only", reportType === "607" ? 1 : 0);
	frm.refresh_field("rows");
}

frappe.ui.form.on("DGII Fiscal Report", {
	refresh(frm) {
		update_report_line_list_columns(frm);

		if (frm.is_new() || frm.is_dirty()) {
			return;
		}

		frm.add_custom_button(__("Cargar facturas del período"), () => {
			frappe.confirm(
				__("Se reemplazará el detalle actual por las facturas contabilizadas que tengan NCF para este período. ¿Continuar?"),
				() => {
					frappe.call({
						method: "dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report.dgii_fiscal_report.load_report_documents",
						args: { name: frm.doc.name },
						freeze: true,
						freeze_message: __("Cargando documentos contabilizados..."),
					}).then((response) => {
						const result = response.message || {};
						const reportContext = result.include_ecf_for_audit
							? __("Auditoría interna 607 ({0}); no presentar a DGII.", [result.report_environment])
							: frm.doc.report_type === "607"
								? __(
									"Ambiente e-CF seleccionado: {0}. El 607 estándar solo incluye NCF manuales; active la casilla de auditoría para incluir e-CF aceptados.",
									[result.report_environment]
								)
								: __("Ambiente e-CF seleccionado: {0}.", [result.report_environment]);
						frappe.show_alert({
							message: __(
								"{0} Cargados: {1}. Omitidos sin NCF: {2}; e-CF no aceptados: {3}; consumo para resumen OFV: {4}; monto sin ITBIS: {5} DOP; ITBIS: {6} DOP; pagos sin clasificar: {7} DOP. Revise antes de generar el TXT.",
								[
									reportContext,
									result.loaded || 0,
									result.ignored || 0,
									result.unaccepted_ecf || 0,
									result.consumer_summary_count || 0,
									result.consumer_summary_total || "0.00",
									result.consumer_summary_itbis || "0.00",
									result.consumer_summary_unclassified_amount || "0.00",
								]
							),
							indicator: result.include_ecf_for_audit || result.ignored || result.unaccepted_ecf
								|| result.consumer_summary_count || Number(result.consumer_summary_unclassified_amount || 0) > 0.01
									? "orange"
									: "green",
						});
						return frm.reload_doc();
					});
				}
			);
		}, __("Acciones"));

		if (frm.doc.report_type === "607") {
			frm.add_custom_button(__("Reparar clasificaciones de pagos POS"), () => {
				frappe.call({
					method: "dgii_encf.dgii_fiscal_reports.payment_repair.repair_pos_payment_classifications",
					args: { report_name: frm.doc.name, apply_changes: 0 },
					freeze: true,
					freeze_message: __("Buscando pagos POS sin clasificación..."),
				}).then((response) => {
					const result = response.message || {};
					if (!result.candidate_count) {
						frappe.msgprint({
							title: __("Revisión de pagos POS"),
							indicator: result.missing_mapping ? "orange" : "green",
							message: __(
								"No hay pagos POS reparables en {0}. Filas revisadas: {1}; ya clasificadas: {2}; sin mapeo DGII válido: {3}; sin monto: {4}.",
								[
									`${result.company} / ${result.fiscal_period}`,
									result.payment_rows_scanned || 0,
									result.already_classified || 0,
									result.missing_mapping || 0,
									result.zero_amount || 0,
								],
							),
						});
						return;
					}

					const rows = (result.details || []).map((row) => `
						<tr>
							<td>${frappe.utils.escape_html(String(row.invoice || ""))}</td>
							<td>${frappe.utils.escape_html(String(row.payment_row || ""))}</td>
							<td>${frappe.utils.escape_html(String(row.mode_of_payment || ""))}</td>
							<td>${frappe.utils.escape_html(String(row.method || ""))}</td>
							<td class="text-right">${frappe.utils.escape_html(String(row.amount || "0"))}</td>
						</tr>
					`).join("");
					const truncated = result.details_truncated
						? `<p>${__("La vista previa se limita a las primeras 100 filas; la aplicación revisará todas las filas elegibles del período.")}</p>`
						: "";
					const warning = result.missing_mapping
						? `<p class="text-warning">${__("Hay {0} filas sin un mapeo DGII válido; no se modificarán.").format(result.missing_mapping)}</p>`
						: "";
					const dialog = new frappe.ui.Dialog({
						title: __("Vista previa de reparación de pagos POS"),
						fields: [{ fieldtype: "HTML", fieldname: "preview" }],
						primary_action_label: __("Aplicar clasificación"),
						primary_action() {
							dialog.hide();
							frappe.call({
								method: "dgii_encf.dgii_fiscal_reports.payment_repair.repair_pos_payment_classifications",
								args: {
									report_name: frm.doc.name,
									apply_changes: 1,
									candidate_rows: result.candidate_ids,
								},
								freeze: true,
								freeze_message: __("Aplicando solo las clasificaciones que continúan vacías..."),
							}).then((applyResponse) => {
								const applied = applyResponse.message || {};
								const skipped = (applied.not_eligible || 0) + (applied.unchanged_during_apply || 0);
								frappe.msgprint({
									title: __("Reparación de pagos POS"),
									indicator: skipped ? "orange" : "green",
									message: __(
										"Se actualizaron {0} filas en {1} facturas; se omitieron {2} filas que cambiaron después de la vista previa o ya no eran elegibles. Ahora use Cargar facturas del período para refrescar el reporte; esa acción reemplaza el detalle actual, por lo que debe revisar nuevamente cualquier dato editado manualmente.",
										[applied.updated || 0, applied.updated_invoices || 0, skipped],
									),
								});
							});
						},
					});
					dialog.fields_dict.preview.$wrapper.html(`
						<p>${__("Empresa")}: ${frappe.utils.escape_html(String(result.company || ""))}; ${__("período")}: ${frappe.utils.escape_html(String(result.fiscal_period || ""))}.</p>
						<p>${__("Se completarán {0} snapshots vacíos usando el mapeo explícito de cada modo de pago. No se modificarán montos, facturas ni movimientos contables.").format(result.candidate_count)}</p>
						${warning}
						<table class="table table-bordered table-condensed">
							<thead><tr><th>${__("Factura")}</th><th>${__("Fila de pago")}</th><th>${__("Modo de pago")}</th><th>${__("Clasificación DGII")}</th><th class="text-right">${__("Monto")}</th></tr></thead>
							<tbody>${rows}</tbody>
						</table>
						${truncated}
					`);
					dialog.show();
				});
			}, __("Acciones"));
		}

		frm.add_custom_button(__("Generar archivo TXT"), () => {
			const generateTxt = () => {
				frappe.call({
					method: "dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report.dgii_fiscal_report.generate_report_txt",
					args: { name: frm.doc.name },
					freeze: true,
					freeze_message: __("Validando el formato fiscal y generando el TXT..."),
				}).then((response) => {
					const result = response.message || {};
					if (result.validation_errors) {
						const diagnostics = result.validation_errors.map((error) => {
							const location = error.row
								? [
									__("Fila #{0}", [error.row]),
									error.ncf ? `NCF ${error.ncf}` : "",
									error.source_document ? `${__("Documento")} ${error.source_document}` : "",
								].filter(Boolean).join(" — ")
								: __("Error general del reporte");
							return `
								<li class="margin-bottom">
									<strong>${frappe.utils.escape_html(String(location))}</strong><br>
									<strong>${__("Tipo de error")}:</strong> ${frappe.utils.escape_html(String(error.category || ""))}<br>
									${frappe.utils.escape_html(String(error.message || ""))}<br>
									<strong>${__("Posible solución")}:</strong> ${frappe.utils.escape_html(String(error.suggestion || ""))}
								</li>
							`;
						}).join("");
						frappe.msgprint({
							title: __("No se generó el archivo TXT {0}", [result.report_type || frm.doc.report_type]),
							indicator: "red",
							message: `<p>${__("Corrija los problemas indicados y vuelva a generar el reporte.")}</p><ul>${diagnostics}</ul>`,
						});
						return;
					}
					if (result.file_url) {
						window.open(result.file_url, "_blank", "noopener");
						return frm.reload_doc();
					}
				});
			};

			if (frm.doc.report_type === "607" && frm.doc.include_ecf_for_audit) {
				frappe.confirm(
					__("Este TXT 607 incluye e-CF y es solo para auditoría interna. No debe presentarse a DGII. ¿Generar de todos modos?"),
					generateTxt
				);
				return;
			}

			generateTxt();
		}, __("Acciones"));
	},
});