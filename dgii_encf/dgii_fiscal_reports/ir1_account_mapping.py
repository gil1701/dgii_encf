import re

import frappe

from dgii_encf.dgii_fiscal_reports.ir1_catalog import (
	get_supported_ir1_versions,
	iter_ir1_catalog_lines,
	validate_ir1_catalog_line,
)
from dgii_encf.dgii_fiscal_reports.ir1_reporting import (
	expected_ir1_root_type,
	is_calculated_ir1_line,
)


BALANCE_SHEET_ROOT_TYPES = frozenset({"Asset", "Liability", "Equity"})
INCOME_STATEMENT_ROOT_TYPES = frozenset({"Income", "Expense"})
IR1_ANNEXES = frozenset({"IRA", "IRB"})


def classify_taxpayer_id(tax_id):
	"""Classify Dominican tax identifiers by their documented digit length."""
	value = str(tax_id or "").strip()
	if any(
		not (character.isascii() and character.isdigit())
		and not character.isspace()
		and character not in "-."
		for character in value
	):
		raise ValueError("La identificación debe ser una cédula de 11 dígitos o un RNC de 9 dígitos.")

	digits = re.sub(r"[\s.-]", "", value)
	if len(digits) == 11:
		return "cedula"
	if len(digits) == 9:
		return "rnc"
	raise ValueError("La identificación debe ser una cédula de 11 dígitos o un RNC de 9 dígitos.")


def require_taxpayer_id_type(tax_id, form_type):
	"""Require the identifier type used by the selected annual income tax return."""
	identifier_type = classify_taxpayer_id(tax_id)
	if form_type == "IR-1" and identifier_type != "cedula":
		raise ValueError("El mapeo IR-1 requiere una cédula de 11 dígitos en Company.tax_id.")
	if form_type == "IR-2" and identifier_type != "rnc":
		raise ValueError("El mapeo IR-2 requiere un RNC de 9 dígitos en Company.tax_id.")
	if form_type not in {"IR-1", "IR-2"}:
		raise ValueError(f"El formulario de renta {form_type} no es compatible con esta validación.")
	return identifier_type


def validate_ir1_line_catalog_rows(catalog_rows):
	"""Validate the version-specific line choices confirmed by the user."""
	seen_lines = set()
	for row in catalog_rows or []:
		annex_code = _clean(_get(row, "annex_code")).upper()
		line_code = _clean(_get(row, "line_code"))
		line_label = _clean(_get(row, "line_label"))
		if annex_code not in IR1_ANNEXES:
			raise ValueError("El anexo del catálogo IR-1 debe ser IRA o IRB.")
		if not line_code or not line_label:
			raise ValueError("Cada partida del catálogo IR-1 debe incluir código y descripción.")
		line_key = (annex_code, line_code)
		if line_key in seen_lines:
			raise ValueError(f"El código de partida {annex_code} {line_code} ya está definido en este mapeo.")
		seen_lines.add(line_key)


def validate_ir1_account_line_selection(selection, catalog_rows, mapping_rows=None, catalog_version=None):
	"""Require an account classification to match a configured or existing option."""
	annex_code = _clean(_get(selection, "annex_code")).upper()
	line_code = _clean(_get(selection, "line_code"))
	line_label = _clean(_get(selection, "line_label"))
	if catalog_version:
		line = validate_ir1_catalog_line(catalog_version, annex_code, line_code, line_label)
		if is_calculated_ir1_line(catalog_version, annex_code, line_code):
			raise ValueError(f"La casilla {annex_code} {line_code} es calculada y no admite cuentas mapeadas.")
		return line
	if annex_code not in IR1_ANNEXES:
		raise ValueError("El anexo IR-1 debe ser IRA o IRB.")
	if not line_code or not line_label:
		raise ValueError("Cada mapeo IR-1 debe incluir código y descripción de partida.")

	available = {}
	for row in list(catalog_rows or []) + list(mapping_rows or []):
		row_annex = _clean(_get(row, "annex_code")).upper()
		row_code = _clean(_get(row, "line_code"))
		row_label = _clean(_get(row, "line_label"))
		if row_annex == annex_code and row_code and row_label:
			available.setdefault(row_code, row_label)

	if not available:
		raise ValueError(f"Configura partidas confirmadas para el anexo {annex_code} en el mapeo IR-1 seleccionado.")
	if line_code not in available:
		raise ValueError(f"El código de partida {line_code} no está disponible en el catálogo {annex_code}.")
	if line_label != available[line_code]:
		raise ValueError(f"La descripción de la partida {annex_code} {line_code} no coincide con la opción configurada.")
	if is_calculated_ir1_line(catalog_version, annex_code, line_code):
		raise ValueError(f"La casilla {annex_code} {line_code} es calculada y no admite cuentas mapeadas.")


