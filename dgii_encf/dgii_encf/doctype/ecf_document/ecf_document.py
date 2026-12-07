import json
import re
import time
from decimal import Decimal

import frappe
from frappe import _
from frappe.contacts.doctype.address.address import get_default_address
from frappe.model.document import Document
from frappe.utils import getdate
import requests

from dgii_encf.dgii_encf.doctype.ecf_document.dgii_client import (
    DGIIAPIError,
    DGIIClient,
    SubmissionUncertainError,
    sanitize_dgii_response,
)
from dgii_encf.dgii_encf.doctype.ecf_document.schema_validation import validate_ecf_xml
from dgii_encf.dgii_encf.doctype.ecf_document.schema_validation import validate_rfce_xml
from dgii_encf.dgii_encf.doctype.ecf_document.signing import (
    get_security_code,
    load_pkcs12_certificate,
    verify_xml_signature,
    sign_xml,
)
from dgii_encf.dgii_encf.doctype.ecf_document.validation import (
    calculate_invoice_balance_after_notes,
    validate_encf,
)
from dgii_encf.dgii_encf.doctype.ecf_document.company_address import company_address_text
from dgii_encf.dgii_encf.doctype.ecf_document.printing import validate_dgii_environment_snapshot
from dgii_encf.dgii_encf.doctype.ecf_document.xml_generation import (
    SOURCE_DOCTYPE_BY_ECF_TYPE,
    build_ecf_xml,
    build_rfce_xml,
    is_rfce_required,
    update_signature_datetime,
    validate_credit_note_total,
    validate_credit_note_xml_indicator,
)
from dgii_encf.dgii_encf.doctype.ecf_document.validation_workflow import (
    poll_dgii_status_until_terminal,
    process_pending_status_checks,
    run_validate_sign_send,
)
from dgii_encf.dgii_encf.doctype.ecf_document.submission_policy import (
    BULK_ECF_ACTIONS,
    is_bulk_candidate,
    is_definite_connection_failure,
    is_submission_allowed,
)
from dgii_encf.dgii_encf.doctype.ecf_settings.feature_control import (
    ensure_electronic_invoicing_enabled,
    is_electronic_invoicing_enabled,
    lock_electronic_invoicing_enabled,
)


class ECFDocument(Document):
    def validate(self):
        if self.is_new():
            ensure_electronic_invoicing_enabled(self.company)

        if not self.is_new():
            previous = self.get_doc_before_save()
            if previous and self.dgii_status != previous.dgii_status:
                self.dgii_status = previous.dgii_status

        try:
            self.encf = validate_encf(self.encf, self.ecf_type)
        except ValueError as error:
            frappe.throw(_(str(error)), frappe.ValidationError)

        source_fields = {
            "Sales Invoice": self.sales_invoice,
            "Purchase Invoice": self.purchase_invoice,
            "ECF Minor Expense": self.minor_expense,
        }
        selected_sources = [(doctype, name) for doctype, name in source_fields.items() if name]
        expected_source = SOURCE_DOCTYPE_BY_ECF_TYPE.get(str(self.ecf_type))
        if len(selected_sources) != 1 or selected_sources[0][0] != expected_source:
            frappe.throw(
                _("El e-CF {0} debe estar asociado a un único documento fuente de tipo {1}.").format(
                    self.ecf_type, expected_source
                ),
                frappe.ValidationError,
            )
        source_doctype, source_name = selected_sources[0]
        source = frappe.get_cached_doc(source_doctype, source_name)
        if source.docstatus != 1:
            frappe.throw(_("El documento fuente debe estar enviado antes de asociarlo a un e-CF."))
        if source.company != self.company:
            frappe.throw(_("La empresa del e-CF debe coincidir con la empresa del documento fuente."))
        if self.modified_ecf_document:
            modified = frappe.get_cached_doc("ECF Document", self.modified_ecf_document)
            if modified.company != self.company or modified.name == self.name:
                frappe.throw(_("El e-CF modificado debe pertenecer a la misma empresa y ser otro comprobante."))
            self.modified_ecf_encf = modified.encf
            self.modified_ecf_issue_date = modified.issue_date
            self.modified_ecf_total = abs(Decimal(str(modified.grand_total or 0)))

        if str(self.ecf_type) in {"33", "34"}:
            self.invoice_balance_after_notes = _invoice_balance_after_notes(self)
        else:
            self.invoice_balance_after_notes = None

        if str(self.ecf_type) == "34":
            _validate_credit_note_total(self)

        if not self.signed_xml:
            self.xml_validation_status = "Pendiente"
            return

        file_name = frappe.db.get_value("File", {"file_url": self.signed_xml}, "name")
        if not file_name:
            frappe.throw(_("No se encontró el archivo adjunto del XML e-CF."))

        xml_file = frappe.get_doc("File", file_name)
        if not xml_file.is_private:
            xml_file.is_private = 1
            xml_file.save(ignore_permissions=True)

        try:
            xml_content = xml_file.get_content()
            validate_ecf_xml(
                xml_content,
                self.ecf_type,
                self.encf,
                expected_rnc_emisor=frappe.db.get_value("Company", self.company, "tax_id"),
                expected_rnc_comprador=_expected_buyer_rnc(self),
                expected_issue_date=getdate(self.issue_date).strftime("%d-%m-%Y"),
                expected_total=self.grand_total,
            )
            expected_certificate = _configured_certificate(self.company, required=False)
            verify_xml_signature(xml_content, expected_certificate)
        except ValueError as error:
            frappe.throw(_(str(error)), frappe.ValidationError)

        _validate_credit_note_xml(self, xml_content)
        self.xml_validation_status = "Firmado y válido (XSD 1.0)"

    def on_trash(self):
        frappe.throw(
            _("Los comprobantes e-CF emitidos se conservan como registro fiscal y no se pueden eliminar."),
            frappe.ValidationError,
        )


