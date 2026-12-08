import hashlib
import re
from datetime import datetime
from urllib.parse import urlencode, urlparse

from dgii_encf.dgii_encf.doctype.ecf_document.submission_policy import is_anecf_state_blocking


DEFERRED_TEMPORARY_REASONS = frozenset(
    {
        "e-CF no generado o no validado integralmente",
        "Representación impresa no disponible",
    }
)
CONSULTATION_TOKEN_PATTERN = re.compile(r"^[A-Za-z0-9_-]{43}$")
DEFERRED_CONSULTATION_METHOD = (
    "dgii_encf.dgii_encf.doctype.ecf_document.deferred_submission.get_deferred_ecf"
)


def normalize_temporary_reason(reason):
    reason = str(reason or "").strip()
    if reason not in DEFERRED_TEMPORARY_REASONS:
        raise ValueError("Selecciona un motivo temporal autorizado para el envío diferido.")
    return reason


def validate_consultation_base_url(base_url):
    base_url = str(base_url or "").strip().rstrip("/")
    parsed = urlparse(base_url)
    try:
        parsed.port
    except ValueError:
        raise ValueError(
            "La URL pública de consulta del envío diferido debe ser un origen HTTPS, sin ruta ni credenciales."
        )
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.hostname != parsed.hostname.strip()
        or parsed.username
        or parsed.password
        or parsed.path
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("La URL pública de consulta del envío diferido debe ser un origen HTTPS, sin ruta ni credenciales.")
    return base_url


def hash_consultation_token(token):
    token = str(token or "").strip()
    if not CONSULTATION_TOKEN_PATTERN.fullmatch(token):
        raise ValueError("El token de consulta no tiene un formato válido.")
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def build_deferred_consultation_url(base_url, token):
    base_url = validate_consultation_base_url(base_url)
    hash_consultation_token(token)
    query = urlencode({"token": token})
    return f"{base_url}/api/method/{DEFERRED_CONSULTATION_METHOD}?{query}"


def deferred_temporary_state(
    *,
    dgii_status,
    signed_xml,
    environment,
    deferred_submission,
    anecf_status,
    available_at,
    now,
):
    if environment != "eCF" or not _is_true(deferred_submission) or is_anecf_state_blocking(anecf_status):
        return "No disponible"
    if dgii_status == "Rechazado":
        return "Rechazado por DGII"
    if not signed_xml:
        return "Pendiente de generación"
    if dgii_status not in {"Aceptado", "Aceptado condicional"}:
        return "Pendiente de aceptación DGII"
    try:
        available_at = _as_datetime(available_at)
        now = _as_datetime(now)
    except (TypeError, ValueError):
        return "No disponible"
    if now < available_at:
        return "Disponible a partir de la fecha indicada"
    return "Disponible"


def run_generation_with_fallback(savepoint, rollback, generate, fallback):
    savepoint()
    try:
        return generate()
    except Exception as error:
        rollback()
        return fallback(error)


def _is_true(value):
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def _as_datetime(value):
    if isinstance(value, datetime):
        return value
    return datetime.fromisoformat(str(value))