import json
import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

import frappe
from frappe.website.page_renderers.base_renderer import BaseRenderer
from werkzeug.wrappers import Response

from dgii_encf.dgii_encf.doctype.ecf_document.schema_validation import (
    validate_acecf_schema,
    validate_arecf_schema,
    validate_ecf_xml,
    validate_seed_xml,
)
from dgii_encf.dgii_encf.doctype.ecf_document.validation import validate_encf, validate_ecf_type
from dgii_encf.dgii_encf.inbound_services import (
    INBOUND_ENDPOINTS,
    MAX_INBOUND_XML_BYTES,
    build_arecf_xml,
    build_seed_xml,
    certificate_fingerprint,
    create_bearer_token,
    digest_xml,
    match_supplier_by_rnc,
    normalize_endpoint_path,
    parse_ecf_metadata,
    parse_trusted_sender_certificates,
    parse_xml_root,
    validate_certificate_dates,
)
from dgii_encf.dgii_encf.doctype.ecf_settings.feature_control import is_electronic_invoicing_enabled


SEED_TTL_SECONDS = 300
TOKEN_TTL_SECONDS = 3600
SEED_CACHE_PREFIX = "dgii-inbound-seed:"
TOKEN_CACHE_PREFIX = "dgii-inbound-token:"
INBOUND_SERVICE_USER = "dgii-encf-service@example.com"


class InboundHTTPError(Exception):
    def __init__(self, status_code, message):
        super().__init__(message)
        self.status_code = status_code
        self.message = message


class InboundServiceRenderer(BaseRenderer):
    def can_render(self):
        return normalize_endpoint_path(self.path) in INBOUND_ENDPOINTS

    def render(self):
        path = normalize_endpoint_path(self.path)
        expected_method = INBOUND_ENDPOINTS[path]
        request = frappe.local.request
        if request.method.upper() != expected_method:
            return self._build_response(
                _json_response(
                    {"mensaje": f"Este endpoint requiere el método {expected_method}."},
                    405,
                    {"Allow": expected_method},
                )
            )

        if not is_electronic_invoicing_enabled():
            return self._build_response(
                _json_response(
                    {"mensaje": "Los servicios e-CF están pausados en este sitio."},
                    503,
                )
            )

        try:
            if path == "/fe/autenticacion/api/semilla":
                response = _get_seed()
            elif path == "/fe/autenticacion/api/validacioncertificado":
                response = _validate_seed()
            elif path == "/fe/recepcion/api/ecf":
                response = _receive_ecf()
            else:
                response = _receive_commercial_approval()
        except InboundHTTPError as error:
            response = _json_response({"mensaje": error.message}, error.status_code)
        except ValueError as error:
            response = _json_response({"mensaje": str(error)}, 400)
        except Exception:
            frappe.logger("dgii_encf.inbound").error("Falló el procesamiento de un servicio entrante DGII.")
            response = _json_response({"mensaje": "No fue posible procesar la solicitud entrante."}, 500)
        return self._build_response(response)

    def _build_response(self, response):
        frappe.local.response["http_status_code"] = response.status_code
        self.headers = dict(response.headers.items())
        return self.build_response(response.get_data())


def validate_inbound_auth_for_frappe():
    """Let Frappe's pre-router auth layer pass only cached service Bearer tokens."""
    request = frappe.local.request
    if normalize_endpoint_path(request.path) not in INBOUND_ENDPOINTS:
        return
    scheme, separator, token = request.headers.get("Authorization", "").strip().partition(" ")
    if separator and scheme.casefold() == "bearer" and token.strip():
        if frappe.cache.get_value(_token_key(token.strip())):
            if frappe.db.exists("User", INBOUND_SERVICE_USER):
                frappe.set_user(INBOUND_SERVICE_USER)


