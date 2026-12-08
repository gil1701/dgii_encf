import ipaddress
import re
from urllib.parse import urlsplit, urlunsplit


DIRECTORY_ROOTS = {
    "TesteCF": "https://ecf.dgii.gov.do/testecf/consultadirectorio",
    "eCF": "https://ecf.dgii.gov.do/eCF/ConsultaDirectorio",
}
DIRECTORY_LOOKUP_PATH = "/api/Consultas/ObtenerDirectorioPorRnc"
RECIPIENT_RECEPTION_PATH = "/fe/recepcion/api/ecf"
RECIPIENT_AUTH_SEED_PATH = "/fe/autenticacion/api/semilla"
RECIPIENT_AUTH_VALIDATE_PATH = "/fe/autenticacion/api/validacioncertificado"


def directory_lookup_url(environment):
    try:
        root = DIRECTORY_ROOTS[environment]
    except KeyError as error:
        raise ValueError("El directorio DGII solo está disponible en ambientes oficiales.") from error
    return f"{root}{DIRECTORY_LOOKUP_PATH}"


def normalize_directory_entry(payload, requested_rnc):
    """Normalize the DGII directory response and verify it belongs to the requested RNC."""
    expected_rnc = normalize_rnc(requested_rnc)
    if not re.fullmatch(r"\d{9}|\d{11}", expected_rnc):
        raise ValueError("El RNC comprador debe contener 9 u 11 dígitos para consultar el directorio DGII.")
    records = _directory_records(payload)
    if not records:
        return None

    matches = []
    for record in records:
        values = _casefold_keys(record)
        record_rnc = normalize_rnc(_first_value(values, "rnc", "rncemisor"))
        if record_rnc == expected_rnc:
            matches.append(values)
    if not matches:
        raise ValueError("El RNC devuelto por el directorio DGII no coincide con el comprador consultado.")
    if len(matches) != 1:
        raise ValueError("DGII devolvió más de un registro para el mismo RNC comprador.")

    match = matches[0]
    legal_name = str(
        _first_value(match, "nombre", "razonsocial", "razonsocialemisor", "nombreemisor") or ""
    ).strip()
    if not legal_name:
        raise ValueError("El directorio DGII no devolvió la razón social del emisor electrónico.")
    reception_url = _validate_service_url(
        _first_value(match, "urlrecepcion", "url_recepcion"), "recepción"
    )
    return {
        "legal_name": legal_name,
        "rnc": expected_rnc,
        "reception_url": reception_url,
        "commercial_approval_url": _validate_optional_service_url(
            _first_value(match, "urlaceptacion", "url_aprobacion", "urlaprobacion"),
            "aprobación comercial",
        ),
        "authentication_url": _validate_optional_service_url(
            _first_value(match, "urlopcional", "urlautenticacion", "url_autenticacion"), "autenticación"
        ),
    }


def normalize_rnc(value):
    return re.sub(r"[^0-9]", "", str(value or ""))


def is_ri_alternative_allowed(directory_status):
    return directory_status in {"No registrado", "Encontrado", "Sin RNC para consultar", "No evaluado", None, ""}


def build_recipient_service_url(service_base_url, service_path):
    """Append a documented receiver route to an HTTPS base URL from the DGII directory."""
    parsed = _parse_secure_url(service_base_url)
    normalized_path = parsed.path.rstrip("/")
    if not normalized_path.casefold().endswith(service_path.casefold()):
        normalized_path = f"{normalized_path}{service_path}"
    return urlunsplit((parsed.scheme, parsed.netloc, normalized_path, "", ""))


def validate_arecf_response(xml_content, issuer_rnc, buyer_rnc, encf):
    """Validate the signed ARECF returned by the electronic buyer for this e-CF."""
    from lxml import etree

    from dgii_encf.dgii_encf.doctype.ecf_document.schema_validation import validate_arecf_schema
    from dgii_encf.dgii_encf.doctype.ecf_document.signing import verify_xml_signature
    from dgii_encf.dgii_encf.inbound_services import validate_certificate_dates
    validate_arecf_schema(xml_content)
    certificate = verify_xml_signature(xml_content)
    validate_certificate_dates(certificate)
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False)
    root = etree.fromstring(xml_content, parser)
    detail = root.find("./DetalleAcusedeRecibo")
    if detail is None:
        raise ValueError("El ARECF del receptor no contiene DetalleAcusedeRecibo.")

    response_issuer_rnc = normalize_rnc(detail.findtext("./RNCEmisor"))
    response_buyer_rnc = normalize_rnc(detail.findtext("./RNCComprador"))
    response_encf = str(detail.findtext("./eNCF") or "").strip().upper()
    if response_issuer_rnc != normalize_rnc(issuer_rnc):
        raise ValueError("El RNC emisor del ARECF no coincide con la factura enviada.")
    if response_buyer_rnc != normalize_rnc(buyer_rnc):
        raise ValueError("El RNC comprador del ARECF no coincide con el receptor consultado.")
    if response_encf != str(encf or "").strip().upper():
        raise ValueError("El e-NCF del ARECF no coincide con el comprobante enviado.")

    status = str(detail.findtext("./Estado") or "").strip()
    if status not in {"0", "1"}:
        raise ValueError("El ARECF del receptor contiene un estado no reconocido.")
    return {
        "status": status,
        "rejection_code": str(detail.findtext("./CodigoMotivoNoRecibido") or "").strip(),
        "received_at": str(detail.findtext("./FechaHoraAcuseRecibo") or "").strip(),
    }


def _directory_records(payload):
    if payload is None or payload == [] or payload == {}:
        return []
    if isinstance(payload, list):
        if not all(isinstance(item, dict) for item in payload):
            raise ValueError("DGII devolvió un formato de directorio no válido.")
        return payload
    if not isinstance(payload, dict):
        raise ValueError("DGII devolvió un formato de directorio no válido.")

    values = _casefold_keys(payload)
    if "rnc" in values or "rncemisor" in values:
        return [payload]
    for wrapper in ("data", "resultado", "result", "value"):
        if wrapper in values:
            return _directory_records(values[wrapper])
    raise ValueError("DGII devolvió una respuesta sin datos de directorio.")


def _casefold_keys(values):
    return {str(key).casefold(): value for key, value in values.items()}


def _first_value(values, *keys):
    return next((values.get(key) for key in keys if values.get(key)), None)


def _validate_optional_service_url(value, label):
    if not str(value or "").strip():
        return ""
    return _validate_service_url(value, label)


def _validate_service_url(value, label):
    value = str(value or "").strip()
    if not value:
        raise ValueError(f"El directorio DGII no devolvió una URL de {label}.")
    _parse_secure_url(value)
    return value.rstrip("/")


def _parse_secure_url(value):
    parsed = urlsplit(str(value or "").strip())
    if (
        parsed.scheme.casefold() != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("Las URLs del directorio DGII deben ser HTTPS y no incluir credenciales ni parámetros.")
    hostname = parsed.hostname.rstrip(".").casefold()
    if hostname == "localhost" or hostname.endswith((".localhost", ".local")):
        raise ValueError("La URL del directorio DGII no puede apuntar a un host local.")
    try:
        address = ipaddress.ip_address(hostname)
    except ValueError:
        pass
    else:
        if not address.is_global:
            raise ValueError("La URL del directorio DGII no puede apuntar a una dirección IP privada o reservada.")
    try:
        parsed.port
    except ValueError as error:
        raise ValueError("La URL del directorio DGII contiene un puerto no válido.") from error
    return parsed