import json
import re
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
from dgii_encf.dgii_encf.doctype.ecf_document.company_address import resolve_company_address_name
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
from dgii_encf.dgii_encf.doctype.ecf_document.validation_workflow import run_validate_sign_send


class ECFDocument(Document):
    def validate(self):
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


@frappe.whitelist()
def generate_ecf_xml(name):
    document = _get_document(name)
    document.check_permission("write")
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
    if not document.signed_xml:
        frappe.throw(_("Firma el e-CF antes de enviarlo."))
    if document.dgii_status in {
        "Enviado",
        "En proceso",
        "Aceptado",
        "Aceptado condicional",
        "Rechazado",
        "Envío incierto",
        "No encontrado",
    }:
        frappe.throw(_("Este documento ya se envió o su resultado es incierto. No se reenviará automáticamente."))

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
        result = client.submit_xml(
            xml_content,
            f"{_issuer_rnc(document.company)}{document.encf}.xml",
            rfce=is_rfce,
        )
    except SubmissionUncertainError as error:
        document.db_set("dgii_status", "Envío incierto", update_modified=False)
        response = error.response_data or {"error": str(error)}
        _save_dgii_response(document, response)
        return {"status": "Envío incierto", "message": "No reenvíes: consulta primero el estado del comprobante en DGII."}
    except DGIIAPIError as error:
        document.db_set("dgii_status", "Error de transmisión", update_modified=False)
        _save_dgii_response(document, error.response_data or {"error": str(error)})
        return {"status": "Error de transmisión", "message": str(error)}
    except requests.exceptions.RequestException as error:
        document.db_set("dgii_status", "Envío incierto", update_modified=False)
        _save_dgii_response(document, {"error": f"{error}. No se reenvió; verifica el e-NCF antes de cualquier reintento."})
        return {"status": "Envío incierto", "message": "No reenvíes: consulta primero el estado del comprobante en DGII."}
    except ValueError as error:
        document.db_set("dgii_status", "Error de transmisión", update_modified=False)
        _save_dgii_response(document, {"error": str(error)})
        return {"status": "Error de transmisión", "message": str(error)}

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
    if document.dgii_status not in {"No enviado", "Error de transmisión"}:
        frappe.throw(_("Este comprobante ya fue enviado o su resultado es incierto; no se volverá a transmitir."))

    return run_validate_sign_send(
        has_generated_xml=bool(document.generated_xml),
        has_signed_xml=bool(document.signed_xml),
        generate_xml=lambda: generate_ecf_xml(name),
        sign_xml=lambda: sign_ecf_xml(name),
        persist=lambda: frappe.db.commit(),
        send=lambda: send_ecf_to_dgii(name),
    )


@frappe.whitelist()
def validate_sign_send_sales_invoice(name):
    invoice = frappe.get_doc("Sales Invoice", name)
    invoice.check_permission("read")
    if invoice.docstatus != 1:
        frappe.throw(_("Primero envía la factura de venta para generar su e-CF."))
    if not invoice.get("dgii_encf"):
        frappe.throw(_("La factura no tiene un e-NCF DGII asignado."))

    ecf_document_name = frappe.db.get_value("ECF Document", {"sales_invoice": name}, "name")
    if not ecf_document_name:
        frappe.throw(_("No se encontró el ECF Document asociado a esta factura."))
    return validate_sign_and_send_ecf(ecf_document_name)


@frappe.whitelist()
def query_dgii_status(name):
    document = _get_document(name)
    document.check_permission("write")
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
    issuer_address = settings.issuer_address or _address_text(
        resolve_company_address_name(company, get_default_address)
    )
    return company, issuer_address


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