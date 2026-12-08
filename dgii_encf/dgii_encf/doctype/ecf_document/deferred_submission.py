import secrets

import frappe
from frappe import _
from frappe.utils import now_datetime
from frappe.utils.password import set_encrypted_password

from dgii_encf.dgii_encf.doctype.ecf_document.deferred_submission_policy import (
    build_deferred_consultation_url,
    deferred_temporary_state,
    hash_consultation_token,
    normalize_temporary_reason,
    validate_consultation_base_url,
)
from dgii_encf.dgii_encf.doctype.ecf_document.submission_policy import deferred_submission_deadline


AUTOMATIC_GENERATION_FAILURE_REASON = "e-CF no generado o no validado integralmente"


def create_deferred_temporary_document(invoice, reason, ecf_document_name=None):
    """Create an authorized, non-fiscal placeholder and its capability URL once per invoice."""
    reason = normalize_temporary_reason(reason)
    _validate_deferred_invoice(invoice)
    settings = frappe.get_cached_doc("ECF Settings", invoice.company)
    ecf_document_name = ecf_document_name or frappe.db.get_value(
        "ECF Document", {"sales_invoice": invoice.name}, "name"
    )
    try:
        base_url = validate_consultation_base_url(settings.deferred_submission_public_base_url)
        available_from = deferred_submission_deadline(
            invoice.posting_date,
            invoice.posting_time,
            24,
        )
    except ValueError as error:
        frappe.throw(_(str(error)), frappe.ValidationError)

    frappe.db.sql("SELECT name FROM `tabSales Invoice` WHERE name = %s FOR UPDATE", (invoice.name,))
    existing_name = frappe.db.get_value(
        "ECF Deferred Submission", {"sales_invoice": invoice.name}, "name"
    )
    if existing_name:
        record = frappe.get_doc("ECF Deferred Submission", existing_name)
        _link_ecf_document(record, ecf_document_name)
        return record

    token = secrets.token_urlsafe(32)
    token_hash = hash_consultation_token(token)
    record = frappe.get_doc(
        {
            "doctype": "ECF Deferred Submission",
            "company": invoice.company,
            "sales_invoice": invoice.name,
            "ecf_document": ecf_document_name,
            "failure_reason": reason,
            "available_from": available_from,
            "consultation_token_hash": token_hash,
        }
    )
    record.insert(ignore_permissions=True)
    set_encrypted_password(
        record.doctype,
        record.name,
        token,
        fieldname="consultation_token",
    )
    record.consultation_url = build_deferred_consultation_url(base_url, token)
    return record


@frappe.whitelist()
def get_sales_invoice_deferred_submission(name):
    invoice = frappe.get_doc("Sales Invoice", name)
    invoice.check_permission("read")
    if invoice.docstatus != 1:
        return None
    record_name = frappe.db.get_value(
        "ECF Deferred Submission", {"sales_invoice": invoice.name}, "name"
    )
    if not record_name:
        return None
    record = frappe.get_doc("ECF Deferred Submission", record_name)
    return {
        "name": record.name,
        "ecf_document": record.ecf_document,
    }


@frappe.whitelist()
def create_sales_invoice_deferred_temporary_document(name, reason):
    invoice = frappe.get_doc("Sales Invoice", name)
    invoice.check_permission("write")
    if invoice.docstatus != 1:
        frappe.throw(_("Solo se puede generar el documento temporal desde una factura enviada."), frappe.ValidationError)
    record = create_deferred_temporary_document(invoice, reason)
    return {"name": record.name, "message": _("Documento temporal creado; no tiene validez fiscal.")}


