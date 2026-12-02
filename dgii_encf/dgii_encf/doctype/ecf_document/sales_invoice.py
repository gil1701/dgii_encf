import frappe
from frappe import _

from dgii_encf.dgii_encf.doctype.ecf_document.submission_policy import is_manual_invoice_retry_allowed


@frappe.whitelist()
def get_sales_invoice_ecf_state(name):
    invoice = frappe.get_doc("Sales Invoice", name)
    invoice.check_permission("read")
    if invoice.docstatus != 1:
        return None

    document = frappe.db.get_value(
        "ECF Document",
        {"sales_invoice": invoice.name},
        ["name", "dgii_status", "signed_xml", "track_id"],
        as_dict=True,
    )
    if not document:
        return None

    document.printable = bool(
        document.signed_xml and document.dgii_status in {"Aceptado", "Aceptado condicional"}
    )
    document.pop("signed_xml", None)
    return document


@frappe.whitelist()
def get_sales_invoice_ecf_print_html(name):
    invoice = frappe.get_doc("Sales Invoice", name)
    invoice.check_permission("read")
    if invoice.docstatus != 1:
        frappe.throw(_("Solo se puede imprimir el e-CF de una factura enviada."), frappe.ValidationError)

    document_name = frappe.db.get_value("ECF Document", {"sales_invoice": invoice.name}, "name")
    if not document_name:
        frappe.throw(_("La factura no tiene un e-CF asociado."), frappe.ValidationError)

    original_user = frappe.session.user
    frappe.set_user("Administrator")
    try:
        from dgii_encf.dgii_encf.doctype.ecf_document.printing import ecf_print_html

        return str(ecf_print_html(document_name))
    finally:
        frappe.set_user(original_user)


@frappe.whitelist()
def retry_sales_invoice_ecf(name):
    invoice = frappe.get_doc("Sales Invoice", name)
    invoice.check_permission("write")
    if invoice.docstatus != 1:
        frappe.throw(_("Solo se puede reenviar el e-CF de una factura enviada."), frappe.ValidationError)

    document = frappe.db.get_value(
        "ECF Document",
        {"sales_invoice": invoice.name},
        ["name", "dgii_status"],
        as_dict=True,
    )
    if not document:
        frappe.throw(_("La factura no tiene un e-CF asociado."), frappe.ValidationError)
    if not is_manual_invoice_retry_allowed(document.dgii_status):
        frappe.throw(
            _("El reenvío manual solo se permite cuando DGII no recibió el comprobante por un fallo de conexión."),
            frappe.ValidationError,
        )

    job = frappe.enqueue(
        "dgii_encf.dgii_encf.doctype.ecf_document.ecf_document.process_sales_invoice_ecf_submission",
        queue="long",
        timeout=300,
        enqueue_after_commit=True,
        name=document.name,
    )
    return {
        "queued": True,
        "job_name": getattr(job, "id", None),
        "message": _("Se encoló el reintento del mismo e-CF; no se generará otro número."),
    }