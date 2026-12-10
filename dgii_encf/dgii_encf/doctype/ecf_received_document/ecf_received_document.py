import json
from datetime import datetime

import frappe
from frappe import _
from frappe.model.document import Document
import requests

from dgii_encf.dgii_encf.doctype.ecf_document.dgii_client import (
    DGIIAPIError,
    sanitize_dgii_response,
)
from dgii_encf.dgii_encf.doctype.ecf_document.schema_validation import (
    get_ecf_security_code,
    validate_acecf_schema,
    validate_arecf_schema,
    validate_ecf_xml,
)
from dgii_encf.dgii_encf.doctype.ecf_document.signing import sign_xml, verify_xml_signature
from dgii_encf.dgii_encf.doctype.ecf_document.validation import (
    validate_ecf_type,
    validate_encf,
    validate_received_ecf_deletion,
)
from dgii_encf.dgii_encf.doctype.ecf_received_document.approval import (
    DOMINICAN_TIMEZONE,
    approval_response_state,
    build_acecf_xml,
    parse_ecf_issue_date,
    received_ecf_status,
)
from dgii_encf.dgii_encf.doctype.ecf_received_document.approval_retry import (
    validate_commercial_approval_retry,
)
from dgii_encf.dgii_encf.doctype.ecf_received_document.approval_endpoint import (
    get_supplier_approval_endpoint,
)
from dgii_encf.dgii_encf.inbound_services import (
    certificate_fingerprint,
    digest_xml,
    normalize_tax_id,
    parse_trusted_sender_certificates,
    validate_certificate_dates,
)
from dgii_encf.dgii_encf.doctype.ecf_settings.feature_control import ensure_electronic_invoicing_enabled


class ECFReceivedDocument(Document):
    def on_trash(self):
        _lock_document(self.name)
        self.reload()
        _validate_unapproved_received_ecf_deletion(self)


@frappe.whitelist()
def query_received_ecf_status(name):
    document = _get_writable_received_document(name)
    if document.document_kind != "e-CF recibido" or document.acknowledgement_status != "Recibido":
        frappe.throw(_("Solo se puede consultar el estado de un e-CF recibido técnicamente."))
    if not document.document_xml or not document.xml_sha256:
        frappe.throw(_("El documento no conserva el XML original recibido."))

    settings = _get_company_settings(document.company)
    if not settings.ecf_status_url:
        frappe.throw(_("Configura la URL del servicio de consulta de estado (ConsultaEstado) para este ambiente en Configuración e-CF."))

    from dgii_encf.dgii_encf.doctype.ecf_document.ecf_document import (
        _certificate_material,
        _dgii_client,
        _private_file_content,
    )

    p12_content, password = _certificate_material(settings)
    try:
        source_xml = _private_file_content(document.document_xml)
        if digest_xml(source_xml) != document.xml_sha256:
            raise ValueError("El XML recibido cambió desde su recepción; no se consultará el estado.")
        validate_ecf_xml(
            source_xml,
            document.ecf_type,
            document.encf,
            expected_rnc_emisor=normalize_tax_id(document.rnc_emisor),
            expected_rnc_comprador=normalize_tax_id(document.rnc_comprador),
            expected_issue_date=parse_ecf_issue_date(document.issue_date).strftime("%d-%m-%Y"),
            expected_total=document.total,
        )
        sender_certificate = verify_xml_signature(source_xml)
        if certificate_fingerprint(sender_certificate) != document.signature_fingerprint:
            raise ValueError("El certificado del e-CF no coincide con la huella registrada al recibirlo.")

        security_code = get_ecf_security_code(source_xml)
        client = _dgii_client(settings, p12_content, password)
        response = client.query_ecf_status(
            normalize_tax_id(document.rnc_emisor),
            document.encf,
            normalize_tax_id(document.rnc_comprador),
            security_code,
        )
        status = received_ecf_status(response)
        _save_received_ecf_status(document.name, status, response, settings.environment)
        return {
            "success": status != "Error de consulta",
            "status": status,
            "message": _("Estado consultado en DGII: {0}.").format(status),
        }
    except DGIIAPIError as error:
        response = error.response_data or {"error": str(error)}
    except requests.RequestException as error:
        response = {"error": str(error)}
    except (ValueError, TypeError) as error:
        response = {"error": str(error)}

    _save_received_ecf_status(document.name, "Error de consulta", response, settings.environment)
    return {
        "success": False,
        "status": "Error de consulta",
        "message": _("No se pudo consultar el estado en DGII. Revisa la respuesta registrada en este documento."),
    }


