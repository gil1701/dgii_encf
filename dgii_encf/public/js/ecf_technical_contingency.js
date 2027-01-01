frappe.ui.form.on("ECF Technical Contingency", {
	refresh(frm) {
		if (frm.doc.status === "Borrador") {
			frm.add_custom_button(__("Consultar ventanas DGII"), () => {
				if (!frm.doc.company) {
					frappe.msgprint(__("Selecciona la empresa antes de consultar las ventanas de mantenimiento DGII."));
					return;
				}
				frappe.call({
					method: "dgii_encf.dgii_encf.doctype.ecf_technical_contingency.ecf_technical_contingency.get_maintenance_windows_for_contingency",
					args: { company: frm.doc.company },
					freeze: true,
					freeze_message: __("Consultando ventanas de mantenimiento DGII..."),
					callback(r) {
						const payload = r.message || {};
						const windows = payload.windows || [];
						if (!windows.length) {
							frappe.msgprint(
								__("No se encontraron ventanas de mantenimiento para el ambiente {0}.", [
									payload.environment || "",
								])
							);
							return;
						}
						const options = [];
						windows.forEach((win) => {
							const days = Array.isArray(win.days) ? win.days : [];
							days.forEach((day) => {
								const label = `${win.environment || payload.environment} — ${day} (${win.start_time || ""} - ${win.end_time || ""})`;
								options.push({
									label,
									value: JSON.stringify({
										environment: win.environment || payload.environment,
										day,
										start_time: win.start_time || "",
										end_time: win.end_time || "",
									}),
								});
							});
						});
						if (!options.length) {
							frappe.msgprint(__("Las ventanas recibidas no contienen fechas programadas."));
							return;
						}
						const dialog = new frappe.ui.Dialog({
							title: __("Ventanas de mantenimiento DGII"),
							fields: [
								{
									fieldname: "window_choice",
									fieldtype: "Select",
									label: __("Ventana programada"),
									reqd: 1,
									options: options.map((opt) => ({ label: opt.label, value: opt.value })),
									default: options[0].value,
								},
							],
							primary_action_label: __("Prellenar borrador"),
							primary_action(values) {
								const selected = JSON.parse(values.window_choice);
								frappe.call({
									method: "dgii_encf.dgii_encf.doctype.ecf_technical_contingency.ecf_technical_contingency.build_maintenance_contingency_prefill",
									args: {
										company: frm.doc.company,
										window_day: selected.day,
										start_time: selected.start_time,
										end_time: selected.end_time,
										environment: selected.environment,
									},
									callback(prefillResponse) {
										const prefill = prefillResponse.message;
										if (!prefill) return;
										frm.set_value("incident_started_at", prefill.incident_started_at);
										frm.set_value("reason", prefill.reason);
										frm.set_value("status", "Borrador");
										dialog.hide();
										frappe.show_alert({
											message: __("Borrador prellenado. La contingencia NO ha sido activada; confirma la entrada manualmente en OFV."),
											indicator: "blue",
										});
									},
								});
							},
						});
						dialog.show();
					},
				});
			}, __("Acciones"));
		}

		if (frm.doc.status === "Pendiente de regularización" && !frm.is_new()) {
			frm.add_custom_button(__("Reemplazar comprobantes Serie B por e-CF"), () => {
				frappe.confirm(
					__("¿Deseas generar y someter en lote los e-CF Serie E (código 4) para todos los comprobantes Serie B elegibles y notificados a DGII?"),
					() => {
						frappe.call({
							method: "dgii_encf.dgii_encf.doctype.ecf_technical_contingency.ecf_technical_contingency.replace_contingency_receipts_bulk",
							args: { contingency_name: frm.doc.name },
							freeze: true,
							freeze_message: __("Reemplazando comprobantes Serie B por e-CF..."),
							callback(r) {
								const res = r.message || {};
								const replaced = res.replaced || [];
								const skipped = res.skipped || [];
								const failed = res.failed || [];
								const lines = [
									`<p><strong>${__("Reemplazados")}:</strong> ${replaced.length}</p>`,
									`<p><strong>${__("Omitidos")}:</strong> ${skipped.length}</p>`,
									`<p><strong>${__("Fallidos")}:</strong> ${failed.length}</p>`,
								];
								if (failed.length) {
									lines.push("<ul>");
									failed.forEach((row) => {
										lines.push(
											`<li><strong>${frappe.utils.escape_html(row.receipt_number || "")}:</strong> ${frappe.utils.escape_html(row.error || "")}</li>`
										);
									});
									lines.push("</ul>");
								}
								frappe.msgprint({
									title: __("Resumen de reemplazo masivo Serie B → Serie E"),
									message: lines.join(""),
									indicator: failed.length ? "orange" : "green",
								});
								frm.reload_doc();
							},
						});
					}
				);
			}, __("Acciones"));
		}
	},
});
