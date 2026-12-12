"""Pure transformation helpers for the IR-17 internal reconciliation workpaper."""

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import re


RETENTION_CATEGORY_LABELS = {
    "1": "1 - Alquileres",
    "2": "2 - Honorarios por servicios independientes",
    "3": "3 - Premios",
    "4": "4 - Transferencia de título y propiedades",
    "5": "5 - Dividendos",
    "6": "6 - Intereses a personas jurídicas o entidades no residentes (Ley 253-12)",
    "7": "7 - Intereses a personas jurídicas o entidades no residentes (Ley 57-2007)",
    "8": "8 - Intereses a personas físicas no residentes (Ley 253-12)",
    "9": "9 - Intereses a personas físicas no residentes (Leyes 57-2007 y 253-12)",
    "10": "10 - Remesas al exterior (Ley 253-12)",
    "11": "11 - Intereses pagados por entidades no financieras a personas físicas residentes",
    "12": "12 - Pagos a proveedores del Estado (Ley 253-12)",
    "13": "13 - Juegos telefónicos",
    "14": "14 - Ganancia de capital",
    "15": "15 - Juegos vía internet",
    "16": "16 - Otras rentas (Ley 11-92, Art. 309 lit. f, modificado por Ley 30-26)",
    "17": "17 - Otras rentas (Decreto 139-98, Art. 70 lit. a y b)",
    "18": "18 - Otras retenciones (Norma 07-2007, modificada por Ley 30-26)",
    "19": "19 - Intereses de entidades financieras a personas jurídicas residentes",
    "20": "20 - Intereses de entidades financieras a personas físicas residentes",
    "21": "21 - Compra de ganado bovino a proveedores informales",
    "22": "22 - Regalías o derechos pagados a no residentes",
    "23": "23 - Software, publicidad en línea y almacenamiento pagados a no residentes",
    "24": "24 - Remesas al exterior mayores a RD$1,000 millones",
}
IR17_FORM_CASE_LABELS = {
    "1": "ALQUILERES",
    "2": "HONORARIOS POR SERVICIOS INDEPENDIENTES",
    "3": "PREMIOS (Ley 253-12)",
    "4": "TRANSFERENCIA DE TÍTULO Y PROPIEDADES",
    "5": "DIVIDENDOS (Ley 253-12)",
    "6": "INTERESES A PERSONAS JURÍDICAS O ENTIDADES NO RESIDENTES (Ley 253-12)",
    "7": "INTERESES A PERSONAS JURÍDICAS O ENTIDADES NO RESIDENTES (Ley 57-2007)",
    "8": "INTERESES A PERSONAS FÍSICAS NO RESIDENTES (Ley 253-12)",
    "9": "INTERESES A PERSONAS FÍSICAS NO RESIDENTES (Leyes 57-2007 y 253-12)",
    "10": "REMESAS AL EXTERIOR (Ley 253-12)",
    "11": "INTERESES PAGADOS POR ENTIDADES NO FINANCIERAS A PERSONAS FÍSICAS RESIDENTES",
    "12": "PAGOS A PROVEEDORES DEL ESTADO (Ley 253-12)",
    "13": "JUEGOS TELEFÓNICOS (Norma 08-2011)",
    "14": "GANANCIA DE CAPITAL (Norma 07-2011)",
    "15": "JUEGOS VÍA INTERNET (Ley 139-11, Art. 7)",
    "16": "OTRAS RENTAS (Ley 11-92, Art. 309 Lit. f modificado por Ley 30-26)",
    "17": "OTRAS RENTAS (Decreto 139-98, Art. 70 Lit. a y b)",
    "18": "OTRAS RETENCIONES (Norma 07-2007 modificado por Ley 30-26)",
    "19": "INTERESES PAGADOS POR ENTIDADES FINANCIERAS A PERSONAS JURÍDICAS RESIDENTES (Norma 13-2011)",
    "20": "INTERESES PAGADOS POR ENTIDADES FINANCIERAS A PERSONAS FÍSICAS RESIDENTES (Ley 253-12)",
    "21": "ADQUISICIÓN DE BIENES DE PERSONAS FÍSICAS DEDICADAS AL SUBSECTOR DE GANADERÍA DE CARNE BOVINA QUE SON PROVEEDORES INFORMALES (NORMA 04-25)",
    "22": "REGALÍAS O DERECHOS PAGADOS A NO RESIDENTES (Art. 305-1 introducido por la Ley 30-26)",
    "23": "LICENCIAS DE SOFTWARE, PUBLICIDAD EN LÍNEA Y ALMACENAMIENTO DE DATOS A NO RESIDENTES (Art. 305-2 introducido por la Ley 30-26)",
    "24": "REMESAS AL EXTERIOR (Mayores a 1,000 millones - Ley 30-26)",
}
RETENTION_RATES = {
    "1": Decimal("0.15"), "2": Decimal("0.15"), "3": Decimal("0.25"),
    "4": Decimal("0.02"), "5": Decimal("0.10"), "6": Decimal("0.10"),
    "7": Decimal("0.05"), "8": Decimal("0.10"), "9": Decimal("0.05"),
    "10": Decimal("0.27"), "11": Decimal("0.10"), "12": Decimal("0.05"),
    "13": Decimal("0.05"), "14": Decimal("0.01"), "15": Decimal("0.10"),
    "16": Decimal("0.15"), "17": Decimal("0.03"), "18": Decimal("0.03"),
    "19": Decimal("0.01"), "20": Decimal("0.10"), "21": Decimal("0.01"),
    "22": Decimal("0.15"), "23": Decimal("0.15"), "24": Decimal("0.30"),
}
IR6_PAYMENT_FORMS = {
    "EFECTIVO",
    "CHEQUES/TRANSFERENCIAS/DEPÓSITO",
    "TARJETA CRÉDITO/DÉBITO",
    "COMPRA A CRÉDITO",
    "PERMUTA",
    "NOTA DE CRÉDITO",
    "MIXTO",
}
PAYMENT_METHOD_TO_IR6_FORM = {
    "efectivo": "EFECTIVO",
    "cheque": "CHEQUES/TRANSFERENCIAS/DEPÓSITO",
    "transferencia": "CHEQUES/TRANSFERENCIAS/DEPÓSITO",
    "depósito": "CHEQUES/TRANSFERENCIAS/DEPÓSITO",
    "tarjeta de débito": "TARJETA CRÉDITO/DÉBITO",
    "tarjeta de crédito": "TARJETA CRÉDITO/DÉBITO",
    "permuta": "PERMUTA",
    "notas de crédito": "NOTA DE CRÉDITO",
}
CENT = Decimal("0.01")


