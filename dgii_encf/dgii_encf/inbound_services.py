import base64
import hashlib
import hmac
import json
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from lxml import etree


MAX_INBOUND_XML_BYTES = 10 * 1024 * 1024
DOMINICAN_TIMEZONE = timezone(timedelta(hours=-4))
INBOUND_ENDPOINTS = {
    "/fe/autenticacion/api/semilla": "GET",
    "/fe/autenticacion/api/validacioncertificado": "POST",
    "/fe/recepcion/api/ecf": "POST",
    "/fe/aprobacioncomercial/api/ecf": "POST",
}


def normalize_endpoint_path(path):
    return "/" + str(path or "").strip("/").casefold()


def normalize_tax_id(value):
    return re.sub(r"\D", "", str(value or ""))


def match_supplier_by_rnc(rnc, suppliers):
    expected_rnc = normalize_tax_id(rnc)
    if not expected_rnc:
        return None
    matches = {
        supplier.get("name")
        for supplier in suppliers
        if supplier.get("name") and normalize_tax_id(supplier.get("tax_id")) == expected_rnc
    }
    return next(iter(matches)) if len(matches) == 1 else None


def parse_xml_root(xml_content, expected_root=None):
    if isinstance(xml_content, str):
        xml_content = xml_content.encode("utf-8")
    if not isinstance(xml_content, bytes) or not xml_content:
        raise ValueError("El cuerpo XML está vacío.")
    if len(xml_content) > MAX_INBOUND_XML_BYTES:
        raise ValueError("El XML supera el tamaño máximo permitido de 10 MiB.")

    parser = etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        load_dtd=False,
        huge_tree=False,
        remove_comments=True,
    )
    try:
        root = etree.fromstring(xml_content, parser)
    except etree.XMLSyntaxError as error:
        raise ValueError("El cuerpo no contiene XML válido.") from error
    if root.getroottree().docinfo.doctype:
        raise ValueError("El XML no puede incluir una declaración DOCTYPE.")
    if expected_root and root.tag != expected_root:
        raise ValueError(f"El elemento raíz debe ser {expected_root}.")
    return root


def parse_ecf_metadata(xml_content):
    root = parse_xml_root(xml_content, "ECF")
    ecf_type = root.findtext("./Encabezado/IdDoc/TipoeCF") or ""
    reference = root.find("./Encabezado/InformacionReferencia")
    modified_encf = (reference.findtext("NCFModificado") if reference is not None else "") or ""
    modified_issue_date = (reference.findtext("FechaNCFModificado") if reference is not None else "") or ""
    modification_code = (reference.findtext("CodigoModificacion") if reference is not None else "") or ""
    modification_reason = (reference.findtext("RazonModificacion") if reference is not None else "") or ""
    modified_type_match = re.fullmatch(r"E(\d{2})\d{10}", modified_encf.strip(), re.IGNORECASE)
    total_itbis = root.findtext("./Encabezado/Totales/TotalITBIS")
    if total_itbis is None:
        total_itbis = str(
            sum(
                (
                    Decimal(root.findtext(f"./Encabezado/Totales/TotalITBIS{rate}") or "0")
                    for rate in ("1", "2", "3")
                ),
                Decimal("0"),
            )
        )
    values = {
        "ecf_type": ecf_type,
        "encf": root.findtext("./Encabezado/IdDoc/eNCF") or "",
        "rnc_emisor": root.findtext("./Encabezado/Emisor/RNCEmisor") or "",
        "supplier_name": root.findtext("./Encabezado/Emisor/RazonSocialEmisor") or "",
        "rnc_comprador": root.findtext("./Encabezado/Comprador/RNCComprador") or "",
        "issue_date": root.findtext("./Encabezado/Emisor/FechaEmision") or "",
        "total": root.findtext("./Encabezado/Totales/MontoTotal") or "",
        "total_itbis": total_itbis or "0",
        "modified_encf": modified_encf,
        "modified_ecf_type": modified_type_match.group(1) if modified_type_match else "",
        "modified_issue_date": modified_issue_date,
        "modification_code": modification_code,
        "modification_reason": modification_reason,
    }
    if not all(values[key].strip() for key in ("ecf_type", "encf", "rnc_emisor", "rnc_comprador")):
        raise ValueError("El e-CF debe incluir tipo, e-NCF y los RNC del emisor y comprador.")
    if not re.fullmatch(r"\d{9}|\d{11}", values["rnc_emisor"].strip()):
        raise ValueError("El RNC del emisor no tiene 9 u 11 dígitos.")
    if not re.fullmatch(r"\d{9}|\d{11}", values["rnc_comprador"].strip()):
        raise ValueError("El RNC del comprador no tiene 9 u 11 dígitos.")
    if not re.fullmatch(r"[A-Za-z0-9]{9}|[A-Za-z0-9]{11}|[A-Za-z0-9]{13}", values["encf"].strip()):
        raise ValueError("El e-NCF no tiene una longitud admitida para ARECF.")
    if values["ecf_type"].strip() == "34" and not all(
        values[key].strip()
        for key in ("modified_encf", "modified_issue_date", "modification_code", "modification_reason")
    ):
        raise ValueError("El e-CF 34 debe incluir el comprobante modificado, fecha, código y razón.")
    return {key: value.strip() for key, value in values.items()}


