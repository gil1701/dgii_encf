frappe.ui.form.on("ECF Sequence", {
	refresh(frm) {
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
	},
});