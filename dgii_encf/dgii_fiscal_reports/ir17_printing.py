"""HTML rendering for the IR-17 form and its IR-6 reconciliation annex."""

from decimal import Decimal, InvalidOperation
from html import escape

from .ir17_reporting import (
    RETENTION_RATES,
    allowed_retention_rates,
    build_ir17_form_casillas,
    build_ir17_workpaper,
    calculate_ir17_liquidation,
    normalize_retention_category,
    _decimal,
)


def render_ir17_workpaper_html(report, company):
    """Render a filled IR-17 workpaper, IR-6 detail, and source-invoice appendix."""
    invoice_rows = [_row_dict(row) for row in _get(report, "invoice_rows", []) or []]
    payment_rows = [_row_dict(row) for row in _get(report, "payment_rows", []) or []]
    invoice_workpaper = build_ir17_workpaper(
        [dict(row, include_invoice=True) for row in invoice_rows], []
    )
    casillas = build_ir17_form_casillas(payment_rows)
    ir6_total = sum((_decimal(row["withheld_amount"]) for row in casillas), Decimal("0.00"))
    r9c_total = _decimal(_get(report, "r9c_withholding_total"))
    ir9_tax = _decimal(_get(report, "ir9_tax"))
    credits = _decimal(_get(report, "authorized_credits"))
    payments_on_account = _decimal(_get(report, "payments_on_account"))
    prior_balance = _decimal(_get(report, "prior_balance"))
    surcharges = _decimal(_get(report, "surcharges"))
    interest = _decimal(_get(report, "interest"))
    liquidation = calculate_ir17_liquidation(
        ir6_total,
        r9c_total,
        ir9_tax,
        credits,
        payments_on_account,
        prior_balance,
        surcharges,
        interest,
    )

    currency = str(_get(report, "currency") or "DOP").upper()
    currency_label = "RD$" if currency == "DOP" else currency

    def text(value, blank="—"):
        value = str(value or "").strip()
        return escape(value, quote=True) if value else blank

    def money(value):
        return f"{currency_label} {_decimal(value):,.2f}"

    def annex_money(value):
        return f"{_decimal(value):,.2f}"

    def percentage(value):
        return f"{_decimal(value):.2f}%"

    case_18_totals = {}
    payment_case_18_rates = []
    for row in payment_rows:
        rates = _case_18_matching_rates(row) if _payment_category_code(row) == "18" else []
        payment_case_18_rates.append(rates)
        if rates:
            rate = rates[0] if len(rates) == 1 else None
            totals = case_18_totals.setdefault(rate, [Decimal("0.00"), Decimal("0.00")])
            totals[0] += _decimal(row.get("taxable_amount"))
            totals[1] += _decimal(row.get("withheld_amount"))

    if not case_18_totals:
        case_18_rate = "—"
    elif Decimal("0.02") in case_18_totals and Decimal("0.03") in case_18_totals:
        case_18_rate = "Mixta*"
    elif None in case_18_totals:
        case_18_rate = "Ver detalle*"
    else:
        case_18_rate = percentage(next(iter(case_18_totals)) * 100)
    case_18_detail = ""
    if case_18_totals:
        parts = []
        for rate in sorted(case_18_totals, key=lambda value: (value is None, value or 0)):
            taxable, withheld = case_18_totals[rate]
            label = percentage(rate * 100) if rate is not None else "No determinada"
            parts.append(f"{label}: base {money(taxable)}; impuesto {money(withheld)}")
        case_18_detail = (
            '<div class="foot"><strong>Casilla 18 — detalle de tasas:</strong> '
            + " | ".join(parts)
            + ". Las tasas sin registro explícito se infieren de los importes cuando es posible; "
            "confirme su vigencia en la OFV.</div>"
        )

    period = str(_get(report, "fiscal_period") or "")
    display_period = f"{period[4:6]}/{period[:4]}" if len(period) == 6 else period
    company_name = _get(company, "company_name") or _get(report, "company")
    company_tax_id = _get(company, "tax_id")
    environment = str(_get(report, "ecf_environment") or "eCF")
    environment_warning = (
        "Los e-CF de TesteCF/CerteCF son datos de prueba; no se incluyen como retenciones de producción."
        if environment != "eCF"
        else ""
    )
    currency_warning = (
        f"La moneda base del sitio es {currency}; confirme la conversión a RD$ antes de usar este papel."
        if currency != "DOP"
        else ""
    )

    case_rows = "".join(
        "<tr>"
        f"<td class='case-number'>{text(row['code'])}</td>"
        f"<td>{text(row['label'])}</td>"
        f"<td class='number'>{money(row['taxable_amount'])}</td>"
        f"<td class='number'>{case_18_rate if row['code'] == '18' else percentage(row['rate'])}</td>"
        f"<td class='number'>{money(row['withheld_amount'])}</td>"
        "</tr>"
        for row in casillas
    )
    casilla_25 = ir6_total
    casilla_27 = casilla_25 + r9c_total

    payment_html = "".join(
        "<tr>"
        f"<td>{text(row.get('posting_date'))}</td>"
        f"<td>{text(row.get('ir6_payment_form'))}</td>"
        f"<td>{text(row.get('supplier_name'))}</td>"
        f"<td>{text(row.get('supplier_tax_id'))}</td>"
        f"<td>{text(row.get('beneficiary_address'))}</td>"
        f"<td>{text(_payment_category_code(row))}</td>"
        f"<td>{text(row.get('ncf') or ('No aplica — pago de construcción sin NCF' if row.get('construction_payment') else ''))}</td>"
        f"<td>{text(row.get('construction_payment_type'))}</td>"
        f"<td>{text(row.get('construction_project'))}</td>"
        f"<td>{text(row.get('source_document'))} / {text(row.get('payment_entry'))}</td>"
        f"<td class='number'>{annex_money(row.get('payment_amount'))}</td>"
        f"<td class='number'>{annex_money(row.get('taxable_amount'))}</td>"
        f"<td class='number'>{percentage(rate) if rate is not None else 'No determinada'}</td>"
        f"<td class='number'>{annex_money(row.get('withheld_amount'))}</td>"
        "</tr>"
        for row, rates in zip(payment_rows, payment_case_18_rates)
        for rate in [_payment_rate(row, rates)]
    ) or '<tr><td colspan="14">No hay asignaciones de pago clasificadas para este período.</td></tr>'
    annex_column_widths = (5.5, 7.5, 10.5, 7.5, 7.5, 4, 7.5, 5, 5, 9, 9, 9, 4, 9)
    annex_columns = "".join(
        f"<col style='width:{width}%'>" for width in annex_column_widths
    )

    invoice_html = "".join(
        "<tr>"
        f"<td>{text(row.get('source_document'))}</td>"
        f"<td>{text(row.get('supplier_name'))}</td>"
        f"<td>{text(row.get('supplier_tax_id'))}</td>"
        f"<td>{text(row.get('ncf'))}</td>"
        f"<td>{text(row.get('issue_date'))}</td>"
        f"<td>{text(_invoice_category_code(row))}</td>"
        f"<td class='number'>{money(row.get('source_amount'))}</td>"
        f"<td class='number'>{money(row.get('gross_total'))}</td>"
        f"<td class='number'>{money(row.get('taxable_amount'))}</td>"
        f"<td class='number'>{percentage(_invoice_rate(row))}</td>"
        f"<td class='number'>{money(row.get('isr_withheld'))}</td>"
        "</tr>"
        for row in invoice_workpaper["invoices"]
    ) or '<tr><td colspan="11">No hay facturas con retención ISR positiva y clasificación registrada.</td></tr>'

    r9c_attached = bool(_get(report, "r9c_annex_file"))
    ir9_attached = bool(_get(report, "ir9_annex_file"))
    declaration_type = _get(report, "declaration_type")
    declaration_label = text(declaration_type, "No indicado; confirmar en OFV")
    warnings = [
        "Papel de trabajo generado desde las fuentes registradas. No es el formulario oficial ni se presenta automáticamente ante DGII.",
        "El detalle IR-6 usa pagos contabilizados; los fondos de construcción para distribuir se registran aparte sin NCF, con cédula, proyecto, base bruta y tasa del 2%.",
        "Los valores de R9C e IR-9 se transcriben de anexos revisados; no se calculan con las facturas listadas.",
        "No incluye retenciones de nómina/IR-3 ni ITBIS retenido.",
    ]
    if environment_warning:
        warnings.append(environment_warning)
    if currency_warning:
        warnings.append(currency_warning)
    warnings_html = " ".join(f"<span>{text(warning)}</span>" for warning in warnings)

    return f"""
    <style>
      @page {{ size: letter portrait; margin: 7mm; }}
      body {{ font-family: Arial, sans-serif; font-size: 7pt; line-height: 1.08; color: #17212b; }}
      h1 {{ font-size: 14pt; margin: 0; }}
      h2 {{ font-size: 8pt; margin: 5px 0 3px; padding: 3px 4px; background: #e8edf2; }}
      p {{ margin: 2px 0; }}
      table {{ border-collapse: collapse; width: 100%; table-layout: fixed; margin: 2px 0 4px; }}
      th, td {{ border: 1px solid #687786; padding: 2px 3px; vertical-align: middle; }}
      th {{ background: #edf2f6; text-align: left; }}
      .number {{ text-align: right; white-space: nowrap; }}
      .title-row, .meta-row, .form-fields {{ width: 100%; }}
      .title-row td {{ border: 0; padding: 0 2px 3px; }}
      .brand {{ font-weight: bold; font-size: 11pt; }}
      .form-code {{ text-align: right; font-size: 12pt; font-weight: bold; }}
      .meta-row td {{ border: 0; padding: 2px; }}
      .form-fields td {{ height: 15px; }}
      .case-number {{ text-align: center; width: 5%; font-weight: bold; }}
      .case-table {{ font-size: 6.4pt; }}
      .case-table th:nth-child(1) {{ width: 5%; }}
      .case-table th:nth-child(2) {{ width: 54%; }}
      .case-table th:nth-child(3) {{ width: 16%; }}
      .case-table th:nth-child(4) {{ width: 9%; }}
      .case-table th:nth-child(5) {{ width: 16%; }}
      .liquidation td:first-child {{ width: 76%; }}
      .liquidation td:last-child {{ width: 24%; }}
      .section-title {{ font-weight: bold; }}
      .subtle {{ color: #3e4a55; font-size: 6.2pt; }}
      .notice {{ border: 1px solid #8a5a00; background: #fff7e6; padding: 3px 4px; margin: 3px 0; font-size: 6pt; }}
      .notice span {{ display: block; }}
      .signatures {{ margin-top: 5px; }}
      .signatures td {{ height: 28px; vertical-align: bottom; text-align: center; }}
      .blank {{ display: inline-block; border-bottom: 1px solid #333; min-width: 90px; height: 10px; }}
      .page-break {{ page-break-before: always; }}
      .annex {{ table-layout: fixed; width: 100%; font-size: 5.2pt; }}
      .annex th {{ font-size: 4.8pt; line-height: 1.05; vertical-align: top; }}
      .annex th, .annex td {{ padding: 2px; word-wrap: break-word; overflow-wrap: anywhere; }}
      .annex td.number {{ white-space: nowrap; font-size: 5pt; }}
      .annex td:nth-child(13) {{ white-space: normal; }}
      .appendix {{ font-size: 7pt; }}
      .foot {{ font-size: 6pt; color: #424e59; margin-top: 4px; }}
    </style>

    <section class="ir17-page">
      <table class="title-row"><tr>
        <td><div class="brand">DGII · FORMULARIO IR-17</div>
            <div><strong>DECLARACIÓN JURADA O PAGO DE OTRAS RETENCIONES Y RETRIBUCIONES COMPLEMENTARIAS</strong></div>
            <div class="subtle">Versión de referencia: {text(_get(report, 'form_version') or 'IR-17-2026 (desde julio 2026)')}</div></td>
        <td class="form-code">IR-17</td>
      </tr></table>
      <table class="meta-row"><tr>
        <td><strong>Período fiscal:</strong> {text(display_period)}</td>
        <td><strong>Tipo declaración:</strong> {declaration_label}</td>
      </tr></table>
      <h2>I. DATOS GENERALES DEL CONTRIBUYENTE</h2>
      <table class="form-fields"><tr>
        <td><strong>RNC/Cédula:</strong> {text(company_tax_id)}</td>
        <td colspan="2"><strong>Razón social/nombre:</strong> {text(company_name)}</td>
      </tr><tr>
        <td><strong>Nombre comercial:</strong> {text(_get(company, 'commercial_name'))}</td>
        <td><strong>Teléfono:</strong> {text(_get(company, 'phone_no'))}</td>
        <td><strong>Correo electrónico:</strong> {text(_get(company, 'email'))}</td>
      </tr></table>

      <h2>II. OTRAS RETENCIONES — CASILLAS 1 A 25</h2>
      <table class="case-table"><thead><tr>
        <th>Casilla</th><th>Detalle de otras retenciones</th><th class="number">Monto imponible ({text(currency_label)})</th>
        <th class="number">Tasa</th><th class="number">Impuesto ({text(currency_label)})</th>
      </tr></thead><tbody>{case_rows}
      <tr class="section-title"><td class="case-number">25</td><td>TOTAL OTRAS RETENCIONES (casillas 1 a 24)</td><td></td><td></td><td class="number">{money(casilla_25)}</td></tr>
      </tbody></table>
      {case_18_detail}

      <table class="liquidation"><tbody>
        <tr><td>26. Otras retenciones en convenios y acuerdos internacionales (viene de casilla 35 del Anexo R9C)</td><td class="number">{money(r9c_total)}</td></tr>
        <tr class="section-title"><td>27. Total de otras retenciones (casillas 25 + 26)</td><td class="number">{money(casilla_27)}</td></tr>
        <tr><td>28. Retribuciones complementarias</td><td class="number">{money(ir9_tax)}</td></tr>
        <tr class="section-title"><td>29. Impuesto a pagar (casillas 27 + 28)</td><td class="number">{money(liquidation['total_tax'])}</td></tr>
      </tbody></table>
      <div class="notice">{warnings_html}</div>
    </section>

    <section class="page-break">
      <h1>CONTINUACIÓN · FORMULARIO IR-17</h1>
      <p><strong>{text(company_name)}</strong> &nbsp; RNC/Cédula: {text(company_tax_id)} &nbsp; Período: {text(display_period)} &nbsp; Tipo: {declaration_label}</p>
      <h2>VI. LIQUIDACIÓN</h2>
      <table class="liquidation"><tbody>
        <tr><td>30. Saldos compensables autorizados (otros impuestos)</td><td class="number">{money(credits)}</td></tr>
        <tr><td>31. Pagos computables a cuenta</td><td class="number">{money(payments_on_account)}</td></tr>
        <tr><td>32. Saldo a favor anterior</td><td class="number">{money(prior_balance)}</td></tr>
        <tr class="section-title"><td>33. Diferencia a pagar (si casillas 29 - 30 - 31 - 32 es positivo)</td><td class="number">{money(liquidation['difference_to_pay'])}</td></tr>
        <tr class="section-title"><td>34. Nuevo saldo a favor (si casillas 29 - 30 - 31 - 32 es negativo)</td><td class="number">{money(liquidation['new_credit_balance'])}</td></tr>
      </tbody></table>
      <h2>VII. PENALIDADES</h2>
      <table class="liquidation"><tbody>
        <tr><td>35. Recargos</td><td class="number">{money(surcharges)}</td></tr>
        <tr><td>36. Interés indemnizatorio</td><td class="number">{money(interest)}</td></tr>
      </tbody></table>
      <h2>VIII. MONTO A PAGAR</h2>
      <table class="liquidation"><tbody>
        <tr class="section-title"><td>37. Total a pagar (casillas 33 + 35 + 36)</td><td class="number">{money(liquidation['total_to_pay'])}</td></tr>
      </tbody></table>
      <h2>IX. JURAMENTO DEL DECLARANTE</h2>
      <p>Yo <span class="blank"></span>, portador(a) de la cédula de identidad y electoral No. <span class="blank"></span>, afirmo bajo juramento que los datos consignados en esta declaración son correctos y completos y que no he omitido ni falseado dato alguno.</p>
      <table class="signatures"><tr>
        <td>En calidad de: <span class="blank"></span><br>Fecha: <span class="blank"></span></td>
        <td>Firma y sello de la empresa<br><span class="blank"></span></td>
      </tr></table>
      <h2>X. AUTORIZACIÓN DE REPRESENTACIÓN</h2>
      <p>Autorizo a <span class="blank"></span> a representarme ante la DGII para la presentación y trámite de esta declaración jurada.</p>
      <table class="signatures"><tr><td>Nombre y apellidos: <span class="blank"></span></td><td>Cédula: <span class="blank"></span></td></tr></table>
      <h2>XI. CONSTANCIA DE REPRESENTACIÓN</h2>
      <table class="signatures"><tr><td>Nombre y apellidos: <span class="blank"></span></td><td>Cédula: <span class="blank"></span></td><td>En calidad de: <span class="blank"></span></td><td>Firma: <span class="blank"></span></td></tr></table>
      <h2>XII. PARA USO DE LA DGII</h2>
      <table class="signatures"><tr><td>Fecha de presentación: <span class="blank"></span></td><td>Fecha límite de pago: <span class="blank"></span></td><td>Fecha de pago: <span class="blank"></span></td></tr><tr><td>Liquidador: <span class="blank"></span></td><td>Firma: <span class="blank"></span></td><td>Fecha: <span class="blank"></span></td></tr></table>
      <p class="foot">R9C adjunto: {text('Sí' if r9c_attached else 'No')}; IR-9 adjunto: {text('Sí' if ir9_attached else 'No')}.</p>
      <div class="notice">{warnings_html}</div>
    </section>

    <section class="page-break">
      <h1>ANEXO IR-6 · DETALLE DE OTRAS RETENCIONES</h1>
      <p><strong>{text(company_name)}</strong> &nbsp; RNC/Cédula: {text(company_tax_id)} &nbsp; Período: {text(display_period)}</p>
      <p class="subtle">Detalle basado en asignaciones de pago contabilizadas y clasificadas que se registraron para este papel de trabajo.</p>
      <table class="annex"><colgroup>{annex_columns}</colgroup><thead><tr>
        <th>Fecha</th><th>Forma de pago</th><th>Beneficiario</th><th>RNC/Cédula o pasaporte</th>
        <th>Dirección</th><th>Código concepto</th><th>NCF/e-CF</th><th>Supuesto de construcción</th><th>Proyecto</th><th>Factura / Pago</th>
        <th class="number">Monto pago ({text(currency_label)})</th><th class="number">Monto sujeto ({text(currency_label)})</th><th class="number">Tasa</th>
        <th class="number">Impuesto retenido ({text(currency_label)})</th>
      </tr></thead><tbody>{payment_html}</tbody>
      <tfoot><tr class="section-title"><td colspan="10">Totales incluidos en el anexo</td>
        <td class="number">{annex_money(sum((_decimal(row.get('payment_amount')) for row in payment_rows), Decimal('0.00')))}</td>
        <td class="number">{annex_money(sum((_decimal(row.get('taxable_amount')) for row in payment_rows), Decimal('0.00')))}</td>
        <td></td><td class="number">{annex_money(ir6_total)}</td>
      </tr></tfoot></table>
      <p class="foot">Los pagos sin concepto, monto sujeto, retención, forma de pago IR-6 o tasa conciliada no se incorporan a las casillas del formulario; revise los contadores de errores del reporte.</p>
    </section>

    <section class="page-break">
      <h1>APÉNDICE INTERNO · FACTURAS FUENTE</h1>
      <p><strong>{text(company_name)}</strong> &nbsp; RNC/Cédula: {text(company_tax_id)} &nbsp; Período: {text(display_period)}</p>
      <p class="subtle">Este apéndice conserva la referencia contable y los importes de factura; no sustituye el detalle de pago requerido por el Anexo IR-6.</p>
      <table class="appendix"><thead><tr>
        <th>Factura</th><th>Proveedor</th><th>RNC/Cédula</th><th>NCF/e-CF</th><th>Fecha comprobante</th>
        <th>Concepto asignado</th><th class="number">Base factura</th><th class="number">Total factura</th>
        <th class="number">Monto sujeto</th><th class="number">Tasa</th><th class="number">ISR registrado</th>
      </tr></thead><tbody>{invoice_html}</tbody></table>
      <p class="foot">Registros omitidos: {text(_get(report, 'unclassified_invoice_count', 0), '0')} facturas sin clasificación/base; {text(_get(report, 'rate_mismatch_invoice_count', 0), '0')} con tasa no conciliada; {text(_get(report, 'unclassified_payment_count', 0), '0')} pagos sin clasificación/importes; {text(_get(report, 'unsupported_payment_form_count', 0), '0')} formas IR-6 no admitidas; {text(_get(report, 'rate_mismatch_payment_count', 0), '0')} tasas no conciliadas; {text(_get(report, 'unaccepted_ecf_count', 0), '0')} e-CF omitidos por ambiente/estado.</p>
      <div class="notice">{warnings_html}</div>
    </section>
    """


