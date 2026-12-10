"""HTML rendering for private 606/607 review PDFs."""

from decimal import Decimal, InvalidOperation
from html import escape


_606_IDENTIFICATION_FIELDS = (
    ("supplier_tax_id", "RNC/Cédula del vendedor", "text"),
    ("identification_type", "Tipo de identificación", "text"),
    ("expense_type", "Tipo de bienes y servicios comprados", "text"),
    ("ncf", "NCF/e-CF", "text"),
    ("modified_ncf", "NCF modificado", "text"),
    ("issue_date", "Fecha del comprobante", "date"),
    ("payment_date", "Fecha de pago", "date"),
    ("source_document", "Documento ERPNext (referencia interna)", "text"),
)
_606_AMOUNT_FIELDS = (
    ("ncf", "NCF/e-CF", "text"),
    ("services_amount", "Monto facturado en servicios", "money"),
    ("goods_amount", "Monto facturado en bienes", "money"),
    ("amount", "Monto facturado (bienes + servicios)", "calculated_money"),
    ("itbis_amount", "ITBIS facturado", "money"),
    ("itbis_withheld", "ITBIS retenido", "money"),
    ("itbis_proportionality", "ITBIS sujeto a proporcionalidad", "money"),
    ("itbis_cost", "ITBIS llevado al costo", "money"),
    ("itbis_advance", "ITBIS por adelantar (calculado)", "calculated_itbis_advance"),
    ("itbis_perceived", "ITBIS percibido (inactivo; TXT vacío)", "inactive"),
    ("isr_retention_type", "Tipo de retención ISR", "text"),
    ("isr_withheld", "ISR retenido", "money"),
    ("isr_perceived", "ISR percibido (inactivo; TXT vacío)", "inactive"),
    ("isc_amount", "Impuesto selectivo al consumo", "money"),
    ("other_taxes", "Otros impuestos o tasas", "money"),
    ("legal_tip", "Propina legal", "money"),
    ("payment_method", "Forma de pago 606", "text"),
)
_607_IDENTIFICATION_FIELDS = (
    ("buyer_tax_id", "RNC/Cédula/ID del comprador", "text"),
    ("identification_type", "Tipo de identificación", "text"),
    ("ncf", "NCF/e-CF", "text"),
    ("modified_ncf", "NCF modificado", "text"),
    ("income_type", "Tipo de ingreso", "text"),
    ("issue_date", "Fecha del comprobante", "date"),
    ("retention_date", "Fecha de retención", "date"),
    ("payment_date", "Fecha de pago (informativa; no TXT)", "internal_date"),
    ("source_document", "Documento ERPNext (referencia interna)", "text"),
)
_607_AMOUNT_FIELDS = (
    ("ncf", "NCF/e-CF", "text"),
    ("amount", "Monto facturado sin impuestos", "money"),
    ("gross_total", "Total del comprobante (control interno; no TXT)", "internal_money"),
    ("itbis_amount", "ITBIS facturado", "money"),
    ("itbis_withheld", "ITBIS retenido por terceros", "money"),
    ("itbis_perceived", "ITBIS percibido (inactivo; TXT vacío)", "inactive"),
    ("isr_withheld", "ISR retenido por terceros", "money"),
    ("isr_perceived", "ISR percibido (inactivo; TXT vacío)", "inactive"),
    ("isc_amount", "Impuesto selectivo al consumo", "money"),
    ("other_taxes", "Otros impuestos o tasas", "money"),
    ("legal_tip", "Propina legal", "money"),
    ("cash_amount", "Efectivo", "money"),
    ("bank_amount", "Cheque/transferencia/depósito", "money"),
    ("card_amount", "Tarjeta débito/crédito", "money"),
    ("credit_amount", "Venta a crédito", "money"),
    ("gift_amount", "Bonos o certificados de regalo", "money"),
    ("barter_amount", "Permuta", "money"),
    ("other_payment_amount", "Otras formas de venta", "money"),
)
_607_SUMMARY_FIELDS = (
    ("consumer_summary_count", "Comprobantes de consumo"),
    ("consumer_summary_total", "Monto sin ITBIS"),
    ("consumer_summary_itbis", "ITBIS"),
    ("consumer_summary_cash_amount", "Efectivo"),
    ("consumer_summary_bank_amount", "Cheque/transferencia/depósito"),
    ("consumer_summary_card_amount", "Tarjeta débito/crédito"),
    ("consumer_summary_credit_amount", "Venta a crédito"),
    ("consumer_summary_gift_amount", "Bonos o certificados de regalo"),
    ("consumer_summary_barter_amount", "Permuta"),
    ("consumer_summary_other_payment_amount", "Otras formas de venta"),
    ("consumer_summary_unclassified_amount", "Sin clasificar/diferencia"),
)


