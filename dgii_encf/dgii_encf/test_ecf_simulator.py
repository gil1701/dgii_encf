import json
import os
import secrets
import time
from datetime import datetime, timedelta
from decimal import Decimal

import requests

from dgii_encf.dgii_encf.doctype.ecf_document.schema_validation import (
    validate_arecf_schema,
    validate_ecf_xml,
)
from dgii_encf.dgii_encf.doctype.ecf_document.signing import (
    load_pkcs12_certificate,
    sign_xml,
    verify_xml_signature,
)
from dgii_encf.dgii_encf.doctype.ecf_document.validation import generate_encf
from dgii_encf.dgii_encf.doctype.ecf_document.xml_generation import build_ecf_xml
from dgii_encf.dgii_encf.doctype.ecf_received_document.approval import received_ecf_status
from dgii_encf.dgii_encf.inbound_services import (
    DOMINICAN_TIMEZONE,
    build_arecf_xml,
    certificate_fingerprint,
    normalize_tax_id,
    parse_trusted_sender_certificates,
    validate_certificate_dates,
)


TEST_ISSUER_RNC = "00112226261"
TEST_ECF_SEQUENCE_MAX = 20_000
TEST_ECF_SEQUENCE_EXPIRY_DATE = "2028-12-31"
POLL_ATTEMPTS = 6
POLL_INTERVAL_SECONDS = 3


def build_random_ecf31(issuer, buyer, income_type="01"):
    """Create a random, valid type-31 test invoice mapping and its unsigned DGII XML."""
    issuer_rnc = normalize_tax_id(issuer.get("tax_id"))
    buyer_rnc = normalize_tax_id(buyer.get("tax_id"))
    if issuer_rnc != TEST_ISSUER_RNC:
        raise ValueError(f"El RNC emisor de prueba debe ser {TEST_ISSUER_RNC}.")
    if len(buyer_rnc) not in {9, 11}:
        raise ValueError("El RNC/Cédula de la empresa receptora debe contener 9 u 11 dígitos.")
    issuer_name = str(issuer.get("company_name") or "").strip()
    issuer_address = str(issuer.get("address") or "").strip()
    buyer_name = str(buyer.get("company_name") or "").strip()
    if not issuer_name or not issuer_address or not buyer_name:
        raise ValueError("Completa la razón social y dirección fiscal del emisor y la razón social del receptor.")

    issue_date = datetime.now(DOMINICAN_TIMEZONE).date()
    encf = generate_encf("31", secrets.randbelow(TEST_ECF_SEQUENCE_MAX) + 1)
    items = []
    net_total = Decimal("0.00")
    tax_total = Decimal("0.00")
    item_names = ("Producto de prueba A", "Producto de prueba B", "Servicio de prueba")
    for index in range(secrets.randbelow(3) + 1):
        quantity = secrets.randbelow(4) + 1
        rate = Decimal(secrets.randbelow(4900) + 100)  # DOP 100–4,999 per unit.
        amount = (rate * quantity).quantize(Decimal("0.01"))
        tax = (amount * Decimal("0.18")).quantize(Decimal("0.01"))
        items.append(
            {
                "item_code": f"TEST-{index + 1}",
                "item_name": item_names[secrets.randbelow(len(item_names))],
                "description": "Línea ficticia generada para prueba de recepción e-CF.",
                "qty": quantity,
                "rate": str(rate),
                "net_amount": str(amount),
                "discount_amount": "0.00",
                "dgii_tax_indicator": "1",
                "is_stock_item": 0,
            }
        )
        net_total += amount
        tax_total += tax

    grand_total = net_total + tax_total
    invoice = {
        "ecf_type": "31",
        "encf": encf,
        "sequence_expiry_date": TEST_ECF_SEQUENCE_EXPIRY_DATE,
        "posting_date": str(issue_date),
        "due_date": str(issue_date + timedelta(days=30)),
        "company": {
            "tax_id": issuer_rnc,
            "company_name": issuer_name,
            "address": issuer_address,
        },
        "buyer": {
            "tax_id": buyer_rnc,
            "name": buyer_name,
            "address": str(buyer.get("address") or "").strip(),
        },
        "currency": "DOP",
        "grand_total": str(grand_total),
        "total_taxes_and_charges": str(tax_total),
        "taxes": [
            {
                "account_head": "ITBIS - Prueba",
                "description": "ITBIS",
                "tax_amount": str(tax_total),
                "included_in_print_rate": 0,
            }
        ],
        "outstanding_amount": str(grand_total),
        "items": items,
    }
    unsigned_xml = build_ecf_xml(
        invoice,
        {"income_type": income_type or "01", "default_payment_form": "4"},
    )
    return unsigned_xml, invoice


