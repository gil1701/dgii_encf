frappe.ui.form.on("Purchase Invoice", {
	onload(frm) {
		ensure_purchase_invoice_due_date_visible(frm);
	},
	company(frm) {
		refresh_purchase_invoice_ecf_controls(frm);
	},
	supplier(frm) {
		update_purchase_invoice_supplier_ecf_options(frm);
	},
	is_return(frm) {
		update_purchase_invoice_supplier_ecf_options(frm);
	},
	dgii_ecf_type(frm) {
		update_purchase_invoice_supplier_ecf_options(frm);
	},
	dgii_received_document(frm) {
		update_purchase_invoice_supplier_ecf_options(frm);
	},
	after_save(frm) {
		query_purchase_invoice_received_ecf_status(frm);
	},
	refresh(frm) {
		ensure_purchase_invoice_due_date_visible(frm);
		refresh_purchase_invoice_ecf_controls(frm);
		update_purchase_invoice_supplier_ecf_options(frm);
	},
	onload_post_render(frm) {
		ensure_purchase_invoice_due_date_visible(frm);
	},
});

function ensure_purchase_invoice_due_date_visible(frm) {
	if (!frm.fields_dict?.due_date) return;

	frm.set_df_property("due_date", "hidden", 0);
	frm.refresh_field("due_date");
}

const PURCHASE_INVOICE_SUPPLIER_ECF_TYPES = [
	"",
	"31",
	"32",
	"33",
	"34",
	"41",
	"43",
	"44",
	"45",
	"46",
	"47",
];
const PURCHASE_INVOICE_GENERATED_ECF_TYPES = ["", "41", "47"];

function update_purchase_invoice_supplier_ecf_options(frm) {
	const supplier = frm.doc.supplier;
	const requestId = (frm._dgii_supplier_ecf_options_request || 0) + 1;
	frm._dgii_supplier_ecf_options_request = requestId;
	if (!supplier) {
		set_purchase_invoice_supplier_ecf_options(frm, false);
		return;
	}

	frappe.db
		.get_value("Supplier", supplier, "dgii_not_registered")
		.then((response) => {
			if (frm._dgii_supplier_ecf_options_request !== requestId || frm.doc.supplier !== supplier) return;
			const notRegistered = cint(response.message?.dgii_not_registered);
			set_purchase_invoice_supplier_ecf_options(frm, notRegistered);
		})
		.catch(() => {
			if (frm._dgii_supplier_ecf_options_request !== requestId) return;
			set_purchase_invoice_supplier_ecf_options(frm, false);
			frm.set_df_property(
				"dgii_generate_ecf_type",
				"description",
				__("No se pudo verificar la clasificación del proveedor. Se muestran las opciones generales; el servidor validará el tipo antes de guardar."),
			);
		});
}

function set_purchase_invoice_supplier_ecf_options(frm, notRegistered) {
	const isReturn = cint(frm.doc.is_return);
	const receivedCreditNote = String(frm.doc.dgii_ecf_type || "") === "34" && frm.doc.dgii_received_document;
	const supplierTypeOptions = notRegistered
		? [""]
		: isReturn
			? ["", "34"]
			: PURCHASE_INVOICE_SUPPLIER_ECF_TYPES.filter((value) => value !== "34");
	const generatedTypeOptions = isReturn
		? receivedCreditNote
			? [""]
			: ["", "34"]
		: notRegistered
			? ["", "41"]
			: PURCHASE_INVOICE_GENERATED_ECF_TYPES;
	frm.set_df_property("dgii_ecf_type", "options", supplierTypeOptions.join("\n"));
	frm.set_df_property("dgii_generate_ecf_type", "options", generatedTypeOptions.join("\n"));
	frm.set_df_property(
		"dgii_ecf_type",
		"description",
		notRegistered
			? __("Un proveedor marcado como no registrado en DGII no tiene e-CF emitidos por el proveedor.")
			: __("Tipo indicado en el comprobante electrónico recibido del proveedor."),
	);
	frm.set_df_property(
		"dgii_generate_ecf_type",
		"description",
		isReturn
			? __(
				"Para emitir una nota e-CF 34, usa una devolución de compra vinculada a un e-CF 41 propio aceptado. El código y la razón de modificación son obligatorios."
			)
			: notRegistered
				? __(
					"Para compras a proveedores informales no registrados, solo se permite el e-CF 41. El tipo 43 corresponde a gastos menores del personal y el 47 a pagos al exterior."
				)
				: __(
					"Selecciona 41 para comprobante de compras o 47 para pagos al exterior; requiere rango autorizado en ECF Sequence."
				),
	);
	frm.toggle_display("dgii_generated_modification_code", isReturn && !receivedCreditNote);
	frm.toggle_display("dgii_generated_modification_reason", isReturn && !receivedCreditNote);
	const generatedType = String(frm.doc.dgii_generate_ecf_type || "");
	if (generatedType && !generatedTypeOptions.includes(generatedType)) {
		frm.set_value("dgii_generate_ecf_type", "");
	}
	frm.refresh_field("dgii_ecf_type");
	frm.refresh_field("dgii_generate_ecf_type");
}

