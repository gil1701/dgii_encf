import unicodedata

from dgii_encf.dgii_encf.doctype.ecf_document.dgii_client import get_http_session


SERVICE_STATUS_URL = "https://statusecf.dgii.gov.do/api/EstatusServicios/ObtenerEstatus"
MAINTENANCE_WINDOWS_URL = "https://statusecf.dgii.gov.do/api/EstatusServicios/ObtenerVentanasMantenimiento"
VERIFY_STATE_URL = "https://statusecf.dgii.gov.do/api/EstatusServicios/VerificarEstado"
SERVICE_STATUS_TIMEOUT_SECONDS = 10
ENVIRONMENT_CODES = {
    "TesteCF": 1,
    "eCF": 2,
    "CerteCF": 3,
}
ENVIRONMENT_NAMES = {
    "TesteCF": {"1", "precertificacion", "testecf"},
    "CerteCF": {"3", "certificacion", "certecf"},
    "eCF": {"2", "ecf", "produccion", "production"},
}
AVAILABLE_STATUSES = {"disponible", "available"}
UNAVAILABLE_STATUSES = {"nodisponible", "unavailable", "indisponible", "maintenance", "enmantenimiento"}
RFCE_SERVICE_MARKERS = ("rfce", "resumen", "facturaconsumo", "recepcionfc")


def _get_status_json(
    url,
    api_key,
    params=None,
    timeout=SERVICE_STATUS_TIMEOUT_SECONDS,
    rate_limiter=None,
):
    api_key = str(api_key or "").strip()
    if not api_key:
        raise ValueError("Configura la API Key del servicio de estatus DGII para consultar su disponibilidad.")

    if callable(rate_limiter):
        rate_limiter(url)
    request_kwargs = {
        "headers": {"Accept": "application/json", "Authorization": f"ApiKey {api_key}"},
        "timeout": timeout,
        "allow_redirects": False,
    }
    if params is not None:
        request_kwargs["params"] = params
    response = get_http_session().get(url, **request_kwargs)
    response.raise_for_status()
    return response.json()


def query_reception_availability(
    api_key,
    environment,
    rfce=False,
    timeout=SERVICE_STATUS_TIMEOUT_SECONDS,
    rate_limiter=None,
):
    api_key = str(api_key or "").strip()
    if not api_key:
        raise ValueError("Configura la API Key del servicio de estatus DGII para reintentar envíos automáticamente.")
    if environment not in ENVIRONMENT_NAMES:
        raise ValueError("El ambiente DGII no permite consultar la disponibilidad de recepción.")

    payload = _get_status_json(
        SERVICE_STATUS_URL,
        api_key,
        timeout=timeout,
        rate_limiter=rate_limiter,
    )
    return reception_is_available(payload, environment, rfce=rfce)


def query_maintenance_windows(
    api_key,
    environment=None,
    timeout=SERVICE_STATUS_TIMEOUT_SECONDS,
    rate_limiter=None,
):
    if environment is not None and environment not in ENVIRONMENT_NAMES:
        raise ValueError("El ambiente DGII no es válido para consultar ventanas de mantenimiento.")

    payload = _get_status_json(
        MAINTENANCE_WINDOWS_URL,
        api_key,
        timeout=timeout,
        rate_limiter=rate_limiter,
    )
    return parse_maintenance_windows(payload, environment=environment)


def parse_maintenance_windows(payload, environment=None):
    if not isinstance(payload, dict):
        return []
    raw_windows = next(
        (value for key, value in payload.items() if str(key).casefold() == "ventanamantenimientos"),
        None,
    )
    if not isinstance(raw_windows, list):
        return []

    environment_names = ENVIRONMENT_NAMES.get(environment) if environment is not None else None
    windows = []
    for item in raw_windows:
        if not isinstance(item, dict):
            continue
        item_environment = _raw_value(item, "ambiente", "environment")
        normalized_environment = _normalized_text(item_environment)
        if environment_names and normalized_environment not in environment_names:
            continue
        raw_days = _raw_value(item, "dias", "days")
        days = [str(day).strip() for day in raw_days if str(day).strip()] if isinstance(raw_days, list) else []
        windows.append(
            {
                "environment": str(item_environment or "").strip(),
                "start_time": str(_raw_value(item, "horaInicio", "start_time") or "").strip(),
                "end_time": str(_raw_value(item, "horaFin", "end_time") or "").strip(),
                "days": days,
            }
        )
    return windows


def query_service_state(
    api_key,
    environment=None,
    timeout=SERVICE_STATUS_TIMEOUT_SECONDS,
    rate_limiter=None,
):
    params = None
    if environment is not None:
        if environment not in ENVIRONMENT_CODES:
            raise ValueError("El ambiente DGII no es válido para verificar el estado del servicio.")
        params = {"ambiente": ENVIRONMENT_CODES[environment]}

    payload = _get_status_json(
        VERIFY_STATE_URL,
        api_key,
        params=params,
        timeout=timeout,
        rate_limiter=rate_limiter,
    )
    return parse_service_state(payload)


def parse_service_state(payload):
    if not isinstance(payload, dict):
        return None
    status = _normalized_value(payload, "estado", "estatus", "status")
    if status in AVAILABLE_STATUSES:
        return True
    if status in UNAVAILABLE_STATUSES:
        return False
    return None


def reception_is_available(payload, environment, rfce=False):
    environment_names = ENVIRONMENT_NAMES.get(environment)
    if not environment_names or not isinstance(payload, list):
        return None

    matches = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        service = _normalized_value(item, "servicio", "nombreServicio", "nombre", "service", "name")
        status = _normalized_value(item, "estatus", "estado", "status")
        service_environment = _normalized_value(item, "ambiente", "environment")
        if service_environment not in environment_names or not _is_reception_service(service):
            continue
        matches.append((service, status))

    specialized = [
        status
        for service, status in matches
        if any(marker in service for marker in RFCE_SERVICE_MARKERS)
    ]
    if rfce and specialized:
        statuses = specialized
    else:
        statuses = [
            status
            for service, status in matches
            if not any(marker in service for marker in RFCE_SERVICE_MARKERS)
        ]
        if rfce and not statuses:
            statuses = specialized

    if not statuses:
        return None
    if all(status in AVAILABLE_STATUSES for status in statuses):
        return True
    if any(status in UNAVAILABLE_STATUSES for status in statuses):
        return False
    return None


def _is_reception_service(service):
    return service.startswith("recepcion") or any(marker in service for marker in RFCE_SERVICE_MARKERS)


def _raw_value(item, *keys):
    normalized_keys = {key.casefold() for key in keys}
    return next((value for name, value in item.items() if str(name).casefold() in normalized_keys), "")


def _normalized_text(value):
    normalized = unicodedata.normalize("NFKD", str(value or ""))
    without_accents = "".join(character for character in normalized if not unicodedata.combining(character))
    return "".join(character for character in without_accents.casefold() if character.isalnum())


def _normalized_value(item, *keys):
    return _normalized_text(_raw_value(item, *keys))