@frappe.whitelist()
def generate_ecf_xml(name):
    document = _get_document(name)
    document.check_permission("write")
    ensure_electronic_invoicing_enabled(document.company)
    if document.generated_xml:
        return {"file_url": document.generated_xml, "message": "El XML ya está generado."}
    if document.signed_xml or document.dgii_status != "No enviado":
        frappe.throw(_("No se puede regenerar un e-CF que ya fue firmado o enviado."))

    source_doctype, source_name = _source_reference(document)
    source = frappe.get_doc(source_doctype, source_name)
    if source.docstatus != 1 or source.company != document.company:
        frappe.throw(_("El documento fuente debe estar enviado y pertenecer a la misma empresa."))
    settings = _get_settings(document.company)
    invoice_data = _invoice_mapping(source, document, settings, source_doctype)
    try:
        xml_content = build_ecf_xml(invoice_data, settings)
    except ValueError as error:
        frappe.throw(_(str(error)), frappe.ValidationError)

    _validate_credit_note_xml(document, xml_content)
    file_url = _save_private_xml(
        document,
        "generated_xml",
        f"{_issuer_rnc(document.company)}{document.encf}-unsigned.xml",
        xml_content,
    )
    document.xml_validation_status = "Pendiente"
    document.save(ignore_permissions=True)
    return {"file_url": file_url, "message": "XML generado; todavía no está firmado ni tiene validez fiscal."}


@frappe.whitelist()
def sign_ecf_xml(name):
    document = _get_document(name)
    document.check_permission("write")
    ensure_electronic_invoicing_enabled(document.company)
    frappe.db.sql("SELECT name FROM `tabECF Document` WHERE name = %s FOR UPDATE", (name,))
    document.reload()
    if not is_submission_allowed(document.dgii_status):
        frappe.throw(_("No se puede firmar un comprobante que ya fue enviado o tiene un resultado incierto."))
    if not document.generated_xml:
        frappe.throw(_("Genera primero el XML del e-CF."))
    if document.signed_xml:
        frappe.throw(_("Este e-CF ya fue firmado. No se volverá a firmar."))
    settings = _get_settings(document.company)
    p12_content, password = _certificate_material(settings)
    xml_content = update_signature_datetime(_private_file_content(document.generated_xml))
    rfce_content = None
    try:
        signed_content = sign_xml(xml_content, p12_content, password)
        certificate = load_pkcs12_certificate(p12_content, password)
        verify_xml_signature(signed_content, certificate)
        validate_ecf_xml(
            signed_content,
            document.ecf_type,
            document.encf,
            expected_rnc_emisor=frappe.db.get_value("Company", document.company, "tax_id"),
            expected_rnc_comprador=_expected_buyer_rnc(document),
            expected_issue_date=getdate(document.issue_date).strftime("%d-%m-%Y"),
            expected_total=document.grand_total,
        )
        if _is_rfce(document):
            rfce_content = _build_signed_rfce_content(
                document,
                signed_content,
                p12_content,
                password,
                certificate,
            )
    except ValueError as error:
        frappe.throw(_(str(error)), frappe.ValidationError)

    file_url = _save_private_xml(
        document,
        "signed_xml",
        f"{_issuer_rnc(document.company)}{document.encf}.xml",
        signed_content,
    )
    document.xml_validation_status = "Firmado y válido (XSD 1.0)"
    document.db_set("xml_validation_status", document.xml_validation_status, update_modified=False)
    document.db_set("signed_xml", file_url, update_modified=False)
    document.db_set("security_code", get_security_code(signed_content), update_modified=False)

    if rfce_content is not None:
        rfce_url = _save_private_xml(
            document,
            "submission_xml",
            f"{_issuer_rnc(document.company)}{document.encf}-rfce.xml",
            rfce_content,
        )
        document.db_set("submission_xml", rfce_url, update_modified=False)
    else:
        document.db_set("submission_xml", file_url, update_modified=False)
    return {"file_url": file_url, "message": "XML firmado y validado criptográficamente contra el certificado configurado."}