def ensure_inbound_service_user():
    """Create the no-role identity required by Frappe's pre-router auth layer."""
    if frappe.db.exists("User", INBOUND_SERVICE_USER):
        return
    user = frappe.get_doc(
        {
            "doctype": "User",
            "email": INBOUND_SERVICE_USER,
            "first_name": "DGII Incoming API",
            "user_type": "Website User",
            "enabled": 1,
            "send_welcome_email": 0,
            "roles": [],
        }
    )
    user.insert(ignore_permissions=True)


def ensure_app_configuration():
    """Ensure app configuration and migrate legacy fiscal reports after migration."""
    ensure_inbound_service_user()
    from dgii_encf.dgii_encf.doctype.ecf_document.printing import ensure_ecf_print_formats
    from dgii_encf.dgii_fiscal_reports.payment_withholding import ensure_withholding_accounts_for_all_settings
    from dgii_encf.dgii_fiscal_reports.migration import migrate_legacy_fiscal_reports
    from dgii_encf.installation import (
        ensure_dgii_item_tax_templates,
        verify_app_installation,
    )

    ensure_ecf_print_formats()
    migrate_legacy_fiscal_reports()
    ensure_withholding_accounts_for_all_settings()
    ensure_dgii_item_tax_templates()
    if not getattr(frappe.flags, "in_install", False):
        verify_app_installation()


def _get_seed():
    seed = secrets.token_urlsafe(32)
    issued = datetime.now(timezone.utc).replace(microsecond=0)
    issued_at = _format_utc(issued)
    frappe.cache.set_value(
        _seed_key(seed),
        {"issued_at": issued_at},
        expires_in_sec=SEED_TTL_SECONDS,
    )
    return _xml_response(build_seed_xml(seed, issued_at))


def _validate_seed():
    xml_content = _read_uploaded_xml()
    root = parse_xml_root(xml_content, "SemillaModel")
    validate_seed_xml(xml_content)
    certificate = _verify_signature(xml_content)
    seed = root.findtext("./valor") or ""
    issued_at = root.findtext("./fecha") or ""
    cached_seed = frappe.cache.get_value(_seed_key(seed)) if seed else None
    if not cached_seed or cached_seed.get("issued_at") != issued_at:
        raise InboundHTTPError(400, "La semilla no existe, ya fue utilizada o expiró.")

    fingerprint = certificate_fingerprint(certificate)
    sender_rnc = _trusted_sender_rnc(fingerprint)
    if not sender_rnc:
        raise InboundHTTPError(401, "El certificado no está autorizado para autenticarse en estos servicios.")
    signing_secret = frappe.conf.get("encryption_key")
    if not signing_secret:
        raise InboundHTTPError(503, "El sitio no tiene configurada encryption_key para emitir tokens de servicio.")
    frappe.cache.delete_value(_seed_key(seed))

    issued = datetime.now(timezone.utc).replace(microsecond=0)
    expires = issued + timedelta(seconds=TOKEN_TTL_SECONDS)
    token = create_bearer_token(sender_rnc, signing_secret, issued, expires, uuid.uuid4().hex)
    frappe.cache.set_value(
        _token_key(token),
        {"fingerprint": fingerprint, "rnc": sender_rnc, "expires_at": _format_utc(expires)},
        expires_in_sec=TOKEN_TTL_SECONDS,
    )
    return _authentication_response(token, issued, expires)


