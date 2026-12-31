import hashlib
import json
import re
import time
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP
from urllib.parse import urlparse

import frappe
from frappe import _
from frappe.contacts.doctype.address.address import get_default_address
from frappe.model.document import Document
from frappe.utils import get_datetime, getdate, now_datetime
import requests
from lxml import etree

from dgii_encf.dgii_encf.doctype.ecf_document.dgii_client import (
    DGIIAPIError,
    DGIIClient,
    SubmissionUncertainError,
    sanitize_dgii_response,
)
from dgii_encf.dgii_encf.doctype.ecf_document.anecf import (
    anecf_response_outcome,
    build_anecf_xml,
    validate_anecf_xml,
)
from dgii_encf.dgii_encf.doctype.ecf_document.dgii_service_status import query_reception_availability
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
    generate_encf,
    validate_encf,
)
from dgii_encf.dgii_encf.doctype.ecf_document.purchase_credit_note_utils import (
    validate_purchase_credit_note_modification,
    validate_purchase_credit_note_source,
)
from dgii_encf.dgii_encf.doctype.ecf_document.company_address import company_address_text
from dgii_encf.dgii_encf.doctype.ecf_document.ecf_type_labels import (
    get_ecf_type_description,
)
from dgii_encf.dgii_encf.doctype.ecf_document.printing import validate_dgii_environment_snapshot
from dgii_encf.dgii_encf.doctype.ecf_document.technical_contingency_policy import (
    PHYSICAL_RECEIPT_ECF_TYPES,
    contingency_replacement_reference,
    is_contingency_replacement,
    validate_replacement_context,
)
from dgii_encf.dgii_encf.doctype.ecf_document.xml_generation import (
    SOURCE_DOCTYPE_BY_ECF_TYPE,
    build_ecf_xml,
    build_rfce_xml,
    is_ecf_source_doctype_allowed,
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
    MAX_AUTOMATIC_STATUS_CHECKS,
    MAX_AUTOMATIC_SUBMISSION_RETRIES,
    MAX_STATUS_CHECKS_PER_RUN,
    MINOR_EXPENSE_ECF_TYPES,
    PURCHASE_INVOICE_ECF_TYPES,
    build_submission_idempotency_key,
    deferred_submission_deadline_status,
    is_bulk_candidate,
    recovery_deadline_status,
    is_definite_connection_failure,
    is_submission_allowed,
    submission_retry_backoff_minutes,
    validate_deferred_submission,
    validate_submission_payload_hash,
    recovery_retry_is_allowed,
    should_escalate_status_checks,
    should_escalate_submission_retry,
    status_check_backoff_minutes,
)
from dgii_encf.dgii_encf.doctype.ecf_settings.feature_control import (
    ensure_electronic_invoicing_enabled,
    is_electronic_invoicing_enabled,
    lock_electronic_invoicing_enabled,
)


ECF_FISCAL_PAYLOAD_FIELDS = (
    "company",
    "sales_invoice",
    "purchase_invoice",
    "minor_expense",
    "ecf_type",
    "encf",
    "ecf_sequence",
    "sequence_expiry_date",
    "issue_date",
    "buyer_rnc",
    "buyer_name",
    "buyer_foreign_id",
    "buyer_country",
    "modified_ecf_document",
    "modified_ecf_encf",
    "modified_ecf_issue_date",
    "modified_ecf_total",
    "modification_code",
    "modification_reason",
    "export_destination_country",
    "export_shipment_date",
    "export_shipment_number",
    "export_container_number",
    "export_port_of_loading",
    "export_delivery_terms",
    "export_fob_total",
    "export_insurance",
    "export_freight",
    "export_other_charges",
    "export_customs_regime",
    "export_port_of_exit",
    "export_port_of_discharge",
    "currency",
    "grand_total",
    "generated_xml",
    "signed_xml",
    "submission_xml",
    "security_code",
    "dgii_environment",
    "contingency_replacement",
    "contingency_record",
    "contingency_receipt_number",
    "deferred_submission",
    "deferred_submission_deadline_hours",
    "deferred_submission_deadline_at",
    "anecf_signed_xml",
    "anecf_payload_hash",
)
ECF_FISCAL_AMOUNT_FIELDS = frozenset(
    {
        "modified_ecf_total",
        "export_fob_total",
        "export_insurance",
        "export_freight",
        "export_other_charges",
        "grand_total",
    }
)
ECF_FISCAL_BOOLEAN_FIELDS = frozenset({"contingency_replacement", "deferred_submission"})
DGII_MIN_REQUEST_INTERVAL_SECONDS = 1.0


def _document_field_value(document, fieldname):
    getter = getattr(document, "get", None)
    if callable(getter):
        return getter(fieldname)
    return getattr(document, fieldname, None)


def _normalize_fiscal_field_value(fieldname, value):
    if fieldname in ECF_FISCAL_AMOUNT_FIELDS:
        try:
            return Decimal(str(value or 0)).normalize()
        except (ArithmeticError, ValueError):
            return value
    if fieldname in ECF_FISCAL_BOOLEAN_FIELDS:
        return str(value or "").strip().lower() in {"1", "true", "yes", "on"}
    if value in (None, ""):
        return None
    return str(value)


def _ecf_fiscal_payload_is_committed(document):
    if any(
        _document_field_value(document, fieldname)
        for fieldname in (
            "generated_xml",
            "signed_xml",
            "submission_xml",
            "track_id",
            "submission_last_attempt_at",
            "submission_idempotency_key",
            "submission_payload_hash",
            "anecf_signed_xml",
            "anecf_last_attempt_at",
            "anecf_payload_hash",
        )
    ):
        return True

    dgii_status = _document_field_value(document, "dgii_status")
    if dgii_status not in (None, "", "No enviado"):
        return True

    anecf_status = _document_field_value(document, "anecf_status")
    return anecf_status not in (None, "", "No solicitada")


