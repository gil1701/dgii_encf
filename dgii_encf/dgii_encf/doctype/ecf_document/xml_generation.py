import copy
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from lxml import etree

from dgii_encf.dgii_encf.doctype.ecf_document.validation import validate_encf
from dgii_encf.dgii_encf.doctype.ecf_document.ecf_line_limits import validate_ecf_line_count
from dgii_encf.dgii_encf.doctype.ecf_document.credit_note_dates import (
    credit_note_indicator as _shared_credit_note_indicator,
)
from dgii_encf.dgii_encf.doctype.ecf_document.technical_contingency_policy import (
    is_contingency_replacement,
    validate_physical_receipt_number,
)
from dgii_encf.dgii_encf.doctype.ecf_document.submission_policy import validate_deferred_submission


ECF_TYPES = frozenset({"31", "32", "33", "34", "41", "43", "44", "45", "46", "47"})
WITHHOLDING_ECF_TYPES = frozenset({"31", "33", "34", "41", "47"})
SOURCE_DOCTYPE_BY_ECF_TYPE = {
    "31": "Sales Invoice",
    "32": "Sales Invoice",
    "33": "Sales Invoice",
    "34": "Sales Invoice",
    "41": "Purchase Invoice",
    "43": "ECF Minor Expense",
    "44": "Sales Invoice",
    "45": "Sales Invoice",
    "46": "Sales Invoice",
    "47": "Purchase Invoice",
}
TAX_RATES = {"1": Decimal("18"), "2": Decimal("16"), "3": Decimal("0"), "4": Decimal("0")}
RFCE_THRESHOLD_DOP = Decimal("250000.00")
DGII_CURRENCIES = frozenset(
    {"BRL", "CAD", "CHF", "CHY", "XDR", "DKK", "EUR", "GBP", "JPY", "NOK", "SCP", "SEK", "USD", "VEF", "HTG", "MXN", "COP"}
)
RFCE_TOTAL_FIELDS = (
    "MontoGravadoTotal",
    "MontoGravadoI1",
    "MontoGravadoI2",
    "MontoGravadoI3",
    "MontoExento",
    "TotalITBIS",
    "TotalITBIS1",
    "TotalITBIS2",
    "TotalITBIS3",
    "MontoImpuestoAdicional",
    "ImpuestosAdicionales",
    "MontoTotal",
    "MontoNoFacturable",
    "MontoPeriodo",
)


def is_ecf_source_doctype_allowed(ecf_type, source_doctype):
    ecf_type = str(ecf_type or "")
    source_doctype = str(source_doctype or "")
    if ecf_type == "34":
        return source_doctype in {"Sales Invoice", "Purchase Invoice"}
    return SOURCE_DOCTYPE_BY_ECF_TYPE.get(ecf_type) == source_doctype


