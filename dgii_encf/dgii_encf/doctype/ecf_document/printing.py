import base64
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from html import escape
from html.parser import HTMLParser
from io import BytesIO
from urllib.parse import quote, urlencode

from lxml import etree

from dgii_encf.dgii_encf.doctype.ecf_document.ecf_type_labels import (
    ECF_TYPE_LABELS,
    get_ecf_type_description,
)
from dgii_encf.dgii_encf.doctype.ecf_document.ecf_line_limits import validate_ecf_line_count


DGII_ENVIRONMENTS = {
    "TesteCF": ("ecf.dgii.gov.do", "testecf"),
    "CerteCF": ("ecf.dgii.gov.do", "certecf"),
    "eCF": ("ecf.dgii.gov.do", "ecf"),
}
QR_BASE_VERSION = 8
QR_PNG_BOX_SIZE = 8
QR_PRINT_SIZE_MM = 22
QR_QUIET_ZONE_MM = 3
ITBIS_RATES = {"1": Decimal("18"), "2": Decimal("16"), "3": Decimal("0"), "4": Decimal("0")}
ITBIS_LABELS = {"1": "ITBIS 18%", "2": "ITBIS 16%", "3": "ITBIS 0%", "4": "Exento"}
UNIT_LABELS = {
    "1": "Barril",
    "2": "Bolsa",
    "3": "Bote",
    "4": "Bultos",
    "5": "Botella",
    "6": "Caja/Cajón",
    "7": "Cajetilla",
    "8": "Centímetro",
    "9": "Cilindro",
    "10": "Conjunto",
    "11": "Contenedor",
    "12": "Día",
    "13": "Docena",
    "14": "Fardo",
    "15": "Galones",
    "16": "Grado",
    "17": "Gramo",
    "18": "Granel",
    "19": "Hora",
    "20": "Huacal",
    "21": "Kilogramo",
    "22": "Kilovatio Hora",
    "23": "Libra",
    "24": "Litro",
    "25": "Lote",
    "26": "Metro",
    "27": "Metro Cuadrado",
    "28": "Metro Cúbico",
    "29": "Millones de Unidades Térmicas",
    "30": "Minuto",
    "31": "Paquete",
    "32": "Par",
    "33": "Pie",
    "34": "Pieza",
    "35": "Rollo",
    "36": "Sobre",
    "37": "Segundo",
    "38": "Tanque",
    "39": "Tonelada",
    "40": "Tubo",
    "41": "Yarda",
    "42": "Yarda cuadrada",
    "43": "Unidad",
    "44": "Elemento",
    "45": "Millar",
    "46": "Saco",
    "47": "Lata",
    "48": "Display",
    "49": "Bidón",
    "50": "Ración",
    "51": "Quintal",
    "52": "Gross Register Tonnage (toneladas de registro bruto)",
    "53": "Pie cuadrado",
    "54": "Pasajero",
    "55": "Pulgadas",
    "56": "Parqueo barcos en muelle",
    "57": "Bandeja",
    "58": "Hectárea",
    "59": "Mililitro",
    "60": "Miligramo",
    "61": "Onzas",
    "62": "Onzas Troy",
}
FIELD_LABELS = {
    "FechaVencimientoSecuencia": "Vencimiento de secuencia",
    "TipoIngresos": "Tipo de ingresos",
    "TipoPago": "Tipo de pago",
    "FechaLimitePago": "Fecha límite de pago",
    "NumeroOrdenCompra": "Orden de compra",
    "FechaOrdenCompra": "Fecha de orden de compra",
    "NumeroFacturaInterna": "Número de factura interna",
    "NumeroPedidoInterno": "Número de pedido interno",
    "NumeroLinea": "Línea",
    "IndicadorFacturacion": "Indicador de facturación",
    "NombreItem": "Artículo / servicio",
    "DescripcionItem": "Descripción",
    "CantidadItem": "Cantidad",
    "UnidadMedida": "Unidad de medida",
    "PrecioUnitarioItem": "Precio unitario",
    "MontoItem": "Valor",
    "DescuentoMonto": "Descuento",
    "RecargoMonto": "Recargo",
    "MontoGravadoTotal": "Subtotal gravado",
    "MontoGravadoI1": "Base gravada ITBIS 18%",
    "MontoGravadoI2": "Base gravada ITBIS 16%",
    "MontoGravadoI3": "Base gravada ITBIS 0%",
    "MontoExento": "Subtotal exento",
    "TotalITBIS": "Total ITBIS",
    "TotalITBIS1": "ITBIS 18%",
    "TotalITBIS2": "ITBIS 16%",
    "TotalITBIS3": "ITBIS 0%",
    "MontoImpuestoAdicional": "Otros impuestos adicionales",
    "MontoImpuestoSelectivoConsumoEspecifico": "Total ISC específico",
    "MontoImpuestoSelectivoConsumoAdvalorem": "Total ISC ad valorem",
    "OtrosImpuestosAdicionales": "Otros impuestos adicionales",
    "MontoTotal": "Monto total",
    "MontoNoFacturable": "Monto no facturable",
    "TotalITBISRetenido": "Total ITBIS retenido",
    "TotalISRRetencion": "Total ISR retenido",
    "MontoITBISRetenido": "ITBIS retenido",
    "MontoISRRetenido": "ISR retenido",
    "NCFModificado": "NCF/e-NCF modificado",
    "eNCFModificado": "e-NCF modificado",
    "FechaNCFModificado": "Fecha del comprobante modificado",
    "CodigoModificacion": "Código de modificación",
    "RazonModificacion": "Razón de modificación",
    "RNCEmisor": "RNC/Cédula emisor",
    "RazonSocialEmisor": "Razón social emisor",
    "NombreComercial": "Nombre comercial",
    "DireccionEmisor": "Dirección emisor",
    "FechaEmision": "Fecha de emisión",
    "RNCComprador": "RNC/Cédula comprador",
    "IdentificadorExtranjero": "Identificación extranjera",
    "RazonSocialComprador": "Razón social comprador",
    "DireccionComprador": "Dirección comprador",
    "PaisComprador": "País del comprador",
    "FechaEmbarque": "Fecha de embarque",
    "NumeroEmbarque": "Número de embarque",
    "NumeroContenedor": "Número de contenedor",
    "GradosAlcohol": "Grados de alcohol (%)",
    "CantidadReferencia": "Cantidad de referencia",
    "UnidadReferencia": "Unidad de referencia",
    "CantidadBulto": "Cantidad de bultos",
    "UnidadBulto": "Unidad de bultos",
    "VolumenBulto": "Volumen de bultos",
    "UnidadVolumen": "Unidad de volumen",
    "NombrePuertoEmbarque": "Puerto de embarque",
    "CondicionesEntrega": "Condiciones de entrega",
    "TotalFob": "Total FOB",
    "Seguro": "Seguro",
    "Flete": "Flete",
    "OtrosGastos": "Otros gastos",
    "RegimenAduanero": "Régimen aduanero",
    "NombrePuertoSalida": "Puerto de salida",
    "NombrePuertoDesembarque": "Puerto de desembarque",
    "FechaHoraFirma": "Fecha de firma digital",
    "IndicadorBienoServicio": "Tipo de ítem",
    "PrecioUnitarioReferencia": "Precio unitario de referencia",
    "NumeroRegistro": "Número de registro",
    "CodigoVendedor": "Código del vendedor",
    "CodigoComprador": "Código del comprador",
    "ContactoComprador": "Contacto del comprador",
    "TelefonoAdicional": "Teléfono adicional",
    "CorreoEmisor": "Correo del emisor",
    "CorreoComprador": "Correo del comprador",
    "Municipio": "Municipio",
    "Provincia": "Provincia",
    "SubtotalMontoGravadoPagina": "Subtotal gravado página",
    "SubtotalMontoGravado1Pagina": "Base gravada ITBIS 18% página",
    "SubtotalMontoGravado2Pagina": "Base gravada ITBIS 16% página",
    "SubtotalMontoGravado3Pagina": "Base gravada ITBIS 0% página",
    "SubtotalExentoPagina": "Subtotal exento página",
    "SubtotalItbisPagina": "ITBIS página",
    "SubtotalItbis1Pagina": "ITBIS 18% página",
    "SubtotalItbis2Pagina": "ITBIS 16% página",
    "SubtotalItbis3Pagina": "ITBIS 0% página",
    "SubtotalImpuestoAdicionalPagina": "Impuestos adicionales página",
    "SubtotalImpuestoSelectivoConsumoEspecificoPagina": "ISC específico página",
    "SubtotalOtrosImpuesto": "Otros impuestos página",
    "MontoSubtotalPagina": "Monto subtotal página",
    "SubtotalMontoNoFacturablePagina": "Subtotal no facturable página",
}
PAYMENT_TYPES = {"1": "Contado", "2": "Crédito"}
PAYMENT_FORMS = {
    "1": "Efectivo",
    "2": "Cheque / transferencia / depósito",
    "3": "Tarjeta de crédito / débito",
    "4": "Venta a crédito",
    "5": "Bonos o certificados de regalo",
    "6": "Permuta",
    "7": "Nota de crédito",
    "8": "Otras formas de pago",
}
MODIFICATION_CODE_LABELS = {
    "1": "Anula el NCF modificado",
    "2": "Corrige Texto del Comprobante Fiscal modificado",
    "3": "Corrige montos del NCF modificado",
    "4": "Reemplazo NCF emitido en contingencia",
    "5": "Referencia Factura Consumo Electrónica",
}
ADJUSTMENT_TYPE_LABELS = {"D": "Descuento", "R": "Recargo"}
PAGE_SUBTOTAL_TAGS = {
    "SubtotalMontoGravadoPagina",
    "SubtotalMontoGravado1Pagina",
    "SubtotalMontoGravado2Pagina",
    "SubtotalMontoGravado3Pagina",
    "SubtotalExentoPagina",
    "SubtotalItbisPagina",
    "SubtotalItbis1Pagina",
    "SubtotalItbis2Pagina",
    "SubtotalItbis3Pagina",
    "SubtotalImpuestoAdicionalPagina",
    "SubtotalImpuestoSelectivoConsumoEspecificoPagina",
    "SubtotalOtrosImpuesto",
    "MontoSubtotalPagina",
    "SubtotalMontoNoFacturablePagina",
}


