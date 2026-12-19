from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from dgii_encf.dgii_fiscal_reports.ir2_catalog import validate_ir2_catalog_line


BALANCE_SHEET_ROOT_TYPES = frozenset({"Asset", "Liability", "Equity"})
INCOME_STATEMENT_ROOT_TYPES = frozenset({"Income", "Expense"})
IR2_ANNEXES = frozenset({"A1", "A2", "A3", "B1", "B2", "B3", "B4"})
MONEY_QUANTUM = Decimal("0.01")
COST_OF_SALES_RECONCILIATION_LABEL = (
	"Costo de venta según el libro mayor (referencia contable; no es casilla DGII)"
)


def calculate_ir2_cost_of_sales(opening_inventory, local_purchases, import_purchases, itbis_to_cost, ending_inventory):
	"""Calculate Anexo D, casilla 39, from its five documented source amounts."""
	values = (opening_inventory, local_purchases, import_purchases, itbis_to_cost, ending_inventory)
	if any(value in (None, "") for value in values):
		return None

	amounts = [_decimal(value) for value in values]
	if any(amount < 0 for amount in amounts):
		raise ValueError("Los importes de las casillas del Anexo D no pueden ser negativos.")

	opening, local, imports, itbis, ending = amounts
	return (opening + local + imports + itbis - ending).quantize(MONEY_QUANTUM, rounding=ROUND_HALF_UP)


def calculate_ir2_cost_of_sales_difference(cost_of_sales, ledger_cost_of_sales):
	if cost_of_sales in (None, "") or ledger_cost_of_sales in (None, ""):
		return None
	return (_decimal(cost_of_sales) - _decimal(ledger_cost_of_sales)).quantize(
		MONEY_QUANTUM, rounding=ROUND_HALF_UP
	)


def calculate_ir2_account_balances(entries, account_root_types, start_date, end_date):
	"""Calculate signed company-currency balances for A (as-of) and B (period) lines."""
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

		account = _get(entry, "account")
		root_type = account_root_types.get(account)
		posting_date = _get(entry, "posting_date")
		if not account or not root_type or not posting_date:
			continue
		posting = _date_string(posting_date)
		if posting > end:
			continue

		if root_type in BALANCE_SHEET_ROOT_TYPES:
			if root_type == "Asset":
				amount = _decimal(_get(entry, "debit")) - _decimal(_get(entry, "credit"))
			else:
				amount = _decimal(_get(entry, "credit")) - _decimal(_get(entry, "debit"))
		elif root_type in INCOME_STATEMENT_ROOT_TYPES:
			if posting < start or _get(entry, "voucher_type") == "Period Closing Voucher":
				continue
			if root_type == "Expense":
				amount = _decimal(_get(entry, "debit")) - _decimal(_get(entry, "credit"))
			else:
				amount = _decimal(_get(entry, "credit")) - _decimal(_get(entry, "debit"))
		else:
			continue

		balances[account] += amount

	return {
		account: amount.quantize(MONEY_QUANTUM, rounding=ROUND_HALF_UP)
		for account, amount in balances.items()
	}


def get_ir2_mapping_rows(mapping_rows, account_rows, mapping_name):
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
		if _clean(_get(account_row, "dgii_ir2_account_mapping")) != _clean(mapping_name):
			continue

		account = _clean(_get(account_row, "name"))
		account_mapping = {
			"account": account,
			"annex_code": _clean(_get(account_row, "dgii_ir2_annex_code")).upper(),
			"line_code": _clean(_get(account_row, "dgii_ir2_line_code")),
			"line_label": _clean(_get(account_row, "dgii_ir2_line_label")),
		}
		if not account or not all(
			account_mapping[fieldname] for fieldname in ("annex_code", "line_code", "line_label")
		):
			raise ValueError(
				f"Completa el anexo, el código y la descripción IR-2 en la cuenta {account or '(sin nombre)'}."
			)

		legacy_matches = legacy_by_account.get(account, [])
		if legacy_matches:
			if any(_mapping_signature(row) != _mapping_signature(account_mapping) for row in legacy_matches):
				raise ValueError(
					f"La cuenta {account} tiene una clasificación distinta en Account y en el mapeo IR-2; armoniza ambos datos."
				)
			continue
		result.append(account_mapping)

	return result


