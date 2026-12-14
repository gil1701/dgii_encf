frappe.ui.form.on("ECF Sequence", {
	company(frm) {
		refresh_ecf_sequence_visibility(frm);
	},
	refresh(frm) {
		refresh_ecf_sequence_visibility(frm);
	},
});

function refresh_ecf_sequence_visibility(frm) {
	const company = frm.doc.company;
	if (!company) {
		toggle_ecf_sequence_fields(frm, false);
		return;
	}
	toggle_ecf_sequence_fields(frm, false);
	frappe.call({
		method: "dgii_encf.dgii_encf.doctype.ecf_settings.ecf_settings.get_electronic_invoicing_status",
		args: { company },
	}).then((response) => {
		if (frm.doc.company !== company) return;
		const enabled = response.message?.enabled === true;
		toggle_ecf_sequence_fields(frm, enabled);
		if (!enabled) return;
		const blocked_statuses = ["Preparada", "Anulando", "Anulación confirmada", "Rechazada", "Resultado parcial", "Resultado incierto"];
		if (frm.is_new() || !frm.doc.next_number || blocked_statuses.includes(frm.doc.anecf_status)) return;
		frm.add_custom_button(__("Anular rango no utilizado"), () => {
			frappe.confirm(
				__("Se anularán ante DGII todas las secuencias disponibles desde el siguiente número hasta el final de este rango. La secuencia se deshabilitará inmediatamente y no se podrá reutilizar; confirma que esta es tu intención."),
				() => {
					frappe.call({
						method: "dgii_encf.dgii_encf.doctype.ecf_document.ecf_document.cancel_unused_ecf_sequence",
						args: { name: frm.doc.name },
						freeze: true,
						freeze_message: __("Enviando ANECF a DGII..."),
					}).then((response) => {
						const status = response.message?.status || "Resultado incierto";
						frappe.msgprint(__("Resultado ANECF: {0}", [status]));
						frm.reload_doc();
					});
				}
			);
		});
	}).catch(() => toggle_ecf_sequence_fields(frm, false));
}

function toggle_ecf_sequence_fields(frm, visible) {
	const fieldnames = (frm.meta.fields || [])
		.map((field) => field.fieldname)
		.filter((fieldname) => fieldname && fieldname !== "company");
	frm.toggle_display(fieldnames, visible);
}