function refresh_purchase_invoice_credit_note_button(frm) {
	const label = __("Crear nota de crédito e-CF 34");
	frm.remove_custom_button(label, __("e-CF"));
	if (
		frm.doc.docstatus !== 1 ||
		cint(frm.doc.is_return) ||
		String(frm.doc.dgii_generate_ecf_type || "") !== "41" ||
		!frm.doc.dgii_generated_encf
	) {
		return;
	}
	const requestId = (frm._dgii_purchase_credit_note_request || 0) + 1;
	frm._dgii_purchase_credit_note_request = requestId;
	frappe.call({
		method: "dgii_encf.dgii_encf.doctype.ecf_document.purchase_credit_note.get_purchase_invoice_credit_note_context",
		args: { return_against: frm.doc.name },
	}).then((response) => {
		if (frm._dgii_purchase_credit_note_request !== requestId || !response.message?.eligible) return;
		frm.add_custom_button(label, () => {
			frappe.model.open_mapped_doc({
				method: "dgii_encf.dgii_encf.doctype.ecf_document.purchase_credit_note.make_purchase_credit_note_from_ecf41",
				frm,
			});
		}, __("e-CF"));
	});
}

function refresh_purchase_invoice_ecf_controls(frm) {
	const company = frm.doc.company;
	const invoiceName = frm.doc.name;
	refresh_purchase_invoice_received_ecf_print_button(frm);
	refresh_purchase_invoice_credit_note_button(frm);
	if (frm.doc.docstatus === 1 && frm.doc.dgii_generated_encf) {
		refresh_purchase_invoice_ecf_state(frm);
	} else {
		frm._dgii_purchase_ecf_poll_generation = (frm._dgii_purchase_ecf_poll_generation || 0) + 1;
		clearTimeout(frm._dgii_purchase_ecf_poll_timer);
		frm.remove_custom_button(__("Representación impresa e-CF"), __("Imprimir"));
		if (frm._dgii_purchase_ecf_status_button_label) {
			frm.remove_custom_button(frm._dgii_purchase_ecf_status_button_label, __("e-CF"));
			frm._dgii_purchase_ecf_status_button_label = null;
		}
	}
	const has_ecf_record = Boolean(
		frm.doc.dgii_received_document ||
		frm.doc.dgii_generate_ecf_type ||
		frm.doc.dgii_generated_encf ||
		frm.doc.dgii_encf
	);
	const fields = [
		"dgii_ecf_type",
		"dgii_encf",
		"dgii_received_document",
		"dgii_generate_ecf_type",
		"dgii_generated_encf",
	];
	frm.toggle_display(fields, has_ecf_record);
	toggle_child_ecf_fields(
		frm,
		"items",
		[
			"dgii_reference_quantity",
			"dgii_reference_unit",
			"dgii_subquantity",
			"dgii_subquantity_unit",
			"dgii_alcohol_degrees",
			"dgii_reference_unit_price",
		],
		has_ecf_record
	);
	toggle_child_ecf_fields(frm, "taxes", ["dgii_additional_tax_code", "dgii_withholding_type"], has_ecf_record);
	if (!company) {
		frm._dgii_electronic_invoicing_enabled = false;
		return;
	}
	frappe.call({
		method: "dgii_encf.dgii_encf.doctype.ecf_settings.ecf_settings.get_electronic_invoicing_status",
		args: { company },
	}).then((response) => {
		if (frm.doc.company !== company) return;
		const enabled = response.message?.enabled === true;
		frm._dgii_electronic_invoicing_enabled = enabled;
		frm.toggle_display(fields, enabled || has_ecf_record);
		toggle_child_ecf_fields(
			frm,
			"items",
			[
				"dgii_reference_quantity",
				"dgii_reference_unit",
				"dgii_subquantity",
				"dgii_subquantity_unit",
				"dgii_alcohol_degrees",
				"dgii_reference_unit_price",
			],
			enabled || has_ecf_record,
			enabled
		);
		toggle_child_ecf_fields(
			frm,
			"taxes",
			["dgii_additional_tax_code", "dgii_withholding_type"],
			enabled || has_ecf_record,
			enabled
		);
		fields.forEach((fieldname) => {
			frm.set_df_property(fieldname, "read_only", !enabled || frm.doc.docstatus !== 0);
		});
		if (frm.doc.dgii_received_document) {
			frm.add_custom_button(__("Abrir e-CF recibido"), () => {
				frappe.set_route("Form", "ECF Received Document", frm.doc.dgii_received_document);
			}, __("e-CF"));
			const receivedDocument = frm.doc.dgii_received_document;
			frappe.db
				.get_value("ECF Received Document", receivedDocument, "supplier_created_from_ecf")
				.then((response) => {
					if (
						frm.doc.name !== invoiceName ||
						frm.doc.dgii_received_document !== receivedDocument ||
						!response.message?.supplier_created_from_ecf
					) return;
					frm.set_intro(
						__("El proveedor fue creado desde los datos del e-CF recibido. Verifica el RNC/cédula, la razón social y los datos comerciales antes de contabilizar la factura."),
						"yellow"
					);
				});
		}
		if (frm.doc.docstatus === 1 && frm.doc.dgii_generated_encf) {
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
		}
	});
}