@frappe.whitelist()
def get_ir1_line_options(mapping_name, annex_code):
	"""Return configured and historical line options for one mapping version and annex."""
	annex_code = _clean(annex_code).upper()
	if annex_code not in IR1_ANNEXES or not mapping_name:
		return []

	mapping = frappe.get_doc("DGII IR1 Account Mapping", mapping_name)
	mapping.check_permission("read")
	options = {}
	catalog_version = _clean(_get(mapping, "catalog_version"))
	if catalog_version in get_supported_ir1_versions():
		for row in iter_ir1_catalog_lines(catalog_version):
			if row["annex_code"] == annex_code and not is_calculated_ir1_line(
				catalog_version, annex_code, row["line_code"]
			):
				options.setdefault(row["line_code"], row["line_label"])

	for source in (mapping.get("line_catalog") or [], mapping.get("accounts") or []):
		for row in source:
			if _clean(_get(row, "annex_code")).upper() != annex_code:
				continue
			line_code = _clean(_get(row, "line_code"))
			line_label = _clean(_get(row, "line_label"))
			if line_code and line_label and not is_calculated_ir1_line(catalog_version, annex_code, line_code):
				options.setdefault(line_code, line_label)

	return [
		{"line_code": code, "line_label": options[code]}
		for code in sorted(options, key=_line_code_sort_key)
	]


def validate_ir1_account_mapping_rows(mapping_rows, account_details, company, catalog_version=None):
	"""Validate IR-1 account mappings without assuming official line codes."""
	seen_accounts = set()
	line_labels = {}

	for row in mapping_rows or []:
		account = _clean(_get(row, "account"))
		annex_code = _clean(_get(row, "annex_code")).upper()
		line_code = _clean(_get(row, "line_code"))
		line_label = _clean(_get(row, "line_label"))
		if not account or not line_code or not line_label:
			raise ValueError("Cada mapeo IR-1 debe incluir cuenta, código y descripción de partida.")
		if annex_code not in IR1_ANNEXES:
			raise ValueError("El anexo IR-1 debe ser IRA o IRB.")
		if is_calculated_ir1_line(catalog_version, annex_code, line_code):
			raise ValueError(f"La casilla {annex_code} {line_code} es calculada y no admite cuentas mapeadas.")
		if account in seen_accounts:
			raise ValueError(f"La cuenta {account} no puede asignarse a más de una partida.")
		seen_accounts.add(account)

		account_detail = account_details.get(account)
		if not account_detail or _clean(_get(account_detail, "company")) != _clean(company):
			raise ValueError(f"La cuenta mapeada {account} no existe o no pertenece a la empresa del mapeo.")
		if _truthy(_get(account_detail, "is_group")):
			raise ValueError(f"No se pueden mapear cuentas agrupadoras: {account}.")

		root_type = _clean(_get(account_detail, "root_type"))
		expected_root_type = expected_ir1_root_type(annex_code, line_code)
		allowed_root_types = BALANCE_SHEET_ROOT_TYPES if annex_code == "IRA" else INCOME_STATEMENT_ROOT_TYPES
		if root_type not in allowed_root_types or expected_root_type and root_type != expected_root_type:
			raise ValueError(
				f"El anexo o casilla {annex_code} {line_code} no corresponde al tipo de cuenta "
				f"{root_type or '(sin tipo)'} de {account}."
			)

		line_key = (annex_code, line_code)
		previous_label = line_labels.get(line_key)
		if previous_label and previous_label != line_label:
			raise ValueError(f"La partida {annex_code} {line_code} no puede tener descripciones distintas.")
		line_labels[line_key] = line_label


def _get(value, fieldname):
	if hasattr(value, "get"):
		try:
			return value.get(fieldname)
		except (AttributeError, KeyError):
			return None
	return getattr(value, fieldname, None)


def _clean(value):
	return str(value or "").strip()


def _truthy(value):
	return value is True or value == 1 or str(value).strip().lower() in {"1", "true", "yes"}


def _line_code_sort_key(line_code):
	if line_code.isdigit():
		return 0, int(line_code)
	return 1, line_code.casefold()