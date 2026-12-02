import frappe
from frappe import _


SOURCE_FIELDS = {
    "Sales Invoice": "sales_invoice",
    "Purchase Invoice": "purchase_invoice",
    "ECF Minor Expense": "minor_expense",
}


def prevent_deleting_ecf_source(doc, method=None):
    if doc.doctype in {"Sales Invoice", "Purchase Invoice"}:
        frappe.throw(
            _("Las facturas de venta y compra se conservan y no se pueden eliminar. Anúlalas según el flujo contable."),
            frappe.ValidationError,
        )

    source_field = SOURCE_FIELDS.get(doc.doctype)
    has_ecf_record = bool(source_field and frappe.db.exists("ECF Document", {source_field: doc.name}))
    has_ecf_reference = bool(
        doc.get("dgii_encf")
        or doc.get("dgii_generated_encf")
        or doc.get("dgii_received_document")
    )
    if has_ecf_record or has_ecf_reference:
        frappe.throw(
            _("No se puede eliminar un documento que ya tiene un comprobante e-CF. Anúlalo según el flujo contable, pero conserva su historial fiscal."),
            frappe.ValidationError,
        )