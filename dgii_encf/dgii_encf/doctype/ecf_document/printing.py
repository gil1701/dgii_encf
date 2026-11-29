import base64
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from html import escape
from io import BytesIO
from urllib.parse import quote, urlencode

from lxml import etree


ECF_TYPE_LABELS = {
    "31": "Factura de Crédito Fiscal Electrónica",
    "32": "Factura de Consumo Electrónica",
    "33": "Nota de Débito Electrónica",
    "34": "Nota de Crédito Electrónica",
    "41": "Comprobante Electrónico de Compras",
    "43": "Comprobante Electrónico para Gastos Menores",
    "44": "Comprobante Electrónico para Regímenes Especiales",
    "45": "Comprobante Electrónico Gubernamental",
    "46": "Comprobante Electrónico para Exportaciones",
    "47": "Comprobante Electrónico para Pagos al Exterior",
}
DGII_ENVIRONMENTS = {
    "TesteCF": ("ecf.dgii.gov.do", "testecf"),
    "CerteCF": ("ecf.dgii.gov.do", "certecf"),
    "eCF": ("ecf.dgii.gov.do", "ecf"),
}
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
    "MontoGravadoTotal": "Total gravado",
    "MontoGravadoI1": "Base gravada ITBIS 18%",
    "MontoGravadoI2": "Base gravada ITBIS 16%",
    "MontoGravadoI3": "Base gravada ITBIS 0%",
    "MontoExento": "Monto exento",
    "TotalITBIS": "Total ITBIS",
    "TotalITBIS1": "ITBIS 18%",
    "TotalITBIS2": "ITBIS 16%",
    "TotalITBIS3": "ITBIS 0%",
    "MontoImpuestoAdicional": "Impuestos adicionales",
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
                "MontoItem", "DescuentoMonto", "Retencion",
            },
        )
        items.append(
            {
                "line_number": _text(item, "NumeroLinea"),
                "quantity": _text(item, "CantidadItem"),
                "description": _text(item, "DescripcionItem") or _text(item, "NombreItem"),
                "name": _text(item, "NombreItem"),
                "item_type": {"1": "Bien", "2": "Servicio"}.get(
                    _text(item, "IndicadorBienoServicio"), ""
                ),
                "is_exempt": indicator == "4",
                "unit": UNIT_LABELS.get(unit_code_key, unit_code),
                "unit_code": unit_code,
                "unit_price": _text(item, "PrecioUnitarioItem"),
                "discount": _text(item, "DescuentoMonto"),
                "tax_label": ITBIS_LABELS.get(indicator, "Impuesto"),
                "tax_amount": _format_decimal(tax_amount),
                "value": _format_decimal(value),
                "amount": _format_decimal(amount),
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
        if not len(element) and element.text and element.text.strip():
            totals[tag] = element.text.strip()
    references = _child(root, "InformacionReferencia")
    reference_rows = _labelled_values(references)
    additional_rows = []
    displayed_fields = {
        "IdDoc": {
            "TipoeCF", "eNCF", "FechaVencimientoSecuencia", "TipoPago", "FechaLimitePago",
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
    additional_rows.extend(_labelled_values(_child(header, "Totales"), set(FIELD_LABELS)))
    additional_rows.extend(_labelled_values(_child(root, "DescuentosORecargos")))
    additional_rows.extend(_labelled_values(_child(root, "Paginacion")))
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
        "payment_rows": payment_rows,
    }


def render_ecf_print_html(data, qr_data_uri, environment="eCF", dgii_status="Aceptado"):
    """Render a self-contained printable representation with escaped XML content."""
    issuer = data["issuer"]
    buyer = data["buyer"]
    show_unit = any(item.get("unit") for item in data["items"])
    column_count = 7 if show_unit else 6
    description_width, quantity_width, price_width, value_width = (
        (30, 9, 15, 18) if show_unit else (40, 11, 16, 15)
    )
    item_rows = []
    for item in data["items"]:
        detail = _text_value(item.get("name"))
        if item.get("is_exempt"):
            detail = f'<span class="exempt">E</span> {detail}'
        if item.get("description") and item.get("description") != item.get("name"):
            detail += f'<div class="muted">{_text_value(item["description"])}</div>'
        if item.get("item_type") or item.get("tax_label"):
            item_facts = " · ".join(filter(None, (item.get("item_type"), item.get("tax_label"))))
            detail += f'<div class="muted">{_text_value(item_facts)}</div>'
        if item.get("discount"):
            detail += f'<div class="muted">Descuento: {_money(item["discount"])}</div>'
        for pair in item.get("additional_rows", []):
            detail += (
                f'<div class="muted">{_text_value(pair.get("label"))}: '
                f'{_text_value(pair.get("value"))}</div>'
            )
        withholding = []
        if item.get("itbis_withheld"):
            withholding.append(f'ITBIS retenido: {_money(item["itbis_withheld"])}')
        if item.get("isr_withheld"):
            withholding.append(f'ISR retenido: {_money(item["isr_withheld"])}')
        tax_html = _money(item.get("tax_amount"))
        if withholding:
            tax_html += f'<div class="muted">{" · ".join(withholding)}</div>'
        unit_cell = f'<td>{_text_value(item.get("unit"))}</td>' if show_unit else ""
        item_rows.append(
            "<tr>"
            f'<td class="number">{_text_value(item.get("line_number"))}</td>'
            f"<td>{detail}</td>"
            f'<td class="number">{_number(item.get("quantity"), 2)}</td>'
            f"{unit_cell}"
            f'<td class="money">{_number(item.get("unit_price"), 2)}</td>'
            f'<td class="money">{tax_html}</td>'
            f'<td class="money">{_money(item.get("value"))}</td>'
            "</tr>"
        )

    totals_html = _render_totals(data["totals"])
    refs_html = _render_pairs("Referencia del comprobante", data["reference_rows"])
    additional_html = _render_pairs("Información adicional", data["additional_rows"])
    payments_html = _render_pairs("Forma(s) de pago", data["payment_rows"], money=True)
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
    return f"""<style>
@page {{ size: A4; margin: 20mm 20mm 58mm; }}
@page {{ @bottom-right {{ content: "Página " counter(page) " de " counter(pages); font-size: 8pt; }} }}
* {{ box-sizing: border-box; }}
body {{ color: #111; font-family: Arial, Helvetica, sans-serif; font-size: 9pt; }}
.dgii-ri {{ width: 100%; }}
.ri-items {{ width: 100%; border-collapse: collapse; table-layout: fixed; }}
.ri-items thead {{ display: table-header-group; }}
.ri-items tfoot {{ display: table-footer-group; }}
.ri-items th, .ri-items td {{ border: 1px solid #999; padding: 5px 4px; vertical-align: top; overflow-wrap: anywhere; }}
.ri-items th {{ background: #e8e8e8; text-align: center; }}
.ri-items thead .head-cell {{ border: 0; padding: 0 0 12px; background: #fff; }}
.ri-items thead .columns th {{ font-size: 8pt; }}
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
.totals {{ width: 58%; margin: 10px 0 0 auto; border-collapse: collapse; }}
.totals td {{ border: 1px solid #999; padding: 4px 6px; }}
.totals td:last-child {{ text-align: right; white-space: nowrap; }}
.totals .grand-total td {{ font-weight: bold; font-size: 11pt; }}
.extra-section {{ margin-top: 12px; page-break-inside: avoid; }}
.extra-section h3 {{ font-size: 9pt; margin: 0 0 5px; }}
.extra-section table {{ border-collapse: collapse; width: 100%; }}
.extra-section td {{ border-bottom: 1px solid #ccc; padding: 3px; }}
.verification {{ position: fixed; left: 20mm; bottom: 20mm; page-break-inside: avoid; }}
.qr-block {{ display: inline-block; vertical-align: bottom; text-align: left; background: #fff; padding: 3mm; }}
.qr {{ width: 22mm; height: 22mm; object-fit: contain; }}
.qr-caption {{ font-size: 8pt; margin-top: 2px; }}
.test-notice {{ border: 1px solid #a33; color: #8a1f11; font-weight: bold; text-align: center; padding: 5px; margin: 8px 0; }}
</style>
<main class="dgii-ri">
  <table class="ri-items">
    <thead>
      <tr><td class="head-cell" colspan="{column_count}">
        <div class="issuer"><h2>{_text_value(issuer.get("name"))}</h2><div>{issuer_extra}</div>
          <div class="metadata"><strong>RNC/Cédula:</strong> {_text_value(issuer.get("tax_id"))}</div>
        </div>
        <div class="doc-title"><h1>{_text_value(data.get("ecf_type_label"))}</h1>
          <p><strong>Tipo e-CF:</strong> {_text_value(data.get("ecf_type"))}</p>
          <p><strong>e-NCF:</strong> {_text_value(data.get("encf"))}</p>
          <p><strong>Fecha de emisión:</strong> {_text_value(data.get("issue_date"))}</p>
          {expiry_html}
        </div>
        {test_notice}
        {buyer_html}
        <div class="metadata"><strong>Tipo de pago:</strong> {_text_value(data.get("payment_type"))} {due_html}
          <strong>Moneda:</strong> {_text_value(data.get("currency") or "DOP")}</div>
      </td></tr>
      <tr class="columns">
        <th style="width:5%">Línea</th><th style="width:{description_width}%">Descripción</th>
        <th style="width:{quantity_width}%">Cantidad</th>{('<th style="width:10%">Unidad</th>' if show_unit else '')}
        <th style="width:{price_width}%">Precio unitario</th><th style="width:13%">ITBIS</th>
        <th style="width:{value_width}%">Valor</th>
      </tr>
    </thead>
    <tbody>{''.join(item_rows)}</tbody>
  </table>
  {totals_html}
  {payments_html}
  {refs_html}
  {additional_html}
  <div class="verification">
    <div class="qr-block"><img class="qr" src="{escape(qr_data_uri, quote=True)}" alt="Código QR de consulta DGII">
      <div class="qr-caption"><strong>Código de Seguridad:</strong> {_text_value(data.get("security_code"))}</div>
      <div class="qr-caption"><strong>Fecha de Firma Digital:</strong> {_text_value(data.get("signature_datetime"))}</div>
    </div>
  </div>
</main>"""


def ecf_print_html(name):
    """Jinja entry point; only print accepted, cryptographically valid, authorized e-CF XML."""
    import frappe
    from frappe import _
    from frappe.utils import getdate
    from markupsafe import Markup

    from dgii_encf.dgii_encf.doctype.ecf_document.schema_validation import validate_ecf_xml
    from dgii_encf.dgii_encf.doctype.ecf_document.signing import verify_xml_signature

    document = frappe.get_doc("ECF Document", name)
    document.check_permission("read")
    if not document.signed_xml or document.dgii_status not in {"Aceptado", "Aceptado condicional"}:
        frappe.throw(_("Solo se puede generar la representación impresa de un e-CF firmado y aceptado por DGII."))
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
            expected_total=document.grand_total,
        )
        verify_xml_signature(signed_content)
        data = extract_ecf_print_data(signed_content)
        if data["ecf_type"] != str(document.ecf_type):
            raise ValueError("El tipo de e-CF del XML no coincide con el documento.")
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
        qr_svg = _make_qr_svg_data_uri(qr_url)
        data["currency"] = document.currency or "DOP"
    except ValueError as error:
        frappe.throw(_(str(error)), frappe.ValidationError)

    return Markup(render_ecf_print_html(data, qr_svg, environment, document.dgii_status))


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


def _make_qr_svg_data_uri(value):
    try:
        import qrcode
        from qrcode.constants import ERROR_CORRECT_L
        from qrcode.image.svg import SvgPathImage
    except ImportError as error:
        raise ValueError("Falta instalar la dependencia QR de dgii_encf; actualiza la aplicación.") from error

    try:
        qr = qrcode.QRCode(version=8, error_correction=ERROR_CORRECT_L, box_size=1, border=0)
        qr.add_data(value, optimize=20)
        qr.make(fit=True)
        image = qr.make_image(image_factory=SvgPathImage, fill_color="black", back_color="white")
    except qrcode.exceptions.DataOverflowError as error:
        raise ValueError("No se pudo generar el código QR de consulta DGII para este enlace.") from error
    buffer = BytesIO()
    image.save(buffer)
    return "data:image/svg+xml;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


def _render_totals(totals):
    ordered = (
        "MontoGravadoTotal",
        "MontoGravadoI1",
        "MontoGravadoI2",
        "MontoGravadoI3",
        "MontoExento",
        "TotalITBIS1",
        "TotalITBIS2",
        "TotalITBIS3",
        "TotalITBIS",
        "MontoImpuestoAdicional",
        "TotalITBISRetenido",
        "TotalISRRetencion",
        "MontoNoFacturable",
        "MontoTotal",
    )
    rows = []
    display_order = [tag for tag in ordered if tag in totals and tag != "MontoTotal"]
    display_order.extend(
        tag for tag in totals if tag not in ordered and tag != "MontoTotal"
    )
    if "MontoTotal" in totals:
        display_order.append("MontoTotal")
    for tag in display_order:
        value = totals.get(tag)
        if value in (None, ""):
            continue
        label = FIELD_LABELS.get(tag, _humanize(tag))
        extra_class = " class=\"grand-total\"" if tag == "MontoTotal" else ""
        rows.append(f"<tr{extra_class}><td>{escape(label)}</td><td>{_money(value)}</td></tr>")
    return f'<table class="totals">{"".join(rows)}</table>' if rows else ""


def _render_pairs(title, pairs, money=False):
    if not pairs:
        return ""
    rows = "".join(
        f"<tr><td>{_text_value(pair.get('label'))}</td><td>{_money(pair.get('value')) if money else _text_value(pair.get('value'))}</td></tr>"
        for pair in pairs
        if pair.get("value") not in (None, "")
    )
    return f'<section class="extra-section"><h3>{escape(title)}</h3><table>{rows}</table></section>' if rows else ""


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
    return escape(_format_decimal(value))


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