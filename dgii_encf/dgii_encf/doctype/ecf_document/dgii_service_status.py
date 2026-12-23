import unicodedata

from dgii_encf.dgii_encf.doctype.ecf_document.dgii_client import get_http_session


SERVICE_STATUS_URL = "https://statusecf.dgii.gov.do/api/EstatusServicios/ObtenerEstatus"
SERVICE_STATUS_TIMEOUT_SECONDS = 10
ENVIRONMENT_NAMES = {
    "TesteCF": {"1", "precertificacion", "testecf"},
    "CerteCF": {"3", "certificacion", "certecf"},
    "eCF": {"2", "ecf", "produccion", "production"},
}
AVAILABLE_STATUSES = {"disponible", "available"}
UNAVAILABLE_STATUSES = {"nodisponible", "unavailable", "indisponible", "maintenance", "enmantenimiento"}
RFCE_SERVICE_MARKERS = ("rfce", "resumen", "facturaconsumo", "recepcionfc")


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

    if callable(rate_limiter):
        rate_limiter(SERVICE_STATUS_URL)
    response = get_http_session().get(
        SERVICE_STATUS_URL,
        headers={"Accept": "application/json", "Authorization": f"ApiKey {api_key}"},
        timeout=timeout,
        allow_redirects=False,
    )
    response.raise_for_status()
    payload = response.json()
    return reception_is_available(payload, environment, rfce=rfce)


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


def _normalized_value(item, *keys):
    normalized_keys = {key.casefold() for key in keys}
    value = next((value for name, value in item.items() if str(name).casefold() in normalized_keys), "")
    normalized = unicodedata.normalize("NFKD", str(value or ""))
    without_accents = "".join(character for character in normalized if not unicodedata.combining(character))
    return "".join(character for character in without_accents.casefold() if character.isalnum())