def _receive_ecf():
    xml_content = _read_uploaded_xml()
    metadata = parse_ecf_metadata(xml_content)
    settings, company_rnc = _settings_for_recipient(metadata["rnc_comprador"])
    if not is_electronic_invoicing_enabled(settings.company):
        raise InboundHTTPError(503, "La recepción e-CF está pausada para esta empresa.")
    token_info = _read_bearer_token(settings)

    rejection_code = None
    fingerprint = ""
    sender_rnc = ""
    try:
        certificate = _verify_signature(xml_content)
        fingerprint = certificate_fingerprint(certificate)
        sender_rnc = _authorized_sender_rnc(settings, fingerprint, token_info)
    except (ValueError, InboundHTTPError) as error:
        if isinstance(error, InboundHTTPError) and error.status_code in {401, 503}:
            raise
        rejection_code = "2"

    if rejection_code is None and sender_rnc != metadata["rnc_emisor"]:
        rejection_code = "2"
    if rejection_code is None and metadata["rnc_comprador"] != company_rnc:
        rejection_code = "4"
    if rejection_code is None:
        try:
            ecf_type = validate_ecf_type(metadata["ecf_type"])
            encf = validate_encf(metadata["encf"], ecf_type)
            validate_ecf_xml(
                xml_content,
                ecf_type,
                encf,
                expected_rnc_comprador=company_rnc,
            )
        except ValueError:
            rejection_code = "1"

    accepted_source_key = _ecf_source_key(metadata)
    if rejection_code is None and frappe.db.exists("ECF Received Document", accepted_source_key):
        rejection_code = "3"
    if rejection_code is not None and frappe.db.exists(
        "ECF Received Document",
        _rejected_source_key(metadata, xml_content),
    ):
        rejection_code = "3"

    received = rejection_code is None
    ack_xml = build_arecf_xml(metadata, received, rejection_code)
    settings_material = _settings_certificate(settings)
    from dgii_encf.dgii_encf.doctype.ecf_document.signing import sign_xml

    try:
        signed_ack = sign_xml(ack_xml, *settings_material)
        validate_arecf_schema(signed_ack)
        _verify_signature(signed_ack)
    except ValueError as error:
        raise InboundHTTPError(503, "No fue posible generar o firmar el acuse ARECF.") from error

    _store_received_ecf(
        settings.company,
        metadata,
        xml_content,
        signed_ack,
        accepted=received,
        rejection_code=rejection_code,
        fingerprint=fingerprint,
    )
    return _xml_response(signed_ack)


def _receive_commercial_approval():
    xml_content = _read_uploaded_xml()
    approval = validate_acecf_schema(xml_content)
    company = _company_for_rnc(approval["rnc_emisor"])
    if not company:
        raise InboundHTTPError(404, "No hay una empresa configurada para el RNC emisor del e-CF.")
    settings = _get_settings(company)
    token_info = _read_bearer_token(settings)

    certificate = _verify_signature(xml_content)
    fingerprint = certificate_fingerprint(certificate)
    sender_rnc = _authorized_sender_rnc(settings, fingerprint, token_info)
    if sender_rnc != approval["rnc_comprador"]:
        raise InboundHTTPError(403, "El certificado remitente no corresponde al RNC comprador del ACECF.")

    ecf_name = frappe.db.get_value(
        "ECF Document",
        {"company": company, "encf": approval["encf"]},
        "name",
    )
    if not ecf_name:
        raise InboundHTTPError(404, "No se encontró el e-CF emitido al que corresponde la aprobación.")
    ecf_document = frappe.get_doc("ECF Document", ecf_name)
    if not is_electronic_invoicing_enabled(ecf_document.company):
        raise InboundHTTPError(503, "La aprobación comercial e-CF está pausada para esta empresa.")
    if ecf_document.dgii_status not in {"Aceptado", "Aceptado condicional"}:
        raise InboundHTTPError(409, "Solo se reciben aprobaciones de e-CF aceptados previamente por DGII.")

    _validate_approval_matches_ecf(approval, ecf_document)
    if approval["status"] == "2" and not approval["reason"].strip():
        raise InboundHTTPError(400, "El ACECF rechazado debe incluir DetalleMotivoRechazo.")

    approval_key = _approval_source_key(approval)
    xml_hash = digest_xml(xml_content)
    existing = frappe.db.get_value(
        "ECF Received Document",
        {"source_key": approval_key},
        ["name", "xml_sha256"],
        as_dict=True,
    )
    if existing:
        if existing.xml_sha256 == xml_hash:
            return Response(status=200, headers=_response_headers())
        raise InboundHTTPError(409, "Ya existe una aprobación comercial distinta para este e-NCF y comprador.")

    received = frappe.get_doc(
        {
            "doctype": "ECF Received Document",
            "source_key": approval_key,
            "document_kind": "Aprobación comercial",
            "company": company,
            "related_ecf_document": ecf_name,
            "rnc_emisor": approval["rnc_emisor"],
            "rnc_comprador": approval["rnc_comprador"],
            "encf": approval["encf"],
            "ecf_type": ecf_document.ecf_type,
            "issue_date": _iso_date(approval["issue_date"]),
            "total": Decimal(approval["total"]),
            "currency": ecf_document.currency,
            "received_at": frappe.utils.now_datetime(),
            "acknowledgement_status": "Aprobación comercial recibida",
            "commercial_status": "Aceptado" if approval["status"] == "1" else "Rechazado",
            "commercial_reason": approval["reason"],
            "signature_fingerprint": fingerprint,
            "xml_sha256": xml_hash,
        }
    )
    received.insert(ignore_permissions=True)
    file_url = _save_private_xml(received, "ACECF", xml_content)
    received.db_set("document_xml", file_url, update_modified=False)
    ecf_document.db_set("commercial_status", received.commercial_status, update_modified=False)
    ecf_document.db_set("commercial_reason", approval["reason"], update_modified=False)
    ecf_document.db_set("commercial_approval_file", file_url, update_modified=False)
    ecf_document.db_set("commercial_approval_received_at", frappe.utils.now_datetime(), update_modified=False)
    return Response(status=200, headers=_response_headers())