def is_valid_retention_rate(category, rate):
    """Check a rate against the current IR-6 table, including the two documented code-18 cases."""
    category = normalize_retention_category(category)
    rate = _decimal(rate)
    return any(abs(rate - allowed_rate) <= Decimal("0.0001") for allowed_rate in allowed_retention_rates(category))


def allowed_retention_rates(category):
    category = normalize_retention_category(category)
    if category == "18":
        return {Decimal("0.02"), Decimal("0.03")}
    return {RETENTION_RATES.get(category, Decimal("0.00"))}


def resolve_retention_rate(category, taxable_amount, withheld_amount):
    """Resolve an allowed percentage from a rounded configured withholding amount."""
    taxable = _decimal(taxable_amount)
    withheld = _decimal(withheld_amount)
    allowed = allowed_retention_rates(category)
    matches = [
        (abs((taxable * rate).quantize(CENT, rounding=ROUND_HALF_UP) - withheld), rate)
        for rate in allowed
        if abs((taxable * rate).quantize(CENT, rounding=ROUND_HALF_UP) - withheld) <= Decimal("0.02")
    ]
    if matches:
        return min(matches, key=lambda match: (match[0], -match[1]))[1]
    return RETENTION_RATES.get(normalize_retention_category(category), Decimal("0.00"))


