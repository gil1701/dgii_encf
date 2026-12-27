from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import re


CENT = Decimal("0.01")
CURRENCY_ROUNDING_TOLERANCE = Decimal("0.50")
EXPENSE_TYPES = {str(number) for number in range(1, 12)}
INCOME_TYPES = {str(number) for number in range(1, 7)}
RETENTION_TYPES = {str(number) for number in range(1, 10)}
PAYMENT_METHODS_606 = {str(number) for number in range(1, 8)}
IDENTIFICATION_TYPES_606 = {"1", "2"}
PAYMENT_METHODS_607 = {
    "efectivo": ("cash_amount", "1"),
    "cheque": ("bank_amount", "2"),
    "transferencia": ("bank_amount", "2"),
    "depósito": ("bank_amount", "2"),
    "deposito": ("bank_amount", "2"),
    "tarjeta de débito": ("card_amount", "3"),
    "tarjeta de debito": ("card_amount", "3"),
    "tarjeta de crédito": ("card_amount", "3"),
    "tarjeta de credito": ("card_amount", "3"),
    "bono o certificado de regalo": ("gift_amount", None),
    "bonos o certificados de regalo": ("gift_amount", None),
    "permuta": ("barter_amount", "5"),
    "nota de crédito": ("other_payment_amount", "6"),
    "nota de credito": ("other_payment_amount", "6"),
    "notas de crédito": ("other_payment_amount", "6"),
    "notas de credito": ("other_payment_amount", "6"),
    "otra forma": ("other_payment_amount", None),
}
PAYMENT_METHOD_LABELS_606 = {
    "1": "1 - Efectivo",
    "2": "2 - Cheques/transferencias/depósito",
    "3": "3 - Tarjeta crédito/débito",
    "4": "4 - Compra a crédito",
    "5": "5 - Permuta",
    "6": "6 - Notas de crédito",
    "7": "7 - Mixto",
}


def summarize_payment_entries(
    payments,
    gross_total,
    outstanding_total=None,
    rounded_total=None,
    rounding_adjustment=None,
    rounding_tolerance=None,
    require_valid_rounding_adjustment=False,
):
    """Aggregate posted Payment Entry allocations into DGII 606/607 categories."""
    fields = (
        "cash_amount",
        "bank_amount",
        "card_amount",
        "credit_amount",
        "gift_amount",
        "barter_amount",
        "other_payment_amount",
    )
    amounts = {field: Decimal("0.00") for field in fields}
    gross = _as_decimal(gross_total).quantize(CENT, rounding=ROUND_HALF_UP)
    rounded = _as_decimal(rounded_total).quantize(CENT, rounding=ROUND_HALF_UP)
    adjustment = (
        _as_decimal(rounding_adjustment).quantize(CENT, rounding=ROUND_HALF_UP)
        if rounding_adjustment not in (None, "")
        else None
    )
    rounding_limit = (
        _as_decimal(rounding_tolerance).quantize(CENT, rounding=ROUND_HALF_UP)
        if rounding_tolerance not in (None, "")
        else CURRENCY_ROUNDING_TOLERANCE
    )
    has_valid_rounding = bool(
        adjustment is not None
        and gross > 0
        and rounded > 0
        and abs(adjustment) <= rounding_limit
        and gross + adjustment == rounded
    )
    reconciliation_total = rounded if has_valid_rounding else gross
    allocated_total = Decimal("0.00")
    unclassified_total = Decimal("0.00")
    unsupported_606_total = Decimal("0.00")
    payment_codes = set()
    payment_dates = []

    for payment in payments or []:
        amount = _as_decimal(payment.get("amount", payment.get("allocated_amount"))).quantize(
            CENT, rounding=ROUND_HALF_UP
        )
        if not amount:
            continue
        allocated_total += amount
        method = " ".join(str(payment.get("payment_method") or "").strip().casefold().split())
        method = method.replace("á", "a").replace("é", "e")
        category = PAYMENT_METHODS_607.get(method)
        if category:
            field, code = category
            amounts[field] += amount
            if code:
                payment_codes.add(code)
            else:
                unsupported_606_total += amount
        else:
            unclassified_total += amount

        payment_date = payment.get("posting_date") or payment.get("payment_date")
        if payment_date:
            payment_dates.append(str(payment_date))

    if outstanding_total is not None:
        outstanding = _as_decimal(outstanding_total).quantize(CENT, rounding=ROUND_HALF_UP)
        amounts["credit_amount"] = max(outstanding, Decimal("0.00")) if gross >= 0 else outstanding
        if (
            not allocated_total
            and not require_valid_rounding_adjustment
            and gross > 0
            and rounded > 0
            and outstanding == rounded
            and abs(rounded - gross) <= CURRENCY_ROUNDING_TOLERANCE
        ):
            amounts["credit_amount"] = gross
    else:
        amounts["credit_amount"] = max(reconciliation_total - allocated_total, Decimal("0.00"))
    reconciled = abs(allocated_total + amounts["credit_amount"] - reconciliation_total) <= CENT
    if unclassified_total or unsupported_606_total or not reconciled:
        payment_method = ""
    elif not allocated_total:
        payment_method = PAYMENT_METHOD_LABELS_606["4"] if amounts["credit_amount"] else ""
    else:
        if amounts["credit_amount"] or len(payment_codes) != 1:
            code = "7"
        else:
            code = next(iter(payment_codes))
        payment_method = PAYMENT_METHOD_LABELS_606[code]

    return {
        **amounts,
        "payment_method": payment_method,
        "payment_date": max(payment_dates) if payment_dates else None,
        "unclassified_amount": unclassified_total,
        "unsupported_606_amount": unsupported_606_total,
    }