@frappe.whitelist()
def delete_unapproved_received_ecf(name):
    document = frappe.get_doc("ECF Received Document", name)
    document.check_permission("delete")
    _lock_document(document.name)
    document.reload()
    _validate_unapproved_received_ecf_deletion(document)
    _unlink_draft_purchase_invoices(document)
    frappe.delete_doc("ECF Received Document", document.name)
    return {"success": True, "message": _("Se eliminó el e-CF recibido del sistema local.")}


@frappe.whitelist()
def record_commercial_approval(name, decision, reason=None):
    document = _get_writable_received_document(name)
    _lock_document(document.name)
    document.reload()
    _validate_received_ecf_for_approval(document)

    if document.commercial_approval_file or document.commercial_status:
        frappe.throw(_("Ya existe una decisión comercial registrada para este documento."))

    if decision not in {"Aceptar", "Rechazar"}:
        frappe.throw(_("Selecciona Aceptar o Rechazar para la aprobación comercial."))

    accepted = decision == "Aceptar"
    settings = _get_company_settings(document.company)
    from dgii_encf.dgii_encf.doctype.ecf_document.ecf_document import (
        _certificate_material,
        _configured_certificate,
        _private_file_content,
    )

    p12_content, password = _certificate_material(settings)
    expected_certificate = _configured_certificate(document.company, required=True)
    metadata = {
        "rnc_emisor": normalize_tax_id(document.rnc_emisor),
        "rnc_comprador": normalize_tax_id(document.rnc_comprador),
        "encf": validate_encf(document.encf, validate_ecf_type(document.ecf_type)),
        "issue_date": document.issue_date,
        "total": document.total,
    }
    source_xml = _private_file_content(document.document_xml)
    if digest_xml(source_xml) != document.xml_sha256:
        frappe.throw(_("El XML recibido cambió desde su recepción; no se puede aprobar."))

    try:
        validate_ecf_xml(
            source_xml,
            document.ecf_type,
            document.encf,
            expected_rnc_emisor=metadata["rnc_emisor"],
            expected_rnc_comprador=metadata["rnc_comprador"],
            expected_issue_date=parse_ecf_issue_date(document.issue_date).strftime("%d-%m-%Y"),
            expected_total=document.total,
        )
        source_certificate = verify_xml_signature(source_xml)
        validate_certificate_dates(source_certificate)
        if certificate_fingerprint(source_certificate) != document.signature_fingerprint:
            frappe.throw(_("El certificado del e-CF no coincide con la huella registrada al recibirlo."))

        approval_time = datetime.now(DOMINICAN_TIMEZONE)
        unsigned_xml = build_acecf_xml(metadata, accepted, reason, approval_time)
        signed_xml = sign_xml(unsigned_xml, p12_content, password)
        validate_acecf_schema(signed_xml)
        verify_xml_signature(signed_xml, expected_certificate)
    except ValueError as error:
        frappe.throw(_(str(error)), frappe.ValidationError)

    filename = f"{metadata['rnc_comprador']}{metadata['encf']}.xml"
    file_url = _save_private_xml(document, filename, signed_xml)
    document.commercial_status = "Aceptado" if accepted else "Rechazado"
    document.commercial_reason = "" if accepted else str(reason or "").strip()
    document.commercial_approval_file = file_url
    document.commercial_approval_generated_at = frappe.utils.now_datetime()
    document.dgii_approval_submission_status = "Pendiente"
    supplier = frappe.get_doc("Supplier", document.supplier) if document.supplier else None
    document.supplier_approval_delivery_status = (
        "Pendiente" if supplier and supplier.get("dgii_commercial_approval_url") else "No configurado"
    )
    document.save(ignore_permissions=True)
    return {"success": True, "message": _("ACECF generado, firmado y validado localmente."), "file": file_url}


