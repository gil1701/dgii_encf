from decimal import Decimal, InvalidOperation


PURCHASE_CREDIT_NOTE_MODIFICATION_CODES = (
    "1 - Anula el NCF modificado (anulación total)",
    "2 - Corrige el texto del comprobante fiscal modificado",
    "3 - Corrige los montos del NCF modificado",
)


def _get_value(document, fieldname):
    getter = getattr(document, "get", None)
    if callable(getter):
        return getter(fieldname)
    return getattr(document, fieldname, None)


def _is_checked(value):
    return str(value or "").strip().casefold() in {"1", "true", "yes", "on", "sí", "si"}


def validate_own_purchase_ecf_source(source_invoice, original_ecf):
    if _get_value(source_invoice, "docstatus") != 1:
        raise ValueError("La factura de compra original debe estar enviada.")
    if _is_checked(_get_value(source_invoice, "is_return")) or _is_checked(
        _get_value(source_invoice, "is_debit_note")
    ):
        raise ValueError("El e-CF 41 original debe pertenecer a una factura de compra normal.")
    if not original_ecf:
        raise ValueError("La factura original no tiene un e-CF 41 propio asociado.")
    if (
        _get_value(original_ecf, "purchase_invoice") != _get_value(source_invoice, "name")
        or _get_value(original_ecf, "company") != _get_value(source_invoice, "company")
        or str(_get_value(original_ecf, "ecf_type") or "") != "41"
    ):
        raise ValueError("El e-CF modificado debe ser el tipo 41 propio de la misma factura y empresa.")
    if _get_value(original_ecf, "dgii_status") not in {"Aceptado", "Aceptado condicional"}:
        raise ValueError("El e-CF 41 original debe estar aceptado por DGII antes de emitir la nota.")
    if (
        str(_get_value(source_invoice, "dgii_generate_ecf_type") or "") != "41"
        or _get_value(source_invoice, "dgii_generated_encf") != _get_value(original_ecf, "encf")
    ):
        raise ValueError("El e-CF 41 original no coincide con los datos fiscales de la factura de compra.")


def validate_purchase_credit_note_source(credit_note, source_invoice, original_ecf):
    validate_own_purchase_ecf_source(source_invoice, original_ecf)
    if not _is_checked(_get_value(credit_note, "is_return")):
        raise ValueError("El e-CF 34 propio solo se puede generar desde una devolución de compra.")
    if _get_value(credit_note, "return_against") != _get_value(source_invoice, "name"):
        raise ValueError("La devolución debe referenciar la misma factura de compra que emitió el e-CF 41.")
    if (
        _get_value(credit_note, "company") != _get_value(source_invoice, "company")
        or _get_value(credit_note, "supplier") != _get_value(source_invoice, "supplier")
    ):
        raise ValueError("La devolución y la factura de compra original deben tener la misma empresa y proveedor.")


def validate_purchase_credit_note_modification(code, reason):
    normalized_code = str(code or "").strip().split(" - ", 1)[0]
    normalized_reason = str(reason or "").strip()
    if normalized_code not in {"1", "2", "3"}:
        raise ValueError("Selecciona un código de modificación DGII válido para la nota de crédito.")
    if not normalized_reason:
        raise ValueError("La razón de modificación e-CF es obligatoria para la nota de crédito.")
    if len(normalized_reason) > 90:
        raise ValueError("La razón de modificación e-CF no puede superar 90 caracteres.")
    return normalized_code, normalized_reason