class ECFDocument(Document):
    def validate(self):
        if self.is_new():
            ensure_electronic_invoicing_enabled(self.company)

        previous = None
        if not self.is_new():
            previous = self.get_doc_before_save()
            if previous:
                self._validate_fiscal_payload_immutability(previous)
                if self.dgii_status != previous.dgii_status:
                    self.dgii_status = previous.dgii_status

        try:
            self.encf = validate_encf(self.encf, self.ecf_type)
        except ValueError as error:
            frappe.throw(_(str(error)), frappe.ValidationError)

        type_description = get_ecf_type_description(self.ecf_type)
        if previous and _ecf_fiscal_payload_is_committed(previous):
            self.ecf_type_description = (
                _document_field_value(previous, "ecf_type_description") or type_description
            )
        else:
            self.ecf_type_description = type_description

        source_fields = {
            "Sales Invoice": self.sales_invoice,
            "Purchase Invoice": self.purchase_invoice,
            "ECF Minor Expense": self.minor_expense,
        }
        selected_sources = [(doctype, name) for doctype, name in source_fields.items() if name]
        expected_source = SOURCE_DOCTYPE_BY_ECF_TYPE.get(str(self.ecf_type))
        if (
            len(selected_sources) != 1
            or not is_ecf_source_doctype_allowed(self.ecf_type, selected_sources[0][0])
        ):
            expected_source_label = (
                "Sales Invoice o Purchase Invoice"
                if str(self.ecf_type) == "34"
                else expected_source
            )
            frappe.throw(
                _("El e-CF {0} debe estar asociado a un único documento fuente de tipo {1}.").format(
                    self.ecf_type, expected_source_label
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
            self.modified_ecf_total = _expected_ecf_total(modified)

        if str(self.ecf_type) == "34" and source_doctype == "Purchase Invoice":
            if not self.modified_ecf_document:
                frappe.throw(_("La nota de crédito de compra debe referenciar el e-CF 41 propio original."))
            source_invoice = frappe.get_cached_doc("Purchase Invoice", source.return_against)
            try:
                validate_purchase_credit_note_source(source, source_invoice, modified)
                modification_code, modification_reason = validate_purchase_credit_note_modification(
                    source.get("dgii_generated_modification_code"),
                    source.get("dgii_generated_modification_reason"),
                )
            except ValueError as error:
                frappe.throw(_(str(error)), frappe.ValidationError)
            if (
                str(self.modification_code or "").split(" - ", 1)[0].strip() != modification_code
                or str(self.modification_reason or "").strip() != modification_reason
            ):
                frappe.throw(_("El código y la razón de modificación deben coincidir con la devolución de compra."))

        contingency_replacement = is_contingency_replacement(self.contingency_replacement)
        if (
            str(self.ecf_type) in {"33", "34"}
            and source_doctype == "Sales Invoice"
            and not contingency_replacement
        ):
            self.invoice_balance_after_notes = _invoice_balance_after_notes(self)
        else:
            self.invoice_balance_after_notes = None

        if str(self.ecf_type) == "34" and not contingency_replacement:
            _validate_credit_note_total(self)

        if not self.signed_xml:
            self.xml_validation_status = "Pendiente"
            if previous:
                self._validate_fiscal_payload_immutability(previous)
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
                expected_total=_expected_ecf_total(self),
            )
            expected_certificate = _configured_certificate(self.company, required=False)
            verify_xml_signature(xml_content, expected_certificate)
        except ValueError as error:
            frappe.throw(_(str(error)), frappe.ValidationError)

        _validate_credit_note_xml(self, xml_content)
        self.xml_validation_status = "Firmado y válido (XSD 1.0)"
        if previous:
            self._validate_fiscal_payload_immutability(previous)

    def _validate_fiscal_payload_immutability(self, previous):
        if not _ecf_fiscal_payload_is_committed(previous):
            return

        changed_fields = [
            fieldname
            for fieldname in ECF_FISCAL_PAYLOAD_FIELDS
            if _normalize_fiscal_field_value(
                fieldname, _document_field_value(self, fieldname)
            )
            != _normalize_fiscal_field_value(
                fieldname, _document_field_value(previous, fieldname)
            )
        ]
        if changed_fields:
            frappe.throw(
                _(
                    "Los datos fiscales de un e-CF cuyo XML fue generado, firmado o enviado "
                    "son inmutables: {0}."
                ).format(", ".join(changed_fields)),
                frappe.ValidationError,
            )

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
    _assert_ecf_not_anecf_blocked(document)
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
    _assert_ecf_not_anecf_blocked(document)
    frappe.db.sql("SELECT name FROM `tabECF Document` WHERE name = %s FOR UPDATE", (name,))
    document.reload()
    if not is_submission_allowed(document.dgii_status):
        frappe.throw(_("No se puede firmar un comprobante que ya fue enviado o tiene un resultado incierto."))
    if not document.generated_xml:
        frappe.throw(_("Genera primero el XML del e-CF."))
    if document.signed_xml:
        frappe.throw(_("Este e-CF ya fue firmado. No se volverá a firmar."))
    settings = _get_settings(document.company)
    _assert_production_certificate_authorization(settings)
    p12_content, password = _certificate_material(settings)
    xml_content = update_signature_datetime(_private_file_content(document.generated_xml))
    _assert_deferred_submission_configuration(document, settings, xml_content)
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
            expected_total=_expected_ecf_total(document),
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
    if not document.dgii_environment:
        document.db_set("dgii_environment", settings.environment, update_modified=False)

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
    return _send_ecf_to_dgii(name)


def _send_ecf_to_dgii(name, recovery_retry=False):
    document = _get_document(name)
    document.check_permission("write")
    _update_deferred_submission_deadline_status(document)
    ensure_electronic_invoicing_enabled(document.company)
    _assert_ecf_not_anecf_blocked(document)
    if not document.signed_xml:
        frappe.throw(_("Firma el e-CF antes de enviarlo."))
    if document.dgii_status == "Fallo de red" and not recovery_retry:
        frappe.throw(
            _("El reintento por fallo de red debe pasar por la cola, que verifica disponibilidad y respeta el intervalo."),
            frappe.ValidationError,
        )
    if not is_submission_allowed(document.dgii_status):
        frappe.throw(_("Este comprobante ya se intentó enviar y no puede volver a transmitirse."))

    source_doctype, source_name = _source_reference(document)
    source = frappe.get_doc(source_doctype, source_name)
    if source.docstatus != 1:
        frappe.throw(_("El documento fuente debe estar enviado para transmitir su e-CF."))

    settings = _get_settings(document.company)
    if recovery_retry:
        attempts = int(
            frappe.db.get_value("ECF Document", document.name, "submission_retry_attempts") or 0
        )
        if should_escalate_submission_retry(attempts):
            reason = (
                "Se alcanzó el límite de 10 reintentos automáticos. "
                "Verifica el estado en DGII antes de cualquier acción manual."
            )
            _mark_submission_retry_blocked(document.name, reason)
            return {"status": "Fallo de red", "message": reason}
        deadline = frappe.db.get_value("ECF Settings", settings.name, "dgii_recovery_deadline_at")
        if not recovery_retry_is_allowed(get_datetime(deadline) if deadline else None, now_datetime()):
            reason = "Venció la ventana de recuperación de 72 horas desde la restauración del servicio DGII."
            _mark_submission_retry_blocked(document.name, reason)
            return {"status": "Fallo de red", "message": reason}
    _assert_production_certificate_authorization(settings)
    try:
        validate_dgii_environment_snapshot(document.dgii_environment, settings.environment)
    except ValueError as error:
        frappe.throw(_(str(error)), frappe.ValidationError)
    is_rfce = _is_rfce(document)
    if is_rfce and not settings.receive_rfce_url:
        frappe.throw(_("Configura en Configuración e-CF la URL oficial del servicio de recepción RFCE para este ambiente."))
    submission_url = settings.receive_rfce_url if is_rfce else settings.receive_ecf_url
    if not submission_url:
        frappe.throw(_("Configura la URL de recepción DGII correspondiente en Configuración e-CF."))

    filename = f"{_issuer_rnc(document.company)}{document.encf}.xml"
    if not re.fullmatch(r"\d{9,11}E\d{12}\.xml", filename, re.IGNORECASE):
        frappe.throw(_("El RNC y el e-NCF no permiten formar el nombre de archivo requerido por DGII."))

    try:
        p12_content, password = _certificate_material(settings)
        certificate = load_pkcs12_certificate(p12_content, password)
        client = _dgii_client(settings, p12_content, password)
        signed_ecf_content = _private_file_content(document.signed_xml)
        _assert_deferred_submission_configuration(document, settings, signed_ecf_content)
        validate_ecf_xml(
            signed_ecf_content,
            document.ecf_type,
            document.encf,
            expected_rnc_emisor=frappe.db.get_value("Company", document.company, "tax_id"),
            expected_rnc_comprador=_expected_buyer_rnc(document),
            expected_issue_date=getdate(document.issue_date).strftime("%d-%m-%Y"),
            expected_total=_expected_ecf_total(document),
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
        _record_submission_attempt(document, settings.environment, xml_content)
        frappe.db.commit()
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
        _sync_recovery_checkpoint(document.name, status)
        if status in {"Aceptado", "Aceptado condicional"} and document.sales_invoice:
            from dgii_encf.dgii_encf.doctype.ecf_document.recipient_delivery import enqueue_accepted_ecf_delivery

            enqueue_accepted_ecf_delivery(document.name)
        return {"status": status, "message": "DGII procesó sincrónicamente el RFCE; no se genera un identificador de seguimiento."}

    if not track_id:
        document.db_set("dgii_status", "Envío incierto", update_modified=False)
        _save_dgii_response(document, result)
        return {
            "status": "Envío incierto",
            "message": "DGII no devolvió un identificador de seguimiento. No reenvíes; consulta primero el estado del comprobante.",
        }

    document.db_set("track_id", track_id, update_modified=False)
    document.db_set("dgii_status", "Enviado", update_modified=False)
    frappe.db.set_value("ECF Document", document.name, "next_submission_retry_at", None, update_modified=False)
    _save_dgii_response(document, result)
    return {"status": "Enviado", "track_id": track_id, "message": "DGII recibió el archivo; consulta el identificador de seguimiento para conocer su estado final."}


@frappe.whitelist()
def cancel_unsent_ecf(name):
    document = _get_document(name)
    document.check_permission("write")
    settings = _get_settings(document.company)
    _assert_production_certificate_authorization(settings)
    if not settings.cancel_ecf_url:
        frappe.throw(_("Configura el servicio oficial ANECF para este ambiente."), frappe.ValidationError)
    environment = document.dgii_environment or settings.environment
    try:
        validate_dgii_environment_snapshot(environment, settings.environment)
    except ValueError as error:
        frappe.throw(_(str(error)), frappe.ValidationError)

    frappe.db.sql("SELECT name FROM `tabECF Document` WHERE name = %s FOR UPDATE", (document.name,))
    current = frappe.db.get_value(
        "ECF Document",
        document.name,
        ["dgii_status", "track_id", "anecf_status", "buyer_delivery_status"],
        as_dict=True,
    )
    if current.dgii_status not in {"No enviado", "Fallo de red"} or current.track_id:
        frappe.db.rollback()
        frappe.throw(_("Solo se puede anular un e-CF que no haya sido recibido por DGII."), frappe.ValidationError)
    if current.dgii_status == "Fallo de red" and not document.signed_xml:
        frappe.db.rollback()
        frappe.throw(_("El fallo de red no tiene un XML firmado para asociar a la secuencia."), frappe.ValidationError)
    if current.buyer_delivery_status not in {None, "", "No evaluado"}:
        frappe.db.rollback()
        frappe.throw(_("El documento tiene un estado de entrega al comprador; no se puede anular con ANECF."))
    if current.anecf_status not in {None, "", "No solicitada", "Error local", "Error de autenticación", "Rechazada"}:
        frappe.db.rollback()
        frappe.throw(
            _("La solicitud ANECF ya está en curso o tiene un resultado que requiere verificación manual."),
            frappe.ValidationError,
        )
    frappe.db.set_value(
        "ECF Document", document.name, {"anecf_status": "Anulando", "anecf_last_attempt_at": now_datetime()},
        update_modified=False,
    )
    frappe.db.commit()

    result = _submit_anecf_request(
        document,
        settings,
        _issuer_rnc(document.company),
        document.ecf_type,
        document.encf,
        document.encf,
    )
    if result["status"] == "Anulación confirmada":
        frappe.db.set_value("ECF Document", document.name, "next_submission_retry_at", None, update_modified=False)
    return result


@frappe.whitelist()
def cancel_unused_ecf_sequence(name):
    sequence = frappe.get_doc("ECF Sequence", name)
    sequence.check_permission("write")
    settings = _get_settings(sequence.company)
    _assert_production_certificate_authorization(settings)
    if not settings.cancel_ecf_url:
        frappe.throw(_("Configura el servicio oficial ANECF para este ambiente."), frappe.ValidationError)

    frappe.db.sql("SELECT name FROM `tabECF Sequence` WHERE name = %s FOR UPDATE", (sequence.name,))
    current = frappe.db.get_value(
        "ECF Sequence",
        sequence.name,
        ["company", "ecf_type", "next_number", "last_number", "disabled", "anecf_status"],
        as_dict=True,
    )
    if current.anecf_status not in {None, "", "No solicitada", "Error local", "Error de autenticación", "Rechazada"}:
        frappe.db.rollback()
        frappe.throw(_("La solicitud ANECF está en curso o requiere verificación manual."), frappe.ValidationError)
    if not current.next_number or int(current.next_number) > int(current.last_number):
        frappe.db.rollback()
        frappe.throw(_("La secuencia no tiene un rango de e-NCF sin reservar para anular."), frappe.ValidationError)

    start_number = current.next_number
    end_number = current.last_number
    start_encf = generate_encf(current.ecf_type, start_number)
    end_encf = generate_encf(current.ecf_type, end_number)
    frappe.db.set_value(
        "ECF Sequence",
        sequence.name,
        {
            "disabled": 1,
            "anecf_status": "Anulando",
            "anecf_cancelled_from": start_encf,
            "anecf_cancelled_through": end_encf,
            "anecf_last_attempt_at": now_datetime(),
        },
        update_modified=False,
    )
    frappe.db.commit()

    result = _submit_anecf_request(
        sequence,
        settings,
        _issuer_rnc(sequence.company),
        sequence.ecf_type,
        start_encf,
        end_encf,
    )
    if result["status"] == "Anulación confirmada":
        frappe.db.set_value("ECF Sequence", sequence.name, "next_number", None, update_modified=False)
    return result


def _submit_anecf_request(record, settings, issuer_rnc, ecf_type, start_encf, end_encf):
    request_started = False
    try:
        p12_content, password = _certificate_material(settings)
        certificate = load_pkcs12_certificate(p12_content, password)
        client = _dgii_client(settings, p12_content, password)
        if record.anecf_signed_xml:
            anecf_content = _private_file_content(record.anecf_signed_xml)
            _validate_anecf_request(anecf_content, issuer_rnc, ecf_type, start_encf, end_encf)
            verify_xml_signature(anecf_content)
            payload_hash = hashlib.sha256(anecf_content).hexdigest()
            if record.anecf_payload_hash and record.anecf_payload_hash != payload_hash:
                raise ValueError("El ANECF firmado cambió; no se puede volver a enviar otro payload para esta secuencia.")
            if not record.anecf_payload_hash:
                record.db_set("anecf_payload_hash", payload_hash, update_modified=False)
        else:
            unsigned_anecf = build_anecf_xml(
                issuer_rnc,
                ecf_type,
                start_encf,
                now_datetime(),
                end_encf=end_encf,
            )
            anecf_content = sign_xml(unsigned_anecf, p12_content, password)
            _validate_anecf_request(anecf_content, issuer_rnc, ecf_type, start_encf, end_encf)
            verify_xml_signature(anecf_content, certificate)
            payload_hash = hashlib.sha256(anecf_content).hexdigest()
            issuer_digits = re.sub(r"\D", "", str(issuer_rnc))
            filename = f"{issuer_digits}{start_encf}-{end_encf}-ANECF.xml"
            file_url = _save_private_xml(record, "anecf_signed_xml", filename, anecf_content)
            record.db_set("anecf_signed_xml", file_url, update_modified=False)
            record.db_set("anecf_payload_hash", payload_hash, update_modified=False)
            frappe.db.commit()
        try:
            token = client.ensure_authenticated()
        except (DGIIAPIError, requests.exceptions.RequestException, ValueError) as error:
            _record_anecf_state(record, "Error de autenticación", {"error": str(error)})
            return {"status": "Error de autenticación", "message": str(error)}

        record.db_set("anecf_status", "Anulando", update_modified=False)
        record.db_set("anecf_last_attempt_at", now_datetime(), update_modified=False)
        frappe.db.commit()
        issuer_digits = re.sub(r"\D", "", str(issuer_rnc))
        filename = f"{issuer_digits}{start_encf}-{end_encf}-ANECF.xml"
        request_started = True
        response = client.submit_anecf(settings.cancel_ecf_url, anecf_content, filename, token=token)
        status = anecf_response_outcome(response)
    except DGIIAPIError as error:
        response = error.response_data or {"error": str(error)}
        status = anecf_response_outcome(response)
    except (requests.exceptions.RequestException, SubmissionUncertainError, ValueError) as error:
        response = {"error": str(error)}
        status = "Resultado incierto" if request_started else "Error local"

    _record_anecf_state(record, status, response)
    if status == "Anulación confirmada":
        record.db_set("anecf_last_attempt_at", now_datetime(), update_modified=False)
    return {"status": status, "response": sanitize_dgii_response(response)}


def _validate_anecf_request(xml_content, issuer_rnc, ecf_type, start_encf, end_encf):
    root = validate_anecf_xml(xml_content)
    header = root.find("Encabezado")
    cancellation = root.find("./DetalleAnulacion/Anulacion")
    if (
        header.findtext("RncEmisor") != re.sub(r"\D", "", str(issuer_rnc or ""))
        or cancellation.findtext("TipoeCF") != str(ecf_type)
        or cancellation.findtext("./TablaRangoSecuenciasAnuladaseNCF/Secuencias/SecuenciaeNCFDesde")
        != start_encf
        or cancellation.findtext("./TablaRangoSecuenciasAnuladaseNCF/Secuencias/SecuenciaeNCFHasta")
        != end_encf
    ):
        raise ValueError("El ANECF firmado no corresponde con la empresa, tipo o rango solicitado.")
    return root


@frappe.whitelist()
def validate_sign_and_send_ecf(name):
    """Generate if needed, validate/sign, persist, then submit once to configured DGII endpoint."""
    document = _get_document(name)
    document.check_permission("write")
    ensure_electronic_invoicing_enabled(document.company)
    _assert_ecf_not_anecf_blocked(document)
    if document.dgii_status == "Fallo de red":
        frappe.throw(
            _("El reintento por fallo de red se procesa mediante la cola de recuperación DGII."),
            frappe.ValidationError,
        )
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
        if document.anecf_status not in {None, "", "No solicitada"}:
            return {"status": document.anecf_status, "message": "El proceso automático se detuvo por el estado ANECF."}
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


def process_purchase_invoice_ecf_submission(name):
    """Send and immediately check a submitted outbound purchase e-CF in the background."""
    original_user = frappe.session.user
    frappe.set_user("Administrator")
    try:
        document = frappe.get_doc("ECF Document", name)
        if not is_electronic_invoicing_enabled(document.company):
            return {"status": "Pausado", "message": "La facturación electrónica está pausada para esta empresa."}
        if not document.purchase_invoice or str(document.ecf_type) not in PURCHASE_INVOICE_ECF_TYPES:
            frappe.throw(
                _("El proceso automático solo admite e-CF 34/41/47 generados desde una factura de compra."),
                frappe.ValidationError,
            )
        if document.anecf_status not in {None, "", "No solicitada"}:
            return {"status": document.anecf_status, "message": "El proceso automático se detuvo por el estado ANECF."}
        if not is_submission_allowed(document.dgii_status):
            return {"status": document.dgii_status, "message": "El comprobante no está habilitado para envío."}

        source = frappe.get_doc("Purchase Invoice", document.purchase_invoice)
        if source.docstatus != 1:
            frappe.throw(
                _("La factura de compra fuente debe estar enviada antes de transmitir su e-CF."),
                frappe.ValidationError,
            )
        if (
            str(source.dgii_generate_ecf_type or "") != str(document.ecf_type)
            or source.dgii_generated_encf != document.encf
        ):
            frappe.throw(
                _("El tipo y e-NCF de la factura fuente no coinciden con el e-CF que se va a transmitir."),
                frappe.ValidationError,
            )

        result = validate_sign_and_send_ecf(name)
        return poll_dgii_status_until_terminal(
            result,
            query_status=lambda: query_dgii_status(name),
            wait=time.sleep,
        )
    finally:
        frappe.set_user(original_user)


def process_minor_expense_ecf_submission(name):
    """Send and immediately check a submitted minor expense e-CF 43 in the background."""
    original_user = frappe.session.user
    frappe.set_user("Administrator")
    try:
        document = frappe.get_doc("ECF Document", name)
        if not is_electronic_invoicing_enabled(document.company):
            return {"status": "Pausado", "message": "La facturación electrónica está pausada para esta empresa."}
        if not document.minor_expense or str(document.ecf_type) not in MINOR_EXPENSE_ECF_TYPES:
            frappe.throw(
                _("El proceso automático solo admite e-CF 43 generados desde un gasto menor."),
                frappe.ValidationError,
            )
        if document.anecf_status not in {None, "", "No solicitada"}:
            return {"status": document.anecf_status, "message": "El proceso automático se detuvo por el estado ANECF."}
        if not is_submission_allowed(document.dgii_status):
            return {"status": document.dgii_status, "message": "El comprobante no está habilitado para envío."}

        source = frappe.get_doc("ECF Minor Expense", document.minor_expense)
        if source.docstatus != 1:
            frappe.throw(
                _("El gasto menor fuente debe estar enviado antes de transmitir su e-CF."),
                frappe.ValidationError,
            )
        if (
            str(source.dgii_ecf_type or "") != str(document.ecf_type)
            or source.dgii_encf != document.encf
        ):
            frappe.throw(
                _("El tipo y e-NCF del gasto menor fuente no coinciden con el e-CF que se va a transmitir."),
                frappe.ValidationError,
            )

        result = validate_sign_and_send_ecf(name)
        return poll_dgii_status_until_terminal(
            result,
            query_status=lambda: query_dgii_status(name),
            wait=time.sleep,
        )
    finally:
        frappe.set_user(original_user)


def poll_pending_sales_invoice_ecf_statuses():
    """Keep checking submitted e-CFs until DGII returns a terminal result."""
    original_user = frappe.session.user
    frappe.set_user("Administrator")
    try:
        now = now_datetime()
        pending_documents = frappe.get_all(
            "ECF Document",
            filters={
                "track_id": ["is", "set"],
                "dgii_environment": ["is", "set"],
                "dgii_status": ["in", ["Envío incierto", "Enviado", "En proceso", "No encontrado"]],
                "status_check_escalated_at": ["is", "not set"],
            },
            fields=[
                "name",
                "company",
                "status_check_attempts",
                "next_status_check_at",
                "status_check_escalated_at",
            ],
            order_by="next_status_check_at asc, modified asc",
            limit_page_length=500,
        )
        rfce_documents = frappe.get_all(
            "ECF Document",
            filters={
                "track_id": ["is", "not set"],
                "signed_xml": ["is", "set"],
                "dgii_environment": ["is", "set"],
                "dgii_status": ["in", ["Envío incierto", "Enviado", "En proceso", "No encontrado"]],
                "status_check_escalated_at": ["is", "not set"],
            },
            fields=[
                "name",
                "company",
                "status_check_attempts",
                "next_status_check_at",
                "status_check_escalated_at",
            ],
            order_by="next_status_check_at asc, modified asc",
            limit_page_length=500,
        )
        pending_documents.extend(rfce_documents)
        return process_pending_status_checks(
            _due_status_check_names(pending_documents, now),
            query_status=query_dgii_status,
            commit=frappe.db.commit,
            rollback=frappe.db.rollback,
            log_error=lambda name, error: frappe.log_error(
                title="Error consultando estado e-CF",
                message=f"Documento {name}: {error}",
            ),
            on_failure=lambda name, error: _record_status_check_schedule(name),
        )
    finally:
        frappe.set_user(original_user)


def update_deferred_submission_deadlines():
    """Flag unsent deferred e-CFs whose authorized submission window has elapsed."""
    now = now_datetime()
    overdue = frappe.get_all(
        "ECF Document",
        filters={
            "deferred_submission": 1,
            "deferred_submission_deadline_status": "Dentro del plazo",
            "deferred_submission_deadline_at": ["<", now],
            "dgii_status": ["in", ["No enviado", "Fallo de red"]],
        },
        fields=["name"],
    )
    for row in overdue:
        frappe.db.set_value(
            "ECF Document",
            row.name,
            "deferred_submission_deadline_status",
            "Plazo excedido",
            update_modified=False,
        )
    return len(overdue)


def _update_deferred_submission_deadline_status(document):
    if not document.deferred_submission or not document.deferred_submission_deadline_at:
        return
    status = deferred_submission_deadline_status(
        get_datetime(document.deferred_submission_deadline_at),
        now_datetime(),
    )
    if status != document.deferred_submission_deadline_status:
        frappe.db.set_value(
            "ECF Document",
            document.name,
            "deferred_submission_deadline_status",
            status,
            update_modified=False,
        )


def process_pending_ecf_submission_retries(name=None):
    """Retry one oldest confirmed pre-transmission failure after DGII reports reception available."""
    original_user = frappe.session.user
    frappe.set_user("Administrator")
    try:
        now = now_datetime()
        candidates = frappe.get_all(
            "ECF Document",
            filters={
                "dgii_status": "Fallo de red",
                "signed_xml": ["is", "set"],
                "next_submission_retry_at": ["<=", now],
                "submission_retry_blocked_at": ["is", "not set"],
                **({"name": name} if name else {}),
            },
            fields=["name", "company", "anecf_status", "submission_retry_attempts"],
            order_by="creation asc, name asc",
            limit_page_length=100,
        )
        if not candidates:
            return {"status": "Sin reintentos pendientes", "sent": False}

        deferred_environments = set()
        for candidate in candidates:
            if candidate.anecf_status not in {None, "", "No solicitada"}:
                continue
            if not is_electronic_invoicing_enabled(candidate.company):
                continue
            if should_escalate_submission_retry(candidate.submission_retry_attempts):
                _mark_submission_retry_blocked(
                    candidate.name,
                    "Se alcanzó el límite de 10 reintentos automáticos. Requiere revisión manual.",
                )
                continue

            settings = None
            try:
                document = frappe.get_doc("ECF Document", candidate.name)
                settings = _get_settings(document.company)
                validate_dgii_environment_snapshot(document.dgii_environment, settings.environment)
                if _pending_submission_recovery_checkpoint(document.company, settings.environment):
                    continue
                if settings.environment in deferred_environments:
                    _defer_submission_retry(candidate.name, minutes=5)
                    continue
                api_key = settings.get_password("dgii_status_api_key")
                if not api_key:
                    _record_dgii_service_check(
                        settings,
                        error=ValueError("No está configurada la API Key de estatus DGII."),
                    )
                    _defer_submission_retry(candidate.name, minutes=15)
                    continue
                available = query_reception_availability(
                    api_key,
                    settings.environment,
                    rfce=_is_rfce(document),
                    rate_limiter=_apply_dgii_rate_limit,
                )
            except Exception as error:
                if settings:
                    _record_dgii_service_check(settings, error=error)
                _defer_submission_retry(candidate.name, minutes=15)
                frappe.log_error(
                    title="No se pudo consultar la disponibilidad DGII",
                    message=f"Documento {candidate.name}: {error}",
                )
                return {"status": "Error de consulta", "sent": False}

            if available is None:
                error = ValueError("El API de estatus no informó disponibilidad del servicio de recepción para este ambiente.")
                _record_dgii_service_check(settings, error=error)
                _defer_submission_retry(candidate.name, minutes=15)
                return {"status": "Error de consulta", "sent": False}

            _record_dgii_service_check(settings, available=available)
            if not available:
                deferred_environments.add(settings.environment)
                _defer_submission_retry(candidate.name, minutes=5)
                continue

            recovery_deadline = frappe.db.get_value(
                "ECF Settings", settings.name, "dgii_recovery_deadline_at"
            )
            current_time = now_datetime()
            recovery_deadline = get_datetime(recovery_deadline) if recovery_deadline else None
            recovery_status = recovery_deadline_status(recovery_deadline, current_time)
            frappe.db.set_value(
                "ECF Settings", settings.name, "dgii_recovery_status", recovery_status, update_modified=False
            )
            if not recovery_retry_is_allowed(recovery_deadline, current_time):
                _mark_submission_retry_blocked(
                    candidate.name,
                    "Venció la ventana de recuperación de 72 horas desde la restauración del servicio DGII.",
                    current_time,
                )
                continue

            frappe.db.set_value(
                "ECF Document",
                candidate.name,
                "submission_recovery_checkpoint",
                1,
                update_modified=False,
            )
            frappe.db.commit()
            try:
                result = _send_ecf_to_dgii(candidate.name, recovery_retry=True)
                refreshed = frappe.get_doc("ECF Document", candidate.name)
                if result.get("status") in {"Envío incierto", "Enviado", "En proceso", "No encontrado"} and (
                    refreshed.track_id or refreshed.signed_xml
                ):
                    result = poll_dgii_status_until_terminal(
                        result,
                        query_status=lambda: query_dgii_status(candidate.name),
                        wait=time.sleep,
                    )
                _sync_recovery_checkpoint(candidate.name, result.get("status"))
                frappe.db.commit()
                return {**result, "sent": result.get("status") != "Fallo de red"}
            except Exception as error:
                frappe.db.rollback()
                current_status = frappe.db.get_value("ECF Document", candidate.name, "dgii_status")
                if current_status not in _RECOVERY_CHECKPOINT_PENDING_STATUSES:
                    frappe.db.set_value(
                        "ECF Document",
                        candidate.name,
                        "submission_recovery_checkpoint",
                        0,
                        update_modified=False,
                    )
                frappe.log_error(
                    title="Error reintentando envío e-CF",
                    message=f"Documento {candidate.name}: {error}",
                )
                return {"status": current_status or "Error", "sent": False}

        return {"status": "No hay documentos habilitados para reintento", "sent": False}
    finally:
        frappe.set_user(original_user)


_RECOVERY_CHECKPOINT_PENDING_STATUSES = {
    "Envío en curso",
    "Envío incierto",
    "Enviado",
    "En proceso",
    "No encontrado",
}


def _pending_submission_recovery_checkpoint(company, environment):
    return frappe.db.get_value(
        "ECF Document",
        {
            "company": company,
            "dgii_environment": environment,
            "submission_recovery_checkpoint": 1,
            "dgii_status": ["in", sorted(_RECOVERY_CHECKPOINT_PENDING_STATUSES)],
        },
        "name",
    )


def _record_submission_attempt(document, environment, xml_content):
    issuer_rnc = re.sub(r"\D", "", str(_issuer_rnc(document.company) or ""))
    idempotency_key = document.submission_idempotency_key or build_submission_idempotency_key(
        environment,
        issuer_rnc,
        document.encf,
    )
    payload_hash = validate_submission_payload_hash(document.submission_payload_hash, xml_content)
    frappe.db.set_value(
        "ECF Document",
        document.name,
        {
            "submission_idempotency_key": idempotency_key,
            "submission_payload_hash": payload_hash,
            "submission_last_attempt_at": now_datetime(),
        },
        update_modified=False,
    )
    document.submission_idempotency_key = idempotency_key
    document.submission_payload_hash = payload_hash


def _record_dgii_service_check(settings, available=None, error=None):
    now = now_datetime()
    values = {"dgii_service_status_checked_at": now}
    if error is not None:
        values["dgii_service_status"] = "Error de consulta"
    elif available:
        values["dgii_service_status"] = "Disponible"
        if settings.dgii_service_unavailable_since or not settings.dgii_recovery_deadline_at:
            values.update(
                {
                    "dgii_service_unavailable_since": None,
                    "dgii_recovery_started_at": now,
                    "dgii_recovery_deadline_at": now + timedelta(hours=72),
                    "dgii_recovery_status": "Dentro del plazo",
                }
            )
        else:
            deadline = get_datetime(settings.dgii_recovery_deadline_at)
            values["dgii_recovery_status"] = recovery_deadline_status(deadline, now)
    else:
        values["dgii_service_status"] = "No disponible"
        if not settings.dgii_service_unavailable_since:
            values["dgii_service_unavailable_since"] = now
        values["dgii_recovery_started_at"] = None
        values["dgii_recovery_deadline_at"] = None
        values["dgii_recovery_status"] = "Sin ventana de recuperación"
    frappe.db.set_value("ECF Settings", settings.name, values, update_modified=False)


def _defer_submission_retry(name, minutes):
    frappe.db.set_value(
        "ECF Document",
        name,
        "next_submission_retry_at",
        now_datetime() + timedelta(minutes=minutes),
        update_modified=False,
    )


def _sync_recovery_checkpoint(name, status):
    if status not in _RECOVERY_CHECKPOINT_PENDING_STATUSES:
        frappe.db.set_value(
            "ECF Document",
            name,
            "submission_recovery_checkpoint",
            0,
            update_modified=False,
        )


def _record_status_check_schedule(name, result=None):
    current_status = (result or {}).get("status") or frappe.db.get_value(
        "ECF Document", name, "dgii_status"
    )
    if current_status not in {"Envío incierto", "Enviado", "En proceso", "No encontrado"}:
        frappe.db.set_value(
            "ECF Document",
            name,
            {
                "status_check_attempts": 0,
                "status_check_same_state_count": 0,
                "status_check_last_state": None,
                "next_status_check_at": None,
                "status_check_escalated_at": None,
                "status_check_escalation_reason": None,
            },
            update_modified=False,
        )
        return

    previous = frappe.db.get_value(
        "ECF Document",
        name,
        [
            "status_check_attempts",
            "status_check_last_state",
            "status_check_same_state_count",
            "status_check_escalated_at",
        ],
        as_dict=True,
    ) or {}
    if previous.get("status_check_escalated_at"):
        return
    attempts = int(previous.get("status_check_attempts") or 0) + 1
    repeated_state_count = (
        int(previous.get("status_check_same_state_count") or 0) + 1
        if previous.get("status_check_last_state") == current_status
        else 0
    )
    now = now_datetime()
    if should_escalate_status_checks(attempts):
        escalation_reason = (
            "Se alcanzó el límite de 24 consultas automáticas sin un estado DGII terminal. "
            "Verifica el comprobante en DGII y consulta manualmente antes de cualquier reenvío."
        )
        frappe.db.set_value(
            "ECF Document",
            name,
            {
                "status_check_attempts": attempts,
                "status_check_same_state_count": repeated_state_count,
                "status_check_last_state": current_status,
                "next_status_check_at": None,
                "status_check_escalated_at": now,
                "status_check_escalation_reason": escalation_reason,
            },
            update_modified=False,
        )
        _log_ecf_escalation(
            "Consulta de estado e-CF requiere revisión manual",
            name,
            escalation_reason,
        )
        return
    next_check = now + timedelta(
        minutes=status_check_backoff_minutes(attempts, repeated_state_count)
    )
    frappe.db.set_value(
        "ECF Document",
        name,
        {
            "status_check_attempts": attempts,
            "status_check_same_state_count": repeated_state_count,
            "status_check_last_state": current_status,
            "next_status_check_at": next_check,
        },
        update_modified=False,
    )


def _due_status_check_names(documents, now):
    due = []
    for document in documents:
        if not is_electronic_invoicing_enabled(document.company):
            continue
        if document.status_check_escalated_at:
            continue
        if document.next_status_check_at and get_datetime(document.next_status_check_at) > now:
            continue
        due.append(document)
    due.sort(
        key=lambda document: (
            get_datetime(document.next_status_check_at)
            if document.next_status_check_at
            else now,
            document.name,
        )
    )
    return [document.name for document in due[:MAX_STATUS_CHECKS_PER_RUN]]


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

    source_doctype, source_name = _source_reference(document)
    source_tables = {
        "Sales Invoice": "tabSales Invoice",
        "Purchase Invoice": "tabPurchase Invoice",
        "ECF Minor Expense": "tabECF Minor Expense",
    }
    source_table = source_tables.get(source_doctype)
    if not source_table:
        frappe.throw(_("El documento e-CF no tiene una fuente válida para transmitir."), frappe.ValidationError)

    source = frappe.db.sql(
        f"SELECT name, docstatus FROM `{source_table}` WHERE name = %s FOR UPDATE",
        (source_name,),
        as_dict=True,
    )
    if not source or int(source[0].docstatus or 0) != 1:
        frappe.db.rollback()
        frappe.throw(
            _("El documento fuente debe estar enviado para transmitir su e-CF."),
            frappe.ValidationError,
        )

    frappe.db.sql("SELECT name FROM `tabECF Document` WHERE name = %s FOR UPDATE", (document.name,))
    current = frappe.db.get_value("ECF Document", document.name, ["dgii_status", "anecf_status"], as_dict=True)
    if not current:
        frappe.db.rollback()
        frappe.throw(_("El e-CF ya no existe y no se puede transmitir."), frappe.ValidationError)
    current_status = current.dgii_status
    if current.anecf_status not in {None, "", "No solicitada", "Error local", "Error de autenticación"}:
        frappe.db.rollback()
        frappe.throw(_("Hay una solicitud ANECF pendiente o incierta; no se puede enviar este e-CF."))
    if not is_submission_allowed(current_status):
        frappe.db.rollback()
        frappe.throw(_("Este comprobante ya se intentó enviar y no puede volver a transmitirse."))
    frappe.db.set_value("ECF Document", document.name, "dgii_status", "Envío en curso", update_modified=False)
    frappe.db.commit()
    document.dgii_status = "Envío en curso"


def _record_submission_outcome(document, status, error, message):
    document.db_set("dgii_status", status, update_modified=False)
    values = {
        "next_submission_retry_at": None,
        "submission_retry_blocked_at": None,
        "submission_retry_blocked_reason": None,
    }
    if status == "Fallo de red":
        attempts = int(frappe.db.get_value("ECF Document", document.name, "submission_retry_attempts") or 0) + 1
        values["submission_retry_attempts"] = attempts
        values["submission_recovery_checkpoint"] = 0
        if should_escalate_submission_retry(attempts):
            values["submission_retry_blocked_at"] = now_datetime()
            values["submission_retry_blocked_reason"] = (
                "Se alcanzó el límite de 10 reintentos automáticos tras fallos confirmados antes de transmitir. "
                "Revisa el estado en DGII antes de cualquier acción manual."
            )
            message = values["submission_retry_blocked_reason"]
            if attempts == MAX_AUTOMATIC_SUBMISSION_RETRIES:
                _log_ecf_escalation(
                    "Reintento e-CF requiere revisión manual",
                    document.name,
                    message,
                )
        else:
            values["next_submission_retry_at"] = now_datetime() + timedelta(
                minutes=submission_retry_backoff_minutes(attempts)
            )
    elif status not in _RECOVERY_CHECKPOINT_PENDING_STATUSES:
        values["submission_recovery_checkpoint"] = 0
    frappe.db.set_value("ECF Document", document.name, values, update_modified=False)
    response = getattr(error, "response_data", None) or {"error": str(error)}
    _save_dgii_response(document, response)
    return {"status": status, "message": message}


def _mark_submission_retry_blocked(name, reason, blocked_at=None):
    already_blocked = frappe.db.get_value(
        "ECF Document", name, "submission_retry_blocked_at"
    )
    frappe.db.set_value(
        "ECF Document",
        name,
        {
            "next_submission_retry_at": None,
            "submission_retry_blocked_at": blocked_at or now_datetime(),
            "submission_retry_blocked_reason": str(reason)[:2000],
        },
        update_modified=False,
    )
    frappe.db.commit()
    if not already_blocked:
        _log_ecf_escalation("Reintento e-CF requiere revisión manual", name, reason)


def _log_ecf_escalation(title, document_name, reason):
    log_error = getattr(frappe, "log_error", None)
    if callable(log_error):
        log_error(
            title=title,
            message=f"ECF Document {document_name}: {str(reason or '')[:2000]}",
        )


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
        elif document.signed_xml:
            signed_ecf_content = _private_file_content(document.signed_xml)
            security_code = document.security_code or get_security_code(signed_ecf_content)
            if not document.security_code:
                document.db_set("security_code", security_code, update_modified=False)
            result = client.query_ecf_status(
                _issuer_rnc(document.company),
                document.encf,
                re.sub(r"\D", "", str(_expected_buyer_rnc(document) or "")),
                security_code,
            )
        else:
            frappe.throw(_("El documento no tiene identificador de seguimiento ni XML firmado para consultar por e-NCF."))
    except DGIIAPIError as error:
        _save_dgii_response(document, error.response_data or {"error": str(error)})
        _record_status_check_schedule(name, {"status": document.dgii_status})
        return {"status": document.dgii_status, "message": str(error)}
    except (ValueError, requests.exceptions.RequestException) as error:
        _record_status_check_schedule(name, {"status": document.dgii_status})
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
    track_id = _value_case_insensitive(result, "trackId")
    if track_id and not document.track_id:
        document.db_set("track_id", track_id, update_modified=False)
    document.db_set("dgii_status", status, update_modified=False)
    _save_dgii_response(document, result)
    _sync_recovery_checkpoint(document.name, status)
    _record_status_check_schedule(name, {"status": status})
    if status in {"Aceptado", "Aceptado condicional"} and document.sales_invoice:
        from dgii_encf.dgii_encf.doctype.ecf_document.recipient_delivery import enqueue_accepted_ecf_delivery

        enqueue_accepted_ecf_delivery(document.name)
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
        frappe.throw(_("Configura la ficha Configuración e-CF de la empresa antes de generar o firmar el e-CF."))
    return frappe.get_doc("ECF Settings", company)


def _source_reference(document):
    source_fields = {
        "Sales Invoice": document.sales_invoice,
        "Purchase Invoice": document.purchase_invoice,
        "ECF Minor Expense": document.minor_expense,
    }
    selected = [(doctype, name) for doctype, name in source_fields.items() if name]
    if len(selected) != 1 or not is_ecf_source_doctype_allowed(
        document.ecf_type, selected[0][0]
    ):
        frappe.throw(_("El documento e-CF no tiene un vínculo válido con su documento fuente."))
    return selected[0]


def _expected_ecf_total(document):
    currency = str(document.get("currency") or "DOP").upper()
    if currency == "DOP":
        return document.grand_total

    source_doctype, source_name = _source_reference(document)
    source = frappe.get_cached_doc(source_doctype, source_name)
    company_currency = frappe.db.get_value("Company", document.company, "default_currency") or "DOP"
    if company_currency != "DOP":
        raise ValueError("El total del e-CF solo se convierte a DOP cuando la moneda base de la empresa es DOP.")
    total = source.get("base_grand_total")
    if source_doctype == "Purchase Invoice" and str(document.ecf_type) in {"41", "47"}:
        from dgii_encf.dgii_encf.doctype.ecf_sequence.tax_integration import (
            purchase_ecf_gross_totals,
        )

        totals = purchase_ecf_gross_totals(
            source.get("grand_total"),
            total,
            source.get("taxes") or [],
            source.get("conversion_rate") or 1,
        )
        total = totals["base_grand_total"]
    elif total in (None, ""):
        conversion_rate = source.get("conversion_rate")
        if conversion_rate in (None, ""):
            raise ValueError("No se pudo determinar el total base en DOP para validar el e-CF.")
        total = Decimal(str(source.grand_total)) * Decimal(str(conversion_rate))
    total = Decimal(str(total)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return abs(total) if str(document.ecf_type) == "34" else total


def _expected_buyer_rnc(document):
    if str(document.ecf_type) in {"46", "47"} or document.buyer_foreign_id:
        return None
    return document.buyer_rnc


def _validate_credit_note_xml(document, xml_content):
    if str(document.ecf_type) != "34" or is_contingency_replacement(
        getattr(document, "contingency_replacement", 0)
    ):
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
        reference_total = _expected_ecf_total(modified)
    if not reference_encf or reference_total in (None, ""):
        return

    previous_totals = _previous_credit_note_totals(document, reference_encf)
    try:
        validate_credit_note_total(_expected_ecf_total(document), reference_total, previous_totals)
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
        reference_total = _expected_ecf_total(modified)
    elif reference_encf and reference_total in (None, ""):
        modified = frappe.db.get_value(
            "ECF Document",
            {"company": document.company, "encf": reference_encf},
            ["name", "grand_total"],
            as_dict=True,
        )
        if modified:
            reference_name = modified.name
            reference_total = _expected_ecf_total(frappe.get_cached_doc("ECF Document", modified.name))

    if reference_total in (None, ""):
        return None

    related_notes = _related_note_documents(document, reference_encf, {"33", "34"}, reference_name)
    if document.get("dgii_status") not in {"Rechazado", "Error de transmisión"}:
        related_notes.append({"ecf_type": document.ecf_type, "grand_total": _expected_ecf_total(document) or 0})
    try:
        balance = calculate_invoice_balance_after_notes(reference_total, related_notes)
        if str(document.get("currency") or "DOP").upper() != "DOP":
            source_doctype, source_name = _source_reference(document)
            source = frappe.get_cached_doc(source_doctype, source_name)
            conversion_rate = Decimal(str(source.get("conversion_rate") or 0))
            if conversion_rate <= 0:
                return None
            balance = (Decimal(str(balance)) / conversion_rate).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
        return balance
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
        fields=["name", "ecf_type", "grand_total", "currency", "sales_invoice", "purchase_invoice", "minor_expense", "dgii_status"],
    )
    eligible_notes = []
    for note in previous_notes:
        if note.dgii_status in {"Rechazado", "Error de transmisión"}:
            continue
        note.grand_total = _expected_ecf_total(frappe.get_cached_doc("ECF Document", note.name))
        eligible_notes.append(note)
    return eligible_notes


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


def _contingency_replacement_reference(document, invoice):
    if not document.contingency_record:
        frappe.throw(
            _("Selecciona el registro de contingencia técnica antes de generar la referencia del NCF físico."),
            frappe.ValidationError,
        )
    contingency = frappe.get_doc("ECF Technical Contingency", document.contingency_record)
    try:
        validate_replacement_context(
            contingency_status=contingency.status,
            contingency_company=contingency.company,
            invoice_company=invoice.company,
            exit_date=contingency.ofv_exit_date,
            receipts=contingency.receipts,
            receipt_number=document.contingency_receipt_number,
            ecf_type=document.ecf_type,
            invoice_name=invoice.name,
            now=now_datetime(),
        )
        return contingency_replacement_reference(
            contingency.receipts,
            document.contingency_receipt_number,
            document.ecf_type,
        )
    except ValueError as error:
        frappe.throw(_(str(error)), frappe.ValidationError)


def _tax_row_withholding_type(row, withholding_account_types, source_doctype=None):
    from dgii_encf.dgii_encf.doctype.ecf_sequence.tax_integration import (
        native_withholding_type_for_tax_row,
    )

    return native_withholding_type_for_tax_row(row, withholding_account_types, source_doctype)


def _tax_rows_mapping(invoice, withholding_account_types=None, source_doctype=None):
    return [
        {
            "source_row_name": row.name,
            "doctype": row.get("doctype"),
            "parenttype": row.get("parenttype"),
            "account_head": row.get("account_head"),
            "description": row.get("description"),
            "rate": row.get("rate"),
            "dgii_additional_tax_code": row.get("dgii_additional_tax_code"),
            "tax_amount": row.get("tax_amount"),
            "tax_amount_after_discount_amount": row.get("tax_amount_after_discount_amount"),
            "base_tax_amount": row.get("base_tax_amount"),
            "base_tax_amount_after_discount_amount": row.get("base_tax_amount_after_discount_amount"),
            "category": row.get("category"),
            "add_deduct_tax": row.get("add_deduct_tax"),
            "included_in_print_rate": row.get("included_in_print_rate"),
            "is_tax_withholding_account": row.get("is_tax_withholding_account"),
            "dgii_withholding_type": _tax_row_withholding_type(row, withholding_account_types, source_doctype),
        }
        for row in (invoice.get("taxes") or [])
    ]


def _item_wise_tax_details_mapping(invoice):
    return [
        {
            "item_row": row.get("item_row"),
            "tax_row": row.get("tax_row"),
            "amount": row.get("amount"),
            "base_amount": row.get("base_amount"),
        }
        for row in (invoice.get("item_wise_tax_details") or [])
    ]


def _sales_invoice_mapping(invoice, document, settings):

    if document.ecf_type == "33" and not invoice.get("is_debit_note"):
        frappe.throw(_("Para generar un e-CF 33, la factura de venta debe estar marcada como nota de débito."))
    if document.ecf_type == "34" and not invoice.get("is_return"):
        frappe.throw(_("Para generar un e-CF 34, la factura de venta debe ser una nota de crédito o devolución."))
    company, issuer_address = _issuer_mapping(invoice.company, settings)
    customer = frappe.get_cached_doc("Customer", invoice.customer)
    address_name = invoice.customer_address or customer.customer_primary_address
    buyer_address = _address_text(address_name)
    buyer_country = _address_country(address_name)
    from dgii_encf.dgii_encf.doctype.ecf_sequence.tax_integration import (
        ecf_gross_totals,
        map_native_withholding_allocations,
        native_withholding_account_types_for_invoice,
        resolve_dgii_tax_indicator,
    )

    withholding_account_types = native_withholding_account_types_for_invoice(
        invoice, "Sales Invoice"
    )
    tax_rows = _tax_rows_mapping(invoice, withholding_account_types, "Sales Invoice")
    item_wise_tax_details = _item_wise_tax_details_mapping(invoice)
    conversion_rate = invoice.get("conversion_rate") or 1
    withholding_allocations = map_native_withholding_allocations(
        invoice.items,
        tax_rows,
        item_wise_tax_details,
        conversion_rate,
        source_doctype="Sales Invoice",
    )
    if str(document.ecf_type) in {"31", "33", "34"}:
        gross_total = abs(invoice.grand_total) if str(document.ecf_type) == "34" else invoice.grand_total
        base_gross_total = (
            abs(invoice.base_grand_total)
            if str(document.ecf_type) == "34"
            else invoice.base_grand_total
        )
        gross_totals = ecf_gross_totals(
            gross_total,
            base_gross_total,
            tax_rows,
            conversion_rate,
            source_doctype="Sales Invoice",
        )
    else:
        if withholding_allocations:
            frappe.throw(
                _(
                    "El tipo de e-CF {0} no admite las retenciones configuradas en la factura."
                ).format(document.ecf_type),
                frappe.ValidationError,
            )
        gross_totals = {
            "grand_total": abs(invoice.grand_total) if str(document.ecf_type) == "34" else invoice.grand_total,
            "base_grand_total": (
                abs(invoice.base_grand_total)
                if str(document.ecf_type) == "34"
                else invoice.base_grand_total
            ),
        }

    items = []
    for row in invoice.items:
        item = frappe.get_cached_doc("Item", row.item_code)
        item_tax_template = (
            frappe.get_cached_doc("Item Tax Template", row.item_tax_template)
            if row.get("item_tax_template")
            else None
        )
        native_withholding = withholding_allocations.get(row.name, {})

        items.append(
            {
                "item_code": row.item_code,
                "item_name": row.item_name,
                "description": row.description,
                "qty": row.qty,
                "rate": row.rate,
                "base_rate": row.get("base_rate"),
                "amount": row.amount,
                "base_amount": row.get("base_amount"),
                "net_amount": row.net_amount,
                "base_net_amount": row.get("base_net_amount"),
                "discount_amount": row.discount_amount,
                "base_discount_amount": row.get("base_discount_amount"),
                "distributed_discount_amount": row.distributed_discount_amount,
                "base_distributed_discount_amount": row.get("base_distributed_discount_amount"),
                "source_row_name": row.name,
                "dgii_reference_quantity": row.get("dgii_reference_quantity"),
                "dgii_reference_unit": row.get("dgii_reference_unit"),
                "dgii_subquantity": row.get("dgii_subquantity"),
                "dgii_subquantity_unit": row.get("dgii_subquantity_unit"),
                "dgii_alcohol_degrees": row.get("dgii_alcohol_degrees"),
                "dgii_reference_unit_price": row.get("dgii_reference_unit_price"),
                "dgii_tax_indicator": resolve_dgii_tax_indicator(
                    item_tax_template,
                    item_tax_rate=row.get("item_tax_rate"),
                    invoice_tax_rows=tax_rows,
                    legacy_indicator=item.get("dgii_tax_indicator"),
                ),
                "is_stock_item": item.is_stock_item,
                "withholding_indicator": (
                    "1"
                    if native_withholding.get("itbis_withheld")
                    or native_withholding.get("isr_withheld")
                    else None
                ),
                "itbis_withheld": native_withholding.get("itbis_withheld"),
                "base_itbis_withheld": native_withholding.get("base_itbis_withheld"),
                "isr_withheld": native_withholding.get("isr_withheld"),
                "base_isr_withheld": native_withholding.get("base_isr_withheld"),
            }
        )
    payment_rows = [
        {
            "amount": row.amount,
            "base_amount": row.get("base_amount"),
            "dgii_payment_form": row.get("dgii_payment_form"),
        }
        for row in (invoice.get("payments") or [])
    ]
    reference = {}
    contingency_replacement = is_contingency_replacement(
        getattr(document, "contingency_replacement", 0)
    )
    if contingency_replacement:
        reference = _contingency_replacement_reference(document, invoice)
    elif document.modified_ecf_document:
        modified = frappe.get_cached_doc("ECF Document", document.modified_ecf_document)
        if modified.company != document.company:
            frappe.throw(_("El comprobante modificado debe pertenecer a la misma empresa."))
        if modified.sales_invoice:
            modified_invoice = frappe.get_cached_doc("Sales Invoice", modified.sales_invoice)
            if modified_invoice.customer != invoice.customer:
                frappe.throw(_("La nota y el comprobante modificado deben corresponder al mismo cliente."))
        if modified.purchase_invoice:
            modified_invoice = frappe.get_cached_doc("Purchase Invoice", modified.purchase_invoice)
            if modified_invoice.supplier != invoice.supplier:
                frappe.throw(_("La devolución y el e-CF modificado deben corresponder al mismo proveedor."))
        reference = {
            "encf": modified.encf,
            "ecf_type": modified.ecf_type,
            "date": modified.issue_date,
            "total": _expected_ecf_total(modified),
        }
    elif document.modified_ecf_encf or document.modified_ecf_issue_date:
        modified_number = str(document.modified_ecf_encf or "").strip().upper()
        modified_type = None
        if modified_number.startswith("E") and len(modified_number) >= 3:
            modified_type = modified_number[1:3]
        elif len(modified_number) >= 3:
            modified_type = PHYSICAL_RECEIPT_ECF_TYPES.get(f"B{modified_number[1:3]}")
        reference = {
            "encf": modified_number,
            "ecf_type": modified_type,
            "date": document.modified_ecf_issue_date,
            "total": document.modified_ecf_total,
        }
    if not contingency_replacement:
        reference.update(
            {
                "modification_code": document.modification_code,
                "reason": document.modification_reason,
            }
        )
    if (
        str(document.ecf_type) == "34"
        and reference.get("encf")
        and not contingency_replacement
    ):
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
            "default_currency": company.default_currency or "DOP",
        },
        "buyer": {
            "tax_id": document.buyer_rnc or invoice.get("tax_id") or customer.get("tax_id"),
            "foreign_id": document.buyer_foreign_id,
            "name": document.buyer_name or invoice.customer_name or customer.customer_name,
            "address": buyer_address,
            "country": document.buyer_country or buyer_country,
        },
        "currency": invoice.currency,
        "conversion_rate": invoice.conversion_rate,
        "grand_total": gross_totals["grand_total"],
        "base_grand_total": gross_totals["base_grand_total"],
        "total_taxes_and_charges": abs(invoice.total_taxes_and_charges) if is_credit_note else invoice.total_taxes_and_charges,
        "base_total_taxes_and_charges": abs(invoice.base_total_taxes_and_charges) if is_credit_note else invoice.base_total_taxes_and_charges,
        "taxes": tax_rows,
        "item_wise_tax_details": item_wise_tax_details,
        "outstanding_amount": abs(invoice.outstanding_amount) if is_credit_note else invoice.outstanding_amount,
        "base_outstanding_amount": abs(invoice.base_outstanding_amount) if is_credit_note else invoice.base_outstanding_amount,
        "payments": payment_rows,
        "items": items,
        "reference": reference,
        "contingency_replacement": contingency_replacement,
        "deferred_submission": bool(invoice.get("dgii_deferred_submission")),
        "export": export,
    }