@frappe.whitelist()
def send_ecf_to_dgii(name):
    document = _get_document(name)
    document.check_permission("write")
    ensure_electronic_invoicing_enabled(document.company)
    if not document.signed_xml:
        frappe.throw(_("Firma el e-CF antes de enviarlo."))
    if not is_submission_allowed(document.dgii_status):
        frappe.throw(_("Este comprobante ya se intentó enviar y no puede volver a transmitirse."))

    source_doctype, source_name = _source_reference(document)
    source = frappe.get_doc(source_doctype, source_name)
    if source.docstatus != 1:
        frappe.throw(_("El documento fuente debe estar enviado para transmitir su e-CF."))

    settings = _get_settings(document.company)
    try:
        validate_dgii_environment_snapshot(document.dgii_environment, settings.environment)
    except ValueError as error:
        frappe.throw(_(str(error)), frappe.ValidationError)
    is_rfce = _is_rfce(document)
    if is_rfce and not settings.receive_rfce_url:
        frappe.throw(_("Configura en ECF Settings la URL oficial del servicio de recepción RFCE para este ambiente."))
    if document.ecf_type == "32" and document.currency != "DOP":
        frappe.throw(_("No se envía e-CF 32 en moneda extranjera sin una conversión fiscal aprobada a DOP."))
    submission_url = settings.receive_rfce_url if is_rfce else settings.receive_ecf_url
    if not submission_url:
        frappe.throw(_("Configura la URL de recepción DGII correspondiente en ECF Settings."))

    filename = f"{_issuer_rnc(document.company)}{document.encf}.xml"
    if not re.fullmatch(r"\d{9,11}E\d{12}\.xml", filename, re.IGNORECASE):
        frappe.throw(_("El RNC y el e-NCF no permiten formar el nombre de archivo requerido por DGII."))

    try:
        p12_content, password = _certificate_material(settings)
        certificate = load_pkcs12_certificate(p12_content, password)
        client = _dgii_client(settings, p12_content, password)
        signed_ecf_content = _private_file_content(document.signed_xml)
        validate_ecf_xml(
            signed_ecf_content,
            document.ecf_type,
            document.encf,
            expected_rnc_emisor=frappe.db.get_value("Company", document.company, "tax_id"),
            expected_rnc_comprador=_expected_buyer_rnc(document),
            expected_issue_date=getdate(document.issue_date).strftime("%d-%m-%Y"),
            expected_total=document.grand_total,
        )
        verify_xml_signature(signed_ecf_content, certificate)
        _validate_credit_note_xml(document, signed_ecf_content)
        if is_rfce:
            if document.submission_xml:
                xml_content = _private_file_content(document.submission_xml)
                _validate_rfce_for_document(xml_content, signed_ecf_content, document, certificate)
            else:
                xml_content = _build_signed_rfce_content(
                    document,
                    signed_ecf_content,
                    p12_content,
                    password,
                    certificate,
                )
                rfce_url = _save_private_xml(
                    document,
                    "submission_xml",
                    f"{_issuer_rnc(document.company)}{document.encf}-rfce.xml",
                    xml_content,
                )
                document.db_set("submission_xml", rfce_url, update_modified=False)
        else:
            xml_content = signed_ecf_content
        if not document.dgii_environment:
            document.db_set("dgii_environment", settings.environment, update_modified=False)
        token = client.ensure_authenticated()
    except requests.exceptions.RequestException as error:
        return _record_submission_outcome(
            document,
            "Fallo de red",
            error,
            "No se pudo conectar durante la autenticación; el e-CF no se transmitió y puede reintentarse.",
        )
    except DGIIAPIError as error:
        return _record_submission_outcome(document, "Error de transmisión", error, str(error))
    except ValueError as error:
        return _record_submission_outcome(document, "Error de transmisión", error, str(error))

    _claim_ecf_submission(document)
    try:
        result = client.submit_xml(xml_content, filename, rfce=is_rfce, token=token)
    except SubmissionUncertainError as error:
        return _record_submission_outcome(
            document,
            "Envío incierto",
            error,
            "El resultado es incierto. No reenvíes; consulta primero el estado del comprobante en DGII.",
        )
    except DGIIAPIError as error:
        return _record_submission_outcome(document, "Error de transmisión", error, str(error))
    except requests.exceptions.RequestException as error:
        if is_definite_connection_failure(error):
            return _record_submission_outcome(
                document,
                "Fallo de red",
                error,
                "No se pudo establecer conexión con DGII; la solicitud no fue transmitida y puede reintentarse.",
            )
        return _record_submission_outcome(
            document,
            "Envío incierto",
            error,
            "La conexión se interrumpió después de iniciar el envío. No reenvíes; consulta primero el estado en DGII.",
        )
    except ValueError as error:
        return _record_submission_outcome(
            document,
            "Envío incierto",
            error,
            "No se pudo interpretar la respuesta tras iniciar el envío. No reenvíes; consulta primero el estado en DGII.",
        )

    track_id = _value_case_insensitive(result, "trackId")
    sequence_usage = _sequence_usage_status(_value_case_insensitive(result, "secuenciaUtilizada"))
    if sequence_usage is not None:
        document.db_set("sequence_usage_status", sequence_usage, update_modified=False)
    if is_rfce:
        status_value = _value_case_insensitive(result, "estado")
        status = _status_from_response(status_value)
        if status == "Enviado":
            document.db_set("dgii_status", "Envío incierto", update_modified=False)
            _save_dgii_response(document, result)
            return {
                "status": "Envío incierto",
                "message": "DGII no devolvió un estado RFCE reconocido; consulta por e-NCF y código de seguridad antes de cualquier reintento.",
            }
        document.db_set("dgii_status", status, update_modified=False)
        _save_dgii_response(document, result)
        return {"status": status, "message": "DGII procesó sincrónicamente el RFCE; no se genera TrackId."}

    document.db_set("track_id", track_id, update_modified=False)
    document.db_set("dgii_status", "Enviado", update_modified=False)
    _save_dgii_response(document, result)
    return {"status": "Enviado", "track_id": track_id, "message": "DGII recibió el archivo; consulta el TrackId para conocer su estado final."}


@frappe.whitelist()
def validate_sign_and_send_ecf(name):
    """Generate if needed, validate/sign, persist, then submit once to configured DGII endpoint."""
    document = _get_document(name)
    document.check_permission("write")
    ensure_electronic_invoicing_enabled(document.company)
    if not is_submission_allowed(document.dgii_status):
        frappe.throw(_("Este comprobante ya fue enviado o su resultado no permite volver a transmitirlo."))

    return run_validate_sign_send(
        has_generated_xml=bool(document.generated_xml),
        has_signed_xml=bool(document.signed_xml),
        generate_xml=lambda: generate_ecf_xml(name),
        sign_xml=lambda: sign_ecf_xml(name),
        persist=lambda: frappe.db.commit(),
        send=lambda: send_ecf_to_dgii(name),
        query_status=lambda: query_dgii_status(name),
    )


