frappe.ui.form.on("ECF Deferred Submission", {
	refresh(frm) {
		if (frm.is_new()) return;

		const printParams = new URLSearchParams({
			doctype: frm.doctype,
			name: frm.doc.name,
			format: "DGII e-CF envío diferido temporal",
			no_letterhead: "1",
			trigger_print: "1",
		});
		frm.add_custom_button(__("Imprimir documento temporal"), () => {
			window.open(`/printview?${printParams.toString()}`, "_blank", "noopener");
		});

		frm.add_custom_button(__("Reintentar generación de e-CF"), () => {
			frappe.call({
				method: "dgii_encf.dgii_encf.doctype.ecf_document.deferred_submission.retry_deferred_ecf_generation",
				args: { name: frm.doc.name },
				freeze: true,
			}).then((response) => {
				frappe.msgprint(response.message?.message || __("Operación completada."));
				frm.reload_doc();
			});
		});
	},
});