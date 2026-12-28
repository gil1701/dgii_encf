import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from dgii_encf.dgii_encf.doctype.ecf_document.technical_contingency_policy import (
    PHYSICAL_RECEIPT_TYPES,
)


ECF_TYPES = frozenset({"31", "32", "33", "34", "41", "43", "44", "45", "46", "47"})
ENCF_PATTERN = re.compile(r"^E(?P<ecf_type>\d{2})(?P<sequence>\d{10})$")
TRADITIONAL_NCF_PATTERN = re.compile(r"^[AB][0-9]{2}(?:[0-9]{8}|[0-9]{10}|[0-9]{16})$")
MAX_ENCF_SEQUENCE = 9_999_999_999


def validate_ecf_type(ecf_type: str) -> str:
    """Return a supported DGII e-CF type or raise ``ValueError``."""
    normalized_type = str(ecf_type).strip()
    if normalized_type not in ECF_TYPES:
        raise ValueError(f"Tipo de e-CF no soportado: {normalized_type}")
    return normalized_type


def validate_sales_invoice_ecf_type(ecf_type, is_return, is_debit_note) -> str | None:
    """Require credit and debit e-CF types to match their Sales Invoice kind."""
    normalized_type = str(ecf_type or "").strip() or None
    if normalized_type:
        normalized_type = validate_ecf_type(normalized_type)
    is_credit_note = _is_checked(is_return) and not _is_checked(is_debit_note)
    is_debit_note = _is_checked(is_debit_note) and not _is_checked(is_return)

    if normalized_type == "34" and not is_credit_note:
        raise ValueError("El e-CF 34 solo se permite en una factura marcada como devolución/nota de crédito.")
    if is_credit_note and normalized_type and normalized_type != "34":
        raise ValueError("Una devolución/nota de crédito solo puede usar el tipo de e-CF 34.")
    if normalized_type == "33" and not is_debit_note:
        raise ValueError("El e-CF 33 solo se permite en una factura marcada como nota de débito.")
    if is_debit_note and normalized_type and normalized_type != "33":
        raise ValueError("Una nota de débito solo puede usar el tipo de e-CF 33.")

    return normalized_type


def validate_sales_invoice_note_fields(ecf_type, modification_code, modification_reason):
    """Validate the reference details entered on a Sales Invoice e-CF note."""
    normalized_type = str(ecf_type or "").strip()
    if normalized_type not in {"33", "34"}:
        return None

    code = str(modification_code or "").partition(" - ")[0].strip()
    if not code:
        raise ValueError("La nota e-CF requiere un código de modificación.")
    if normalized_type == "33" and code != "3":
        raise ValueError("La Nota de Débito e-CF 33 solo admite el código de modificación 3.")
    if normalized_type == "34" and code not in {"1", "2", "3"}:
        raise ValueError("La Nota de Crédito e-CF 34 requiere un código de modificación 1, 2 o 3.")

    reason = str(modification_reason or "").strip()
    if not reason:
        raise ValueError("La nota e-CF requiere el detalle de la razón de modificación.")
    if len(reason) > 90:
        raise ValueError("La razón de modificación de la nota e-CF no puede exceder 90 caracteres.")

    return code, reason


def validate_traditional_ncf(value):
    """Return a traditional A/B-series NCF accepted as a note reference."""
    normalized_ncf = str(value or "").strip().upper()
    if not TRADITIONAL_NCF_PATTERN.fullmatch(normalized_ncf):
        raise ValueError(
            "El NCF tradicional modificado debe ser de serie A o B y contener 11, 13 o 19 caracteres."
        )
    if f"B{normalized_ncf[1:3]}" not in PHYSICAL_RECEIPT_TYPES:
        raise ValueError("El prefijo del NCF tradicional modificado no es un tipo DGII reconocido.")
    return normalized_ncf


