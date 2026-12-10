frappe.ui.form.on("ECF Document", {
	refresh(frm) {
		frm._dgii_electronic_invoicing_enabled = null;
		if (frm.is_new() || !(frm.doc.sales_invoice || frm.doc.purchase_invoice || frm.doc.minor_expense)) {
			return;
		}
		const is_accepted = ["Aceptado", "Aceptado condicional"].includes(frm.doc.dgii_status);
		const is_contingency = frm.doc.dgii_status === "Fallo de red" && frm.doc.dgii_environment === "eCF";
		const is_deferred_submission =
			frm.doc.deferred_submission &&
			frm.doc.dgii_environment === "eCF" &&
			["No enviado", "Envío en curso", "Fallo de red", "Enviado", "En proceso", "No encontrado", "Envío incierto"].includes(frm.doc.dgii_status);
		const is_cancelled = [
			"Preparada",
			"Anulando",
			"Anulación confirmada",
			"Rechazada",
			"Resultado parcial",
			"Resultado incierto",
		].includes(frm.doc.anecf_status);
		if (!is_cancelled && frm.doc.signed_xml && (is_accepted || is_contingency || is_deferred_submission)) {
			frm.add_custom_button(
				__("Representación impresa"),
				() => {
					const params = new URLSearchParams({
						doctype: frm.doctype,
						name: frm.doc.name,
						format: "DGII e-CF RI",
						no_letterhead: "1",
						trigger_print: "1",
					});
					window.open(`/printview?${params.toString()}`, "_blank", "noopener");
				},
				__("Imprimir")
			);
		}
		frappe.call({
			method: "dgii_encf.dgii_encf.doctype.ecf_settings.ecf_settings.get_electronic_invoicing_status",
			args: { company: frm.doc.company },
		}).then((response) => {
			const enabled = response.message?.enabled !== false;
			frm._dgii_electronic_invoicing_enabled = enabled;
			if (!enabled) return;
			configure_modification_code_options(frm);
			add_ecf_transmission_actions(frm);
		});
	},
	ecf_type(frm) {
		if (frm._dgii_electronic_invoicing_enabled === false) return;
		configure_modification_code_options(frm);
	},
});

function add_ecf_transmission_actions(frm) {
	if (
		[
			"Preparada",
			"Anulando",
			"Anulación confirmada",
			"Rechazada",
			"Resultado parcial",
			"Resultado incierto",
		].includes(frm.doc.anecf_status)
	) {
		return;
	}
	if (
		["No enviado", "Fallo de red"].includes(frm.doc.dgii_status) &&
		["No solicitada", "Error local", "Error de autenticación", "Rechazada"].includes(frm.doc.anecf_status || "No solicitada")
	) {
		frm.add_custom_button(__("Anular e-NCF no enviado"), () => {
			frappe.confirm(
				__("La anulación ante DGII es irreversible: este e-NCF no podrá volver a utilizarse. Confirma únicamente si el comprobante nunca se envió a DGII ni al comprador."),
				() => run_action(frm, "cancel_unsent_ecf")
			);
		});
	}
	if (!frm.doc.generated_xml) {
		frm.add_custom_button(__("Generar XML"), () => run_action(frm, "generate_ecf_xml"));
	}
	if (
		frm.doc.generated_xml &&
		!frm.doc.signed_xml &&
		["No enviado", "Fallo de red"].includes(frm.doc.dgii_status)
	) {
		frm.add_custom_button(__("Firmar XML"), () => run_action(frm, "sign_ecf_xml"));
	}
	if (frm.doc.signed_xml && frm.doc.dgii_status === "No enviado") {
		frm.add_custom_button(__("Enviar a DGII"), () => run_action(frm, "send_ecf_to_dgii"));
	}
	if (frm.doc.dgii_status === "No enviado") {
		frm.add_custom_button(__("Validar, firmar y enviar"), () => {
			frappe.confirm(
				__("Se generará y validará el XML, se firmará con el certificado configurado y se enviará al servicio seleccionado en Configuración e-CF. Verifica el ambiente DGII antes de continuar. Si el resultado queda incierto, no se reenviará automáticamente."),
				() => run_action(frm, "validate_sign_and_send_ecf")
			);
		});
	}
	const is_signed_ecf_without_track =
		frm.doc.signed_xml &&
		!frm.doc.track_id &&
		[
			"Envío en curso",
			"Envío incierto",
			"Enviado",
			"En proceso",
			"Aceptado",
			"Aceptado condicional",
			"Rechazado",
			"No encontrado",
		].includes(frm.doc.dgii_status);
	if (frm.doc.track_id || is_signed_ecf_without_track) {
		frm.add_custom_button(__("Consultar estado DGII"), () => run_action(frm, "query_dgii_status"));
	}
}

function configure_modification_code_options(frm) {
	const choices = {
		"33": ["3 - Corrige los montos del NCF modificado"],
		"34": [
			"1 - Anula el NCF modificado (anulación total)",
			"2 - Corrige el texto del comprobante fiscal modificado",
			"3 - Corrige los montos del NCF modificado",
		],
	}[String(frm.doc.ecf_type || "")];

	if (!choices) {
		return;
	}

	frm.set_df_property("modification_code", "options", choices.join("\n"));
	const current_code = String(frm.doc.modification_code || "").match(/^\s*(\d+)/)?.[1];
	const selected_choice = choices.find((choice) => choice.startsWith(`${current_code} - `));
	if (selected_choice && frm.doc.modification_code !== selected_choice) {
		frm.set_value("modification_code", selected_choice);
	} else if (current_code && !selected_choice) {
		frm.set_value("modification_code", "");
	} else if (!current_code && frm.doc.ecf_type === "33") {
		frm.set_value("modification_code", choices[0]);
	}
}

function run_action(frm, method) {
	frappe.call({
		method: `dgii_encf.dgii_encf.doctype.ecf_document.ecf_document.${method}`,
		args: { name: frm.doc.name },
		freeze: true,
		callback(response) {
			const result = response.message || {};
			frappe.msgprint(result.message || __("Operación completada."));
			frm.reload_doc();
		},
	});
}