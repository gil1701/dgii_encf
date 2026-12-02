import unittest

from lxml import etree

from dgii_encf.dgii_encf.doctype.ecf_document.schema_validation import (
    get_ecf_schema,
    get_ecf_security_code,
    validate_ecf_xml,
)
from dgii_encf.dgii_encf.doctype.ecf_document.validation import ECF_TYPES
from dgii_encf.dgii_encf.doctype.ecf_document.xml_generation import build_ecf_xml


class ECFXMLValidationTests(unittest.TestCase):
    def test_extracts_the_dgii_security_code_from_signature_value(self):
        xml = b'<ECF><Signature xmlns="http://www.w3.org/2000/09/xmldsig#"><SignatureValue>AbC+/1more==</SignatureValue></Signature></ECF>'

        self.assertEqual(get_ecf_security_code(xml), "AbC+/1")

    def test_extracts_six_characters_when_signature_value_is_wrapped(self):
        xml = b'<ECF><Signature xmlns="http://www.w3.org/2000/09/xmldsig#"><SignatureValue>AbC+\n/1more==</SignatureValue></Signature></ECF>'

        self.assertEqual(get_ecf_security_code(xml), "AbC+/1")

    def test_rejects_ecf_without_a_usable_signature_value_for_status_lookup(self):
        with self.assertRaisesRegex(ValueError, "SignatureValue"):
            get_ecf_security_code(b'<ECF><Signature xmlns="http://www.w3.org/2000/09/xmldsig#"/></ECF>')

    def test_all_official_ecf_schemas_compile(self):
        for ecf_type in sorted(ECF_TYPES):
            with self.subTest(ecf_type=ecf_type):
                self.assertIsNotNone(get_ecf_schema(ecf_type))

    def test_type_41_exempt_line_includes_required_zero_itbis_withholding(self):
        invoice = {
            "ecf_type": "41",
            "source_doctype": "Purchase Invoice",
            "encf": "E410000000001",
            "sequence_expiry_date": "2027-12-31",
            "posting_date": "2026-11-25",
            "due_date": "2026-12-25",
            "company": {
                "tax_id": "101010101",
                "company_name": "Empresa de Prueba",
                "address": "Avenida de Prueba 123",
            },
            "buyer": {"tax_id": "131313131", "name": "Proveedor de Prueba"},
            "currency": "DOP",
            "grand_total": "200.00",
            "total_taxes_and_charges": "0.00",
            "taxes": [],
            "outstanding_amount": "200.00",
            "items": [
                {
                    "item_name": "Mercancía de prueba",
                    "qty": "1",
                    "rate": "200.00",
                    "net_amount": "200.00",
                    "discount_amount": "0.00",
                    "dgii_tax_indicator": "4",
                    "is_stock_item": 1,
                    "itbis_withheld": "0.00",
                    "isr_withheld": "0.00",
                }
            ],
        }

        root = etree.fromstring(build_ecf_xml(invoice, {"default_payment_form": "4"}))
        retention = root.find("./DetallesItems/Item/Retencion")

        self.assertEqual(retention.findtext("IndicadorAgenteRetencionoPercepcion"), "1")
        self.assertEqual(retention.findtext("MontoITBISRetenido"), "0.00")
        self.assertEqual(root.findtext("./Encabezado/Totales/TotalITBISRetenido"), "0.00")
        self.assertIsNone(retention.find("MontoISRRetenido"))

    def test_type_41_rejects_indicator_not_allowed_by_its_xsd(self):
        invoice = {
            "ecf_type": "41",
            "source_doctype": "Purchase Invoice",
            "encf": "E410000000001",
            "sequence_expiry_date": "2027-12-31",
            "posting_date": "2026-11-25",
            "company": {
                "tax_id": "101010101",
                "company_name": "Empresa de Prueba",
                "address": "Avenida de Prueba 123",
            },
            "buyer": {"tax_id": "131313131", "name": "Proveedor de Prueba"},
            "currency": "DOP",
            "grand_total": "200.00",
            "total_taxes_and_charges": "0.00",
            "taxes": [],
            "outstanding_amount": "200.00",
            "items": [
                {
                    "item_name": "Mercancía de prueba",
                    "qty": "1",
                    "rate": "200.00",
                    "net_amount": "200.00",
                    "dgii_tax_indicator": "4",
                    "is_stock_item": 1,
                    "withholding_indicator": "2",
                }
            ],
        }

        with self.assertRaisesRegex(ValueError, "indicador de retención 1"):
            build_ecf_xml(invoice, {"default_payment_form": "4"})

    def test_rejects_malformed_xml(self):
        with self.assertRaisesRegex(ValueError, "XML válido"):
            validate_ecf_xml("<ECF>", "31", "E310000000001")

    def test_rejects_doctype(self):
        xml = '<!DOCTYPE ECF [<!ENTITY x "x">]><ECF/>'
        with self.assertRaisesRegex(ValueError, "DOCTYPE"):
            validate_ecf_xml(xml, "31", "E310000000001")

    def test_rejects_non_ecf_root(self):
        with self.assertRaisesRegex(ValueError, "raíz"):
            validate_ecf_xml("<Other/>", "31", "E310000000001")

    def test_rejects_xml_type_mismatch(self):
        xml = """<ECF><Encabezado><IdDoc><TipoeCF>32</TipoeCF>
        <eNCF>E320000000001</eNCF></IdDoc></Encabezado></ECF>"""
        with self.assertRaisesRegex(ValueError, "tipo de e-CF"):
            validate_ecf_xml(xml, "31", "E310000000001")

    def test_rejects_xml_encf_mismatch(self):
        xml = """<ECF><Encabezado><IdDoc><TipoeCF>31</TipoeCF>
        <eNCF>E310000000002</eNCF></IdDoc></Encabezado></ECF>"""
        with self.assertRaisesRegex(ValueError, "e-NCF del XML"):
            validate_ecf_xml(xml, "31", "E310000000001")

    def test_rejects_missing_xml_signature(self):
        xml = """<ECF><Encabezado><IdDoc><TipoeCF>31</TipoeCF>
        <eNCF>E310000000001</eNCF></IdDoc></Encabezado></ECF>"""
        with self.assertRaisesRegex(ValueError, "XMLDSig"):
            validate_ecf_xml(xml, "31", "E310000000001")

    def test_rejects_xml_missing_required_schema_fields(self):
        xml = """<ECF><Encabezado><IdDoc><TipoeCF>31</TipoeCF>
        <eNCF>E310000000001</eNCF></IdDoc></Encabezado>
        <Signature xmlns="http://www.w3.org/2000/09/xmldsig#"/></ECF>"""
        with self.assertRaisesRegex(ValueError, "no cumple el esquema DGII"):
            validate_ecf_xml(xml, "31", "E310000000001")

    def test_rejects_xml_metadata_that_differs_from_the_record(self):
        xml = """<ECF><Encabezado><IdDoc><TipoeCF>31</TipoeCF>
        <eNCF>E310000000001</eNCF></IdDoc>
        <Emisor><RNCEmisor>101010101</RNCEmisor><FechaEmision>25-11-2026</FechaEmision></Emisor>
        <Comprador><RNCComprador>12345678901</RNCComprador></Comprador>
        <Totales><MontoTotal>10.00</MontoTotal></Totales></Encabezado>
        <Signature xmlns="http://www.w3.org/2000/09/xmldsig#"/></ECF>"""
        metadata = (
            ({"expected_rnc_emisor": "101010102"}, "RNC del emisor"),
            ({"expected_rnc_comprador": "12345678902"}, "RNC del comprador"),
            ({"expected_issue_date": "26-11-2026"}, "fecha de emisión"),
            ({"expected_total": "11.00"}, "monto total"),
        )
        for expected_values, message in metadata:
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                validate_ecf_xml(xml, "31", "E310000000001", **expected_values)

        with self.assertRaisesRegex(ValueError, "no cumple el esquema DGII"):
            validate_ecf_xml(
                xml,
                "31",
                "E310000000001",
                expected_rnc_emisor="101010101",
                expected_rnc_comprador="12345678901",
                expected_issue_date="25-11-2026",
                expected_total="10.00",
            )


if __name__ == "__main__":
    unittest.main()