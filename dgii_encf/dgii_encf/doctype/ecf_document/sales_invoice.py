import frappe
from frappe import _

from dgii_encf.dgii_encf.doctype.ecf_document.recipient_delivery import RETRYABLE_DELIVERY_STATUSES
from dgii_encf.dgii_encf.doctype.ecf_document.recipient_directory import is_ri_alternative_allowed
from dgii_encf.dgii_encf.doctype.ecf_document.submission_policy import (
    is_anecf_state_blocking,
    is_contingency_ri_allowed,
    is_deferred_submission_ri_allowed,
    is_manual_invoice_retry_allowed,
)
from dgii_encf.dgii_encf.doctype.ecf_document.technical_contingency_policy import is_contingency_replacement


@frappe.whitelist()
def get_sales_invoice_ecf_state(name):
    invoice = frappe.get_doc("Sales Invoice", name)
    invoice.check_permission("read")
    if invoice.docstatus != 1:
        return None

    document = frappe.db.get_value(
        "ECF Document",
        {"sales_invoice": invoice.name},
        [
            "name",
            "dgii_status",
            "dgii_environment",
            "anecf_status",
            "signed_xml",
            "deferred_submission",
            "track_id",
            "recipient_directory_status",
            "buyer_delivery_status",
            "contingency_replacement",
        ],
        as_dict=True,
    )
    if not document:
        return None

    is_cancelled = is_anecf_state_blocking(document.anecf_status)
    accepted_printable = (
        not is_cancelled
        and not is_contingency_replacement(document.contingency_replacement)
        and document.dgii_status in {"Aceptado", "Aceptado condicional"}
        and is_ri_alternative_allowed(document.recipient_directory_status)
    )
    contingency_printable = is_contingency_ri_allowed(
        document.dgii_status,
        document.signed_xml,
        document.dgii_environment,
        document.anecf_status,
    ) and not is_cancelled and not is_contingency_replacement(document.contingency_replacement)
    deferred_printable = is_deferred_submission_ri_allowed(
        document.dgii_status,
        document.signed_xml,
        document.dgii_environment,
        document.deferred_submission,
        document.anecf_status,
    ) and not is_contingency_replacement(document.contingency_replacement)
    document.printable = bool(
        document.signed_xml and (accepted_printable or contingency_printable or deferred_printable)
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
        "dgii_encf.dgii_encf.doctype.ecf_document.ecf_document.process_pending_ecf_submission_retries",
        queue="long",
        timeout=300,
        enqueue_after_commit=True,
        name=document.name,
    )
    return {
        "queued": True,
        "job_name": getattr(job, "id", None),
        "message": _(
            "El reintento respetará la disponibilidad DGII y el intervalo programado; no se generará otro número."
        ),
    }


@frappe.whitelist()
def retry_sales_invoice_recipient_delivery(name):
    invoice = frappe.get_doc("Sales Invoice", name)
    invoice.check_permission("write")
    if invoice.docstatus != 1:
        frappe.throw(_("Solo se puede reintentar la entrega del e-CF de una factura enviada."), frappe.ValidationError)

    document = frappe.db.get_value(
        "ECF Document",
        {"sales_invoice": invoice.name},
        ["name", "dgii_status", "buyer_delivery_status", "contingency_replacement"],
        as_dict=True,
    )
    if not document or document.dgii_status not in {"Aceptado", "Aceptado condicional"}:
        frappe.throw(_("Solo se puede entregar al comprador un e-CF aceptado por DGII."), frappe.ValidationError)
    if is_contingency_replacement(document.contingency_replacement):
        frappe.throw(
            _("El e-CF de reemplazo por contingencia se envía únicamente a DGII, no al comprador."),
            frappe.ValidationError,
        )
    if document.buyer_delivery_status not in RETRYABLE_DELIVERY_STATUSES:
        frappe.throw(
            _("El reintento solo se permite ante un error de consulta o una conexión que no entregó el XML."),
            frappe.ValidationError,
        )

    frappe.db.set_value("ECF Document", document.name, "buyer_delivery_status", "Pendiente", update_modified=False)
    frappe.enqueue(
        "dgii_encf.dgii_encf.doctype.ecf_document.recipient_delivery.process_accepted_ecf_delivery",
        queue="long",
        timeout=300,
        enqueue_after_commit=True,
        document_name=document.name,
    )
    return {"queued": True, "message": _("Se encoló la consulta y entrega al comprador.")}