def build_ecf_xml(invoice, settings):
    """Build DGII e-CF XML from the normalized ERPNext source-document mapping."""
    ecf_type = str(_value(invoice, "ecf_type", ""))
    if ecf_type not in ECF_TYPES:
        raise ValueError("El tipo de e-CF no está soportado por el generador DGII.")

    source_doctype = str(_value(invoice, "source_doctype", "Sales Invoice") or "Sales Invoice")
    if not is_ecf_source_doctype_allowed(ecf_type, source_doctype):
        expected_source = (
            "Sales Invoice o Purchase Invoice" if ecf_type == "34" else SOURCE_DOCTYPE_BY_ECF_TYPE[ecf_type]
        )
        raise ValueError(
            f"El e-CF {ecf_type} debe generarse desde {expected_source}, "
            f"no desde {source_doctype}."
        )
    deferred_submission = validate_deferred_submission(
        _value(invoice, "deferred_submission"),
        ecf_type,
        _value(settings, "environment"),
        _value(settings, "dgii_deferred_submission_authorized"),
    )
    contingency_replacement = is_contingency_replacement(
        _value(invoice, "contingency_replacement")
    )
    if contingency_replacement and source_doctype != "Sales Invoice":
        raise ValueError("El reemplazo de contingencia requiere una factura de venta.")
    if contingency_replacement and deferred_submission:
        raise ValueError("Un e-CF de reemplazo por contingencia no puede emitirse en modalidad de envío diferido.")

    encf = validate_encf(_value(invoice, "encf"), ecf_type)
    currency = str(_value(invoice, "currency", "") or "").strip()
    company = _value(invoice, "company", {}) or {}
    buyer = _value(invoice, "buyer", {}) or {}
    generation_invoice = invoice
    foreign_lines = None
    foreign_totals = None
    exchange_rate = None
    if currency != "DOP":
        if currency not in DGII_CURRENCIES:
            raise ValueError(f"La moneda {currency or '(vacía)'} no está admitida por DGII para e-CF.")
        if str(_value(company, "default_currency", "DOP") or "DOP").upper() != "DOP":
            raise ValueError("La conversión de e-CF a DOP requiere que la moneda base de la empresa sea DOP.")
        exchange_rate = _exchange_rate(_value(invoice, "conversion_rate"))
        source_lines = _value(invoice, "items", []) or []
        foreign_lines, foreign_totals = _build_lines_and_totals(source_lines, invoice, ecf_type)
        generation_invoice = _convert_invoice_to_dop(invoice, exchange_rate)
    lines = _value(generation_invoice, "items", []) or []
    if not lines:
        raise ValueError("La factura debe tener al menos una línea para generar el e-CF.")

    issuer_rnc = _normalize_tax_id(_value(company, "tax_id"))
    issuer_name = _required_text(_value(company, "company_name"), "Razón social del emisor")
    issuer_address = _required_text(_value(company, "address"), "Dirección del emisor")
    buyer_tax_id = _value(buyer, "tax_id")
    buyer_foreign_id = str(_value(buyer, "foreign_id", "") or "").strip()
    buyer_rnc = ""
    if buyer_tax_id:
        tax_digits = "".join(character for character in str(buyer_tax_id) if "0" <= character <= "9")
        if len(tax_digits) in {9, 11}:
            buyer_rnc = tax_digits
        elif not buyer_foreign_id and ecf_type in {"32", "46", "47"}:
            buyer_foreign_id = str(buyer_tax_id).strip()
        elif not buyer_foreign_id:
            raise ValueError("El RNC/Cédula del comprador debe contener 9 u 11 dígitos.")
    if ecf_type in {"46", "47"} and buyer_foreign_id:
        buyer_rnc = ""
    buyer_name = str(_value(buyer, "name", "") or "").strip()

    income_type = str(_value(settings, "income_type", "") or "").strip()
    income_required = ecf_type in {"31", "32", "33", "44", "45", "46"}
    if income_required and income_type not in {"01", "02", "03", "04", "05", "06"}:
        raise ValueError("Configura un tipo de ingresos DGII válido en Configuración e-CF.")

    sequence_expiry = _value(invoice, "sequence_expiry_date")
    expiry_required = ecf_type in {"31", "33", "41", "43", "44", "45", "46", "47"}
    if expiry_required and not sequence_expiry:
        raise ValueError(f"El e-CF {ecf_type} requiere la fecha de vencimiento de la secuencia autorizada.")

    line_data, totals = _build_lines_and_totals(lines, generation_invoice, ecf_type)
    grand_total = _money(_value(generation_invoice, "grand_total"), "Total de la factura")
    if deferred_submission and is_rfce_required(ecf_type, currency, grand_total, contingency_replacement):
        raise ValueError(
            "El e-CF 32 menor a RD$250,000 se transmite como RFCE, cuyo formato no admite el indicador de envío diferido."
        )
    if ecf_type == "34":
        grand_total = abs(grand_total)
        if foreign_totals:
            foreign_totals["calculated_total"] = abs(foreign_totals["calculated_total"])
    validate_ecf_line_count(
        ecf_type,
        grand_total,
        len(line_data),
        enforce_xml_schema_limit=True,
    )
    if foreign_totals:
        foreign_grand_total = _money(_value(invoice, "grand_total"), "Total de la factura en moneda extranjera")
        if ecf_type == "34":
            foreign_grand_total = abs(foreign_grand_total)
        if abs(foreign_grand_total - foreign_totals["calculated_total"]) > Decimal("0.02"):
            raise ValueError("El total en moneda extranjera no coincide con los montos DGII calculados.")
    if abs(grand_total - totals["calculated_total"]) > Decimal("0.02"):
        raise ValueError(
            "El total DGII calculado no coincide con el documento ERPNext. Revisa descuentos, impuestos adicionales y redondeos."
        )

    reference = _value(invoice, "reference", {}) or {}
    modification_reason = ""
    modification_code = ""
    if contingency_replacement:
        reference_encf = _required_text(_value(reference, "encf"), "NCF físico reemplazado")
        reference_date = _required_text(_value(reference, "date"), "Fecha del NCF físico reemplazado")
        modification_code = str(_value(reference, "modification_code", "") or "").strip()
        if modification_code != "4":
            raise ValueError("El e-CF de reemplazo por contingencia requiere el código de modificación 4.")
        if len(reference_encf) not in {11, 13, 19}:
            raise ValueError("El NCF físico reemplazado debe tener 11, 13 o 19 caracteres.")
        validate_physical_receipt_number(reference_encf[:3], reference_encf, ecf_type)
        if ecf_type == "34":
            credit_note_indicator = _credit_note_indicator(
                _value(invoice, "posting_date"), reference_date
            )
            supplied_indicator = _value(invoice, "credit_note_indicator")
            if supplied_indicator not in (None, "") and str(supplied_indicator) != credit_note_indicator:
                raise ValueError("El indicador de Nota de Crédito no coincide con la diferencia de fechas (30 días).")
    elif ecf_type in {"33", "34"}:
        reference_encf = _required_text(_value(reference, "encf"), "e-NCF modificado")
        reference_date = _required_text(_value(reference, "date"), "Fecha del e-NCF modificado")
        modification_reason = _required_text(_value(reference, "reason"), "Razón de modificación")
        modification_code = str(_value(reference, "modification_code", "") or "").partition(" - ")[0].strip()
        if not 11 <= len(reference_encf) <= 19:
            raise ValueError("El número del comprobante modificado debe contener entre 11 y 19 caracteres.")
        if ecf_type == "33" and modification_code != "3":
            raise ValueError("La Nota de Débito e-CF 33 solo admite el código de modificación 3.")
        if ecf_type == "34":
            if modification_code not in {"1", "2", "3"}:
                raise ValueError("La Nota de Crédito e-CF 34 requiere un código de modificación 1, 2 o 3.")
            credit_note_indicator = _credit_note_indicator(
                _value(invoice, "posting_date"), reference_date
            )
            supplied_indicator = _value(invoice, "credit_note_indicator")
            if supplied_indicator not in (None, "") and str(supplied_indicator) != credit_note_indicator:
                raise ValueError("El indicador de Nota de Crédito no coincide con la diferencia de fechas (30 días).")
            reference_total = _value(reference, "total")
            if reference_total is None:
                raise ValueError("La Nota de Crédito e-CF 34 requiere el total del e-CF modificado.")
            validate_credit_note_total(
                grand_total,
                reference_total,
                _value(reference, "previous_credit_note_totals", []) or [],
            )

    reference_ecf_type = str(_value(reference, "ecf_type", "") or "").strip()
    if not reference_ecf_type:
        reference_number = str(_value(reference, "encf", "") or "").strip().upper()
        if len(reference_number) >= 3 and reference_number.startswith("E") and reference_number[1:3].isdigit():
            reference_ecf_type = reference_number[1:3]
    buyer_identity_required = True
    if ecf_type in {"33", "34"} and reference_ecf_type == "32":
        modified_total = _value(reference, "total")
        if modified_total is not None:
            buyer_identity_required = _money(modified_total, "Total del e-CF modificado") >= RFCE_THRESHOLD_DOP

    if ecf_type in {"31", "33", "34", "41", "45"} and buyer_identity_required:
        buyer_identifier = buyer_rnc
        if ecf_type in {"33", "34"} and reference_ecf_type == "32":
            buyer_identifier = buyer_rnc or buyer_foreign_id
        if not buyer_identifier or not buyer_name:
            raise ValueError(
                f"El e-CF {ecf_type} requiere RNC/Cédula o identificación extranjera y razón social del comprador."
            )
    if ecf_type == "44" and not buyer_name:
        raise ValueError("El e-CF 44 requiere la razón social del beneficiario del régimen especial.")
    if ecf_type == "46" and (not buyer_name or not buyer_foreign_id):
        raise ValueError("El e-CF 46 requiere razón social e identificación extranjera del comprador.")
    if ecf_type == "47" and (not buyer_name or not buyer_foreign_id):
        raise ValueError("El e-CF 47 requiere nombre e identificación del beneficiario no residente.")
    if ecf_type == "32" and grand_total >= RFCE_THRESHOLD_DOP and (
        not (buyer_rnc or buyer_foreign_id) or not buyer_name
    ):
        raise ValueError("El e-CF 32 de RD$250,000 o más requiere identificación y nombre del comprador.")

    export_data = _value(generation_invoice, "export", {}) or {}
    if ecf_type == "46" and not _value(export_data, "destination_country"):
        raise ValueError("El e-CF 46 requiere el país de destino de la exportación.")

    root = etree.Element("ECF")
    header = etree.SubElement(root, "Encabezado")
    _append(header, "Version", "1.0")

    id_doc = etree.SubElement(header, "IdDoc")
    _append(id_doc, "TipoeCF", ecf_type)
    _append(id_doc, "eNCF", encf)
    if expiry_required:
        _append(id_doc, "FechaVencimientoSecuencia", _dgii_date(sequence_expiry))
    if ecf_type == "34":
        _append(id_doc, "IndicadorNotaCredito", credit_note_indicator)
    if deferred_submission:
        _append(id_doc, "IndicadorEnvioDiferido", "1")
    if ecf_type not in {"43", "44", "46", "47"}:
        _append(id_doc, "IndicadorMontoGravado", "0")
    omit_income_type = ecf_type in {"41", "43", "47"} or (
        ecf_type == "34"
        and (source_doctype == "Purchase Invoice" or reference_ecf_type in {"41", "43", "47"})
    )
    if income_type and not omit_income_type:
        _append(id_doc, "TipoIngresos", income_type)

    outstanding = _money(
        _value(generation_invoice, "outstanding_amount", grand_total), "Balance pendiente"
    )
    native_withholding_total = Decimal("0.00")
    if ecf_type in WITHHOLDING_ECF_TYPES:
        from dgii_encf.dgii_encf.doctype.ecf_sequence.tax_integration import (
            native_withholding_deduction_totals,
        )

        native_withholding_total = native_withholding_deduction_totals(
            _value(generation_invoice, "taxes", []) or [],
            _value(generation_invoice, "conversion_rate", 1) or 1,
            source_doctype=source_doctype,
        )["amount"]
    gross_outstanding = outstanding + native_withholding_total
    payment_type = "2" if gross_outstanding > Decimal("0.01") else "1"
    if ecf_type != "46" or payment_type:
        _append(id_doc, "TipoPago", payment_type)
    due_date = _value(invoice, "due_date")
    if ecf_type != "43" and payment_type == "2" and due_date:
        _append(id_doc, "FechaLimitePago", _dgii_date(due_date))
    payment_forms = []
    if ecf_type not in {"34", "43", "47"}:
        payment_forms = _payment_forms(
            generation_invoice,
            settings,
            grand_total,
            payment_type,
            native_withholding_total,
        )
    if payment_forms:
        table = etree.SubElement(id_doc, "TablaFormasPago")
        for payment_form, amount in payment_forms:
            form = etree.SubElement(table, "FormaDePago")
            _append(form, "FormaPago", payment_form)
            _append(form, "MontoPago", _format_money(amount))

    issuer = etree.SubElement(header, "Emisor")
    _append(issuer, "RNCEmisor", issuer_rnc)
    _append(issuer, "RazonSocialEmisor", issuer_name[:150])
    _append(issuer, "DireccionEmisor", issuer_address[:100])
    _append(issuer, "FechaEmision", _dgii_date(_value(invoice, "posting_date")))

    if ecf_type != "43":
        buyer_element = etree.SubElement(header, "Comprador")
        if buyer_rnc:
            _append(buyer_element, "RNCComprador", buyer_rnc)
        elif buyer_foreign_id:
            _append(buyer_element, "IdentificadorExtranjero", buyer_foreign_id[:20])
        if buyer_name:
            _append(buyer_element, "RazonSocialComprador", buyer_name[:150])
        buyer_address = str(_value(buyer, "address", "") or "").strip()
        if buyer_address and ecf_type not in {"47"}:
            _append(buyer_element, "DireccionComprador", buyer_address[:100])
        if ecf_type == "46" and _value(buyer, "country"):
            _append(buyer_element, "PaisComprador", str(_value(buyer, "country")).strip()[:60])

    if ecf_type == "46":
        export_fields = (
            ("shipment_date", "FechaEmbarque", _dgii_date),
            ("shipment_number", "NumeroEmbarque", str),
            ("container_number", "NumeroContenedor", str),
            ("port_of_loading", "NombrePuertoEmbarque", str),
            ("delivery_terms", "CondicionesEntrega", str),
            ("fob_total", "TotalFob", _format_money),
            ("insurance", "Seguro", _format_money),
            ("freight", "Flete", _format_money),
            ("other_charges", "OtrosGastos", _format_money),
            ("customs_regime", "RegimenAduanero", str),
            ("port_of_exit", "NombrePuertoSalida", str),
            ("port_of_discharge", "NombrePuertoDesembarque", str),
        )
        additional = [(source, target, formatter) for source, target, formatter in export_fields if _value(export_data, source)]
        if additional:
            information = etree.SubElement(header, "InformacionesAdicionales")
            for source, target, formatter in additional:
                _append(information, target, formatter(_value(export_data, source)))
        transport = etree.SubElement(header, "Transporte")
        _append(transport, "PaisDestino", str(_value(export_data, "destination_country")).strip()[:60])
    elif ecf_type == "47" and _value(buyer, "country"):
        transport = etree.SubElement(header, "Transporte")
        _append(transport, "PaisDestino", str(_value(buyer, "country")).strip()[:60])

    totals_element = etree.SubElement(header, "Totales")
    if ecf_type in {"43", "44", "47"}:
        if totals["exempt_total"]:
            _append(totals_element, "MontoExento", _format_money(totals["exempt_total"]))
    else:
        _append(totals_element, "MontoGravadoTotal", _format_money(totals["taxable_total"]))
        for indicator in ("1", "2", "3"):
            base = totals[f"taxable_{indicator}"]
            if base:
                _append(totals_element, f"MontoGravadoI{indicator}", _format_money(base))
    if totals["exempt_total"] and ecf_type not in {"43", "44", "47"}:
        _append(totals_element, "MontoExento", _format_money(totals["exempt_total"]))
    if ecf_type not in {"43", "44", "47"}:
        for indicator, rate in (("1", "18"), ("2", "16"), ("3", "0")):
            if totals[f"taxable_{indicator}"]:
                _append(totals_element, f"ITBIS{indicator}", rate)
        if totals["total_itbis"] or any(
            totals[f"taxable_{indicator}"] for indicator in ("1", "2", "3")
        ):
            _append(totals_element, "TotalITBIS", _format_money(totals["total_itbis"]))
        for indicator in ("1", "2", "3"):
            if totals[f"taxable_{indicator}"]:
                _append(totals_element, f"TotalITBIS{indicator}", _format_money(totals[f"itbis_{indicator}"]))
        if totals["additional_tax_total"]:
            _append(totals_element, "MontoImpuestoAdicional", _format_money(totals["additional_tax_total"]))
            additional_taxes_element = etree.SubElement(totals_element, "ImpuestosAdicionales")
            for additional_tax in totals["additional_taxes"]:
                tax_element = etree.SubElement(additional_taxes_element, "ImpuestoAdicional")
                _append(tax_element, "TipoImpuesto", additional_tax["code"])
                _append(tax_element, "TasaImpuestoAdicional", _format_rate(additional_tax["rate"]))
                if additional_tax["specific"]:
                    _append(
                        tax_element,
                        "MontoImpuestoSelectivoConsumoEspecifico",
                        _format_money(additional_tax["specific"]),
                    )
                if additional_tax["advalorem"]:
                    _append(
                        tax_element,
                        "MontoImpuestoSelectivoConsumoAdvalorem",
                        _format_money(additional_tax["advalorem"]),
                    )
                if additional_tax["other"]:
                    _append(tax_element, "OtrosImpuestosAdicionales", _format_money(additional_tax["other"]))
    _append(totals_element, "MontoTotal", _format_money(grand_total))
    if ecf_type in WITHHOLDING_ECF_TYPES:
        has_withholding = totals["itbis_withheld"] or totals["isr_withheld"]
        if ecf_type == "47" or has_withholding:
            _append(
                totals_element,
                "ValorPagar",
                _format_money(grand_total),
            )
        if ecf_type == "41" or (ecf_type in {"31", "33", "34"} and has_withholding):
            _append(totals_element, "TotalITBISRetenido", _format_money(totals["itbis_withheld"]))
        if ecf_type == "47" or totals["isr_withheld"]:
            _append(totals_element, "TotalISRRetencion", _format_money(totals["isr_withheld"]))

    if foreign_totals:
        _append_other_currency_totals(header, currency, exchange_rate, foreign_totals)

    details = etree.SubElement(root, "DetallesItems")
    for index, line in enumerate(line_data, start=1):
        item = etree.SubElement(details, "Item")
        _append(item, "NumeroLinea", index)
        _append(item, "IndicadorFacturacion", line["tax_indicator"])
        if ecf_type in {"41", "47"} or (
            ecf_type in {"31", "33", "34"} and line["withholding_indicator"]
        ):
            retention = etree.SubElement(item, "Retencion")
            _append(retention, "IndicadorAgenteRetencionoPercepcion", line["withholding_indicator"])
            if ecf_type in {"31", "33", "34", "41"}:
                _append(retention, "MontoITBISRetenido", _format_money(line["itbis_withheld"]))
            if ecf_type == "47" or ecf_type in {"31", "33", "34"} or line["isr_withheld"]:
                _append(retention, "MontoISRRetenido", _format_money(line["isr_withheld"]))
        _append(item, "NombreItem", line["name"][:80])
        _append(item, "IndicadorBienoServicio", "1" if line["is_stock_item"] else "2")
        description = line["description"]
        if description:
            _append(item, "DescripcionItem", description[:1000])
        _append(item, "CantidadItem", _format_quantity(line["qty"]))
        _append_additional_tax_item_fields(item, line)
        _append(item, "PrecioUnitarioItem", _format_unit_price(line["rate"]))
        if line["discount"]:
            _append(item, "DescuentoMonto", _format_money(line["discount"]))
            discount_table = etree.SubElement(item, "TablaSubDescuento")
            for discount_amount in line["discounts"]:
                sub_discount = etree.SubElement(discount_table, "SubDescuento")
                _append(sub_discount, "TipoSubDescuento", "$")
                _append(sub_discount, "MontoSubDescuento", _format_money(discount_amount))
        if line["additional_tax_codes"]:
            tax_table = etree.SubElement(item, "TablaImpuestoAdicional")
            for code in line["additional_tax_codes"]:
                additional_tax = etree.SubElement(tax_table, "ImpuestoAdicional")
                _append(additional_tax, "TipoImpuesto", code)
        if foreign_lines:
            _append_other_currency_line(item, foreign_lines[index - 1])
        _append(item, "MontoItem", _format_money(line["amount"]))

    if contingency_replacement:
        reference_element = etree.SubElement(root, "InformacionReferencia")
        _append(reference_element, "NCFModificado", reference_encf)
        _append(reference_element, "FechaNCFModificado", _dgii_date(reference_date))
        _append(reference_element, "CodigoModificacion", "4")
    elif ecf_type in {"33", "34"}:
        reference_element = etree.SubElement(root, "InformacionReferencia")
        _append(reference_element, "NCFModificado", str(_value(reference, "encf")).strip())
        _append(reference_element, "FechaNCFModificado", _dgii_date(_value(reference, "date")))
        _append(reference_element, "CodigoModificacion", modification_code)
        _append(reference_element, "RazonModificacion", modification_reason[:90])

    _append(root, "FechaHoraFirma", _signature_datetime())
    return etree.tostring(root, encoding="UTF-8", xml_declaration=True, pretty_print=True)