function refresh_purchase_invoice_ecf_state(frm) {
	const invoiceName = frm.doc.name;
	const pollGeneration = (frm._dgii_purchase_ecf_poll_generation || 0) + 1;
	frm._dgii_purchase_ecf_poll_generation = pollGeneration;
	clearTimeout(frm._dgii_purchase_ecf_poll_timer);
	frm.remove_custom_button(__("Representación impresa e-CF"), __("Imprimir"));
	if (frm._dgii_purchase_ecf_status_button_label) {
		frm.remove_custom_button(frm._dgii_purchase_ecf_status_button_label, __("e-CF"));
	}
	const startedAt = Date.now();

	const pollStatus = () => {
		if (
			frm._dgii_purchase_ecf_poll_generation !== pollGeneration ||
			!frm.doc ||
			frm.doc.name !== invoiceName
		) {
			return;
		}

		frappe.call({
			method: "dgii_encf.dgii_encf.doctype.ecf_document.purchase_invoice.get_purchase_invoice_ecf_state",
			args: { name: invoiceName },
			callback(response) {
				if (frm._dgii_purchase_ecf_poll_generation !== pollGeneration) return;
				const document = response.message;
				if (document) {
					const statusButtonLabel = __("Estado DGII: {0}", [document.dgii_status || __("Pendiente")]);
					if (frm._dgii_purchase_ecf_status_button_label) {
						frm.remove_custom_button(frm._dgii_purchase_ecf_status_button_label, __("e-CF"));
					}
					frm._dgii_purchase_ecf_status_button_label = statusButtonLabel;
					frm.add_custom_button(
						statusButtonLabel,
						() => frappe.set_route("Form", "ECF Document", document.name),
						__("e-CF")
					);
				}
				if (document?.printable) {
					frm.add_custom_button(
						__("Representación impresa e-CF"),
						() => open_purchase_invoice_ecf_print(invoiceName),
						__("Imprimir")
					);
					return;
				}

				const pendingStatuses = ["No enviado", "Envío en curso", "Enviado", "En proceso", "No encontrado", "Envío incierto"];
				if ((!document || pendingStatuses.includes(document.dgii_status)) && Date.now() - startedAt < 1800000) {
					frm._dgii_purchase_ecf_poll_timer = setTimeout(pollStatus, 10000);
				}
			},
			error() {
				if (
					frm._dgii_purchase_ecf_poll_generation === pollGeneration &&
					Date.now() - startedAt < 1800000
				) {
					frm._dgii_purchase_ecf_poll_timer = setTimeout(pollStatus, 15000);
				}
			},
		});
	};

	pollStatus();
}