def process_sales_invoice_ecf_submission(name):
    """Send a submitted Sales Invoice e-CF from a trusted background job."""
    original_user = frappe.session.user
    frappe.set_user("Administrator")
    try:
        document = frappe.get_doc("ECF Document", name)
        if not is_electronic_invoicing_enabled(document.company):
            return {"status": "Pausado", "message": "La facturación electrónica está pausada para esta empresa."}
        if not document.sales_invoice:
            frappe.throw(_("El proceso automático solo admite e-CF de facturas de venta."))
        if not is_submission_allowed(document.dgii_status):
            return {"status": document.dgii_status, "message": "El comprobante no está habilitado para envío."}
        result = validate_sign_and_send_ecf(name)
        return poll_dgii_status_until_terminal(
            result,
            query_status=lambda: query_dgii_status(name),
            wait=time.sleep,
        )
    finally:
        frappe.set_user(original_user)


def poll_pending_sales_invoice_ecf_statuses():
    """Keep checking submitted sales e-CFs until DGII returns a terminal result."""
    original_user = frappe.session.user
    frappe.set_user("Administrator")
    try:
        pending_documents = frappe.get_all(
            "ECF Document",
            filters={
                "sales_invoice": ["is", "set"],
                "track_id": ["is", "set"],
                "dgii_environment": ["is", "set"],
                "dgii_status": ["in", ["Enviado", "En proceso", "No encontrado"]],
            },
            fields=["name", "company"],
            order_by="modified asc",
        )
        return process_pending_status_checks(
            [
                document.name
                for document in pending_documents
                if is_electronic_invoicing_enabled(document.company)
            ],
            query_status=query_dgii_status,
            commit=frappe.db.commit,
            rollback=frappe.db.rollback,
            log_error=lambda name, error: frappe.log_error(
                title="Error consultando estado e-CF de venta",
                message=f"Documento {name}: {error}",
            ),
        )
    finally:
        frappe.set_user(original_user)


@frappe.whitelist()
def enqueue_bulk_ecf_action(action):
    if not frappe.has_permission("ECF Document", "write"):
        frappe.throw(_("No tienes permiso para procesar comprobantes e-CF."), frappe.PermissionError)
    if action not in BULK_ECF_ACTIONS:
        frappe.throw(_("La acción masiva solicitada no es válida."), frappe.ValidationError)

    names = _bulk_ecf_candidate_names(action)
    writable_names = []
    for name in names:
        document = _get_document(name)
        try:
            document.check_permission("write")
        except frappe.PermissionError:
            continue
        if not is_electronic_invoicing_enabled(document.company):
            continue
        writable_names.append(name)

    if not writable_names:
        return {"queued": False, "count": 0, "message": "No hay comprobantes elegibles para esta acción."}

    job = frappe.enqueue(
        "dgii_encf.dgii_encf.doctype.ecf_document.ecf_document.process_bulk_ecf_action",
        queue="long",
        timeout=3600,
        action=action,
        names=writable_names,
        requested_by=frappe.session.user,
    )
    return {"queued": True, "count": len(writable_names), "job_name": getattr(job, "id", None)}


def process_bulk_ecf_action(action, names, requested_by):
    if action not in BULK_ECF_ACTIONS:
        raise ValueError("La acción masiva solicitada no es válida.")
    frappe.set_user(requested_by)
    completed = 0
    failed = 0
    skipped = 0

    for name in names:
        try:
            document = _get_document(name)
            document.check_permission("write")
            if not is_electronic_invoicing_enabled(document.company):
                skipped += 1
                continue
            if not is_bulk_candidate(
                action,
                bool(document.generated_xml),
                bool(document.signed_xml),
                document.dgii_status,
            ):
                skipped += 1
                continue

            if action == "sign_and_send":
                result = validate_sign_and_send_ecf(name)
            elif action == "send_signed":
                result = send_ecf_to_dgii(name)
            else:
                result = sign_ecf_xml(name)

            if result.get("status") in {"Fallo de red", "Error de transmisión", "Envío incierto"}:
                failed += 1
            else:
                completed += 1
            frappe.db.commit()
        except Exception as error:
            frappe.db.rollback()
            failed += 1
            frappe.log_error(
                title="Error de proceso masivo e-CF",
                message=f"Documento {name}: {error}",
            )

    summary = {"action": action, "completed": completed, "failed": failed, "skipped": skipped}
    frappe.publish_realtime("dgii_ecf_bulk_completed", summary, user=requested_by)
    return summary


def _bulk_ecf_candidate_names(action):
    unsigned = action in {"sign_and_send", "sign_only"}
    signed_condition = "IFNULL(signed_xml, '') = ''" if unsigned else "IFNULL(signed_xml, '') != ''"
    rows = frappe.db.sql(
        f"""
        SELECT name, generated_xml, signed_xml, dgii_status
        FROM `tabECF Document`
        WHERE IFNULL(generated_xml, '') != ''
            AND {signed_condition}
            AND dgii_status IN ('No enviado', 'Fallo de red')
        ORDER BY creation, name
        """,
        as_dict=True,
    )
    return [
        row.name
        for row in rows
        if is_bulk_candidate(action, bool(row.generated_xml), bool(row.signed_xml), row.dgii_status)
    ]


def _claim_ecf_submission(document):
    if not lock_electronic_invoicing_enabled(document.company):
        frappe.throw(
            _("La facturación electrónica se pausó antes de transmitir el e-CF. No se envió a DGII."),
            frappe.ValidationError,
        )
    frappe.db.sql("SELECT name FROM `tabECF Document` WHERE name = %s FOR UPDATE", (document.name,))
    current_status = frappe.db.get_value("ECF Document", document.name, "dgii_status")
    if not is_submission_allowed(current_status):
        frappe.db.rollback()
        frappe.throw(_("Este comprobante ya se intentó enviar y no puede volver a transmitirse."))
    frappe.db.set_value("ECF Document", document.name, "dgii_status", "Envío en curso", update_modified=False)
    frappe.db.commit()
    document.dgii_status = "Envío en curso"


def _record_submission_outcome(document, status, error, message):
    document.db_set("dgii_status", status, update_modified=False)
    response = getattr(error, "response_data", None) or {"error": str(error)}
    _save_dgii_response(document, response)
    return {"status": status, "message": message}