def calculate_invoice_balance_after_notes(reference_total, notes):
    """Return original total minus credit notes plus debit notes, for internal guidance."""
    balance = abs(_money(reference_total, "Total del e-CF modificado"))
    for note in notes:
        if isinstance(note, dict):
            ecf_type = str(note.get("ecf_type") or "")
            amount = note.get("grand_total")
        else:
            ecf_type, amount = note
            ecf_type = str(ecf_type)
        if ecf_type not in {"33", "34"}:
            continue
        amount = abs(_money(amount, "Total de la nota de e-CF"))
        balance += amount if ecf_type == "33" else -amount
    return max(Decimal("0.00"), balance).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _money(value, label):
    try:
        amount = Decimal(str(value or 0))
    except (InvalidOperation, TypeError, ValueError) as error:
        raise ValueError(f"{label} debe ser un valor numérico válido.") from error
    if not amount.is_finite():
        raise ValueError(f"{label} debe ser un valor numérico finito.")
    return amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def generate_encf(ecf_type: str, sequence_number: str | int) -> str:
    """Build an e-NCF from a DGII type and a number in an authorized range."""
    normalized_type = validate_ecf_type(ecf_type)
    normalized_sequence = normalize_sequence_number(sequence_number)

    return f"E{normalized_type}{normalized_sequence}"


def normalize_sequence_number(value: str | int | None) -> str:
    """Normalize a sequence value to ten digits without overflowing SQL INT."""
    if isinstance(value, bool) or value is None:
        raise ValueError("El número de secuencia debe ser un entero positivo.")

    normalized_value = str(value).strip()
    if not re.fullmatch(r"[0-9]{1,10}", normalized_value):
        raise ValueError("El número de secuencia debe contener entre 1 y 10 dígitos.")

    sequence_number = int(normalized_value)
    if not 1 <= sequence_number <= MAX_ENCF_SEQUENCE:
        raise ValueError("El número de secuencia debe estar entre 1 y 9,999,999,999.")

    return f"{sequence_number:010d}"


def validate_encf(encf: str, ecf_type: str | None = None) -> str:
    """Validate the DGII e-NCF structure and, optionally, its selected type."""
    if not isinstance(encf, str):
        raise ValueError("El e-NCF debe ser texto.")

    normalized_encf = encf.strip()
    match = ENCF_PATTERN.fullmatch(normalized_encf)
    if not match:
        raise ValueError("El e-NCF debe tener el formato E + tipo de 2 dígitos + secuencia de 10 dígitos.")

    found_type = match.group("ecf_type")
    validate_ecf_type(found_type)
    if ecf_type is not None and found_type != validate_ecf_type(ecf_type):
        raise ValueError("El tipo indicado no coincide con el tipo incluido en el e-NCF.")

    return normalized_encf


def validate_purchase_ecf_details(ecf_type: str | None, encf: str | None) -> tuple[str | None, str | None]:
    """Validate a supplier e-CF number and infer its type when omitted."""
    normalized_type = validate_ecf_type(ecf_type) if ecf_type else None
    if not encf:
        return normalized_type, None

    normalized_encf = validate_encf(encf, normalized_type)
    return normalized_type or normalized_encf[1:3], normalized_encf


def validate_supplier_encf_requirement(
    ecf_type: str | None,
    encf: str | None,
    supplier_not_registered: bool | int | str,
    received_document: str | None = None,
) -> None:
    """Validate received e-CF details against the supplier's DGII registration status."""
    if _is_checked(supplier_not_registered) and any(
        str(value or "").strip() for value in (ecf_type, encf, received_document)
    ):
        raise ValueError(
            "El proveedor está marcado como no registrado en DGII y no puede tener un e-CF recibido asociado. "
            "Verifica su condición fiscal antes de guardar la factura."
        )
    if ecf_type and not encf:
        raise ValueError("Ingresa el e-NCF del proveedor antes de enviar la factura de compra.")