@frappe.whitelist()
def send_commercial_approval_to_dgii(name, confirm_uncertain=False):
    document = _get_writable_received_document(name)
    _validate_ready_for_transmission(document)
    settings = _get_company_settings(document.company)
    if not settings.commercial_approval_url:
        frappe.throw(_("Configura en Configuración e-CF la URL oficial DGII para aprobación comercial."))

    from dgii_encf.dgii_encf.doctype.ecf_document.ecf_document import (
        _certificate_material,
        _dgii_client,
        _private_file_content,
    )

    p12_content, password = _certificate_material(settings)
    client = _dgii_client(settings, p12_content, password)
    content = _private_file_content(document.commercial_approval_file)
    metadata = validate_acecf_schema(content)
    filename = f"{metadata['rnc_comprador']}{metadata['encf']}.xml"
    client.ensure_authenticated()

    _start_transmission(
        document.name,
        "dgii_approval_submission_status",
        confirm_uncertain=confirm_uncertain,
    )
    try:
        response = client.submit_commercial_approval(content, filename)
    except requests.exceptions.RequestException as error:
        _finish_transmission(
            document.name,
            "dgii_approval_submission_status",
            "Envío incierto",
            "dgii_approval_response",
            {"error": str(error)},
            "dgii_approval_sent_at",
        )
        return {"success": False, "uncertain": True, "message": _("DGII no confirmó la recepción; no reenvíes el ACECF hasta verificarlo en DGII.")}
    except DGIIAPIError as error:
        http_status = int(error.response_data.get("http_status") or 0)
        uncertain = http_status >= 500
        status = (
            "Envío incierto"
            if uncertain
            else "Envío rechazado por DGII"
            if approval_response_state(error.response_data) == "rejected"
            else "Error DGII"
        )
        _finish_transmission(
            document.name,
            "dgii_approval_submission_status",
            status,
            "dgii_approval_response",
            error.response_data or {"error": str(error)},
            "dgii_approval_sent_at",
        )
        return {
            "success": False,
            "uncertain": uncertain,
            "message": (
                _("DGII respondió con un error de servidor; verifica el resultado antes de reenviar.")
                if uncertain
                else str(error)
            ),
        }
    except (ValueError, TypeError) as error:
        _finish_transmission(
            document.name,
            "dgii_approval_submission_status",
            "Envío incierto",
            "dgii_approval_response",
            {"error": str(error)},
            "dgii_approval_sent_at",
        )
        return {"success": False, "uncertain": True, "message": _("No se pudo interpretar la respuesta DGII; verifica el resultado antes de cualquier reenvío.")}

    result_state = approval_response_state(response)
    status = {
        "accepted": "Aceptado por DGII",
        "rejected": "Envío rechazado por DGII",
        "unknown": "Envío incierto",
    }[result_state]
    _finish_transmission(
        document.name,
        "dgii_approval_submission_status",
        status,
        "dgii_approval_response",
        response,
        "dgii_approval_sent_at",
    )
    return {
        "success": result_state == "accepted",
        "uncertain": result_state == "unknown",
        "message": _(
            "DGII confirmó la aprobación comercial."
            if result_state == "accepted"
            else "DGII no procesó el ACECF (código 2); esto no significa que la decisión comercial de la empresa sea un rechazo. Revisa la respuesta guardada."
            if result_state == "rejected"
            else "La respuesta no permite confirmar el resultado; verifica DGII antes de reenviar."
        ),
    }


