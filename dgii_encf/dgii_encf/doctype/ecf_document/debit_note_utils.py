DEBIT_NOTE_CLEAR_FIELDS = {
    "name": None,
    "docstatus": 0,
    "amended_from": None,
    "is_return": 0,
    "is_debit_note": 1,
    "return_against": None,
    "dgii_ecf_type": "33",
    "dgii_encf": None,
    "dgii_modified_ecf_document": None,
    "dgii_modification_code": None,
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
    "update_stock": 0,
    "update_billed_amount_in_sales_order": 0,
    "update_billed_amount_in_delivery_note": 0,
    "is_pos": 0,
    "is_created_using_pos": 0,
    "pos_profile": None,
    "pos_closing_entry": None,
    "paid_amount": 0,
    "base_paid_amount": 0,
    "change_amount": 0,
    "base_change_amount": 0,
    "total_advance": 0,
    "write_off_amount": 0,
    "base_write_off_amount": 0,
    "payments": [],
    "advances": [],
}


def _get_value(document, fieldname):
    return document.get(fieldname)


def _set_value(document, fieldname, value):
    if isinstance(document, dict):
        document[fieldname] = value
    else:
        document.set(fieldname, value)


def _is_checked(value):
    return value is True or str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def validate_debit_note_source(source_invoice, original_ecf):
    """Require a submitted, ordinary invoice with its own matching e-CF."""
    if _get_value(source_invoice, "docstatus") != 1:
        raise ValueError("La factura original debe estar enviada antes de crear una nota de débito.")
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


def prepare_debit_note_document(debit_note, source_name, original_ecf_name=None):
    """Prepare a blank debit-note draft while retaining its source references."""
    for fieldname, value in DEBIT_NOTE_CLEAR_FIELDS.items():
        _set_value(debit_note, fieldname, value)
    _set_value(debit_note, "return_against", source_name)
    _set_value(debit_note, "dgii_modified_ecf_document", original_ecf_name)
    _set_value(debit_note, "dgii_modification_code", "3 - Corrige los montos del NCF modificado")

    return debit_note