def validate_purchase_invoice_generated_ecf_type(
    ecf_type: str | None,
    supplier_not_registered: bool | int | str,
    is_return: bool | int | str = False,
) -> str | None:
    """Allow only purchase-invoice e-CF types applicable to the selected supplier."""
    normalized_type = str(ecf_type or "").strip() or None
    if not normalized_type:
        return None
    is_return = _is_checked(is_return)
    if normalized_type == "34":
        if not is_return:
            raise ValueError("El e-CF 34 solo se puede generar desde una devolución de compra.")
        return normalized_type
    if is_return:
        raise ValueError("Una devolución de compra solo permite generar el e-CF 34.")
    if normalized_type not in {"41", "47"}:
        raise ValueError(
            "Desde una factura de compra solo se pueden generar e-CF 41 o 47; "
            "el e-CF 43 para gastos menores se registra en su documento específico."
        )
    if _is_checked(supplier_not_registered) and normalized_type != "41":
        raise ValueError(
            "Para un proveedor informal marcado como no registrado en DGII, "
            "la factura de compra solo permite generar el e-CF 41."
        )
    if normalized_type == "41":
        validate_ecf41_supplier_registration(supplier_not_registered)
    return normalized_type


def validate_received_document_for_purchase_invoice(
    received_document,
    company,
    supplier,
    supplier_tax_id,
    ecf_type,
    encf,
    invoice_name=None,
    amended_from=None,
    existing_invoice_received_document=None,
) -> None:
    """Ensure a received supplier e-CF is safe to associate with a purchase invoice."""
    if received_document.get("document_kind") != "e-CF recibido":
        raise ValueError("El documento enlazado no es un e-CF recibido de proveedor.")
    if received_document.get("acknowledgement_status") != "Recibido":
        raise ValueError("Solo se pueden registrar e-CF recibidos técnicamente con ARECF válido.")
    if received_document.get("company") != company:
        raise ValueError("El e-CF recibido pertenece a otra empresa.")

    normalized_rnc = re.sub(r"\D", "", str(supplier_tax_id or ""))
    if not normalized_rnc or normalized_rnc != re.sub(r"\D", "", str(received_document.get("rnc_emisor") or "")):
        raise ValueError("El RNC del proveedor no coincide con el emisor del e-CF recibido.")
    if received_document.get("supplier") and received_document.get("supplier") != supplier:
        raise ValueError("El proveedor del e-CF recibido no coincide con el proveedor de la factura.")
    if str(received_document.get("ecf_type") or "") != str(ecf_type or ""):
        raise ValueError("El tipo de e-CF no coincide con el comprobante recibido.")
    if str(received_document.get("encf") or "") != str(encf or ""):
        raise ValueError("El e-NCF no coincide con el comprobante recibido.")

    linked_invoice = received_document.get("purchase_invoice")
    allowed_invoice_names = {str(value).strip() for value in (invoice_name, amended_from) if value}
    received_name = received_document.get("name")
    already_linked_to_invoice = bool(
        existing_invoice_received_document
        and received_name
        and str(existing_invoice_received_document).strip() == str(received_name).strip()
    )
    if (
        linked_invoice
        and str(linked_invoice).strip() not in allowed_invoice_names
        and not already_linked_to_invoice
        and not amended_from
    ):
        raise ValueError("Este e-CF recibido ya está asociado a otra factura de compra.")


def validate_received_ecf_deletion(received_document):
    """Allow local removal only before any commercial approval decision or transmission."""
    if received_document.get("document_kind") != "e-CF recibido":
        raise ValueError("Solo se puede eliminar un e-CF recibido, no una aprobación comercial recibida.")

    approval_fields = (
        "commercial_status",
        "commercial_reason",
        "commercial_approval_file",
        "commercial_approval_generated_at",
        "dgii_approval_submission_status",
        "dgii_approval_response",
        "dgii_approval_sent_at",
        "supplier_approval_delivery_status",
        "supplier_approval_response",
        "supplier_approval_ack_file",
        "supplier_approval_sent_at",
    )
    if any(received_document.get(fieldname) for fieldname in approval_fields):
        raise ValueError(
            "No se puede eliminar el e-CF porque ya tiene una decisión comercial o un envío iniciado."
        )


def get_received_ecf_validation_invoice_name(
    invoice_name,
    received_document,
    verified_amended_from=None,
    existing_invoice_received_document=None,
):
    """Return the invoice name that legitimately owns this received e-CF link."""
    received_name = received_document.get("name")
    linked_invoice = received_document.get("purchase_invoice")
    if (
        existing_invoice_received_document
        and received_name
        and str(existing_invoice_received_document).strip() == str(received_name).strip()
        and linked_invoice
    ):
        return linked_invoice

    return verified_amended_from or invoice_name