def update_signature_datetime(xml_content):
    """Refresh FechaHoraFirma immediately before signing in Dominican local time."""
    if isinstance(xml_content, str):
        xml_content = xml_content.encode("utf-8")
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False)
    try:
        root = etree.fromstring(xml_content, parser)
    except (TypeError, etree.XMLSyntaxError) as error:
        raise ValueError("El XML e-CF generado no es válido para actualizar la hora de firma.") from error
    if root.getroottree().docinfo.doctype:
        raise ValueError("El XML no puede incluir una declaración DOCTYPE.")
    signature_time = root.find("FechaHoraFirma")
    if signature_time is None:
        raise ValueError("El XML e-CF debe incluir FechaHoraFirma antes de firmarse.")
    signature_time.text = _signature_datetime()
    return etree.tostring(root, encoding="UTF-8", xml_declaration=True, pretty_print=True)


def build_rfce_xml(signed_ecf_xml):
    """Convert a signed E32 into a DGII RFCE summary XML, before signing the summary."""
    if isinstance(signed_ecf_xml, str):
        signed_ecf_xml = signed_ecf_xml.encode("utf-8")
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False)
    try:
        ecf_root = etree.fromstring(signed_ecf_xml, parser)
    except (TypeError, etree.XMLSyntaxError) as error:
        raise ValueError("El XML e-CF firmado no es válido para crear el RFCE.") from error

    ecf_type = ecf_root.findtext("./Encabezado/IdDoc/TipoeCF")
    encf = ecf_root.findtext("./Encabezado/IdDoc/eNCF")
    if ecf_type != "32" or not encf:
        raise ValueError("El resumen RFCE solo se genera a partir de un e-CF tipo 32 firmado.")
    total = ecf_root.findtext("./Encabezado/Totales/MontoTotal")
    if total is None or _money(total, "Total del e-CF") >= RFCE_THRESHOLD_DOP:
        raise ValueError("El RFCE solo se utiliza para e-CF 32 con total menor a RD$250,000.")
    from dgii_encf.dgii_encf.doctype.ecf_document.signing import get_security_code, verify_xml_signature

    verify_xml_signature(signed_ecf_xml)

    security_code = get_security_code(signed_ecf_xml)

    root = etree.Element("RFCE")
    header = etree.SubElement(root, "Encabezado")
    source_header = ecf_root.find("./Encabezado")
    for name in ("Version",):
        _copy_element(source_header, header, name)

    source_id_doc = source_header.find("./IdDoc")
    id_doc = etree.SubElement(header, "IdDoc")
    for name in ("TipoeCF", "eNCF", "TipoIngresos", "TipoPago", "TablaFormasPago"):
        _copy_element(source_id_doc, id_doc, name)

    source_issuer = source_header.find("./Emisor")
    issuer = etree.SubElement(header, "Emisor")
    for name in ("RNCEmisor", "RazonSocialEmisor", "FechaEmision"):
        _copy_element(source_issuer, issuer, name)

    source_buyer = source_header.find("./Comprador")
    buyer = etree.SubElement(header, "Comprador")
    for name in ("RNCComprador", "IdentificadorExtranjero", "RazonSocialComprador"):
        _copy_element(source_buyer, buyer, name)

    source_totals = source_header.find("./Totales")
    totals = etree.SubElement(header, "Totales")
    for name in RFCE_TOTAL_FIELDS:
        _copy_element(source_totals, totals, name)
    for additional_tax in totals.findall("./ImpuestosAdicionales/ImpuestoAdicional"):
        rate = additional_tax.find("TasaImpuestoAdicional")
        if rate is not None:
            additional_tax.remove(rate)
    _append(header, "CodigoSeguridadeCF", security_code)
    return etree.tostring(root, encoding="UTF-8", xml_declaration=True, pretty_print=True)


