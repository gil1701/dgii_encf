import json
import re

import frappe
import requests
from frappe import _
from frappe.utils import now_datetime

from dgii_encf.dgii_encf.doctype.ecf_document.recipient_directory import (
    DIRECTORY_ROOTS,
    directory_lookup_url,
    normalize_rnc,
)
from dgii_encf.dgii_encf.doctype.ecf_document.submission_policy import is_definite_connection_failure
from dgii_encf.dgii_encf.doctype.ecf_document.technical_contingency_policy import is_contingency_replacement


DGII_ACCEPTED_STATUSES = {"Aceptado", "Aceptado condicional"}
RETRYABLE_DELIVERY_STATUSES = {"Error de consulta", "Fallo de conexión"}


def enqueue_accepted_ecf_delivery(document_name):
    document = frappe.db.get_value(
        "ECF Document",
        document_name,
        ["sales_invoice", "dgii_status", "buyer_delivery_status", "contingency_replacement"],
        as_dict=True,
    )
    if (
        not document
        or is_contingency_replacement(getattr(document, "contingency_replacement", 0))
        or not document.sales_invoice
        or document.dgii_status not in DGII_ACCEPTED_STATUSES
        or document.buyer_delivery_status not in {None, "", "No evaluado", "Pendiente"}
    ):
        return False

    frappe.enqueue(
        "dgii_encf.dgii_encf.doctype.ecf_document.recipient_delivery.process_accepted_ecf_delivery",
        queue="long",
        timeout=300,
        enqueue_after_commit=True,
        document_name=document_name,
    )
    return True


def process_accepted_ecf_delivery(document_name):
    original_user = frappe.session.user
    frappe.set_user("Administrator")
    directory_lookup_succeeded = False
    recipient_request_started = False
    document = None
    try:
        document = frappe.get_doc("ECF Document", document_name)
        if not document.sales_invoice or document.dgii_status not in DGII_ACCEPTED_STATUSES:
            return {"status": "No aplica", "message": "El e-CF no está aceptado o no pertenece a una factura de venta."}
        if is_contingency_replacement(getattr(document, "contingency_replacement", 0)):
            document.db_set("buyer_delivery_status", "No requerida: reemplazo de contingencia", update_modified=False)
            document.db_set(
                "recipient_delivery_message",
                "Los e-CF de reemplazo se envían únicamente a DGII; el comprobante no electrónico ya fue entregado al comprador.",
                update_modified=False,
            )
            frappe.db.commit()
            return {"status": "No requerida: reemplazo de contingencia"}
        if not _claim_recipient_delivery(document):
            return {"status": document.buyer_delivery_status, "message": "La entrega ya fue procesada o está en curso."}

        buyer_rnc = normalize_rnc(document.buyer_rnc)
        if not re.fullmatch(r"[0-9]{9}|[0-9]{11}", buyer_rnc):
            document.db_set("recipient_directory_status", "Sin RNC para consultar", update_modified=False)
            document.db_set("buyer_delivery_status", "RI requerida", update_modified=False)
            document.db_set("recipient_delivery_message", "El comprador no tiene RNC dominicano para consultar en el directorio DGII.", update_modified=False)
            frappe.db.commit()
            return {"status": "RI requerida"}

        settings = frappe.get_doc("ECF Settings", document.company)
        if settings.environment not in DIRECTORY_ROOTS:
            raise ValueError("Configura un ambiente oficial DGII para consultar el directorio del comprador.")
        if document.dgii_environment != settings.environment:
            raise ValueError("El ambiente del documento no coincide con Configuración e-CF; no se enviará a otro ambiente.")

        from dgii_encf.dgii_encf.doctype.ecf_document.ecf_document import (
            _certificate_material,
            _dgii_client,
            _issuer_rnc,
            _private_file_content,
            _save_private_xml,
        )

        p12_content, password = _certificate_material(settings)
        client = _dgii_client(settings, p12_content, password)
        directory_entry = client.query_recipient_directory(
            directory_lookup_url(settings.environment), buyer_rnc
        )
        directory_lookup_succeeded = True

        if not directory_entry:
            document.db_set("recipient_directory_status", "No registrado", update_modified=False)
            document.db_set("recipient_directory_entry", None, update_modified=False)
            document.db_set("recipient_directory_checked_at", now_datetime(), update_modified=False)
            document.db_set("buyer_delivery_status", "RI requerida", update_modified=False)
            document.db_set("recipient_delivery_message", "El RNC comprador no aparece en el directorio electrónico DGII; corresponde entregar la representación impresa.", update_modified=False)
            frappe.db.commit()
            return {"status": "RI requerida", "message": "El comprador no está registrado como emisor electrónico."}

        directory_document = _save_directory_entry(settings.environment, directory_entry)
        document.db_set("recipient_directory_status", "Encontrado", update_modified=False)
        document.db_set("recipient_directory_entry", directory_document.name, update_modified=False)
        document.db_set("recipient_directory_checked_at", now_datetime(), update_modified=False)
        directory_entry = {
            "rnc": directory_document.rnc,
            "reception_url": directory_document.reception_url,
            "commercial_approval_url": directory_document.commercial_approval_url,
            "authentication_url": directory_document.authentication_url,
        }

        filename = f"{_issuer_rnc(document.company)}{document.encf}.xml"
        signed_xml = _private_file_content(document.signed_xml)

        def mark_recipient_request_started():
            nonlocal recipient_request_started
            recipient_request_started = True

        result = client.deliver_ecf_to_recipient(
            directory_entry,
            signed_xml,
            filename,
            _issuer_rnc(document.company),
            buyer_rnc,
            document.encf,
            on_delivery_start=mark_recipient_request_started,
        )
        acknowledgement = result["acknowledgement"]
        acknowledgement_file = _save_private_xml(
            document,
            "recipient_acknowledgement_file",
            f"{_issuer_rnc(document.company)}{document.encf}-arecf.xml",
            result["xml_content"],
        )
        document.db_set("recipient_acknowledgement_file", acknowledgement_file, update_modified=False)
        status = "XML recibido" if acknowledgement["status"] == "0" else "ARECF rechazado"
        message = {
            "estado": acknowledgement["status"],
            "codigo_motivo_no_recibido": acknowledgement["rejection_code"],
            "fecha_hora_acuse": acknowledgement["received_at"],
        }
        document.db_set("buyer_delivery_status", status, update_modified=False)
        document.db_set("recipient_delivery_at", now_datetime(), update_modified=False)
        document.db_set("recipient_delivery_message", json.dumps(message, ensure_ascii=False), update_modified=False)
        frappe.db.commit()
        return {"status": status, "message": json.dumps(message, ensure_ascii=False)}
    except requests.exceptions.RequestException as error:
        if document:
            if not directory_lookup_succeeded:
                document.db_set("recipient_directory_status", "Error de consulta", update_modified=False)
                status = "Error de consulta"
            elif recipient_request_started and not is_definite_connection_failure(error):
                status = "Envío incierto"
            else:
                status = "Fallo de conexión"
            _record_delivery_error(document, status, error)
            frappe.log_error(title="Error de red entregando e-CF al comprador", message=f"Documento {document_name}: {error}")
        return {"status": status if document else "Error", "message": str(error)}
    except Exception as error:
        error_message = str(error)
        if document:
            if not directory_lookup_succeeded:
                document.db_set("recipient_directory_status", "Error de consulta", update_modified=False)
                status = "Error de consulta"
            elif recipient_request_started:
                status = "Envío incierto"
                error_message = (
                    "La solicitud al comprador se inició, pero no se pudo validar su ARECF. "
                    f"Verifica con el receptor antes de cualquier reenvío. Detalle: {error_message}"
                )
            else:
                status = "Error de respuesta"
            _record_delivery_error(document, status, error_message)
        frappe.log_error(title="Error entregando e-CF al comprador", message=f"Documento {document_name}: {error_message}")
        return {"status": status if document else "Error", "message": error_message}
    finally:
        frappe.set_user(original_user)