def build_dgii_qr_url(
    ecf_type,
    environment,
    issuer_rnc,
    buyer_rnc,
    encf,
    issue_date,
    total,
    signature_datetime,
    security_code,
    currency="DOP",
):
    """Build the official DGII timbre URL, including the RFCE variant for small e-CF 32."""
    if environment not in DGII_ENVIRONMENTS:
        raise ValueError("Configura un ambiente DGII oficial para generar el código QR.")
    try:
        amount = Decimal(str(total))
    except (InvalidOperation, TypeError, ValueError) as error:
        raise ValueError("El monto total no es válido para generar el código QR DGII.") from error
    if not amount.is_finite():
        raise ValueError("El monto total no es válido para generar el código QR DGII.")
    code = str(security_code or "").strip()
    if len(code) != 6 or not all(character.isalnum() or character in "+/" for character in code):
        raise ValueError("El código de seguridad DGII debe contener seis caracteres.")

    host, path_environment = DGII_ENVIRONMENTS[environment]
    if str(ecf_type) == "32" and str(currency or "").upper() == "DOP" and amount < Decimal("250000"):
        params = {
            "RncEmisor": issuer_rnc,
            "ENCF": encf,
            "MontoTotal": _format_decimal(amount),
            "CodigoSeguridad": code,
        }
        return _query_url("https://fc.dgii.gov.do", f"/{path_environment}/ConsultaTimbreFC", params)

    params = {"RncEmisor": issuer_rnc}
    if buyer_rnc:
        params["RncComprador"] = buyer_rnc
    params.update(
        {
            "ENCF": encf,
            "FechaEmision": _format_dgii_date(issue_date),
            "MontoTotal": _format_decimal(amount),
            "FechaFirma": _format_dgii_datetime(signature_datetime),
            "CodigoSeguridad": code,
        }
    )
    return _query_url(f"https://{host}", f"/{path_environment}/ConsultaTimbre", params)


def extract_ecf_print_data(xml_content):
    """Read RI values from the signed e-CF XML, never from mutable invoice fields."""
    if isinstance(xml_content, str):
        xml_content = xml_content.encode("utf-8")
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False)
    try:
        root = etree.fromstring(xml_content, parser)
    except (TypeError, etree.XMLSyntaxError) as error:
        raise ValueError("El XML firmado no es válido para generar la representación impresa.") from error
    if root.getroottree().docinfo.doctype or _local_name(root) != "ECF":
        raise ValueError("La representación impresa requiere un XML e-CF válido y sin DOCTYPE.")

    header = _child(root, "Encabezado")
    id_doc = _child(header, "IdDoc")
    issuer = _child(header, "Emisor")
    buyer = _child(header, "Comprador")
    totals_element = _child(header, "Totales")
    other_currency_element = _child(header, "OtraMoneda")
    ecf_type = _text(id_doc, "TipoeCF")
    if ecf_type not in ECF_TYPE_LABELS:
        raise ValueError("El tipo de e-CF del XML no tiene una representación impresa configurada.")
    signature_value = _text_by_path(root, "SignatureValue")
    security_code = "".join(signature_value.split())[:6]
    if len(security_code) != 6:
        raise ValueError("El XML firmado no contiene el código de seguridad requerido por DGII.")

    indicator_includes_tax = _text(id_doc, "IndicadorMontoGravado") == "1"
    items = []
    details = _child(root, "DetallesItems")
    for item in _children(details, "Item"):
        other_currency_detail = _child(item, "OtraMonedaDetalle")
        amount = _decimal(_text(item, "MontoItem"))
        indicator = _text(item, "IndicadorFacturacion")
        rate = ITBIS_RATES.get(indicator, Decimal("0"))
        tax_amount = Decimal("0")
        if indicator_includes_tax and rate:
            tax_amount = (amount * rate / (Decimal("100") + rate)).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            value = amount - tax_amount
        else:
            value = amount
            if rate:
                tax_amount = (amount * rate / Decimal("100")).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
        unit_code = _text(item, "UnidadMedida")
        unit_code_key = unit_code.lstrip("0") or "0"
        retention = _child(item, "Retencion")
        item_additional = _labelled_values(
            item,
            {
                "NumeroLinea", "IndicadorFacturacion", "NombreItem", "DescripcionItem",
                "IndicadorBienoServicio", "CantidadItem", "UnidadMedida", "PrecioUnitarioItem",
                "MontoItem", "DescuentoMonto", "RecargoMonto", "TablaSubDescuento", "TablaSubRecargo",
                "Retencion",
            },
        )
        items.append(
            {
                "line_number": _text(item, "NumeroLinea"),
                "quantity": _text(item, "CantidadItem"),
                "description": _normalize_item_description(
                    _text(item, "DescripcionItem") or _text(item, "NombreItem")
                ),
                "name": _text(item, "NombreItem"),
                "item_type": {"1": "Bien", "2": "Servicio"}.get(
                    _text(item, "IndicadorBienoServicio"), ""
                ),
                "is_exempt": indicator == "4",
                "unit": UNIT_LABELS.get(unit_code_key, unit_code),
                "unit_code": unit_code,
                "unit_price": _text(item, "PrecioUnitarioItem"),
                "discount": _text(item, "DescuentoMonto"),
                "surcharge": _text(item, "RecargoMonto"),
                "tax_label": ITBIS_LABELS.get(indicator, "Impuesto"),
                "tax_amount": _format_decimal(tax_amount),
                "value": _format_decimal(value),
                "amount": _format_decimal(amount),
                "foreign_unit_price": _text(other_currency_detail, "PrecioOtraMoneda"),
                "foreign_discount": _text(other_currency_detail, "DescuentoOtraMoneda"),
                "foreign_amount": _text(other_currency_detail, "MontoItemOtraMoneda"),
                "itbis_withheld": _text(retention, "MontoITBISRetenido"),
                "isr_withheld": _text(retention, "MontoISRRetenido"),
                "additional_rows": item_additional,
            }
        )

    if not items:
        raise ValueError("El XML firmado no contiene líneas para imprimir.")

    totals = {}
    for element in _children(totals_element):
        tag = _local_name(element)
        if (
            tag not in {"ITBIS1", "ITBIS2", "ITBIS3"}
            and not len(element)
            and element.text
            and element.text.strip()
        ):
            totals[tag] = element.text.strip()
    additional_taxes = _child(totals_element, "ImpuestosAdicionales")
    for additional_tax in _children(additional_taxes, "ImpuestoAdicional"):
        for tag in (
            "MontoImpuestoSelectivoConsumoEspecifico",
            "MontoImpuestoSelectivoConsumoAdvalorem",
            "OtrosImpuestosAdicionales",
        ):
            value = _text(additional_tax, tag)
            if value:
                totals[tag] = _format_decimal(_decimal(totals.get(tag, "0")) + _decimal(value))
    validate_ecf_line_count(ecf_type, totals.get("MontoTotal"), len(items))
    references = _child(root, "InformacionReferencia")
    reference_rows = _labelled_values(references)
    for row in reference_rows:
        if row["label"] == FIELD_LABELS["CodigoModificacion"]:
            row["value"] = MODIFICATION_CODE_LABELS.get(row["value"], row["value"])
    additional_rows = []
    displayed_fields = {
        "IdDoc": {
            "TipoeCF", "eNCF", "FechaVencimientoSecuencia", "TipoIngresos", "TipoPago", "FechaLimitePago",
            "TablaFormasPago", "IndicadorMontoGravado",
        },
        "Emisor": {
            "RNCEmisor", "RazonSocialEmisor", "NombreComercial", "Sucursal", "DireccionEmisor",
            "Municipio", "Provincia", "TablaTelefonoEmisor", "CorreoEmisor", "FechaEmision",
        },
        "Comprador": {
            "RNCComprador", "IdentificadorExtranjero", "RazonSocialComprador", "DireccionComprador",
            "PaisComprador", "CorreoComprador",
        },
    }
    for section_name in ("IdDoc", "Emisor", "Comprador", "InformacionesAdicionales", "Transporte", "OtraMoneda"):
        section = _child(header, section_name)
        additional_rows.extend(_labelled_values(section, displayed_fields.get(section_name, set())))
    additional_rows.extend(
        _labelled_values(
            _child(header, "Totales"),
            set(FIELD_LABELS) | {"ImpuestosAdicionales", "ITBIS1", "ITBIS2", "ITBIS3"},
        )
    )
    additional_rows.extend(_labelled_values(_child(root, "DescuentosORecargos")))
    additional_rows.extend(_labelled_values(_child(root, "Paginacion")))
    display_additional_rows = []
    for section_name in ("InformacionesAdicionales", "Transporte"):
        display_additional_rows.extend(_labelled_values(_child(header, section_name)))
    global_adjustments = _extract_global_adjustments(root)
    pagination = _extract_print_pagination(root, items)
    payment_rows = []
    payment_forms = _child(id_doc, "TablaFormasPago")
    for payment in _children(payment_forms, "FormaDePago"):
        code = _text(payment, "FormaPago")
        payment_rows.append(
            {
                "label": PAYMENT_FORMS.get(code, f"Forma de pago {code}"),
                "value": _text(payment, "MontoPago"),
            }
        )

    return {
        "ecf_type": ecf_type,
        "ecf_type_label": ECF_TYPE_LABELS[ecf_type],
        "deferred_submission": _text(id_doc, "IndicadorEnvioDiferido") == "1",
        "encf": _text(id_doc, "eNCF"),
        "sequence_expiry": _text(id_doc, "FechaVencimientoSecuencia"),
        "issue_date": _text(issuer, "FechaEmision"),
        "signature_datetime": _format_dgii_datetime(_text_by_path(root, "FechaHoraFirma")),
        "security_code": security_code,
        "payment_type": PAYMENT_TYPES.get(_text(id_doc, "TipoPago"), _text(id_doc, "TipoPago")),
        "due_date": _text(id_doc, "FechaLimitePago"),
        "issuer": {
            "tax_id": _text(issuer, "RNCEmisor"),
            "name": _text(issuer, "RazonSocialEmisor"),
            "commercial_name": _text(issuer, "NombreComercial"),
            "branch": _text(issuer, "Sucursal"),
            "address": _text(issuer, "DireccionEmisor"),
            "municipality": _text(issuer, "Municipio"),
            "province": _text(issuer, "Provincia"),
            "phones": [element.text.strip() for element in _children(_child(issuer, "TablaTelefonoEmisor"), "TelefonoEmisor") if element.text],
            "email": _text(issuer, "CorreoEmisor"),
        },
        "buyer": {
            "tax_id": _text(buyer, "RNCComprador"),
            "foreign_id": _text(buyer, "IdentificadorExtranjero"),
            "name": _text(buyer, "RazonSocialComprador"),
            "address": _text(buyer, "DireccionComprador"),
            "country": _text(buyer, "PaisComprador"),
            "email": _text(buyer, "CorreoComprador"),
        },
        "items": items,
        "totals": totals,
        "reference_rows": reference_rows,
        "additional_rows": additional_rows,
        "display_additional_rows": display_additional_rows,
        "global_adjustments": global_adjustments,
        "pagination": pagination,
        "payment_rows": payment_rows,
        "currency": "DOP",
        "other_currency": {
            "code": _text(other_currency_element, "TipoMoneda"),
            "exchange_rate": _text(other_currency_element, "TipoCambio"),
            "total": _text(other_currency_element, "MontoTotalOtraMoneda"),
        } if other_currency_element is not None else None,
    }