def is_rfce_required(ecf_type, currency, total, contingency_replacement=False):
    """Whether DGII requires the summary service for an eligible type-32 invoice."""
    return (
        not is_contingency_replacement(contingency_replacement)
        and str(ecf_type) == "32"
        and str(currency or "").strip().upper() == "DOP"
        and _money(total, "Total del e-CF") < RFCE_THRESHOLD_DOP
    )


def _exchange_rate(value):
    rate = _decimal(value, "TipoCambio")
    if rate <= 0 or rate > Decimal("999.9999"):
        raise ValueError("TipoCambio debe ser mayor que cero y tener como máximo tres enteros y cuatro decimales.")
    normalized_rate = rate.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
    if normalized_rate <= 0:
        raise ValueError("TipoCambio debe ser mayor que cero luego de redondearse a cuatro decimales.")
    return normalized_rate


def _convert_invoice_to_dop(invoice, exchange_rate):
    converted = copy.deepcopy(invoice)
    _convert_amount_fields(
        converted,
        {
            "grand_total": "base_grand_total",
            "total_taxes_and_charges": "base_total_taxes_and_charges",
            "outstanding_amount": "base_outstanding_amount",
        },
        exchange_rate,
    )
    for line in _value(converted, "items", []) or []:
        _convert_amount_fields(
            line,
            {
                "rate": ("base_rate", 4),
                "amount": "base_amount",
                "net_amount": "base_net_amount",
                "discount_amount": "base_discount_amount",
                "distributed_discount_amount": "base_distributed_discount_amount",
                "dgii_reference_unit_price": (None, 4),
                "itbis_withheld": "base_itbis_withheld",
                "isr_withheld": "base_isr_withheld",
            },
            exchange_rate,
        )
    for tax in _value(converted, "taxes", []) or []:
        _convert_amount_fields(
            tax,
            {
                "tax_amount": "base_tax_amount",
                "tax_amount_after_discount_amount": "base_tax_amount_after_discount_amount",
            },
            exchange_rate,
        )
    for tax in _value(converted, "item_wise_tax_details", []) or []:
        _convert_amount_fields(tax, {"amount": "base_amount"}, exchange_rate)
    for payment in _value(converted, "payments", []) or []:
        _convert_amount_fields(payment, {"amount": "base_amount"}, exchange_rate)
    export = _value(converted, "export", {}) or {}
    _convert_amount_fields(
        export,
        {name: None for name in ("fob_total", "insurance", "freight", "other_charges")},
        exchange_rate,
    )
    converted["currency"] = "DOP"
    return converted