def _purchase_invoice_mapping(invoice, document, settings):
    company, issuer_address = _issuer_mapping(invoice.company, settings)
    supplier = frappe.get_cached_doc("Supplier", invoice.supplier)
    address_name = supplier.supplier_primary_address
    buyer_address = _address_text(address_name)
    from dgii_encf.dgii_encf.doctype.ecf_sequence.tax_integration import (
        native_withholding_account_types_for_invoice,
    )

    withholding_account_types = native_withholding_account_types_for_invoice(
        invoice, "Purchase Invoice"
    )
    tax_rows = _tax_rows_mapping(invoice, withholding_account_types, "Purchase Invoice")
    item_wise_tax_details = _item_wise_tax_details_mapping(invoice)
    from dgii_encf.dgii_encf.doctype.ecf_sequence.tax_integration import (
        map_native_withholding_allocations,
        purchase_ecf_gross_totals,
        resolve_dgii_tax_indicator,
    )

    conversion_rate = invoice.get("conversion_rate") or 1
    is_credit_note = str(document.ecf_type) == "34"
    gross_totals = purchase_ecf_gross_totals(
        invoice.get("grand_total"),
        invoice.get("base_grand_total"),
        tax_rows,
        conversion_rate,
        is_return=is_credit_note,
    )
    withholding_allocations = map_native_withholding_allocations(
        invoice.items,
        tax_rows,
        item_wise_tax_details,
        conversion_rate,
        source_doctype="Purchase Invoice",
    )
    items = []
    for row in invoice.items:
        item = frappe.get_cached_doc("Item", row.item_code)
        item_tax_template = (
            frappe.get_cached_doc("Item Tax Template", row.item_tax_template)
            if row.get("item_tax_template")
            else None
        )
        native_withholding = withholding_allocations.get(row.name, {})
        has_native_withholding = bool(
            native_withholding.get("itbis_withheld") or native_withholding.get("isr_withheld")
        )
        items.append(
            {
                "item_code": row.item_code,
                "item_name": row.item_name,
                "description": row.description,
                "qty": row.qty,
                "rate": row.rate,
                "base_rate": row.get("base_rate"),
                "amount": row.amount,
                "base_amount": row.get("base_amount"),
                "net_amount": row.net_amount,
                "base_net_amount": row.get("base_net_amount"),
                "discount_amount": row.discount_amount,
                "base_discount_amount": row.get("base_discount_amount"),
                "distributed_discount_amount": row.distributed_discount_amount,
                "base_distributed_discount_amount": row.get("base_distributed_discount_amount"),
                "source_row_name": row.name,
                "dgii_reference_quantity": row.get("dgii_reference_quantity"),
                "dgii_reference_unit": row.get("dgii_reference_unit"),
                "dgii_subquantity": row.get("dgii_subquantity"),
                "dgii_subquantity_unit": row.get("dgii_subquantity_unit"),
                "dgii_alcohol_degrees": row.get("dgii_alcohol_degrees"),
                "dgii_reference_unit_price": row.get("dgii_reference_unit_price"),
                "dgii_tax_indicator": resolve_dgii_tax_indicator(
                    item_tax_template,
                    item_tax_rate=row.get("item_tax_rate"),
                    invoice_tax_rows=tax_rows,
                    legacy_indicator=item.get("dgii_tax_indicator"),
                ),
                "is_stock_item": item.is_stock_item,
                "withholding_indicator": "1" if has_native_withholding or str(document.ecf_type) == "47" else None,
                "itbis_withheld": native_withholding.get("itbis_withheld"),
                "base_itbis_withheld": native_withholding.get("base_itbis_withheld"),
                "isr_withheld": (
                    native_withholding.get("isr_withheld")
                    or (Decimal("0.00") if str(document.ecf_type) == "47" else None)
                ),
                "base_isr_withheld": native_withholding.get("base_isr_withheld"),
            }
        )
    reference = {}
    if is_credit_note:
        reference = {
            "encf": document.modified_ecf_encf,
            "date": document.modified_ecf_issue_date,
            "total": document.modified_ecf_total,
            "modification_code": document.modification_code,
            "reason": document.modification_reason,
            "previous_credit_note_totals": _previous_credit_note_totals(
                document, document.modified_ecf_encf
            ),
        }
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
            "default_currency": company.default_currency or "DOP",
        },
        "buyer": {
            "tax_id": supplier.get("tax_id"),
            "foreign_id": document.buyer_foreign_id,
            "name": invoice.get("supplier_name") or supplier.supplier_name,
            "address": buyer_address,
            "country": document.buyer_country or _address_country(address_name),
        },
        "currency": invoice.currency,
        "conversion_rate": invoice.conversion_rate,
        "grand_total": gross_totals["grand_total"],
        "base_grand_total": gross_totals["base_grand_total"],
        "total_taxes_and_charges": abs(invoice.total_taxes_and_charges) if is_credit_note else invoice.total_taxes_and_charges,
        "base_total_taxes_and_charges": abs(invoice.base_total_taxes_and_charges) if is_credit_note else invoice.base_total_taxes_and_charges,
        "taxes": tax_rows,
        "item_wise_tax_details": item_wise_tax_details,
        "outstanding_amount": abs(invoice.outstanding_amount) if is_credit_note else invoice.outstanding_amount,
        "base_outstanding_amount": abs(invoice.get("base_outstanding_amount") or 0) if is_credit_note else invoice.get("base_outstanding_amount"),
        "items": items,
        "reference": reference,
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
                "base_rate": row.get("base_amount"),
                "amount": amount,
                "base_amount": row.get("base_amount"),
                "net_amount": amount,
                "base_net_amount": row.get("base_amount"),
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
            "default_currency": company.default_currency or "DOP",
        },
        "buyer": {},
        "currency": expense.currency,
        "conversion_rate": expense.get("conversion_rate"),
        "grand_total": expense.grand_total,
        "base_grand_total": expense.get("base_grand_total"),
        "total_taxes_and_charges": 0,
        "base_total_taxes_and_charges": 0,
        "taxes": [],
        "outstanding_amount": expense.grand_total,
        "base_outstanding_amount": expense.get("base_outstanding_amount"),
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
        frappe.throw(_("Adjunta el certificado PKCS#12 en Configuración e-CF."))
    password = settings.get_password("certificate_password")
    if password is None:
        frappe.throw(_("Configura la contraseña del certificado en Configuración e-CF."))
    p12_content = _private_file_content(settings.certificate_file)
    return p12_content, password


