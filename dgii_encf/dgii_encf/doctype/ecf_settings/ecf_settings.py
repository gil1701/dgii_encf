import json
from urllib.parse import urlparse

import frappe
from frappe import _
from frappe.contacts.doctype.address.address import get_default_address
from frappe.model.document import Document
from frappe.utils.password import set_encrypted_password
import requests
from cryptography import x509
from cryptography.hazmat.primitives import hashes

from dgii_encf.dgii_encf.doctype.ecf_settings.dgii_endpoints import (
    apply_official_dgii_endpoints,
    clear_stale_dgii_endpoints,
    ENDPOINT_FIELDS,
    OFFICIAL_ENVIRONMENTS,
    official_dgii_endpoints,
)
from dgii_encf.dgii_encf.doctype.ecf_settings.certificate_authorization import (
    build_certificate_authorization_fingerprint,
    certificate_authorization_is_current,
)
from dgii_encf.dgii_encf.inbound_services import parse_trusted_sender_certificates
from dgii_encf.dgii_encf.doctype.ecf_document.company_address import (
    company_address_text,
    populate_issuer_address,
)
from dgii_encf.dgii_encf.doctype.ecf_document.deferred_submission_policy import (
    validate_consultation_base_url,
)
from dgii_encf.dgii_encf.doctype.ecf_settings.feature_control import (
    electronic_invoicing_enabled,
    is_electronic_invoicing_enabled,
    lock_electronic_invoicing_enabled,
    validate_electronic_invoicing_transition,
)
from dgii_encf.dgii_fiscal_reports.payment_entries import validate_payment_accounts
from dgii_encf.dgii_fiscal_reports.payment_withholding import (
    ensure_withholding_accounts_for_settings,
    validate_payment_withholding_accounts,
)