def validate_ir2_account_mapping(account, mapping_company=None, mapping_version=None):
	"""Validate the optional IR-2 classification stored on an Account document."""
	mapping_name = _clean(_get(account, "dgii_ir2_account_mapping"))
	annex_code = _clean(_get(account, "dgii_ir2_annex_code")).upper()
	line_code = _clean(_get(account, "dgii_ir2_line_code"))
	line_label = _clean(_get(account, "dgii_ir2_line_label"))
	if not any((mapping_name, annex_code, line_code, line_label)):
		return

	account_name = _clean(_get(account, "name")) or "Account"
	if _truthy(_get(account, "is_group")):
		raise ValueError("No se pueden clasificar cuentas agrupadoras en el mapeo IR-2.")
	if not mapping_name:
		raise ValueError("Selecciona el mapeo IR-2 al que pertenece esta clasificación de cuenta.")
	company = _clean(_get(account, "company"))
	if not company or mapping_company != company:
		raise ValueError("El mapeo IR-2 y la cuenta deben pertenecer a la misma empresa.")
	if not annex_code or not line_code or not line_label:
		raise ValueError(
			f"Completa el anexo, el código y la descripción IR-2 de la cuenta {account_name}."
		)
	if annex_code not in IR2_ANNEXES:
		raise ValueError(f"El anexo IR-2 {annex_code} no es válido.")
	if mapping_version:
		validate_ir2_catalog_line(mapping_version, annex_code, line_code, line_label)

	root_type = _clean(_get(account, "root_type"))
	allowed_root_types = BALANCE_SHEET_ROOT_TYPES if annex_code.startswith("A") else INCOME_STATEMENT_ROOT_TYPES
	if root_type not in allowed_root_types:
		raise ValueError(f"El anexo {annex_code} no corresponde al tipo de cuenta {root_type} de {account_name}.")
	if annex_code.startswith("B") and _clean(_get(account, "account_type")) == "Cost of Goods Sold":
		raise ValueError(
			"Las cuentas Cost of Goods Sold se concilian con el Anexo D; no se asignan a una partida ordinaria del Anexo B."
		)