def render_fiscal_report_review_html(report, company, report_type):
    """Render saved report rows and summary fields without changing fiscal data."""
    report_type = str(report_type or "")
    if report_type not in {"606", "607"}:
        raise ValueError("El formato del papel de revisión debe ser 606 o 607.")

    currency = _text(_get(report, "currency") or "DOP")
    company_name = _text(_get(company, "company_name") or _get(report, "company"))
    company_tax_id = _text(_get(company, "tax_id"))
    period = _text(_get(report, "fiscal_period"))
    display_period = f"{period[4:6]}/{period[:4]}" if len(period) == 6 else period
    environment = _text(_get(report, "report_environment") or "eCF")
    rows = list(_get(report, "rows", []) or [])
    audit_mode = report_type == "607" and bool(_get(report, "include_ecf_for_audit"))

    if report_type == "606":
        detail_html = _render_detail_section(
            "Detalle 606 · identificación y fechas",
            _606_IDENTIFICATION_FIELDS,
            rows,
        )
        amounts_html = _render_detail_section(
            "Detalle 606 · montos, impuestos y forma de pago",
            _606_AMOUNT_FIELDS,
            rows,
        )
        summary_fields = (
            ("total_records", "Registros cargados", "count"),
            ("ignored_sources", "Omitidos por falta de NCF", "count"),
            ("ignored_unaccepted_ecf", "e-CF omitidos por estado/ambiente", "count"),
        )
        summary_html = _render_summary(
            summary_fields,
            report,
            (("Total monto facturado (bienes + servicios)", _sum_606_rows(rows)),),
        )
        extra_html = "<p class='note'>Los campos de impuestos percibidos permanecen inactivos y se envían vacíos en el TXT. El monto facturado corresponde a servicios más bienes; el ITBIS por adelantar se calcula como ITBIS facturado menos el llevado al costo.</p>"
    else:
        detail_html = _render_detail_section(
            "Detalle 607 · identificación y fechas",
            _607_IDENTIFICATION_FIELDS,
            rows,
        )
        amounts_html = _render_detail_section(
            "Detalle 607 · montos, retenciones y formas de venta",
            _607_AMOUNT_FIELDS,
            rows,
        )
        summary_fields = (
            ("total_records", "Registros de detalle", "count"),
            ("ignored_sources", "Omitidos por falta de NCF manual", "count"),
            ("ignored_unaccepted_ecf", "e-CF omitidos por estado/ambiente", "count"),
        )
        summary_html = _render_summary(
            summary_fields,
            report,
            (("Monto facturado del detalle (sin ITBIS)", _sum_rows_field(rows, "amount")),),
        )
        extra_html = _render_607_consumer_summary(report)
        if audit_mode:
            extra_html += (
                "<div class='warning'>ADVERTENCIA: este reporte incluye e-CF para auditoría interna. "
                "No presente este detalle ni su TXT como Formato 607 ante DGII.</div>"
            )
        else:
            extra_html += (
                "<p class='note'>El detalle no incorpora e-CF. Complete por separado en la Oficina Virtual "
                "el resumen general de facturas de consumo cuando corresponda.</p>"
            )

    audit_label = (
        "Auditoría interna · contiene e-CF" if audit_mode else "Formato de revisión · sin envío automático"
    )
    return f"""<!doctype html>
<html lang="es">
<head>
  <meta charset="utf-8">
  <style>
    @page {{ size: A3 landscape; margin: 8mm; }}
    * {{ box-sizing: border-box; }}
    body {{ font-family: Arial, sans-serif; color: #17212b; font-size: 7pt; margin: 0; }}
    h1 {{ font-size: 16pt; margin: 0 0 4px; }}
    h2 {{ font-size: 9pt; margin: 12px 0 4px; color: #174b70; }}
    .subtle {{ color: #526170; }}
    .badge {{ border: 1px solid #8798a8; padding: 3px 6px; font-weight: bold; }}
    .summary, .detail {{ border-collapse: collapse; width: 100%; table-layout: fixed; }}
    .summary {{ margin: 8px 0; }}
    .summary th, .summary td, .detail th, .detail td {{
      border: 1px solid #9aa8b5; padding: 3px; vertical-align: top; overflow-wrap: anywhere;
    }}
    .summary th, .detail th {{ background: #e8eef3; text-align: left; }}
    .summary th {{ width: 20%; }}
    .detail {{ font-size: 6pt; page-break-inside: auto; }}
    .detail th {{ font-size: 5.5pt; }}
    .detail thead {{ display: table-header-group; }}
    .detail tr {{ page-break-inside: avoid; }}
    .detail td.number {{ text-align: right; white-space: nowrap; }}
    .empty {{ text-align: center; color: #526170; padding: 10px !important; }}
    .consumer {{ margin-top: 10px; width: 72%; }}
    .consumer th {{ width: 58%; }}
    .warning {{ margin: 8px 0; padding: 6px; border: 1px solid #b54708; background: #fff3e0; color: #7a2e00; font-weight: bold; }}
    .note {{ color: #526170; margin: 5px 0; }}
    .disclaimer {{ border-top: 1px solid #8798a8; margin-top: 10px; padding-top: 5px; font-weight: bold; }}
  </style>
</head>
<body>
  <h1>PAPEL DE REVISIÓN DEL FORMATO {report_type}</h1>
  <p><strong>{company_name}</strong> · RNC/Cédula: {company_tax_id} · Período: {display_period} ({period}) · Moneda: {currency}</p>
  <p><span class="badge">{audit_label}</span> &nbsp; Ambiente de e-CF: {environment} &nbsp; Reporte: {_text(_get(report, 'name'))}</p>
  {summary_html}
  {extra_html}
  {detail_html}
  {amounts_html}
  <p class="disclaimer">Este PDF es únicamente un papel interno de revisión; no sustituye el archivo TXT, la herramienta Excel de DGII ni el envío/registro correspondiente en la Oficina Virtual.</p>
</body>
</html>"""


