frappe.ui.form.on("ECF Settings", {
	company(frm) {
		invalidate_certificate_authorization(frm);
		load_company_issuer_address(frm);
	},
	certificate_file(frm) {
		invalidate_certificate_authorization(frm);
	},
	dgii_certificate_holder_identifier(frm) {
		invalidate_certificate_authorization(frm);
	},
	environment(frm) {
		["seed_url", "validate_seed_url", "receive_ecf_url", "receive_rfce_url", "status_url", "ecf_status_url", "track_ids_url", "commercial_approval_url"].forEach((fieldname) => {
			frm.set_value(fieldname, "");
		});
		load_official_endpoints(frm, true);
	},
	electronic_invoicing_enabled(frm) {
		toggle_ecf_settings_configuration(frm);
		if (frm._dgii_toggle_reverting || frm._dgii_toggle_update_pending) return;

		const requested = cint(frm.doc.electronic_invoicing_enabled) === 1;
		if (frm._dgii_saved_electronic_invoicing_enabled === undefined) {
			frm._dgii_saved_electronic_invoicing_enabled = !requested;
		}
		const previous = frm._dgii_saved_electronic_invoicing_enabled;
		if (requested === previous) return;

		const message = requested
			? __("Al activar esta casilla, las nuevas facturas volverán a usar las secuencias y el flujo DGII configurados. ¿Continuar?")
			: __("Al apagar esta casilla, las nuevas facturas seguirán el flujo estándar de ERPNext y no generarán e-CF. Los comprobantes y las secuencias existentes se conservarán. ¿Continuar?");

		frappe.confirm(
			message,
			() => {
				if (frm.is_new()) {
					frm._dgii_saved_electronic_invoicing_enabled = requested;
					frappe.show_alert({ message: __("Guarda la configuración para aplicar el estado seleccionado."), indicator: "blue" });
					return;
				}
				frm._dgii_toggle_update_pending = true;
				frappe.call({
					method: "dgii_encf.dgii_encf.doctype.ecf_settings.ecf_settings.set_electronic_invoicing_status",
					args: { settings_name: frm.doc.name, enabled: requested },
					freeze: true,
					freeze_message: requested ? __("Activando facturación electrónica...") : __("Pausando facturación electrónica..."),
				}).then((response) => {
					frm._dgii_saved_electronic_invoicing_enabled = requested;
					frappe.show_alert({
						message: response.message?.message || __("Estado actualizado."),
						indicator: requested ? "green" : "orange",
					});
					frm.reload_doc();
				}, () => revert_electronic_invoicing_toggle(frm, previous)).then(
					() => {
						frm._dgii_toggle_update_pending = false;
					},
					() => {
						frm._dgii_toggle_update_pending = false;
					}
				);
			},
			() => revert_electronic_invoicing_toggle(frm, previous)
		);
	},
	refresh(frm) {
		const electronic_invoicing_enabled =
			frm.doc.electronic_invoicing_enabled == null || cint(frm.doc.electronic_invoicing_enabled) === 1;
		toggle_ecf_settings_configuration(frm);
		load_company_issuer_address(frm);
		if (!frm.is_new()) {
			if (frm._dgii_saved_electronic_invoicing_enabled === undefined || !frm.is_dirty()) {
				frm._dgii_saved_electronic_invoicing_enabled = Boolean(electronic_invoicing_enabled);
			}
			frm.set_intro(
				electronic_invoicing_enabled
					? __("La facturación electrónica está activa para esta empresa.")
					: __("Facturación electrónica pausada: ERPNext permitirá facturas sin crear comprobantes fiscales. Los e-CF y las secuencias existentes se conservan."),
				electronic_invoicing_enabled ? "green" : "orange"
			);
		}

		if (electronic_invoicing_enabled && ["TesteCF", "CerteCF", "eCF"].includes(frm.doc.environment)) {
			const endpoint_fields = ["seed_url", "validate_seed_url", "receive_ecf_url", "receive_rfce_url", "status_url", "ecf_status_url", "track_ids_url", "commercial_approval_url"];
			const required_endpoint_fields = endpoint_fields.filter(
				(fieldname) => fieldname !== "track_ids_url" || frm.doc.environment !== "CerteCF"
			);
			if (required_endpoint_fields.some((fieldname) => !frm.doc[fieldname])) {
				load_official_endpoints(frm);
			}
			frm.add_custom_button(__("Volver a cargar endpoints oficiales"), () => load_official_endpoints(frm, true));
		}

		if (!frm.is_new() && electronic_invoicing_enabled && frm.doc.environment !== "eCF") {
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

		if (!frm.is_new() && electronic_invoicing_enabled && frm.doc.environment === "TesteCF") {
			frm.add_custom_button(__("Simular e-CF 31 de proveedor"), () => open_test_ecf31_dialog(frm), __("Simulador"));
		}

		if (!frm.is_new() && electronic_invoicing_enabled && frm.doc.environment === "TesteCF") {
			frm.add_custom_button(__("Diagnosticar acceso TesteCF"), () => open_testcf_access_diagnostic(frm));
		}
	},
});

function toggle_ecf_settings_configuration(frm) {
	const enabled = frm.doc.electronic_invoicing_enabled == null || cint(frm.doc.electronic_invoicing_enabled) === 1;
	const fields = (frm.meta.fields || [])
		.map((field) => field.fieldname)
		.filter((fieldname) => fieldname && !["company", "electronic_invoicing_enabled"].includes(fieldname));
	frm.toggle_display(fields, enabled);
}

function invalidate_certificate_authorization(frm) {
	if (!cint(frm.doc.dgii_certificate_authorization_confirmed)) return;
	frm.set_value("dgii_certificate_authorization_confirmed", 0);
	frappe.show_alert({
		message: __(
			"Cambió la empresa o el certificado. La confirmación de producción se invalidó; vuelve a verificar los datos en DGII."
		),
		indicator: "orange",
	});
}

function load_company_issuer_address(frm) {
	if (!frm.doc.company || frm.doc.issuer_address) return;
	const company = frm.doc.company;
	frappe.call({
		method: "dgii_encf.dgii_encf.doctype.ecf_settings.ecf_settings.get_company_issuer_address",
		args: { company_name: company },
		callback(response) {
			if (frm.doc.company !== company || frm.doc.issuer_address || !response.message) return;
			frm.set_value("issuer_address", response.message);
		},
	});
}

function revert_electronic_invoicing_toggle(frm, previous) {
	frm._dgii_toggle_reverting = true;
	return frm.set_value("electronic_invoicing_enabled", previous).then(
		() => {
			frm._dgii_toggle_reverting = false;
		},
		() => {
			frm._dgii_toggle_reverting = false;
		}
	);
}

function open_test_ecf31_dialog(frm) {
	const invoiceProfiles = {
		services_only: __("Servicios solamente (prueba de retenciones)"),
		goods_and_services: __("Bienes y servicios"),
		goods_only: __("Bienes solamente"),
	};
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
					"El XML usará códigos, nombres y descripciones de artículos existentes de este sitio; esos datos se enviarán a DGII TesteCF. Cantidades y precios serán sintéticos."
				),
			},
			{
				fieldname: "invoice_profile",
				fieldtype: "Select",
				label: __("Composición de la factura simulada"),
				options: Object.values(invoiceProfiles).join("\n"),
				default: invoiceProfiles.goods_and_services,
				reqd: 1,
				description: __(
					"Solo el perfil de servicios agrega retenciones sintéticas: 100% del ITBIS calculado y 15% del subtotal del servicio. No son una determinación fiscal real. Si DGII TesteCF acepta el e-CF, se remitirá al endpoint local."
				),
			},
		],
		primary_action_label: __("Generar, enviar y recibir"),
		primary_action(values) {
			dialog.hide();
			frappe.call({
				method: "dgii_encf.dgii_encf.doctype.ecf_settings.ecf_settings.simulate_test_ecf31",
				args: {
					settings_name: frm.doc.name,
					buyer_company: values.buyer_company,
					invoice_profile: Object.keys(invoiceProfiles).find(
						(profile) => invoiceProfiles[profile] === values.invoice_profile
					),
				},
				freeze: true,
				freeze_message: __("Generando el e-CF, consultando TesteCF y preparando la recepción local..."),
			}).then((response) => {
				const result = response.message || {};
				const details = [
					result.encf ? `${__("e-NCF")}: ${frappe.utils.escape_html(result.encf)}` : "",
					result.status ? `${__("Estado DGII")}: ${frappe.utils.escape_html(result.status)}` : "",
					result.track_id ? `${__("Identificador de seguimiento (TrackId)")}: ${frappe.utils.escape_html(result.track_id)}` : "",
					result.received_document
						? `${__("Registro del e-CF recibido")}: ${frappe.utils.escape_html(result.received_document)}`
						: "",
					result.total ? `${__("Total")}: ${frappe.utils.escape_html(String(result.total))} DOP` : "",
					result.items?.length
						? `${__("Artículos")}: ${result.items
							.map((item) => `${frappe.utils.escape_html(item.item_code)} — ${frappe.utils.escape_html(item.item_name)}`)
							.join(", ")}`
						: "",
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

function open_testcf_access_diagnostic(frm) {
	const dialog = new frappe.ui.Dialog({
		title: __("Diagnóstico técnico TesteCF"),
		fields: [
			{
				fieldname: "issuer_encf",
				fieldtype: "Data",
				label: __("e-NCF ya remitido por esta empresa"),
				description: __(
					"Consulta TrackIds exige un e-NCF previamente recibido por DGII. La consulta es de solo lectura y prueba acceso delegado al RNC emisor; no genera ni transmite comprobantes."
				),
			},
			{
				fieldname: "encf",
				fieldtype: "Data",
				label: __("e-NCF de prueba existente"),
				description: __("Déjalo vacío para probar solo la autenticación. No se generará ni enviará ningún comprobante."),
			},
			{
				fieldname: "rnc_comprador",
				fieldtype: "Data",
				label: __("RNC del comprador del e-CF"),
			},
			{
				fieldname: "security_code",
				fieldtype: "Data",
				label: __("Código de seguridad del e-CF"),
				description: __("Si completas un dato de consulta, completa los tres. El código solo se usa en esta solicitud y no se guarda."),
			},
		],
		primary_action_label: __("Ejecutar diagnóstico"),
		primary_action(values) {
			dialog.hide();
			frappe.call({
				method: "dgii_encf.dgii_encf.doctype.ecf_settings.ecf_settings.diagnose_testcf_access",
				args: {
					settings_name: frm.doc.name,
					issuer_encf: values.issuer_encf,
					encf: values.encf,
					rnc_comprador: values.rnc_comprador,
					security_code: values.security_code,
				},
				freeze: true,
				freeze_message: __("Autenticando el certificado y consultando DGII TesteCF..."),
			}).then((response) => {
				const result = response.message || {};
				const checks = [
					[__("Certificado y token"), result.authentication],
					[__("Delegación efectiva para consultas del emisor"), result.delegation],
					[__("Consulta de estado del e-CF"), result.query],
					[__("Representante legal"), result.representative],
				];
				const details = checks
					.filter(([, check]) => check)
					.map(([label, check]) => {
						const state = check.dgii_status
							? `<br>${__("Estado informado por DGII")}: ${frappe.utils.escape_html(check.dgii_status)}`
							: "";
						return `<p><strong>${frappe.utils.escape_html(label)}:</strong> ${frappe.utils.escape_html(check.message || "")}${state}</p>`;
					})
					.join("");
				const hasError =
					result.authentication?.status === "failed" ||
					["denied", "error"].includes(result.query?.status) ||
					["denied", "error"].includes(result.delegation?.status);
				frappe.msgprint({
					title: __("Diagnóstico técnico TesteCF"),
					indicator: hasError ? "red" : "orange",
					message: details,
				});
				frm.reload_doc();
			});
		},
	});
	dialog.show();
}

function load_official_endpoints(frm, force = false) {
	if (!["TesteCF", "CerteCF", "eCF"].includes(frm.doc.environment)) {
		return;
	}
	const endpoint_fields = ["seed_url", "validate_seed_url", "receive_ecf_url", "receive_rfce_url", "status_url", "ecf_status_url", "track_ids_url", "commercial_approval_url"];
	const required_endpoint_fields = endpoint_fields.filter(
		(fieldname) => fieldname !== "track_ids_url" || frm.doc.environment !== "CerteCF"
	);
	if (!force && required_endpoint_fields.every((fieldname) => frm.doc[fieldname])) {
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