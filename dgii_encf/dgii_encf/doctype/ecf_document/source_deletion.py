import frappe
from frappe import _


SOURCE_FIELDS = {
    "Sales Invoice": "sales_invoice",
    "Purchase Invoice": "purchase_invoice",
    "ECF Minor Expense": "minor_expense",
}


def prevent_deleting_ecf_source(doc, method=None):
    source_field = SOURCE_FIELDS.get(doc.doctype)
    has_ecf_record = bool(source_field and frappe.db.exists("ECF Document", {source_field: doc.name}))
    has_owned_reference = bool(doc.get("dgii_generated_encf") or doc.get("dgii_received_document"))
    has_inherited_encf = bool(doc.get("dgii_encf") and _is_original_ecf_reference_for_draft_note(doc))
    has_unmatched_encf = bool(doc.get("dgii_encf") and not has_inherited_encf)
    if has_ecf_record or has_owned_reference or has_unmatched_encf:
        frappe.throw(
            _("No se puede eliminar un documento que ya tiene un comprobante e-CF. Anúlalo según el flujo contable, pero conserva su historial fiscal."),
            frappe.ValidationError,
        )


def _is_original_ecf_reference_for_draft_note(doc):
    if doc.doctype != "Sales Invoice" or _as_int(doc.get("docstatus")) != 0:
        return False

    is_return = _is_checked(doc.get("is_return"))
    is_debit_note = _is_checked(doc.get("is_debit_note"))
    ecf_type = str(doc.get("dgii_ecf_type") or "").strip()
    is_valid_credit_note = is_return and not is_debit_note and ecf_type == "34"
    is_valid_debit_note = is_debit_note and not is_return and ecf_type == "33"
    source_name = str(doc.get("return_against") or "").strip()
    company = str(doc.get("company") or "").strip()
    encf = str(doc.get("dgii_encf") or "").strip()
    if not (is_valid_credit_note or is_valid_debit_note) or not source_name or not company or not encf:
        return False

    source_invoice = frappe.db.get_value(
        "Sales Invoice",
        source_name,
        ["company", "dgii_encf"],
        as_dict=True,
    )
    if not source_invoice or source_invoice.get("company") != company or source_invoice.get("dgii_encf") != encf:
        return False

    original_ecfs = frappe.db.get_all(
        "ECF Document",
        filters={"sales_invoice": source_name},
        fields=["name", "company", "encf"],
        limit=2,
    )
    return (
        len(original_ecfs) == 1
        and original_ecfs[0].get("company") == company
        and original_ecfs[0].get("encf") == encf
    )


def _is_checked(value):
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def _as_int(value):
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return -1