def _row_dict(row):
    return row.as_dict() if hasattr(row, "as_dict") else dict(row)


def _get(obj, key, default=None):
    if hasattr(obj, "get"):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _payment_category_code(row):
    return (
        normalize_retention_category(row.get("retention_category"))
        or normalize_retention_category(row.get("retention_category_label"))
        or normalize_retention_category(row.get("retention_category_code"))
    )


def _invoice_category_code(row):
    return _payment_category_code(row)


def _case_18_matching_rates(row):
    matches = []
    for rate in sorted(allowed_retention_rates("18")):
        try:
            if any(
                not (declared := Decimal(str(row[field])) / divisor).is_finite()
                or abs(declared - rate) > Decimal("0.0001")
                for field, divisor in (("retention_rate", 1), ("rate", 100))
                if row.get(field) not in (None, "")
            ):
                continue
        except (InvalidOperation, TypeError, ValueError):
            continue
        candidate = dict(row, retention_rate=rate, rate=rate * 100)
        if _decimal(build_ir17_form_casillas([candidate])[17]["taxable_amount"]) > 0:
            matches.append(rate)
    return matches


def _payment_rate(row, case_18_rates):
    if row.get("rate") not in (None, ""):
        try:
            rate = Decimal(str(row.get("rate")))
            return rate if rate.is_finite() else None
        except (InvalidOperation, TypeError, ValueError):
            return None
    code = _payment_category_code(row)
    if code == "18":
        if row.get("retention_rate") not in (None, ""):
            try:
                rate = Decimal(str(row.get("retention_rate"))) * 100
                return rate if rate.is_finite() else None
            except (InvalidOperation, TypeError, ValueError):
                return None
        return case_18_rates[0] * 100 if len(case_18_rates) == 1 else None
    return RETENTION_RATES.get(code, Decimal("0.00")) * 100


def _invoice_rate(row):
    if row.get("rate") not in (None, ""):
        return _decimal(row.get("rate"))
    code = _invoice_category_code(row)
    return RETENTION_RATES.get(code, Decimal("0.00")) * 100