def _extract_global_adjustments(root):
    adjustments = []
    section = _child(root, "DescuentosORecargos")
    for element in _children(section, "DescuentoORecargo"):
        adjustment_type = _text(element, "TipoAjuste")
        adjustments.append(
            {
                "type": ADJUSTMENT_TYPE_LABELS.get(adjustment_type, "Ajuste"),
                "description": _text(element, "DescripcionDescuentooRecargo"),
                "value_type": _text(element, "TipoValor"),
                "value": _text(element, "ValorDescuentooRecargo"),
                "amount": _text(element, "MontoDescuentooRecargo"),
                "foreign_amount": _text(element, "MontoDescuentooRecargoOtraMoneda"),
            }
        )
    return adjustments


def _extract_print_pagination(root, items):
    section = _child(root, "Paginacion")
    if section is None:
        return []

    page_elements = _children(section, "Pagina")
    if not page_elements:
        raise ValueError("La paginación del XML firmado no contiene páginas.")

    numbered_items = []
    seen_item_numbers = set()
    for item in items:
        try:
            line_number = int(item.get("line_number"))
        except (TypeError, ValueError) as error:
            raise ValueError("La paginación requiere números de línea válidos en los ítems.") from error
        if line_number < 1 or line_number in seen_item_numbers:
            raise ValueError("La paginación contiene números de línea duplicados o inválidos.")
        seen_item_numbers.add(line_number)
        numbered_items.append((line_number, item))

    pages = []
    assigned_lines = set()
    previous_page_end = 0
    for expected_page_number, page in enumerate(page_elements, start=1):
        try:
            page_number = int(_text(page, "PaginaNo"))
            line_from = int(_text(page, "NoLineaDesde"))
            line_to = int(_text(page, "NoLineaHasta"))
        except (TypeError, ValueError) as error:
            raise ValueError("La paginación requiere número de página y rango de líneas completos.") from error

        if page_number != expected_page_number or line_from < 1 or line_to < line_from:
            raise ValueError("La paginación del XML firmado tiene páginas o rangos fuera de orden.")
        if line_from <= previous_page_end:
            raise ValueError("Los rangos de paginación del XML firmado se solapan.")

        page_items = []
        for line_number, item in numbered_items:
            if line_from <= line_number <= line_to:
                if line_number in assigned_lines:
                    raise ValueError("Los rangos de paginación repiten una línea del XML firmado.")
                assigned_lines.add(line_number)
                page_items.append(item)
        if not page_items:
            raise ValueError("Un rango de paginación no contiene líneas del XML firmado.")

        subtotals = []
        for value_element in page.iterdescendants():
            tag = _local_name(value_element)
            if tag in PAGE_SUBTOTAL_TAGS and value_element.text and value_element.text.strip():
                subtotals.append(
                    {
                        "label": FIELD_LABELS[tag],
                        "value": value_element.text.strip(),
                    }
                )
        pages.append(
            {
                "page_number": page_number,
                "line_from": line_from,
                "line_to": line_to,
                "items": page_items,
                "subtotals": subtotals,
            }
        )
        previous_page_end = line_to

    if assigned_lines != seen_item_numbers:
        raise ValueError("La paginación del XML firmado no cubre exactamente todas las líneas.")
    return pages