def _assert_production_certificate_authorization(settings):
    if settings.environment != "eCF":
        return
    if not settings.dgii_certificate_authorization_confirmed or not settings.dgii_certificate_authorization_fingerprint:
        frappe.throw(
            _("Confirma en Configuración e-CF la verificación en DGII del certificado y del representante antes de firmar o transmitir."),
            frappe.ValidationError,
        )
    from dgii_encf.dgii_encf.doctype.ecf_settings.certificate_authorization import (
        certificate_authorization_is_current,
    )
    from dgii_encf.dgii_encf.doctype.ecf_settings.ecf_settings import (
        production_certificate_authorization_fingerprint,
    )

    try:
        current_fingerprint = production_certificate_authorization_fingerprint(settings)
    except ValueError as error:
        frappe.throw(_(str(error)), frappe.ValidationError)
    if not certificate_authorization_is_current(
        settings.dgii_certificate_authorization_confirmed,
        settings.dgii_certificate_authorization_fingerprint,
        current_fingerprint,
    ):
        frappe.throw(
            _(
                "La autorización del certificado no está confirmada para la empresa, su RNC y el certificado actuales. "
                "Verifica estos datos en DGII y confirma de nuevo antes de firmar o transmitir."
            ),
            frappe.ValidationError,
        )


