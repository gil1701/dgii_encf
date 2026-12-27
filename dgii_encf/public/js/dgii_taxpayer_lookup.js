function register_dgii_taxpayer_lookup(doctype, name_field) {
	frappe.ui.form.on(doctype, {
		tax_id(frm) {
			const rawTaxId = String(frm.doc.tax_id || "").trim();
			const normalizedTaxId = rawTaxId.replace(/[\s-]/g, "");
			if (!/^(\d{9}|\d{11})$/.test(normalizedTaxId)) return;

			const requestNumber = (frm._dgii_taxpayer_lookup_request || 0) + 1;
			frm._dgii_taxpayer_lookup_request = requestNumber;
			const currentName = String(frm.doc[name_field] || "").trim();

			frappe.call({
				method: "dgii_encf.dgii_encf.doctype.dgii_taxpayer_directory.dgii_taxpayer_directory.get_taxpayer_name",
				args: { tax_id: rawTaxId, party_type: doctype },
			}).then((response) => {
				if (
					frm._dgii_taxpayer_lookup_request !== requestNumber ||
					String(frm.doc.tax_id || "").trim().replace(/[\s-]/g, "") !== normalizedTaxId
				) return;

				const result = response.message || {};
				if (!result.available) {
					frappe.show_alert({
						message: __("El listado oficial DGII aún no está importado; no se consultó ningún servicio externo."),
						indicator: "orange",
					});
					return;
				}
				if (!result.found || !result.legal_name) {
					const dateText = result.file_date ? ` (${result.file_date})` : "";
					frappe.show_alert({
						message: __("La identificación no aparece en la copia local del listado DGII{0}. Esto no confirma que no esté registrada; verifica en el portal oficial.", [dateText]),
						indicator: "orange",
					});
					return;
				}

				const legalName = String(result.legal_name).trim();
				const latestName = String(frm.doc[name_field] || "").trim();
				if (latestName && latestName !== currentName) return;
				if (!latestName) {
					frm.set_value(name_field, legalName);
				} else if (latestName.toLocaleUpperCase() !== legalName.toLocaleUpperCase()) {
					frappe.confirm(
						__("El listado DGII indica “{0}”. ¿Reemplazar el nombre actual?", [frappe.utils.escape_html(legalName)]),
						() => frm.set_value(name_field, legalName)
					);
				}

				const dateText = result.file_date ? ` (${result.file_date})` : "";
				frappe.show_alert({
					message: __("Nombre obtenido de una copia local del listado DGII{0}; no es una consulta en tiempo real.", [dateText]),
					indicator: "blue",
				});
			}, () => {
				if (frm._dgii_taxpayer_lookup_request === requestNumber) {
					frappe.show_alert({ message: __("No se pudo consultar la copia local del listado DGII."), indicator: "orange" });
				}
			});
		},
	});
}

register_dgii_taxpayer_lookup("Customer", "customer_name");
register_dgii_taxpayer_lookup("Supplier", "supplier_name");