def poll_dgii_acceptance(client, track_id, sleep=time.sleep):
    """Poll a TesteCF TrackId briefly; only terminal accepted states permit local delivery."""
    response = {}
    status = "En proceso"
    for attempt in range(POLL_ATTEMPTS):
        response = client.query_status(track_id)
        status = received_ecf_status(response)
        if status in {"Aceptado", "Aceptado condicional", "Rechazado", "No encontrado", "Error de consulta"}:
            return status, response
        if attempt + 1 < POLL_ATTEMPTS:
            sleep(POLL_INTERVAL_SECONDS)
    return status, response


def simulate_test_ecf31(settings_name, buyer_company):
    """Submit a random e-CF 31 to official TesteCF, then deliver only accepted XML locally."""
    import frappe
    from frappe import _

    from dgii_encf.dgii_encf.doctype.ecf_document.dgii_client import (
        DGIIAPIError,
        SubmissionUncertainError,
        sanitize_dgii_response,
    )
    from dgii_encf.dgii_encf.doctype.ecf_document.ecf_document import (
        _certificate_material,
        _dgii_client,
        _value_case_insensitive,
    )
    from dgii_encf.dgii_encf.doctype.ecf_settings.dgii_endpoints import official_dgii_endpoints
    from dgii_encf.dgii_encf.provider_mock import (
        ProviderMockError,
        _validate_local_receiver,
        deliver_signed_ecf_to_local_receiver,
    )

    issuer_settings = frappe.get_doc("ECF Settings", settings_name)
    issuer_settings.check_permission("write")
    if issuer_settings.environment != "TesteCF":
        frappe.throw(_("La simulación de facturas solo está habilitada para el ambiente TesteCF."))

    issuer_company = frappe.get_doc("Company", issuer_settings.company)
    issuer_rnc = normalize_tax_id(issuer_company.tax_id)
    if issuer_rnc != TEST_ISSUER_RNC:
        frappe.throw(_("La empresa emisora debe tener el RNC de prueba {0}.").format(TEST_ISSUER_RNC))

    buyer_settings = frappe.get_doc("ECF Settings", buyer_company)
    buyer_settings.check_permission("read")
    if buyer_settings.environment != "TesteCF":
        frappe.throw(_("Configura la ficha Configuración e-CF de la empresa receptora en TesteCF."))
    buyer = frappe.get_doc("Company", buyer_company)
    buyer_rnc = normalize_tax_id(buyer.tax_id)
    if len(buyer_rnc) not in {9, 11}:
        frappe.throw(_("La empresa receptora debe tener un RNC/Cédula de 9 u 11 dígitos."))
    if not buyer_settings.certificate_file:
        frappe.throw(_("Adjunta en Configuración e-CF de la empresa receptora el certificado para firmar el ARECF."))
    if not buyer_settings.require_inbound_auth:
        frappe.throw(_("Activa la opción para exigir un token Bearer en los servicios entrantes y probar la autenticación local."))
    buyer_certificate_data, buyer_password = _certificate_material(buyer_settings)
    buyer_certificate_pem = load_pkcs12_certificate(buyer_certificate_data, buyer_password)
    buyer_certificate = verify_certificate_pem(buyer_certificate_pem)
    validate_certificate_dates(buyer_certificate)
    preflight_ack = sign_xml(
        build_arecf_xml(
            {"rnc_emisor": TEST_ISSUER_RNC, "rnc_comprador": buyer_rnc, "encf": "E310000000001"},
            True,
        ),
        buyer_certificate_data,
        buyer_password,
    )
    validate_arecf_schema(preflight_ack)
    verify_xml_signature(preflight_ack, expected_certificate=buyer_certificate_pem)

    issuer_certificate_data, issuer_password = _certificate_material(issuer_settings)
    issuer_certificate_pem = load_pkcs12_certificate(issuer_certificate_data, issuer_password)
    issuer_certificate = verify_certificate_pem(issuer_certificate_pem)
    validate_certificate_dates(issuer_certificate)
    fingerprint = certificate_fingerprint(issuer_certificate)
    trusted_senders = parse_trusted_sender_certificates(buyer_settings.trusted_sender_certificates)
    if trusted_senders.get(fingerprint) != issuer_rnc:
        frappe.throw(
            _("Autoriza en Configuración e-CF de la empresa receptora esta línea en Certificados de remitentes autorizados: {0}|{1}.").format(
                fingerprint, issuer_rnc
            )
        )

    expected_endpoints = official_dgii_endpoints("TesteCF")
    for fieldname in ("seed_url", "validate_seed_url", "receive_ecf_url", "status_url"):
        if getattr(issuer_settings, fieldname, None) != expected_endpoints[fieldname]:
            frappe.throw(_("Recarga los endpoints oficiales de TesteCF antes de ejecutar la simulación."))

    issuer_address = str(issuer_settings.issuer_address or "").strip()
    if not issuer_address:
        frappe.throw(_("Completa la dirección fiscal del emisor en Configuración e-CF."))

    receiver_url = os.environ.get("DGII_TEST_RECEIVER_URL", "").strip()
    site_host = os.environ.get("DGII_TEST_RECEIVER_SITE", "").strip() or frappe.local.site
    if not receiver_url:
        frappe.throw(_("Configura DGII_TEST_RECEIVER_URL para que el servidor pueda llamar al sitio receptor local."))
    try:
        _validate_local_receiver(receiver_url, site_host)
    except (ValueError, ProviderMockError) as error:
        frappe.throw(_(str(error)))

    unsigned_xml, invoice = build_random_ecf31(
        {
            "tax_id": issuer_rnc,
            "company_name": issuer_company.company_name,
            "address": issuer_address,
        },
        {
            "tax_id": buyer_rnc,
            "company_name": buyer.company_name,
            "address": "",
        },
        issuer_settings.income_type,
    )
    signed_xml = sign_xml(unsigned_xml, issuer_certificate_data, issuer_password)
    validate_ecf_xml(
        signed_xml,
        "31",
        invoice["encf"],
        expected_rnc_emisor=issuer_rnc,
        expected_rnc_comprador=buyer_rnc,
        expected_total=invoice["grand_total"],
    )
    verify_xml_signature(signed_xml, expected_certificate=issuer_certificate_pem)
    client = _dgii_client(issuer_settings, issuer_certificate_data, issuer_password)

    try:
        client.ensure_authenticated()
        submission = client.submit_xml(signed_xml, f"{issuer_rnc}{invoice['encf']}.xml")
    except SubmissionUncertainError as error:
        return {
            "success": False,
            "step": "DGII",
            "encf": invoice["encf"],
            "status": "Envío incierto",
            "message": str(error),
        }
    except (DGIIAPIError, ValueError, requests.RequestException) as error:
        return {"success": False, "step": "DGII", "encf": invoice["encf"], "message": str(error)}

    track_id = _value_case_insensitive(submission, "trackId")
    if not track_id:
        return {
            "success": False,
            "step": "DGII",
            "encf": invoice["encf"],
            "status": "Envío incierto",
            "message": _("DGII no devolvió TrackId; no se enviará el XML al endpoint local."),
        }

    try:
        dgii_status, status_response = poll_dgii_acceptance(client, track_id)
    except (DGIIAPIError, ValueError, requests.RequestException) as error:
        return {
            "success": False,
            "step": "Consulta DGII",
            "encf": invoice["encf"],
            "track_id": track_id,
            "message": str(error),
        }

    if dgii_status not in {"Aceptado", "Aceptado condicional"}:
        return {
            "success": False,
            "step": "Consulta DGII",
            "encf": invoice["encf"],
            "track_id": track_id,
            "status": dgii_status,
            "dgii_response": sanitize_dgii_response(status_response),
            "message": _("DGII no confirmó aceptación; el comprobante no se entregó al endpoint local."),
        }

    try:
        delivery = deliver_signed_ecf_to_local_receiver(
            receiver_url,
            site_host,
            issuer_rnc,
            buyer_rnc,
            issuer_certificate_data,
            issuer_password,
            signed_xml,
            invoice["encf"],
        )
    except (ValueError, ProviderMockError, requests.RequestException) as error:
        return {
            "success": False,
            "step": "Recepción local",
            "encf": invoice["encf"],
            "track_id": track_id,
            "status": dgii_status,
            "message": _(
                "DGII aceptó el e-CF, pero no se confirmó la entrega local. No generes otro número; revisa el registro del e-CF recibido por su e-NCF antes de reintentar. {0}"
            ).format(str(error)),
        }

    if delivery.get("estado_arecf") != "0":
        return {
            "success": False,
            "step": "Recepción local",
            "encf": invoice["encf"],
            "track_id": track_id,
            "status": dgii_status,
            "delivery": delivery,
            "message": _("DGII aceptó el e-CF, pero el sitio receptor no confirmó recepción técnica."),
        }

    try:
        received_name = find_received_ecf_document(
            frappe.db,
            issuer_rnc,
            invoice["encf"],
            buyer_rnc,
        )
    except ValueError as error:
        return {
            "success": False,
            "step": "Recepción local",
            "encf": invoice["encf"],
            "track_id": track_id,
            "status": dgii_status,
            "message": str(error),
        }
    if not received_name:
        return {
            "success": False,
            "step": "Recepción local",
            "encf": invoice["encf"],
            "track_id": track_id,
            "status": dgii_status,
            "message": _("El acuse fue correcto, pero no se localizó el registro del e-CF recibido."),
        }

    frappe.db.set_value(
        "ECF Received Document",
        received_name,
        {
            "dgii_test_track_id": str(track_id),
            "dgii_ecf_status": dgii_status,
            "dgii_ecf_status_response": json.dumps(
                sanitize_dgii_response(status_response), ensure_ascii=False, sort_keys=True
            ),
            "dgii_ecf_status_checked_at": frappe.utils.now_datetime(),
        },
        update_modified=False,
    )
    frappe.db.commit()
    return {
        "success": True,
        "encf": invoice["encf"],
        "track_id": track_id,
        "status": dgii_status,
        "received_document": received_name,
        "total": invoice["grand_total"],
        "message": _("DGII aceptó el e-CF y el sitio local confirmó su recepción técnica."),
    }


def find_received_ecf_document(db, issuer_rnc, encf, buyer_rnc, sleep=time.sleep):
    """Find the inbound record by its deterministic source key after the HTTP ack."""
    source_key = f"ECF-{normalize_tax_id(issuer_rnc)}-{encf}"
    for attempt in range(5):
        received = db.get_value(
            "ECF Received Document",
            source_key,
            ["document_kind", "encf", "rnc_emisor", "rnc_comprador"],
            as_dict=True,
        )
        if received:
            if (
                received.get("document_kind") != "e-CF recibido"
                or received.get("encf") != encf
                or normalize_tax_id(received.get("rnc_emisor")) != normalize_tax_id(issuer_rnc)
                or normalize_tax_id(received.get("rnc_comprador")) != normalize_tax_id(buyer_rnc)
            ):
                raise ValueError("La clave de origen existe, pero no corresponde al e-CF recibido esperado.")
            return source_key
        if attempt < 4:
            sleep(0.2)
    return None


def verify_certificate_pem(certificate_pem):
    from cryptography import x509

    return x509.load_pem_x509_certificate(certificate_pem)