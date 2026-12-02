frappe.listview_settings["ECF Document"] = {
	onload(listview) {
		frappe.call({
			method: "dgii_encf.dgii_encf.doctype.ecf_settings.ecf_settings.get_electronic_invoicing_status",
		}).then((response) => {
			if (response.message?.enabled === false) return;
			listview.page.add_inner_button(
				__("Firmar y enviar e-CF pendientes"),
				() => run_bulk_action(listview, "sign_and_send"),
				__("Procesos masivos DGII")
			);
			listview.page.add_inner_button(
				__("Enviar e-CF firmados pendientes"),
				() => run_bulk_action(listview, "send_signed"),
				__("Procesos masivos DGII")
			);
			listview.page.add_inner_button(
				__("Firmar e-CF sin enviar"),
				() => run_bulk_action(listview, "sign_only"),
				__("Procesos masivos DGII")
			);
		});
		frappe.realtime.on("dgii_ecf_bulk_completed", (result) => {
			frappe.msgprint(
				__("Proceso terminado: {0} procesados, {1} con error, {2} omitidos.").format(
					result.completed,
					result.failed,
					result.skipped
				)
			);
			listview.refresh();
		});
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

function run_bulk_action(listview, action) {
	frappe.confirm(
		__("Se procesarán en segundo plano todos los e-CF elegibles del sitio para esta acción. Solo se reintentan fallos de conexión confirmados; se excluyen los enviados y los resultados inciertos. ¿Deseas continuar?"),
		() => {
			frappe.call({
				method: "dgii_encf.dgii_encf.doctype.ecf_document.ecf_document.enqueue_bulk_ecf_action",
				args: { action },
				freeze: true,
				callback(response) {
					const result = response.message || {};
					frappe.msgprint(
						result.queued
							? __("Se encolaron {0} comprobantes para procesar en segundo plano.").format(result.count)
							: result.message || __("No hay comprobantes elegibles para esta acción.")
					);
					listview.refresh();
				},
			});
		}
	);
}