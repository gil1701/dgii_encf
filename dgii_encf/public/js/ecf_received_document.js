frappe.ui.form.on("ECF Received Document", {
	refresh(frm) {
		if (frm.doc.purchase_invoice) {
			frm.add_custom_button(__("Abrir factura de compra"), () => {
				frappe.set_route("Form", "Purchase Invoice", frm.doc.purchase_invoice);
			}, __("e-CF"));
		}
		if (frm.doc.supplier_created_from_ecf) {
			frm.set_intro(
				__("El proveedor fue creado desde los datos firmados del e-CF. Verifica su RNC/cédula, razón social y demás datos antes de contabilizar la compra."),
				"yellow"
			);
		}
		const commercialActivityFields = [
			"commercial_status",
			"commercial_reason",
			"commercial_approval_file",
			"commercial_approval_generated_at",
			"dgii_approval_submission_status",
			"dgii_approval_response",
			"dgii_approval_sent_at",
			"supplier_approval_delivery_status",
			"supplier_approval_response",
			"supplier_approval_ack_file",
			"supplier_approval_sent_at",
		];
		const hasCommercialActivity = commercialActivityFields.some((fieldname) => frm.doc[fieldname]);
		if (
			frm.doc.document_kind === "e-CF recibido" &&
			!hasCommercialActivity &&
			frm.perm && frm.perm[0] && frm.perm[0].delete
		) {
			frm.add_custom_button(__("Eliminar e-CF sin aprobación comercial"), () => {
				frappe.confirm(
					__("Se eliminará el registro local y se quitará su vínculo de las facturas en borrador. Esto no cancela ni invalida el e-CF ante la DGII. ¿Deseas continuar?"),
					() => frappe.call({
						method: "dgii_encf.dgii_encf.doctype.ecf_received_document.ecf_received_document.delete_unapproved_received_ecf",
						args: { name: frm.doc.name },
						freeze: true,
						freeze_message: __("Verificando la aprobación comercial y eliminando el registro local..."),
					}).then(() => frappe.set_route("List", frm.doctype)),
				);
			}, __("e-CF"));
		}

		if (frm.doc.document_kind !== "e-CF recibido" || frm.doc.acknowledgement_status !== "Recibido") {
			return;
		}
		if (
			frm.doc.dgii_ecf_status_checked_at &&
			["Aceptado", "Aceptado condicional"].includes(frm.doc.dgii_ecf_status)
		) {
			if (String(frm.doc.ecf_type || "") === "34" && !frm.doc.purchase_invoice) {
				frm.add_custom_button(__("Preparar devolución de compra"), () => {
					frappe.model.open_mapped_doc({
						method: "dgii_encf.dgii_encf.doctype.ecf_document.purchase_credit_note.make_purchase_return_from_received_ecf",
						frm,
					});
				}, __("Compra"));
				frm.set_intro(
					__("Este e-CF 34 fue emitido por el proveedor. La acción prepara una devolución nativa de compra; verifica el e-CF original, los artículos y los importes antes de enviarla."),
					"blue",
				);
			}
			frm.add_custom_button(__("Representación impresa"), () => {
				const params = new URLSearchParams({
					doctype: frm.doctype,
					name: frm.doc.name,
					format: "DGII e-CF recibido RI",
					no_letterhead: "1",
					trigger_print: "1",
				});
				window.open(`/printview?${params.toString()}`, "_blank", "noopener");
			}, __("Imprimir"));
		}
		frappe.call({
			method: "dgii_encf.dgii_encf.doctype.ecf_settings.ecf_settings.get_electronic_invoicing_status",
			args: { company: frm.doc.company },
		}).then((response) => {
			if (response.message?.enabled === false) return;

		frm.set_intro(
			__("Consulta el estado directamente en DGII antes de emitir la aprobación comercial. La consulta en línea no sustituye la revisión contable."),
			"blue"
		);
		frm.add_custom_button(__("Consultar estado e-CF"), () => {
			frappe.call({
				method: "dgii_encf.dgii_encf.doctype.ecf_received_document.ecf_received_document.query_received_ecf_status",
				args: { name: frm.doc.name },
				freeze: true,
				freeze_message: __("Consultando el estado del e-CF en DGII..."),
			}).then((response) => {
				const result = response.message || {};
				frappe.msgprint({
					title: __("Consulta de estado e-CF"),
					indicator: result.success ? "green" : "red",
					message: frappe.utils.escape_html(result.message || __("Revisa la respuesta registrada en el documento.")),
				});
				frm.reload_doc();
			});
		}, __("DGII"));
		if (
			!frm.doc.commercial_approval_file &&
			frm.doc.dgii_ecf_status_checked_at &&
			["Aceptado", "Aceptado condicional"].includes(frm.doc.dgii_ecf_status)
		) {
			frm.add_custom_button(__("Registrar aprobación comercial"), () => open_commercial_approval_dialog(frm), __("Aprobación comercial"));
		} else if (frm.doc.commercial_approval_file) {
			const dgiiStatus = frm.doc.dgii_approval_submission_status || "";
			const dgiiRetryStatuses = ["Error DGII", "Envío rechazado por DGII"];
			const dgiiUncertain = dgiiStatus === "Envío incierto";
			if (["", "Pendiente", ...dgiiRetryStatuses, "Envío incierto"].includes(dgiiStatus)) {
				const dgiiRetry = dgiiRetryStatuses.includes(dgiiStatus) || dgiiUncertain;
				frm.add_custom_button(__(dgiiRetry ? "Reintentar ACECF a DGII" : "Enviar ACECF a DGII"), () => confirm_approval_submission(
					frm,
					"dgii_encf.dgii_encf.doctype.ecf_received_document.ecf_received_document.send_commercial_approval_to_dgii",
					__(dgiiUncertain
						? "El envío anterior quedó incierto. Verifica primero con DGII que no lo haya recibido; si continúas, se reenviará el mismo ACECF firmado y podría duplicarse."
						: dgiiRetry
						? "DGII respondió explícitamente con error o rechazo. Se intentará de nuevo el mismo ACECF; no continúes si el estado anterior fue incierto."
						: "Enviarás a DGII el ACECF firmado. Si la respuesta se pierde, el envío quedará incierto y no se repetirá automáticamente."),
					dgiiUncertain,
				), __("Aprobación comercial"));
			}
			const supplierStatus = frm.doc.supplier_approval_delivery_status || "";
			const supplierRetryStatuses = ["Error", "No recibido"];
			const supplierUncertain = supplierStatus === "Envío incierto";
			if (["", "Pendiente", "No configurado", ...supplierRetryStatuses, "Envío incierto"].includes(supplierStatus)) {
				const supplierRetry = supplierRetryStatuses.includes(supplierStatus) || supplierUncertain;
				frm.add_custom_button(__(supplierRetry ? "Reintentar ACECF al proveedor" : "Enviar ACECF al proveedor"), () => confirm_approval_submission(
					frm,
					"dgii_encf.dgii_encf.doctype.ecf_received_document.ecf_received_document.send_commercial_approval_to_supplier",
					__(supplierUncertain
						? "La entrega anterior quedó incierta. Verifica primero con el proveedor que no haya recibido el ACECF; si continúas, se reenviará el mismo archivo firmado y podría duplicarse."
						: supplierRetry
						? "La respuesta anterior indicó un error o que no se recibió el ACECF. Puedes reintentar manualmente el mismo archivo después de revisar el mensaje."
						: "Enviarás el ACECF firmado al endpoint del proveedor. Si no se recibe un acuse válido, verifica con el proveedor antes de repetir."),
					supplierUncertain,
				), __("Aprobación comercial"));
			}
		}

		if (!frm.doc.supplier) {
			frm.set_intro(
				__("No hay un proveedor registrado con este RNC/cédula. Al preparar la compra se creará uno con los datos del XML; revisa su identidad y datos antes de contabilizar."),
				"yellow"
			);
		}

		if (["33", "34", "41", "43", "47"].includes(String(frm.doc.ecf_type))) {
			frm.set_intro(
				__("Este tipo no se prepara automáticamente como factura de compra. Registra la nota o el comprobante según el flujo contable de ERPNext y vincula el e-NCF recibido."),
				"yellow"
			);
			return;
		}

		frm.add_custom_button(__((frm.doc.supplier ? "Preparar factura de compra" : "Crear proveedor y preparar compra")), () => {
			frappe.call({
				method: "dgii_encf.dgii_encf.doctype.ecf_document.purchase_invoice.prepare_purchase_invoice_from_received_ecf",
				args: { name: frm.doc.name },
				freeze: true,
				freeze_message: __("Verificando el RNC/cédula y preparando el borrador..."),
			}).then((response) => {
				frappe.new_doc("Purchase Invoice", response.message);
			});
		}, __("e-CF"));
		});
	},
});

