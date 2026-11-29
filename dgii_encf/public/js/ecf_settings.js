frappe.ui.form.on("ECF Settings", {
	environment(frm) {
		["seed_url", "validate_seed_url", "receive_ecf_url", "receive_rfce_url", "status_url", "ecf_status_url", "commercial_approval_url"].forEach((fieldname) => {
			frm.set_value(fieldname, "");
		});
		load_official_endpoints(frm, true);
	},

	refresh(frm) {
		if (["TesteCF", "CerteCF", "eCF"].includes(frm.doc.environment)) {
			const endpoint_fields = ["seed_url", "validate_seed_url", "receive_ecf_url", "receive_rfce_url", "status_url", "ecf_status_url", "commercial_approval_url"];
			if (endpoint_fields.some((fieldname) => !frm.doc[fieldname])) {
				load_official_endpoints(frm);
			}
			frm.add_custom_button(__("Volver a cargar endpoints oficiales"), () => load_official_endpoints(frm, true));
		}

		if (!frm.is_new() && frm.doc.environment !== "eCF") {
			frm.add_custom_button(__("Probar autenticación"), () => {
				frappe.call({
					method: "dgii_encf.dgii_encf.doctype.ecf_settings.ecf_settings.test_dgii_connection",
					args: { name: frm.doc.name },
					freeze: true,
					callback(response) {
						const result = response.message || {};
						const expiry = result.expires ? `<br>${__("Expira")}: ${frappe.utils.escape_html(result.expires)}` : "";
						frappe.msgprint({
							title: __("Autenticación DGII"),
							indicator: result.success ? "green" : "red",
							message: `${frappe.utils.escape_html(result.message || __("Autenticación completada."))}${expiry}`,
						});
						frm.reload_doc();
					},
				});
			});
		}

		if (!frm.is_new() && frm.doc.environment === "TesteCF") {
			frm.add_custom_button(__("Simular e-CF 31 de proveedor"), () => open_test_ecf31_dialog(frm), __("Simulador"));
		}
	},
});

function open_test_ecf31_dialog(frm) {
	const dialog = new frappe.ui.Dialog({
		title: __("Simular factura e-CF 31 en TesteCF"),
		fields: [
			{
				fieldname: "buyer_company",
				fieldtype: "Link",
				label: __("Empresa receptora en este sitio"),
				options: "Company",
				reqd: 1,
				description: __(
					"Se generarán datos ficticios. El XML se enviará primero a DGII TesteCF y solo si el resultado es Aceptado se remitirá al endpoint local."
				),
			},
		],
		primary_action_label: __("Generar, enviar y recibir"),
		primary_action(values) {
			dialog.hide();
			frappe.call({
				method: "dgii_encf.dgii_encf.doctype.ecf_settings.ecf_settings.simulate_test_ecf31",
				args: { settings_name: frm.doc.name, buyer_company: values.buyer_company },
				freeze: true,
				freeze_message: __("Generando el e-CF, consultando TesteCF y preparando la recepción local..."),
			}).then((response) => {
				const result = response.message || {};
				const details = [
					result.encf ? `${__("e-NCF")}: ${frappe.utils.escape_html(result.encf)}` : "",
					result.status ? `${__("Estado DGII")}: ${frappe.utils.escape_html(result.status)}` : "",
					result.track_id ? `${__("TrackId")}: ${frappe.utils.escape_html(result.track_id)}` : "",
					result.received_document
						? `${__("ECF Received Document")}: ${frappe.utils.escape_html(result.received_document)}`
						: "",
					result.total ? `${__("Total")}: ${frappe.utils.escape_html(String(result.total))} DOP` : "",
				].filter(Boolean).join("<br>");
				frappe.msgprint({
					title: __("Simulación de e-CF 31"),
					indicator: result.success ? "green" : "orange",
					message: `${frappe.utils.escape_html(result.message || __("Revisa el resultado."))}${details ? `<br><br>${details}` : ""}`,
				});
				if (result.received_document) {
					frappe.set_route("Form", "ECF Received Document", result.received_document);
				}
			});
		},
	});
	dialog.show();
}

function load_official_endpoints(frm, force = false) {
	if (!["TesteCF", "CerteCF", "eCF"].includes(frm.doc.environment)) {
		return;
	}
	if (!force && ["seed_url", "validate_seed_url", "receive_ecf_url", "receive_rfce_url", "status_url", "ecf_status_url", "commercial_approval_url"].every((fieldname) => frm.doc[fieldname])) {
		return;
	}
	frappe.call({
		method: "dgii_encf.dgii_encf.doctype.ecf_settings.ecf_settings.get_official_service_urls",
		args: { environment: frm.doc.environment },
		callback(response) {
			if (!response.message) {
				return;
			}
			Object.entries(response.message).forEach(([fieldname, value]) => frm.set_value(fieldname, value));
			frappe.show_alert({
				message: __("Endpoints oficiales DGII configurados, incluida la recepción RFCE."),
				indicator: "green",
			});
		},
	});
}