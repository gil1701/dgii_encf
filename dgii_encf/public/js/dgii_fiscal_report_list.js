function parseFiscalReportType(value) {
	if (Array.isArray(value)) {
		value = value[value.length - 1];
	}

	if (typeof value === "string" && value.startsWith("[")) {
		try {
			return parseFiscalReportType(JSON.parse(value));
		} catch (error) {
			return null;
		}
	}

	return ["606", "607"].includes(String(value)) ? String(value) : null;
}

function getFiscalReportTypeFromRoute() {
	const urlType = parseFiscalReportType(new URLSearchParams(window.location.search).get("report_type"));
	if (urlType) {
		return urlType;
	}

	return parseFiscalReportType(frappe.route_options?.report_type);
}

function configureFiscalReportList(listview, reportType) {
	const filter = [listview.doctype, "report_type", "=", reportType];
	const getArgs = listview.get_args.bind(listview);
	listview.get_args = () => {
		const args = getArgs();
		const filters = Array.isArray(args.filters) ? args.filters : [];
		args.filters = filters
			.filter((item) => !(Array.isArray(item) && item[0] === listview.doctype && item[1] === "report_type"))
			.concat([filter]);
		return args;
	};
	listview.filter_area.add([filter]);
	listview.page.set_title(__("Reporte Fiscal DGII {0}", [reportType]));
	listview.page.clear_primary_action();
	if (frappe.model.can_create(listview.doctype)) {
		listview.page.set_primary_action(__("Crear reporte {0}", [reportType]), () => {
			frappe.new_doc(listview.doctype, { report_type: reportType });
		});
	}
}

frappe.listview_settings["DGII Fiscal Report"] = {
	onload(listview) {
		const reportType = getFiscalReportTypeFromRoute() || "606";
		listview.dgii_report_type = reportType;
		configureFiscalReportList(listview, reportType);
	},
	refresh(listview) {
		if (listview.dgii_report_type) {
			listview.page.clear_primary_action();
			if (frappe.model.can_create(listview.doctype)) {
				listview.page.set_primary_action(
					__("Crear reporte {0}", [listview.dgii_report_type]),
					() => frappe.new_doc(listview.doctype, { report_type: listview.dgii_report_type }),
				);
			}
		}
	},
};