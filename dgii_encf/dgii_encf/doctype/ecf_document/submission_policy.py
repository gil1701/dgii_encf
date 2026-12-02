import errno
import socket

import requests


RETRYABLE_SUBMISSION_STATUSES = frozenset({"No enviado", "Fallo de red"})
BULK_ECF_ACTIONS = frozenset({"sign_and_send", "send_signed", "sign_only"})
SALES_INVOICE_ECF_TYPES = frozenset({"31", "32", "33", "34", "44", "45", "46"})


def is_submission_allowed(status):
    return status in RETRYABLE_SUBMISSION_STATUSES


def is_manual_invoice_retry_allowed(status):
    return status == "Fallo de red"


def is_sales_invoice_auto_submission_ready(ecf_type, status, has_signed_xml):
    return str(ecf_type or "") in SALES_INVOICE_ECF_TYPES and status == "No enviado" and bool(has_signed_xml)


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