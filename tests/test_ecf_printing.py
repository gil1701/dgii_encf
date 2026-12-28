import base64
import shutil
import struct
import subprocess
import unittest
from datetime import date
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock, patch

from lxml import etree

from dgii_encf.dgii_encf.doctype.ecf_document.printing import (
    QR_BASE_VERSION,
    QR_PNG_BOX_SIZE,
    QR_PRINT_SIZE_MM,
    QR_QUIET_ZONE_MM,
    _make_qr_png_data_uri,
    _received_print_environment,
    _render_totals,
    build_dgii_qr_url,
    ecf_print_html,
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
    def _assert_native_note_printing(self, source_doctype, ecf_type, invoice):
        from dgii_encf.dgii_encf.doctype.ecf_document import printing

        frappe = ModuleType("frappe")
        frappe._ = lambda message: message
        frappe.ValidationError = ValueError
        frappe.get_doc = Mock(return_value=invoice)
        frappe.throw = Mock(side_effect=lambda message, error_type=None: (_ for _ in ()).throw(
            (error_type or ValueError)(message)
        ))

        with patch.dict("sys.modules", {"frappe": frappe}), patch.object(
            printing, "_render_invoice_ecf", return_value=f"e-CF {ecf_type} RI"
        ) as render:
            result = printing.ecf_note_print_html(source_doctype, invoice.name, ecf_type)

        self.assertEqual(result, f"e-CF {ecf_type} RI")
        invoice.check_permission.assert_called_once_with("read")
        render.assert_called_once_with(source_doctype, invoice.name, ecf_type)

    def test_native_sales_credit_note_printing_uses_ecf34(self):
        invoice = SimpleNamespace(
            name="SINV-CN-1",
            docstatus=1,
            is_return=1,
            is_debit_note=0,
            check_permission=Mock(),
        )
        self._assert_native_note_printing("Sales Invoice", "34", invoice)

    def test_native_sales_debit_note_printing_uses_ecf33(self):
        invoice = SimpleNamespace(
            name="SINV-DN-1",
            docstatus=1,
            is_return=0,
            is_debit_note=1,
            check_permission=Mock(),
        )
        self._assert_native_note_printing("Sales Invoice", "33", invoice)

    def test_native_purchase_credit_note_printing_uses_ecf34(self):
        invoice = SimpleNamespace(
            name="PINV-CN-1",
            docstatus=1,
            is_return=1,
            check_permission=Mock(),
        )
        self._assert_native_note_printing("Purchase Invoice", "34", invoice)

    def test_native_purchase_debit_note_printing_uses_received_ecf33(self):
        invoice = SimpleNamespace(
            name="PINV-DN-1",
            docstatus=1,
            is_return=0,
            dgii_received_document="ECF-RECEIVED-33",
            check_permission=Mock(),
        )
        self._assert_native_note_printing("Purchase Invoice", "33", invoice)

    def test_native_note_printing_rejects_mismatched_erpnext_note_kind(self):
        from dgii_encf.dgii_encf.doctype.ecf_document import printing

        invoice = SimpleNamespace(
            name="SINV-1",
            docstatus=1,
            is_return=0,
            is_debit_note=0,
            check_permission=Mock(),
        )
        frappe = ModuleType("frappe")
        frappe._ = lambda message: message
        frappe.ValidationError = ValueError
        frappe.get_doc = Mock(return_value=invoice)
        frappe.throw = Mock(side_effect=lambda message, error_type=None: (_ for _ in ()).throw(
            (error_type or ValueError)(message)
        ))

        with patch.dict("sys.modules", {"frappe": frappe}), patch.object(
            printing, "ecf_invoice_print_html"
        ) as render:
            with self.assertRaisesRegex(ValueError, "no corresponde a una nota de crédito"):
                printing.ecf_note_print_html("Sales Invoice", invoice.name, "34")

        render.assert_not_called()

    def test_native_invoice_printing_rejects_note_format_with_mismatched_ecf_type(self):
        from dgii_encf.dgii_encf.doctype.ecf_document import printing

        invoice = SimpleNamespace(
            name="SINV-1",
            docstatus=1,
            dgii_encf="E340000000001",
            check_permission=Mock(),
        )
        frappe = ModuleType("frappe")
        frappe._ = lambda message: message
        frappe.ValidationError = ValueError
        frappe.get_doc = Mock(return_value=invoice)
        frappe.db = SimpleNamespace(
            get_value=Mock(return_value=SimpleNamespace(name="ECF-34-1", ecf_type="34"))
        )
        frappe.throw = Mock(side_effect=lambda message, error_type=None: (_ for _ in ()).throw(
            (error_type or ValueError)(message)
        ))

        with patch.dict("sys.modules", {"frappe": frappe}), patch.object(
            printing, "ecf_print_html"
        ) as render:
            with self.assertRaisesRegex(ValueError, "tipo de e-CF no coincide"):
                printing.ecf_invoice_print_html("Sales Invoice", invoice.name, expected_ecf_type="33")

        render.assert_not_called()

    def test_native_invoice_printing_resolves_linked_outgoing_ecf(self):
        from dgii_encf.dgii_encf.doctype.ecf_document import printing

        invoice = SimpleNamespace(
            name="SINV-1",
            docstatus=1,
            dgii_encf="E310000000001",
            check_permission=Mock(),
        )
        frappe = ModuleType("frappe")
        frappe._ = lambda message: message
        frappe.ValidationError = ValueError
        frappe.get_doc = Mock(return_value=invoice)
        frappe.db = SimpleNamespace(
            get_value=Mock(return_value=SimpleNamespace(name="ECF-31-1", ecf_type="31"))
        )
        frappe.session = SimpleNamespace(user="invoice-reader@example.com")
        frappe.set_user = Mock()
        frappe.throw = Mock(side_effect=lambda message, error_type=None: (_ for _ in ()).throw(
            (error_type or ValueError)(message)
        ))

        with patch.dict("sys.modules", {"frappe": frappe}), patch.object(
            printing, "ecf_print_html", return_value="Signed XML RI"
        ) as render:
            self.assertEqual(
                printing.ecf_invoice_print_html("Sales Invoice", "SINV-1"),
                "Signed XML RI",
            )

        invoice.check_permission.assert_called_once_with("read")
        frappe.db.get_value.assert_called_once_with(
            "ECF Document",
            {"sales_invoice": "SINV-1", "encf": "E310000000001"},
            ["name", "ecf_type"],
            as_dict=True,
        )
        render.assert_called_once_with("ECF-31-1")
        self.assertEqual(frappe.session.user, "invoice-reader@example.com")
        frappe.set_user.assert_not_called()

    def test_native_purchase_invoice_printing_resolves_own_generated_ecf(self):
        from dgii_encf.dgii_encf.doctype.ecf_document import printing

        invoice = SimpleNamespace(
            name="PINV-1",
            docstatus=1,
            dgii_generated_encf="E410000000001",
            dgii_received_document=None,
            check_permission=Mock(),
        )
        frappe = ModuleType("frappe")
        frappe._ = lambda message: message
        frappe.ValidationError = ValueError
        frappe.get_doc = Mock(return_value=invoice)
        frappe.db = SimpleNamespace(
            get_value=Mock(return_value=SimpleNamespace(name="ECF-41-1", ecf_type="41"))
        )
        frappe.session = SimpleNamespace(user="invoice-reader@example.com")
        frappe.set_user = Mock()
        frappe.throw = Mock(side_effect=lambda message, error_type=None: (_ for _ in ()).throw(
            (error_type or ValueError)(message)
        ))

        with patch.dict("sys.modules", {"frappe": frappe}), patch.object(
            printing, "ecf_print_html", return_value="Signed purchase RI"
        ) as render:
            self.assertEqual(
                printing.ecf_invoice_print_html("Purchase Invoice", "PINV-1"),
                "Signed purchase RI",
            )

        frappe.db.get_value.assert_called_once_with(
            "ECF Document",
            {"purchase_invoice": "PINV-1", "encf": "E410000000001"},
            ["name", "ecf_type"],
            as_dict=True,
        )
        render.assert_called_once_with("ECF-41-1")
        self.assertEqual(frappe.session.user, "invoice-reader@example.com")
        frappe.set_user.assert_not_called()
        invoice.check_permission.assert_called_once_with("read")

    def test_native_purchase_invoice_printing_resolves_linked_received_ecf(self):
        from dgii_encf.dgii_encf.doctype.ecf_document import printing

        invoice = SimpleNamespace(
            name="PINV-1",
            docstatus=1,
            dgii_generated_encf=None,
            dgii_received_document="ECF-RECEIVED-1",
            check_permission=Mock(),
        )
        received = SimpleNamespace(
            name="ECF-RECEIVED-1",
            ecf_type="34",
            document_kind="e-CF recibido",
            purchase_invoice="PINV-1",
            check_permission=Mock(),
        )
        frappe = ModuleType("frappe")
        frappe._ = lambda message: message
        frappe.ValidationError = ValueError
        frappe.get_doc = Mock(side_effect=[invoice, received])
        frappe.db = SimpleNamespace(get_value=Mock())
        frappe.session = SimpleNamespace(user="invoice-reader@example.com")
        frappe.set_user = Mock()
        frappe.throw = Mock(side_effect=lambda message, error_type=None: (_ for _ in ()).throw(
            (error_type or ValueError)(message)
        ))

        with patch.dict("sys.modules", {"frappe": frappe}), patch.object(
            printing, "ecf_received_print_html", return_value="Received XML RI"
        ) as render:
            self.assertEqual(
                printing.ecf_invoice_print_html("Purchase Invoice", "PINV-1", expected_ecf_type="34"),
                "Received XML RI",
            )

        render.assert_called_once_with("ECF-RECEIVED-1")
        self.assertEqual(frappe.session.user, "invoice-reader@example.com")
        frappe.set_user.assert_not_called()
        invoice.check_permission.assert_called_once_with("read")
        received.check_permission.assert_called_once_with("read")

    def test_native_purchase_invoice_printing_resolves_linked_received_debit_ecf33(self):
        from dgii_encf.dgii_encf.doctype.ecf_document import printing

        invoice = SimpleNamespace(
            name="PINV-DN-1",
            docstatus=1,
            dgii_generated_encf=None,
            dgii_received_document="ECF-RECEIVED-33",
            check_permission=Mock(),
        )
        received = SimpleNamespace(
            name="ECF-RECEIVED-33",
            ecf_type="33",
            document_kind="e-CF recibido",
            purchase_invoice="PINV-DN-1",
            check_permission=Mock(),
        )
        frappe = ModuleType("frappe")
        frappe._ = lambda message: message
        frappe.ValidationError = ValueError
        frappe.get_doc = Mock(side_effect=[invoice, received])
        frappe.throw = Mock(side_effect=lambda message, error_type=None: (_ for _ in ()).throw(
            (error_type or ValueError)(message)
        ))

        with patch.dict("sys.modules", {"frappe": frappe}), patch.object(
            printing, "ecf_received_print_html", return_value="Received debit RI"
        ) as render:
            self.assertEqual(
                printing.ecf_invoice_print_html("Purchase Invoice", invoice.name, expected_ecf_type="33"),
                "Received debit RI",
            )

        render.assert_called_once_with("ECF-RECEIVED-33")
        invoice.check_permission.assert_called_once_with("read")
        received.check_permission.assert_called_once_with("read")

    def test_native_invoice_printing_rejects_unsubmitted_and_unsupported_sources(self):
        from dgii_encf.dgii_encf.doctype.ecf_document import printing

        invoice = SimpleNamespace(name="SINV-1", docstatus=0, check_permission=Mock())
        frappe = ModuleType("frappe")
        frappe._ = lambda message: message
        frappe.ValidationError = ValueError
        frappe.get_doc = Mock(return_value=invoice)
        frappe.throw = Mock(side_effect=lambda message, error_type=None: (_ for _ in ()).throw(
            (error_type or ValueError)(message)
        ))

        with patch.dict("sys.modules", {"frappe": frappe}):
            with self.assertRaisesRegex(ValueError, "factura de venta o compra"):
                printing.ecf_invoice_print_html("ECF Document", "ECF-1")
            with self.assertRaisesRegex(ValueError, "factura enviada"):
                printing.ecf_invoice_print_html("Sales Invoice", "SINV-1")

        invoice.check_permission.assert_called_once_with("read")

    def test_native_purchase_invoice_printing_rejects_received_ecf_linked_elsewhere(self):
        from dgii_encf.dgii_encf.doctype.ecf_document import printing

        invoice = SimpleNamespace(
            name="PINV-1",
            docstatus=1,
            dgii_generated_encf=None,
            dgii_received_document="ECF-RECEIVED-1",
            check_permission=Mock(),
        )
        received = SimpleNamespace(
            name="ECF-RECEIVED-1",
            document_kind="e-CF recibido",
            purchase_invoice="PINV-OTHER",
            check_permission=Mock(),
        )
        frappe = ModuleType("frappe")
        frappe._ = lambda message: message
        frappe.ValidationError = ValueError
        frappe.get_doc = Mock(side_effect=[invoice, received])
        frappe.throw = Mock(side_effect=lambda message, error_type=None: (_ for _ in ()).throw(
            (error_type or ValueError)(message)
        ))

        with patch.dict("sys.modules", {"frappe": frappe}), patch.object(
            printing, "ecf_received_print_html"
        ) as render:
            with self.assertRaisesRegex(ValueError, "no está vinculado a esta factura"):
                printing.ecf_invoice_print_html("Purchase Invoice", "PINV-1")

        received.check_permission.assert_called_once_with("read")
        render.assert_not_called()

    def test_accepted_sales_invoice_ri_does_not_require_recipient_directory_lookup(self):
        document = SimpleNamespace(
            anecf_status="No solicitada",
            buyer_foreign_id=0,
            buyer_rnc="131313131",
            company="Company-1",
            contingency_replacement=0,
            currency="DOP",
            deferred_submission=0,
            deferred_submission_deadline_hours=24,
            dgii_environment="TesteCF",
            dgii_status="Aceptado",
            ecf_type="31",
            ecf_type_description="Factura de Crédito Fiscal Electrónica (instantánea)",
            encf="E310000000001",
            issue_date="2026-11-28",
            recipient_directory_status="No consultado",
            sales_invoice="SINV-1",
            signed_xml="/private/files/signed.xml",
            check_permission=Mock(),
        )
        signed_file = SimpleNamespace(is_private=True, get_content=Mock(return_value=SAMPLE_ECF))
        frappe = ModuleType("frappe")
        frappe._ = lambda message: message
        frappe.ValidationError = ValueError
        frappe.get_doc = Mock(side_effect=[document, signed_file])
        frappe.throw = Mock(side_effect=lambda message, error_type=None: (_ for _ in ()).throw(
            (error_type or ValueError)(message)
        ))
        frappe.db = SimpleNamespace(get_value=Mock(side_effect=["FILE-1", "101010101"]))
        frappe_utils = ModuleType("frappe.utils")
        frappe_utils.getdate = lambda value: date(2026, 11, 28)

        schema_validation = ModuleType("dgii_encf.dgii_encf.doctype.ecf_document.schema_validation")
        schema_validation.validate_ecf_xml = Mock()
        signing = ModuleType("dgii_encf.dgii_encf.doctype.ecf_document.signing")
        signing.verify_xml_signature = Mock()
        ecf_document_controller = ModuleType("dgii_encf.dgii_encf.doctype.ecf_document.ecf_document")
        ecf_document_controller._expected_ecf_total = Mock(return_value="118.00")

        data = {
            "ecf_type": "31",
            "deferred_submission": False,
            "issuer": {"tax_id": "101010101"},
            "buyer": {"tax_id": "131313131"},
            "encf": "E310000000001",
            "issue_date": "28-11-2026",
            "totals": {"MontoTotal": "118.00"},
            "signature_datetime": "28-11-2026 23:30:45",
            "security_code": "AbCdEf",
        }
        replacements = {
            "frappe": frappe,
            "frappe.utils": frappe_utils,
            "dgii_encf.dgii_encf.doctype.ecf_document.schema_validation": schema_validation,
            "dgii_encf.dgii_encf.doctype.ecf_document.signing": signing,
            "dgii_encf.dgii_encf.doctype.ecf_document.ecf_document": ecf_document_controller,
        }
        render = Mock(return_value="RI")
        with patch.dict("sys.modules", replacements), patch(
            "dgii_encf.dgii_encf.doctype.ecf_document.printing.extract_ecf_print_data", return_value=data
        ), patch(
            "dgii_encf.dgii_encf.doctype.ecf_document.printing.build_dgii_qr_url", return_value="https://dgii.test/qr"
        ), patch(
            "dgii_encf.dgii_encf.doctype.ecf_document.printing._make_qr_png_data_uri", return_value="qr"
        ), patch(
            "dgii_encf.dgii_encf.doctype.ecf_document.printing.render_ecf_print_html", render
        ):
            self.assertEqual(ecf_print_html("ECF-1"), "RI")

        self.assertEqual(
            render.call_args.args[0]["ecf_type_label"],
            document.ecf_type_description,
        )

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

    def test_rendered_ri_declares_utf8_encoding(self):
        html = render_ecf_print_html(extract_ecf_print_data(SAMPLE_ECF), "qr")

        self.assertTrue(html.startswith('<meta charset="utf-8">'))

    def test_rendered_ri_does_not_add_margins_to_frappe_print_wrapper(self):
        html = render_ecf_print_html(extract_ecf_print_data(SAMPLE_ECF), "qr")

        self.assertIn(".print-format { margin: 0 !important; padding: 0 !important; }", html)

    def test_credit_note_ri_renders_reference_to_consumer_ecf(self):
        xml = SAMPLE_ECF.replace(b"<TipoeCF>31</TipoeCF>", b"<TipoeCF>34</TipoeCF>").replace(
            b"<eNCF>E310000000001</eNCF>", b"<eNCF>E340000000001</eNCF>"
        ).replace(
            b"<FechaHoraFirma>",
            b"<InformacionReferencia>"
            b"<NCFModificado>E320000000051</NCFModificado>"
            b"<FechaNCFModificado>16-12-2026</FechaNCFModificado>"
            b"<CodigoModificacion>1</CodigoModificacion>"
            b"<RazonModificacion>Devolucion de prueba</RazonModificacion>"
            b"</InformacionReferencia><FechaHoraFirma>",
        )

        data = extract_ecf_print_data(xml)
        html = render_ecf_print_html(data, "qr")

        self.assertEqual(data["reference_rows"], [
            {"label": "NCF/e-NCF modificado", "value": "E320000000051"},
            {"label": "Fecha del comprobante modificado", "value": "16-12-2026"},
            {"label": "Código de modificación", "value": "Anula el NCF modificado"},
            {"label": "Razón de modificación", "value": "Devolucion de prueba"},
        ])
        self.assertIn("E320000000051", html)
        self.assertIn("16-12-2026", html)
        self.assertIn("Código de modificación", html)
        self.assertIn("Anula el NCF modificado", html)
        self.assertIn("Devolucion de prueba", html)

    def test_debit_note_ri_renders_reference_and_escapes_signed_xml_text(self):
        xml = SAMPLE_ECF.replace(b"<TipoeCF>31</TipoeCF>", b"<TipoeCF>33</TipoeCF>").replace(
            b"<eNCF>E310000000001</eNCF>", b"<eNCF>E330000000001</eNCF>"
        ).replace(
            b"<FechaHoraFirma>",
            b"<InformacionReferencia>"
            b"<NCFModificado>E320000000051</NCFModificado>"
            b"<FechaNCFModificado>16-12-2026</FechaNCFModificado>"
            b"<CodigoModificacion>3</CodigoModificacion>"
            b"<RazonModificacion>Correccion &lt;especial&gt; &amp; legal</RazonModificacion>"
            b"</InformacionReferencia><FechaHoraFirma>",
        )

        data = extract_ecf_print_data(xml)
        html = render_ecf_print_html(data, "qr")

        self.assertEqual(data["ecf_type"], "33")
        self.assertIn("E320000000051", html)
        self.assertIn("16-12-2026", html)
        self.assertIn("Código de modificación", html)
        self.assertIn("Correccion &lt;especial&gt; &amp; legal", html)
        self.assertNotIn("Correccion <especial> & legal", html)

    def test_modification_codes_render_their_schema_descriptions(self):
        expected_descriptions = {
            "1": "Anula el NCF modificado",
            "2": "Corrige Texto del Comprobante Fiscal modificado",
            "3": "Corrige montos del NCF modificado",
            "4": "Reemplazo NCF emitido en contingencia",
            "5": "Referencia Factura Consumo Electrónica",
        }
        for code, description in expected_descriptions.items():
            with self.subTest(code=code):
                xml = SAMPLE_ECF.replace(
                    b"<FechaHoraFirma>",
                    f"<InformacionReferencia><CodigoModificacion>{code}</CodigoModificacion>"
                    "</InformacionReferencia><FechaHoraFirma>".encode(),
                )

                data = extract_ecf_print_data(xml)
                html = render_ecf_print_html(data, "qr")

                self.assertEqual(data["reference_rows"][0]["value"], description)
                self.assertIn(description, html)

    def test_invoice_without_reference_does_not_render_empty_reference_section(self):
        data = extract_ecf_print_data(SAMPLE_ECF)
        html = render_ecf_print_html(data, "qr")

        self.assertEqual(data["reference_rows"], [])
        self.assertIn("E310000000001", html)
        self.assertNotIn("Referencia del comprobante", html)

    def test_deferred_ri_shows_the_required_consultation_window(self):
        xml = SAMPLE_ECF.replace(
            b"<FechaVencimientoSecuencia>31-12-2028</FechaVencimientoSecuencia>",
            b"<FechaVencimientoSecuencia>31-12-2028</FechaVencimientoSecuencia>"
            b"<IndicadorEnvioDiferido>1</IndicadorEnvioDiferido>",
        )

        data = extract_ecf_print_data(xml)
        html = render_ecf_print_html(
            data,
            "qr",
            environment="eCF",
            dgii_status="Fallo de red",
            contingency=True,
        )

        self.assertTrue(data["deferred_submission"])
        self.assertIn("e-CF emitido en modalidad Envío Diferido", html)
        self.assertIn("consultarse a partir de las 24 horas mediante el código QR", html)
        self.assertNotIn("DOCUMENTO NO VÁLIDO PARA FINES FISCALES", html)
        self.assertNotIn("modalidad de Contingencia", html)

    def test_deferred_ri_uses_the_authorized_airline_consultation_window(self):
        data = extract_ecf_print_data(
            SAMPLE_ECF.replace(
                b"<FechaVencimientoSecuencia>31-12-2028</FechaVencimientoSecuencia>",
                b"<FechaVencimientoSecuencia>31-12-2028</FechaVencimientoSecuencia>"
                b"<IndicadorEnvioDiferido>1</IndicadorEnvioDiferido>",
            )
        )
        data["deferred_submission_deadline_hours"] = 96

        html = render_ecf_print_html(data, "qr", environment="eCF", dgii_status="En proceso")

        self.assertIn("consultarse a partir de las 96 horas mediante el código QR", html)

    def test_received_ecf_print_requires_a_dgii_accepted_status_and_official_environment(self):
        document = SimpleNamespace(
            document_kind="e-CF recibido",
            acknowledgement_status="Recibido",
            dgii_ecf_status_checked_at="2026-11-28 23:30:45",
            dgii_ecf_status="Aceptado",
            dgii_ecf_status_environment="TesteCF",
        )

        self.assertEqual(_received_print_environment(document), "TesteCF")
        document.dgii_ecf_status = "En proceso"
        with self.assertRaisesRegex(ValueError, "Consulta el estado en DGII"):
            _received_print_environment(document)

        document.dgii_ecf_status = "Aceptado"
        document.dgii_ecf_status_environment = "Local/Personalizado"
        with self.assertRaisesRegex(ValueError, "ambiente DGII oficial"):
            _received_print_environment(document)

    def test_all_supported_types_have_a_print_label(self):
        for ecf_type in ("31", "32", "33", "34", "41", "43", "44", "45", "46", "47"):
            with self.subTest(ecf_type=ecf_type):
                xml = SAMPLE_ECF.replace(b"<TipoeCF>31</TipoeCF>", f"<TipoeCF>{ecf_type}</TipoeCF>".encode())
                self.assertTrue(extract_ecf_print_data(xml)["ecf_type_label"])

    def test_rendered_ri_includes_qr_dimensions_footer_and_escaped_xml_values(self):
        data = extract_ecf_print_data(SAMPLE_ECF)
        data["issuer"]["name"] = "Emisor <de prueba>"
        html = render_ecf_print_html(data, "data:image/png;base64,UE5H", environment="TesteCF")

        self.assertIn('width: 22mm', html)
        self.assertIn('height: 22mm', html)
        self.assertIn("@page { size: Letter; margin: 10mm 20mm 17mm; }", html)
        self.assertIn(
            ".qr-block { position: relative; top: 2mm; width: auto; margin: 0 0 0 -3mm; padding: 3mm; }",
            html,
        )
        self.assertIn("AbCdEf", html)
        self.assertIn("28-11-2026 23:30:45", html)
        self.assertIn("Emisor &lt;de prueba&gt;", html)
        self.assertNotIn("Emisor <de prueba>", html)
        self.assertIn("Factura de Crédito Fiscal Electrónica", html)
        self.assertIn("Subtotal gravado", html)
        self.assertIn("Total ITBIS", html)
        self.assertIn("Servicio", html)
        self.assertNotIn("Trabajo de prueba", html)
        self.assertIn('<img class="qr" src="data:image/png;base64,UE5H"', html)
        self.assertIn("Ambiente TesteCF: documento de prueba, sin validez fiscal.", html)
        self.assertIn('<td class="money">50.00</td>', html)
        self.assertIn('<td class="money">100.00</td>', html)
        self.assertIn('<div class="muted unit">Unidad</div>', html)
        self.assertIn("counter(page)", html)

    def test_ri_renders_signed_additional_information_and_global_adjustments_safely(self):
        xml = SAMPLE_ECF.replace(
            b"</Encabezado>",
            b"<InformacionesAdicionales><NumeroOrdenCompra>OC &lt;123&gt;</NumeroOrdenCompra>"
            b"</InformacionesAdicionales></Encabezado>",
        ).replace(
            b"<FechaHoraFirma>",
            b"<DescuentosORecargos>"
            b"<DescuentoORecargo><NumeroLinea>1</NumeroLinea><TipoAjuste>D</TipoAjuste>"
            b"<DescripcionDescuentooRecargo>Descuento &lt;especial&gt;</DescripcionDescuentooRecargo>"
            b"<TipoValor>%</TipoValor><ValorDescuentooRecargo>10.00</ValorDescuentooRecargo>"
            b"<MontoDescuentooRecargo>15.00</MontoDescuentooRecargo></DescuentoORecargo>"
            b"<DescuentoORecargo><NumeroLinea>2</NumeroLinea><TipoAjuste>R</TipoAjuste>"
            b"<DescripcionDescuentooRecargo>Flete</DescripcionDescuentooRecargo>"
            b"<TipoValor>$</TipoValor><MontoDescuentooRecargo>5.00</MontoDescuentooRecargo>"
            b"</DescuentoORecargo></DescuentosORecargos><FechaHoraFirma>",
        )

        html = render_ecf_print_html(extract_ecf_print_data(xml), "qr")

        self.assertIn("Información adicional", html)
        self.assertIn("Orden de compra", html)
        self.assertIn("OC &lt;123&gt;", html)
        self.assertIn("Descuento &lt;especial&gt;", html)
        self.assertIn("10.00%", html)
        self.assertIn("RD$ 15.00", html)
        self.assertIn("Recargo", html)
        self.assertIn("RD$ 5.00", html)
        self.assertNotIn("Descuento <especial>", html)

    def test_ri_respects_signed_pagination_ranges_and_page_subtotals(self):
        extra_items = (
            b"<Item><NumeroLinea>2</NumeroLinea><IndicadorFacturacion>1</IndicadorFacturacion>"
            b"<NombreItem>Segundo</NombreItem><CantidadItem>1</CantidadItem><UnidadMedida>43</UnidadMedida>"
            b"<PrecioUnitarioItem>20.00</PrecioUnitarioItem><MontoItem>20.00</MontoItem></Item>"
            b"<Item><NumeroLinea>3</NumeroLinea><IndicadorFacturacion>4</IndicadorFacturacion>"
            b"<NombreItem>Tercero</NombreItem><CantidadItem>1</CantidadItem><UnidadMedida>43</UnidadMedida>"
            b"<PrecioUnitarioItem>30.00</PrecioUnitarioItem><MontoItem>30.00</MontoItem></Item>"
        )
        xml = SAMPLE_ECF.replace(b"</DetallesItems>", extra_items + b"</DetallesItems>").replace(
            b"<FechaHoraFirma>",
            b"<Paginacion>"
            b"<Pagina><PaginaNo>1</PaginaNo><NoLineaDesde>1</NoLineaDesde><NoLineaHasta>2</NoLineaHasta>"
            b"<SubtotalMontoGravadoPagina>120.00</SubtotalMontoGravadoPagina>"
            b"<MontoSubtotalPagina>141.60</MontoSubtotalPagina></Pagina>"
            b"<Pagina><PaginaNo>2</PaginaNo><NoLineaDesde>3</NoLineaDesde><NoLineaHasta>3</NoLineaHasta>"
            b"<SubtotalExentoPagina>30.00</SubtotalExentoPagina>"
            b"<MontoSubtotalPagina>30.00</MontoSubtotalPagina></Pagina></Paginacion><FechaHoraFirma>",
        )

        html = render_ecf_print_html(extract_ecf_print_data(xml), "qr")
        root = etree.HTML(html)
        pages = root.xpath("//table[contains(concat(' ', normalize-space(@class), ' '), ' ri-page ')]")

        self.assertEqual(len(pages), 2)
        qr_blocks = root.xpath("//div[@class='qr-block']")
        self.assertEqual(len(qr_blocks), 2)
        self.assertIn("Página 1 de 2", " ".join(pages[0].itertext()))
        self.assertIn("Líneas 1–2", " ".join(pages[0].itertext()))
        self.assertIn("Subtotal gravado página", " ".join(pages[0].itertext()))
        self.assertIn("RD$ 120.00", " ".join(pages[0].itertext()))
        self.assertIn("Segundo", " ".join(pages[0].itertext()))
        self.assertNotIn("Página 2 de 2", " ".join(pages[1].itertext()))
        self.assertNotIn("Líneas 3–3", " ".join(pages[1].itertext()))
        self.assertIn("Tercero", " ".join(pages[1].itertext()))
        self.assertIn("Monto total", " ".join(pages[1].itertext()))
        self.assertNotIn("Subtotal gravado página", " ".join(pages[1].itertext()))

    def test_invalid_signed_pagination_is_rejected_instead_of_omitting_items(self):
        xml = SAMPLE_ECF.replace(
            b"<FechaHoraFirma>",
            b"<Paginacion><Pagina><PaginaNo>1</PaginaNo><NoLineaDesde>2</NoLineaDesde>"
            b"<NoLineaHasta>2</NoLineaHasta></Pagina></Paginacion><FechaHoraFirma>",
        )

        with self.assertRaisesRegex(ValueError, "(?i)paginación"):
            extract_ecf_print_data(xml)

    def test_html_item_description_is_normalized_and_not_repeated_with_item_name(self):
        xml = SAMPLE_ECF.replace(
            b"<NombreItem>Servicio</NombreItem>",
            b"<NombreItem>ACEITE REPSOL 20W50</NombreItem>",
        ).replace(
            b"<DescripcionItem>Trabajo de prueba</DescripcionItem>",
            b"<DescripcionItem>&lt;div&gt;&lt;p&gt;ACEITE REPSOL 20W50&lt;/p&gt;&lt;/div&gt;</DescripcionItem>",
        )

        data = extract_ecf_print_data(xml)
        html = render_ecf_print_html(data, "qr")

        self.assertEqual(data["items"][0]["description"], "ACEITE REPSOL 20W50")
        self.assertEqual(html.count("ACEITE REPSOL 20W50"), 1)
        self.assertNotIn("&lt;div&gt;", html)

    def test_header_orders_sequence_expiry_after_encf_and_issue_date_below(self):
        data = extract_ecf_print_data(SAMPLE_ECF)
        html = render_ecf_print_html(data, "qr")

        encf_position = html.index("E310000000001")
        expiry_position = html.index("Vencimiento de secuencia")
        issue_date_position = html.index("Fecha de emisión")
        self.assertLess(encf_position, expiry_position)
        self.assertLess(expiry_position, issue_date_position)

    def test_income_type_is_not_repeated_in_additional_information(self):
        xml = SAMPLE_ECF.replace(
            b"<TipoPago>1</TipoPago>",
            b"<TipoIngresos>01</TipoIngresos><TipoPago>1</TipoPago>",
        ).replace(
            b"<MontoGravadoTotal>",
            b"<ITBIS1>18.00</ITBIS1><MontoGravadoTotal>",
        )
        data = extract_ecf_print_data(xml)
        html = render_ecf_print_html(data, "qr")

        self.assertNotIn("Tipo de ingresos", html)
        self.assertNotIn(">01</td>", html)
        self.assertNotIn("ITBIS1", html)

    def test_print_hides_type_payment_forms_and_keeps_total_underline_and_test_notice(self):
        data = extract_ecf_print_data(SAMPLE_ECF)
        data["payment_rows"] = [{"label": "Venta a crédito", "value": "118.00"}]
        html = render_ecf_print_html(data, "qr", environment="TesteCF")

        self.assertNotIn("<strong>Tipo e-CF:</strong>", html)
        self.assertNotIn("Forma(s) de pago", html)
        self.assertNotIn("Venta a crédito", html)
        self.assertIn("Monto total", html)
        self.assertIn(".totals .grand-total td { font-weight: bold; font-size: 11pt; }", html)
        root = etree.HTML(html)
        qr_block = root.xpath("//div[@class='qr-block']")
        self.assertEqual(len(qr_block), 1)
        self.assertTrue(qr_block[0].xpath(".//img[@class='qr']"))
        self.assertIn("@page { size: Letter; margin: 10mm 20mm 17mm; }", html)
        totals_rows = root.xpath("//table[@class='ri-items']/tbody/tr[@class='totals-row']")
        self.assertEqual(len(totals_rows), 1)
        self.assertTrue(totals_rows[0].xpath("./td[@class='totals-cell']//table[@class='totals']"))
        self.assertFalse(totals_rows[0].xpath(".//img[@class='qr']"))
        self.assertEqual(len(root.xpath("//table[@class='ri-page-frame']")), 1)
        self.assertIn(
            ".ri-page-frame { width: 100%; height: 240mm; border-collapse: collapse; table-layout: fixed; }",
            html,
        )
        self.assertIn(
            ".qr { display: block; margin: 0; width: 22mm; height: 22mm; }",
            html,
        )
        self.assertIn("Ambiente TesteCF: documento de prueba, sin validez fiscal.", html)

    def test_ri_uses_item_name_and_places_qr_in_per_page_footer(self):
        xml = SAMPLE_ECF.replace(
            b"<NombreItem>Servicio</NombreItem>",
            b"<NombreItem>Servicio profesional</NombreItem>",
        )
        data = extract_ecf_print_data(xml)
        html = render_ecf_print_html(data, "qr")
        root = etree.HTML(html)

        item_rows = root.xpath("//table[@class='ri-items']/tbody/tr[@class='item-row']")
        column_headers = root.xpath("//table[@class='ri-items']//tr[@class='columns']/th")
        totals_rows = root.xpath("//table[@class='ri-items']/tbody/tr[@class='totals-row']")
        qr_block = root.xpath("//div[@class='qr-block']")

        self.assertEqual(len(item_rows), 1)
        self.assertEqual(len(item_rows[0].xpath("./td")), 7)
        self.assertEqual(len(column_headers), 7)
        self.assertEqual(len(totals_rows), 1)
        self.assertEqual(len(qr_block), 1)
        self.assertTrue(qr_block[0].xpath(".//img[@class='qr']"))
        self.assertIn("Servicio profesional", " ".join(item_rows[0].itertext()))
        self.assertNotIn("Trabajo de prueba", " ".join(item_rows[0].itertext()))
        self.assertTrue(totals_rows[0].xpath(".//td[@class='totals-cell']//table[@class='totals']"))
        self.assertIn(".ri-items .totals-cell { width: 57.143%; padding-left: 2px !important; }", html)
        self.assertIn(".ri-items .totals-row > td { border: 0; padding: 2mm 0 0; vertical-align: top; }", html)
        self.assertIn(".totals td { border: 1px solid #999; padding: 4px 6px; }", html)
        self.assertIn(".ri-page-frame + .ri-page-frame { page-break-before: always; break-before: page; }", html)
        self.assertLess(html.index('class="item-row"'), html.index('class="totals-row"'))
        self.assertLess(html.index('class="totals-row"'), html.index('class="qr-block"'))

    def test_print_omits_test_notice_in_production_environment(self):
        data = extract_ecf_print_data(SAMPLE_ECF)
        html = render_ecf_print_html(data, "qr", environment="eCF")

        self.assertNotIn("documento de prueba, sin validez fiscal", html)

    def test_representation_reads_and_labels_both_dop_and_foreign_currency_values(self):
        xml = SAMPLE_ECF.replace(
            b"</Totales>",
            b"</Totales><OtraMoneda><TipoMoneda>USD</TipoMoneda><TipoCambio>60.0000</TipoCambio>"
            b"<MontoTotalOtraMoneda>1.97</MontoTotalOtraMoneda></OtraMoneda>",
        ).replace(
            b"<MontoItem>100.00</MontoItem>",
            b"<OtraMonedaDetalle><PrecioOtraMoneda>0.8333</PrecioOtraMoneda>"
            b"<MontoItemOtraMoneda>1.67</MontoItemOtraMoneda></OtraMonedaDetalle>"
            b"<MontoItem>100.00</MontoItem>",
        )

        data = extract_ecf_print_data(xml)
        self.assertEqual(data["currency"], "DOP")
        self.assertEqual(data["other_currency"], {"code": "USD", "exchange_rate": "60.0000", "total": "1.97"})
        self.assertEqual(data["items"][0]["foreign_unit_price"], "0.8333")
        self.assertEqual(data["items"][0]["foreign_amount"], "1.67")

        html = render_ecf_print_html(data, "qr")
        self.assertIn("Los importes principales están expresados en DOP", html)
        self.assertIn("USD 1.67", html)

    def test_contingency_representation_includes_exact_dgii_notice_only_for_production_network_failure(self):
        data = extract_ecf_print_data(SAMPLE_ECF)
        notice = (
            "e-CF emitido en modalidad de Contingencia, el cual podrá ser consultado para su validez fiscal, "
            "a partir de las setenta y dos (72) horas."
        )

        html = render_ecf_print_html(data, "qr", environment="eCF", dgii_status="Fallo de red", contingency=True)
        self.assertIn(notice, html)

        uncertain = render_ecf_print_html(data, "qr", environment="eCF", dgii_status="Envío incierto", contingency=True)
        test_environment = render_ecf_print_html(
            data, "qr", environment="TesteCF", dgii_status="Fallo de red", contingency=True
        )
        self.assertNotIn(notice, uncertain)
        self.assertNotIn(notice, test_environment)

    def test_item_table_separates_discount_and_surcharge_and_labels_dop_currency(self):
        xml = SAMPLE_ECF.replace(
            b"<PrecioUnitarioItem>50.00</PrecioUnitarioItem>",
            b"<PrecioUnitarioItem>50.00</PrecioUnitarioItem>"
            b"<DescuentoMonto>2.00</DescuentoMonto><RecargoMonto>3.00</RecargoMonto>",
        )
        data = extract_ecf_print_data(xml)
        data["currency"] = "DOP"
        html = render_ecf_print_html(data, "qr")

        self.assertEqual(data["items"][0]["discount"], "2.00")
        self.assertEqual(data["items"][0]["surcharge"], "3.00")
        self.assertIn("Precio RD$", html)
        self.assertIn("ITBIS RD$", html)
        self.assertIn("Descuento RD$", html)
        self.assertIn("Recargo RD$", html)
        self.assertIn("Valor RD$", html)
        self.assertIn(
            '<td class="money">18.00</td><td class="money">2.00</td><td class="money">3.00</td>',
            html,
        )
        self.assertNotIn("Descuento: ", html)
        self.assertIn("RD$ 118.00", html)

    def test_purchase_ecf_prints_itbis_withheld_once_in_totals_not_item_details(self):
        xml = SAMPLE_ECF.replace(b"<TipoeCF>31</TipoeCF>", b"<TipoeCF>41</TipoeCF>").replace(
            b"<eNCF>E310000000001</eNCF>", b"<eNCF>E410000000001</eNCF>"
        ).replace(
            b"<IndicadorFacturacion>1</IndicadorFacturacion>",
            b"<IndicadorFacturacion>1</IndicadorFacturacion>"
            b"<Retencion><IndicadorAgenteRetencionoPercepcion>1</IndicadorAgenteRetencionoPercepcion>"
            b"<MontoITBISRetenido>18.00</MontoITBISRetenido></Retencion>",
        ).replace(
            b"<MontoTotal>118.00</MontoTotal>",
            b"<MontoTotal>118.00</MontoTotal><ValorPagar>118.00</ValorPagar>"
            b"<TotalITBISRetenido>18.00</TotalITBISRetenido>",
        )

        data = extract_ecf_print_data(xml)
        html = render_ecf_print_html(data, "qr")

        self.assertEqual(data["items"][0]["tax_amount"], "18.00")
        self.assertEqual(data["items"][0]["itbis_withheld"], "18.00")
        self.assertIn('<td class="money">18.00', html)
        self.assertIn("Total ITBIS retenido", html)
        self.assertEqual(html.count("ITBIS retenido"), 1)

        xml_without_total = xml.replace(
            b"<TotalITBISRetenido>18.00</TotalITBISRetenido>", b""
        )
        html_without_total = render_ecf_print_html(extract_ecf_print_data(xml_without_total), "qr")
        self.assertIn("ITBIS retenido: 18.00", html_without_total)

    def test_totals_show_aggregate_subtotals_and_applicable_taxes_without_duplicate_bases(self):
        html = _render_totals(
            {
                "MontoGravadoTotal": "100.00",
                "MontoGravadoI1": "100.00",
                "MontoExento": "10.00",
                "TotalITBIS1": "18.00",
                "TotalITBIS": "18.00",
                "MontoTotal": "128.00",
            }
        )

        self.assertIn("Subtotal gravado", html)
        self.assertIn("Subtotal exento", html)
        self.assertIn("Total ITBIS", html)
        self.assertIn("Monto total", html)
        self.assertNotIn("Base gravada ITBIS 18%", html)
        self.assertNotIn("ITBIS 18%</td>", html)
        self.assertIn("RD$ 100.00", html)
        self.assertEqual(html.count("RD$ 18.00"), 1)

    def test_additional_tax_components_do_not_duplicate_the_additional_tax_total(self):
        html = _render_totals(
            {
                "MontoGravadoTotal": "100.00",
                "MontoImpuestoAdicional": "12.00",
                "MontoImpuestoSelectivoConsumoEspecifico": "8.00",
                "TotalITBIS": "18.00",
                "TotalITBIS1": "18.00",
                "MontoTotal": "130.00",
            }
        )

        self.assertIn("Total ISC específico", html)
        self.assertNotIn("Otros impuestos adicionales", html)
        self.assertNotIn("ITBIS 18%</td>", html)
        self.assertEqual(html.count("RD$ 18.00"), 1)

    def test_exempt_line_is_marked_with_e_in_the_description(self):
        xml = SAMPLE_ECF.replace(
            b"<IndicadorFacturacion>1</IndicadorFacturacion>",
            b"<IndicadorFacturacion>4</IndicadorFacturacion>",
        )
        data = extract_ecf_print_data(xml)
        html = render_ecf_print_html(data, "qr")

        self.assertTrue(data["items"][0]["is_exempt"])
        self.assertIn('<span class="exempt">E</span> Servicio', html)

    def test_qr_generator_returns_a_square_high_resolution_png_data_uri(self):
        data_uri = _make_qr_png_data_uri("https://ecf.dgii.gov.do/eCF/ConsultaTimbre?ENCF=E310000000001")

        self.assertTrue(data_uri.startswith("data:image/png;base64,"))
        png = base64.b64decode(data_uri.partition(",")[2])
        self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")
        width, height = struct.unpack(">II", png[16:24])
        self.assertEqual(width, height)
        self.assertGreaterEqual(width, 392)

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

        self.assertTrue(_make_qr_png_data_uri(url).startswith("data:image/png;base64,"))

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
        qr = qrcode.QRCode(version=QR_BASE_VERSION, error_correction=ERROR_CORRECT_L, box_size=1, border=0)
        qr.add_data(url, optimize=20)
        qr.make(fit=True)
        self.assertGreater(qr.version, QR_BASE_VERSION)

    def test_long_qr_is_decodable_at_print_size_and_position_on_each_synthetic_pdf_page(self):
        try:
            import fitz
            import zxingcpp
            from PIL import Image
        except ImportError as error:
            self.skipTest(f"La validación PDF del QR requiere dependencias opcionales: {error}")
        wkhtmltopdf = shutil.which("wkhtmltopdf")
        if not wkhtmltopdf:
            self.skipTest("La validación PDF del QR requiere wkhtmltopdf disponible en el Bench.")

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
        qr_data_uri = _make_qr_png_data_uri(url)
        png = base64.b64decode(qr_data_uri.partition(",")[2])
        png_width, png_height = struct.unpack(">II", png[16:24])
        self.assertEqual(png_width, png_height)
        self.assertEqual(png_width % QR_PNG_BOX_SIZE, 0)
        module_count = png_width // QR_PNG_BOX_SIZE
        qr_version = (module_count - 17) // 4
        self.assertEqual(module_count, qr_version * 4 + 17)
        self.assertGreater(qr_version, QR_BASE_VERSION)

        data = extract_ecf_print_data(SAMPLE_ECF)
        data["pagination"] = [
            {
                "page_number": page_number,
                "line_from": 1,
                "line_to": 1,
                "items": data["items"],
                "subtotals": [],
            }
            for page_number in (1, 2)
        ]
        html = render_ecf_print_html(data, qr_data_uri, environment="TesteCF")
        pdf = subprocess.run(
            [
                wkhtmltopdf,
                "--quiet",
                "--disable-smart-shrinking",
                "--page-size",
                "Letter",
                "--margin-left",
                "20mm",
                "--margin-right",
                "20mm",
                "--margin-top",
                "10mm",
                "--margin-bottom",
                "17mm",
                "-",
                "-",
            ],
            input=html.encode("utf-8"),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=True,
            timeout=60,
        ).stdout

        with fitz.open(stream=pdf, filetype="pdf") as document:
            self.assertEqual(document.page_count, 2)
            for page_number, page in enumerate(document, start=1):
                with self.subTest(page=page_number):
                    self.assertAlmostEqual(page.rect.width, 612, delta=0.5)
                    self.assertAlmostEqual(page.rect.height, 792, delta=0.5)
                    qr_rects = [
                        rect
                        for image in page.get_images(full=True)
                        for rect in page.get_image_rects(image[0])
                    ]
                    self.assertEqual(len(qr_rects), 1)
                    qr_rect = qr_rects[0]
                    self.assertAlmostEqual(qr_rect.width * 25.4 / 72, QR_PRINT_SIZE_MM, delta=1)
                    self.assertAlmostEqual(qr_rect.height * 25.4 / 72, QR_PRINT_SIZE_MM, delta=1)
                    self.assertAlmostEqual(qr_rect.x0 * 25.4 / 72, 20, delta=2)
                    self.assertGreater(qr_rect.y0, page.rect.height / 2)

                    quiet_zone = QR_QUIET_ZONE_MM * 72 / 25.4
                    scan_rect = fitz.Rect(
                        qr_rect.x0 - quiet_zone,
                        qr_rect.y0 - quiet_zone,
                        qr_rect.x1 + quiet_zone,
                        qr_rect.y1 + quiet_zone,
                    ) & page.rect
                    pixmap = page.get_pixmap(matrix=fitz.Matrix(4, 4), clip=scan_rect, alpha=False)
                    image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
                    decoded = zxingcpp.read_barcodes(image)
                    self.assertEqual([barcode.text for barcode in decoded], [url])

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