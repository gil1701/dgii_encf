DGII_API_HOST = "https://ecf.dgii.gov.do"
OFFICIAL_ENVIRONMENTS = {"TesteCF", "CerteCF", "eCF"}
RFCE_ENDPOINTS = {
    "TesteCF": "https://fc.dgii.gov.do/testecf/recepcionfc/api/recepcion/ecf",
    "CerteCF": "https://fc.dgii.gov.do/Certecf/recepcionfc/api/recepcion/ecf",
    "eCF": "https://fc.dgii.gov.do/ecf/recepcionfc/api/recepcion/ecf",
}
ANECF_ENDPOINTS = {
    "TesteCF": "https://ecf.dgii.gov.do/testecf/anulacionrangos/api/Operaciones/AnularRango",
    "eCF": "https://ecf.dgii.gov.do/eCF/anulacionrangos/api/Operaciones/AnularRango",
}
TRACK_IDS_ENDPOINTS = {
    "TesteCF": "https://ecf.dgii.gov.do/testecf/consultatrackids/api/TrackIds/Consulta",
    "eCF": "https://ecf.dgii.gov.do/ecf/consultatrackids/api/TrackIds/Consulta",
}
ECF_STATUS_ENDPOINTS = {
    "TesteCF": "https://ecf.dgii.gov.do/TesteCF/ConsultaEstado/api/consultas/estado",
    "eCF": "https://ecf.dgii.gov.do/eCF/ConsultaEstado/api/consultas/estado",
}
ENDPOINT_FIELDS = (
    "seed_url",
    "validate_seed_url",
    "receive_ecf_url",
    "receive_rfce_url",
    "cancel_ecf_url",
    "status_url",
    "ecf_status_url",
    "track_ids_url",
    "commercial_approval_url",
)


def official_dgii_endpoints(environment):
    """Build service URLs from DGII's published service documentation."""
    if environment not in OFFICIAL_ENVIRONMENTS:
        raise ValueError("Selecciona TesteCF, CerteCF o eCF para cargar URLs oficiales.")

    base_url = f"{DGII_API_HOST}/{environment}"
    endpoints = {
        "seed_url": f"{base_url}/Autenticacion/api/Autenticacion/Semilla",
        "validate_seed_url": f"{base_url}/Autenticacion/api/Autenticacion/ValidarSemilla",
        "receive_ecf_url": f"{base_url}/Recepcion/api/FacturasElectronicas",
        "receive_rfce_url": RFCE_ENDPOINTS[environment],
        "status_url": f"{base_url}/ConsultaResultado/api/Consultas/Estado",
        "commercial_approval_url": f"{base_url}/AprobacionComercial/api/aprobacioncomercial",
    }
    if environment in ECF_STATUS_ENDPOINTS:
        endpoints["ecf_status_url"] = ECF_STATUS_ENDPOINTS[environment]
    if environment in TRACK_IDS_ENDPOINTS:
        endpoints["track_ids_url"] = TRACK_IDS_ENDPOINTS[environment]
    if environment in ANECF_ENDPOINTS:
        endpoints["cancel_ecf_url"] = ANECF_ENDPOINTS[environment]
    return endpoints


def apply_official_dgii_endpoints(settings, environment):
    endpoints = official_dgii_endpoints(environment)
    if environment == "CerteCF":
        stale_status_url = f"{DGII_API_HOST}/CerteCF/ConsultaEstado/api/consultas/estado"
        configured_status_url = str(settings.get("ecf_status_url") or "").rstrip("/")
        if configured_status_url.casefold() == stale_status_url.casefold():
            settings.set("ecf_status_url", None)
    for fieldname, endpoint in endpoints.items():
        settings.set(fieldname, endpoint)
    return endpoints


def clear_stale_dgii_endpoints(settings, previous):
    if not previous or previous.environment == settings.environment:
        return
    for fieldname in ENDPOINT_FIELDS:
        if settings.get(fieldname) == previous.get(fieldname):
            settings.set(fieldname, None)