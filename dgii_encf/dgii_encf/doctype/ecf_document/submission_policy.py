import errno
import hashlib
import socket
from datetime import datetime, time, timedelta

import requests


RETRYABLE_SUBMISSION_STATUSES = frozenset({"No enviado", "Fallo de red"})
BULK_ECF_ACTIONS = frozenset({"sign_and_send", "send_signed", "sign_only"})
SALES_INVOICE_ECF_TYPES = frozenset({"31", "32", "33", "34", "44", "45", "46"})
PURCHASE_INVOICE_ECF_TYPES = frozenset({"34", "41", "47"})
MINOR_EXPENSE_ECF_TYPES = frozenset({"43"})
STATUS_CHECK_BACKOFF_MINUTES = (1, 2, 4, 8, 16, 32, 60)
SUBMISSION_RETRY_BACKOFF_MINUTES = (1, 2, 4, 8, 16, 32, 60)
MAX_AUTOMATIC_STATUS_CHECKS = 24
MAX_AUTOMATIC_SUBMISSION_RETRIES = 10
MAX_STATUS_CHECKS_PER_RUN = 10
MAX_STATUS_CHECK_BACKOFF_MINUTES = 24 * 60
DEFERRED_SUBMISSION_ECF_TYPES = frozenset({"31", "32", "33", "34", "44", "45", "46"})
DEFERRED_RI_STATUSES = frozenset(
    {
        "No enviado",
        "Envío en curso",
        "Fallo de red",
        "Enviado",
        "En proceso",
        "No encontrado",
        "Envío incierto",
        "Aceptado",
        "Aceptado condicional",
    }
)
ANECF_UNCERTAIN_STATUSES = frozenset(
    {"Preparada", "Anulando", "Anulación confirmada", "Rechazada", "Resultado parcial", "Resultado incierto"}
)


def is_submission_allowed(status):
    return status in RETRYABLE_SUBMISSION_STATUSES


def is_manual_invoice_retry_allowed(status):
    return status == "Fallo de red"


def is_sales_invoice_auto_submission_ready(ecf_type, status, has_signed_xml, deferred_submission=False):
    return (
        not deferred_submission
        and str(ecf_type or "") in SALES_INVOICE_ECF_TYPES
        and status == "No enviado"
        and bool(has_signed_xml)
    )


def is_purchase_invoice_auto_submission_ready(ecf_type, status, has_signed_xml):
    return (
        str(ecf_type or "") in PURCHASE_INVOICE_ECF_TYPES
        and status == "No enviado"
        and bool(has_signed_xml)
    )


def is_minor_expense_auto_submission_ready(ecf_type, status, has_signed_xml):
    return (
        str(ecf_type or "") in MINOR_EXPENSE_ECF_TYPES
        and status == "No enviado"
        and bool(has_signed_xml)
    )


def status_check_backoff_minutes(attempt, repeated_state_count=0):
    try:
        attempt = max(int(attempt or 1), 1)
    except (TypeError, ValueError):
        attempt = 1
    base_minutes = STATUS_CHECK_BACKOFF_MINUTES[
        min(attempt - 1, len(STATUS_CHECK_BACKOFF_MINUTES) - 1)
    ]
    try:
        repeated_state_count = max(int(repeated_state_count or 0), 0)
    except (TypeError, ValueError):
        repeated_state_count = 0
    return min(
        base_minutes * (2**repeated_state_count),
        MAX_STATUS_CHECK_BACKOFF_MINUTES,
    )


def submission_retry_backoff_minutes(attempt):
    try:
        attempt = max(int(attempt or 1), 1)
    except (TypeError, ValueError):
        attempt = 1
    return SUBMISSION_RETRY_BACKOFF_MINUTES[
        min(attempt - 1, len(SUBMISSION_RETRY_BACKOFF_MINUTES) - 1)
    ]


def is_anecf_state_blocking(status):
    return status in ANECF_UNCERTAIN_STATUSES


def is_contingency_ri_allowed(status, has_signed_xml, environment, anecf_status=None):
    return (
        status == "Fallo de red"
        and bool(has_signed_xml)
        and environment == "eCF"
        and not is_anecf_state_blocking(anecf_status)
    )


def validate_deferred_submission(requested, ecf_type, environment, authorized):
    requested = str(requested or "").strip().lower() in {"1", "true", "yes", "on"}
    if not requested:
        return False
    authorized = str(authorized or "").strip().lower() in {"1", "true", "yes", "on"}
    if not authorized:
        raise ValueError("La modalidad de envío diferido requiere autorización previa de DGII registrada en Configuración e-CF.")
    if environment != "eCF":
        raise ValueError("El envío diferido solo puede usarse en producción después de la autorización de DGII.")
    if str(ecf_type or "") not in DEFERRED_SUBMISSION_ECF_TYPES:
        raise ValueError(f"El e-CF {ecf_type or '(vacío)'} no admite el indicador de envío diferido en su XSD DGII.")
    return True