def _assert_deferred_submission_configuration(document, settings, xml_content):
    deferred_submission = str(document.deferred_submission or "").strip().lower() in {
        "1", "true", "yes", "on"
    }
    if isinstance(xml_content, str):
        xml_content = xml_content.encode("utf-8")
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False)
    try:
        root = etree.fromstring(xml_content, parser)
    except (TypeError, etree.XMLSyntaxError):
        frappe.throw(_("El XML no permite verificar la modalidad de envío diferido."), frappe.ValidationError)
    indicator = root.findtext("./Encabezado/IdDoc/IndicadorEnvioDiferido") == "1"
    if indicator != deferred_submission:
        frappe.throw(
            _("La modalidad de envío diferido del e-CF no coincide con su XML firmado."),
            frappe.ValidationError,
        )
    if not indicator:
        return
    try:
        validate_deferred_submission(
            True,
            document.ecf_type,
            settings.environment,
            settings.dgii_deferred_submission_authorized,
        )
    except ValueError as error:
        frappe.throw(_(str(error)), frappe.ValidationError)


def _assert_ecf_not_anecf_blocked(document):
    if document.anecf_status not in {None, "", "No solicitada", "Error local", "Error de autenticación"}:
        frappe.throw(
            _("Hay una solicitud ANECF pendiente o con resultado que requiere verificación manual; no se puede emitir este e-CF."),
            frappe.ValidationError,
        )


