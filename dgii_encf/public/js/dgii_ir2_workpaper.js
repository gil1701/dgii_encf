frappe.ui.form.on("DGII IR2 Workpaper", {
	setup(frm) {
		frm.set_query("account_mapping", () => ({
			filters: { company: frm.doc.company },
		}));
	},
	refresh(frm) {
		if (frm.is_new() || !frm.doc.company || !frm.doc.fiscal_year || !frm.doc.account_mapping) return;

		frm.add_custom_button(__("Actualizar saldos desde el libro mayor"), () => {
			frappe.confirm(
				__("Se reemplazarán las tablas de este papel de trabajo con los saldos contabilizados actuales. ¿Continuar?"),
				() => frappe.call({
					method: "dgii_encf.dgii_fiscal_reports.doctype.dgii_ir2_workpaper.dgii_ir2_workpaper.load_ir2_workpaper",
					args: { name: frm.doc.name },
					freeze: true,
					freeze_message: __("Consultando el libro mayor..."),
				}).then(() => frm.reload_doc()),
			);
		}).addClass("btn-primary");
	},
});