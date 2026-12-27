from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from dgii_encf.dgii_fiscal_reports.ir1_catalog import (
	get_supported_ir1_versions,
	iter_ir1_catalog_lines,
	validate_ir1_catalog_line,
)


BALANCE_SHEET_ROOT_TYPES = frozenset({"Asset", "Liability", "Equity"})
INCOME_STATEMENT_ROOT_TYPES = frozenset({"Income", "Expense"})
MONEY_QUANTUM = Decimal("0.01")
IR1_ANNEXES = ("IRA", "IRB")

IR1_TOTAL_FORMULAS = {
	"IR-1-2018": {
		"IRA": {
			"17": {str(code): 1 for code in range(1, 17)},
			"21": {"17": 1, "18": -1, "19": -1, "20": -1},
			"28": {str(code): 1 for code in range(22, 28)},
		},
		"IRB": {
			"14": {**{str(code): 1 for code in (1, 2, 3, 4, 5, 6, 9, 10, 11, 12, 13)}, "7": -1, "8": -1},
			"20": {**{str(code): 1 for code in (15, 16, 17, 18)}, "19": -1},
			"27": {str(code): 1 for code in range(21, 27)},
			"36": {str(code): 1 for code in range(28, 36)},
			"45": {str(code): 1 for code in range(38, 45)},
			"51": {str(code): 1 for code in range(46, 51)},
			"55": {str(code): 1 for code in range(52, 55)},
			"63": {str(code): 1 for code in range(56, 63)},
			"66": {"64": 1, "65": 1},
			"67": {"14": 1, "20": -1, "27": -1, "36": -1, "37": -1, "45": -1, "51": -1, "55": -1, "63": -1, "66": -1},
		},
	},
	"IR-1-2017": {
		"IRA": {
			"17": {str(code): 1 for code in range(1, 17)},
			"21": {"17": 1, "18": -1, "19": -1, "20": -1},
			"28": {str(code): 1 for code in range(22, 28)},
		},
		"IRB": {
			"9": {**{str(code): 1 for code in range(1, 7)}, "7": -1, "8": -1},
			"14": {str(code): 1 for code in range(10, 14)},
			"15": {"9": 1, "14": 1},
			"21": {**{str(code): 1 for code in range(16, 20)}, "20": -1},
			"28": {str(code): 1 for code in range(22, 28)},
			"37": {str(code): 1 for code in range(29, 37)},
			"46": {str(code): 1 for code in range(39, 46)},
			"52": {str(code): 1 for code in range(47, 52)},
			"56": {str(code): 1 for code in range(53, 56)},
			"64": {str(code): 1 for code in range(57, 64)},
			"68": {str(code): 1 for code in range(65, 68)},
			"69": {"15": 1, "21": -1, "28": -1, "37": -1, "38": -1, "46": -1, "52": -1, "56": -1, "64": -1, "68": -1},
		},
	},
}

IR1_ABSOLUTE_FORMULA_INPUTS = {
	"IR-1-2018": {"IRB": frozenset({"7", "8", "19"})},
	"IR-1-2017": {"IRB": frozenset({"7", "8", "20"})},
}
IR1_FORMULA_LINES = {
	version: {
		annex: frozenset(formulas)
		for annex, formulas in annexes.items()
	}
	for version, annexes in IR1_TOTAL_FORMULAS.items()
}
IR1_NON_MAPPABLE_LINES = IR1_FORMULA_LINES


def is_calculated_ir1_line(form_version, annex_code, line_code):
	annex_code = _clean(annex_code).upper()
	line_code = _clean(line_code)
	if form_version in IR1_NON_MAPPABLE_LINES:
		return line_code in IR1_NON_MAPPABLE_LINES[form_version].get(annex_code, frozenset())
	return annex_code == "IRA" and line_code in {"17", "21", "28"}


def expected_ir1_root_type(annex_code, line_code):
	annex_code = _clean(annex_code).upper()
	line_code = _clean(line_code)
	if not line_code.isdigit():
		return None
	code = int(line_code)
	if annex_code == "IRA":
		if 1 <= code <= 16 or 22 <= code <= 27:
			return "Asset"
		if 18 <= code <= 20:
			return "Liability"
	elif annex_code == "IRB":
		if 1 <= code <= 13:
			return "Income"
		if code >= 15:
			return "Expense"
	return None