def render_ecf_print_html(data, qr_data_uri, environment="eCF", dgii_status="Aceptado", contingency=False):
    """Render a self-contained printable representation with escaped XML content."""
    issuer = data["issuer"]
    buyer = data["buyer"]
    currency = data.get("currency") or "DOP"
    totals = data.get("totals") or {}
    currency_label = _currency_label(currency)
    column_count = 7
    quantity_width, description_width = 14, 16
    price_width, tax_width, discount_width, surcharge_width, value_width = 14, 14, 14, 14, 14

    def render_item_row(item):
        detail = _text_value(item.get("name") or item.get("description"))
        if item.get("is_exempt"):
            detail = f'<span class="exempt">E</span> {detail}'
        for pair in item.get("additional_rows", []):
            detail += (
                f'<div class="muted">{_text_value(pair.get("label"))}: '
                f'{_text_value(pair.get("value"))}</div>'
            )
        other_currency = data.get("other_currency") or {}
        if other_currency.get("code") and item.get("foreign_amount"):
            detail += (
                f'<div class="muted">{_text_value(other_currency["code"])}: '
                f'{_money_with_currency(item.get("foreign_amount"), other_currency["code"])}</div>'
            )
        withholding = []
        if item.get("itbis_withheld") and "TotalITBISRetenido" not in totals:
            withholding.append(f'ITBIS retenido: {_money(item["itbis_withheld"])}')
        if item.get("isr_withheld") and "TotalISRRetencion" not in totals:
            withholding.append(f'ISR retenido: {_money(item["isr_withheld"])}')
        tax_html = "-" if item.get("is_exempt") else _money(item.get("tax_amount"))
        if withholding:
            tax_html += f'<div class="muted">{" · ".join(withholding)}</div>'
        quantity_html = _number(item.get("quantity"), 2)
        if item.get("unit"):
            quantity_html += f'<div class="muted unit">{_text_value(item["unit"])}</div>'
        return (
            '<tr class="item-row">'
            f'<td class="number">{quantity_html}</td>'
            f'<td>{detail}</td>'
            f'<td class="money">{_money(item.get("unit_price"))}</td>'
            f'<td class="money">{tax_html}</td>'
            f'<td class="money">{_money(item.get("discount")) or "-"}</td>'
            f'<td class="money">{_money(item.get("surcharge")) or "-"}</td>'
            f'<td class="money">{_money(item.get("value"))}</td>'
            "</tr>"
        )

    totals_html = _render_totals(totals, currency)
    totals_row = (
        f'<tr class="totals-row"><td class="totals-spacer" colspan="3"></td>'
        f'<td class="totals-cell" colspan="4">{totals_html}</td></tr>'
    )
    refs_html = _render_pairs("Referencia del comprobante", data["reference_rows"])
    additional_html = _render_pairs(
        "Información adicional", data.get("display_additional_rows", [])
    )
    adjustments_html = _render_global_adjustments(
        data.get("global_adjustments", []),
        currency,
        (data.get("other_currency") or {}).get("code"),
    )
    expiry_html = _field("Vencimiento de secuencia", data.get("sequence_expiry"))
    due_html = _field("Fecha límite de pago", data.get("due_date"))
    buyer_id = buyer.get("tax_id") or buyer.get("foreign_id")
    buyer_html = ""
    if buyer.get("name") or buyer_id or buyer.get("address"):
        buyer_html = (
            '<section class="buyer">'
            f'<div><strong>Razón social cliente:</strong> {_text_value(buyer.get("name"))}</div>'
            f'{_field("RNC / Cédula / Identificación", buyer_id)}'
            f'{_field("Dirección cliente", buyer.get("address"))}'
            f'{_field("País", buyer.get("country"))}'
            f'{_field("Correo", buyer.get("email"))}'
            "</section>"
        )
    issuer_extra = "<br>".join(
        _text_value(value)
        for value in (
            issuer.get("commercial_name"),
            issuer.get("branch"),
            issuer.get("address"),
            ", ".join(filter(None, (issuer.get("municipality"), issuer.get("province")))),
            ", ".join(issuer.get("phones") or []),
            issuer.get("email"),
        )
        if value
    )
    test_notice = ""
    if environment in {"TesteCF", "CerteCF"}:
        test_notice = f'<div class="test-notice">Ambiente {escape(environment)}: documento de prueba, sin validez fiscal.</div>'
    contingency_notice = ""
    if contingency and dgii_status == "Fallo de red" and environment == "eCF" and not data.get("deferred_submission"):
        contingency_notice = (
            '<div class="contingency-notice">e-CF emitido en modalidad de Contingencia, el cual podrá ser '
            "consultado para su validez fiscal, a partir de las setenta y dos (72) horas.</div>"
        )
    deferred_notice = ""
    if data.get("deferred_submission") and environment == "eCF":
        try:
            consultation_hours = int(data.get("deferred_submission_deadline_hours") or 24)
        except (TypeError, ValueError):
            consultation_hours = 24
        if consultation_hours not in {24, 96}:
            consultation_hours = 24
        deferred_notice = (
            '<div class="contingency-notice"><strong>e-CF emitido en modalidad Envío Diferido.</strong> '
            f"Podrá consultarse a partir de las {consultation_hours} horas mediante el código QR para verificar "
            "su validez fiscal.</div>"
        )
    other_currency = data.get("other_currency") or {}
    other_currency_notice = ""
    if other_currency.get("code"):
        other_currency_total = _money_with_currency(other_currency.get("total"), other_currency["code"])
        other_currency_notice = (
            '<div class="currency-notice">Los importes principales están expresados en DOP. '
            f'Moneda de la operación: {_text_value(other_currency["code"])}; '
            f'tipo de cambio: {_text_value(other_currency.get("exchange_rate"))}; '
            f'total en otra moneda: {other_currency_total}.</div>'
        )
    pagination = data.get("pagination") or []
    pagination_enabled = len(pagination) > 1
    page_groups = pagination if pagination_enabled else [{"items": data["items"]}]
    qr_html = (
        '<div class="qr-block"><table><tr>'
        f'<td><img class="qr" src="{escape(qr_data_uri, quote=True)}" alt="Código QR de consulta DGII"></td>'
        '<td class="qr-captions">'
        f'<div><strong>Código de Seguridad:</strong> {_text_value(data.get("security_code"))}</div>'
        f'<div><strong>Fecha de Firma Digital:</strong> {_text_value(data.get("signature_datetime"))}</div>'
        "</td></tr></table></div>"
    )
    page_header = f"""<thead>
      <tr><td class="head-cell" colspan="{column_count}">
        <div class="issuer"><h2>{_text_value(issuer.get("name"))}</h2><div>{issuer_extra}</div>
          <div class="metadata"><strong>RNC/Cédula:</strong> {_text_value(issuer.get("tax_id"))}</div>
        </div>
        <div class="doc-title"><h1>{_text_value(data.get("ecf_type_label"))}</h1>
          <p><strong>e-NCF:</strong> {_text_value(data.get("encf"))}</p>
          {expiry_html}
          <p><strong>Fecha de emisión:</strong> {_text_value(data.get("issue_date"))}</p>
        </div>
        {test_notice}
        {contingency_notice}
        {deferred_notice}
        {other_currency_notice}
        {buyer_html}
        {refs_html}
        {additional_html}
        <div class="metadata"><strong>Tipo de pago:</strong> {_text_value(data.get("payment_type"))} {due_html}
          <strong>Moneda:</strong> {_text_value(data.get("currency") or "DOP")}</div>
      </td></tr>
      <tr class="columns">
        <th style="width:{quantity_width}%">Cantidad</th>
        <th style="width:{description_width}%">Descripción</th>
        <th style="width:{price_width}%">Precio {escape(currency_label)}</th>
        <th style="width:{tax_width}%">ITBIS {escape(currency_label)}</th>
        <th style="width:{discount_width}%">Descuento {escape(currency_label)}</th>
        <th style="width:{surcharge_width}%">Recargo {escape(currency_label)}</th>
        <th style="width:{value_width}%">Valor {escape(currency_label)}</th>
      </tr>
    </thead>"""
    page_tables = []
    for page_index, page in enumerate(page_groups):
        is_last_page = page_index == len(page_groups) - 1
        page_rows = []
        if pagination_enabled and not is_last_page:
            page_rows.append(
                f'<tr class="page-range-row"><td colspan="{column_count}">'
                f'<strong>Página {_text_value(page["page_number"])} de {_text_value(len(page_groups))}</strong>'
                f' · Líneas {_text_value(page["line_from"])}–{_text_value(page["line_to"])}'
                "</td></tr>"
            )
        page_rows.extend(render_item_row(item) for item in page["items"])
        if pagination_enabled and not is_last_page and page.get("subtotals"):
            subtotal_html = _render_pairs(
                "Subtotales de la página", page["subtotals"], money=True, currency=currency
            )
            page_rows.append(
                f'<tr class="page-subtotals-row"><td colspan="{column_count}">{subtotal_html}</td></tr>'
            )
        if is_last_page:
            if adjustments_html:
                page_rows.append(
                    f'<tr class="global-adjustments-row"><td colspan="{column_count}">'
                    f"{adjustments_html}</td></tr>"
                )
            page_rows.append(totals_row)
        page_class = ' class="ri-items ri-page"' if pagination_enabled else ' class="ri-items"'
        if pagination_enabled:
            page_class += f' data-page-number="{_text_value(page["page_number"])}"'
        page_tables.append(
            f'<table class="ri-page-frame"><tbody><tr><td class="ri-page-content">'
            f'<table{page_class}>{page_header}<tbody>{"".join(page_rows)}</tbody></table>'
            '</td></tr><tr class="ri-page-spacer"><td></td></tr></tbody>'
            f'<tfoot><tr><td class="ri-page-footer">{qr_html}</td></tr></tfoot></table>'
        )
    return f"""<meta charset="utf-8"><style>
@page {{ size: Letter; margin: 10mm 20mm 17mm; }}
@page {{ @bottom-right {{ content: "Página " counter(page) " de " counter(pages); font-size: 8pt; }} }}
* {{ box-sizing: border-box; }}
body {{ margin: 0; color: #111; font-family: Arial, Helvetica, sans-serif; font-size: 9pt; }}
.print-format {{ margin: 0 !important; padding: 0 !important; }}
.dgii-ri {{ width: 100%; }}
.ri-page-frame {{ width: 100%; height: 240mm; border-collapse: collapse; table-layout: fixed; }}
.ri-page-frame + .ri-page-frame {{ page-break-before: always; break-before: page; }}
.ri-page-frame .ri-page-content, .ri-page-frame .ri-page-spacer td, .ri-page-frame .ri-page-footer {{ border: 0; padding: 0; }}
.ri-page-frame .ri-page-content {{ vertical-align: top; }}
.ri-page-frame .ri-page-spacer td {{ height: 100%; }}
.ri-page-frame > tfoot {{ display: table-footer-group; }}
.ri-page-frame .ri-page-footer {{ height: 28mm; vertical-align: bottom; }}
.ri-items {{ width: 100%; border-collapse: collapse; table-layout: fixed; }}
.ri-page + .ri-page {{ page-break-before: always; break-before: page; }}
.ri-items thead {{ display: table-header-group; }}
.ri-items th, .ri-items td {{ border: 1px solid #999; padding: 3px; vertical-align: top; overflow-wrap: anywhere; font-size: 8pt; }}
.ri-items th {{ background: #e8e8e8; text-align: center; font-size: 7pt; font-weight: normal; color: #555; }}
.ri-items thead .head-cell {{ border: 0; padding: 0 0 12px; background: #fff; }}
.ri-items thead .columns th {{ font-size: 7pt; }}
.issuer {{ width: 54%; display: inline-block; vertical-align: top; }}
.doc-title {{ width: 45%; display: inline-block; vertical-align: top; text-align: right; }}
.doc-title h1 {{ font-size: 15pt; margin: 0 0 8px; color: #173a64; }}
.doc-title p {{ margin: 3px 0; }}
.issuer h2 {{ margin: 0 0 4px; font-size: 12pt; }}
.buyer {{ border-top: 2px solid #2a7fba; border-bottom: 2px solid #2a7fba; margin-top: 10px; padding: 8px 0; }}
.metadata {{ margin-top: 5px; }}
.number {{ text-align: right; }}
.money {{ text-align: right; white-space: nowrap; }}
.muted {{ color: #555; font-size: 8pt; margin-top: 2px; }}
.exempt {{ font-weight: bold; }}
.ri-items .totals-row {{ page-break-inside: avoid; }}
.ri-items .page-range-row, .ri-items .page-subtotals-row, .ri-items .global-adjustments-row {{ page-break-inside: avoid; }}
.ri-items .page-range-row td {{ border: 0; font-weight: bold; padding: 5mm 0 2mm; }}
.ri-items .totals-row > td {{ border: 0; padding: 2mm 0 0; vertical-align: top; }}
.ri-items .totals-spacer {{ width: 42.857%; }}
.ri-items .totals-cell {{ width: 57.143%; padding-left: 2px !important; }}
.totals {{ width: 100%; margin: 0; border-collapse: collapse; }}
.totals td {{ border: 1px solid #999; padding: 4px 6px; }}
.totals td:last-child {{ text-align: right; white-space: nowrap; }}
.totals .grand-total td {{ font-weight: bold; font-size: 11pt; }}
.extra-section {{ margin-top: 12px; page-break-inside: avoid; }}
.extra-section h3 {{ font-size: 9pt; margin: 0 0 5px; }}
.extra-section table {{ border-collapse: collapse; width: 100%; }}
.extra-section td {{ border-bottom: 1px solid #ccc; padding: 3px; }}
.qr-block {{ position: relative; top: 2mm; width: auto; margin: 0 0 0 -{QR_QUIET_ZONE_MM}mm; padding: {QR_QUIET_ZONE_MM}mm; }}
.qr-block table {{ width: auto; border-collapse: collapse; }}
.qr-block td {{ border: 0; padding: 0; vertical-align: bottom; }}
.qr-block .qr-captions {{ padding-left: 3mm; font-size: 8pt; white-space: nowrap; }}
.qr {{ display: block; margin: 0; width: {QR_PRINT_SIZE_MM}mm; height: {QR_PRINT_SIZE_MM}mm; }}
.test-notice {{ border: 1px solid #a33; color: #8a1f11; font-weight: bold; text-align: center; padding: 5px; margin: 8px 0; }}
.contingency-notice {{ border: 1px solid #a66a00; color: #704700; font-weight: bold; text-align: center; padding: 7px; margin: 8px 0; }}
.currency-notice {{ border: 1px solid #555; text-align: center; padding: 7px; margin: 8px 0; }}
</style>
<main class="dgii-ri">
  {''.join(page_tables)}
</main>"""


