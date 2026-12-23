from datetime import date, datetime, time, timedelta


MAX_CONTINGENCY_DAYS = 15
REPLACEMENT_DEADLINE_DAYS = 30
PHYSICAL_RECEIPT_TYPES = frozenset(f"B{number:02d}" for number in range(1, 18))
PHYSICAL_RECEIPT_LENGTHS = frozenset({11, 13, 19})
PHYSICAL_RECEIPT_ECF_TYPES = {
    "B01": "31",
    "B02": "32",
    "B03": "33",
    "B04": "34",
    "B11": "41",
    "B13": "43",
    "B14": "44",
    "B15": "45",
    "B16": "46",
    "B17": "47",
}


def is_contingency_replacement(value):
    return str(value or "").strip().lower() in {"1", "true"}


def deadline_after_days(value, days):
    if not value:
        return None
    return _as_datetime(value) + timedelta(days=days)


def contingency_term_status(entry_date, exit_date, now):
    if not entry_date:
        return "Sin declaración de entrada"
    entry_date = _as_datetime(entry_date)
    now = _as_datetime(now)
    deadline = deadline_after_days(entry_date, MAX_CONTINGENCY_DAYS)
    if exit_date:
        exit_date = _as_datetime(exit_date)
        return "Dentro de 15 días" if exit_date <= deadline else "Excedió 15 días"
    return "Plazo de 15 días vencido" if now > deadline else "En curso"


def replacement_deadline_status(exit_date, now):
    if not exit_date:
        return "Sin declaración de salida"
    date_only = _is_date_only(exit_date)
    exit_date = _as_datetime(exit_date)
    now = _as_datetime(now)
    if date_only:
        deadline = exit_date.date() + timedelta(days=REPLACEMENT_DEADLINE_DAYS)
        return "Plazo de 30 días excedido" if now.date() > deadline else "Dentro de 30 días"
    deadline = deadline_after_days(exit_date, REPLACEMENT_DEADLINE_DAYS)
    return "Plazo de 30 días excedido" if now > deadline else "Dentro de 30 días"


def validate_physical_receipt_number(receipt_type, receipt_number, ecf_type=None):
    receipt_type = str(receipt_type or "").strip().upper()
    receipt_number = str(receipt_number or "").strip().upper()
    if receipt_type not in PHYSICAL_RECEIPT_TYPES:
        raise ValueError("Selecciona un tipo de comprobante físico autorizado.")
    if (
        len(receipt_number) not in PHYSICAL_RECEIPT_LENGTHS
        or not receipt_number.startswith(receipt_type)
        or not all("0" <= character <= "9" for character in receipt_number[3:])
    ):
        raise ValueError(
            "Registra el NCF físico completo: debe iniciar con el tipo seleccionado y tener 11, 13 o 19 caracteres."
        )
    expected_ecf_type = PHYSICAL_RECEIPT_ECF_TYPES.get(receipt_type)
    if ecf_type and expected_ecf_type != str(ecf_type):
        raise ValueError(
            f"El NCF físico {receipt_type} no equivale al tipo de e-CF {ecf_type} que se está emitiendo."
        )
    return receipt_number


def contingency_replacement_reference(receipts, receipt_number, ecf_type):
    normalized_number = str(receipt_number or "").strip()
    receipt = next(
        (
            row
            for row in receipts or []
            if str(_value(row, "receipt_number") or "").strip() == normalized_number
        ),
        None,
    )
    if not normalized_number or not receipt:
        raise ValueError("Selecciona el número de un comprobante físico registrado en esta contingencia.")
    normalized_number = validate_physical_receipt_number(
        _value(receipt, "receipt_type"), normalized_number, ecf_type
    )
    issue_date = _value(receipt, "issue_date")
    if not issue_date:
        raise ValueError("El comprobante físico requiere su fecha de emisión para generar la referencia DGII.")
    return {
        "encf": normalized_number,
        "date": issue_date,
        "modification_code": "4",
    }


def validate_replacement_context(
    *,
    contingency_status,
    contingency_company,
    invoice_company,
    exit_date,
    receipts,
    receipt_number,
    ecf_type,
    invoice_name,
    now,
):
    if contingency_status != "Pendiente de regularización":
        raise ValueError("El e-CF de reemplazo solo puede registrarse después de declarar la salida de contingencia en OFV.")
    if contingency_company != invoice_company:
        raise ValueError("La contingencia y la factura de reemplazo deben pertenecer a la misma empresa.")
    if not exit_date:
        raise ValueError("La fecha de salida de contingencia en OFV es obligatoria antes de emitir reemplazos.")
    if _as_datetime(exit_date) > _as_datetime(now):
        raise ValueError("La contingencia no ha finalizado todavía; declara la salida en OFV antes de emitir reemplazos.")
    if replacement_deadline_status(exit_date, now) != "Dentro de 30 días":
        raise ValueError(
            "El e-CF de reemplazo debe emitirse dentro de los 30 días calendario siguientes a la salida de contingencia."
        )

    normalized_number = str(receipt_number or "").strip()
    receipt = next(
        (
            row
            for row in receipts or []
            if str(_value(row, "receipt_number") or "").strip() == normalized_number
        ),
        None,
    )
    if not normalized_number or not receipt:
        raise ValueError("Selecciona el número de un comprobante físico registrado en esta contingencia.")
    validate_physical_receipt_number(
        _value(receipt, "receipt_type"), normalized_number, ecf_type
    )
    if not _value(receipt, "dgii_notification_date") or not str(
        _value(receipt, "dgii_notification_reference") or ""
    ).strip():
        raise ValueError("Notifica el comprobante físico a DGII y registra su referencia antes de emitir el reemplazo.")
    notification_date = _as_datetime(_value(receipt, "dgii_notification_date"))
    if notification_date > _as_datetime(now):
        raise ValueError("La fecha de notificación del comprobante físico no puede estar en el futuro.")
    issue_date = _value(receipt, "issue_date")
    if issue_date and notification_date < _as_datetime(issue_date):
        raise ValueError("La notificación a DGII no puede ser anterior a la emisión del comprobante físico.")
    linked_invoice = _value(receipt, "replacement_sales_invoice")
    if linked_invoice and linked_invoice != invoice_name:
        raise ValueError("El comprobante físico ya tiene asociada otra factura e-CF de reemplazo.")
    return receipt


def _value(value, fieldname):
    if isinstance(value, dict):
        return value.get(fieldname)
    return getattr(value, fieldname, None)


def _as_datetime(value):
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime.combine(value, time.min)
    return datetime.fromisoformat(str(value))


def _is_date_only(value):
    if isinstance(value, date) and not isinstance(value, datetime):
        return True
    text = str(value or "").strip()
    return len(text) == 10 and text[4:5] == "-" and text[7:8] == "-"