def build_ir2_workpaper(
	mapping_rows,
	account_balances,
	account_root_types,
	form_version=None,
	cost_of_sales_accounts=None,
):
	"""Build mapped line totals and auditable account details from ledger balances."""
	seen_accounts = set()
	cost_of_sales_accounts = set(cost_of_sales_accounts or ())
	line_labels = {}
	line_totals = defaultdict(Decimal)
	line_account_counts = defaultdict(int)
	account_rows = []

	for row in mapping_rows or []:
		account = _clean(_get(row, "account"))
		annex_code = _clean(_get(row, "annex_code")).upper()
		line_code = _clean(_get(row, "line_code"))
		line_label = _clean(_get(row, "line_label"))
		if not account or annex_code not in IR2_ANNEXES or not line_code or not line_label:
			raise ValueError("Cada mapeo debe incluir cuenta, anexo, código y descripción de partida válidos.")
		if form_version:
			validate_ir2_catalog_line(form_version, annex_code, line_code, line_label)
		if account in seen_accounts:
			raise ValueError(f"La cuenta {account} no puede asignarse a más de una partida.")
		if account in cost_of_sales_accounts:
			raise ValueError(
				f"La cuenta {account} de Cost of Goods Sold se usa solo como referencia contable del Anexo D."
			)
		seen_accounts.add(account)

		root_type = account_root_types.get(account)
		if not root_type:
			raise ValueError(f"La cuenta mapeada {account} no existe o no pertenece a la empresa del reporte.")
		allowed_root_types = BALANCE_SHEET_ROOT_TYPES if annex_code.startswith("A") else INCOME_STATEMENT_ROOT_TYPES
		if root_type not in allowed_root_types:
			raise ValueError(
				f"El anexo {annex_code} no corresponde al tipo de cuenta {root_type} de {account}."
			)

		line_key = (annex_code, line_code)
		previous_label = line_labels.get(line_key)
		if previous_label and previous_label != line_label:
			raise ValueError(
				f"La partida {annex_code} {line_code} no puede tener descripciones distintas."
			)
		line_labels[line_key] = line_label
		amount = _decimal(account_balances.get(account, 0)).quantize(
			MONEY_QUANTUM, rounding=ROUND_HALF_UP
		)
		line_totals[line_key] += amount
		line_account_counts[line_key] += 1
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

	annex_d_ledger_cost_of_sales = Decimal("0.00")
	for account in sorted(cost_of_sales_accounts):
		if account not in account_root_types:
			raise ValueError(f"La cuenta de costo de venta {account} no existe o no pertenece a la empresa del reporte.")
		if account_root_types[account] != "Expense":
			raise ValueError(f"La cuenta de costo de venta {account} debe ser de tipo Expense.")
		amount = _decimal(account_balances.get(account, 0)).quantize(MONEY_QUANTUM, rounding=ROUND_HALF_UP)
		annex_d_ledger_cost_of_sales += amount
		if amount:
			account_rows.append(
				{
					"account": account,
					"root_type": "Expense",
					"annex_code": "D (contable)",
					"line_code": "GL",
					"line_label": COST_OF_SALES_RECONCILIATION_LABEL,
					"amount": amount,
				}
			)

	annex_order = {
		annex: index
		for index, annex in enumerate(("A1", "A2", "A3", "B1", "B2", "B3", "B4", "D (contable)"))
	}
	line_rows = [
		{
			"annex_code": annex_code,
			"line_code": line_code,
			"line_label": line_labels[(annex_code, line_code)],
			"account_count": line_account_counts[(annex_code, line_code)],
			"amount": amount.quantize(MONEY_QUANTUM, rounding=ROUND_HALF_UP),
		}
		for (annex_code, line_code), amount in sorted(
			line_totals.items(),
			key=lambda item: (
				annex_order[item[0][0]],
				_line_order_key(item[0][1]),
			),
		)
	]
	unmapped_rows = [
		{
			"account": account,
			"root_type": account_root_types[account],
			"amount": amount.quantize(MONEY_QUANTUM, rounding=ROUND_HALF_UP),
		}
		for account, amount in sorted(account_balances.items())
		if account not in seen_accounts and account not in cost_of_sales_accounts and _decimal(amount) != 0
	]
	account_rows.sort(
		key=lambda row: (
			annex_order[row["annex_code"]],
			_line_order_key(row["line_code"]),
			row["account"],
		)
	)

	return {
		"line_rows": line_rows,
		"account_rows": account_rows,
		"unmapped_rows": unmapped_rows,
		"mapped_account_count": len(seen_accounts),
		"unmapped_account_count": len(unmapped_rows),
		"annex_d_ledger_cost_of_sales": annex_d_ledger_cost_of_sales.quantize(
			MONEY_QUANTUM, rounding=ROUND_HALF_UP
		),
		"annex_d_ledger_account_count": len(cost_of_sales_accounts),
	}


def _date_string(value):
	if isinstance(value, date):
		return value.isoformat()[:10]
	return str(value or "")[:10]


def _decimal(value):
	try:
		amount = Decimal(str(value if value not in (None, "") else "0"))
		if not amount.is_finite():
			raise InvalidOperation
		return amount
	except (InvalidOperation, TypeError, ValueError):
		raise ValueError(f"Importe contable no válido: {value}") from None


def _get(row, fieldname, default=None):
	if isinstance(row, dict):
		return row.get(fieldname, default)
	getter = getattr(row, "get", None)
	return getter(fieldname, default) if callable(getter) else getattr(row, fieldname, default)


def _clean(value):
	return str(value or "").strip()


def _mapping_signature(row):
	return (
		_clean(_get(row, "annex_code")).upper(),
		_clean(_get(row, "line_code")),
		_clean(_get(row, "line_label")),
	)


def _line_order_key(value):
	try:
		number = Decimal(str(value))
		if number.is_finite():
			return 0, number
	except (InvalidOperation, TypeError, ValueError):
		pass
	return 1, str(value).casefold()


def _truthy(value):
	return str(value or "").strip().casefold() in {"1", "true", "yes", "sí", "si"}