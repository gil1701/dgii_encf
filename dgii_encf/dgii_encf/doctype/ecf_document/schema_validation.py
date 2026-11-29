from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path

from lxml import etree

from dgii_encf.dgii_encf.doctype.ecf_document.validation import validate_ecf_type, validate_encf
from dgii_encf.dgii_encf.doctype.ecf_document.xml_generation import RFCE_THRESHOLD_DOP


SCHEMA_DIRECTORY = Path(__file__).with_name("schemas")
XML_SIGNATURE_TAG = "{http://www.w3.org/2000/09/xmldsig#}Signature"
RFCE_SCHEMA_PATH = SCHEMA_DIRECTORY / "RFCE 32 v.1.0.xsd"
SEED_SCHEMA_PATH = SCHEMA_DIRECTORY / "Semilla v.1.0.xsd"
ARECF_SCHEMA_PATH = SCHEMA_DIRECTORY / "ARECF v1.0.xsd"
ACECF_SCHEMA_PATH = SCHEMA_DIRECTORY / "ACECF v.1.0.xsd"


@lru_cache(maxsize=10)
def get_ecf_schema(ecf_type: str):
    """Load the bundled DGII v1.0 schema for an e-CF type."""
    normalized_type = validate_ecf_type(ecf_type)
    schema_path = SCHEMA_DIRECTORY / f"e-CF {normalized_type} v.1.0.xsd"
    if not schema_path.is_file():
        raise ValueError(f"No se encontró el esquema DGII para el tipo {normalized_type}.")

    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
    schema_document = etree.parse(str(schema_path), parser)
    return etree.XMLSchema(schema_document)


@lru_cache(maxsize=1)
def get_rfce_schema():
    """Load the bundled DGII v1.0 schema for the E32 summary invoice."""
    if not RFCE_SCHEMA_PATH.is_file():
        raise ValueError("No se encontró el esquema DGII RFCE 32 v1.0.")

    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
    schema_document = etree.parse(str(RFCE_SCHEMA_PATH), parser)
    return etree.XMLSchema(schema_document)


@lru_cache(maxsize=1)
def get_seed_schema():
    """Load the bundled DGII v1.0 seed schema."""
    if not SEED_SCHEMA_PATH.is_file():
        raise ValueError("No se encontró el esquema DGII Semilla v1.0.")

    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
    schema_document = etree.parse(str(SEED_SCHEMA_PATH), parser)
    return etree.XMLSchema(schema_document)


@lru_cache(maxsize=1)
def get_arecf_schema():
    """Load the bundled DGII v1.0 receipt acknowledgment schema."""
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
    schema_document = etree.parse(str(ARECF_SCHEMA_PATH), parser)
    return etree.XMLSchema(schema_document)


@lru_cache(maxsize=1)
def get_acecf_schema():
    """Load the bundled DGII v1.0 commercial approval schema."""
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
    schema_document = etree.parse(str(ACECF_SCHEMA_PATH), parser)
    return etree.XMLSchema(schema_document)


def validate_arecf_schema(xml_content: bytes | str) -> None:
    """Validate an ARECF response against the bundled DGII XSD."""
    root = _parse_xml_root(xml_content, "ARECF", "El acuse ARECF")
    if not get_arecf_schema().validate(root):
        raise ValueError("El acuse ARECF no cumple el XSD DGII v1.0.")


def validate_acecf_schema(xml_content: bytes | str) -> dict[str, str]:
    """Validate an ACECF request and return its documented business fields."""
    root = _parse_xml_root(xml_content, "ACECF", "La aprobación comercial ACECF")
    schema = get_acecf_schema()
    if not schema.validate(root):
        errors = [entry.message for entry in list(schema.error_log)[:10]]
        raise ValueError("El XML ACECF no cumple el XSD DGII v1.0: " + "; ".join(errors))

    detail = root.find("./DetalleAprobacionComercial")
    if detail is None:
        raise ValueError("El XML ACECF no contiene DetalleAprobacionComercial.")
    return {
        "rnc_emisor": detail.findtext("./RNCEmisor") or "",
        "encf": detail.findtext("./eNCF") or "",
        "issue_date": detail.findtext("./FechaEmision") or "",
        "total": detail.findtext("./MontoTotal") or "",
        "rnc_comprador": detail.findtext("./RNCComprador") or "",
        "status": detail.findtext("./Estado") or "",
        "reason": detail.findtext("./DetalleMotivoRechazo") or "",
        "received_at": detail.findtext("./FechaHoraAprobacionComercial") or "",
    }


