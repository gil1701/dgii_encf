from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP


BALANCE_SHEET_ROOT_TYPES = frozenset({"Asset", "Liability", "Equity"})
INCOME_STATEMENT_ROOT_TYPES = frozenset({"Income", "Expense"})
IR2_ANNEXES = frozenset({"A1", "A2", "A3", "B1", "B2", "B3", "B4"})
MONEY_QUANTUM = Decimal("0.01")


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


def build_ir2_workpaper(mapping_rows, account_balances, account_root_types):
	"""Build mapped line totals and auditable account details from ledger balances."""
	seen_accounts = set()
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
		if account in seen_accounts:
			raise ValueError(f"La cuenta {account} no puede asignarse a más de una partida.")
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

	annex_order = {annex: index for index, annex in enumerate(("A1", "A2", "A3", "B1", "B2", "B3", "B4"))}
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
		if account not in seen_accounts and _decimal(amount) != 0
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
		"mapped_account_count": len(account_rows),
		"unmapped_account_count": len(unmapped_rows),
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