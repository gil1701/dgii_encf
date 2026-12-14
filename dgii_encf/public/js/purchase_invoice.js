frappe.ui.form.on("Purchase Invoice", {
	company(frm) {
		refresh_purchase_invoice_ecf_controls(frm);
	},
	after_save(frm) {
		query_purchase_invoice_received_ecf_status(frm);
	},
	refresh(frm) {
		refresh_purchase_invoice_ecf_controls(frm);
	},
});

function refresh_purchase_invoice_ecf_controls(frm) {
	const company = frm.doc.company;
	const invoiceName = frm.doc.name;
	refresh_purchase_invoice_received_ecf_print_button(frm);
	const has_ecf_record = Boolean(frm.doc.dgii_received_document || frm.doc.dgii_generated_encf || frm.doc.dgii_encf);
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