def _parse_xml_root(xml_content, expected_root, label):
    if isinstance(xml_content, str):
        xml_content = xml_content.encode("utf-8")
    if not isinstance(xml_content, bytes) or not xml_content:
        raise ValueError(f"{label} está vacío o no contiene datos válidos.")

    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False)
    try:
        root = etree.fromstring(xml_content, parser)
    except etree.XMLSyntaxError as error:
        raise ValueError(f"{label} no contiene XML válido: {error.msg}.") from error
    if root.getroottree().docinfo.doctype:
        raise ValueError("El XML no puede incluir una declaración DOCTYPE.")
    if root.tag != expected_root:
        raise ValueError(f"El elemento raíz debe ser {expected_root}.")
    return root


def get_ecf_security_code(xml_content: bytes | str) -> str:
    """Return DGII's six-character security code derived from XMLDSig SignatureValue."""
    root = _parse_xml_root(xml_content, "ECF", "El e-CF")
    signature_values = root.xpath(
        ".//ds:SignatureValue",
        namespaces={"ds": "http://www.w3.org/2000/09/xmldsig#"},
    )
    if len(signature_values) != 1:
        raise ValueError("El e-CF debe contener un único SignatureValue para obtener el código de seguridad.")
    if not signature_values[0].text:
        raise ValueError("No se pudo obtener el código de seguridad de seis caracteres del e-CF.")
    from dgii_encf.dgii_encf.doctype.ecf_document.signing import get_security_code

    return get_security_code(xml_content)


def validate_seed_xml(xml_content: bytes | str) -> None:
    """Validate the signed authentication seed against its official schema."""
    if isinstance(xml_content, str):
        xml_content = xml_content.encode("utf-8")
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False)
    try:
        root = etree.fromstring(xml_content, parser)
    except etree.XMLSyntaxError as error:
        raise ValueError(f"El archivo semilla no contiene XML válido: {error.msg}.") from error
    if root.tag != "SemillaModel" or root.getroottree().docinfo.doctype:
        raise ValueError("El archivo de autenticación debe ser una semilla DGII XML válida.")
    schema = get_seed_schema()
    if not schema.validate(root):
        raise ValueError("El XML firmado de semilla no cumple el XSD DGII v1.0.")


def validate_ecf_xml(
    xml_content: bytes | str,
    ecf_type: str,
    encf: str,
    expected_rnc_emisor: str | None = None,
    expected_rnc_comprador: str | None = None,
    expected_issue_date: str | None = None,
    expected_total: str | Decimal | None = None,
) -> dict[str, str]:
    """Validate an attached e-CF XML against the matching official DGII XSD."""
    if isinstance(xml_content, str):
        xml_content = xml_content.encode("utf-8")
    if not isinstance(xml_content, bytes) or not xml_content:
        raise ValueError("El archivo XML del e-CF está vacío o no contiene datos válidos.")

    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False)
    try:
        root = etree.fromstring(xml_content, parser)
    except etree.XMLSyntaxError as error:
        raise ValueError(f"El archivo no contiene XML válido: {error.msg}.") from error

    if root.getroottree().docinfo.doctype:
        raise ValueError("El XML no puede incluir una declaración DOCTYPE.")
    if root.tag != "ECF":
        raise ValueError("El elemento raíz del comprobante debe ser ECF.")

    document_type = root.findtext("./Encabezado/IdDoc/TipoeCF")
    document_encf = root.findtext("./Encabezado/IdDoc/eNCF")
    if document_type is None or document_encf is None:
        raise ValueError("El XML debe incluir TipoeCF y eNCF dentro de Encabezado/IdDoc.")

    found_type = validate_ecf_type(document_type)
    expected_type = validate_ecf_type(ecf_type)
    if found_type != expected_type:
        raise ValueError("El tipo de e-CF del XML no coincide con el tipo registrado.")

    found_encf = validate_encf(document_encf, found_type)
    expected_encf = validate_encf(encf, expected_type)
    if found_encf != expected_encf:
        raise ValueError("El e-NCF del XML no coincide con el e-NCF registrado.")

    if root.find(f".//{XML_SIGNATURE_TAG}") is None:
        raise ValueError("El XML debe incluir el elemento de firma digital XMLDSig.")

    issuer_rnc = root.findtext("./Encabezado/Emisor/RNCEmisor")
    if expected_rnc_emisor and _normalize_rnc(issuer_rnc) != _normalize_rnc(expected_rnc_emisor):
        raise ValueError("El RNC del emisor del XML no coincide con el de la empresa.")

    buyer_rnc = root.findtext("./Encabezado/Comprador/RNCComprador")
    if expected_rnc_comprador and _normalize_rnc(buyer_rnc) != _normalize_rnc(expected_rnc_comprador):
        raise ValueError("El RNC del comprador del XML no coincide con el registrado.")

    issue_date = root.findtext("./Encabezado/Emisor/FechaEmision")
    if expected_issue_date and issue_date != expected_issue_date:
        raise ValueError("La fecha de emisión del XML no coincide con la fecha registrada.")

    if expected_total is not None:
        xml_total = root.findtext("./Encabezado/Totales/MontoTotal")
        try:
            if xml_total is None or Decimal(xml_total) != Decimal(str(expected_total)):
                raise ValueError("El monto total del XML no coincide con el total registrado.")
        except InvalidOperation as error:
            raise ValueError("El monto total del XML o del registro no es válido.") from error

    schema = get_ecf_schema(found_type)
    if not schema.validate(root):
        errors = [
            f"línea {entry.line}: {entry.message}"
            for entry in list(schema.error_log)[:10]
        ]
        raise ValueError("El XML no cumple el esquema DGII v1.0: " + "; ".join(errors))

    return {"ecf_type": found_type, "encf": found_encf}


