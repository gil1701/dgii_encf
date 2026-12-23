import frappe
from frappe import _

from dgii_encf.dgii_fiscal_reports.ir1_account_mapping import require_taxpayer_id_type
from dgii_encf.dgii_fiscal_reports.ir2_catalog import (
	get_ir2_catalog_line_record_name,
	get_supported_ir2_versions,
	validate_ir2_catalog_line,
)
from dgii_encf.dgii_fiscal_reports.ir2_reporting import validate_ir2_account_mapping


def validate_account_ir2_mapping(doc, method=None):
	fields = (
		"dgii_ir2_account_mapping",
		"dgii_ir2_catalog_line",
		"dgii_ir2_annex_code",
		"dgii_ir2_line_code",
		"dgii_ir2_line_label",
	)
	if not any(doc.get(fieldname) for fieldname in fields):
		return

	mapping_name = doc.get("dgii_ir2_account_mapping")
	mapping = (
		frappe.db.get_value(
			"DGII IR2 Account Mapping", mapping_name, ["company", "form_version"], as_dict=True
		)
		if mapping_name
		else None
	)
	mapping_company = mapping.company if mapping else None
	mapping_version = mapping.form_version if mapping else None
	if mapping_company:
		company_tax_id = frappe.db.get_value("Company", mapping_company, "tax_id")
		try:
			require_taxpayer_id_type(company_tax_id, "IR-2")
		except ValueError as error:
			frappe.throw(_(str(error)))
	if mapping_version in get_supported_ir2_versions():
		line_code = doc.get("dgii_ir2_line_code")
		selected_name = doc.get("dgii_ir2_catalog_line")
		if selected_name:
			selected_line = frappe.db.get_value(
				"DGII IR2 Catalog Line",
				selected_name,
				["form_version", "annex_code", "line_code"],
				as_dict=True,
			)
			if not selected_line:
				frappe.throw(_("La partida seleccionada no existe en el catálogo oficial."))
			if (
				selected_line.form_version != mapping_version
				or selected_line.annex_code != doc.get("dgii_ir2_annex_code")
			):
				frappe.throw(_("La partida seleccionada no coincide con la versión o el anexo."))
			line_code = selected_line.line_code
		try:
			line = validate_ir2_catalog_line(
				mapping_version,
				doc.get("dgii_ir2_annex_code"),
				line_code,
			)
		except ValueError as error:
			frappe.throw(_(str(error)))
		catalog_line_name = get_ir2_catalog_line_record_name(
			mapping_version, doc.get("dgii_ir2_annex_code"), line_code
		)
		if not catalog_line_name:
			frappe.throw(_("El catálogo IR-2 no está sincronizado; ejecuta migrate antes de asignar la partida."))
		doc.dgii_ir2_catalog_line = catalog_line_name
		doc.dgii_ir2_line_code = line["code"]
		doc.dgii_ir2_line_label = line["label"]
	try:
		validate_ir2_account_mapping(doc, mapping_company, mapping_version)
	except ValueError as error:
		frappe.throw(_(str(error)))