function open_commercial_approval_dialog(frm) {
	const dialog = new frappe.ui.Dialog({
		title: __("Registrar aprobación comercial"),
		fields: [
			{
				fieldname: "decision",
				fieldtype: "Select",
				label: __("Decisión"),
				options: "Aceptar\nRechazar",
				reqd: 1,
			},
			{
				fieldname: "reason",
				fieldtype: "Small Text",
				label: __("Motivo detallado si se rechaza (máximo 250 caracteres)"),
				length: 250,
			},
		],
		primary_action_label: __("Generar y firmar ACECF"),
		primary_action(values) {
			if (values.decision === "Rechazar" && !String(values.reason || "").trim()) {
				frappe.msgprint(__("El rechazo comercial requiere un motivo."));
				return;
			}
			dialog.hide();
			const savePromise = frm.is_dirty() ? frm.save() : Promise.resolve();
			savePromise
				.then(() => frappe.call({
					method: "dgii_encf.dgii_encf.doctype.ecf_received_document.ecf_received_document.record_commercial_approval",
					args: { name: frm.doc.name, decision: values.decision, reason: values.reason },
					freeze: true,
					freeze_message: __("Validando el e-CF, generando el ACECF y firmándolo..."),
				}))
				.then((response) => show_approval_result(frm, response))
				.catch((error) => {
					frappe.msgprint({
						title: __("No se pudo generar el ACECF"),
						indicator: "red",
						message: frappe.utils.escape_html(error.message || __("Revisa la configuración del certificado y los registros del servidor.")),
					});
				});
		},
	});
	dialog.show();
}

function confirm_approval_submission(frm, method, message, confirmUncertain = false) {
	frappe.confirm(message, () => {
		frappe.call({
			method,
			args: { name: frm.doc.name, confirm_uncertain: confirmUncertain ? 1 : 0 },
			freeze: true,
			freeze_message: __("Enviando la aprobación comercial..."),
		}).then((response) => show_approval_result(frm, response));
	});
}

function show_approval_result(frm, response) {
	const result = response.message || {};
	frappe.msgprint({
		title: __("Aprobación comercial"),
		indicator: result.success ? "green" : result.uncertain ? "orange" : "red",
		message: frappe.utils.escape_html(result.message || __("Operación completada.")),
	});
	frm.reload_doc();
}