def _validate_approval_matches_ecf(approval, ecf_document):
    if approval["rnc_emisor"] != _company_rnc(ecf_document.company):
        raise InboundHTTPError(400, "El RNC emisor del ACECF no coincide con la empresa del e-CF.")
    if approval["rnc_comprador"] != re.sub(r"\D", "", str(ecf_document.buyer_rnc or "")):
        raise InboundHTTPError(400, "El RNC comprador del ACECF no coincide con el comprador registrado.")
    if _iso_date(approval["issue_date"]) != str(ecf_document.issue_date):
        raise InboundHTTPError(400, "La fecha de emisión del ACECF no coincide con el e-CF.")
    try:
        approval_total = Decimal(approval["total"])
        ecf_total = Decimal(str(ecf_document.grand_total))
    except (InvalidOperation, TypeError, ValueError) as error:
        raise InboundHTTPError(400, "El monto del ACECF o del e-CF no es válido.") from error
    if approval_total != ecf_total:
        raise InboundHTTPError(400, "El monto total del ACECF no coincide con el e-CF.")


def _settings_for_recipient(buyer_rnc):
    company = _company_for_rnc(buyer_rnc)
    if company and frappe.db.exists("ECF Settings", company):
        return _get_settings(company), _company_rnc(company)

    candidates = frappe.get_all("ECF Settings", fields=["company"])
    if len(candidates) == 1:
        company = candidates[0].company
        return _get_settings(company), _company_rnc(company)
    raise InboundHTTPError(404, "No se encontró ECF Settings para el RNC comprador de la factura.")


def _company_for_rnc(rnc):
    expected_rnc = re.sub(r"\D", "", str(rnc or ""))
    for company in frappe.get_all("Company", fields=["name", "tax_id"]):
        if re.sub(r"\D", "", str(company.tax_id or "")) == expected_rnc:
            return company.name
    return None


def _company_rnc(company):
    tax_id = frappe.db.get_value("Company", company, "tax_id") or ""
    return re.sub(r"\D", "", str(tax_id))


def _get_settings(company):
    settings = frappe.get_doc("ECF Settings", company)
    if not settings.certificate_file:
        raise InboundHTTPError(503, "ECF Settings debe tener un certificado PKCS#12 para firmar los acuses ARECF.")
    return settings


def _settings_certificate(settings):
    try:
        from dgii_encf.dgii_encf.doctype.ecf_document.ecf_document import _certificate_material

        return _certificate_material(settings)
    except Exception as error:
        raise InboundHTTPError(503, "No fue posible abrir el certificado configurado para firmar ARECF.") from error


