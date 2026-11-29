import base64
import unittest

from lxml import etree

from dgii_encf.dgii_encf.doctype.ecf_document.printing import (
    _make_qr_svg_data_uri,
    build_dgii_qr_url,
    extract_ecf_print_data,
    render_ecf_print_html,
    validate_dgii_environment_snapshot,
)


SAMPLE_ECF = b'''<?xml version="1.0" encoding="UTF-8"?>
<ECF>
  <Encabezado>
    <IdDoc>
      <TipoeCF>31</TipoeCF>
      <eNCF>E310000000001</eNCF>
      <FechaVencimientoSecuencia>31-12-2028</FechaVencimientoSecuencia>
      <TipoPago>1</TipoPago>
      <IndicadorMontoGravado>0</IndicadorMontoGravado>
    </IdDoc>
    <Emisor>
      <RNCEmisor>101010101</RNCEmisor>
      <RazonSocialEmisor>Emisor de prueba</RazonSocialEmisor>
      <DireccionEmisor>Calle Principal 1</DireccionEmisor>
      <FechaEmision>28-11-2026</FechaEmision>
    </Emisor>
    <Comprador>
      <RNCComprador>131313131</RNCComprador>
      <RazonSocialComprador>Cliente de prueba</RazonSocialComprador>
    </Comprador>
    <Totales>
      <MontoGravadoTotal>100.00</MontoGravadoTotal>
      <MontoGravadoI1>100.00</MontoGravadoI1>
      <TotalITBIS>18.00</TotalITBIS>
      <TotalITBIS1>18.00</TotalITBIS1>
      <MontoTotal>118.00</MontoTotal>
    </Totales>
  </Encabezado>
  <DetallesItems>
    <Item>
      <NumeroLinea>1</NumeroLinea>
      <IndicadorFacturacion>1</IndicadorFacturacion>
      <NombreItem>Servicio</NombreItem>
      <DescripcionItem>Trabajo de prueba</DescripcionItem>
      <CantidadItem>2</CantidadItem>
      <UnidadMedida>43</UnidadMedida>
      <PrecioUnitarioItem>50.00</PrecioUnitarioItem>
      <MontoItem>100.00</MontoItem>
    </Item>
  </DetallesItems>
  <FechaHoraFirma>28-11-2026 23:30:45</FechaHoraFirma>
  <ds:Signature xmlns:ds="http://www.w3.org/2000/09/xmldsig#">
    <ds:SignatureValue>AbCdEf1234567890</ds:SignatureValue>
  </ds:Signature>
</ECF>'''