@frappe.whitelist()
def retry_deferred_ecf_generation(name):
    record = frappe.get_doc("ECF Deferred Submission", name)
    invoice = frappe.get_doc("Sales Invoice", record.sales_invoice)
    invoice.check_permission("write")
    if invoice.docstatus != 1:
        frappe.throw(_("La factura asociada debe estar enviada."), frappe.ValidationError)
    record.check_permission("read")
    if record.ecf_document:
        ecf_document = frappe.get_doc("ECF Document", record.ecf_document)
        if ecf_document.signed_xml:
            return {
                "generated": True,
                "message": _("El e-CF firmado ya está asociado; envíalo a DGII desde el documento e-CF."),
            }

    frappe.db.sql(
        "SELECT name FROM `tabECF Deferred Submission` WHERE name = %s FOR UPDATE",
        (record.name,),
    )
    existing_ecf_document = frappe.db.get_value(
        "ECF Document", {"sales_invoice": invoice.name}, "name"
    )
    if existing_ecf_document:
        _link_ecf_document(record, existing_ecf_document)

    from dgii_encf.dgii_encf.doctype.ecf_sequence.generation import generate_ecf_for_sales_invoice

    generate_ecf_for_sales_invoice(invoice)
    ecf_document_name = frappe.db.get_value(
        "ECF Document", {"sales_invoice": invoice.name}, "name"
    )
    if not ecf_document_name:
        return {
            "generated": False,
            "message": _("No se generó el e-CF; se conserva el documento temporal para consulta posterior."),
        }
    _link_ecf_document(record, ecf_document_name)
    ecf_document = frappe.get_doc("ECF Document", ecf_document_name)
    if not ecf_document.signed_xml:
        return {
            "generated": False,
            "message": _("El e-CF aún no está firmado; corrige la causa y vuelve a intentar."),
        }
    return {
        "generated": True,
        "message": _("e-CF generado y firmado. Envíalo a DGII desde el documento e-CF dentro del plazo autorizado."),
    }


@frappe.whitelist(allow_guest=True)
def get_deferred_ecf(token):
    try:
        token_hash = hash_consultation_token(token)
    except ValueError:
        frappe.throw(_("La consulta solicitada no está disponible."), frappe.DoesNotExistError)
    record_name = frappe.db.get_value(
        "ECF Deferred Submission", {"consultation_token_hash": token_hash}, "name"
    )
    if not record_name:
        frappe.throw(_("La consulta solicitada no está disponible."), frappe.DoesNotExistError)

    record = frappe.get_doc("ECF Deferred Submission", record_name)
    invoice_status = frappe.db.get_value("Sales Invoice", record.sales_invoice, "docstatus")
    ecf_document_name = record.ecf_document or frappe.db.get_value(
        "ECF Document", {"sales_invoice": record.sales_invoice}, "name"
    )
    ecf_document = frappe.get_doc("ECF Document", ecf_document_name) if ecf_document_name else None
    if ecf_document and (
        ecf_document.sales_invoice != record.sales_invoice or ecf_document.company != record.company
    ):
        ecf_document = None
    state = deferred_temporary_state(
        dgii_status=ecf_document.dgii_status if ecf_document else None,
        signed_xml=ecf_document.signed_xml if ecf_document else None,
        environment=ecf_document.dgii_environment if ecf_document else None,
        deferred_submission=ecf_document.deferred_submission if ecf_document else False,
        anecf_status=ecf_document.anecf_status if ecf_document else None,
        available_at=record.available_from,
        now=now_datetime(),
    ) if invoice_status == 1 else "No disponible"

    response = {
        "status": state,
        "available_from": str(record.available_from),
        "message": _public_state_message(state),
    }
    if state != "Disponible" or not ecf_document:
        return response

    try:
        xml_file_name = frappe.db.get_value("File", {"file_url": ecf_document.signed_xml}, "name")
        if not xml_file_name:
            raise ValueError("No se encontró el XML e-CF firmado.")
        xml_file = frappe.get_doc("File", xml_file_name)
        if not xml_file.is_private:
            raise ValueError("El XML e-CF firmado debe ser privado.")
        signed_content = xml_file.get_content()
        _validate_public_ecf(ecf_document, signed_content)
        response.update(
            {
                "encf": ecf_document.encf,
                "signed_xml": signed_content.decode("utf-8")
                if isinstance(signed_content, bytes)
                else str(signed_content),
            }
        )
    except Exception:
        frappe.log_error(
            title="Consulta pública de e-CF diferido no disponible",
            message=f"No se pudo validar el e-CF asociado a {record.name}.",
        )
        return {
            "status": "No disponible",
            "available_from": str(record.available_from),
            "message": _public_state_message("No disponible"),
        }
    return response


