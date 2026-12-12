import frappe
from frappe import _

from dgii_encf.dgii_encf.doctype.ecf_document.credit_note_utils import (
    prepare_credit_note_document,
    validate_credit_note_source,
)


@frappe.whitelist()
def make_credit_note_from_sales_invoice(source_name, target_doc=None):
    """Return an editable ERPNext-native e-CF 34 sales-return draft."""
    if not frappe.has_permission("Sales Invoice", "create"):
        frappe.throw(_("No tienes permiso para crear notas de crédito."), frappe.PermissionError)

    source = frappe.get_doc("Sales Invoice", source_name)
    source.check_permission("read")
    original_ecf = frappe.db.get_value(
        "ECF Document",
        {"sales_invoice": source.name},
        ["name", "sales_invoice", "company", "ecf_type", "encf"],
        as_dict=True,
    )
    if original_ecf:
        frappe.get_doc("ECF Document", original_ecf.name).check_permission("read")

    try:
        validate_credit_note_source(source, original_ecf)
    except ValueError as error:
        frappe.throw(_(str(error)), frappe.ValidationError)

    from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_sales_return

    credit_note = make_sales_return(source_name, target_doc)
    try:
        prepare_credit_note_document(credit_note, source.name, original_ecf.name)
    except ValueError as error:
        frappe.throw(_(str(error)), frappe.ValidationError)
    return credit_note