def render_deferred_temporary_html(data):
    items = data.get("items") or []
    if not items:
        raise ValueError("El documento temporal requiere al menos una línea legible de bienes o servicios.")
    if not data.get("issuer_name") or not data.get("issuer_tax_id"):
        raise ValueError("El documento temporal requiere la razón social y el RNC/cédula del emisor.")
    if not data.get("buyer_name") or not data.get("issue_date") or not data.get("total"):
        raise ValueError("El documento temporal requiere el comprador, la fecha de emisión y el monto total.")
    if not data.get("consultation_url") or not data.get("available_at"):
        raise ValueError("El documento temporal requiere un enlace seguro y la fecha de consulta.")

    item_rows = "".join(
        "<tr>"
        f"<td>{escape(str(item.get('description') or ''))}</td>"
        f"<td class=\"number\">{escape(str(item.get('quantity') or ''))}</td>"
        f"<td class=\"number\">{escape(str(item.get('unit_price') or ''))}</td>"
        f"<td class=\"number\">{escape(str(item.get('amount') or ''))}</td>"
        "</tr>"
        for item in items
    )
    tax_rows = "".join(
        "<tr>"
        f"<td>{escape(str(tax.get('label') or 'Impuesto'))}</td>"
        f"<td class=\"number\">{escape(str(tax.get('amount') or ''))}</td>"
        "</tr>"
        for tax in data.get("taxes") or []
        if tax.get("amount") not in (None, "")
    )
    consultation_url = escape(str(data["consultation_url"]), quote=True)
    issuer_address = escape(str(data.get("issuer_address") or ""))
    buyer_tax_id = escape(str(data.get("buyer_tax_id") or ""))
    buyer_address = escape(str(data.get("buyer_address") or ""))
    invoice_reference = escape(str(data.get("invoice_reference") or ""))
    subtotal = escape(str(data.get("subtotal") or ""))
    currency = escape(str(data.get("currency") or "DOP"))
    return f"""<style>
@page {{ size: A4; margin: 18mm; }}
* {{ box-sizing: border-box; }}
body {{ color: #111; font-family: Arial, Helvetica, sans-serif; font-size: 10pt; }}
.temporary {{ width: 100%; }}
.temporary h1 {{ font-size: 15pt; margin: 0 0 8px; }}
.temporary table {{ border-collapse: collapse; width: 100%; margin-top: 12px; }}
.temporary th, .temporary td {{ border: 1px solid #999; padding: 6px; vertical-align: top; }}
.temporary th {{ background: #e8e8e8; }}
.number {{ text-align: right; }}
.warning {{ border: 2px solid #a33; color: #8a1f11; font-size: 13pt; font-weight: bold; text-align: center; padding: 10px; margin: 14px 0; }}
.consultation {{ border: 1px solid #555; padding: 10px; margin-top: 14px; overflow-wrap: anywhere; }}
.total {{ font-size: 12pt; font-weight: bold; }}
</style>
<main class="temporary">
  <h1>Documento temporal para e-CF en modalidad de Envío Diferido</h1>
  <div class="warning">Documento no válido para fines fiscales</div>
  <section>
    <strong>Emisor:</strong> {escape(str(data['issuer_name']))}<br>
    <strong>RNC / Cédula del emisor:</strong> {escape(str(data['issuer_tax_id']))}<br>
    {f'<strong>Dirección:</strong> {issuer_address}<br>' if issuer_address else ''}
    <strong>Comprador:</strong> {escape(str(data['buyer_name']))}<br>
    {f'<strong>RNC / Cédula del comprador:</strong> {buyer_tax_id}<br>' if buyer_tax_id else ''}
    {f'<strong>Dirección del comprador:</strong> {buyer_address}<br>' if buyer_address else ''}
    <strong>Fecha de emisión:</strong> {escape(str(data['issue_date']))}<br>
    {f'<strong>Referencia interna:</strong> {invoice_reference}<br>' if invoice_reference else ''}
  </section>
  <table><thead><tr><th>Bien o servicio</th><th>Cantidad</th><th>Valor unitario</th><th>Valor</th></tr></thead>
    <tbody>{item_rows}</tbody>
  </table>
  <table><tbody>
    {f'<tr><td>Subtotal</td><td class="number">{subtotal} {currency}</td></tr>' if subtotal else ''}
    {tax_rows}
    <tr class="total"><td>Monto total</td><td class="number">{escape(str(data['total']))} {currency}</td></tr>
  </tbody></table>
  <section class="consultation">
    <strong>Consulta del e-CF:</strong> este documento no sustituye al comprobante electrónico.<br>
    El e-CF podrá consultarse a partir de las veinticuatro (24) horas, para verificar su validez fiscal.<br>
    <strong>Disponible a partir de:</strong> {escape(str(data['available_at']))}<br>
    <a href="{consultation_url}">{consultation_url}</a>
  </section>
</main>"""


def ecf_print_html(name):
    """Jinja entry point for accepted e-CF and signed connectivity-contingency representations."""
    import frappe
    from frappe import _
    from frappe.utils import getdate
    from markupsafe import Markup

    from dgii_encf.dgii_encf.doctype.ecf_document.schema_validation import validate_ecf_xml
    from dgii_encf.dgii_encf.doctype.ecf_document.signing import verify_xml_signature
    from dgii_encf.dgii_encf.doctype.ecf_document.submission_policy import (
        is_anecf_state_blocking,
        is_contingency_ri_allowed,
        is_deferred_submission_ri_allowed,
    )
    from dgii_encf.dgii_encf.doctype.ecf_document.ecf_document import _expected_ecf_total
    from dgii_encf.dgii_encf.doctype.ecf_document.technical_contingency_policy import is_contingency_replacement

    document = frappe.get_doc("ECF Document", name)
    document.check_permission("read")
    if is_contingency_replacement(document.contingency_replacement):
        frappe.throw(
            _("El e-CF de reemplazo por contingencia se envía únicamente a DGII y no se entrega como RI al comprador."),
            frappe.ValidationError,
        )
    if is_anecf_state_blocking(document.anecf_status):
        frappe.throw(_("La solicitud ANECF está pendiente o requiere verificación manual; no se puede imprimir el e-NCF."))
    is_accepted = document.dgii_status in {"Aceptado", "Aceptado condicional"}
    is_contingency = is_contingency_ri_allowed(
        document.dgii_status,
        bool(document.signed_xml),
        document.dgii_environment,
        document.anecf_status,
    )
    if not document.signed_xml:
        frappe.throw(_("La representación impresa requiere un XML firmado."), frappe.ValidationError)
    environment = document.dgii_environment
    if not environment:
        frappe.throw(_("Consulta el estado en DGII para registrar el ambiente usado antes de imprimir."))
    if environment not in DGII_ENVIRONMENTS:
        frappe.throw(_("El documento no se envió a un ambiente DGII oficial; no se puede generar un QR oficial."))

    file_name = frappe.db.get_value("File", {"file_url": document.signed_xml}, "name")
    if not file_name:
        frappe.throw(_("No se encontró el XML firmado asociado al e-CF."))
    signed_file = frappe.get_doc("File", file_name)
    if not signed_file.is_private:
        frappe.throw(_("El XML firmado debe ser privado para generar la representación impresa."))
    signed_content = signed_file.get_content()
    try:
        validate_ecf_xml(
            signed_content,
            document.ecf_type,
            document.encf,
            expected_rnc_emisor=frappe.db.get_value("Company", document.company, "tax_id"),
            expected_rnc_comprador=_expected_buyer_rnc(document),
            expected_issue_date=getdate(document.issue_date).strftime("%d-%m-%Y"),
            expected_total=_expected_ecf_total(document),
        )
        verify_xml_signature(signed_content)
        data = extract_ecf_print_data(signed_content)
        data["deferred_submission_deadline_hours"] = document.deferred_submission_deadline_hours
        if data["ecf_type"] != str(document.ecf_type):
            raise ValueError("El tipo de e-CF del XML no coincide con el documento.")
        data["ecf_type_label"] = (
            str(getattr(document, "ecf_type_description", None) or "").strip()
            or get_ecf_type_description(data["ecf_type"])
        )
        is_deferred_submission = is_deferred_submission_ri_allowed(
            document.dgii_status,
            bool(document.signed_xml),
            environment,
            data["deferred_submission"],
            document.anecf_status,
        )
        if not (is_accepted or is_contingency or is_deferred_submission):
            raise ValueError(
                "La RI requiere aceptación DGII, una contingencia de conexión confirmada o una modalidad de envío diferido autorizada."
            )
        qr_url = build_dgii_qr_url(
            ecf_type=data["ecf_type"],
            environment=environment,
            issuer_rnc=data["issuer"]["tax_id"],
            buyer_rnc=data["buyer"]["tax_id"],
            encf=data["encf"],
            issue_date=data["issue_date"],
            total=data["totals"].get("MontoTotal"),
            signature_datetime=data["signature_datetime"],
            security_code=data["security_code"],
            currency=document.currency or "DOP",
        )
        qr_png = _make_qr_png_data_uri(qr_url)
        data["currency"] = "DOP"
    except ValueError as error:
        frappe.throw(_(str(error)), frappe.ValidationError)

    return Markup(
        render_ecf_print_html(data, qr_png, environment, document.dgii_status, contingency=is_contingency)
    )