def calculate_ir1_account_balances(entries, account_root_types, start_date, end_date):
	"""Calculate signed normal balances for the selected annual IRA/IRB period."""
	start = _date_string(start_date)
	end = _date_string(end_date)
	if start > end:
		raise ValueError("La fecha inicial del ejercicio no puede ser posterior a la fecha final.")

	balances = defaultdict(Decimal)
	for entry in entries or []:
		if _truthy(_get(entry, "is_cancelled")):
			continue
		docstatus = _get(entry, "docstatus")
		if docstatus not in (None, "") and _decimal(docstatus) != 1:
			continue

		account = _clean(_get(entry, "account"))
		root_type = account_root_types.get(account)
		posting_date = _get(entry, "posting_date")
		if not account or not root_type or not posting_date:
			continue
		posting = _date_string(posting_date)
		if posting > end:
			continue

		if root_type in BALANCE_SHEET_ROOT_TYPES:
			amount = (
				_decimal(_get(entry, "debit")) - _decimal(_get(entry, "credit"))
				if root_type == "Asset"
				else _decimal(_get(entry, "credit")) - _decimal(_get(entry, "debit"))
			)
		elif root_type in INCOME_STATEMENT_ROOT_TYPES:
			if posting < start or _get(entry, "voucher_type") == "Period Closing Voucher":
				continue
			amount = (
				_decimal(_get(entry, "credit")) - _decimal(_get(entry, "debit"))
				if root_type == "Income"
				else _decimal(_get(entry, "debit")) - _decimal(_get(entry, "credit"))
			)
		else:
			continue

		balances[account] += amount

	return {
		account: amount.quantize(MONEY_QUANTUM, rounding=ROUND_HALF_UP)
		for account, amount in balances.items()
	}


def get_ir1_mapping_rows(mapping_rows, account_rows, mapping_name):
	"""Combine classifications stored on Account with legacy mapping table rows."""
	result = []
	legacy_by_account = defaultdict(list)
	for row in mapping_rows or []:
		mapping_row = {
			"account": _clean(_get(row, "account")),
			"annex_code": _clean(_get(row, "annex_code")).upper(),
			"line_code": _clean(_get(row, "line_code")),
			"line_label": _clean(_get(row, "line_label")),
		}
		result.append(mapping_row)
		legacy_by_account[mapping_row["account"]].append(mapping_row)

	for account_row in account_rows or []:
		if _clean(_get(account_row, "dgii_ir1_account_mapping")) != _clean(mapping_name):
			continue

		account = _clean(_get(account_row, "name"))
		account_mapping = {
			"account": account,
			"annex_code": _clean(_get(account_row, "dgii_ir1_annex_code")).upper(),
			"line_code": _clean(_get(account_row, "dgii_ir1_line_code")),
			"line_label": _clean(_get(account_row, "dgii_ir1_line_label")),
		}
		if not account or not all(account_mapping[field] for field in ("annex_code", "line_code", "line_label")):
			raise ValueError(f"Completa anexo, código y descripción IR-1 en la cuenta {account or '(sin nombre)'}.")

		legacy_matches = legacy_by_account.get(account, [])
		if legacy_matches:
			if any(_mapping_signature(row) != _mapping_signature(account_mapping) for row in legacy_matches):
				raise ValueError(
					f"La cuenta {account} tiene una clasificación distinta en Account y en el mapeo IR-1; armoniza ambos datos."
				)
			continue
		result.append(account_mapping)

	return result