def build_ir17_workpaper(invoice_sources, payment_sources):
    """Build IR-6 rows only from explicit IR-17 classifications and reconciled payment data."""
    invoices = []
    payment_rows = []
    invoice_by_name = {}
    invoice_totals = {}
    payment_totals = {}
    retention_totals = {}
    unclassified_invoices = 0
    unclassified_payments = 0
    invoice_rate_mismatches = 0
    unsupported_payment_forms = 0
    rate_mismatches = 0

    for source in invoice_sources or []:
        source = dict(source)
        source_name = str(source.get("source_document") or "").strip()
        withheld = _decimal(source.get("isr_withheld"))
        taxable = _decimal(source.get("taxable_amount"))
        if not source_name:
            continue

        category = normalize_retention_category(source.get("retention_category"))
        if not category or taxable <= 0:
            if source.get("include_invoice", True) and withheld > 0:
                unclassified_invoices += 1
            continue

        rate = (
            _decimal(source.get("retention_rate"))
            if source.get("retention_rate") not in (None, "")
            else resolve_retention_rate(category, taxable, withheld)
        )
        if not is_valid_retention_rate(category, rate):
            invoice_rate_mismatches += 1
            continue
        include_invoice = source.get("include_invoice", True)
        if include_invoice and withheld > 0:
            expected_withheld = (taxable * rate).quantize(CENT, rounding=ROUND_HALF_UP)
            if abs(expected_withheld - withheld) > Decimal("0.02"):
                invoice_rate_mismatches += 1
                continue

        source["retention_category_code"] = category
        source["retention_category_label"] = RETENTION_CATEGORY_LABELS[category]
        source["rate"] = _format_money(rate * 100)
        source["taxable_amount"] = _format_money(taxable)
        source["isr_withheld"] = _format_money(withheld)
        source["source_amount"] = _format_money(source.get("source_amount"))
        source["gross_total"] = _format_money(source.get("gross_total"))
        invoice_by_name[source_name] = source

        if not include_invoice or withheld <= 0:
            continue

        invoices.append(source)
        totals = invoice_totals.setdefault(
            category,
            {"retention_category_label": RETENTION_CATEGORY_LABELS[category], "isr_withheld": Decimal("0.00")},
        )
        totals["isr_withheld"] += withheld

    for source in payment_sources or []:
        source = dict(source)
        invoice_name = str(source.get("source_document") or "").strip()
        invoice = invoice_by_name.get(invoice_name)
        is_construction_payment = bool(source.get("construction_payment"))
        payment_amount = _decimal(source.get("payment_amount"))
        taxable = _decimal(source.get("taxable_amount"))
        withheld = _decimal(source.get("withheld_amount"))
        if (not invoice and not is_construction_payment) or payment_amount <= 0:
            continue

        category = normalize_retention_category(source.get("retention_category"))
        if (
            not category
            or (invoice and category != invoice["retention_category_code"])
            or (is_construction_payment and category != "18")
            or taxable <= 0
            or withheld <= 0
        ):
            unclassified_payments += 1
            continue

        payment_form = normalize_ir6_payment_form(source.get("payment_method"))
        if not payment_form:
            unsupported_payment_forms += 1
            continue

        if source.get("retention_rate") not in (None, ""):
            rate = _decimal(source.get("retention_rate"))
        elif is_construction_payment and source.get("rate") not in (None, ""):
            rate = _decimal(source.get("rate")) / 100
        else:
            rate = RETENTION_RATES[category]
        if rate <= 0 or rate > 1:
            unclassified_payments += 1
            continue
        if not is_valid_retention_rate(category, rate):
            rate_mismatches += 1
            continue
        expected_withheld = (taxable * rate).quantize(CENT, rounding=ROUND_HALF_UP)
        if abs(expected_withheld - withheld) > Decimal("0.02"):
            rate_mismatches += 1
            continue

        source["supplier_name"] = source.get("supplier_name") or (invoice.get("supplier_name") if invoice else "") or ""
        source["supplier_tax_id"] = source.get("supplier_tax_id") or (invoice.get("supplier_tax_id") if invoice else "") or ""
        source["beneficiary_address"] = source.get("beneficiary_address") or (invoice.get("beneficiary_address") if invoice else "") or ""
        source["ncf"] = source.get("ncf") or (invoice.get("ncf") if invoice else "") or ""
        source["retention_category_code"] = category
        source["retention_category_label"] = RETENTION_CATEGORY_LABELS[category]
        source["ir6_payment_form"] = payment_form
        source["rate"] = _format_money(rate * 100)
        source["payment_amount"] = _format_money(payment_amount)
        source["taxable_amount"] = _format_money(taxable)
        source["withheld_amount"] = _format_money(withheld)
        payment_rows.append(source)
        payment_totals[payment_form] = payment_totals.get(payment_form, Decimal("0.00")) + payment_amount
        retention_totals[category] = retention_totals.get(category, Decimal("0.00")) + withheld

    invoices.sort(key=lambda row: (str(row.get("issue_date") or ""), row.get("source_document") or ""))
    payment_rows.sort(
        key=lambda row: (
            str(row.get("posting_date") or ""),
            row.get("payment_entry") or "",
            row.get("source_document") or "",
        )
    )

    return {
        "invoices": invoices,
        "payment_rows": payment_rows,
        "invoice_totals_by_retention_category": {
            code: {
                **values,
                "isr_withheld": _format_money(values["isr_withheld"]),
            }
            for code, values in sorted(invoice_totals.items())
        },
        "payment_totals_by_ir6_form": {
            method: _format_money(amount) for method, amount in sorted(payment_totals.items())
        },
        "total_isr_withheld": _format_money(
            sum((_decimal(row.get("isr_withheld")) for row in invoices), Decimal("0.00"))
        ),
        "total_payment_allocated": _format_money(
            sum((_decimal(row.get("payment_amount")) for row in payment_rows), Decimal("0.00"))
        ),
        "ir17_other_retention_total": _format_money(sum(retention_totals.values(), Decimal("0.00"))),
        "ir17_retention_totals_by_category": {
            code: _format_money(amount) for code, amount in sorted(retention_totals.items(), key=lambda item: int(item[0]))
        },
        "ir17_casillas": build_ir17_form_casillas(payment_rows),
        "unclassified_invoice_count": unclassified_invoices,
        "unclassified_payment_count": unclassified_payments,
        "rate_mismatch_invoice_count": invoice_rate_mismatches,
        "unsupported_payment_form_count": unsupported_payment_forms,
        "rate_mismatch_payment_count": rate_mismatches,
    }