def _is_print_flag_set(value):
    return value is True or str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def _get_invoice_ecf_reference(invoice, source_doctype):
    import frappe
    from frappe import _

    if source_doctype == "Sales Invoice":
        encf = str(getattr(invoice, "dgii_encf", "") or "").strip()
        if encf:
            reference = frappe.db.get_value(
                "ECF Document",
                {"sales_invoice": invoice.name, "encf": encf},
                ["name", "ecf_type"],
                as_dict=True,
            )
        else:
            reference = None
        render = ecf_print_html
    elif getattr(invoice, "dgii_generated_encf", None):
        encf = str(invoice.dgii_generated_encf).strip()
        reference = frappe.db.get_value(
            "ECF Document",
            {"purchase_invoice": invoice.name, "encf": encf},
            ["name", "ecf_type"],
            as_dict=True,
        )
        render = ecf_print_html
    elif getattr(invoice, "dgii_received_document", None):
        received = frappe.get_doc("ECF Received Document", invoice.dgii_received_document)
        received.check_permission("read")
        if (
            received.document_kind != "e-CF recibido"
            or received.purchase_invoice != invoice.name
        ):
            frappe.throw(
                _("El e-CF recibido no está vinculado a esta factura de compra."),
                frappe.ValidationError,
            )
        reference = received
        render = ecf_received_print_html
    else:
        reference = None
        render = None

    return reference, render


def _render_invoice_ecf(source_doctype, source_name, expected_ecf_type=None):
    import frappe
    from frappe import _

    if source_doctype not in {"Sales Invoice", "Purchase Invoice"}:
        frappe.throw(
            _("La representación e-CF solo se puede imprimir desde una factura de venta o compra."),
            frappe.ValidationError,
        )

    invoice = frappe.get_doc(source_doctype, source_name)
    invoice.check_permission("read")
    if invoice.docstatus != 1:
        frappe.throw(_("La representación e-CF requiere una factura enviada."), frappe.ValidationError)

    reference, render = _get_invoice_ecf_reference(invoice, source_doctype)
    document_name = getattr(reference, "name", None) if reference else None
    document_type = getattr(reference, "ecf_type", None) if reference else None
    if not document_name or render is None:
        frappe.throw(
            _("No se encontró un e-CF vinculado a esta factura con el mismo e-NCF."),
            frappe.ValidationError,
        )

    if expected_ecf_type and str(document_type or "") != str(expected_ecf_type):
        frappe.throw(
            _("El tipo de e-CF no coincide con el formato de nota seleccionado."),
            frappe.ValidationError,
        )

    return render(document_name)


def ecf_invoice_print_html(source_doctype, source_name, expected_ecf_type=None):
    """Render the signed e-CF RI from the native Sales or Purchase Invoice print view."""
    return _render_invoice_ecf(source_doctype, source_name, expected_ecf_type)


def ecf_note_print_html(source_doctype, source_name, ecf_type):
    """Render a linked type-33 or type-34 RI only for the matching native note."""
    import frappe
    from frappe import _

    expected_type = str(ecf_type or "").strip()
    if source_doctype not in {"Sales Invoice", "Purchase Invoice"} or expected_type not in {"33", "34"}:
        frappe.throw(
            _("El formato nativo de notas solo admite e-CF 33 o 34 en facturas de venta o compra."),
            frappe.ValidationError,
        )

    invoice = frappe.get_doc(source_doctype, source_name)
    invoice.check_permission("read")
    if invoice.docstatus != 1:
        frappe.throw(_("La representación e-CF requiere una nota enviada."), frappe.ValidationError)

    is_return = _is_print_flag_set(getattr(invoice, "is_return", None))
    is_debit_note = _is_print_flag_set(getattr(invoice, "is_debit_note", None))
    if source_doctype == "Sales Invoice":
        note_matches = is_return and not is_debit_note if expected_type == "34" else is_debit_note and not is_return
    elif expected_type == "34":
        note_matches = is_return
    else:
        note_matches = bool(getattr(invoice, "dgii_received_document", None)) and not is_return

    if not note_matches:
        note_description = "crédito" if expected_type == "34" else "débito"
        frappe.throw(
            _("El documento no corresponde a una nota de {0} e-CF {1}.").format(
                note_description, expected_type
            ),
            frappe.ValidationError,
        )

    return _render_invoice_ecf(source_doctype, source_name, expected_type)


def ecf_deferred_submission_print_html(name):
    import frappe
    from frappe import _
    from frappe.utils import getdate, get_datetime
    from markupsafe import Markup

    from dgii_encf.dgii_encf.doctype.ecf_document.deferred_submission_policy import (
        build_deferred_consultation_url,
        validate_consultation_base_url,
    )

    record = frappe.get_doc("ECF Deferred Submission", name)
    record.check_permission("read")
    invoice = frappe.get_doc("Sales Invoice", record.sales_invoice)
    invoice.check_permission("read")
    if invoice.docstatus != 1 or invoice.company != record.company:
        frappe.throw(_("La factura del documento temporal ya no está disponible."), frappe.ValidationError)

    settings = frappe.get_cached_doc("ECF Settings", record.company)
    try:
        base_url = validate_consultation_base_url(settings.deferred_submission_public_base_url)
        token = record.get_password("consultation_token", raise_exception=False)
        consultation_url = build_deferred_consultation_url(base_url, token)
    except ValueError as error:
        frappe.throw(_(str(error)), frappe.ValidationError)

    company = frappe.get_cached_doc("Company", invoice.company)
    customer = frappe.get_cached_doc("Customer", invoice.customer)
    data = {
        "issuer_name": company.company_name or company.name,
        "issuer_tax_id": company.tax_id,
        "issuer_address": settings.issuer_address,
        "buyer_name": invoice.customer_name or customer.customer_name or customer.name,
        "buyer_tax_id": invoice.tax_id or customer.tax_id,
        "issue_date": getdate(invoice.posting_date).strftime("%d-%m-%Y"),
        "items": [
            {
                "description": item.description or item.item_name or item.item_code,
                "quantity": _format_decimal(abs(Decimal(str(item.qty or 0)))),
                "unit_price": _format_decimal(abs(Decimal(str(item.rate or 0)))),
                "amount": _format_decimal(abs(Decimal(str(item.amount or 0)))),
            }
            for item in invoice.items
        ],
        "subtotal": _format_decimal(abs(Decimal(str(invoice.net_total or 0)))),
        "taxes": [
            {
                "label": tax.description or tax.account_head or "Impuesto",
                "amount": _format_decimal(abs(Decimal(str(tax.tax_amount_after_discount_amount or tax.tax_amount or 0)))),
            }
            for tax in invoice.taxes
            if tax.tax_amount_after_discount_amount or tax.tax_amount
        ],
        "total": _format_decimal(abs(Decimal(str(invoice.grand_total or 0)))),
        "currency": invoice.currency or "DOP",
        "consultation_url": consultation_url,
        "available_at": get_datetime(record.available_from).strftime("%d-%m-%Y %H:%M"),
        "invoice_reference": invoice.name,
    }
    return Markup(render_deferred_temporary_html(data))