def validate_rfce_xml(
    xml_content: bytes | str,
    expected_encf: str | None = None,
    expected_total: str | Decimal | None = None,
) -> dict[str, str]:
    """Validate a signed DGII RFCE v1.0 XML against its official schema."""
    if isinstance(xml_content, str):
        xml_content = xml_content.encode("utf-8")
    if not isinstance(xml_content, bytes) or not xml_content:
        raise ValueError("El XML RFCE está vacío o no contiene datos válidos.")

    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False)
    try:
        root = etree.fromstring(xml_content, parser)
    except etree.XMLSyntaxError as error:
        raise ValueError(f"El archivo no contiene XML válido: {error.msg}.") from error
    if root.getroottree().docinfo.doctype:
        raise ValueError("El XML no puede incluir una declaración DOCTYPE.")
    if root.tag != "RFCE":
        raise ValueError("El elemento raíz del resumen debe ser RFCE.")
    ecf_type = root.findtext("./Encabezado/IdDoc/TipoeCF")
    encf = root.findtext("./Encabezado/IdDoc/eNCF")
    if ecf_type != "32":
        raise ValueError("El RFCE solo corresponde a facturas de consumo tipo 32.")
    try:
        encf = validate_encf(encf, "32")
    except ValueError as error:
        raise ValueError(str(error)) from error
    if root.find(f".//{XML_SIGNATURE_TAG}") is None:
        raise ValueError("El RFCE debe incluir firma digital XMLDSig.")

    schema = get_rfce_schema()
    if not schema.validate(root):
        errors = [
            f"línea {entry.line}: {entry.message}"
            for entry in list(schema.error_log)[:10]
        ]
        raise ValueError("El RFCE no cumple el esquema DGII v1.0: " + "; ".join(errors))

    try:
        total = Decimal(root.findtext("./Encabezado/Totales/MontoTotal"))
        if not total.is_finite() or total >= RFCE_THRESHOLD_DOP:
            raise ValueError
    except (InvalidOperation, TypeError, ValueError) as error:
        raise ValueError("El RFCE solo corresponde a facturas de consumo con total menor a RD$250,000.") from error
    if expected_encf is not None and encf != validate_encf(expected_encf, "32"):
        raise ValueError("El e-NCF del RFCE no coincide con el documento registrado.")
    if expected_total is not None:
        try:
            if total != Decimal(str(expected_total)).quantize(Decimal("0.01")):
                raise ValueError("El total del RFCE no coincide con el e-CF firmado.")
        except (InvalidOperation, TypeError) as error:
            raise ValueError("El total esperado para validar el RFCE no es válido.") from error

    from dgii_encf.dgii_encf.doctype.ecf_document.signing import verify_xml_signature

    verify_xml_signature(xml_content)
    security_code = root.findtext("./Encabezado/CodigoSeguridadeCF")
    return {
        "ecf_type": ecf_type,
        "encf": encf,
        "total": str(total),
        "security_code": security_code or "",
    }


def _normalize_rnc(value: str | None) -> str:
    return "".join(character for character in str(value or "") if "0" <= character <= "9")