@frappe.whitelist()
def query_dgii_status(name):
    document = _get_document(name)
    document.check_permission("write")
    ensure_electronic_invoicing_enabled(document.company)
    settings = _get_settings(document.company)
    try:
        validate_dgii_environment_snapshot(document.dgii_environment, settings.environment)
    except ValueError as error:
        frappe.throw(_(str(error)), frappe.ValidationError)
    p12_content, password = _certificate_material(settings)
    try:
        client = _dgii_client(settings, p12_content, password)
        if document.track_id:
            result = client.query_status(document.track_id)
        elif _is_rfce(document) and document.signed_xml:
            signed_ecf_content = _private_file_content(document.signed_xml)
            security_code = document.security_code or get_security_code(signed_ecf_content)
            if not document.security_code:
                document.db_set("security_code", security_code, update_modified=False)
            result = client.query_ecf_status(
                _issuer_rnc(document.company),
                document.encf,
                re.sub(r"\D", "", str(document.buyer_rnc or "")),
                security_code,
            )
        else:
            frappe.throw(_("El documento no tiene TrackId ni corresponde a un RFCE consultable por e-NCF."))
    except DGIIAPIError as error:
        _save_dgii_response(document, error.response_data or {"error": str(error)})
        return {"status": document.dgii_status, "message": str(error)}
    except (ValueError, requests.exceptions.RequestException) as error:
        return {"status": document.dgii_status, "message": str(error)}

    status = _status_from_response(_value_case_insensitive(result, "estado"))
    sequence_usage = _sequence_usage_status(_value_case_insensitive(result, "secuenciaUtilizada"))
    if (
        not document.dgii_environment
        and status == "No encontrado"
        and document.dgii_status in {"Aceptado", "Aceptado condicional"}
    ):
        return {
            "status": document.dgii_status,
            "message": "DGII no encontró el e-CF en el ambiente consultado; se conserva el estado anterior. "
            "Verifica el ambiente original antes de volver a consultar.",
        }
    if not document.dgii_environment and status != "No encontrado":
        document.db_set("dgii_environment", settings.environment, update_modified=False)
    if sequence_usage is not None:
        document.db_set("sequence_usage_status", sequence_usage, update_modified=False)
    document.db_set("dgii_status", status, update_modified=False)
    _save_dgii_response(document, result)
    return {"status": status, "message": json.dumps(sanitize_dgii_response(result), ensure_ascii=False)}


def generate_ecf_xml_for_document(name):
    """Generate and attach the unsigned XML during Sales Invoice submission when configured."""
    return generate_ecf_xml(name)


def _get_document(name):
    document = frappe.get_doc("ECF Document", name)
    document.check_permission("read")
    return document


def _get_settings(company):
    if not frappe.db.exists("ECF Settings", company):
        frappe.throw(_("Configura ECF Settings para la empresa antes de generar o firmar el e-CF."))
    return frappe.get_doc("ECF Settings", company)


def _source_reference(document):
    source_fields = {
        "Sales Invoice": document.sales_invoice,
        "Purchase Invoice": document.purchase_invoice,
        "ECF Minor Expense": document.minor_expense,
    }
    selected = [(doctype, name) for doctype, name in source_fields.items() if name]
    expected_source = SOURCE_DOCTYPE_BY_ECF_TYPE.get(str(document.ecf_type))
    if len(selected) != 1 or selected[0][0] != expected_source:
        frappe.throw(_("El documento e-CF no tiene un vínculo válido con su documento fuente."))
    return selected[0]


def _expected_buyer_rnc(document):
    if str(document.ecf_type) in {"46", "47"} or document.buyer_foreign_id:
        return None
    return document.buyer_rnc


def _validate_credit_note_xml(document, xml_content):
    if str(document.ecf_type) != "34":
        return
    reference_date = document.modified_ecf_issue_date
    if document.modified_ecf_document:
        reference_date = frappe.db.get_value("ECF Document", document.modified_ecf_document, "issue_date")
    try:
        validate_credit_note_xml_indicator(xml_content, document.issue_date, reference_date)
    except ValueError as error:
        frappe.throw(_(str(error)), frappe.ValidationError)


def _validate_credit_note_total(document):
    reference_encf = document.modified_ecf_encf
    reference_total = document.modified_ecf_total
    if document.modified_ecf_document:
        frappe.db.sql(
            "SELECT name FROM `tabECF Document` WHERE name = %s FOR UPDATE",
            (document.modified_ecf_document,),
        )
        modified = frappe.get_cached_doc("ECF Document", document.modified_ecf_document)
        reference_encf = modified.encf
        reference_total = modified.grand_total
    if not reference_encf or reference_total in (None, ""):
        return

    previous_totals = _previous_credit_note_totals(document, reference_encf)
    try:
        validate_credit_note_total(document.grand_total, reference_total, previous_totals)
    except ValueError as error:
        frappe.throw(_(str(error)), frappe.ValidationError)


def _previous_credit_note_totals(document, reference_encf):
    return [note.grand_total or 0 for note in _related_note_documents(document, reference_encf, {"34"})]


def _invoice_balance_after_notes(document):
    reference_encf = document.modified_ecf_encf
    reference_total = document.modified_ecf_total
    reference_name = document.modified_ecf_document
    if reference_name:
        modified = frappe.get_cached_doc("ECF Document", reference_name)
        reference_encf = modified.encf
        reference_total = modified.grand_total
    elif reference_encf and reference_total in (None, ""):
        modified = frappe.db.get_value(
            "ECF Document",
            {"company": document.company, "encf": reference_encf},
            ["name", "grand_total"],
            as_dict=True,
        )
        if modified:
            reference_name = modified.name
            reference_total = modified.grand_total

    if reference_total in (None, ""):
        return None

    related_notes = _related_note_documents(document, reference_encf, {"33", "34"}, reference_name)
    if document.get("dgii_status") not in {"Rechazado", "Error de transmisión"}:
        related_notes.append({"ecf_type": document.ecf_type, "grand_total": document.grand_total or 0})
    try:
        return calculate_invoice_balance_after_notes(reference_total, related_notes)
    except ValueError as error:
        frappe.throw(_(str(error)), frappe.ValidationError)