def validate_received_purchase_credit_note(received_document, metadata, source_invoice, original_received_ecf):
    if _get_value(received_document, "document_kind") != "e-CF recibido":
        raise ValueError("El documento seleccionado no es un e-CF recibido del proveedor.")
    if _get_value(received_document, "acknowledgement_status") != "Recibido":
        raise ValueError("La nota del proveedor debe tener recepción técnica válida.")
    if str(_get_value(received_document, "ecf_type") or "") != "34":
        raise ValueError("Solo se pueden preparar devoluciones desde un e-CF 34 recibido.")
    if _get_value(received_document, "dgii_ecf_status") not in {"Aceptado", "Aceptado condicional"}:
        raise ValueError("Consulta y confirma en DGII la aceptación del e-CF 34 del proveedor antes de aplicarlo.")
    if not _get_value(received_document, "dgii_ecf_status_checked_at"):
        raise ValueError("Consulta el estado del e-CF 34 en DGII antes de aplicarlo.")
    if not original_received_ecf:
        raise ValueError("No se encontró el e-CF original del proveedor referenciado por la nota.")
    if (
        _get_value(original_received_ecf, "document_kind") != "e-CF recibido"
        or _get_value(original_received_ecf, "acknowledgement_status") != "Recibido"
    ):
        raise ValueError("El e-CF original del proveedor no tiene recepción técnica válida.")
    if _get_value(source_invoice, "docstatus") != 1:
        raise ValueError("La factura de compra original debe estar enviada.")
    if _is_checked(_get_value(source_invoice, "is_return")):
        raise ValueError("La referencia del e-CF 34 debe ser una factura de compra original, no otra nota.")

    source_name = _get_value(source_invoice, "name")
    source_encf = str(_get_value(source_invoice, "dgii_encf") or "").strip().upper()
    modified_encf = str(_get_value(metadata, "modified_encf") or "").strip().upper()
    source_type = str(_get_value(source_invoice, "dgii_ecf_type") or "").strip()
    modified_type = str(_get_value(metadata, "modified_ecf_type") or "").strip()
    modification_code = str(_get_value(metadata, "modification_code") or "").strip()
    modification_reason = str(_get_value(metadata, "modification_reason") or "").strip()
    if modification_code not in {"1", "2", "3"} or not modification_reason or len(modification_reason) > 90:
        raise ValueError("El e-CF 34 recibido debe tener código y razón de modificación válidos.")
    if (
        _get_value(source_invoice, "company") != _get_value(received_document, "company")
        or (
            _get_value(received_document, "supplier")
            and _get_value(source_invoice, "supplier") != _get_value(received_document, "supplier")
        )
        or _get_value(original_received_ecf, "company") != _get_value(source_invoice, "company")
        or (
            _get_value(original_received_ecf, "supplier")
            and _get_value(original_received_ecf, "supplier") != _get_value(source_invoice, "supplier")
        )
        or str(_get_value(original_received_ecf, "rnc_emisor") or "")
        != str(_get_value(received_document, "rnc_emisor") or "")
    ):
        raise ValueError("La nota, la factura original y el proveedor deben corresponder a la misma empresa y proveedor.")
    if (
        not source_name
        or not source_encf
        or modified_encf != source_encf
        or modified_type != source_type
        or _get_value(original_received_ecf, "encf") != source_encf
        or str(_get_value(original_received_ecf, "ecf_type") or "") != source_type
        or _get_value(source_invoice, "dgii_received_document") != _get_value(original_received_ecf, "name")
    ):
        raise ValueError("La referencia del e-CF 34 no coincide con el e-CF recibido asociado a la factura original.")
    if _get_value(original_received_ecf, "dgii_ecf_status") not in {
        "Aceptado",
        "Aceptado condicional",
    } or not _get_value(original_received_ecf, "dgii_ecf_status_checked_at"):
        raise ValueError("El e-CF original del proveedor debe estar aceptado y consultado en DGII.")


def validate_received_purchase_credit_note_totals(invoice_total, invoice_itbis, received_total, received_itbis):
    values = (invoice_total, invoice_itbis, received_total, received_itbis)
    try:
        amounts = [abs(Decimal(str(value or 0))).quantize(Decimal("0.01")) for value in values]
    except (InvalidOperation, TypeError, ValueError) as error:
        raise ValueError("Los importes de la devolución y el e-CF recibido deben ser numéricos.") from error
    if abs(amounts[0] - amounts[2]) > Decimal("0.02"):
        raise ValueError("El total de la devolución debe coincidir con el total del e-CF 34 recibido.")
    if abs(amounts[1] - amounts[3]) > Decimal("0.02"):
        raise ValueError("El ITBIS de la devolución debe coincidir con el ITBIS del e-CF 34 recibido.")


def prepare_purchase_credit_note_document(credit_note, source_name, modification_code, modification_reason):
    normalized_code = str(modification_code or "").strip().split(" - ", 1)[0]
    if normalized_code and normalized_code not in {"1", "2", "3"}:
        raise ValueError("Selecciona un código de modificación DGII válido para la nota de crédito.")
    normalized_reason = str(modification_reason or "").strip()
    if len(normalized_reason) > 90:
        raise ValueError("La razón de modificación e-CF no puede superar 90 caracteres.")
    values = {
        "dgii_ecf_type": None,
        "dgii_encf": None,
        "dgii_received_document": None,
        "dgii_generate_ecf_type": "34",
        "dgii_generated_encf": None,
        "dgii_generated_modification_code": modification_code,
        "dgii_generated_modification_reason": normalized_reason,
        "return_against": source_name,
        "is_return": 1,
    }
    setter = getattr(credit_note, "set", None)
    for fieldname, value in values.items():
        if callable(setter):
            setter(fieldname, value)
        else:
            credit_note[fieldname] = value
    return credit_note