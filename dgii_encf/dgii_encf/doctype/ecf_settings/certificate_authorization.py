import hashlib
import hmac
import re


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