def _related_note_documents(document, reference_encf, ecf_types, reference_name=None):
    or_filters = []
    reference_name = reference_name or document.modified_ecf_document
    if reference_name:
        or_filters.append({"modified_ecf_document": reference_name})
    if reference_encf:
        or_filters.append({"modified_ecf_encf": reference_encf})
    if not or_filters:
        return []

    filters = {
        "company": document.company,
        "ecf_type": ["in", sorted(ecf_types)],
        "docstatus": ["!=", 2],
    }
    if document.name:
        filters["name"] = ["!=", document.name]
    previous_notes = frappe.get_all(
        "ECF Document",
        filters=filters,
        or_filters=or_filters,
        fields=["name", "ecf_type", "grand_total", "dgii_status"],
    )
    return [
        note
        for note in previous_notes
        if note.dgii_status not in {"Rechazado", "Error de transmisión"}
    ]


def _invoice_mapping(invoice, document, settings, source_doctype="Sales Invoice"):
    if source_doctype == "Sales Invoice":
        return _sales_invoice_mapping(invoice, document, settings)
    if source_doctype == "Purchase Invoice":
        return _purchase_invoice_mapping(invoice, document, settings)
    if source_doctype == "ECF Minor Expense":
        return _minor_expense_mapping(invoice, document, settings)
    raise ValueError(f"El documento fuente {source_doctype} no está soportado.")


def _issuer_mapping(company_name, settings):
    company = frappe.get_cached_doc("Company", company_name)
    issuer_address = settings.issuer_address or company_address_text(
        company,
        get_default_address,
        lambda address_name: frappe.get_cached_doc("Address", address_name),
    )
    return company, issuer_address


def _tax_rows_mapping(invoice):
    return [
        {
            "source_row_name": row.name,
            "account_head": row.get("account_head"),
            "description": row.get("description"),
            "rate": row.get("rate"),
            "dgii_additional_tax_code": row.get("dgii_additional_tax_code"),
            "tax_amount": row.get("tax_amount"),
            "tax_amount_after_discount_amount": row.get("tax_amount_after_discount_amount"),
            "included_in_print_rate": row.get("included_in_print_rate"),
            "is_tax_withholding_account": row.get("is_tax_withholding_account"),
        }
        for row in (invoice.get("taxes") or [])
    ]


def _item_wise_tax_details_mapping(invoice):
    return [
        {
            "item_row": row.get("item_row"),
            "tax_row": row.get("tax_row"),
            "amount": row.get("amount"),
        }
        for row in (invoice.get("item_wise_tax_details") or [])
    ]


def _sales_invoice_mapping(invoice, document, settings):
    if document.ecf_type == "33" and not invoice.get("is_debit_note"):
        frappe.throw(_("Para generar un e-CF 33, la Sales Invoice debe estar marcada como nota de débito."))
    if document.ecf_type == "34" and not invoice.get("is_return"):
        frappe.throw(_("Para generar un e-CF 34, la Sales Invoice debe ser una nota de crédito/devolución."))
    company, issuer_address = _issuer_mapping(invoice.company, settings)
    customer = frappe.get_cached_doc("Customer", invoice.customer)
    address_name = invoice.customer_address or customer.customer_primary_address
    buyer_address = _address_text(address_name)
    buyer_country = _address_country(address_name)
    items = []
    for row in invoice.items:
        item = frappe.get_cached_doc("Item", row.item_code)
        items.append(
            {
                "item_code": row.item_code,
                "item_name": row.item_name,
                "description": row.description,
                "qty": row.qty,
                "rate": row.rate,
                "amount": row.amount,
                "net_amount": row.net_amount,
                "discount_amount": row.discount_amount,
                "distributed_discount_amount": row.distributed_discount_amount,
                "source_row_name": row.name,
                "dgii_reference_quantity": row.get("dgii_reference_quantity"),
                "dgii_reference_unit": row.get("dgii_reference_unit"),
                "dgii_subquantity": row.get("dgii_subquantity"),
                "dgii_subquantity_unit": row.get("dgii_subquantity_unit"),
                "dgii_alcohol_degrees": row.get("dgii_alcohol_degrees"),
                "dgii_reference_unit_price": row.get("dgii_reference_unit_price"),
                "dgii_tax_indicator": item.dgii_tax_indicator,
                "is_stock_item": item.is_stock_item,
            }
        )
    payment_rows = [
        {"amount": row.amount, "dgii_payment_form": row.get("dgii_payment_form")}
        for row in (invoice.get("payments") or [])
    ]
    reference = {}
    if document.modified_ecf_document:
        modified = frappe.get_cached_doc("ECF Document", document.modified_ecf_document)
        if modified.company != document.company:
            frappe.throw(_("El comprobante modificado debe pertenecer a la misma empresa."))
        if modified.sales_invoice:
            modified_invoice = frappe.get_cached_doc("Sales Invoice", modified.sales_invoice)
            if modified_invoice.customer != invoice.customer:
                frappe.throw(_("La nota y el comprobante modificado deben corresponder al mismo cliente."))
        reference = {
            "encf": modified.encf,
            "date": modified.issue_date,
            "total": abs(Decimal(str(modified.grand_total or 0))),
        }
    elif document.modified_ecf_encf or document.modified_ecf_issue_date:
        reference = {
            "encf": document.modified_ecf_encf,
            "date": document.modified_ecf_issue_date,
            "total": document.modified_ecf_total,
        }
    reference.update(
        {
            "modification_code": document.modification_code,
            "reason": document.modification_reason,
        }
    )
    if str(document.ecf_type) == "34" and reference.get("encf"):
        reference["previous_credit_note_totals"] = _previous_credit_note_totals(
            document, reference["encf"]
        )
    export = {
        "destination_country": document.export_destination_country,
        "shipment_date": document.export_shipment_date,
        "shipment_number": document.export_shipment_number,
        "container_number": document.export_container_number,
        "port_of_loading": document.export_port_of_loading,
        "delivery_terms": document.export_delivery_terms,
        "fob_total": document.export_fob_total,
        "insurance": document.export_insurance,
        "freight": document.export_freight,
        "other_charges": document.export_other_charges,
        "customs_regime": document.export_customs_regime,
        "port_of_exit": document.export_port_of_exit,
        "port_of_discharge": document.export_port_of_discharge,
    }
    is_credit_note = document.ecf_type == "34"
    return {
        "source_doctype": "Sales Invoice",
        "ecf_type": document.ecf_type,
        "encf": document.encf,
        "sequence_expiry_date": document.sequence_expiry_date,
        "posting_date": invoice.posting_date,
        "due_date": invoice.due_date,
        "company": {
            "tax_id": company.tax_id,
            "company_name": company.company_name or company.name,
            "address": issuer_address,
        },
        "buyer": {
            "tax_id": invoice.get("tax_id") or customer.get("tax_id"),
            "foreign_id": document.buyer_foreign_id,
            "name": invoice.customer_name or customer.customer_name,
            "address": buyer_address,
            "country": document.buyer_country or buyer_country,
        },
        "currency": invoice.currency,
        "grand_total": abs(invoice.grand_total) if is_credit_note else invoice.grand_total,
        "total_taxes_and_charges": abs(invoice.total_taxes_and_charges) if is_credit_note else invoice.total_taxes_and_charges,
        "taxes": _tax_rows_mapping(invoice),
        "item_wise_tax_details": _item_wise_tax_details_mapping(invoice),
        "outstanding_amount": abs(invoice.outstanding_amount) if is_credit_note else invoice.outstanding_amount,
        "payments": payment_rows,
        "items": items,
        "reference": reference,
        "export": export,
    }