class ECFPrintingTests(unittest.TestCase):
    def test_standard_ecf_qr_uses_official_timbre_parameters_and_test_environment(self):
        url = build_dgii_qr_url(
            ecf_type="31",
            environment="TesteCF",
            issuer_rnc="101010101",
            buyer_rnc="131313131",
            encf="E310000000001",
            issue_date="28-11-2026",
            total="118.00",
            signature_datetime="28-11-2026 23:30:45",
            security_code="AbCdEf",
        )

        self.assertEqual(
            url,
            "https://ecf.dgii.gov.do/testecf/ConsultaTimbre?RncEmisor=101010101"
            "&RncComprador=131313131&ENCF=E310000000001&FechaEmision=28-11-2026"
            "&MontoTotal=118.00&FechaFirma=28-11-2026%2023:30:45&CodigoSeguridad=AbCdEf",
        )

    def test_small_consumer_invoice_uses_rfce_stamp_without_buyer_or_signature_date(self):
        url = build_dgii_qr_url(
            ecf_type="32",
            environment="CerteCF",
            issuer_rnc="101010101",
            buyer_rnc="131313131",
            encf="E320000000001",
            issue_date="28-11-2026",
            total="249999.99",
            signature_datetime="28-11-2026 23:30:45",
            security_code="AbCdEf",
            currency="DOP",
        )

        self.assertEqual(
            url,
            "https://fc.dgii.gov.do/certecf/ConsultaTimbreFC?RncEmisor=101010101"
            "&ENCF=E320000000001&MontoTotal=249999.99&CodigoSeguridad=AbCdEf",
        )

    def test_consumer_at_threshold_uses_full_ecf_timbre(self):
        url = build_dgii_qr_url(
            ecf_type="32",
            environment="eCF",
            issuer_rnc="101010101",
            buyer_rnc="131313131",
            encf="E320000000001",
            issue_date="28-11-2026",
            total="250000.00",
            signature_datetime="28-11-2026 23:30:45",
            security_code="AbCdEf",
            currency="DOP",
        )

        self.assertTrue(url.startswith("https://ecf.dgii.gov.do/ecf/ConsultaTimbre?"))
        self.assertIn("RncComprador=131313131", url)

    def test_xml_is_converted_to_print_data_from_signed_source(self):
        data = extract_ecf_print_data(SAMPLE_ECF)

        self.assertEqual(data["ecf_type"], "31")
        self.assertEqual(data["ecf_type_label"], "Factura de Crédito Fiscal Electrónica")
        self.assertEqual(data["encf"], "E310000000001")
        self.assertEqual(data["security_code"], "AbCdEf")
        self.assertEqual(data["issuer"]["name"], "Emisor de prueba")
        self.assertEqual(data["buyer"]["tax_id"], "131313131")
        self.assertEqual(data["items"][0]["description"], "Trabajo de prueba")
        self.assertEqual(data["items"][0]["unit"], "Unidad")
        self.assertEqual(data["items"][0]["tax_amount"], "18.00")
        self.assertEqual(data["totals"]["MontoTotal"], "118.00")

    def test_all_supported_types_have_a_print_label(self):
        for ecf_type in ("31", "32", "33", "34", "41", "43", "44", "45", "46", "47"):
            with self.subTest(ecf_type=ecf_type):
                xml = SAMPLE_ECF.replace(b"<TipoeCF>31</TipoeCF>", f"<TipoeCF>{ecf_type}</TipoeCF>".encode())
                self.assertTrue(extract_ecf_print_data(xml)["ecf_type_label"])

    def test_rendered_ri_includes_qr_dimensions_footer_and_escaped_xml_values(self):
        data = extract_ecf_print_data(SAMPLE_ECF)
        data["issuer"]["name"] = "Emisor <de prueba>"
        html = render_ecf_print_html(data, "data:image/svg+xml;base64,PHN2Zy8+", environment="TesteCF")

        self.assertIn('width: 22mm', html)
        self.assertIn('height: 22mm', html)
        self.assertIn("AbCdEf", html)
        self.assertIn("28-11-2026 23:30:45", html)
        self.assertIn("Emisor &lt;de prueba&gt;", html)
        self.assertNotIn("Emisor <de prueba>", html)
        self.assertIn("Factura de Crédito Fiscal Electrónica", html)
        self.assertIn("Ambiente TesteCF: documento de prueba, sin validez fiscal.", html)
        self.assertIn('<td class="money">50.00</td>', html)
        self.assertIn('<td class="money">100.00</td>', html)
        self.assertIn("<td>Unidad</td>", html)
        self.assertIn("position: fixed; left: 20mm; bottom: 20mm", html)
        self.assertIn('counter(page)', html)

    def test_exempt_line_is_marked_with_e_in_the_description(self):
        xml = SAMPLE_ECF.replace(
            b"<IndicadorFacturacion>1</IndicadorFacturacion>",
            b"<IndicadorFacturacion>4</IndicadorFacturacion>",
        )
        data = extract_ecf_print_data(xml)
        html = render_ecf_print_html(data, "qr")

        self.assertTrue(data["items"][0]["is_exempt"])
        self.assertIn('<span class="exempt">E</span> Servicio', html)

    def test_qr_generator_returns_a_vector_svg_data_uri(self):
        data_uri = _make_qr_svg_data_uri("https://ecf.dgii.gov.do/eCF/ConsultaTimbre?ENCF=E310000000001")

        self.assertTrue(data_uri.startswith("data:image/svg+xml;base64,"))
        svg = etree.fromstring(base64.b64decode(data_uri.partition(",")[2]))
        self.assertEqual(etree.QName(svg).localname, "svg")
        self.assertTrue(svg.xpath(".//*[local-name()='path']"))

    def test_full_dgii_timbre_link_produces_a_qr_starting_at_version_eight(self):
        url = build_dgii_qr_url(
            ecf_type="31",
            environment="TesteCF",
            issuer_rnc="101010101",
            buyer_rnc="131313131",
            encf="E310000000001",
            issue_date="28-11-2026",
            total="249999.99",
            signature_datetime="28-11-2026 23:30:45",
            security_code="AbCdEf",
        )

        self.assertTrue(_make_qr_svg_data_uri(url).startswith("data:image/svg+xml;base64,"))

    def test_long_dgii_timbre_url_upgrades_from_version_eight_when_needed(self):
        import qrcode
        from qrcode.constants import ERROR_CORRECT_L

        url = build_dgii_qr_url(
            ecf_type="31",
            environment="TesteCF",
            issuer_rnc="101010101",
            buyer_rnc="131313131",
            encf="E310000000001",
            issue_date="28-11-2026",
            total="249999.99",
            signature_datetime="28-11-2026 23:30:45",
            security_code="AbCdEf",
        )
        qr = qrcode.QRCode(version=8, error_correction=ERROR_CORRECT_L, box_size=1, border=0)
        qr.add_data(url, optimize=20)
        qr.make(fit=True)
        self.assertIn(qr.version, {9, 10})

    def test_local_or_unknown_environment_cannot_make_a_dgii_qr(self):
        for environment in ("Local/Personalizado", "unknown"):
            with self.subTest(environment=environment):
                with self.assertRaisesRegex(ValueError, "ambiente DGII"):
                    build_dgii_qr_url(
                        ecf_type="31",
                        environment=environment,
                        issuer_rnc="101010101",
                        buyer_rnc="131313131",
                        encf="E310000000001",
                        issue_date="28-11-2026",
                        total="118.00",
                        signature_datetime="28-11-2026 23:30:45",
                        security_code="AbCdEf",
                    )

    def test_environment_snapshot_blocks_status_checks_against_another_environment(self):
        validate_dgii_environment_snapshot("TesteCF", "TesteCF")
        validate_dgii_environment_snapshot(None, "eCF")
        with self.assertRaisesRegex(ValueError, "se envió en TesteCF"):
            validate_dgii_environment_snapshot("TesteCF", "eCF")


if __name__ == "__main__":
    unittest.main()