def _configured_certificate(company, required=False):
    if not frappe.db.exists("ECF Settings", company):
        if required:
            frappe.throw(_("Configura el certificado de la empresa en Configuración e-CF."))
        return None
    settings = frappe.get_doc("ECF Settings", company)
    if not settings.certificate_file:
        if required:
            frappe.throw(_("Adjunta el certificado PKCS#12 en Configuración e-CF."))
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
            "cancel_ecf_url": settings.cancel_ecf_url,
            "status_url": settings.status_url,
            "ecf_status_url": settings.ecf_status_url,
            "track_ids_url": settings.track_ids_url,
            "commercial_approval_url": settings.commercial_approval_url,
        },
        p12_content,
        password,
        timeout=settings.timeout_seconds or 30,
        token=token,
        token_expires_at=settings.dgii_token_expires_at,
        on_authentication=save_authentication,
        rate_limiter=_apply_dgii_rate_limit,
    )


def _apply_dgii_rate_limit(endpoint):
    parsed = urlparse(str(endpoint or ""))
    host = str(parsed.hostname or "").lower().rstrip(".")
    if not host or not (host == "dgii.gov.do" or host.endswith(".dgii.gov.do")):
        return

    site = str(getattr(getattr(frappe, "local", None), "site", "") or "unknown")
    key = f"dgii_encf:http_rate:v1:{site}:{host}"
    lock = frappe.cache().lock(f"{key}:lock", timeout=5, blocking_timeout=5)
    if not lock.acquire(blocking=True):
        raise RuntimeError("No se pudo obtener el control de frecuencia para la conexión DGII.")
    try:
        now = time.time()
        previous = frappe.cache().get_value(key, shared=True)
        try:
            elapsed = now - float(previous) if previous is not None else DGII_MIN_REQUEST_INTERVAL_SECONDS
        except (TypeError, ValueError):
            elapsed = DGII_MIN_REQUEST_INTERVAL_SECONDS
        wait_seconds = DGII_MIN_REQUEST_INTERVAL_SECONDS - elapsed
        if wait_seconds > 0:
            time.sleep(wait_seconds)
        frappe.cache().set_value(key, str(time.time()), expires_in_sec=60, shared=True)
    finally:
        lock.release()


def _save_dgii_response(document, response):
    safe_response = sanitize_dgii_response(response)
    response_json = json.dumps(safe_response, ensure_ascii=False, sort_keys=True)
    document.db_set("dgii_response_message", response_json, update_modified=False)


def _record_anecf_state(document, status, response):
    safe_response = sanitize_dgii_response(response)
    doctype = document.doctype or "ECF Document"
    frappe.db.set_value(
        doctype,
        document.name,
        {"anecf_status": status, "anecf_response": json.dumps(safe_response, ensure_ascii=False, sort_keys=True)},
        update_modified=False,
    )
    document.anecf_status = status
    document.anecf_response = json.dumps(safe_response, ensure_ascii=False, sort_keys=True)


def _is_rfce(document):
    return is_rfce_required(
        document.ecf_type,
        document.currency,
        document.grand_total,
        contingency_replacement=getattr(document, "contingency_replacement", 0),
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