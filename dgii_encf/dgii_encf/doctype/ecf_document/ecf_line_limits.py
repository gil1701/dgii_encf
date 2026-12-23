from decimal import Decimal, InvalidOperation


ECF_XML_ITEM_LIMITS = {
    "31": 1000,
    "32": 1000,
    "33": 10000,
    "34": 10000,
    "41": 1000,
    "43": 1000,
    "44": 1000,
    "45": 1000,
    "46": 1000,
    "47": 1000,
}
STANDARD_RI_ITEM_LIMIT = 1000
ECF32_SMALL_CONSUMER_RI_ITEM_LIMIT = 10000
ECF32_SMALL_CONSUMER_THRESHOLD_DOP = Decimal("250000.00")


def ecf_xml_line_limit(ecf_type):
    normalized_type = str(ecf_type or "").strip()
    if normalized_type not in ECF_XML_ITEM_LIMITS:
        raise ValueError(f"El tipo de e-CF {normalized_type or '(vacío)'} no tiene un límite XML configurado.")
    return ECF_XML_ITEM_LIMITS[normalized_type]


def ecf_ri_line_limit(ecf_type, total_dop):
    normalized_type = str(ecf_type or "").strip()
    if normalized_type != "32":
        return STANDARD_RI_ITEM_LIMIT
    try:
        total = abs(Decimal(str(total_dop)))
    except (InvalidOperation, TypeError, ValueError):
        return STANDARD_RI_ITEM_LIMIT
    if total.is_finite() and total < ECF32_SMALL_CONSUMER_THRESHOLD_DOP:
        return ECF32_SMALL_CONSUMER_RI_ITEM_LIMIT
    return STANDARD_RI_ITEM_LIMIT


def effective_ecf_line_limit(ecf_type, total_dop):
    return min(ecf_xml_line_limit(ecf_type), ecf_ri_line_limit(ecf_type, total_dop))


def validate_ecf_line_count(ecf_type, total_dop, line_count, *, enforce_xml_schema_limit=False):
    try:
        line_count = int(line_count)
    except (TypeError, ValueError) as error:
        raise ValueError("La cantidad de líneas del e-CF no es válida.") from error
    if line_count < 0:
        raise ValueError("La cantidad de líneas del e-CF no puede ser negativa.")
    limit = (
        effective_ecf_line_limit(ecf_type, total_dop)
        if enforce_xml_schema_limit
        else ecf_ri_line_limit(ecf_type, total_dop)
    )
    if line_count > limit:
        raise ValueError(
            f"El e-CF {ecf_type} contiene {line_count} líneas; el límite efectivo de {limit} líneas "
            "según el XSD DGII instalado y la representación impresa es menor."
        )