frappe.ui.form.on("Sales Invoice", {
	onload(frm) {
		set_dgii_ecf_type_options(frm);
	},
	is_return(frm) {
		set_dgii_ecf_type_options(frm);
	},
	is_debit_note(frm) {
		set_dgii_ecf_type_options(frm);
	},
	refresh(frm) {
		set_dgii_ecf_type_options(frm);
		if (
			frm.doc.docstatus === 1 &&
			frm.doc.dgii_encf &&
			!cint(frm.doc.is_return) &&
			!cint(frm.doc.is_debit_note)
		) {
			frm.add_custom_button(
				__("Nota de débito electrónica (e-CF 33)"),
				() => {
					frappe.model.open_mapped_doc({
						method: "dgii_encf.dgii_encf.doctype.ecf_document.debit_note.make_debit_note_from_sales_invoice",
						frm,
					});
				},
				__("Create")
			);
		}
		if (frm.doc.docstatus === 1 && frm.doc.dgii_encf) {
			frm.add_custom_button(__("Abrir e-CF"), () => open_related_ecf_document(frm, "sales_invoice"));
		}
		if (frm.doc.docstatus !== 1 || !frm.doc.dgii_ecf_type || !frm.doc.dgii_encf) {
			return;
		}

		frm.add_custom_button(__("Validar e-CF, firmar y enviar"), () => {
			frappe.confirm(
				__("Se validará y firmará el e-CF de esta factura y se enviará al endpoint seleccionado en ECF Settings. Verifica el ambiente DGII antes de continuar. Si el resultado queda incierto, no se reenviará automáticamente."),
				() => {
					frappe.call({
						method: "dgii_encf.dgii_encf.doctype.ecf_document.ecf_document.validate_sign_send_sales_invoice",
						args: { name: frm.doc.name },
						freeze: true,
						callback(response) {
							const result = response.message || {};
							frappe.msgprint(result.message || __("Operación completada."));
							frm.reload_doc();
						},
					});
				}
			);
		});
	},
});

function set_dgii_ecf_type_options(frm) {
	let options = ["", "31", "32", "44", "45", "46"];
	if (cint(frm.doc.is_return) && !cint(frm.doc.is_debit_note)) {
		options = ["", "34"];
	} else if (cint(frm.doc.is_debit_note) && !cint(frm.doc.is_return)) {
		options = ["", "33"];
	}

	frm.set_df_property("dgii_ecf_type", "options", options.join("\n"));
	window.dgii_encf?.set_ecf_type_labels?.(frm);
	if (
		frm.doc.docstatus === 0 &&
		frm.doc.dgii_ecf_type &&
		!options.includes(String(frm.doc.dgii_ecf_type))
	) {
		frm.set_value("dgii_ecf_type", "");
	}
}

function open_related_ecf_document(frm, source_field) {
	frappe.db
		.get_value("ECF Document", { [source_field]: frm.doc.name }, "name")
		.then((response) => {
			const name = response.message && response.message.name;
			if (!name) {
				frappe.msgprint(__("No se encontró un e-CF generado asociado a esta factura."));
				return;
			}
			frappe.set_route("Form", "ECF Document", name);
		});
}