@frappe.whitelist()
def send_commercial_approval_to_supplier(name, confirm_uncertain=False):
    document = _get_writable_received_document(name)
    _validate_ready_for_transmission(document)
    if not document.supplier:
        frappe.throw(_("Asocia primero un proveedor al e-CF para entregar el ACECF."))
    supplier = frappe.get_doc("Supplier", document.supplier)
    endpoint = _supplier_approval_endpoint(
        supplier.get("dgii_commercial_approval_url"),
        _get_company_settings(document.company).environment,
    )
    if not endpoint:
        frappe.throw(_("Configura en el proveedor la URL de aprobación comercial publicada para este proveedor."))

    settings = _get_company_settings(document.company)
    from dgii_encf.dgii_encf.doctype.ecf_document.ecf_document import _private_file_content

    content = _private_file_content(document.commercial_approval_file)
    metadata = validate_acecf_schema(content)
    filename = f"{metadata['rnc_comprador']}{metadata['encf']}.xml"
    token = supplier.get_password("dgii_commercial_approval_token", raise_exception=False)
    headers = {"Accept": "application/xml"}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    _start_transmission(
        document.name,
        "supplier_approval_delivery_status",
        confirm_uncertain=confirm_uncertain,
    )
    try:
        response = requests.post(
            endpoint,
            files={"xml": (filename, content, "application/xml")},
            headers=headers,
            timeout=settings.timeout_seconds or 30,
            allow_redirects=False,
        )
    except requests.exceptions.RequestException as error:
        _finish_transmission(
            document.name,
            "supplier_approval_delivery_status",
            "Envío incierto",
            "supplier_approval_response",
            {"error": str(error)},
            "supplier_approval_sent_at",
        )
        return {"success": False, "uncertain": True, "message": _("No se confirmó la entrega al proveedor; consulta con el proveedor antes de reenviar.")}

    if not 200 <= response.status_code < 300:
        response_text = response.content.decode("utf-8", errors="replace")[:2000]
        status = "Envío incierto" if response.status_code >= 500 else "Error"
        _finish_transmission(
            document.name,
            "supplier_approval_delivery_status",
            status,
            "supplier_approval_response",
            {"http_status": response.status_code, "response": response_text},
            "supplier_approval_sent_at",
        )
        return {"success": False, "message": _("El proveedor respondió HTTP {0}; revisa el resultado guardado.").format(response.status_code)}

    try:
        validate_arecf_schema(response.content)
        certificate = verify_xml_signature(response.content)
        validate_certificate_dates(certificate)
        fingerprint = certificate_fingerprint(certificate)
        trusted = parse_trusted_sender_certificates(settings.trusted_sender_certificates)
        if trusted.get(fingerprint) != normalize_tax_id(document.rnc_emisor):
            raise ValueError("La firma ARECF del proveedor no corresponde a un certificado autorizado para su RNC.")
        ack_root = _parse_xml_root(response.content, "ARECF")
        detail = ack_root.find("./DetalleAcusedeRecibo")
        expected = {
            "RNCEmisor": normalize_tax_id(document.rnc_emisor),
            "RNCComprador": normalize_tax_id(document.rnc_comprador),
            "eNCF": document.encf,
        }
        for fieldname, value in expected.items():
            if (detail.findtext(f"./{fieldname}") or "") != value:
                raise ValueError("El ARECF no corresponde al RNC/e-NCF del documento aprobado.")
        received = detail.findtext("./Estado") == "0"
        if not received and detail.findtext("./Estado") != "1":
            raise ValueError("El estado ARECF devuelto no es válido.")
        ack_url = _save_private_xml(
            document,
            f"ARECF-{metadata['rnc_comprador']}{metadata['encf']}.xml",
            response.content,
        )
        response_summary = {
            "estado": detail.findtext("./Estado"),
            "codigo_motivo_no_recibido": detail.findtext("./CodigoMotivoNoRecibido"),
            "huella_certificado": fingerprint,
        }
    except (ValueError, TypeError) as error:
        _finish_transmission(
            document.name,
            "supplier_approval_delivery_status",
            "Error",
            "supplier_approval_response",
            {"error": str(error)},
            "supplier_approval_sent_at",
        )
        return {"success": False, "message": str(error)}

    _finish_transmission(
        document.name,
        "supplier_approval_delivery_status",
        "ARECF recibido" if received else "No recibido",
        "supplier_approval_response",
        response_summary,
        "supplier_approval_sent_at",
        acknowledgement_file=ack_url,
    )
    return {
        "success": received,
        "message": _("El proveedor confirmó la recepción técnica del ACECF." if received else "El proveedor no recibió técnicamente el ACECF; revisa el código del ARECF."),
    }


def _validate_received_ecf_for_approval(document):
    if document.document_kind != "e-CF recibido" or document.acknowledgement_status != "Recibido":
        frappe.throw(_("Solo se puede aprobar comercialmente un e-CF recibido y aceptado técnicamente."))
    if not document.dgii_ecf_status_checked_at:
        frappe.throw(_("Pulsa Consultar estado e-CF para obtener y registrar el estado directamente en DGII."))
    if document.dgii_ecf_status not in {"Aceptado", "Aceptado condicional"}:
        frappe.throw(_("Solo se puede emitir ACECF cuando la última consulta DGII indica Aceptado o Aceptado condicional."))
    if not document.document_xml or not document.xml_sha256:
        frappe.throw(_("El documento no conserva el XML original recibido."))
    company_rnc = normalize_tax_id(frappe.db.get_value("Company", document.company, "tax_id"))
    if not company_rnc or company_rnc != normalize_tax_id(document.rnc_comprador):
        frappe.throw(_("El RNC comprador del e-CF no coincide con la empresa receptora."))
    if not document.issue_date or document.total is None:
        frappe.throw(_("El e-CF recibido no tiene fecha de emisión o monto total válido."))


def _get_writable_received_document(name):
    document = frappe.get_doc("ECF Received Document", name)
    document.check_permission("write")
    ensure_electronic_invoicing_enabled(document.company)
    return document