def _convert_amount_fields(target, field_map, exchange_rate):
    for fieldname, base_field in field_map.items():
        precision = 2
        if isinstance(base_field, tuple):
            base_field, precision = base_field
        value = _value(target, fieldname)
        if value in (None, ""):
            continue
        base_value = _value(target, base_field) if base_field else None
        amount = _decimal(base_value if base_value not in (None, "") else value, fieldname)
        if base_value in (None, ""):
            amount *= exchange_rate
        quantum = Decimal("0.0001") if precision == 4 else Decimal("0.01")
        target[fieldname] = amount.quantize(quantum, rounding=ROUND_HALF_UP)


def _append_other_currency_totals(header, currency, exchange_rate, totals):
    other = etree.SubElement(header, "OtraMoneda")
    _append(other, "TipoMoneda", currency)
    _append(other, "TipoCambio", f"{exchange_rate:.4f}")
    fields = (
        ("MontoGravadoTotalOtraMoneda", "taxable_total"),
        ("MontoGravado1OtraMoneda", "taxable_1"),
        ("MontoGravado2OtraMoneda", "taxable_2"),
        ("MontoGravado3OtraMoneda", "taxable_3"),
        ("MontoExentoOtraMoneda", "exempt_total"),
        ("TotalITBISOtraMoneda", "total_itbis"),
        ("TotalITBIS1OtraMoneda", "itbis_1"),
        ("TotalITBIS2OtraMoneda", "itbis_2"),
        ("TotalITBIS3OtraMoneda", "itbis_3"),
        ("MontoImpuestoAdicionalOtraMoneda", "additional_tax_total"),
    )
    for fieldname, key in fields:
        if totals[key]:
            _append(other, fieldname, _format_money(totals[key]))
    if totals["additional_taxes"]:
        table = etree.SubElement(other, "ImpuestosAdicionalesOtraMoneda")
        for tax in totals["additional_taxes"]:
            entry = etree.SubElement(table, "ImpuestoAdicionalOtraMoneda")
            _append(entry, "TipoImpuestoOtraMoneda", tax["code"])
            _append(entry, "TasaImpuestoAdicionalOtraMoneda", _format_rate(tax["rate"]))
            for key, fieldname in (
                ("specific", "MontoImpuestoSelectivoConsumoEspecificoOtraMoneda"),
                ("advalorem", "MontoImpuestoSelectivoConsumoAdvaloremOtraMoneda"),
                ("other", "OtrosImpuestosAdicionalesOtraMoneda"),
            ):
                if tax[key]:
                    _append(entry, fieldname, _format_money(tax[key]))
    _append(other, "MontoTotalOtraMoneda", _format_money(totals["calculated_total"]))


def _append_other_currency_line(item, line):
    detail = etree.SubElement(item, "OtraMonedaDetalle")
    _append(detail, "PrecioOtraMoneda", _format_unit_price(line["rate"]))
    if line["discount"]:
        _append(detail, "DescuentoOtraMoneda", _format_money(line["discount"]))
    _append(detail, "MontoItemOtraMoneda", _format_money(line["amount"]))


def _invoice_tax_data(invoice, ecf_type):
    tax_rows = _value(invoice, "taxes")
    if tax_rows is None:
        raise ValueError("El mapeo de la factura debe incluir las filas de impuestos para validar el ITBIS.")

    total_itbis = Decimal("0.00")
    additional_taxes = {}
    line_tax_codes = {}
    line_isc_amounts = {}
    items = _value(invoice, "items", []) or []
    item_wise_rows = _value(invoice, "item_wise_tax_details", []) or []
    source_doctype = str(_value(invoice, "source_doctype", "") or "").strip()
    item_indexes = {
        str(_value(item, "source_row_name", "")): index
        for index, item in enumerate(items)
        if _value(item, "source_row_name")
    }
    for tax in tax_rows:
        description = " ".join(
            str(_value(tax, field, "") or "") for field in ("account_head", "description")
        ).casefold()
        is_explicit_withholding = _truthy(
            _value(tax, "is_tax_withholding_account")
        ) or bool(str(_value(tax, "dgii_withholding_type", "") or "").strip())
        is_purchase_add_charge = (
            source_doctype == "Purchase Invoice"
            and str(_value(tax, "add_deduct_tax", "") or "").strip().casefold() == "add"
        )
        is_withholding = is_explicit_withholding or (
            not is_purchase_add_charge
            and any(marker in description for marker in ("reten", "withhold"))
        )
        if is_withholding:
            continue

        amount_value = _value(tax, "tax_amount_after_discount_amount")
        if amount_value is None:
            amount_value = _value(tax, "tax_amount", 0)
        amount = _money(amount_value or 0, "Impuesto de la factura")
        if "itbis" in description:
            if _truthy(_value(tax, "included_in_print_rate")):
                raise ValueError(
                    "El generador e-CF actual no admite ITBIS incluido en el precio; "
                    "las líneas se representan con importes exclusivos de ITBIS."
                )
            total_itbis += amount
            continue
        if not amount:
            continue
        if ecf_type not in {"31", "32", "33", "34", "45"}:
            raise ValueError(f"El e-CF {ecf_type} no admite impuestos adicionales en este flujo.")

        code_label = str(_value(tax, "dgii_additional_tax_code", "") or "").strip()
        if not code_label:
            raise ValueError(
                "Cada impuesto adicional requiere un código de impuesto adicional DGII en la fila de impuestos."
            )
        code, separator, _ = code_label.partition(" - ")
        if separator and not code_label[len(code) + len(separator):].strip():
            code = code_label
        if len(code) != 3 or not code.isdigit() or not 1 <= int(code) <= 39:
            raise ValueError("El código DGII del impuesto adicional debe estar entre 001 y 039.")
        rate = _decimal(_value(tax, "rate"), "Tasa del impuesto adicional DGII")
        if rate <= 0 or rate > Decimal("999.99"):
            raise ValueError("La tasa del impuesto adicional DGII debe estar entre 0.01 y 999.99.")
        if amount < 0:
            if ecf_type == "34":
                amount = abs(amount)
            else:
                raise ValueError("Los impuestos adicionales no pueden ser negativos.")

        tax_name = str(_value(tax, "source_row_name", "") or _value(tax, "name", "") or "")
        allocations = {}
        for item_wise in item_wise_rows:
            if str(_value(item_wise, "tax_row", "") or "") != tax_name:
                continue
            item_name = str(_value(item_wise, "item_row", "") or "")
            if item_name not in item_indexes:
                raise ValueError("El desglose por línea del impuesto adicional contiene un artículo desconocido.")
            item_amount = _money(_value(item_wise, "amount"), "Impuesto adicional por línea")
            if item_amount < 0:
                if ecf_type == "34":
                    item_amount = abs(item_amount)
                else:
                    raise ValueError("Los impuestos adicionales por línea no pueden ser negativos.")
            index = item_indexes[item_name]
            allocations[index] = allocations.get(index, Decimal("0.00")) + item_amount

        if not allocations or abs(sum(allocations.values(), Decimal("0.00")) - amount) > Decimal("0.02"):
            raise ValueError(
                "El impuesto adicional requiere un desglose por línea que coincida con el monto de la fila de impuestos."
            )

        category = _additional_tax_category(code)
        key = (code, rate)
        additional = additional_taxes.setdefault(
            key,
            {"code": code, "rate": rate, "other": Decimal("0.00"), "specific": Decimal("0.00"), "advalorem": Decimal("0.00")},
        )
        additional[category] += amount
        for index, item_amount in allocations.items():
            line_tax_codes.setdefault(index, set()).add(code)
            if int(code) >= 6:
                line_isc_amounts[index] = line_isc_amounts.get(index, Decimal("0.00")) + item_amount

    if ecf_type == "34":
        total_itbis = abs(total_itbis)
    entries = [additional_taxes[key] for key in sorted(additional_taxes, key=lambda value: (int(value[0]), value[1]))]
    return total_itbis, entries, line_tax_codes, line_isc_amounts