class ECFSettings(Document):
    def on_trash(self):
        frappe.throw(
            _("No se puede eliminar la configuración e-CF; consérvala para mantener el historial y las secuencias."),
            frappe.ValidationError,
        )

    def onload(self):
        if self.company and frappe.has_permission("Company", "read", self.company):
            self._populate_issuer_address()

    def validate(self):
        self._populate_issuer_address()
        self._validate_electronic_invoicing_toggle()
        validate_payment_accounts(self)
        validate_payment_withholding_accounts(self)
        previous = self.get_doc_before_save()
        self._validate_production_certificate_authorization(previous)
        if self.environment != "eCF":
            self.dgii_deferred_submission_authorized = 0
        if self.dgii_deferred_submission_authorized:
            if str(self.dgii_deferred_submission_deadline_hours or "24") not in {"24", "96"}:
                frappe.throw(
                    _("El plazo autorizado de envío diferido debe ser 24 horas o 96 horas para aerolíneas."),
                    frappe.ValidationError,
                )
            try:
                self.deferred_submission_public_base_url = validate_consultation_base_url(
                    self.deferred_submission_public_base_url
                )
            except ValueError as error:
                frappe.throw(_(str(error)), frappe.ValidationError)
        else:
            self.dgii_deferred_submission_deadline_hours = "24"
        if (
            self.environment == "eCF"
            and self.certificate_file
            and not self.dgii_certificate_authorization_confirmed
            and self.electronic_invoicing_enabled
        ):
            frappe.throw(
                _(
                    "Confirma la verificación en DGII del certificado y del representante antes de habilitarlo en producción."
                ),
                frappe.ValidationError,
            )
        if previous and previous.environment != self.environment:
            self.dgii_service_status = "No consultado"
            self.dgii_service_status_checked_at = None
            self.dgii_service_unavailable_since = None
            self.dgii_recovery_started_at = None
            self.dgii_recovery_deadline_at = None
            self.dgii_recovery_status = "Sin ventana de recuperación"
        clear_stale_dgii_endpoints(self, previous)

        try:
            parse_trusted_sender_certificates(self.trusted_sender_certificates)
        except ValueError as error:
            frappe.throw(_(str(error)), frappe.ValidationError)

        if self.environment in OFFICIAL_ENVIRONMENTS:
            apply_official_dgii_endpoints(self, self.environment)

        if self.environment == "eCF" and not self.allow_production:
            frappe.throw(
                _("Confirma explícitamente el uso del ambiente de producción antes de guardar estas URLs."),
                frappe.ValidationError,
            )

        for fieldname in ENDPOINT_FIELDS:
            endpoint = (self.get(fieldname) or "").strip()
            if not endpoint:
                continue
            parsed = urlparse(endpoint)
            if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                frappe.throw(_("{0} debe ser una URL HTTP o HTTPS completa.").format(fieldname), frappe.ValidationError)
            if self.environment == "eCF" and parsed.scheme != "https":
                frappe.throw(_("Las conexiones a producción DGII deben usar HTTPS."), frappe.ValidationError)
            if parsed.scheme == "http" and self.environment != "Local/Personalizado":
                frappe.throw(
                    _("Solo se permite HTTP en el ambiente Local/Personalizado para pruebas en localhost."),
                    frappe.ValidationError,
                )
            if parsed.scheme == "http" and parsed.hostname not in {"localhost", "127.0.0.1", "::1", "dgii-mock"}:
                frappe.throw(
                    _("Las URLs HTTP locales solo pueden apuntar a localhost o al servicio dgii-mock."),
                    frappe.ValidationError,
                )

        if self.timeout_seconds and not 1 <= int(self.timeout_seconds) <= 120:
            frappe.throw(_("El tiempo de espera debe estar entre 1 y 120 segundos."), frappe.ValidationError)

        if self.certificate_file:
            file_name = frappe.db.get_value("File", {"file_url": self.certificate_file}, "name")
            if not file_name:
                frappe.throw(_("No se encontró el archivo PKCS#12 adjunto."))
            certificate_file = frappe.get_doc("File", file_name)
            if not certificate_file.is_private:
                certificate_file.is_private = 1
                certificate_file.save(ignore_permissions=True)

    def on_update(self):
        ensure_withholding_accounts_for_settings(self)

    def _populate_issuer_address(self):
        populate_issuer_address(
            self,
            lambda company_name: frappe.get_cached_doc("Company", company_name),
            get_default_address,
            lambda address_name: frappe.get_cached_doc("Address", address_name),
        )

    def _validate_production_certificate_authorization(self, previous):
        if self.environment != "eCF":
            self.dgii_certificate_authorization_confirmed = 0
            self.dgii_certificate_authorization_fingerprint = ""
            return
        if not self.certificate_file or not self.dgii_certificate_authorization_confirmed:
            self.dgii_certificate_authorization_fingerprint = ""
            return

        current_fingerprint = production_certificate_authorization_fingerprint(self)
        previous_confirmed = bool(previous and previous.dgii_certificate_authorization_confirmed)
        previous_fingerprint = (
            previous.get("dgii_certificate_authorization_fingerprint") if previous else ""
        )
        if previous_confirmed and not certificate_authorization_is_current(
            previous_confirmed, previous_fingerprint, current_fingerprint
        ):
            self.dgii_certificate_authorization_confirmed = 0
            self.dgii_certificate_authorization_fingerprint = ""
            return
        self.dgii_certificate_authorization_fingerprint = current_fingerprint

    def _validate_electronic_invoicing_toggle(self):
        previous = self.get_doc_before_save()
        if not previous:
            return

        previously_enabled = electronic_invoicing_enabled(previous.get("electronic_invoicing_enabled"))
        requested_enabled = electronic_invoicing_enabled(self.get("electronic_invoicing_enabled"))
        if previously_enabled == requested_enabled:
            return

        current_enabled = lock_electronic_invoicing_enabled(self.company)
        if current_enabled != previously_enabled:
            frappe.throw(
                _("El estado de facturación electrónica cambió en otra sesión. Recarga la configuración e intenta nuevamente."),
                frappe.ValidationError,
            )
        validate_electronic_invoicing_transition(self.company, current_enabled, requested_enabled)


def production_certificate_authorization_fingerprint(settings):
    if not settings.certificate_file:
        return ""
    file_name = frappe.db.get_value("File", {"file_url": settings.certificate_file}, "name")
    if not file_name:
        frappe.throw(_("No se encontró el archivo PKCS#12 adjunto."), frappe.ValidationError)
    certificate_file = frappe.get_doc("File", file_name)
    if not certificate_file.is_private:
        certificate_file.is_private = 1
        certificate_file.save(ignore_permissions=True)
    password = settings.get_password("certificate_password", raise_exception=False)
    if password is None:
        frappe.throw(_("Configura la contraseña del certificado en ECF Settings."), frappe.ValidationError)

    from dgii_encf.dgii_encf.doctype.ecf_document.signing import load_pkcs12_certificate

    try:
        p12_content = certificate_file.get_content()
        if isinstance(p12_content, str):
            p12_content = p12_content.encode("utf-8")
        certificate_pem = load_pkcs12_certificate(p12_content, password)
        certificate = x509.load_pem_x509_certificate(certificate_pem)
    except (TypeError, ValueError) as error:
        frappe.throw(_(str(error)), frappe.ValidationError)

    company_tax_id = frappe.db.get_value("Company", settings.company, "tax_id") or ""
    certificate_sha256 = certificate.fingerprint(hashes.SHA256()).hex()
    fingerprint = build_certificate_authorization_fingerprint(
        settings.company, company_tax_id, certificate_sha256
    )
    if not fingerprint:
        frappe.throw(
            _("La empresa requiere un RNC de 9 dígitos o una cédula de 11 dígitos para autorizar el certificado."),
            frappe.ValidationError,
        )
    return fingerprint