def build_ir1_workpaper(mapping_rows, account_balances, account_root_types, form_version):
	"""Build official-catalog IRA/IRB lines and auditable account details."""
	if form_version not in get_supported_ir1_versions():
		raise ValueError(f"No hay un catálogo compatible para la versión IR-1 {form_version or '(sin versión)' }.")

	catalog_rows = list(iter_ir1_catalog_lines(form_version))
	catalog_lines = {
		(annex, code): {"line_label": label, "amount": Decimal("0.00"), "account_count": 0}
		for annex, code, label in (
			(row["annex_code"], row["line_code"], row["line_label"])
			for row in catalog_rows
		)
	}
	seen_accounts = set()
	account_rows = []
	formula_lines = IR1_FORMULA_LINES[form_version]
	non_mappable_lines = IR1_NON_MAPPABLE_LINES[form_version]
	absolute_inputs = IR1_ABSOLUTE_FORMULA_INPUTS[form_version]

	for row in mapping_rows or []:
		account = _clean(_get(row, "account"))
		annex_code = _clean(_get(row, "annex_code")).upper()
		line_code = _clean(_get(row, "line_code"))
		line_label = _clean(_get(row, "line_label"))
		if not account or annex_code not in IR1_ANNEXES or not line_code or not line_label:
			raise ValueError("Cada mapeo debe incluir cuenta, anexo, código y descripción IR-1 válidos.")
		try:
			validate_ir1_catalog_line(form_version, annex_code, line_code, line_label)
		except ValueError:
			raise
		if line_code in non_mappable_lines.get(annex_code, frozenset()):
			raise ValueError(
				f"La cuenta {account} no se puede asignar a la casilla totalizadora {annex_code} {line_code}."
			)
		if account in seen_accounts:
			raise ValueError(f"La cuenta {account} no puede asignarse a más de una partida IR-1.")
		seen_accounts.add(account)

		root_type = account_root_types.get(account) or _clean(_get(row, "root_type"))
		if not root_type:
			raise ValueError(f"La cuenta mapeada {account} no existe o no pertenece a la empresa del papel.")
		expected_root_type = expected_ir1_root_type(annex_code, line_code)
		allowed_root_types = BALANCE_SHEET_ROOT_TYPES if annex_code == "IRA" else INCOME_STATEMENT_ROOT_TYPES
		if root_type not in allowed_root_types or expected_root_type and root_type != expected_root_type:
			raise ValueError(f"El anexo {annex_code} no corresponde al tipo de cuenta {root_type} de {account}.")

		line = catalog_lines.get((annex_code, line_code))
		if not line or line["line_label"] != line_label:
			raise ValueError(f"La partida {annex_code} {line_code} no coincide con el catálogo IR-1 {form_version}.")
		amount = _decimal(account_balances.get(account, 0)).quantize(MONEY_QUANTUM, rounding=ROUND_HALF_UP)
		line["amount"] += amount
		line["account_count"] += 1
		account_rows.append(
			{
				"account": account,
				"root_type": root_type,
				"annex_code": annex_code,
				"line_code": line_code,
				"line_label": line_label,
				"amount": amount,
			}
		)

	for annex, formulas in IR1_TOTAL_FORMULAS[form_version].items():
		for result_code, components in formulas.items():
			total = Decimal("0.00")
			for component_code, coefficient in components.items():
				component = catalog_lines[(annex, component_code)]["amount"]
				if component_code in absolute_inputs.get(annex, frozenset()):
					component = abs(component)
				total += component * coefficient
			catalog_lines[(annex, result_code)]["amount"] = total.quantize(
				MONEY_QUANTUM, rounding=ROUND_HALF_UP
			)

	line_rows = []
	for row in catalog_rows:
		annex = row["annex_code"]
		code = row["line_code"]
		line = catalog_lines[(annex, code)]
		is_calculated = code in formula_lines.get(annex, frozenset())
		amount = line["amount"].quantize(MONEY_QUANTUM, rounding=ROUND_HALF_UP)
		if code in absolute_inputs.get(annex, frozenset()):
			amount = abs(amount)
		line_rows.append(
			{
				"annex_code": annex,
				"line_code": code,
				"line_label": line["line_label"],
				"account_count": line["account_count"],
				"amount": amount,
				"is_calculated": int(is_calculated),
			}
		)

	unmapped_rows = [
		{
			"account": account,
			"root_type": account_root_types[account],
			"amount": amount.quantize(MONEY_QUANTUM, rounding=ROUND_HALF_UP),
		}
		for account, amount in sorted(account_balances.items())
		if amount and account not in seen_accounts and account in account_root_types
	]
	return {
		"line_rows": line_rows,
		"account_rows": account_rows,
		"unmapped_rows": unmapped_rows,
		"mapped_account_count": len(seen_accounts),
		"unmapped_account_count": len(unmapped_rows),
		"unmapped_line_count": sum(
			1
			for row in line_rows
			if not row["is_calculated"] and row["account_count"] == 0
		),
	}


def _mapping_signature(row):
	return tuple(_clean(_get(row, field)) for field in ("account", "annex_code", "line_code", "line_label"))


def _date_string(value):
	if isinstance(value, datetime):
		return value.date().isoformat()
	if isinstance(value, date):
		return value.isoformat()
	return str(value or "")[:10]


def _decimal(value):
	if isinstance(value, Decimal):
		return value
	try:
		return Decimal(str(value or "0"))
	except (InvalidOperation, ValueError, TypeError):
		return Decimal("0")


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