def _invoice_tax_totals(invoice, ecf_type):
    total_itbis, additional_taxes, _, _ = _invoice_tax_data(invoice, ecf_type)
    additional_total = sum(
        (tax["other"] + tax["specific"] + tax["advalorem"] for tax in additional_taxes),
        Decimal("0.00"),
    )
    return total_itbis, additional_total


def _additional_tax_category(code):
    numeric_code = int(code)
    if numeric_code <= 5:
        return "other"
    if numeric_code <= 22:
        return "specific"
    return "advalorem"


def _is_missing_additional_tax_value(value):
    return value is None or (isinstance(value, str) and not value.strip())


def _normalize_optional_zero(line, fieldname, label):
    value = line[fieldname]
    if _is_missing_additional_tax_value(value):
        line[fieldname] = None
    elif _decimal(value, label) == 0:
        line[fieldname] = None


def _validate_additional_tax_item_data(line):
    codes = {int(code) for code in line["additional_tax_codes"]}
    for fieldname in ("reference_quantity", "reference_unit", "subquantity", "subquantity_unit"):
        if _is_missing_additional_tax_value(line[fieldname]):
            line[fieldname] = None

    if line["reference_unit"] is None:
        _normalize_optional_zero(line, "reference_quantity", "Cantidad de referencia")
    if line["subquantity_unit"] is None:
        _normalize_optional_zero(line, "subquantity", "Subcantidad")
    _normalize_optional_zero(line, "alcohol_degrees", "Grados de alcohol")
    _normalize_optional_zero(line, "reference_unit_price", "Precio unitario de referencia")

    reference_quantity = line["reference_quantity"]
    reference_unit = line["reference_unit"]
    if (reference_quantity is not None) != (reference_unit is not None):
        raise ValueError("Cantidad de referencia y unidad de referencia DGII deben informarse juntas.")
    if any(6 <= code <= 22 for code in codes) and (reference_quantity is None or reference_unit is None):
        raise ValueError("Cantidad de referencia y unidad DGII son obligatorias para ISC específico.")
    if reference_quantity is not None:
        quantity = _decimal(reference_quantity, "Cantidad de referencia")
        if quantity < 0:
            raise ValueError("La cantidad de referencia DGII no puede ser negativa.")
        _validate_unit_code(reference_unit, "Unidad de referencia")

    subquantity = line["subquantity"]
    subquantity_unit = line["subquantity_unit"]
    if (subquantity is not None) != (subquantity_unit is not None):
        raise ValueError("La subcantidad y su unidad DGII deben informarse juntas.")
    if subquantity is not None:
        if _decimal(subquantity, "Subcantidad") < 0:
            raise ValueError("La subcantidad DGII no puede ser negativa.")
        _validate_unit_code(subquantity_unit, "Unidad de subcantidad")

    alcohol_degrees = line["alcohol_degrees"]
    if alcohol_degrees is not None:
        if _decimal(alcohol_degrees, "Grados de alcohol") <= 0:
            raise ValueError("Los grados de alcohol DGII deben ser mayores que cero.")
    if any(6 <= code <= 18 for code in codes) and alcohol_degrees is None:
        raise ValueError("Los grados de alcohol DGII son obligatorios para ISC específico de bebidas.")

    reference_price = line["reference_unit_price"]
    if reference_price is not None and _decimal(reference_price, "Precio unitario de referencia") <= 0:
        raise ValueError("El precio unitario de referencia DGII debe ser mayor que cero.")


def _validate_unit_code(value, label):
    unit = _decimal(value, label)
    if unit != unit.to_integral_value() or not 1 <= int(unit) <= 62:
        raise ValueError(f"{label} DGII debe ser un código de unidad entre 1 y 62.")


def _append_additional_tax_item_fields(item, line):
    if line["reference_quantity"] not in (None, ""):
        _append(item, "CantidadReferencia", _format_quantity(line["reference_quantity"]))
        _append(item, "UnidadReferencia", int(_decimal(line["reference_unit"], "Unidad de referencia")))
    if line["subquantity"] not in (None, ""):
        table = etree.SubElement(item, "TablaSubcantidad")
        subquantity = etree.SubElement(table, "SubcantidadItem")
        _append(subquantity, "Subcantidad", _format_subquantity(line["subquantity"]))
        _append(
            subquantity,
            "CodigoSubcantidad",
            int(_decimal(line["subquantity_unit"], "Unidad de subcantidad")),
        )
    if line["alcohol_degrees"] not in (None, ""):
        _append(item, "GradosAlcohol", _format_rate(line["alcohol_degrees"]))
    if line["reference_unit_price"] not in (None, ""):
        _append(item, "PrecioUnitarioReferencia", _format_money(line["reference_unit_price"]))


