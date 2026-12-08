import errno
import hashlib
import socket

import requests


RETRYABLE_SUBMISSION_STATUSES = frozenset({"No enviado", "Fallo de red"})
BULK_ECF_ACTIONS = frozenset({"sign_and_send", "send_signed", "sign_only"})
SALES_INVOICE_ECF_TYPES = frozenset({"31", "32", "33", "34", "44", "45", "46"})
STATUS_CHECK_BACKOFF_MINUTES = (1, 2, 4, 8, 16, 32, 60)
SUBMISSION_RETRY_BACKOFF_MINUTES = (1, 2, 4, 8, 16, 32, 60)
ANECF_UNCERTAIN_STATUSES = frozenset(
    {"Preparada", "Anulando", "Anulación confirmada", "Rechazada", "Resultado parcial", "Resultado incierto"}
)


def is_submission_allowed(status):
    return status in RETRYABLE_SUBMISSION_STATUSES


def is_manual_invoice_retry_allowed(status):
    return status == "Fallo de red"


def is_sales_invoice_auto_submission_ready(ecf_type, status, has_signed_xml):
    return str(ecf_type or "") in SALES_INVOICE_ECF_TYPES and status == "No enviado" and bool(has_signed_xml)


def status_check_backoff_minutes(attempt):
    try:
        attempt = max(int(attempt or 1), 1)
    except (TypeError, ValueError):
        attempt = 1
    return STATUS_CHECK_BACKOFF_MINUTES[min(attempt - 1, len(STATUS_CHECK_BACKOFF_MINUTES) - 1)]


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


def recovery_deadline_status(deadline, current_time):
    if not deadline:
        return "Sin ventana de recuperación"
    return "Plazo excedido" if current_time > deadline else "Dentro del plazo"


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