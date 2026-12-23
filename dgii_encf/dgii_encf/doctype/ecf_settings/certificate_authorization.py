import hashlib
import hmac
import re

from cryptography.x509.oid import NameOID


def certificate_subject_serial_number(certificate):
    attributes = certificate.subject.get_attributes_for_oid(NameOID.SERIAL_NUMBER)
    if len(attributes) != 1:
        raise ValueError(
            "El certificado no contiene un único SN que identifique a su titular (RNC, cédula o pasaporte)."
        )
    return normalize_certificate_holder_identifier(attributes[0].value)


def normalize_certificate_holder_identifier(value):
    identifier = re.sub(r"[\s./-]", "", str(value or "")).upper()
    if not re.fullmatch(r"[A-Z0-9]{6,20}", identifier):
        raise ValueError(
            "El identificador del titular debe tener entre 6 y 20 letras o dígitos."
        )
    return identifier


def validate_certificate_subject_identity(certificate, expected_identity):
    actual_identity = certificate_subject_serial_number(certificate)
    expected_identity = normalize_certificate_holder_identifier(expected_identity)
    if not hmac.compare_digest(actual_identity, expected_identity):
        raise ValueError(
            "El SN del certificado no coincide con la identificación declarada de su titular."
        )
    return actual_identity


def build_certificate_authorization_fingerprint(company, company_tax_id, certificate_sha256):
    company = str(company or "").strip()
    tax_id = re.sub(r"\D", "", str(company_tax_id or ""))
    certificate_sha256 = str(certificate_sha256 or "").strip().lower()
    if not company or not re.fullmatch(r"\d{9}|\d{11}", tax_id):
        return ""
    if not re.fullmatch(r"[a-f0-9]{64}", certificate_sha256):
        return ""
    context = "\0".join((company, tax_id, certificate_sha256))
    return hashlib.sha256(context.encode("utf-8")).hexdigest()


def certificate_authorization_is_current(confirmed, saved_fingerprint, current_fingerprint):
    saved_fingerprint = str(saved_fingerprint or "")
    current_fingerprint = str(current_fingerprint or "")
    return bool(
        confirmed
        and re.fullmatch(r"[a-f0-9]{64}", saved_fingerprint)
        and re.fullmatch(r"[a-f0-9]{64}", current_fingerprint)
        and hmac.compare_digest(saved_fingerprint, current_fingerprint)
    )