def ensure_ecf_print_formats():
    """Create or repair the named print formats used by DGII documents and reports."""
    import frappe

    formats = (
        {
            "name": "DGII e-CF RI",
            "doc_type": "ECF Document",
            "module": "dgii_encf",
            "standard": "No",
            "custom_format": 1,
            "print_format_type": "Jinja",
            "font": "Default",
            "raw_printing": 0,
            "disabled": 0,
            "html": "{{ ecf_print_html(doc.name) }}",
            "css": "",
        },
        {
            "name": "DGII e-CF RI - Sales Invoice",
            "doc_type": "Sales Invoice",
            "module": "dgii_encf",
            "standard": "No",
            "custom_format": 1,
            "print_format_type": "Jinja",
            "font": "Default",
            "raw_printing": 0,
            "disabled": 0,
            "html": "{{ ecf_invoice_print_html('Sales Invoice', doc.name) }}",
            "css": "",
        },
        {
            "name": "DGII e-CF RI - Purchase Invoice",
            "doc_type": "Purchase Invoice",
            "module": "dgii_encf",
            "standard": "No",
            "custom_format": 1,
            "print_format_type": "Jinja",
            "font": "Default",
            "raw_printing": 0,
            "disabled": 0,
            "html": "{{ ecf_invoice_print_html('Purchase Invoice', doc.name) }}",
            "css": "",
        },
        {
            "name": "DGII e-CF RI - Sales Credit Note",
            "doc_type": "Sales Invoice",
            "module": "dgii_encf",
            "standard": "No",
            "custom_format": 1,
            "print_format_type": "Jinja",
            "font": "Default",
            "raw_printing": 0,
            "disabled": 0,
            "html": "{{ ecf_note_print_html('Sales Invoice', doc.name, '34') }}",
            "css": "",
        },
        {
            "name": "DGII e-CF RI - Sales Debit Note",
            "doc_type": "Sales Invoice",
            "module": "dgii_encf",
            "standard": "No",
            "custom_format": 1,
            "print_format_type": "Jinja",
            "font": "Default",
            "raw_printing": 0,
            "disabled": 0,
            "html": "{{ ecf_note_print_html('Sales Invoice', doc.name, '33') }}",
            "css": "",
        },
        {
            "name": "DGII e-CF RI - Purchase Credit Note",
            "doc_type": "Purchase Invoice",
            "module": "dgii_encf",
            "standard": "No",
            "custom_format": 1,
            "print_format_type": "Jinja",
            "font": "Default",
            "raw_printing": 0,
            "disabled": 0,
            "html": "{{ ecf_note_print_html('Purchase Invoice', doc.name, '34') }}",
            "css": "",
        },
        {
            "name": "DGII e-CF RI - Purchase Debit Note",
            "doc_type": "Purchase Invoice",
            "module": "dgii_encf",
            "standard": "No",
            "custom_format": 1,
            "print_format_type": "Jinja",
            "font": "Default",
            "raw_printing": 0,
            "disabled": 0,
            "html": "{{ ecf_note_print_html('Purchase Invoice', doc.name, '33') }}",
            "css": "",
        },
        {
            "name": "DGII e-CF recibido RI",
            "doc_type": "ECF Received Document",
            "module": "dgii_encf",
            "standard": "No",
            "custom_format": 1,
            "print_format_type": "Jinja",
            "font": "Default",
            "raw_printing": 0,
            "disabled": 0,
            "html": "{{ ecf_received_print_html(doc.name) }}",
            "css": "",
        },
        {
            "name": "DGII e-CF envío diferido temporal",
            "doc_type": "ECF Deferred Submission",
            "module": "dgii_encf",
            "standard": "No",
            "custom_format": 1,
            "print_format_type": "Jinja",
            "font": "Default",
            "raw_printing": 0,
            "disabled": 0,
            "html": "{{ ecf_deferred_submission_print_html(doc.name) }}",
            "css": "",
        },
        {
            "name": "DGII IR-17 Papel de Trabajo",
            "doc_type": "DGII Fiscal Report IR17",
            "module": "dgii_encf",
            "standard": "No",
            "custom_format": 1,
            "print_format_type": "Jinja",
            "font": "Default",
            "raw_printing": 0,
            "disabled": 0,
            "html": "{{ ir17_workpaper_print_html(doc.name) }}",
            "css": "",
        },
        {
            "name": "DGII e-CF Secuencia autorizada",
            "doc_type": "ECF Sequence",
            "module": "dgii_encf",
            "standard": "No",
            "custom_format": 1,
            "print_format_type": "Jinja",
            "font": "Default",
            "raw_printing": 0,
            "disabled": 0,
            "html": "<style>\n.sequence-print { color: #111; font-family: Arial, Helvetica, sans-serif; font-size: 10pt; }\n.sequence-print h1 { font-size: 18pt; margin-bottom: 4mm; }\n.sequence-print table { border-collapse: collapse; width: 100%; }\n.sequence-print th, .sequence-print td { border: 1px solid #999; padding: 2.5mm; text-align: left; }\n.sequence-print th { background: #f2f2f2; width: 38%; }\n.sequence-print .notice { margin-top: 6mm; font-size: 8pt; }\n</style>\n<div class=\"sequence-print\">\n<h1>Secuencia autorizada de e-CF</h1>\n<p><strong>Registro:</strong> {{ doc.name | e }}</p>\n<table>\n<tr><th>Empresa</th><td>{{ doc.company | e }}</td></tr>\n<tr><th>Tipo de comprobante</th><td>e-CF {{ doc.ecf_type | e }}</td></tr>\n<tr><th>Rango autorizado desde</th><td>E{{ doc.ecf_type | e }}{{ doc.first_number | e }}</td></tr>\n<tr><th>Rango autorizado hasta</th><td>E{{ doc.ecf_type | e }}{{ doc.last_number | e }}</td></tr>\n<tr><th>Siguiente e-NCF disponible</th><td>{% if doc.next_number %}E{{ doc.ecf_type | e }}{{ doc.next_number | e }}{% else %}No disponible{% endif %}</td></tr>\n<tr><th>Vencimiento de autorización</th><td>{% if doc.expiry_date %}{{ doc.expiry_date | e }}{% else %}Sin fecha registrada{% endif %}</td></tr>\n<tr><th>Estado de la secuencia</th><td>{% if doc.disabled %}Deshabilitada{% else %}Activa{% endif %}</td></tr>\n<tr><th>Estado de anulación ANECF</th><td>{{ doc.anecf_status | e }}</td></tr>\n{% if doc.anecf_cancelled_from or doc.anecf_cancelled_through %}<tr><th>Rango indicado para ANECF</th><td>{{ doc.anecf_cancelled_from | e }} – {{ doc.anecf_cancelled_through | e }}</td></tr>{% endif %}\n</table>\n<p class=\"notice\">Documento de control interno. Esta impresión no modifica ni autoriza la secuencia, ni sustituye la verificación de su estado actual en ERPNext o ante la DGII.</p>\n</div>",
            "css": "",
        },
    )
    sequence_format = next(
        item for item in formats if item["name"] == "DGII e-CF Secuencia autorizada"
    )
    type_row = '<tr><th>Tipo de comprobante</th><td>e-CF {{ doc.ecf_type | e }}</td></tr>'
    sequence_format["html"] = sequence_format["html"].replace(
        type_row,
        type_row
        + '\n{% if doc.description %}<tr><th>Descripción</th><td>{{ doc.description | e }}</td></tr>{% endif %}',
        1,
    )

    for fields in formats:
        name = fields["name"]
        if frappe.db.exists("Print Format", name):
            print_format = frappe.get_doc("Print Format", name)
            if all(getattr(print_format, field) == value for field, value in fields.items()):
                continue
            print_format.update(fields)
            print_format.save(ignore_permissions=True)
        else:
            frappe.get_doc({"doctype": "Print Format", **fields}).insert(ignore_permissions=True)


def ecf_received_print_html(name):
    """Render a received supplier e-CF only after its DGII status has been confirmed."""
    import frappe
    from frappe import _
    from markupsafe import Markup

    from dgii_encf.dgii_encf.doctype.ecf_document.schema_validation import validate_ecf_xml
    from dgii_encf.dgii_encf.doctype.ecf_document.signing import verify_xml_signature
    from dgii_encf.dgii_encf.doctype.ecf_received_document.approval import parse_ecf_issue_date
    from dgii_encf.dgii_encf.inbound_services import certificate_fingerprint, digest_xml, normalize_tax_id

    document = frappe.get_doc("ECF Received Document", name)
    document.check_permission("read")
    try:
        environment = _received_print_environment(document)
        if not document.document_xml or not document.xml_sha256:
            raise ValueError("El documento recibido no conserva el XML original.")
        file_name = frappe.db.get_value("File", {"file_url": document.document_xml}, "name")
        if not file_name:
            raise ValueError("No se encontró el XML recibido asociado al e-CF.")
        xml_file = frappe.get_doc("File", file_name)
        if not xml_file.is_private:
            raise ValueError("El XML recibido debe ser privado para generar la representación impresa.")
        signed_content = xml_file.get_content()
        if digest_xml(signed_content) != document.xml_sha256:
            raise ValueError("El XML recibido cambió desde su recepción; no se puede imprimir.")

        validate_ecf_xml(
            signed_content,
            document.ecf_type,
            document.encf,
            expected_rnc_emisor=normalize_tax_id(document.rnc_emisor),
            expected_rnc_comprador=normalize_tax_id(document.rnc_comprador),
            expected_issue_date=parse_ecf_issue_date(document.issue_date).strftime("%d-%m-%Y"),
            expected_total=document.total,
        )
        sender_certificate = verify_xml_signature(signed_content)
        if certificate_fingerprint(sender_certificate) != document.signature_fingerprint:
            raise ValueError("El certificado del e-CF no coincide con la huella registrada al recibirlo.")

        data = extract_ecf_print_data(signed_content)
        if normalize_tax_id(data["issuer"]["tax_id"]) != normalize_tax_id(document.rnc_emisor):
            raise ValueError("El RNC emisor del XML no coincide con el e-CF recibido.")
        if normalize_tax_id(data["buyer"]["tax_id"]) != normalize_tax_id(document.rnc_comprador):
            raise ValueError("El RNC comprador del XML no coincide con el e-CF recibido.")
        qr_url = build_dgii_qr_url(
            ecf_type=data["ecf_type"],
            environment=environment,
            issuer_rnc=data["issuer"]["tax_id"],
            buyer_rnc=data["buyer"]["tax_id"],
            encf=data["encf"],
            issue_date=data["issue_date"],
            total=data["totals"].get("MontoTotal"),
            signature_datetime=data["signature_datetime"],
            security_code=data["security_code"],
            currency=document.currency or "DOP",
        )
        qr_png = _make_qr_png_data_uri(qr_url)
        data["currency"] = document.currency or "DOP"
    except ValueError as error:
        frappe.throw(_(str(error)), frappe.ValidationError)

    return Markup(render_ecf_print_html(data, qr_png, environment, document.dgii_ecf_status))


def _received_print_environment(document):
    if document.document_kind != "e-CF recibido" or document.acknowledgement_status != "Recibido":
        raise ValueError("Solo se puede imprimir un e-CF recibido y aceptado técnicamente.")
    if (
        not document.dgii_ecf_status_checked_at
        or document.dgii_ecf_status not in {"Aceptado", "Aceptado condicional"}
    ):
        raise ValueError("Consulta el estado en DGII y confirma que el e-CF esté aceptado antes de imprimir.")
    environment = document.dgii_ecf_status_environment
    if environment not in DGII_ENVIRONMENTS:
        raise ValueError("El estado del e-CF no se consultó en un ambiente DGII oficial; no se puede generar un QR oficial.")
    return environment


def _expected_buyer_rnc(document):
    if str(document.ecf_type) in {"46", "47"} or document.buyer_foreign_id:
        return None
    return document.buyer_rnc