def build_ir17_form_casillas(payment_rows):
    """Aggregate validated IR-6 payment data into IR-17 casillas 1 through 24."""
    totals = {
        code: {"taxable_amount": Decimal("0.00"), "withheld_amount": Decimal("0.00")}
        for code in IR17_FORM_CASE_LABELS
    }

    for source in payment_rows or []:
        category = normalize_retention_category(source.get("retention_category"))
        if not category:
            category = normalize_retention_category(source.get("retention_category_label"))
        if not category:
            category = normalize_retention_category(source.get("retention_category_code"))
        if not category:
            continue

        taxable = _decimal(source.get("taxable_amount"))
        withheld = _decimal(source.get("withheld_amount"))
        payment_form = source.get("ir6_payment_form") or normalize_ir6_payment_form(
            source.get("payment_method")
        )
        if payment_form not in IR6_PAYMENT_FORMS or taxable <= 0 or withheld <= 0:
            continue

        allowed_rates = allowed_retention_rates(category)
        if category == "18":
            for field, divisor in (("retention_rate", 1), ("rate", 100)):
                value = source.get(field)
                if value in (None, ""):
                    continue
                try:
                    rate = Decimal(str(value)) / divisor
                    if not rate.is_finite():
                        raise InvalidOperation
                    allowed_rates = {
                        allowed for allowed in allowed_rates if abs(rate - allowed) <= Decimal("0.0001")
                    }
                except (InvalidOperation, TypeError, ValueError):
                    allowed_rates = set()
        if not any(
            abs((taxable * rate).quantize(CENT, rounding=ROUND_HALF_UP) - withheld) <= Decimal("0.02")
            for rate in allowed_rates
        ):
            continue

        totals[category]["taxable_amount"] += taxable
        totals[category]["withheld_amount"] += withheld

    return [
        {
            "code": code,
            "label": IR17_FORM_CASE_LABELS[code],
            "taxable_amount": _format_money(values["taxable_amount"]),
            "rate": _format_money(RETENTION_RATES[code] * 100),
            "withheld_amount": _format_money(values["withheld_amount"]),
        }
        for code, values in sorted(totals.items(), key=lambda item: int(item[0]))
    ]


def normalize_retention_category(value):
    match = re.match(r"\s*(\d{1,2})(?:\s*-|\s*$)", str(value or ""))
    return match.group(1) if match and match.group(1) in RETENTION_CATEGORY_LABELS else ""


def normalize_ir6_payment_form(value):
    normalized = " ".join(str(value or "").strip().casefold().split())
    direct_value = str(value or "").strip().upper()
    if direct_value in IR6_PAYMENT_FORMS:
        return direct_value
    return PAYMENT_METHOD_TO_IR6_FORM.get(normalized, "")


def calculate_ir17_liquidation(
    ir6_total,
    r9c_total,
    ir9_tax,
    authorized_credits,
    payments_on_account,
    prior_balance,
    surcharges,
    interest,
):
    total_tax = sum(
        (_decimal(value) for value in (ir6_total, r9c_total, ir9_tax)), Decimal("0.00")
    )
    credits = sum(
        (_decimal(value) for value in (authorized_credits, payments_on_account, prior_balance)),
        Decimal("0.00"),
    )
    difference = max(total_tax - credits, Decimal("0.00"))
    new_credit = max(credits - total_tax, Decimal("0.00"))
    total_to_pay = difference + _decimal(surcharges) + _decimal(interest)
    return {
        "total_tax": _format_money(total_tax),
        "difference_to_pay": _format_money(difference),
        "new_credit_balance": _format_money(new_credit),
        "total_to_pay": _format_money(total_to_pay),
    }


def get_ir17_form_version(period):
    period = str(period or "")
    if re.fullmatch(r"\d{6}", period) and period >= "202607" and 1 <= int(period[4:]) <= 12:
        return "IR-17-2026 (vigente desde julio de 2026)"
    return "Verificar versión IR-17 aplicable en OFV"


def _decimal(value):
    try:
        amount = Decimal(str(value if value not in (None, "") else "0"))
        if not amount.is_finite():
            raise InvalidOperation
        return amount.quantize(CENT, rounding=ROUND_HALF_UP)
    except (InvalidOperation, TypeError, ValueError):
        return Decimal("0.00")


def _format_money(value):
    return f"{_decimal(value):.2f}"