@frappe.whitelist()
def get_company_issuer_address(company_name):
    if not company_name:
        return ""
    if not frappe.has_permission("Company", "read", company_name):
        frappe.throw(_("No tienes permiso para consultar la empresa seleccionada."), frappe.PermissionError)

    company = frappe.get_cached_doc("Company", company_name)
    return company_address_text(
        company,
        get_default_address,
        lambda address_name: frappe.get_cached_doc("Address", address_name),
    )[:100]


@frappe.whitelist()
def get_official_service_urls(environment):
    try:
        return official_dgii_endpoints(environment)
    except ValueError as error:
        frappe.throw(_(str(error)), frappe.ValidationError)


@frappe.whitelist()
def get_electronic_invoicing_status(company=None):
    return {"enabled": is_electronic_invoicing_enabled(company)}


@frappe.whitelist()
def set_electronic_invoicing_status(settings_name, enabled):
    settings = frappe.get_doc("ECF Settings", settings_name)
    settings.check_permission("write")
    enabled = electronic_invoicing_enabled(enabled)
    settings_rows = frappe.db.sql(
        "SELECT electronic_invoicing_enabled FROM `tabECF Settings` WHERE name = %s FOR UPDATE",
        (settings_name,),
        as_dict=True,
    )
    currently_enabled = electronic_invoicing_enabled(
        settings_rows[0].electronic_invoicing_enabled if settings_rows else None
    )
    validate_electronic_invoicing_transition(settings.company, currently_enabled, enabled)
    settings.db_set("electronic_invoicing_enabled", int(enabled), update_modified=True)
    return {
        "enabled": enabled,
        "message": _(
            "La facturación electrónica está activa para {0}."
            if enabled
            else "La facturación electrónica está pausada para {0}; las facturas seguirán el flujo normal de ERPNext."
        ).format(settings.company),
    }


@frappe.whitelist()
def test_dgii_connection(name):
    settings = frappe.get_doc("ECF Settings", name)
    settings.check_permission("write")
    from dgii_encf.dgii_encf.doctype.ecf_settings.feature_control import ensure_electronic_invoicing_enabled

    ensure_electronic_invoicing_enabled(settings.company)
    if settings.environment == "eCF":
        frappe.throw(_("La prueba de autenticación no se habilita para producción."), frappe.ValidationError)

    from dgii_encf.dgii_encf.doctype.ecf_document.dgii_client import DGIIAPIError
    from dgii_encf.dgii_encf.doctype.ecf_document.ecf_document import _certificate_material, _dgii_client

    try:
        p12_content, password = _certificate_material(settings)
        client = _dgii_client(settings, p12_content, password)
        response = client.authenticate()
    except DGIIAPIError as error:
        _save_auth_response(settings, error.response_data)
        return {"success": False, "message": str(error)}
    except (ValueError, requests.exceptions.RequestException) as error:
        _save_auth_response(settings, {"error": str(error)})
        return {"success": False, "message": str(error)}

    expires = next(
        (value for key, value in response.items() if str(key).casefold() == "expira"),
        None,
    )
    return {
        "success": True,
        "message": _("Autenticación completada. El token se guardó cifrado en ECF Settings."),
        "expires": expires,
    }


@frappe.whitelist()
def simulate_test_ecf31(settings_name, buyer_company):
    settings = frappe.get_doc("ECF Settings", settings_name)
    settings.check_permission("write")
    from dgii_encf.dgii_encf.doctype.ecf_settings.feature_control import ensure_electronic_invoicing_enabled

    ensure_electronic_invoicing_enabled(settings.company)
    from dgii_encf.dgii_encf.test_ecf_simulator import simulate_test_ecf31 as run_simulation

    return run_simulation(settings_name, buyer_company)


def _save_auth_response(settings, response):
    response = response if isinstance(response, dict) else {"response": response}
    token = _value_case_insensitive(response, "token")
    if token:
        set_encrypted_password(settings.doctype, settings.name, str(token), fieldname="dgii_access_token")
        expires = _value_case_insensitive(response, "expira")
        settings.db_set("dgii_token_expires_at", str(expires or ""), update_modified=False)
        settings.db_set("dgii_token_environment", settings.environment, update_modified=False)

    from dgii_encf.dgii_encf.doctype.ecf_document.dgii_client import sanitize_dgii_response

    safe_response = sanitize_dgii_response(response)
    settings.db_set(
        "dgii_auth_response",
        json.dumps(safe_response, ensure_ascii=False, sort_keys=True),
        update_modified=False,
    )


def _value_case_insensitive(mapping, key):
    for candidate, value in mapping.items():
        if str(candidate).casefold() == key.casefold():
            return value
    return None