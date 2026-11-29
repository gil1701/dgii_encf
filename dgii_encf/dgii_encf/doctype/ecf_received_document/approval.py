import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from lxml import etree


DOMINICAN_TIMEZONE = timezone(timedelta(hours=-4))


def parse_ecf_issue_date(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value

    text = str(value or "").strip()
    for date_format in ("%Y-%m-%d", "%d-%m-%Y"):
        try:
            return datetime.strptime(text, date_format).date()
        except ValueError:
            continue
    raise ValueError("La fecha de emisión del e-CF no tiene un formato válido.")


def build_acecf_xml(metadata, accepted, reason=None, approved_at=None):
    if accepted not in {True, False}:
        raise ValueError("La decisión comercial debe ser aceptar o rechazar.")

    issuer_rnc = str(metadata.get("rnc_emisor") or "").strip()
    buyer_rnc = str(metadata.get("rnc_comprador") or "").strip()
    encf = str(metadata.get("encf") or "").strip()
    if not re.fullmatch(r"\d{9}|\d{11}", issuer_rnc):
        raise ValueError("El RNC del emisor del e-CF debe tener 9 u 11 dígitos.")
    if not re.fullmatch(r"\d{9}|\d{11}", buyer_rnc):
        raise ValueError("El RNC del comprador debe tener 9 u 11 dígitos.")
    if not re.fullmatch(r"[A-Za-z0-9]{9}|[A-Za-z0-9]{11}|[A-Za-z0-9]{13}", encf):
        raise ValueError("El e-NCF del documento recibido no tiene un formato admitido.")

    issue_date = parse_ecf_issue_date(metadata.get("issue_date"))

    try:
        total = Decimal(str(metadata.get("total")))
        if not total.is_finite() or total < 0:
            raise InvalidOperation
        total = total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, TypeError, ValueError) as error:
        raise ValueError("El monto total del e-CF no es válido.") from error

    reason = str(reason or "").strip()
    if accepted:
        reason = ""
    elif not reason or len(reason) > 250:
        raise ValueError("El rechazo comercial requiere un motivo de 1 a 250 caracteres.")

    if approved_at is None:
        approved_at = datetime.now(DOMINICAN_TIMEZONE)
    elif approved_at.tzinfo is not None:
        approved_at = approved_at.astimezone(DOMINICAN_TIMEZONE)

    root = etree.Element("ACECF")
    detail = etree.SubElement(root, "DetalleAprobacionComercial")
    etree.SubElement(detail, "Version").text = "1.0"
    etree.SubElement(detail, "RNCEmisor").text = issuer_rnc
    etree.SubElement(detail, "eNCF").text = encf
    etree.SubElement(detail, "FechaEmision").text = issue_date.strftime("%d-%m-%Y")
    etree.SubElement(detail, "MontoTotal").text = f"{total:.2f}"
    etree.SubElement(detail, "RNCComprador").text = buyer_rnc
    etree.SubElement(detail, "Estado").text = "1" if accepted else "2"
    if not accepted:
        etree.SubElement(detail, "DetalleMotivoRechazo").text = reason
    etree.SubElement(detail, "FechaHoraAprobacionComercial").text = approved_at.strftime("%d-%m-%Y %H:%M:%S")
    return etree.tostring(root, encoding="UTF-8", xml_declaration=True)


def approval_response_state(response):
    values = {str(key).casefold(): str(value or "").strip().casefold() for key, value in (response or {}).items()}
    code = values.get("codigo", "")
    state = values.get("estado", "")
    if code in {"1", "01"}:
        return "accepted"
    if code in {"2", "02"}:
        return "rejected"
    if code:
        return "unknown"
    if "rechazad" in state:
        return "rejected"
    if "aprobada" in state or "aprobado" in state:
        return "accepted"
    return "unknown"


def received_ecf_status(response):
    state = next(
        (str(value or "").strip().casefold() for key, value in (response or {}).items() if str(key).casefold() == "estado"),
        "",
    )
    normalized = " ".join(state.replace("_", " ").replace("-", " ").split())
    if normalized == "aceptado":
        return "Aceptado"
    if normalized in {"aceptado condicional", "aceptada condicional"}:
        return "Aceptado condicional"
    if normalized in {"rechazado", "rechazada"}:
        return "Rechazado"
    if normalized in {"no encontrado", "ecf no encontrado", "e cf no encontrado"}:
        return "No encontrado"
    if normalized in {"en proceso", "procesando", "pendiente", "recibido"}:
        return "En proceso"
    return "Error de consulta"