@frappe.whitelist()
def retry_accepted_ecf_delivery(name):
    document = frappe.get_doc("ECF Document", name)
    document.check_permission("write")
    if is_contingency_replacement(getattr(document, "contingency_replacement", 0)):
        frappe.throw(
            _("El e-CF de reemplazo por contingencia se envía únicamente a DGII, no al comprador."),
            frappe.ValidationError,
        )
    if document.dgii_status not in DGII_ACCEPTED_STATUSES:
        frappe.throw(_("Solo se puede entregar al comprador un e-CF aceptado por DGII."), frappe.ValidationError)
    if document.buyer_delivery_status not in RETRYABLE_DELIVERY_STATUSES:
        frappe.throw(
            _("El reintento solo se permite ante un error de consulta o una conexión que no entregó el XML."),
            frappe.ValidationError,
        )

    document.db_set("buyer_delivery_status", "Pendiente", update_modified=False)
    frappe.enqueue(
        "dgii_encf.dgii_encf.doctype.ecf_document.recipient_delivery.process_accepted_ecf_delivery",
        queue="long",
        timeout=300,
        enqueue_after_commit=True,
        document_name=name,
    )
    return {"queued": True, "message": _("Se encoló la consulta y entrega al comprador.")}


def _claim_recipient_delivery(document):
    locked = frappe.db.sql(
        "SELECT buyer_delivery_status FROM `tabECF Document` WHERE name = %s FOR UPDATE",
        (document.name,),
        as_dict=True,
    )
    current_status = locked[0].buyer_delivery_status if locked else None
    if current_status not in {None, "", "Pendiente"}:
        frappe.db.rollback()
        document.buyer_delivery_status = current_status
        return False
    frappe.db.set_value("ECF Document", document.name, "buyer_delivery_status", "En curso", update_modified=False)
    frappe.db.commit()
    document.buyer_delivery_status = "En curso"
    return True


def _save_directory_entry(environment, entry):
    directory_key = f"{environment}-{entry['rnc']}"
    if frappe.db.exists("DGII Electronic Issuer", directory_key):
        document = frappe.get_doc("DGII Electronic Issuer", directory_key)
    else:
        document = frappe.new_doc("DGII Electronic Issuer")
        document.directory_key = directory_key
    document.environment = environment
    document.rnc = entry["rnc"]
    document.legal_name = entry["legal_name"]
    document.reception_url = entry["reception_url"]
    document.commercial_approval_url = entry["commercial_approval_url"]
    document.authentication_url = entry["authentication_url"]
    document.directory_checked_at = now_datetime()
    if document.is_new():
        document.insert(ignore_permissions=True)
    else:
        document.save(ignore_permissions=True)
    return document


def _record_delivery_error(document, status, error):
    document.db_set("buyer_delivery_status", status, update_modified=False)
    document.db_set("recipient_delivery_at", now_datetime(), update_modified=False)
    document.db_set("recipient_delivery_message", str(error)[:2000], update_modified=False)
    frappe.db.commit()