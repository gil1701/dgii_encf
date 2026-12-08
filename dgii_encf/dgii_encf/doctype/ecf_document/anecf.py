import re
import unicodedata
from datetime import datetime
from pathlib import Path

from lxml import etree

from dgii_encf.dgii_encf.doctype.ecf_document.validation import validate_encf


ANECF_SCHEMA_PATH = Path(__file__).parent / "schemas" / "ANECF v.1.0.xsd"
ANECF_SUCCESS_MESSAGE = "las secuencias fueron anuladas correctamente"


def build_anecf_xml(issuer_rnc, ecf_type, encf, issue_datetime, end_encf=None):
    issuer_rnc = re.sub(r"\D", "", str(issuer_rnc or ""))
    ecf_type = str(ecf_type or "").strip()
    if not re.fullmatch(r"\d{9}|\d{11}", issuer_rnc):
        raise ValueError("El RNC emisor del ANECF debe contener 9 u 11 dígitos.")
    try:
        encf = validate_encf(encf, ecf_type)
        end_encf = validate_encf(end_encf or encf, ecf_type)
    except ValueError as error:
        raise ValueError(f"El e-NCF que se va a anular no corresponde al tipo {ecf_type}.") from error
    start_number = int(encf[3:])
    end_number = int(end_encf[3:])
    if end_number < start_number:
        raise ValueError("El e-NCF final del ANECF no puede ser menor que el inicial.")
    cancelled_count = end_number - start_number + 1

    if isinstance(issue_datetime, datetime):
        issue_datetime = issue_datetime.strftime("%d-%m-%Y %H:%M:%S")
    if not re.fullmatch(r"\d{2}-\d{2}-\d{4} \d{2}:\d{2}:\d{2}", str(issue_datetime or "")):
        raise ValueError("La fecha y hora del ANECF debe usar el formato DD-MM-AAAA HH:MM:SS.")

    root = etree.Element("ANECF")
    header = etree.SubElement(root, "Encabezado")
    _append(header, "Version", "1.0")
    _append(header, "RncEmisor", issuer_rnc)
    _append(header, "CantidadeNCFAnulados", cancelled_count)
    _append(header, "FechaHoraAnulacioneNCF", issue_datetime)

    detail = etree.SubElement(root, "DetalleAnulacion")
    cancellation = etree.SubElement(detail, "Anulacion")
    _append(cancellation, "NoLinea", "1")
    _append(cancellation, "TipoeCF", ecf_type)
    table = etree.SubElement(cancellation, "TablaRangoSecuenciasAnuladaseNCF")
    sequence = etree.SubElement(table, "Secuencias")
    _append(sequence, "SecuenciaeNCFDesde", encf)
    _append(sequence, "SecuenciaeNCFHasta", end_encf)
    _append(cancellation, "CantidadeNCFAnulados", cancelled_count)
    return etree.tostring(root, encoding="UTF-8", xml_declaration=True, pretty_print=True)


def validate_anecf_xml(xml_content):
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False)
    try:
        root = etree.fromstring(xml_content, parser)
    except (TypeError, etree.XMLSyntaxError) as error:
        raise ValueError("El XML ANECF no es válido.") from error
    if root.getroottree().docinfo.doctype or root.tag != "ANECF":
        raise ValueError("El documento debe ser ANECF válido y no puede contener DOCTYPE.")
    try:
        schema = etree.XMLSchema(etree.parse(str(ANECF_SCHEMA_PATH), parser))
        schema.assertValid(root)
    except (etree.XMLSchemaParseError, etree.DocumentInvalid) as error:
        raise ValueError(f"El ANECF no cumple el XSD DGII: {error}") from error
    return root


def anecf_response_outcome(payload):
    raw_messages = payload.get("mensajes") if isinstance(payload, dict) else None
    messages = list(raw_messages) if isinstance(raw_messages, list) else [raw_messages] if raw_messages else []
    messages.append(payload.get("nombre") or "")
    normalized = [_normalize_message(message) for message in messages if message]
    success = any(ANECF_SUCCESS_MESSAGE in message for message in normalized)
    partial = success and any("con excepcion" in message or "excepto" in message for message in normalized)
    if success and partial:
        return "Resultado parcial"
    if success:
        return "Anulación confirmada"
    if any(
        marker in message
        for message in normalized
        for marker in ("no fue posible", "utilizadas", "no es valido", "no cumple", "firma del documento no es valida")
    ):
        return "Rechazada"
    return "Resultado incierto"


def _append(parent, tag, value):
    element = etree.SubElement(parent, tag)
    element.text = str(value)
    return element


def _normalize_message(value):
    normalized = unicodedata.normalize("NFKD", str(value or ""))
    unaccented = "".join(character for character in normalized if not unicodedata.combining(character))
    return " ".join(unaccented.casefold().split())