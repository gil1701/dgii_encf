from decimal import Decimal, InvalidOperation


CREDIT_NOTE_MODIFICATION_CODE = "3 - Corrige los montos del NCF modificado"


def _get_value(document, fieldname):
    getter = getattr(document, "get", None)
    if callable(getter):
        return getter(fieldname)
    return getattr(document, fieldname, None)


def _set_value(document, fieldname, value):
    if isinstance(document, dict):
        document[fieldname] = value
    else:
        setter = getattr(document, "set", None)
        if callable(setter):
            setter(fieldname, value)
        else:
            setattr(document, fieldname, value)


def _is_checked(value):
    return value is True or str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def validate_credit_note_source(source_invoice, original_ecf):
    """Require a submitted regular invoice with its own matching e-CF."""
    if _get_value(source_invoice, "docstatus") != 1:
        raise ValueError("La factura original debe estar enviada antes de crear una nota de crédito.")
    if _is_checked(_get_value(source_invoice, "is_return")) or _is_checked(
        _get_value(source_invoice, "is_debit_note")
    ):
        raise ValueError("Selecciona una factura original, no otra nota de crédito o débito.")
    if not original_ecf:
        raise ValueError("La factura original debe tener un e-CF emitido asociado.")
    if (
        _get_value(original_ecf, "sales_invoice") != _get_value(source_invoice, "name")
        or _get_value(original_ecf, "company") != _get_value(source_invoice, "company")
    ):
        raise ValueError("El e-CF modificado debe pertenecer a la misma factura y empresa.")

    original_encf = _get_value(original_ecf, "encf")
    invoice_encf = _get_value(source_invoice, "dgii_encf")
    if not original_encf or (invoice_encf and invoice_encf != original_encf):
        raise ValueError("El e-NCF de la factura no coincide con su e-CF emitido asociado.")


def normalize_credit_note_item_quantities(credit_note):
    """Keep draft credit-note quantities negative for ERPNext accounting."""
    if _get_value(credit_note, "docstatus") not in (None, 0, "0"):
        return
    if not _is_checked(_get_value(credit_note, "is_return")) or _is_checked(
        _get_value(credit_note, "is_debit_note")
    ):
        return

    for row in _get_value(credit_note, "items") or []:
        value = _get_value(row, "qty")
        try:
            quantity = Decimal(str(value or 0))
        except (InvalidOperation, TypeError, ValueError):
            continue
        if quantity.is_finite() and quantity > 0:
            _set_value(row, "qty", -quantity)


def prepare_credit_note_document(credit_note, source_name, original_ecf_name):
    """Prepare an ERPNext-native sales return without copied source lines or totals."""
    values = {
        "name": None,
        "docstatus": 0,
        "amended_from": None,
        "is_return": 1,
        "is_debit_note": 0,
        "return_against": source_name,
        "dgii_ecf_type": "34",
        "dgii_encf": None,
        "dgii_607_ncf": None,
        "dgii_modified_ecf_document": original_ecf_name,
        "dgii_modification_code": CREDIT_NOTE_MODIFICATION_CODE,
        "dgii_modification_reason": None,
        "items": [],
        "taxes": [],
        "taxes_and_charges": None,
        "payment_terms_template": None,
        "payment_schedule": [],
        "total_qty": 0,
        "total_net_weight": 0,
        "total": 0,
        "base_total": 0,
        "net_total": 0,
        "base_net_total": 0,
        "total_taxes_and_charges": 0,
        "base_total_taxes_and_charges": 0,
        "grand_total": 0,
        "base_grand_total": 0,
        "rounded_total": 0,
        "base_rounded_total": 0,
        "outstanding_amount": 0,
        "base_outstanding_amount": 0,
        "in_words": None,
        "apply_discount_on": None,
        "additional_discount_percentage": 0,
        "discount_amount": 0,
        "base_discount_amount": 0,
        "dgii_contingency_replacement": 0,
        "dgii_contingency_record": None,
        "dgii_contingency_receipt_number": None,
        "dgii_deferred_submission": 0,
        "paid_amount": 0,
        "base_paid_amount": 0,
        "total_advance": 0,
        "payments": [],
        "advances": [],
    }
    for fieldname, value in values.items():
        _set_value(credit_note, fieldname, value)

    normalize_credit_note_item_quantities(credit_note)
    return credit_note