def _validate_unapproved_received_ecf_deletion(document):
    try:
        validate_received_ecf_deletion(document)
    except ValueError as error:
        frappe.throw(_(str(error)), frappe.ValidationError)


def _unlink_draft_purchase_invoices(document):
    invoice_names = {document.get("purchase_invoice")} if document.get("purchase_invoice") else set()
    invoice_links = frappe.get_all(
        "Purchase Invoice",
        filters={"dgii_received_document": document.name},
        fields=["name"],
    )
    invoice_names.update(row.name for row in invoice_links)

    for invoice_name in sorted(invoice_names):
        frappe.db.sql(
            "SELECT name FROM `tabPurchase Invoice` WHERE name = %s FOR UPDATE",
            (invoice_name,),
        )
        if not frappe.db.exists("Purchase Invoice", invoice_name):
            continue
        invoice = frappe.get_doc("Purchase Invoice", invoice_name)
        invoice.check_permission("write")
        if int(invoice.docstatus or 0) != 0:
            frappe.throw(
                _("No se puede eliminar el e-CF recibido porque está vinculado a una factura de compra que no está en borrador."),
                frappe.ValidationError,
            )

    for invoice_name in sorted(invoice_names):
        if frappe.db.exists("Purchase Invoice", invoice_name):
            frappe.db.set_value(
                "Purchase Invoice",
                invoice_name,
                {
                    "dgii_received_document": None,
                    "dgii_received_ecf_total": None,
                    "dgii_received_ecf_itbis": None,
                },
            )


def _save_received_ecf_status(name, status, response, environment):
    frappe.db.set_value(
        "ECF Received Document",
        name,
        {
            "dgii_ecf_status": status,
            "dgii_ecf_status_environment": environment,
            "dgii_ecf_status_response": json.dumps(
                sanitize_dgii_response(response), ensure_ascii=False, sort_keys=True
            ),
            "dgii_ecf_status_checked_at": frappe.utils.now_datetime(),
        },
        update_modified=False,
    )


def _get_company_settings(company):
    if not frappe.db.exists("ECF Settings", company):
        frappe.throw(_("Crea la ficha Configuración e-CF de la empresa antes de aprobar el documento."))
    return frappe.get_doc("ECF Settings", company)


def _validate_ready_for_transmission(document):
    _validate_received_ecf_for_approval(document)
    if not document.commercial_approval_file or document.commercial_status not in {"Aceptado", "Rechazado"}:
        frappe.throw(_("Primero registra y firma la decisión comercial."))


def _lock_document(name):
    frappe.db.sql("SELECT name FROM `tabECF Received Document` WHERE name = %s FOR UPDATE", (name,))


def _start_transmission(name, fieldname, confirm_uncertain=False):
    _lock_document(name)
    current = frappe.db.get_value("ECF Received Document", name, fieldname)
    try:
        validate_commercial_approval_retry(fieldname, current, confirm_uncertain)
    except ValueError as error:
        frappe.throw(_(str(error)), frappe.ValidationError)
    frappe.db.set_value("ECF Received Document", name, fieldname, "Envío en curso", update_modified=False)
    frappe.db.commit()


def _finish_transmission(name, status_field, status, response_field, response, sent_at_field, acknowledgement_file=None):
    values = {
        status_field: status,
        response_field: json.dumps(sanitize_dgii_response(response), ensure_ascii=False, sort_keys=True),
        sent_at_field: frappe.utils.now_datetime(),
    }
    if acknowledgement_file:
        values["supplier_approval_ack_file"] = acknowledgement_file
    frappe.db.set_value("ECF Received Document", name, values, update_modified=False)
    frappe.db.commit()


def _save_private_xml(document, filename, content):
    try:
        xml_text = content.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise ValueError("El XML debe estar codificado en UTF-8.") from error
    file_doc = frappe.get_doc(
        {
            "doctype": "File",
            "file_name": filename,
            "attached_to_doctype": "ECF Received Document",
            "attached_to_name": document.name,
            "is_private": 1,
            "content": xml_text,
        }
    )
    file_doc.insert(ignore_permissions=True)
    return file_doc.file_url


def _supplier_approval_endpoint(value, environment):
    try:
        return get_supplier_approval_endpoint(
            value,
            environment,
        )
    except ValueError as error:
        frappe.throw(_(str(error)))


def _parse_xml_root(content, expected_root):
    from dgii_encf.dgii_encf.inbound_services import parse_xml_root

    return parse_xml_root(content, expected_root)