def _validate_deferred_invoice(invoice):
    if invoice.docstatus != 1 or not invoice.get("dgii_deferred_submission"):
        frappe.throw(
            _("El documento temporal solo corresponde a una factura enviada y marcada para envío diferido."),
            frappe.ValidationError,
        )
    settings = frappe.get_cached_doc("ECF Settings", invoice.company)
    if settings.environment != "eCF" or not settings.dgii_deferred_submission_authorized:
        frappe.throw(
            _("El documento temporal requiere autorización de envío diferido vigente en producción."),
            frappe.ValidationError,
        )
    company = frappe.get_cached_doc("Company", invoice.company)
    if not company.tax_id or not (company.company_name or company.name):
        frappe.throw(
            _("El documento temporal requiere la razón social y el RNC/cédula de la empresa."),
            frappe.ValidationError,
        )
    if not (invoice.customer_name or frappe.db.get_value("Customer", invoice.customer, "customer_name")):
        frappe.throw(_("El documento temporal requiere el nombre del comprador."), frappe.ValidationError)
    if not invoice.posting_date or invoice.grand_total is None or not invoice.items:
        frappe.throw(
            _("El documento temporal requiere fecha, monto total y al menos un detalle de bienes o servicios."),
            frappe.ValidationError,
        )
    if any(not (item.description or item.item_name or item.item_code) for item in invoice.items):
        frappe.throw(_("Cada línea del documento temporal debe describir el bien o servicio."), frappe.ValidationError)


def _link_ecf_document(record, ecf_document_name):
    if not ecf_document_name or record.ecf_document == ecf_document_name:
        return
    ecf_invoice = frappe.db.get_value(
        "ECF Document", ecf_document_name, ["sales_invoice", "company"], as_dict=True
    )
    if not ecf_invoice or ecf_invoice.sales_invoice != record.sales_invoice or ecf_invoice.company != record.company:
        frappe.throw(_("El e-CF debe corresponder a la misma factura y empresa del documento temporal."))
    frappe.db.set_value(
        "ECF Deferred Submission", record.name, "ecf_document", ecf_document_name, update_modified=False
    )
    record.ecf_document = ecf_document_name


def _public_state_message(state):
    return {
        "Pendiente de generación": "El e-CF todavía no ha sido generado.",
        "Pendiente de aceptación DGII": "El e-CF está pendiente de aceptación por la DGII.",
        "Disponible a partir de la fecha indicada": "El e-CF podrá consultarse a partir de la fecha indicada.",
        "Disponible": "El e-CF aceptado por la DGII está disponible.",
        "Rechazado por DGII": "El e-CF no fue aceptado por la DGII y no está disponible para fines fiscales.",
        "No disponible": "La consulta no está disponible en este momento.",
    }.get(state, "La consulta no está disponible en este momento.")


def _validate_public_ecf(document, signed_content):
    from frappe.utils import getdate

    from dgii_encf.dgii_encf.doctype.ecf_document.ecf_document import _expected_ecf_total
    from dgii_encf.dgii_encf.doctype.ecf_document.printing import _expected_buyer_rnc
    from dgii_encf.dgii_encf.doctype.ecf_document.schema_validation import validate_ecf_xml
    from dgii_encf.dgii_encf.doctype.ecf_document.signing import verify_xml_signature

    validate_ecf_xml(
        signed_content,
        document.ecf_type,
        document.encf,
        expected_rnc_emisor=frappe.db.get_value("Company", document.company, "tax_id"),
        expected_rnc_comprador=_expected_buyer_rnc(document),
        expected_issue_date=getdate(document.issue_date).strftime("%d-%m-%Y"),
        expected_total=_expected_ecf_total(document),
    )
    verify_xml_signature(signed_content)