def _read_bearer_token(settings):
    header = frappe.local.request.headers.get("Authorization", "").strip()
    required = bool(int(settings.get("require_inbound_auth") or 0))
    if not header:
        if required:
            raise InboundHTTPError(401, "Se requiere Authorization: Bearer <token> para este endpoint.")
        return None
    scheme, separator, token = header.partition(" ")
    if not separator or scheme.casefold() != "bearer" or not token.strip():
        raise InboundHTTPError(401, "El encabezado Authorization debe usar el esquema Bearer.")
    token_info = frappe.cache.get_value(_token_key(token.strip()))
    if not token_info:
        raise InboundHTTPError(401, "El token Bearer es inválido o expiró.")
    return token_info


def _authorized_sender_rnc(settings, fingerprint, token_info):
    try:
        trusted = parse_trusted_sender_certificates(settings.trusted_sender_certificates)
    except ValueError as error:
        raise InboundHTTPError(503, "La lista de certificados autorizados de ECF Settings no es válida.") from error
    sender_rnc = trusted.get(fingerprint)
    if not sender_rnc:
        raise InboundHTTPError(403, "El certificado remitente no está en la lista autorizada de esta empresa.")
    if token_info and (
        token_info.get("fingerprint") != fingerprint or token_info.get("rnc") != sender_rnc
    ):
        raise InboundHTTPError(401, "El token no corresponde al certificado y RNC remitente.")
    return sender_rnc


def _trusted_sender_rnc(fingerprint):
    matches = set()
    for row in frappe.get_all(
        "ECF Settings",
        fields=["trusted_sender_certificates"],
    ):
        try:
            rnc = parse_trusted_sender_certificates(row.trusted_sender_certificates).get(fingerprint)
        except ValueError as error:
            raise InboundHTTPError(503, "La lista de certificados autorizados de ECF Settings no es válida.") from error
        if rnc:
            matches.add(rnc)
    if len(matches) > 1:
        raise InboundHTTPError(403, "El certificado figura asociado a más de un RNC remitente.")
    return next(iter(matches), None)


def _verify_signature(xml_content):
    from dgii_encf.dgii_encf.doctype.ecf_document.signing import verify_xml_signature

    certificate = verify_xml_signature(xml_content)
    validate_certificate_dates(certificate)
    return certificate


def _read_uploaded_xml():
    request = frappe.local.request
    if request.content_length and request.content_length > MAX_INBOUND_XML_BYTES + 1024 * 1024:
        raise InboundHTTPError(413, "El archivo XML supera el tamaño máximo de 10 MiB.")
    request.max_content_length = MAX_INBOUND_XML_BYTES + 1024 * 1024
    uploaded = request.files.get("xml")
    if not uploaded:
        raise InboundHTTPError(400, "Envía el XML en multipart/form-data usando el campo xml.")
    content = uploaded.stream.read(MAX_INBOUND_XML_BYTES + 1)
    if len(content) > MAX_INBOUND_XML_BYTES:
        raise InboundHTTPError(413, "El archivo XML supera el tamaño máximo de 10 MiB.")
    return content


