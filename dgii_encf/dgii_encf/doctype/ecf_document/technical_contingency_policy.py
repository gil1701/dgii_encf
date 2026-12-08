from datetime import date, datetime, time, timedelta


MAX_CONTINGENCY_DAYS = 15
REPLACEMENT_DEADLINE_DAYS = 30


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
    exit_date = _as_datetime(exit_date)
    now = _as_datetime(now)
    deadline = deadline_after_days(exit_date, REPLACEMENT_DEADLINE_DAYS)
    return "Plazo de 30 días excedido" if now > deadline else "Dentro de 30 días"


def validate_replacement_context(
    *,
    contingency_status,
    contingency_company,
    invoice_company,
    exit_date,
    receipts,
    receipt_number,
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