def _render_detail_section(title, fields, rows):
    headers = "".join(f"<th>{_text(label)}</th>" for _, label, _ in fields)
    if not rows:
        body = f"<tr><td class='empty' colspan='{len(fields)}'>No hay registros cargados para este período.</td></tr>"
    else:
        body = "".join(
            "<tr>" + "".join(_render_cell(row, fieldname, kind) for fieldname, _, kind in fields) + "</tr>"
            for row in rows
        )
    return f"<h2>{_text(title)}</h2><table class='detail'><thead><tr>{headers}</tr></thead><tbody>{body}</tbody></table>"


def _render_cell(row, fieldname, kind):
    value = _get(row, fieldname)
    if kind == "calculated_money":
        value = _sum_money(_get(row, "services_amount"), _get(row, "goods_amount"))
        kind = "money"
    elif kind == "calculated_itbis_advance":
        value = _subtract_money(_get(row, "itbis_amount"), _get(row, "itbis_cost"))
        kind = "money"
    if kind == "inactive":
        rendered = "—"
    elif kind in {"money", "internal_money"}:
        rendered = _format_money(value)
    elif kind in {"date", "internal_date"}:
        rendered = _text(value)
    else:
        rendered = _text(value)
    classes = "number" if kind in {"money", "internal_money"} else ""
    return f"<td class='{classes}'>{rendered}</td>"


def _render_summary(fields, report, extra_amounts=()):
    rows = "".join(
        f"<tr><th>{_text(label)}</th><td>{_format_count(_get(report, fieldname)) if kind == 'count' else _format_money(_get(report, fieldname))}</td></tr>"
        for fieldname, label, kind in fields
    )
    rows += "".join(
        f"<tr><th>{_text(label)}</th><td>{_format_money(value)}</td></tr>"
        for label, value in extra_amounts
    )
    return f"<table class='summary'>{rows}</table>"


def _render_607_consumer_summary(report):
    rows = "".join(
        f"<tr><th>{_text(label)}</th><td>{_format_count(_get(report, fieldname)) if fieldname == 'consumer_summary_count' else _format_money(_get(report, fieldname))}</td></tr>"
        for fieldname, label in _607_SUMMARY_FIELDS
    )
    return (
        "<h2>Resumen de consumo y formas de venta para completar en OFV</h2>"
        "<p class='note'>Este resumen es complementario al detalle TXT; los importes de consumo y su ITBIS se presentan separados.</p>"
        f"<table class='summary consumer'>{rows}</table>"
    )


def _get(value, fieldname, default=None):
    if hasattr(value, "get"):
        return value.get(fieldname, default)
    return getattr(value, fieldname, default)


def _text(value):
    value = str(value or "").strip()
    return escape(value, quote=True) if value else "—"


def _format_money(value):
    try:
        amount = Decimal(str(value if value not in (None, "") else "0"))
        if not amount.is_finite():
            raise InvalidOperation
        return f"{amount:,.2f}"
    except (InvalidOperation, TypeError, ValueError):
        return "—"


def _sum_money(first, second):
    try:
        values = [Decimal(str(value if value not in (None, "") else "0")) for value in (first, second)]
        if not all(value.is_finite() for value in values):
            return None
        return sum(values, Decimal("0.00"))
    except (InvalidOperation, TypeError, ValueError):
        return None


def _subtract_money(first, second):
    total = _sum_money(first, "0")
    cost = _sum_money(second, "0")
    return total - cost if total is not None and cost is not None else None


def _sum_606_rows(rows):
    total = Decimal("0.00")
    for row in rows:
        amount = _sum_money(_get(row, "services_amount"), _get(row, "goods_amount"))
        if amount is None:
            return None
        total += amount
    return total


def _sum_rows_field(rows, fieldname):
    total = Decimal("0.00")
    for row in rows:
        amount = _sum_money(_get(row, fieldname), "0")
        if amount is None:
            return None
        total += amount
    return total


def _format_count(value):
    try:
        return str(int(value or 0))
    except (TypeError, ValueError):
        return "—"