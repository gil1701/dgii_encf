import frappe
from frappe import _

from dgii_encf.dgii_encf.doctype.ecf_document.debit_note_utils import (
    prepare_debit_note_document,
    validate_debit_note_source,
)


@frappe.whitelist()
def make_debit_note_from_sales_invoice(source_name, target_doc=None):
    """Return an editable type-33 Sales Invoice draft copied from its source."""
    if not frappe.has_permission("Sales Invoice", "create"):
        frappe.throw(_("No tienes permiso para crear notas de débito."), frappe.PermissionError)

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
        validate_debit_note_source(source, original_ecf)
    except ValueError as error:
        frappe.throw(_(str(error)), frappe.ValidationError)

    debit_note = frappe.copy_doc(source, ignore_no_copy=True)
    prepare_debit_note_document(debit_note, source.name, original_ecf.name)
    return debit_note