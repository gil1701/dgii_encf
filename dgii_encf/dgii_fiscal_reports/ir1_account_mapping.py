import re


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


def validate_ir1_account_mapping_rows(mapping_rows, account_details, company):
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
		if account in seen_accounts:
			raise ValueError(f"La cuenta {account} no puede asignarse a más de una partida.")
		seen_accounts.add(account)

		account_detail = account_details.get(account)
		if not account_detail or _clean(_get(account_detail, "company")) != _clean(company):
			raise ValueError(f"La cuenta mapeada {account} no existe o no pertenece a la empresa del mapeo.")
		if _truthy(_get(account_detail, "is_group")):
			raise ValueError(f"No se pueden mapear cuentas agrupadoras: {account}.")

		root_type = _clean(_get(account_detail, "root_type"))
		allowed_root_types = BALANCE_SHEET_ROOT_TYPES if annex_code == "IRA" else INCOME_STATEMENT_ROOT_TYPES
		if root_type not in allowed_root_types:
			raise ValueError(
				f"El anexo {annex_code} no corresponde al tipo de cuenta {root_type or '(sin tipo)'} de {account}."
			)

		line_key = (annex_code, line_code)
		previous_label = line_labels.get(line_key)
		if previous_label and previous_label != line_label:
			raise ValueError(f"La partida {annex_code} {line_code} no puede tener descripciones distintas.")
		line_labels[line_key] = line_label


def _get(value, fieldname):
	if hasattr(value, "get"):
		return value.get(fieldname)
	return getattr(value, fieldname, None)


def _clean(value):
	return str(value or "").strip()


def _truthy(value):
	return value is True or value == 1 or str(value).strip().lower() in {"1", "true", "yes"}