def _build_lines_and_totals(lines, invoice, ecf_type):
    line_data = []
    actual_itbis, additional_taxes, line_tax_codes, line_isc_amounts = _invoice_tax_data(invoice, ecf_type)
    additional_tax_total = sum(
        (tax["other"] + tax["specific"] + tax["advalorem"] for tax in additional_taxes),
        Decimal("0.00"),
    )
    taxable = {"1": Decimal("0"), "2": Decimal("0"), "3": Decimal("0")}
    itbis = {"1": Decimal("0"), "2": Decimal("0"), "3": Decimal("0")}
    exempt_total = Decimal("0")
    itbis_withheld = Decimal("0")
    isr_withheld = Decimal("0")
    required_indicators = {"43": "4", "44": "4", "46": "3", "47": "4"}

    for line_index, line in enumerate(lines):
        tax_indicator = required_indicators.get(
            ecf_type, str(_value(line, "dgii_tax_indicator", "") or "").strip()
        )
        if tax_indicator not in TAX_RATES:
            raise ValueError(
                "Cada artículo debe tener configurado su indicador de facturación DGII (1, 2, 3 o 4)."
            )
        qty = _decimal(_value(line, "qty"), "Cantidad de artículo")
        if ecf_type == "34":
            qty = abs(qty)
        if qty <= 0:
            raise ValueError("La cantidad de cada línea debe ser mayor que cero.")
        rate = _decimal(_value(line, "rate"), "Precio unitario")
        if ecf_type == "34":
            rate = abs(rate)
        unit_discount = _money(_value(line, "discount_amount", 0) or 0, "Descuento unitario")
        distributed_discount = _money(
            _value(line, "distributed_discount_amount", 0) or 0, "Descuento distribuido"
        )
        if ecf_type == "34":
            unit_discount = abs(unit_discount)
            distributed_discount = abs(distributed_discount)
        elif unit_discount < 0 or distributed_discount < 0:
            raise ValueError("Los descuentos de línea no pueden ser negativos.")
        discount_parts = []
        if unit_discount:
            discount_parts.append(_money(unit_discount * qty, "Descuento de línea"))
            rate += unit_discount
        if distributed_discount:
            discount_parts.append(distributed_discount)
        discount = sum(discount_parts, Decimal("0.00"))
        amount_value = _value(line, "net_amount")
        if amount_value is None:
            row_amount = _value(line, "amount")
            if row_amount is None:
                row_amount = (rate - unit_discount) * qty
            amount_value = _decimal(row_amount, "Monto de línea") - distributed_discount
        amount = _money(amount_value, "Monto neto de línea")
        if ecf_type == "34":
            amount = abs(amount)
        if amount < 0:
            raise ValueError("El monto neto de una línea no puede ser negativo.")
        if discount and abs(rate * qty - discount - amount) > Decimal("0.02"):
            raise ValueError("El descuento de la línea no coincide con su monto neto en ERPNext.")

        if ecf_type in {"43", "44", "47"} and tax_indicator != "4":
            raise ValueError(f"El e-CF {ecf_type} requiere indicador de facturación DGII 4 (exento).")
        if ecf_type == "46" and tax_indicator != "3":
            raise ValueError("El e-CF 46 de exportación requiere indicador de facturación DGII 3 (0%).")

        if tax_indicator in taxable:
            taxable[tax_indicator] += amount
            itbis_taxable_amount = amount + line_isc_amounts.get(line_index, Decimal("0.00"))
            itbis[tax_indicator] += _money(
                itbis_taxable_amount * TAX_RATES[tax_indicator] / Decimal("100"), "ITBIS"
            )
        else:
            exempt_total += amount

        withholding_indicator = ""
        line_itbis_withheld = Decimal("0")
        line_isr_withheld = Decimal("0")
        if ecf_type in {"41", "47"}:
            withholding_indicator = str(_value(line, "withholding_indicator", "") or "").strip()
            if ecf_type == "41":
                withholding_indicator = withholding_indicator or "1"
                if withholding_indicator != "1":
                    raise ValueError("El e-CF 41 requiere el indicador de retención 1 según su XSD.")
            elif withholding_indicator not in {"1", "2"}:
                raise ValueError("Cada línea del e-CF 47 requiere el indicador de retención 1 o 2.")
            raw_itbis_withheld = _value(line, "itbis_withheld")
            raw_isr_withheld = _value(line, "isr_withheld")
            if ecf_type == "47" and raw_isr_withheld in (None, ""):
                raise ValueError("Cada línea del e-CF 47 requiere el monto de ISR retenido, aunque sea 0.00.")
            line_itbis_withheld = _money(raw_itbis_withheld or 0, "ITBIS retenido")
            line_isr_withheld = _money(raw_isr_withheld or 0, "ISR retenido")
        elif ecf_type in {"31", "33", "34"}:
            line_itbis_withheld = _money(_value(line, "itbis_withheld") or 0, "ITBIS retenido")
            line_isr_withheld = _money(_value(line, "isr_withheld") or 0, "ISR retenido")
            if line_itbis_withheld or line_isr_withheld:
                withholding_indicator = str(
                    _value(line, "withholding_indicator", "") or "1"
                ).strip()
                if withholding_indicator != "1":
                    raise ValueError(
                        "Las categorías de Tax Withholding Category se serializan como retención DGII (indicador 1)."
                    )

        if ecf_type in WITHHOLDING_ECF_TYPES:
            if line_itbis_withheld < 0 or line_isr_withheld < 0:
                raise ValueError("Los montos retenidos no pueden ser negativos.")
            if ecf_type == "47" and line_itbis_withheld:
                raise ValueError("El e-CF 47 solo admite retención de ISR, no de ITBIS.")
            line_itbis_amount = _money(
                (amount + line_isc_amounts.get(line_index, Decimal("0.00")))
                * TAX_RATES[tax_indicator]
                / Decimal("100"),
                "ITBIS de línea",
            )
            if line_itbis_withheld > line_itbis_amount + Decimal("0.02"):
                raise ValueError("El ITBIS retenido no puede superar el ITBIS calculado para la línea.")
            if line_isr_withheld > amount + line_itbis_amount + Decimal("0.02"):
                raise ValueError("El ISR retenido no puede superar el monto bruto de la línea.")
            itbis_withheld += line_itbis_withheld
            isr_withheld += line_isr_withheld

        line_data.append(
            {
                "tax_indicator": tax_indicator,
                "name": str(_value(line, "item_name", "") or _value(line, "item_code", "") or "").strip(),
                "description": str(_value(line, "description", "") or "").strip(),
                "qty": qty,
                "rate": rate,
                "discount": discount,
                "discounts": discount_parts,
                "amount": amount,
                "is_stock_item": bool(_value(line, "is_stock_item", False)),
                "withholding_indicator": withholding_indicator,
                "itbis_withheld": line_itbis_withheld,
                "isr_withheld": line_isr_withheld,
                "additional_tax_codes": sorted(line_tax_codes.get(line_index, set()), key=int),
                "reference_quantity": _value(line, "dgii_reference_quantity"),
                "reference_unit": _value(line, "dgii_reference_unit"),
                "subquantity": _value(line, "dgii_subquantity"),
                "subquantity_unit": _value(line, "dgii_subquantity_unit"),
                "alcohol_degrees": _value(line, "dgii_alcohol_degrees"),
                "reference_unit_price": _value(line, "dgii_reference_unit_price"),
            }
        )
        if not line_data[-1]["name"]:
            raise ValueError("Cada línea debe tener nombre o código de artículo.")
        if len(line_data[-1]["additional_tax_codes"]) > 2:
            raise ValueError("El detalle DGII permite como máximo dos códigos de impuesto adicional por línea.")
        _validate_additional_tax_item_data(line_data[-1])

    total_itbis = sum(itbis.values(), Decimal("0"))
    if abs(actual_itbis - total_itbis) > Decimal("0.02"):
        raise ValueError(
            "El ITBIS calculado desde los indicadores DGII no coincide con los impuestos de la factura. "
            "Revisa la configuración fiscal antes de emitir."
        )
    if ecf_type in {"43", "44", "47"} and total_itbis:
        raise ValueError(f"El e-CF {ecf_type} no debe desglosar ITBIS en las líneas.")
    taxable_total = sum(taxable.values(), Decimal("0"))
    if itbis_withheld + isr_withheld > taxable_total + exempt_total + total_itbis:
        raise ValueError("El total de las retenciones no puede superar el monto bruto del comprobante.")
    return line_data, {
        "taxable_total": taxable_total,
        "taxable_1": taxable["1"],
        "taxable_2": taxable["2"],
        "taxable_3": taxable["3"],
        "exempt_total": exempt_total,
        "itbis_1": itbis["1"],
        "itbis_2": itbis["2"],
        "itbis_3": itbis["3"],
        "total_itbis": total_itbis,
        "additional_taxes": additional_taxes,
        "additional_tax_total": additional_tax_total,
        "itbis_withheld": itbis_withheld,
        "isr_withheld": isr_withheld,
        "calculated_total": taxable_total + exempt_total + total_itbis + additional_tax_total,
    }


