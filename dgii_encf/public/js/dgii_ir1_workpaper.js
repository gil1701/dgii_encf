frappe.ui.form.on("DGII IR1 Workpaper", {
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
					method: "dgii_encf.dgii_fiscal_reports.doctype.dgii_ir1_workpaper.dgii_ir1_workpaper.load_ir1_workpaper",
					args: { name: frm.doc.name },
					freeze: true,
					freeze_message: __("Consultando el libro mayor..."),
				}).then(() => frm.reload_doc()),
			);
		}).addClass("btn-primary");

		if (frm.doc.generation_status === "Datos cargados") {
			frm.add_custom_button(__("Generar borrador oficial Excel"), () => {
				const generate_workbook = () => frappe.call({
					method: "dgii_encf.dgii_fiscal_reports.doctype.dgii_ir1_workpaper.dgii_ir1_workpaper.generate_ir1_official_form",
					args: { name: frm.doc.name },
					freeze: true,
					freeze_message: __("Completando el borrador del formulario IR-1..."),
				}).then((response) => {
					if (!response.message || !response.message.file_url) return;
					frappe.msgprint({
						title: __("Borrador Excel generado"),
						message: __(response.message.warning),
						indicator: "orange",
						primary_action: {
							label: __("Descargar borrador"),
							action: () => window.open(frappe.utils.get_url(response.message.file_url), "_blank", "noopener"),
						},
					});
				});
				if (frm.is_dirty()) return frm.save().then(generate_workbook);
				return generate_workbook();
			}).addClass("btn-default");
		}
	},
});