def _purchase_invoice_mapping(invoice, document, settings):
    company, issuer_address = _issuer_mapping(invoice.company, settings)
    supplier = frappe.get_cached_doc("Supplier", invoice.supplier)
    address_name = supplier.supplier_primary_address
    buyer_address = _address_text(address_name)
    items = []
    for row in invoice.items:
        item = frappe.get_cached_doc("Item", row.item_code)
        items.append(
            {
                "item_code": row.item_code,
                "item_name": row.item_name,
                "description": row.description,
                "qty": row.qty,
                "rate": row.rate,
                "amount": row.amount,
                "net_amount": row.net_amount,
                "discount_amount": row.discount_amount,
                "distributed_discount_amount": row.distributed_discount_amount,
                "source_row_name": row.name,
                "dgii_reference_quantity": row.get("dgii_reference_quantity"),
                "dgii_reference_unit": row.get("dgii_reference_unit"),
                "dgii_subquantity": row.get("dgii_subquantity"),
                "dgii_subquantity_unit": row.get("dgii_subquantity_unit"),
                "dgii_alcohol_degrees": row.get("dgii_alcohol_degrees"),
                "dgii_reference_unit_price": row.get("dgii_reference_unit_price"),
                "dgii_tax_indicator": item.dgii_tax_indicator,
                "is_stock_item": item.is_stock_item,
                "withholding_indicator": row.get("dgii_withholding_indicator"),
                "itbis_withheld": row.get("dgii_itbis_withheld"),
                "isr_withheld": row.get("dgii_isr_withheld"),
            }
        )
    return {
        "source_doctype": "Purchase Invoice",
        "ecf_type": document.ecf_type,
        "encf": document.encf,
        "sequence_expiry_date": document.sequence_expiry_date,
        "posting_date": invoice.posting_date,
        "due_date": invoice.due_date,
        "company": {
            "tax_id": company.tax_id,
            "company_name": company.company_name or company.name,
            "address": issuer_address,
        },
        "buyer": {
            "tax_id": supplier.get("tax_id"),
            "foreign_id": document.buyer_foreign_id,
            "name": invoice.get("supplier_name") or supplier.supplier_name,
            "address": buyer_address,
            "country": document.buyer_country or _address_country(address_name),
        },
        "currency": invoice.currency,
        "grand_total": invoice.grand_total,
        "total_taxes_and_charges": invoice.total_taxes_and_charges,
        "taxes": _tax_rows_mapping(invoice),
        "item_wise_tax_details": _item_wise_tax_details_mapping(invoice),
        "outstanding_amount": invoice.outstanding_amount,
        "items": items,
    }


def _minor_expense_mapping(expense, document, settings):
    company, issuer_address = _issuer_mapping(expense.company, settings)
    items = []
    for row in expense.get("items") or []:
        amount = row.get("amount") or 0
        items.append(
            {
                "item_code": row.get("expense_type"),
                "item_name": row.get("expense_type"),
                "description": row.get("description"),
                "qty": 1,
                "rate": amount,
                "amount": amount,
                "net_amount": amount,
                "dgii_tax_indicator": "4",
                "is_stock_item": False,
            }
        )
    return {
        "source_doctype": "ECF Minor Expense",
        "ecf_type": document.ecf_type,
        "encf": document.encf,
        "sequence_expiry_date": document.sequence_expiry_date,
        "posting_date": expense.posting_date,
        "company": {
            "tax_id": company.tax_id,
            "company_name": company.company_name or company.name,
            "address": issuer_address,
        },
        "buyer": {},
        "currency": expense.currency,
        "grand_total": expense.grand_total,
        "total_taxes_and_charges": 0,
        "taxes": [],
        "outstanding_amount": expense.grand_total,
        "items": items,
    }