def _payment_forms(invoice, settings, grand_total, payment_type, withholding_total=Decimal("0.00")):
    configured_form = str(_value(settings, "default_payment_form", "") or "").strip()
    if configured_form not in {str(value) for value in range(1, 9)}:
        raise ValueError("Configura la forma de pago DGII predeterminada en Configuración e-CF.")
    payments = _value(invoice, "payments", []) or []
    result = []
    for payment in payments:
        amount = _value(payment, "amount")
        if amount is None or _decimal(amount, "Monto pagado") <= 0:
            continue
        form = str(_value(payment, "dgii_payment_form", "") or configured_form).strip()
        if form not in {str(value) for value in range(1, 9)}:
            raise ValueError("Cada forma de pago de la factura debe usar un código DGII del 1 al 8.")
        result.append((form, _money(amount, "Monto pagado")))
    if len(result) > 7:
        raise ValueError("La tabla DGII permite como máximo siete formas de pago.")
    if payment_type == "2":
        amount_paid = sum((amount for _, amount in result), Decimal("0"))
        outstanding = _money(_value(invoice, "outstanding_amount", grand_total), "Balance pendiente")
        gross_outstanding = outstanding + _money(withholding_total, "Retenciones")
        if not result and gross_outstanding < grand_total - Decimal("0.01"):
            raise ValueError(
                "La factura tiene pagos parciales sin desglose de formas de pago; completa los pagos antes de emitir."
            )
        if result and abs((amount_paid + gross_outstanding) - grand_total) > Decimal("0.02"):
            raise ValueError("Los pagos registrados no coinciden con el total y balance pendiente de la factura.")
        credit_balance = gross_outstanding if result else grand_total
        if credit_balance > Decimal("0"):
            result.append(("4", credit_balance))
        if len(result) > 7:
            raise ValueError("La tabla DGII permite como máximo siete formas de pago.")
    if result:
        if payment_type == "1" and abs(sum((amount for _, amount in result), Decimal("0")) - grand_total) > Decimal("0.02"):
            raise ValueError("Las formas de pago registradas no coinciden con el total de la factura.")
        return result
    return [("4" if payment_type == "2" else configured_form, grand_total)]


def _value(value, key, default=None):
    if isinstance(value, dict):
        return value.get(key, default)
    getter = getattr(value, "get", None)
    if callable(getter):
        found = getter(key)
        return default if found is None else found
    return getattr(value, key, default)


def _truthy(value):
    return str(value or "").strip().casefold() in {"1", "true", "yes", "sí", "si"}


def _append(parent, name, value):
    child = etree.SubElement(parent, name)
    child.text = str(value)
    return child


def _copy_element(source, target, name):
    if source is None:
        return
    element = source.find(name)
    if element is not None:
        target.append(etree.fromstring(etree.tostring(element)))


def _normalize_tax_id(value):
    digits = "".join(character for character in str(value or "") if "0" <= character <= "9")
    if len(digits) not in {9, 11}:
        raise ValueError("El RNC/Cédula del emisor debe contener 9 u 11 dígitos.")
    return digits


def _required_text(value, label):
    result = str(value or "").strip()
    if not result:
        raise ValueError(f"{label} es obligatorio para generar el e-CF.")
    return result


def _decimal(value, label):
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as error:
        raise ValueError(f"{label} debe ser un valor numérico válido.") from error
    if not result.is_finite():
        raise ValueError(f"{label} debe ser un valor numérico finito.")
    return result


def _money(value, label):
    return _decimal(value, label).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def validate_credit_note_total(current_total, reference_total, previous_credit_note_totals=()):
    """Ensure this credit note and prior notes do not exceed the modified e-CF total."""
    original_total = abs(_money(reference_total, "Total del e-CF modificado"))
    current_amount = abs(_money(current_total, "Total de la Nota de Crédito"))
    previous_amount = sum(
        (abs(_money(amount, "Total de una Nota de Crédito anterior")) for amount in previous_credit_note_totals),
        Decimal("0.00"),
    )
    if current_amount + previous_amount > original_total:
        raise ValueError(
            "La suma de las Notas de Crédito, incluida esta nota, no puede superar "
            "el total del e-CF modificado."
        )


def _format_money(value):
    return f"{_money(value, 'Monto'):.2f}"


def _format_quantity(value):
    return f"{_decimal(value, 'Cantidad').quantize(Decimal('0.01'), rounding=ROUND_HALF_UP):.2f}"


def _format_subquantity(value):
    return f"{_decimal(value, 'Subcantidad').quantize(Decimal('0.001'), rounding=ROUND_HALF_UP):.3f}"


def _format_rate(value):
    return f"{_decimal(value, 'Tasa DGII').quantize(Decimal('0.01'), rounding=ROUND_HALF_UP):.2f}"


def _format_unit_price(value):
    return f"{_decimal(value, 'Precio unitario').quantize(Decimal('0.0001'), rounding=ROUND_HALF_UP):.4f}"


def _dgii_date(value):
    if isinstance(value, datetime):
        parsed = value.date()
    elif isinstance(value, date):
        parsed = value
    else:
        text = str(value or "").strip()
        parsed = None
        for date_format in ("%Y-%m-%d", "%d-%m-%Y", "%Y/%m/%d"):
            try:
                parsed = datetime.strptime(text, date_format).date()
                break
            except ValueError:
                continue
        if parsed is None:
            raise ValueError(f"Fecha DGII no válida: {text}")
    return parsed.strftime("%d-%m-%Y")


def _credit_note_indicator(issue_date, reference_date):
    return _shared_credit_note_indicator(issue_date, reference_date)


def validate_credit_note_xml_indicator(xml_content, issue_date, reference_date):
    """Check that a type-34 XML uses the DGII ITBIS indicator for its age."""
    expected_indicator = _credit_note_indicator(issue_date, reference_date)
    if isinstance(xml_content, str):
        xml_content = xml_content.encode("utf-8")
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False)
    try:
        root = etree.fromstring(xml_content, parser)
    except (TypeError, etree.XMLSyntaxError) as error:
        raise ValueError("El XML de la Nota de Crédito no es válido para verificar el ITBIS.") from error
    if root.getroottree().docinfo.doctype:
        raise ValueError("El XML de la Nota de Crédito no puede incluir una declaración DOCTYPE.")

    actual_indicator = root.findtext("./Encabezado/IdDoc/IndicadorNotaCredito")
    if actual_indicator != expected_indicator:
        if expected_indicator == "1":
            raise ValueError(
                "La Nota de Crédito supera 30 días calendario; debe usar IndicadorNotaCredito=1, "
                "que informa a DGII que el ITBIS no se rebaja."
            )
        raise ValueError(
            "La Nota de Crédito tiene 30 días calendario o menos; debe usar IndicadorNotaCredito=0."
        )
    return expected_indicator


def _parse_date(value, label):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value or "").strip()
    for date_format in ("%Y-%m-%d", "%d-%m-%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(text, date_format).date()
        except ValueError:
            continue
    raise ValueError(f"{label} no es una fecha válida.")


def _signature_datetime():
    try:
        dominican_timezone = ZoneInfo("America/Santo_Domingo")
    except ZoneInfoNotFoundError:
        dominican_timezone = timezone(timedelta(hours=-4))
    return datetime.now(dominican_timezone).strftime("%d-%m-%Y %H:%M:%S")