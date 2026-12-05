frappe.listview_settings["DGII Fiscal Report 606"] = {
	onload(listview) {
		listview.page.set_title(__("Reporte Fiscal DGII 606"));
		listview.page.clear_primary_action();
		if (frappe.model.can_create(listview.doctype)) {
			listview.page.set_primary_action(__("Crear reporte 606"), () => {
				frappe.new_doc("DGII Fiscal Report 606");
			});
		}
	},
};