def _address_country(address_name):
    if not address_name:
        return ""
    return frappe.get_cached_value("Address", address_name, "country") or ""


def _address_text(address_name):
    if not address_name:
        return ""
    address = frappe.get_cached_doc("Address", address_name)
    parts = [
        address.get("address_line1"),
        address.get("address_line2"),
        address.get("city"),
        address.get("state"),
    ]
    return ", ".join(str(part).strip() for part in parts if part and str(part).strip())


def _save_private_xml(document, fieldname, filename, content):
    file_doc = frappe.get_doc(
        {
            "doctype": "File",
            "file_name": filename,
            "attached_to_doctype": "ECF Document",
            "attached_to_name": document.name,
            "is_private": 1,
            "content": content.decode("utf-8") if isinstance(content, bytes) else content,
        }
    )
    file_doc.insert(ignore_permissions=True)
    document.db_set(fieldname, file_doc.file_url, update_modified=False)
    return file_doc.file_url


def _private_file_content(file_url):
    file_name = frappe.db.get_value("File", {"file_url": file_url}, "name")
    if not file_name:
        frappe.throw(_("No se encontró el archivo adjunto requerido."))
    file_doc = frappe.get_doc("File", file_name)
    if not file_doc.is_private:
        file_doc.is_private = 1
        file_doc.save(ignore_permissions=True)
    return file_doc.get_content()


def _certificate_material(settings):
    if not settings.certificate_file:
        frappe.throw(_("Adjunta el certificado PKCS#12 en ECF Settings."))
    password = settings.get_password("certificate_password")
    if password is None:
        frappe.throw(_("Configura la contraseña del certificado en ECF Settings."))
    p12_content = _private_file_content(settings.certificate_file)
    return p12_content, password


def _configured_certificate(company, required=False):
    if not frappe.db.exists("ECF Settings", company):
        if required:
            frappe.throw(_("Configura el certificado de la empresa en ECF Settings."))
        return None
    settings = frappe.get_doc("ECF Settings", company)
    if not settings.certificate_file:
        if required:
            frappe.throw(_("Adjunta el certificado PKCS#12 en ECF Settings."))
        return None
    p12_content, password = _certificate_material(settings)
    return load_pkcs12_certificate(p12_content, password)


def _issuer_rnc(company):
    value = frappe.db.get_value("Company", company, "tax_id") or ""
    return re.sub(r"\D", "", value)


def _dgii_client(settings, p12_content, password):
    token_environment = settings.dgii_token_environment
    token = settings.get_password("dgii_access_token", raise_exception=False) if token_environment == settings.environment else None

    def save_authentication(response):
        from dgii_encf.dgii_encf.doctype.ecf_settings.ecf_settings import _save_auth_response

        _save_auth_response(settings, response)

    return DGIIClient(
        {
            "seed_url": settings.seed_url,
            "validate_seed_url": settings.validate_seed_url,
            "receive_ecf_url": settings.receive_ecf_url,
            "receive_rfce_url": settings.receive_rfce_url,
            "status_url": settings.status_url,
            "ecf_status_url": settings.ecf_status_url,
            "commercial_approval_url": settings.commercial_approval_url,
        },
        p12_content,
        password,
        timeout=settings.timeout_seconds or 30,
        token=token,
        token_expires_at=settings.dgii_token_expires_at,
        on_authentication=save_authentication,
    )


def _save_dgii_response(document, response):
    safe_response = sanitize_dgii_response(response)
    response_json = json.dumps(safe_response, ensure_ascii=False, sort_keys=True)
    document.db_set("dgii_response_message", response_json, update_modified=False)


def _is_rfce(document):
    return is_rfce_required(
        document.ecf_type,
        document.currency,
        document.grand_total,
    )


def _build_signed_rfce_content(document, signed_ecf_xml, p12_content, password, certificate):
    rfce_content = sign_xml(build_rfce_xml(signed_ecf_xml), p12_content, password)
    _validate_rfce_for_document(rfce_content, signed_ecf_xml, document, certificate)
    return rfce_content


def _validate_rfce_for_document(rfce_content, signed_ecf_xml, document, certificate):
    metadata = validate_rfce_xml(
        rfce_content,
        expected_encf=document.encf,
        expected_total=document.grand_total,
    )
    verify_xml_signature(rfce_content, certificate)
    if metadata["security_code"] != get_security_code(signed_ecf_xml):
        raise ValueError("El código de seguridad del RFCE no coincide con la firma del e-CF.")


def _value_case_insensitive(mapping, key):
    for candidate, value in (mapping or {}).items():
        if str(candidate).casefold() == key.casefold():
            return value
    return None


def _status_from_response(value):
    normalized = str(value or "").strip().casefold()
    if normalized == "aceptado":
        return "Aceptado"
    if normalized in {"aceptado condicional", "aceptado_condicional"}:
        return "Aceptado condicional"
    if normalized == "rechazado":
        return "Rechazado"
    if normalized in {"en proceso", "procesando", "pendiente"}:
        return "En proceso"
    if normalized in {"no encontrado", "no encontrado en dgii"}:
        return "No encontrado"
    return "Enviado"


def _sequence_usage_status(value):
    if isinstance(value, bool):
        return "Consumida" if value else "Disponible"
    if isinstance(value, str):
        normalized = value.strip().casefold()
        if normalized in {"true", "1", "sí", "si"}:
            return "Consumida"
        if normalized in {"false", "0", "no"}:
            return "Disponible"
    return None