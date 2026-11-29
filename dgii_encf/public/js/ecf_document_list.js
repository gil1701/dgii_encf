frappe.listview_settings["ECF Document"] = {
	onload(listview) {
		listview.page.add_field({
			fieldtype: "Select",
			label: __("Tipo de e-CF"),
			options: ["", "31", "32", "33", "34", "41", "43", "44", "45", "46", "47"].join("\n"),
			change() {
				const ecf_type = this.get_value();
				listview.filter_area.remove("ecf_type");
				if (ecf_type) {
					listview.filter_area.add([[listview.doctype, "ecf_type", "=", ecf_type]]);
				} else {
					listview.refresh();
				}
			},
		});
	},
};