def is_deferred_submission_ri_allowed(status, has_signed_xml, environment, deferred_submission, anecf_status=None):
    return (
        deferred_submission
        and status in DEFERRED_RI_STATUSES
        and bool(has_signed_xml)
        and environment == "eCF"
        and not is_anecf_state_blocking(anecf_status)
    )


def deferred_submission_deadline(posting_date, posting_time, authorized_hours):
    try:
        authorized_hours = int(authorized_hours or 24)
        issue_date = datetime.fromisoformat(str(posting_date)).date()
        issue_time = time.fromisoformat(str(posting_time or "00:00:00"))
    except (TypeError, ValueError) as error:
        raise ValueError("La fecha u hora de la operación no permite calcular el plazo de envío diferido.") from error
    if authorized_hours not in {24, 96}:
        raise ValueError("El plazo autorizado de envío diferido debe ser 24 horas o 96 horas para aerolíneas.")
    return datetime.combine(issue_date, issue_time) + timedelta(hours=authorized_hours)


def deferred_submission_deadline_status(deadline, now):
    if not deadline:
        return "No aplica"
    try:
        deadline = deadline if isinstance(deadline, datetime) else datetime.fromisoformat(str(deadline))
        now = now if isinstance(now, datetime) else datetime.fromisoformat(str(now))
    except (TypeError, ValueError):
        return "No aplica"
    return "Plazo excedido" if now > deadline else "Dentro del plazo"


def recovery_deadline_status(deadline, current_time):
    if not deadline:
        return "Sin ventana de recuperación"
    return "Plazo excedido" if current_time > deadline else "Dentro del plazo"


def recovery_retry_is_allowed(deadline, current_time):
    if not deadline or not current_time:
        return False
    try:
        deadline = deadline if isinstance(deadline, datetime) else datetime.fromisoformat(str(deadline))
        current_time = (
            current_time
            if isinstance(current_time, datetime)
            else datetime.fromisoformat(str(current_time))
        )
        return current_time <= deadline
    except (TypeError, ValueError):
        return False


def should_escalate_status_checks(attempts):
    try:
        return int(attempts or 0) >= MAX_AUTOMATIC_STATUS_CHECKS
    except (TypeError, ValueError):
        return False


def should_escalate_submission_retry(attempts):
    try:
        return int(attempts or 0) >= MAX_AUTOMATIC_SUBMISSION_RETRIES
    except (TypeError, ValueError):
        return False


def build_submission_idempotency_key(environment, issuer_rnc, encf):
    identity = f"{environment}|{issuer_rnc}|{encf}"
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()


def validate_submission_payload_hash(expected_hash, xml_content):
    payload = xml_content if isinstance(xml_content, bytes) else str(xml_content).encode("utf-8")
    payload_hash = hashlib.sha256(payload).hexdigest()
    if expected_hash and expected_hash != payload_hash:
        raise ValueError("El XML firmado cambió después del primer intento; se bloquea el reenvío para evitar duplicados.")
    return payload_hash


def is_definite_connection_failure(error):
    """Return true only when the connection failed before a request could be delivered."""
    if isinstance(error, requests.exceptions.ConnectTimeout):
        return True
    if not isinstance(error, requests.exceptions.ConnectionError):
        return False

    pending = [error]
    visited = set()
    safe_error_names = {"NewConnectionError", "NameResolutionError", "ConnectTimeoutError"}
    safe_errnos = {
        errno.EADDRNOTAVAIL,
        errno.ECONNREFUSED,
        errno.EHOSTUNREACH,
        errno.ENETDOWN,
        errno.ENETUNREACH,
        errno.ETIMEDOUT,
    }

    while pending:
        current = pending.pop()
        if id(current) in visited:
            continue
        visited.add(id(current))

        if isinstance(current, socket.gaierror) or type(current).__name__ in safe_error_names:
            return True
        if isinstance(current, OSError) and current.errno in safe_errnos:
            return True

        pending.extend(
            nested
            for nested in (
                getattr(current, "reason", None),
                getattr(current, "__cause__", None),
                getattr(current, "__context__", None),
                *getattr(current, "args", ()),
            )
            if isinstance(nested, BaseException)
        )

    return False


def is_bulk_candidate(action, has_generated_xml, has_signed_xml, status):
    if action not in BULK_ECF_ACTIONS or not has_generated_xml or not is_submission_allowed(status):
        return False
    if action in {"sign_and_send", "sign_only"}:
        return not has_signed_xml
    return bool(has_signed_xml)