def _store_received_ecf(
    company,
    metadata,
    xml_content,
    ack_xml,
    accepted,
    rejection_code,
    fingerprint,
):
    source_key = _ecf_source_key(metadata) if accepted else _rejected_source_key(metadata, xml_content)
    if frappe.db.exists("ECF Received Document", source_key):
        return
    document = frappe.get_doc(
        {
            "doctype": "ECF Received Document",
            "source_key": source_key,
            "document_kind": "e-CF recibido",
            "company": company,
            "supplier": _supplier_for_rnc(metadata["rnc_emisor"]) if accepted else None,
            "supplier_name": metadata.get("supplier_name"),
            "rnc_emisor": metadata["rnc_emisor"],
            "rnc_comprador": metadata["rnc_comprador"],
            "encf": metadata["encf"],
            "ecf_type": metadata["ecf_type"],
            "issue_date": metadata["issue_date"],
            "total": _decimal_or_zero(metadata["total"]),
            "total_itbis": _decimal_or_zero(metadata.get("total_itbis")),
            "currency": frappe.db.get_value("Company", company, "default_currency"),
            "received_at": frappe.utils.now_datetime(),
            "acknowledgement_status": "Recibido" if accepted else "No recibido",
            "rejection_code": rejection_code or "",
            "signature_fingerprint": fingerprint,
            "xml_sha256": digest_xml(xml_content),
        }
    )
    document.insert(ignore_permissions=True)
    document.db_set("document_xml", _save_private_xml(document, "ECF", xml_content), update_modified=False)
    document.db_set("acknowledgement_xml", _save_private_xml(document, "ARECF", ack_xml), update_modified=False)


def _supplier_for_rnc(rnc):
    suppliers = frappe.db.sql(
        """SELECT name, tax_id FROM `tabSupplier`
        WHERE REGEXP_REPLACE(IFNULL(tax_id, ''), '[^0-9]', '') = %s
        LIMIT 2""",
        (rnc,),
        as_dict=True,
    )
    return match_supplier_by_rnc(rnc, suppliers)


def _save_private_xml(document, prefix, content):
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise InboundHTTPError(400, "El XML debe estar codificado en UTF-8.") from error
    file_doc = frappe.get_doc(
        {
            "doctype": "File",
            "file_name": f"{prefix}-{document.encf}.xml",
            "attached_to_doctype": "ECF Received Document",
            "attached_to_name": document.name,
            "is_private": 1,
            "content": text,
        }
    )
    file_doc.insert(ignore_permissions=True)
    return file_doc.file_url


def _ecf_source_key(metadata):
    return f"ECF-{metadata['rnc_emisor']}-{metadata['encf']}"


def _rejected_source_key(metadata, xml_content):
    return f"REJ-{metadata['rnc_emisor']}-{metadata['encf']}-{digest_xml(xml_content)[:12]}"


def _approval_source_key(approval):
    return f"ACECF-{approval['rnc_comprador']}-{approval['encf']}"


def _decimal_or_zero(value):
    try:
        return Decimal(value)
    except (InvalidOperation, TypeError, ValueError):
        return Decimal("0.00")


def _iso_date(value):
    try:
        return datetime.strptime(value, "%d-%m-%Y").date().isoformat()
    except (TypeError, ValueError) as error:
        raise InboundHTTPError(400, "La fecha de emisión debe tener formato dd-MM-AAAA.") from error


def _seed_key(seed):
    from hashlib import sha256

    return SEED_CACHE_PREFIX + sha256(seed.encode("utf-8")).hexdigest()


def _token_key(token):
    from hashlib import sha256

    return TOKEN_CACHE_PREFIX + sha256(token.encode("utf-8")).hexdigest()


def _format_utc(value):
    return value.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _authentication_response(token, issued, expires):
    values = {
        "token": token,
        "expira": _format_utc(expires),
        "expedido": _format_utc(issued),
    }
    accept = frappe.local.request.headers.get("Accept", "").casefold()
    if "application/xml" in accept or "text/xml" in accept:
        from lxml import etree

        root = etree.Element("RespuestaAutenticacion")
        for key, value in values.items():
            etree.SubElement(root, key).text = value
        body = etree.tostring(root, encoding="UTF-8", xml_declaration=True)
        return _xml_response(body)
    return _json_response(values, 200)


def _xml_response(content, status=200):
    return Response(content, status=status, headers=_response_headers(), content_type="application/xml; charset=utf-8")


def _json_response(payload, status=200, extra_headers=None):
    headers = _response_headers()
    headers.update(extra_headers or {})
    return Response(
        json.dumps(payload, ensure_ascii=False),
        status=status,
        headers=headers,
        content_type="application/json; charset=utf-8",
    )


def _response_headers():
    return {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}