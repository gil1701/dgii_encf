frappe.listview_settings["DGII Fiscal Report 607"] = {
	onload(listview) {
		listview.page.set_title(__("Reporte Fiscal DGII 607"));
		listview.page.clear_primary_action();
		if (frappe.model.can_create(listview.doctype)) {
			listview.page.set_primary_action(__("Crear reporte 607"), () => {
				frappe.new_doc("DGII Fiscal Report 607");
			});
		}
	},
};