def validate_dgii_environment_snapshot(recorded_environment, current_environment):
    if recorded_environment and recorded_environment != current_environment:
        raise ValueError(
            f"El e-CF se envió en {recorded_environment}, pero ECF Settings está en {current_environment}. "
            "Restablece el ambiente original antes de consultar o reenviar."
        )


def _make_qr_png_data_uri(value):
    try:
        import qrcode
        from qrcode.constants import ERROR_CORRECT_L
        from qrcode.image.pil import PilImage
    except ImportError as error:
        raise ValueError("Falta instalar la dependencia QR de dgii_encf; actualiza la aplicación.") from error

    try:
        qr = qrcode.QRCode(
            version=QR_BASE_VERSION,
            error_correction=ERROR_CORRECT_L,
            box_size=QR_PNG_BOX_SIZE,
            border=0,
        )
        qr.add_data(value, optimize=20)
        qr.make(fit=True)
        image = qr.make_image(image_factory=PilImage, fill_color="black", back_color="white")
    except qrcode.exceptions.DataOverflowError as error:
        raise ValueError("No se pudo generar el código QR de consulta DGII para este enlace.") from error
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


def _render_totals(totals, currency="DOP"):
    taxable_bases = ("MontoGravadoI1", "MontoGravadoI2", "MontoGravadoI3")
    additional_taxes = (
        "MontoImpuestoSelectivoConsumoEspecifico",
        "MontoImpuestoSelectivoConsumoAdvalorem",
        "OtrosImpuestosAdicionales",
    )
    itbis_rates = ("TotalITBIS1", "TotalITBIS2", "TotalITBIS3")
    display_order = []
    if "MontoGravadoTotal" in totals:
        display_order.append("MontoGravadoTotal")
    else:
        display_order.extend(tag for tag in taxable_bases if tag in totals)
    display_order.append("MontoExento")
    if any(tag in totals for tag in additional_taxes):
        display_order.extend(tag for tag in additional_taxes if tag in totals)
    else:
        display_order.append("MontoImpuestoAdicional")
    if "TotalITBIS" in totals:
        display_order.append("TotalITBIS")
    elif any(tag in totals for tag in itbis_rates):
        display_order.extend(tag for tag in itbis_rates if tag in totals)
    else:
        display_order.append("TotalITBIS")

    known_tags = {
        "MontoGravadoTotal",
        *taxable_bases,
        "MontoExento",
        "MontoImpuestoAdicional",
        *additional_taxes,
        "TotalITBIS",
        *itbis_rates,
        "MontoTotal",
    }
    display_order.extend(
        tag
        for tag in ("TotalITBISRetenido", "TotalISRRetencion", "MontoNoFacturable")
        if tag in totals
    )
    display_order.extend(tag for tag in totals if tag not in known_tags and tag not in display_order)
    if "MontoTotal" in totals:
        display_order.append("MontoTotal")

    rows = []
    for tag in display_order:
        value = totals.get(tag)
        amount = _money_with_currency(value, currency) if value not in (None, "") else "-"
        label = FIELD_LABELS.get(tag, _humanize(tag))
        extra_class = ' class="grand-total"' if tag == "MontoTotal" else ""
        rows.append(f"<tr{extra_class}><td>{escape(label)}</td><td>{amount}</td></tr>")
    return f'<table class="totals">{"".join(rows)}</table>' if rows else ""


def _render_pairs(title, pairs, money=False, currency="DOP"):
    if not pairs:
        return ""
    rows = "".join(
        f"<tr><td>{_text_value(pair.get('label'))}</td><td>{_money_with_currency(pair.get('value'), currency) if money else _text_value(pair.get('value'))}</td></tr>"
        for pair in pairs
        if pair.get("value") not in (None, "")
    )
    return f'<section class="extra-section"><h3>{escape(title)}</h3><table>{rows}</table></section>' if rows else ""


def _render_global_adjustments(adjustments, currency="DOP", foreign_currency=None):
    rows = []
    for adjustment in adjustments:
        value_type = adjustment.get("value_type")
        details = []
        if value_type == "%" and adjustment.get("value") not in (None, ""):
            details.append(f'Porcentaje: {_number(adjustment["value"], 2)}%')

        amount = adjustment.get("amount")
        if not amount and value_type == "$":
            amount = adjustment.get("value")
        if amount not in (None, ""):
            details.append(f'Monto: {_money_with_currency(amount, currency)}')
        if adjustment.get("foreign_amount") not in (None, "") and foreign_currency:
            details.append(
                f'Monto en { _text_value(foreign_currency) }: '
                f'{_money_with_currency(adjustment["foreign_amount"], foreign_currency)}'
            )

        description = _text_value(adjustment.get("description"))
        title = _text_value(adjustment.get("type") or "Ajuste")
        title_html = f"<strong>{title}</strong>"
        if description:
            title_html += f"<br>{description}"
        details_html = "<br>".join(details)
        rows.append(f"<tr><td>{title_html}</td><td>{details_html}</td></tr>")

    if not rows:
        return ""
    return (
        '<section class="extra-section global-adjustments">'
        "<h3>Descuentos y recargos globales</h3>"
        f'<table>{"".join(rows)}</table></section>'
    )


def _labelled_values(element, excluded=None):
    excluded = excluded or set()
    rows = []
    for child in _children(element):
        tag = _local_name(child)
        if tag in excluded:
            continue
        if len(child):
            rows.extend(_labelled_values(child))
        elif child.text and child.text.strip():
            rows.append({"label": FIELD_LABELS.get(tag, _humanize(tag)), "value": child.text.strip()})
    return rows


def _field(label, value):
    if value in (None, ""):
        return ""
    return f'<p><strong>{escape(label)}:</strong> {_text_value(value)}</p>'


def _query_url(base, path, params):
    return f"{base}{path}?{urlencode(params, quote_via=quote, safe=':')}"


def _format_dgii_date(value):
    text = str(value or "").strip()
    for date_format in ("%d-%m-%Y", "%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(text, date_format).strftime("%d-%m-%Y")
        except ValueError:
            continue
    raise ValueError("La fecha del e-CF no tiene un formato DGII válido.")


def _format_dgii_datetime(value):
    text = str(value or "").strip()
    for date_format in ("%d-%m-%Y %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%d/%m/%Y %H:%M:%S"):
        try:
            return datetime.strptime(text, date_format).strftime("%d-%m-%Y %H:%M:%S")
        except ValueError:
            continue
    raise ValueError("La fecha de firma no tiene un formato DGII válido.")


def _format_decimal(value):
    try:
        amount = Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, TypeError, ValueError) as error:
        raise ValueError("El monto del XML no es un número válido.") from error
    return f"{amount:.2f}"


def _decimal(value):
    try:
        return Decimal(str(value or "0"))
    except (InvalidOperation, TypeError, ValueError) as error:
        raise ValueError("El XML contiene un monto de línea no válido.") from error


def _money(value):
    if value in (None, ""):
        return ""
    return escape(f"{Decimal(_format_decimal(value)):,.2f}")


def _currency_label(currency):
    currency = str(currency or "DOP").upper()
    return "RD$" if currency == "DOP" else currency


def _money_with_currency(value, currency="DOP"):
    amount = _money(value)
    if not amount:
        return "-"
    return f"{escape(_currency_label(currency))} {amount}"


def _number(value, decimal_places):
    if value in (None, ""):
        return ""
    try:
        number = Decimal(str(value))
        precision = max(decimal_places, max(0, -number.as_tuple().exponent))
        number = number.quantize(Decimal(1).scaleb(-precision), rounding=ROUND_HALF_UP)
    except (InvalidOperation, TypeError, ValueError):
        return _text_value(value)
    return escape(f"{number:,.{decimal_places}f}")


def _text_value(value):
    return escape(str(value or ""), quote=True)


def _normalize_item_description(value):
    class DescriptionTextParser(HTMLParser):
        block_tags = {
            "address", "article", "blockquote", "br", "div", "dl", "fieldset", "figcaption",
            "figure", "footer", "form", "h1", "h2", "h3", "h4", "h5", "h6", "header",
            "hr", "li", "main", "nav", "ol", "p", "pre", "section", "table", "tr", "ul",
        }

        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.parts = []
            self.suppressed_tags = 0

        def handle_starttag(self, tag, attrs):
            if tag in {"script", "style"}:
                self.suppressed_tags += 1
            elif not self.suppressed_tags and tag in self.block_tags:
                self.parts.append(" ")

        def handle_endtag(self, tag):
            if tag in {"script", "style"} and self.suppressed_tags:
                self.suppressed_tags -= 1
            elif not self.suppressed_tags and tag in self.block_tags:
                self.parts.append(" ")

        def handle_data(self, data):
            if not self.suppressed_tags:
                self.parts.append(data)

    text = str(value or "").strip()
    if not text:
        return ""
    parser = DescriptionTextParser()
    parser.feed(text)
    parser.close()
    return " ".join("".join(parser.parts).split())


def _child(element, name):
    if element is None:
        return None
    return next((child for child in element if _local_name(child) == name), None)


def _children(element, name=None):
    if element is None:
        return []
    return [child for child in element if name is None or _local_name(child) == name]


def _text(element, name):
    child = _child(element, name)
    return (child.text or "").strip() if child is not None and child.text else ""


def _text_by_path(element, name):
    matches = element.xpath(".//*[local-name()=$name]", name=name)
    return (matches[0].text or "").strip() if matches and matches[0].text else ""


def _local_name(element):
    return etree.QName(element).localname


def _humanize(name):
    return " ".join(part for part in ("" if not name else _split_tag(name)).split() if part)


def _split_tag(name):
    import re

    return re.sub(r"(?<=[a-záéíóú])(?=[A-Z])", " ", name)