def parse_trusted_sender_certificates(value):
    """Parse lines formatted as SHA256_CERTIFICATE_FINGERPRINT|RNC."""
    trusted = {}
    for line_number, line in enumerate(str(value or "").splitlines(), start=1):
        line = line.strip()
        if not line:
            continue
        parts = line.split("|")
        if len(parts) != 2:
            raise ValueError(f"Línea {line_number}: usa la forma huella_SHA256|RNC.")
        fingerprint = parts[0].strip().replace(":", "").lower()
        rnc = parts[1].strip()
        if not re.fullmatch(r"[0-9a-f]{64}", fingerprint):
            raise ValueError(f"Línea {line_number}: la huella debe ser SHA-256 hexadecimal de 64 caracteres.")
        if not re.fullmatch(r"\d{9}|\d{11}", rnc):
            raise ValueError(f"Línea {line_number}: el RNC debe contener 9 u 11 dígitos.")
        if fingerprint in trusted and trusted[fingerprint] != rnc:
            raise ValueError(f"Línea {line_number}: una huella no puede asociarse a más de un RNC.")
        trusted[fingerprint] = rnc
    return trusted


def certificate_fingerprint(certificate):
    from cryptography.hazmat.primitives import hashes

    return certificate.fingerprint(hashes.SHA256()).hex()


def create_bearer_token(rnc, signing_secret, issued_at, expires_at, token_id):
    """Create the HS256 JWT shape used by DGII's emitter/receptor services."""
    name_claim = "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/name"
    header = {"alg": "HS256", "typ": "JWT"}
    claims = {
        name_claim: rnc,
        "jti": token_id,
        "nbf": int(issued_at.timestamp()),
        "exp": int(expires_at.timestamp()),
        "iss": "DGII.FE",
        "aud": "USUARIOS.DGII.FE",
    }
    signing_input = f"{_base64url_json(header)}.{_base64url_json(claims)}"
    if isinstance(signing_secret, str):
        signing_secret = signing_secret.encode("utf-8")
    signature = hmac.new(signing_secret, signing_input.encode("ascii"), hashlib.sha256).digest()
    return f"{signing_input}.{base64.urlsafe_b64encode(signature).rstrip(b'=').decode('ascii')}"


def _base64url_json(value):
    encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(encoded).rstrip(b"=").decode("ascii")


def validate_certificate_dates(certificate, now=None):
    now = now or datetime.now(timezone.utc)
    not_before = getattr(certificate, "not_valid_before_utc", None)
    not_after = getattr(certificate, "not_valid_after_utc", None)
    if not_before is None:
        not_before = certificate.not_valid_before.replace(tzinfo=timezone.utc)
    if not_after is None:
        not_after = certificate.not_valid_after.replace(tzinfo=timezone.utc)
    if now < not_before or now > not_after:
        raise ValueError("El certificado del remitente está fuera de su período de vigencia.")


def build_seed_xml(seed, issued_at):
    root = etree.Element(
        "SemillaModel",
        nsmap={
            "xsi": "http://www.w3.org/2001/XMLSchema-instance",
            "xsd": "http://www.w3.org/2001/XMLSchema",
        },
    )
    etree.SubElement(root, "valor").text = seed
    etree.SubElement(root, "fecha").text = issued_at
    return etree.tostring(root, encoding="UTF-8", xml_declaration=True)


def build_arecf_xml(metadata, received, reason_code=None, issued_at=None):
    if received not in {True, False}:
        raise ValueError("El estado ARECF debe indicar recibido o no recibido.")
    if not re.fullmatch(r"\d{9}|\d{11}", metadata["rnc_emisor"]):
        raise ValueError("No se puede generar ARECF sin un RNC de emisor válido.")
    if not re.fullmatch(r"\d{9}|\d{11}", metadata["rnc_comprador"]):
        raise ValueError("No se puede generar ARECF sin un RNC de comprador válido.")
    if not re.fullmatch(r"[A-Za-z0-9]{9}|[A-Za-z0-9]{11}|[A-Za-z0-9]{13}", metadata["encf"]):
        raise ValueError("No se puede generar ARECF sin un e-NCF válido.")

    root = etree.Element(
        "ARECF",
        nsmap={
            "xsi": "http://www.w3.org/2001/XMLSchema-instance",
            "xsd": "http://www.w3.org/2001/XMLSchema",
        },
    )
    detail = etree.SubElement(root, "DetalleAcusedeRecibo")
    etree.SubElement(detail, "Version").text = "1.0"
    etree.SubElement(detail, "RNCEmisor").text = metadata["rnc_emisor"]
    etree.SubElement(detail, "RNCComprador").text = metadata["rnc_comprador"]
    etree.SubElement(detail, "eNCF").text = metadata["encf"]
    etree.SubElement(detail, "Estado").text = "0" if received else "1"
    if not received:
        if str(reason_code) not in {"1", "2", "3", "4"}:
            raise ValueError("El código de rechazo ARECF debe estar entre 1 y 4.")
        etree.SubElement(detail, "CodigoMotivoNoRecibido").text = str(reason_code)
    if issued_at is None:
        issued_at = datetime.now(DOMINICAN_TIMEZONE)
    elif issued_at.tzinfo is not None:
        issued_at = issued_at.astimezone(DOMINICAN_TIMEZONE)
    etree.SubElement(detail, "FechaHoraAcuseRecibo").text = issued_at.strftime("%d-%m-%Y %H:%M:%S")
    return etree.tostring(root, encoding="UTF-8", xml_declaration=True)


def digest_xml(xml_content):
    if isinstance(xml_content, str):
        xml_content = xml_content.encode("utf-8")
    if not isinstance(xml_content, bytes):
        raise TypeError("El contenido XML debe ser texto o bytes.")
    return hashlib.sha256(xml_content).hexdigest()