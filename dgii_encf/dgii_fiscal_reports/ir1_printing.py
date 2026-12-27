from decimal import Decimal, InvalidOperation
from html import escape


ANNEX_PRINT_ORDER = (
	("IRB", "Anexo B — Estado de resultados"),
	("IRA", "Anexo A — Detalle de bienes"),
)


def render_ir1_workpaper_html(report, company):
	"""Render the IRA and IRB annual workpaper in DGII annex order."""
	line_rows = [_row_dict(row) for row in _get(report, "line_rows", []) or []]
	account_rows = [_row_dict(row) for row in _get(report, "account_rows", []) or []]
	unmapped_rows = [_row_dict(row) for row in _get(report, "unmapped_rows", []) or []]
	currency = str(_get(report, "currency") or "DOP").upper()
	currency_label = "RD$" if currency == "DOP" else currency
	company_name = _get(company, "company_name") or _get(report, "company")
	company_tax_id = _get(company, "tax_id")
	unmapped_account_count = int(_get(report, "unmapped_account_count") or len(unmapped_rows))
	unmapped_line_count = sum(
		1
		for row in line_rows
		if not _truthy(row.get("is_calculated"))
		and not _decimal(row.get("account_count"))
	)
	
	def text(value, blank="—"):
		value = str(value or "").strip()
		return escape(value, quote=True) if value else blank

	def money(value):
		return f"{currency_label} {_decimal(value):,.2f}"

	def line_amount(row):
		if not _truthy(row.get("is_calculated")) and not _decimal(row.get("account_count")):
			return ""
		return f"{_decimal(row.get('amount')):,.2f}"

	sections = []
	for annex_code, title in ANNEX_PRINT_ORDER:
		rows = [row for row in line_rows if str(row.get("annex_code") or "").upper() == annex_code]
		if not rows:
			continue
		lines = "".join(
			"<tr class='{}'><td class='case-number'>{}</td><td>{}</td><td class='number'>{}</td></tr>".format(
				"calculated" if _truthy(row.get("is_calculated")) else "mapped",
				text(row.get("line_code")),
				text(row.get("line_label")),
				line_amount(row),
			)
			for row in rows
		)
		sections.append(
			f"<section class='annex-page'><h2>{escape(title)}</h2>"
			"<table class='form-table'><thead><tr><th>Casilla</th><th>Concepto</th>"
			f"<th class='number'>{escape(currency_label)}</th></tr></thead><tbody>{lines}</tbody></table></section>"
		)

	account_table = ""
	if account_rows:
		account_table = (
			"<h2>Detalle de cuentas mapeadas</h2><table class='detail-table'><thead><tr>"
			"<th>Cuenta</th><th>Nombre</th><th>Anexo</th><th>Casilla</th><th>Concepto</th>"
			f"<th class='number'>{escape(currency_label)}</th></tr></thead><tbody>"
			+ "".join(
				"<tr><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td class='number'>{}</td></tr>".format(
					text(row.get("account")),
					text(row.get("account_name")),
					text(row.get("annex_code")),
					text(row.get("line_code")),
					text(row.get("line_label")),
					money(row.get("amount")),
				)
				for row in account_rows
			)
			+ "</tbody></table>"
		)

	unmapped_table = ""
	if unmapped_rows:
		unmapped_table = (
			"<h2>Cuentas con saldo sin clasificar</h2><table class='detail-table'><thead><tr>"
			f"<th>Cuenta</th><th>Nombre</th><th>Tipo</th><th class='number'>{escape(currency_label)}</th>"
			"</tr></thead><tbody>"
			+ "".join(
				"<tr><td>{}</td><td>{}</td><td>{}</td><td class='number'>{}</td></tr>".format(
					text(row.get("account")),
					text(row.get("account_name")),
					text(row.get("root_type")),
					money(row.get("amount")),
				)
				for row in unmapped_rows
			)
			+ "</tbody></table>"
		)

	warnings = []
	if unmapped_account_count:
		warnings.append(f"{unmapped_account_count} cuenta(s) con saldo sin clasificar")
	if unmapped_line_count:
		warnings.append(f"{unmapped_line_count} casilla(s) sin cuenta asignada; el importe se muestra en blanco")
	coverage_warning = (
		"<div class='warning'><strong>Revisión pendiente:</strong> "
		+ escape(". ".join(warnings))
		+ ". Las casillas totalizadoras se calculan únicamente con las partidas mapeadas; verifica el detalle y los saldos sin clasificar.</div>"
		if warnings
		else ""
	)
	detail_section = f"<section class='detail-section'>{account_table}{unmapped_table}</section>" if account_table or unmapped_table else ""

	return f"""<style>
.ir1-workpaper {{ color:#17212b; font-family:Arial,Helvetica,sans-serif; font-size:9pt; }}
@page {{ size:letter portrait; margin:10mm; }}
.ir1-workpaper h1 {{ border-bottom:2px solid #19745d; color:#155f4c; font-size:18pt; margin:0 0 3mm; padding-bottom:2mm; }}
.ir1-workpaper h2 {{ background:#e9f1ee; border-left:3px solid #19745d; color:#155f4c; font-size:12pt; margin:5mm 0 2mm; padding:2mm; }}
.ir1-workpaper .subtitle {{ color:#4b5964; margin:0 0 4mm; }}
.ir1-workpaper .metadata {{ border-collapse:collapse; margin-bottom:4mm; width:100%; }}
.ir1-workpaper .metadata td {{ border:1px solid #b7c3c0; padding:1.6mm 2mm; width:50%; }}
.ir1-workpaper .form-table,.ir1-workpaper .detail-table {{ border-collapse:collapse; width:100%; }}
.ir1-workpaper .form-table th,.ir1-workpaper .form-table td,.ir1-workpaper .detail-table th,.ir1-workpaper .detail-table td {{ border:1px solid #aeb8b5; padding:1.4mm 1.8mm; vertical-align:top; }}
.ir1-workpaper .form-table th,.ir1-workpaper .detail-table th {{ background:#f0f3f2; text-align:left; }}
.ir1-workpaper .form-table .case-number {{ text-align:center; width:16mm; }}
.ir1-workpaper .number {{ text-align:right; white-space:nowrap; width:33mm; }}
.ir1-workpaper .calculated {{ background:#f7faf9; font-weight:bold; }}
.ir1-workpaper .notice,.ir1-workpaper .warning {{ border:1px solid #c8d2cf; margin:3mm 0; padding:2.5mm; }}
.ir1-workpaper .warning {{ background:#fff6dd; border-color:#d6b65f; }}
.ir1-workpaper .notice {{ background:#f5f7f6; font-size:8pt; }}
.ir1-workpaper .annex-page {{ page-break-after:always; }}
.ir1-workpaper .detail-section {{ page-break-before:always; }}
@media print {{ .ir1-workpaper {{ font-size:8pt; }} .ir1-workpaper .form-table {{ page-break-inside:auto; }} .ir1-workpaper tr {{ page-break-inside:avoid; }} }}
</style>
<div class='ir1-workpaper'>
<h1>Papel de trabajo anual IR-1</h1>
<p class='subtitle'>Anexos preparados con las casillas y descripciones del catálogo DGII seleccionado; revisión interna de saldos contables.</p>
<table class='metadata'><tbody>
<tr><td><strong>Contribuyente:</strong> {text(company_name)}</td><td><strong>Cédula:</strong> {text(company_tax_id)}</td></tr>
<tr><td><strong>Ejercicio fiscal:</strong> {text(_get(report, 'fiscal_year'))}</td><td><strong>Formulario/catálogo:</strong> {text(_get(report, 'form_version'))}</td></tr>
<tr><td><strong>Período:</strong> {text(_get(report, 'start_date'))} — {text(_get(report, 'end_date'))}</td><td><strong>Moneda:</strong> {text(currency)}</td></tr>
<tr><td><strong>Estado:</strong> {text(_get(report, 'generation_status'))}</td><td><strong>Consulta de saldos:</strong> {text(_get(report, 'generated_at'))}</td></tr>
</tbody></table>
{coverage_warning}
<div class='notice'><strong>Documento de revisión interna.</strong> No es el formulario oficial ni se presenta a DGII. No calcula ajustes fiscales, deducciones, créditos, impuesto liquidado ni la declaración principal IR-1. Verifica los saldos, documentos soporte, versión aplicable y tratamiento fiscal con el responsable contable antes de completar la declaración en los canales oficiales.</div>
{''.join(sections)}
{detail_section}
</div>"""


def _row_dict(row):
	if isinstance(row, dict):
		return row
	to_dict = getattr(row, "as_dict", None)
	return to_dict() if callable(to_dict) else dict(row)


def _get(value, fieldname, default=None):
	if hasattr(value, "get"):
		try:
			return value.get(fieldname, default)
		except (AttributeError, KeyError):
			return default
	return getattr(value, fieldname, default)


def _decimal(value):
	if isinstance(value, Decimal):
		return value
	try:
		return Decimal(str(value or "0"))
	except (InvalidOperation, ValueError, TypeError):
		return Decimal("0")


def _truthy(value):
	return value is True or value == 1 or str(value).strip().lower() in {"1", "true", "yes", "on"}