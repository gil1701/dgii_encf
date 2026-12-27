import frappe
from frappe import _

from dgii_encf.dgii_fiscal_reports.ir1_account_mapping import (
	require_taxpayer_id_type,
	validate_ir1_account_line_selection,
	validate_ir1_account_mapping_rows,
)
from dgii_encf.dgii_fiscal_reports.ir1_catalog import get_supported_ir1_versions
from dgii_encf.dgii_fiscal_reports.ir2_catalog import (
	get_ir2_catalog_line_record_name,
	get_supported_ir2_versions,
	validate_ir2_catalog_line,
)
from dgii_encf.dgii_fiscal_reports.ir2_reporting import validate_ir2_account_mapping


IR1_ACCOUNT_MAPPING_FIELDS = (
	"dgii_ir1_account_mapping",
	"dgii_ir1_annex_code",
	"dgii_ir1_catalog_line",
	"dgii_ir1_line_code",
	"dgii_ir1_line_label",
)


def validate_account_ir1_mapping(doc, method=None):
	if not any(doc.get(fieldname) for fieldname in IR1_ACCOUNT_MAPPING_FIELDS):
		return

	mapping_name = doc.get("dgii_ir1_account_mapping")
	if not mapping_name:
		frappe.throw(_("Selecciona el mapeo IR-1 al que pertenece esta clasificación de cuenta."))

	mapping = frappe.db.get_value(
		"DGII IR1 Account Mapping",
		mapping_name,
		["company", "catalog_version", "form_version"],
		as_dict=True,
	)
	if not mapping:
		frappe.throw(_("El mapeo de cuentas IR-1 seleccionado no existe."))
	if mapping.company != doc.get("company"):
		frappe.throw(_("El mapeo IR-1 y la cuenta deben pertenecer a la misma empresa."))

	company_tax_id = frappe.db.get_value("Company", mapping.company, "tax_id")
	mapping_doc = frappe.get_doc("DGII IR1 Account Mapping", mapping_name)
	catalog_version = getattr(mapping, "catalog_version", None) or mapping.form_version
	try:
		require_taxpayer_id_type(company_tax_id, "IR-1")
		selected_line_name = doc.get("dgii_ir1_catalog_line")
		if selected_line_name:
			selected_line = frappe.db.get_value(
				"DGII IR1 Catalog Line",
				selected_line_name,
				["form_version", "annex_code", "line_code", "line_label"],
				as_dict=True,
			)
			if not selected_line:
				frappe.throw(_("La partida seleccionada no existe en el catálogo oficial."))
			if (
				selected_line.form_version != catalog_version
				or selected_line.annex_code != doc.get("dgii_ir1_annex_code")
			):
				frappe.throw(_("La partida seleccionada no coincide con la versión o el anexo."))
			if doc.get("dgii_ir1_line_code") != selected_line.line_code:
				doc.dgii_ir1_line_code = selected_line.line_code
			if doc.get("dgii_ir1_line_label") != selected_line.line_label:
				doc.dgii_ir1_line_label = selected_line.line_label

		validate_ir1_account_line_selection(
			{
				"annex_code": doc.get("dgii_ir1_annex_code"),
				"line_code": doc.get("dgii_ir1_line_code"),
				"line_label": doc.get("dgii_ir1_line_label"),
			},
			mapping_doc.get("line_catalog") or [],
			mapping_doc.get("accounts") or [],
			catalog_version=catalog_version if catalog_version in get_supported_ir1_versions() else None,
		)
		validate_ir1_account_mapping_rows(
			[
				{
					"account": doc.get("name"),
					"annex_code": doc.get("dgii_ir1_annex_code"),
					"line_code": doc.get("dgii_ir1_line_code"),
					"line_label": doc.get("dgii_ir1_line_label"),
				}
			],
			{
				doc.get("name"): {
					"company": doc.get("company"),
					"root_type": doc.get("root_type"),
					"is_group": doc.get("is_group"),
				}
			},
			doc.get("company"),
			catalog_version=catalog_version if catalog_version in get_supported_ir1_versions() else None,
		)
	except ValueError as error:
		frappe.throw(_(str(error)))


def sync_account_ir1_mapping(doc, method=None):
	mapping_name = doc.get("dgii_ir1_account_mapping")
	account_name = doc.get("name")
	previous = doc.get_doc_before_save() if callable(getattr(doc, "get_doc_before_save", None)) else None
	previous_mapping = (
		previous.get("dgii_ir1_account_mapping")
		if previous and hasattr(previous, "get")
		else getattr(previous, "dgii_ir1_account_mapping", None)
	)

	if mapping_name:
		row = {
			"account": account_name,
			"annex_code": doc.get("dgii_ir1_annex_code"),
			"line_code": doc.get("dgii_ir1_line_code"),
			"line_label": doc.get("dgii_ir1_line_label"),
		}
		_update_ir1_mapping_row(mapping_name, account_name, row)
	elif previous_mapping:
		_update_ir1_mapping_row(previous_mapping, account_name, None)


def _update_ir1_mapping_row(mapping_name, account_name, replacement):
	mapping = frappe.get_doc("DGII IR1 Account Mapping", mapping_name)
	existing = [row for row in mapping.get("accounts") or [] if row.get("account") == account_name]
	if replacement and len(existing) == 1 and all(
		str(existing[0].get(fieldname) or "") == str(replacement.get(fieldname) or "")
		for fieldname in ("annex_code", "line_code", "line_label")
	):
		return
	if not replacement and not existing:
		return

	rows = [
		row.as_dict() if hasattr(row, "as_dict") else dict(row)
		for row in mapping.get("accounts") or []
		if row.get("account") != account_name
	]
	if replacement:
		rows.append(replacement)
	mapping.set("accounts", rows)
	mapping.save()


def validate_account_ir2_mapping(doc, method=None):
	validate_account_ir1_mapping(doc)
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