def get_purchase_invoice_ecf_duplicate_exclusions(invoice_name=None, verified_amended_from=None):
    """Return only the current invoice and its verified amended source for duplicate checks."""
    return list(dict.fromkeys(value for value in (invoice_name, verified_amended_from) if value))


def received_ecf_link_belongs_to_invoice(invoice_name, linked_invoice):
    """Check that a received e-CF reverse link belongs to the given purchase invoice."""
    return bool(
        invoice_name
        and linked_invoice
        and str(invoice_name).strip() == str(linked_invoice).strip()
    )


def is_verified_amended_purchase_invoice(
    source_invoice,
    company,
    supplier,
    received_name,
    received_purchase_invoice=None,
):
    """Check that a cancelled source invoice is linked to this received e-CF."""
    if (
        not source_invoice
        or int(source_invoice.get("docstatus") or 0) != 2
        or source_invoice.get("company") != company
        or source_invoice.get("supplier") != supplier
    ):
        return False

    source_name = str(source_invoice.get("name") or "").strip()
    return bool(
        (received_name and source_invoice.get("dgii_received_document") == received_name)
        or (
            source_name
            and received_purchase_invoice
            and source_name == str(received_purchase_invoice).strip()
        )
    )


def is_valid_amended_purchase_invoice(source_invoice, company, supplier):
    """Check that an amended-from source is a cancelled invoice for this supplier and company."""
    return bool(
        source_invoice
        and int(source_invoice.get("docstatus") or 0) == 2
        and source_invoice.get("company") == company
        and source_invoice.get("supplier") == supplier
    )


def is_matching_amended_purchase_invoice(source_invoice, company, supplier, ecf_type, encf):
    """Check whether an amended-from invoice owns the same supplier e-NCF."""
    if not is_valid_amended_purchase_invoice(source_invoice, company, supplier):
        return False

    try:
        source_type, source_encf = validate_purchase_ecf_details(
            source_invoice.get("dgii_ecf_type"), source_invoice.get("dgii_encf")
        )
        current_type, current_encf = validate_purchase_ecf_details(ecf_type, encf)
    except ValueError:
        return False

    return bool(source_encf and current_encf and source_type == current_type and source_encf == current_encf)


def amended_purchase_ecf_requires_new_number(ecf_document, ecf_type):
    """Do not reuse a finalized e-CF 41 number on an amended purchase invoice."""
    if (
        not ecf_document
        or str(ecf_document.get("ecf_type") or "") != "41"
        or str(ecf_type or "") != "41"
    ):
        return False
    commercial_status = " ".join(
        str(ecf_document.get("commercial_status") or "").replace("_", " ").split()
    ).casefold()
    if (
        commercial_status in {"aceptado", "rechazado"}
        or ecf_document.get("commercial_approval_file")
        or ecf_document.get("commercial_approval_received_at")
    ):
        return True

    status = " ".join(str(ecf_document.get("dgii_status") or "").replace("_", " ").split()).casefold()
    return status in {"aceptado", "aceptado condicional"}


def validate_ecf41_supplier_registration(supplier_not_registered: bool | int | str) -> None:
    """Limit e-CF 41 generation to suppliers identified as unregistered in DGII."""
    if not _is_checked(supplier_not_registered):
        raise ValueError("El e-CF 41 solo se puede generar para un proveedor marcado como no registrado en DGII.")


def can_reuse_amended_ecf(document, ecf_type: str) -> bool:
    """Allow an amended source to keep its reserved number only before signing or transmission."""
    if not document or str(document.get("ecf_type") or "") != str(ecf_type):
        return False

    if (
        document.get("signed_xml")
        or document.get("submission_xml")
        or document.get("track_id")
        or document.get("dgii_status") != "No enviado"
        or document.get("sequence_usage_status") not in (None, "", "No informado")
    ):
        raise ValueError(
            "El e-CF anterior está firmado, transmitido o tiene seguimiento DGII; "
            "no se reutilizará su e-NCF en la factura rectificada."
        )
    return True


def _is_checked(value: bool | int | str) -> bool:
    return value is True or str(value).strip().lower() in {"1", "true", "yes", "on"}