function open_purchase_invoice_ecf_print(invoiceName) {
	const printWindow = window.open("", "_blank");
	if (!printWindow) {
		frappe.msgprint(__("Permite las ventanas emergentes para imprimir el e-CF."));
		return;
	}
	printWindow.opener = null;
	printWindow.document.write("<!doctype html><html><head><title>Representación impresa e-CF</title></head><body></body></html>");
	frappe.call({
		method: "dgii_encf.dgii_encf.doctype.ecf_document.purchase_invoice.get_purchase_invoice_ecf_print_html",
		args: { name: invoiceName },
		callback(response) {
			if (!response.message || printWindow.closed) {
				printWindow.close();
				return;
			}
			printWindow.document.open();
			printWindow.document.write(
				`<!doctype html><html><head><meta charset="utf-8"><title>Representación impresa e-CF</title></head><body>${response.message}</body></html>`
			);
			printWindow.onload = () => printWindow.print();
			printWindow.document.close();
			printWindow.focus();
		},
		error() {
			if (!printWindow.closed) printWindow.close();
		},
	});
}

function toggle_child_ecf_fields(frm, table_fieldname, fieldnames, visible, enabled = visible) {
	const grid = frm.fields_dict[table_fieldname]?.grid;
	if (!grid || typeof grid.update_docfield_property !== "function") return;
	fieldnames.forEach((fieldname) => {
		grid.update_docfield_property(fieldname, "hidden", !visible);
		grid.update_docfield_property(fieldname, "read_only", !enabled || frm.doc.docstatus !== 0);
	});
	frm.refresh_field(table_fieldname);
}

function query_purchase_invoice_received_ecf_status(frm) {
	const receivedName = frm.doc.dgii_received_document;
	const invoiceName = frm.doc.name;
	if (!receivedName || frm.doc.docstatus === 2) return;

	frappe.db
		.get_value("ECF Received Document", receivedName, ["dgii_ecf_status", "dgii_ecf_status_checked_at"])
		.then((response) => {
			if (frm.doc.name !== invoiceName || frm.doc.dgii_received_document !== receivedName) return;
			const received = response.message || {};
			if (
				received.dgii_ecf_status_checked_at &&
				["Aceptado", "Aceptado condicional"].includes(received.dgii_ecf_status)
			) {
				refresh_purchase_invoice_ecf_controls(frm);
				return;
			}
			return frappe.call({
				method: "dgii_encf.dgii_encf.doctype.ecf_received_document.ecf_received_document.query_received_ecf_status",
				args: { name: receivedName },
			}).then((queryResponse) => {
				if (frm.doc.name !== invoiceName || frm.doc.dgii_received_document !== receivedName) return;
				const result = queryResponse.message || {};
				frappe.show_alert({
					message: result.message || __("Se consultó el estado del e-CF del proveedor."),
					indicator: result.success ? "green" : "orange",
				});
				refresh_purchase_invoice_ecf_controls(frm);
			});
		})
		.catch(() => {
			if (frm.doc.name !== invoiceName || frm.doc.dgii_received_document !== receivedName) return;
			frappe.show_alert({
				message: __("No se pudo consultar el estado del e-CF del proveedor. La factura quedó guardada; revisa el e-CF recibido."),
				indicator: "orange",
			});
		});
}

function refresh_purchase_invoice_received_ecf_print_button(frm) {
	const receivedName = frm.doc.dgii_received_document;
	const invoiceName = frm.doc.name;
	const buttonLabel = __("Representación impresa e-CF");
	frm.remove_custom_button(buttonLabel, __("e-CF"));
	if (!receivedName || frm.doc.docstatus === 2) return;

	frappe.db
		.get_value("ECF Received Document", receivedName, [
			"document_kind",
			"acknowledgement_status",
			"dgii_ecf_status",
			"dgii_ecf_status_checked_at",
		])
		.then((response) => {
			if (frm.doc.name !== invoiceName || frm.doc.dgii_received_document !== receivedName) return;
			const received = response.message || {};
			if (
				received.document_kind !== "e-CF recibido" ||
				received.acknowledgement_status !== "Recibido" ||
				!received.dgii_ecf_status_checked_at ||
				!["Aceptado", "Aceptado condicional"].includes(received.dgii_ecf_status)
			) {
				return;
			}

			frm.remove_custom_button(buttonLabel, __("e-CF"));
			frm.add_custom_button(buttonLabel, () => {
				const params = new URLSearchParams({
					doctype: "ECF Received Document",
					name: receivedName,
					format: "DGII e-CF recibido RI",
					no_letterhead: "1",
					trigger_print: "1",
				});
				window.open(`/printview?${params.toString()}`, "_blank", "noopener");
			}, __("e-CF"));
		});
}