def _as_decimal(value):
    try:
        return Decimal(str(value or "0"))
    except (InvalidOperation, ValueError, TypeError):
        return Decimal("0")


def get_invoice_outstanding_amount(invoice):
    """Return the invoice balance in company currency, falling back from a zero base balance."""
    base_amount = invoice.get("base_outstanding_amount")
    transaction_amount = invoice.get("outstanding_amount")
    base_outstanding = _as_decimal(base_amount) if base_amount not in (None, "") else None
    transaction_outstanding = (
        _as_decimal(transaction_amount) if transaction_amount not in (None, "") else None
    )

    if base_outstanding is not None and (
        base_outstanding != 0 or transaction_outstanding in (None, Decimal("0"))
    ):
        return base_outstanding.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if transaction_outstanding is not None:
        conversion_rate = _as_decimal(invoice.get("conversion_rate") or 1)
        return (transaction_outstanding * conversion_rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if base_outstanding is not None:
        return base_outstanding.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return None


class ReportValidationError(ValueError):
    def __init__(self, report_type, diagnostics):
        self.report_type = report_type
        self.diagnostics = diagnostics
        super().__init__(format_report_validation_message(report_type, diagnostics))


def format_report_validation_errors(report_type, diagnostics):
    return {
        "report_type": report_type,
        "validation_errors": diagnostics,
    }


def format_report_validation_message(report_type, diagnostics):
    lines = [
        f"No se generó el archivo TXT {report_type}. Corrija los siguientes problemas y vuelva a intentarlo:"
    ]
    for diagnostic in diagnostics:
        if diagnostic.get("row") is None:
            location = "Error general del reporte"
        else:
            details = [f"Fila #{diagnostic['row']}"]
            if diagnostic.get("ncf"):
                details.append(f"NCF {diagnostic['ncf']}")
            if diagnostic.get("source_document"):
                details.append(f"Documento {diagnostic['source_document']}")
            location = " — ".join(details)
        lines.extend(
            (
                f"{location}: {diagnostic['category']} — {diagnostic['message']}",
                f"Posible solución: {diagnostic['suggestion']}",
            )
        )
    return "\n".join(lines)


def _validation_guidance(message, report_type):
    text = message.casefold()
    if (
        "tipo de identificación" in text
        or "identificación del comprador" in text
        or "rnc o la cédula del proveedor" in text
    ):
        return (
            "Identificación fiscal",
            "Verifique el tipo y el número de identificación del proveedor/comprador en la fila; use RNC o cédula con la longitud correspondiente y no invente datos.",
        )
    if "auditoría" in text or "auditoria" in text or (
        "e-cf" in text and ("aceptado" in text or "presentar a dgii" in text)
    ):
        return (
            "Ambiente e-CF / auditoría",
            "Confirme el ambiente seleccionado y que el e-CF esté aceptado allí. Los e-CF solo se incluyen en el TXT de auditoría interna, no en un 607 presentable.",
        )
    if "fecha" in text or "período" in text or "periodo" in text:
        return (
            "Fechas",
            "Revise la fecha del comprobante/pago/retención y que la fecha del comprobante pertenezca al período AAAAMM seleccionado.",
        )
    if "ncf" in text or "e-ncf" in text or "comprobante" in text:
        return (
            "NCF / e-NCF",
            "Confirme el NCF/e-NCF original, su longitud y el comprobante modificado requerido. Si está duplicado, conserve una sola fila correcta.",
        )
    if "resumen de la oficina virtual" in text:
        return (
            "Clasificación de comprobante de consumo",
            "Retire el B02 de bajo monto del detalle TXT y registre su monto e ITBIS en el resumen de consumo de la Oficina Virtual.",
        )
    if "retención" in text or "retencion" in text:
        return (
            "Retenciones",
            "Complete el tipo y la fecha de pago/retención requeridos, y compruebe que el importe no supere el impuesto facturado.",
        )
    if "pago" in text or "crédito" in text or "credito" in text or "efectivo" in text:
        return (
            "Forma o distribución de pago",
            "Revise la clasificación DGII y los montos de pago contabilizados; la suma debe conciliar con el comprobante. No infiera una forma de pago.",
        )
    if "clasificación" in text or "clasificacion" in text or "tipo de ingreso" in text:
        return (
            "Clasificación fiscal",
            "Seleccione el código fiscal aplicable en la fila (tipo de gasto 606 o tipo de ingreso 607) antes de generar el archivo.",
        )
    if "itbis" in text or "impuesto" in text or "monto" in text or "importe" in text or "suman" in text:
        return (
            "Importes e impuestos",
            "Concilie los montos con la factura contabilizada y distribuya bienes/servicios o impuestos según corresponda; no cambie valores para forzar la validación.",
        )
    return (
        "Validación del formato",
        "Revise los campos del reporte y corrija el dato señalado. Si el error persiste con los datos correctos, comparta el número de fila y el mensaje con soporte.",
    )


def _row_diagnostic(report_type, row_index, row, message):
    category, suggestion = _validation_guidance(message, report_type)
    return {
        "row": row_index,
        "ncf": str(row.get("ncf") or "").strip().upper(),
        "source_document": str(row.get("source_document") or "").strip(),
        "category": category,
        "message": message,
        "suggestion": suggestion,
    }


def report_validation_diagnostic(report_type, message, row_index=None, row=None):
    if row_index is not None and row is not None:
        return _row_diagnostic(report_type, row_index, row, message)
    return _general_diagnostic(report_type, message)


def _general_diagnostic(report_type, message):
    category, suggestion = _validation_guidance(message, report_type)
    return {
        "row": None,
        "ncf": "",
        "source_document": "",
        "category": category,
        "message": message,
        "suggestion": suggestion,
    }


def _capture_validation(errors, operation, fallback):
    if errors is None:
        return operation()
    try:
        return operation()
    except ValueError as error:
        errors.append(str(error))
        return fallback


def _add_validation_error(errors, message):
    if errors is None:
        raise ValueError(message)
    errors.append(message)


def _raise_row_validation_errors(report_type, rows, row_errors):
    diagnostics = []
    for row_index, (row, errors) in enumerate(zip(rows, row_errors), start=1):
        for message in dict.fromkeys(errors):
            diagnostics.append(_row_diagnostic(report_type, row_index, row, message))

    ncf_rows = {}
    for index, row in enumerate(rows, start=1):
        ncf = str(row.get("ncf") or "").strip().upper()
        if ncf:
            ncf_rows.setdefault(ncf, []).append(index)
    for ncf, indices in ncf_rows.items():
        if len(indices) < 2:
            continue
        line_numbers = ", ".join(str(index) for index in indices)
        message = f"El NCF {ncf} está duplicado en las filas {line_numbers}."
        for index in indices:
            row_errors[index - 1].append(message)
            diagnostics.append(_row_diagnostic(report_type, index, rows[index - 1], message))

    if diagnostics:
        raise ReportValidationError(report_type, diagnostics)


def build_606_txt(company_tax_id, period, rows):
    rows = list(rows or [])
    if len(rows) > 10000:
        raise ReportValidationError(
            "606",
            [_general_diagnostic("606", "El Formato 606 admite hasta 10,000 registros por período.")],
        )
    try:
        header = _build_header("606", company_tax_id, period, len(rows))
    except ValueError as error:
        raise ReportValidationError("606", [_general_diagnostic("606", str(error))]) from error
    row_errors = [[] for _ in rows]
    detail = [
        _serialize_606_row(row, period, errors)
        for row, errors in zip(rows, row_errors)
    ]
    _raise_row_validation_errors("606", rows, row_errors)
    return "\r\n".join([header, *detail]) + "\r\n"


def build_607_txt(company_tax_id, period, rows, include_ecf_for_audit=False):
    rows = list(rows or [])
    if len(rows) > 65000:
        raise ReportValidationError(
            "607",
            [_general_diagnostic("607", "El Formato 607 admite hasta 65,000 registros por período.")],
        )
    try:
        header = _build_header("607", company_tax_id, period, len(rows))
    except ValueError as error:
        raise ReportValidationError("607", [_general_diagnostic("607", str(error))]) from error
    row_errors = [[] for _ in rows]
    detail = [
        _serialize_607_row(row, period, include_ecf_for_audit, errors)
        for row, errors in zip(rows, row_errors)
    ]
    _raise_row_validation_errors("607", rows, row_errors)
    return "\r\n".join([header, *detail]) + "\r\n"


def is_reportable_607_invoice(invoice, include_ecf_for_audit=False, report_environment=None):
    """Include manual NCFs, or accepted e-CF only when explicitly preparing an audit."""
    ecf_document = invoice.get("ecf_document")
    if invoice.get("dgii_ecf_type") or ecf_document:
        if not hasattr(ecf_document, "get"):
            return False
        ncf = str((ecf_document or {}).get("encf") or "").strip().upper()
        return bool(
            include_ecf_for_audit
            and ecf_document
            and ncf.startswith("E")
            and re.fullmatch(r"E\d{12}", ncf)
            and is_accepted_ecf(ecf_document, report_environment)
        )
    ncf = str(invoice.get("dgii_607_ncf") or "").strip().upper()
    return bool(ncf and not ncf.startswith("E"))


def is_accepted_ecf(document, environment):
    return (
        document.get("dgii_status") in {"Aceptado", "Aceptado condicional"}
        and document.get("dgii_environment") == environment
    )


def is_accepted_production_ecf(document):
    return is_accepted_ecf(document, "eCF")


def is_accepted_received_ecf(document, environment="eCF"):
    return (
        document.get("dgii_ecf_status") in {"Aceptado", "Aceptado condicional"}
        and bool(document.get("dgii_ecf_status_checked_at"))
        and document.get("dgii_ecf_status_environment") == environment
    )


def build_minor_expense_606_row(expense, company_tax_id, encf):
    supplier_id = normalize_tax_id(company_tax_id, "1", "606")
    ncf = _normalize_ncf(encf, "El e-NCF de gasto menor", {13})
    if not ncf.startswith("E43"):
        raise ValueError("El documento de gasto menor debe tener un e-NCF tipo 43.")
    return _build_606_autogenerated_row(
        supplier_id,
        ncf,
        "ECF Minor Expense",
        expense.get("name"),
        expense.get("posting_date"),
        _source_amount(expense, "grand_total", "grand_total"),
        services_amount="0.00",
    )


def build_payment_abroad_606_row(invoice, company_tax_id, encf, modified_ncf=""):
    issuer_id = normalize_tax_id(company_tax_id, "1", "606")
    ncf = _normalize_ncf(encf, "El e-NCF de pago al exterior", {13})
    if not ncf.startswith("E47"):
        raise ValueError("El comprobante de pago al exterior debe tener un e-NCF tipo 47.")
    amount = _source_amount(invoice, "base_net_total", "net_total")
    return _build_606_autogenerated_row(
        issuer_id,
        ncf,
        "Purchase Invoice",
        invoice.get("name"),
        invoice.get("bill_date") or invoice.get("posting_date"),
        amount,
        services_amount=_format_money(amount),
        modified_ncf=modified_ncf,
        requires_modified_ncf=int(bool(invoice.get("is_return"))),
    )


def _build_606_autogenerated_row(
    supplier_id,
    ncf,
    source_doctype,
    source_name,
    issue_date,
    source_amount,
    services_amount,
    modified_ncf="",
    requires_modified_ncf=0,
):
    return {
        "source_doctype": source_doctype,
        "source_document": source_name,
        "requires_modified_ncf": requires_modified_ncf,
        "source_amount": _format_money(source_amount),
        "supplier_tax_id": supplier_id,
        "identification_type": "1",
        "ncf": ncf,
        "modified_ncf": modified_ncf,
        "issue_date": issue_date,
        "services_amount": services_amount,
        "goods_amount": "0.00",
        "itbis_amount": "0.00",
        "itbis_withheld": "0.00",
        "itbis_proportionality": "0.00",
        "itbis_cost": "0.00",
        "itbis_advance": "0.00",
        "itbis_perceived": "0.00",
        "isr_retention_type": "",
        "isr_withheld": "0.00",
        "isr_perceived": "0.00",
        "isc_amount": "0.00",
        "other_taxes": "0.00",
        "legal_tip": "0.00",
        "payment_method": "",
    }


def _source_amount(source, base_field, transaction_field):
    amount = source.get(base_field)
    if amount in (None, ""):
        amount = source.get(transaction_field)
    return _money(amount, "Monto del documento fuente")


def normalize_tax_id(value, identification_type, report_type, allow_missing=False):
    identification_type = _code(identification_type)
    tax_id = re.sub(r"[\s-]", "", str(value or "")).upper()
    if report_type == "606":
        if identification_type not in IDENTIFICATION_TYPES_606:
            raise ValueError("El Tipo de identificación del proveedor debe ser 1 (RNC) o 2 (cédula).")
        if not tax_id.isdigit() or len(tax_id) not in {9, 11}:
            raise ValueError("El RNC o la cédula del proveedor debe contener 9 u 11 dígitos.")
        expected_length = 9 if identification_type == "1" else 11
        if len(tax_id) != expected_length:
            raise ValueError("El Tipo de identificación no corresponde con la longitud del RNC o cédula.")
        return tax_id

    if identification_type == "3":
        if allow_missing and not tax_id:
            return ""
        if not tax_id or len(tax_id) > 11 or not re.fullmatch(r"[A-Z0-9]+", tax_id):
            raise ValueError("El Tipo de identificación 3 requiere pasaporte o ID tributaria de hasta 11 caracteres.")
        return tax_id
    if identification_type not in {"1", "2"}:
        raise ValueError("El Tipo de identificación del comprador debe ser 1, 2 o 3.")
    if not tax_id or len(tax_id) > 11 or not re.fullmatch(r"[A-Z0-9]+", tax_id):
        raise ValueError("La identificación del comprador debe tener entre 1 y 11 caracteres alfanuméricos.")
    if identification_type == "1" and (not tax_id.isdigit() or len(tax_id) != 9):
        raise ValueError("El RNC del comprador debe contener 9 dígitos.")
    if identification_type == "2" and (not tax_id.isdigit() or len(tax_id) != 11):
        raise ValueError("La cédula del comprador debe contener 11 dígitos.")
    return tax_id


def _build_header(code, company_tax_id, period, row_count):
    tax_id = re.sub(r"[\s-]", "", str(company_tax_id or ""))
    if not tax_id.isdigit() or len(tax_id) not in {9, 11}:
        raise ValueError("La empresa debe tener un RNC de 9 dígitos o una cédula de 11 dígitos.")
    period = str(period or "").strip()
    if not re.fullmatch(r"\d{6}", period) or not 1 <= int(period[4:]) <= 12:
        raise ValueError("El período debe tener el formato AAAAMM con un mes válido.")
    if row_count < 0 or row_count > 999999999999:
        raise ValueError("La cantidad de registros supera la longitud admitida por DGII.")
    return f"{code}|{tax_id}|{period}|{row_count}"


def _serialize_606_row(row, period, errors=None):
    supplier_id = _capture_validation(
        errors,
        lambda: normalize_tax_id(row.get("supplier_tax_id"), row.get("identification_type"), "606"),
        "",
    )
    expense_type = _code(row.get("expense_type"))
    if expense_type not in EXPENSE_TYPES:
        _add_validation_error(errors, "Debe seleccionar la clasificación de bienes y servicios del 606 (1–11).")
        expense_type = ""
    else:
        expense_type = f"{int(expense_type):02d}"
    allowed_ncf_lengths = {11, 13, 19} if int(period) < 201805 else {11, 13}
    ncf = _capture_validation(
        errors,
        lambda: _normalize_ncf(row.get("ncf"), "El NCF del proveedor", allowed_ncf_lengths),
        "",
    )
    modified_errors = len(errors) if errors is not None else 0
    modified_ncf = _capture_validation(
        errors,
        lambda: _optional_ncf(row.get("modified_ncf"), "El NCF modificado", {11, 13, 19}),
        "",
    )
    if row.get("requires_modified_ncf") and not modified_ncf and (
        errors is None or len(errors) == modified_errors
    ):
        _add_validation_error(errors, "La nota de débito o crédito del 606 requiere el NCF modificado.")
    if len(modified_ncf) == 19 and not row.get("requires_modified_ncf"):
        _add_validation_error(
            errors,
            "El NCF modificado de 19 posiciones solo aplica a notas que afectan comprobantes anteriores a mayo de 2018.",
        )

    issue_date = _capture_validation(
        errors, lambda: _format_date(row.get("issue_date"), "La fecha del comprobante"), ""
    )
    payment_date = _capture_validation(
        errors, lambda: _format_date(row.get("payment_date"), "La fecha de pago", required=False), ""
    )
    services_errors = len(errors) if errors is not None else 0
    services = _capture_validation(
        errors, lambda: _money(row.get("services_amount"), "Monto facturado en servicios"), Decimal("0.00")
    )
    goods_errors = len(errors) if errors is not None else 0
    goods = _capture_validation(
        errors, lambda: _money(row.get("goods_amount"), "Monto facturado en bienes"), Decimal("0.00")
    )
    amount = _capture_validation(errors, lambda: _money(services + goods, "Monto facturado"), Decimal("0.00"))
    source_amount = row.get("source_amount")
    if source_amount not in (None, "") and errors is not None and len(errors) == services_errors == goods_errors:
        source_amount_value = _capture_validation(
            errors, lambda: _money(source_amount, "Monto del documento fuente"), Decimal("0.00")
        )
        if len(errors) == services_errors and amount != source_amount_value:
            _add_validation_error(errors, "Los montos de bienes y servicios deben sumar el neto de la factura de compra.")
    elif source_amount not in (None, "") and errors is None:
        if amount != _money(source_amount, "Monto del documento fuente"):
            _add_validation_error(None, "Los montos de bienes y servicios deben sumar el neto de la factura de compra.")

    itbis = _capture_validation(errors, lambda: _money(row.get("itbis_amount"), "ITBIS facturado"), Decimal("0.00"))
    itbis_withheld = _capture_validation(errors, lambda: _money(row.get("itbis_withheld"), "ITBIS retenido"), Decimal("0.00"))
    itbis_proportionality = _capture_validation(
        errors, lambda: _money(row.get("itbis_proportionality"), "ITBIS sujeto a proporcionalidad"), Decimal("0.00")
    )
    itbis_cost = _capture_validation(errors, lambda: _money(row.get("itbis_cost"), "ITBIS llevado al costo"), Decimal("0.00"))
    itbis_advance = _capture_validation(errors, lambda: _money(itbis - itbis_cost, "ITBIS por adelantar"), Decimal("0.00"))
    if abs(itbis_cost) > abs(itbis) or (itbis_cost and itbis * itbis_cost < 0):
        _add_validation_error(errors, "El ITBIS llevado al costo no puede superar el ITBIS facturado.")
    if abs(itbis_proportionality) > abs(itbis_advance) or (
        itbis_proportionality and itbis_advance * itbis_proportionality < 0
    ):
        _add_validation_error(errors, "El ITBIS sujeto a proporcionalidad debe formar parte del ITBIS por adelantar.")
    if abs(itbis_withheld) > abs(itbis) or (itbis_withheld and itbis * itbis_withheld < 0):
        _add_validation_error(errors, "El ITBIS retenido no puede superar el ITBIS facturado.")
    if itbis_withheld and not payment_date:
        _add_validation_error(errors, "La retención de ITBIS requiere la fecha de pago.")

    retention_type = _code(row.get("isr_retention_type"))
    isr_withheld = _capture_validation(errors, lambda: _money(row.get("isr_withheld"), "Retención de renta"), Decimal("0.00"))
    if isr_withheld and not payment_date:
        _add_validation_error(errors, "La retención de renta requiere la fecha de pago.")
    if isr_withheld and retention_type not in RETENTION_TYPES:
        _add_validation_error(errors, "La retención de renta requiere un tipo de retención del 1 al 9.")
    if issue_date and not _is_prior_period_retention(
        issue_date, payment_date, period, (itbis_withheld, isr_withheld)
    ):
        _capture_validation(errors, lambda: _validate_document_period(issue_date, period), None)
    if retention_type and retention_type not in RETENTION_TYPES:
        _add_validation_error(errors, "El tipo de retención del 606 debe estar entre 1 y 9.")
    if not isr_withheld:
        retention_type = ""
    elif retention_type in RETENTION_TYPES:
        retention_type = f"{int(retention_type):02d}"

    payment_method = _code(row.get("payment_method"))
    if payment_method not in PAYMENT_METHODS_606:
        _add_validation_error(errors, "Debe seleccionar una forma de pago del 606 (1–7).")
        payment_method = ""
    else:
        payment_method = f"{int(payment_method):02d}"

    amounts = [
        itbis,
        itbis_withheld,
        itbis_proportionality,
        itbis_cost,
        itbis_advance,
        _capture_validation(errors, lambda: _money(row.get("itbis_perceived"), "ITBIS percibido en compras"), Decimal("0.00")),
        isr_withheld,
        _capture_validation(errors, lambda: _money(row.get("isr_perceived"), "ISR percibido en compras"), Decimal("0.00")),
        _capture_validation(errors, lambda: _money(row.get("isc_amount"), "Impuesto selectivo al consumo"), Decimal("0.00")),
        _capture_validation(errors, lambda: _money(row.get("other_taxes"), "Otros impuestos o tasas"), Decimal("0.00")),
        _capture_validation(errors, lambda: _money(row.get("legal_tip"), "Propina legal"), Decimal("0.00")),
    ]
    if amounts[5] or amounts[7]:
        _add_validation_error(errors, "La DGII mantiene inactivos los campos de impuestos percibidos del 606.")

    return "|".join(
        [
            supplier_id,
            _code(row.get("identification_type")),
            expense_type,
            ncf,
            modified_ncf,
            issue_date,
            payment_date,
            _format_money(services),
            _format_money(goods),
            _format_money(amount),
            *(_format_money(value) for value in amounts[:5]),
            "",
            retention_type,
            _format_money(isr_withheld),
            "",
            _format_money(amounts[8]),
            _format_money(amounts[9]),
            _format_money(amounts[10]),
            payment_method,
        ]
    )


def _serialize_607_row(row, period, include_ecf_for_audit=False, errors=None):
    legacy_period = int(period) < 201805
    raw_ncf = str(row.get("ncf") or "").strip().upper()
    if raw_ncf.startswith("E"):
        if not include_ecf_for_audit:
            _add_validation_error(
                errors,
                "Los e-CF solo se pueden incluir en un 607 de auditoría interna, no para presentar a DGII.",
            )
        ncf = _capture_validation(errors, lambda: _normalize_ncf(raw_ncf, "El e-NCF de auditoría", {13}), "")
        if ncf and not re.fullmatch(r"E\d{12}", ncf):
            _add_validation_error(errors, "El e-NCF de auditoría debe contener E seguida de 12 dígitos.")
    else:
        ncf = _capture_validation(errors, lambda: _normalize_ncf(raw_ncf, "El NCF de venta", {11, 19}), "")
    identification_type = _code(row.get("identification_type"))
    identification_errors = len(errors) if errors is not None else 0
    buyer_id = _capture_validation(
        errors,
        lambda: normalize_tax_id(
            row.get("buyer_tax_id"),
            identification_type,
            "607",
            allow_missing=legacy_period and ncf.startswith("B02"),
        ),
        "",
    )
    modified_lengths = {11, 13, 19} if include_ecf_for_audit else {11, 19}
    modified_errors = len(errors) if errors is not None else 0
    modified_ncf = _capture_validation(
        errors, lambda: _optional_ncf(row.get("modified_ncf"), "El NCF modificado", modified_lengths), ""
    )
    if row.get("requires_modified_ncf") and not modified_ncf and (
        errors is None or len(errors) == modified_errors
    ):
        _add_validation_error(errors, "La nota de débito o crédito del 607 requiere el NCF modificado.")
    if len(modified_ncf) == 19 and not row.get("requires_modified_ncf"):
        _add_validation_error(
            errors,
            "El NCF modificado de 19 posiciones solo aplica a notas que afectan comprobantes anteriores a mayo de 2018.",
        )

    income_type = _code(row.get("income_type"))
    if income_type not in INCOME_TYPES:
        _add_validation_error(errors, "Debe seleccionar un tipo de ingreso del 607 (1–6).")
        income_type = ""
    issue_date = _capture_validation(
        errors, lambda: _format_date(row.get("issue_date"), "La fecha del comprobante"), ""
    )
    retention_errors = len(errors) if errors is not None else 0
    retention_date = _capture_validation(
        errors, lambda: _format_date(row.get("retention_date"), "La fecha de retención", required=False), ""
    )
    amount = _capture_validation(errors, lambda: _money(row.get("amount"), "Monto facturado"), Decimal("0.00"))
    itbis = _capture_validation(errors, lambda: _money(row.get("itbis_amount"), "ITBIS facturado"), Decimal("0.00"))
    withheld_errors = len(errors) if errors is not None else 0
    itbis_withheld = _capture_validation(
        errors, lambda: _money(row.get("itbis_withheld"), "ITBIS retenido por terceros"), Decimal("0.00")
    )
    isr_withheld = _capture_validation(
        errors, lambda: _money(row.get("isr_withheld"), "ISR retenido por terceros"), Decimal("0.00")
    )
    gross_errors = len(errors) if errors is not None else 0
    gross_total = _capture_validation(
        errors, lambda: _money(row.get("gross_total"), "Total del comprobante"), Decimal("0.00")
    )
    gross_total_valid = errors is None or len(errors) == gross_errors
    threshold = get_607_consumer_threshold(period)
    if ncf.startswith("B02") and threshold is not None and gross_total_valid and abs(gross_total) < threshold:
        _add_validation_error(
            errors,
            f"Las facturas B02 menores de RD${threshold:,.2f} van en el resumen de la Oficina Virtual, no en el TXT 607."
        )

    identification_valid = errors is None or len(errors) == identification_errors
    if identification_valid and identification_type != "3" and not buyer_id:
        _add_validation_error(errors, "El comprador debe tener RNC o cédula para incluirlo en el 607.")
    if identification_valid and identification_type == "3" and not buyer_id and not ncf.startswith("B02"):
        _add_validation_error(errors, "El Tipo de identificación 3 sin número solo aplica a consumidores finales B02.")
    retention_date_valid = errors is None or len(errors) == retention_errors
    withheld_values_valid = errors is None or len(errors) == withheld_errors
    if retention_date_valid and withheld_values_valid:
        if (itbis_withheld or isr_withheld) and not retention_date:
            _add_validation_error(errors, "Las retenciones de ITBIS o ISR requieren la fecha de retención.")
    if issue_date and not _is_prior_period_retention(
        issue_date, retention_date, period, (itbis_withheld, isr_withheld)
    ):
        _capture_validation(errors, lambda: _validate_document_period(issue_date, period), None)
    if len(ncf) == 19 and not (legacy_period and (itbis_withheld or isr_withheld) and retention_date):
        _add_validation_error(
            errors,
            "El NCF de 19 posiciones solo aplica a retenciones de comprobantes emitidos antes de mayo de 2018.",
        )
    payment_labels = (
        ("cash_amount", "Efectivo"),
        ("bank_amount", "Cheque, transferencia o depósito"),
        ("card_amount", "Tarjeta de débito o crédito"),
        ("credit_amount", "Venta a crédito"),
        ("gift_amount", "Bonos o certificados de regalo"),
        ("barter_amount", "Permuta"),
        ("other_payment_amount", "Otras formas de venta"),
    )
    payment_errors = len(errors) if errors is not None else 0
    payment_amounts = [
        _capture_validation(errors, lambda field=field, label=label: _money(row.get(field), label), Decimal("0.00"))
        for field, label in payment_labels
    ]
    if (
        (errors is None or len(errors) == payment_errors)
        and gross_total_valid
        and sum(payment_amounts, Decimal("0.00")) != gross_total
    ):
        _add_validation_error(
            errors,
            "Los importes por medio de pago deben sumar el total del comprobante, impuestos incluidos.",
        )

    itbis_perceived = _capture_validation(
        errors, lambda: _money(row.get("itbis_perceived"), "ITBIS percibido"), Decimal("0.00")
    )
    isr_perceived = _capture_validation(
        errors, lambda: _money(row.get("isr_perceived"), "ISR percibido"), Decimal("0.00")
    )
    if itbis_perceived or isr_perceived:
        _add_validation_error(errors, "La DGII mantiene inactivos los campos de impuestos percibidos del 607.")

    isc_amount = _capture_validation(
        errors, lambda: _money(row.get("isc_amount"), "Impuesto selectivo al consumo"), Decimal("0.00")
    )
    other_taxes = _capture_validation(
        errors, lambda: _money(row.get("other_taxes"), "Otros impuestos o tasas"), Decimal("0.00")
    )
    legal_tip = _capture_validation(errors, lambda: _money(row.get("legal_tip"), "Propina legal"), Decimal("0.00"))

    return "|".join(
        [
            buyer_id,
            identification_type,
            ncf,
            modified_ncf,
            income_type,
            issue_date,
            retention_date,
            _format_money(amount),
            _format_money(itbis),
            _format_money(itbis_withheld),
            "",
            _format_money(isr_withheld),
            "",
            _format_money(isc_amount),
            _format_money(other_taxes),
            _format_money(legal_tip),
            *(_format_money(value) for value in payment_amounts),
        ]
    )


def _normalize_ncf(value, label, allowed_lengths):
    ncf = str(value or "").strip().upper()
    if len(ncf) not in allowed_lengths or not re.fullmatch(r"[A-Z0-9]+", ncf):
        lengths = " o ".join(str(length) for length in sorted(allowed_lengths))
        raise ValueError(f"{label} debe tener {lengths} caracteres alfanuméricos.")
    return ncf


def _ensure_unique_ncf(rows):
    ncf_values = [str(row.get("ncf") or "").strip().upper() for row in rows]
    if len(ncf_values) != len(set(ncf_values)):
        raise ValueError("El detalle contiene NCF duplicados.")


def get_607_consumer_threshold(period):
    period = int(period)
    if period < 201805:
        return None
    if period < 201807:
        return Decimal("50000.00")
    return Decimal("250000.00")


def _validate_document_period(formatted_date, period):
    if formatted_date[:6] != str(period):
        raise ValueError("La fecha del comprobante debe corresponder al período AAAAMM seleccionado.")


def _is_prior_period_retention(issue_date, event_date, period, withholding_amounts):
    return bool(
        issue_date
        and event_date
        and issue_date[:6] < str(period)
        and event_date[:6] == str(period)
        and any(_as_decimal(amount) > 0 for amount in withholding_amounts)
    )


def _code(value):
    code = str(value or "").strip().split(" - ", 1)[0].strip()
    return str(int(code)) if code.isdigit() else code


def _optional_ncf(value, label, allowed_lengths):
    if not str(value or "").strip():
        return ""
    return _normalize_ncf(value, label, allowed_lengths)


def _format_date(value, label, required=True):
    if value in (None, ""):
        if required:
            raise ValueError(f"{label} es obligatoria.")
        return ""
    if isinstance(value, datetime):
        parsed = value.date()
    elif isinstance(value, date):
        parsed = value
    else:
        raw = str(value).strip()
        try:
            if re.fullmatch(r"\d{8}", raw):
                parsed = datetime.strptime(raw, "%Y%m%d").date()
            else:
                parsed = date.fromisoformat(raw)
        except ValueError as error:
            raise ValueError(f"{label} debe ser una fecha válida.") from error
    return parsed.strftime("%Y%m%d")


def _money(value, label):
    try:
        amount = Decimal(str(value if value not in (None, "") else 0)).quantize(CENT, rounding=ROUND_HALF_UP)
        if not amount.is_finite():
            raise InvalidOperation
        if len(f"{amount:.2f}".replace(".", "").replace("-", "")) > 12:
            raise ValueError(f"{label} supera la longitud admitida por DGII.")
        return amount
    except (InvalidOperation, TypeError, ValueError) as error:
        if isinstance(error, ValueError) and str(error).endswith("longitud admitida por DGII."):
            raise
        raise ValueError(f"{label} debe ser un importe numérico válido.") from error


def _format_money(value, label="Monto"):
    return f"{_money(value, label):.2f}"