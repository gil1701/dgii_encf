(() => {
	const ECF_TYPE_LABELS = {
		"31": "Factura de Crédito Fiscal Electrónica",
		"32": "Factura de Consumo Electrónica",
		"33": "Nota de Débito Electrónica",
		"34": "Nota de Crédito Electrónica",
		"41": "Comprobante Electrónico de Compras",
		"43": "Comprobante Electrónico para Gastos Menores",
		"44": "Comprobante Electrónico para Regímenes Especiales",
		"45": "Comprobante Electrónico Gubernamental",
		"46": "Comprobante Electrónico para Exportaciones",
		"47": "Comprobante Electrónico para Pagos al Exterior",
	};
	const ECF_TYPE_FIELDS = ["ecf_type", "dgii_ecf_type", "dgii_generate_ecf_type"];

	function set_ecf_type_labels(frm) {
		for (const fieldname of ECF_TYPE_FIELDS) {
			const field = frm.fields_dict[fieldname];
			if (!field || !field.$input) {
				continue;
			}

			field.$input.find("option").each(function () {
				const code = String(this.value || "");
				const label = ECF_TYPE_LABELS[code];
				if (label) {
					this.textContent = `${code} - ${label}`;
				}
			});
		}
	}

	window.dgii_encf = window.dgii_encf || {};
	window.dgii_encf.set_ecf_type_labels = set_ecf_type_labels;

	["ECF Document", "ECF Sequence", "ECF Minor Expense", "Sales Invoice", "Purchase Invoice"].forEach(
		(doctype) => {
			frappe.ui.form.on(doctype, {
				refresh(frm) {
					set_ecf_type_labels(frm);
				},
			});
		}
	);
})();