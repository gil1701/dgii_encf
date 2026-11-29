import base64
import unittest
from datetime import datetime, timedelta, timezone

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import NameOID
from lxml import etree

from dgii_encf.dgii_encf.doctype.ecf_document.schema_validation import (
    validate_ecf_xml,
    validate_rfce_xml,
)
from dgii_encf.dgii_encf.doctype.ecf_document.signing import sign_xml, verify_xml_signature
from dgii_encf.dgii_encf.doctype.ecf_document.xml_generation import (
    build_ecf_xml,
    build_rfce_xml,
    is_rfce_required,
    validate_credit_note_xml_indicator,
)


def make_test_certificate():
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = issuer = x509.Name(
        [x509.NameAttribute(NameOID.COMMON_NAME, "DGII e-CF Unit Test")]
    )
    now = datetime.now(timezone.utc)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(private_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=1))
        .not_valid_after(now + timedelta(days=30))
        .sign(private_key, hashes.SHA256())
    )
    password = b"local-test-only"
    p12 = pkcs12.serialize_key_and_certificates(
        b"test",
        private_key,
        certificate,
        None,
        serialization.BestAvailableEncryption(password),
    )
    return p12, password


def invoice_data(ecf_type="31"):
    return {
        "ecf_type": ecf_type,
        "encf": f"E{ecf_type}0000000001",
        "sequence_expiry_date": "2027-12-31" if ecf_type != "32" else None,
        "posting_date": "2026-11-25",
        "due_date": "2026-12-25",
        "company": {
            "tax_id": "101010101",
            "company_name": "Empresa de Prueba",
            "address": "Avenida de Prueba 123",
        },
        "buyer": {
            "tax_id": "131313131",
            "name": "Cliente de Prueba",
        },
        "currency": "DOP",
        "grand_total": "236.00",
        "total_taxes_and_charges": "36.00",
        "outstanding_amount": "236.00",
        "items": [
            {
                "item_name": "Servicio de prueba",
                "qty": "2",
                "rate": "100.00",
                "net_amount": "200.00",
                "discount_amount": "0.00",
                "dgii_tax_indicator": "1",
                "is_stock_item": 0,
            }
        ],
    }


def settings_data():
    return {"income_type": "01", "default_payment_form": "4"}


class ECFGenerationTests(unittest.TestCase):
    def test_builds_all_remaining_ecf_types_against_their_dgii_schemas(self):
        p12, password = make_test_certificate()
        cases = {}
        for ecf_type in ("33", "34", "41", "43", "44", "45", "46", "47"):
            invoice = invoice_data(ecf_type)
            invoice["source_doctype"] = "Sales Invoice"
            invoice["reference"] = {
                "encf": "E3100000000009",
                "date": "2026-11-01",
                "modification_code": "3",
                "reason": "Ajuste de prueba",
                "total": "236.00",
            }
            if ecf_type == "34":
                invoice["reference"]["date"] = "2026-10-25"
            elif ecf_type == "41":
                invoice["source_doctype"] = "Purchase Invoice"
                invoice["items"][0].update(
                    {
                        "withholding_indicator": "1",
                        "itbis_withheld": "36.00",
                        "isr_withheld": "0.00",
                    }
                )
            elif ecf_type == "43":
                invoice["source_doctype"] = "ECF Minor Expense"
                invoice["buyer"] = {}
                invoice["items"][0]["dgii_tax_indicator"] = "4"
                invoice["items"][0]["net_amount"] = "200.00"
                invoice["items"][0]["rate"] = "100.00"
                invoice["grand_total"] = "200.00"
                invoice["total_taxes_and_charges"] = "0.00"
                invoice["outstanding_amount"] = "200.00"
            elif ecf_type == "44":
                invoice["items"][0]["dgii_tax_indicator"] = "4"
                invoice["items"][0]["net_amount"] = "200.00"
                invoice["items"][0]["rate"] = "100.00"
                invoice["grand_total"] = "200.00"
                invoice["total_taxes_and_charges"] = "0.00"
                invoice["outstanding_amount"] = "200.00"
            elif ecf_type == "46":
                invoice["items"][0]["dgii_tax_indicator"] = "3"
                invoice["items"][0]["net_amount"] = "200.00"
                invoice["items"][0]["rate"] = "100.00"
                invoice["grand_total"] = "200.00"
                invoice["total_taxes_and_charges"] = "0.00"
                invoice["outstanding_amount"] = "200.00"
                invoice["buyer"].update({"foreign_id": "EXT-123", "country": "Estados Unidos"})
                invoice["export"] = {
                    "destination_country": "Estados Unidos",
                    "shipment_date": "2026-11-25",
                    "shipment_number": "EMB-2026-01",
                    "container_number": "CONT-123",
                    "port_of_loading": "Puerto Caucedo",
                    "delivery_terms": "FOB",
                    "fob_total": "200.00",
                    "insurance": "1.00",
                    "freight": "2.00",
                    "other_charges": "3.00",
                    "customs_regime": "Exportación definitiva",
                    "port_of_exit": "Puerto Caucedo",
                    "port_of_discharge": "Miami",
                }
            elif ecf_type == "47":
                invoice["source_doctype"] = "Purchase Invoice"
                invoice["buyer"].update({"foreign_id": "EXT-123"})
                invoice["buyer"]["country"] = "Estados Unidos"
                invoice["items"][0]["dgii_tax_indicator"] = "4"
                invoice["items"][0]["net_amount"] = "200.00"
                invoice["items"][0]["rate"] = "100.00"
                invoice["items"][0]["withholding_indicator"] = "1"
                invoice["items"][0]["isr_withheld"] = "30.00"
                invoice["grand_total"] = "200.00"
                invoice["total_taxes_and_charges"] = "0.00"
                invoice["outstanding_amount"] = "200.00"
            cases[ecf_type] = invoice

        for ecf_type, invoice in cases.items():
            with self.subTest(ecf_type=ecf_type):
                xml = build_ecf_xml(invoice, settings_data())
                signed = sign_xml(xml, p12, password)
                result = validate_ecf_xml(signed, ecf_type, f"E{ecf_type}0000000001")
                self.assertEqual(result["ecf_type"], ecf_type)
                if ecf_type == "34":
                    root = etree.fromstring(signed)
                    self.assertEqual(root.findtext("./Encabezado/IdDoc/IndicadorNotaCredito"), "1")

    def test_type_41_exempt_line_zero_itbis_withholding_validates_dgii_schema(self):
        p12, password = make_test_certificate()
        invoice = invoice_data("41")
        invoice["source_doctype"] = "Purchase Invoice"
        invoice["grand_total"] = "200.00"
        invoice["total_taxes_and_charges"] = "0.00"
        invoice["outstanding_amount"] = "200.00"
        invoice["items"][0].update(
            {
                "dgii_tax_indicator": "4",
                "withholding_indicator": "1",
                "itbis_withheld": "0.00",
                "isr_withheld": "0.00",
            }
        )

        signed = sign_xml(build_ecf_xml(invoice, settings_data()), p12, password)
        result = validate_ecf_xml(signed, "41", "E410000000001")
        root = etree.fromstring(signed)

        self.assertEqual(result["ecf_type"], "41")
        self.assertEqual(root.findtext("./DetallesItems/Item/Retencion/MontoITBISRetenido"), "0.00")
        self.assertEqual(root.findtext("./Encabezado/Totales/TotalITBISRetenido"), "0.00")

    def test_type_41_taxable_merchandise_includes_zero_itbis_withholding(self):
        p12, password = make_test_certificate()
        invoice = invoice_data("41")
        invoice["source_doctype"] = "Purchase Invoice"
        invoice["items"][0].update(
            {
                "item_name": "Mercancía de prueba",
                "is_stock_item": 1,
                "withholding_indicator": "1",
                "itbis_withheld": "0.00",
                "isr_withheld": "0.00",
            }
        )

        signed = sign_xml(build_ecf_xml(invoice, settings_data()), p12, password)
        result = validate_ecf_xml(signed, "41", "E410000000001")
        root = etree.fromstring(signed)

        self.assertEqual(result["ecf_type"], "41")
        self.assertEqual(root.findtext("./DetallesItems/Item/Retencion/MontoITBISRetenido"), "0.00")
        self.assertEqual(root.findtext("./Encabezado/Totales/TotalITBISRetenido"), "0.00")

    def test_signing_removes_formatting_whitespace_from_seed_xml(self):
        seed_xml = b"""<?xml version=\"1.0\" encoding=\"utf-8\"?>
<SemillaModel>
  <valor>seed-value</valor>
  <fecha>2026-11-26T21:00:00-04:00</fecha>
</SemillaModel>
"""
        p12, password = make_test_certificate()

        signed = sign_xml(seed_xml, p12, password)
        root = etree.fromstring(signed)

        self.assertFalse(root.text and root.text.isspace())
        self.assertTrue(all(not (element.tail and element.tail.isspace()) for element in root))
        verify_xml_signature(signed)

    def test_verifies_formatted_seed_without_changing_signed_info(self):
        seed_xml = b"<SemillaModel><valor>seed-value</valor><fecha>2026-11-26T21:00:00-04:00</fecha></SemillaModel>"
        p12, password = make_test_certificate()
        signed = sign_xml(seed_xml, p12, password)
        root = etree.fromstring(signed)
        signature = root.find("{http://www.w3.org/2000/09/xmldsig#}Signature")
        signed_info = signature.find("{http://www.w3.org/2000/09/xmldsig#}SignedInfo")
        signed_info.text = "\n    "
        for child in signed_info:
            child.tail = "\n    "

        private_key = pkcs12.load_key_and_certificates(p12, password)[0]
        canonical_signed_info = etree.tostring(
            signed_info,
            method="c14n",
            exclusive=False,
            with_comments=False,
        )
        signature.find("{http://www.w3.org/2000/09/xmldsig#}SignatureValue").text = base64.b64encode(
            private_key.sign(canonical_signed_info, padding.PKCS1v15(), hashes.SHA256())
        ).decode("ascii")

        root.text = "\n  "
        root[0].tail = "\n  "
        root[1].tail = "\n  "
        signature.tail = "\n"
        formatted_signed = etree.tostring(root, encoding="UTF-8", xml_declaration=True)

        verify_xml_signature(formatted_signed)

        tampered_root = etree.fromstring(formatted_signed)
        tampered_signature_value = tampered_root.find(
            ".//{http://www.w3.org/2000/09/xmldsig#}SignatureValue"
        )
        first_character = "A" if tampered_signature_value.text[0] != "A" else "B"
        tampered_signature_value.text = first_character + tampered_signature_value.text[1:]
        with self.assertRaisesRegex(ValueError, "firma XMLDSig"):
            verify_xml_signature(etree.tostring(tampered_root))

    def test_pkcs12_errors_explain_possible_causes_without_exposing_password(self):
        p12, _ = make_test_certificate()
        password = "wrong-password"

        with self.assertRaisesRegex(ValueError, "No se pudo descifrar el certificado PKCS#12") as raised:
            sign_xml(b"<root/>", p12, password)

        self.assertIn("archivo", str(raised.exception).casefold())
        self.assertIn("contraseña", str(raised.exception).casefold())
        self.assertNotIn(password, str(raised.exception))

    def test_builds_and_signs_type_31_xml_that_matches_dgii_xsd(self):
        xml = build_ecf_xml(invoice_data(), settings_data())
        p12, password = make_test_certificate()
        signed = sign_xml(xml, p12, password)

        result = validate_ecf_xml(signed, "31", "E310000000001", expected_total="236.00")
        verify_xml_signature(signed)

        self.assertEqual(result["encf"], "E310000000001")

        modified = signed.replace(b"Servicio de prueba", b"Servicio alterado")
        with self.assertRaisesRegex(ValueError, "firma XMLDSig"):
            verify_xml_signature(modified)

    def test_builds_type_32_and_converts_signed_document_to_valid_rfce(self):
        xml = build_ecf_xml(invoice_data("32"), settings_data())
        p12, password = make_test_certificate()
        signed_ecf = sign_xml(xml, p12, password)
        rfce = build_rfce_xml(signed_ecf)
        signed_rfce = sign_xml(rfce, p12, password)

        self.assertEqual(validate_rfce_xml(signed_rfce)["encf"], "E320000000001")

    def test_rfce_threshold_is_strict_and_currency_specific(self):
        cases = (
            ("32", "DOP", "249999.99", True),
            ("32", "DOP", "250000.00", False),
            ("32", "USD", "100.00", False),
            ("31", "DOP", "100.00", False),
        )

        for ecf_type, currency, total, expected in cases:
            with self.subTest(ecf_type=ecf_type, currency=currency, total=total):
                self.assertEqual(is_rfce_required(ecf_type, currency, total), expected)

    def test_rfce_generation_rejects_amount_at_or_above_250000(self):
        invoice = invoice_data("32")
        invoice["grand_total"] = "250000.00"
        invoice["total_taxes_and_charges"] = "0.00"
        invoice["outstanding_amount"] = "250000.00"
        invoice["items"][0].update(
            {"dgii_tax_indicator": "3", "qty": "1", "rate": "250000.00", "net_amount": "250000.00"}
        )
        p12, password = make_test_certificate()
        signed_ecf = sign_xml(build_ecf_xml(invoice, settings_data()), p12, password)

        with self.assertRaisesRegex(ValueError, r"menor a RD\$250,000"):
            build_rfce_xml(signed_ecf)

    def test_rfce_schema_validation_rejects_amount_at_or_above_250000(self):
        invoice = invoice_data("32")
        signed_ecf = sign_xml(build_ecf_xml(invoice, settings_data()), *make_test_certificate())
        rfce_root = etree.fromstring(build_rfce_xml(signed_ecf))
        rfce_root.find("./Encabezado/Totales/MontoTotal").text = "250000.00"
        p12, password = make_test_certificate()
        signed_rfce = sign_xml(etree.tostring(rfce_root), p12, password)

        with self.assertRaisesRegex(ValueError, r"menor a RD\$250,000"):
            validate_rfce_xml(signed_rfce)

    def test_rejects_invoice_without_explicit_dgii_tax_indicator(self):
        invoice = invoice_data()
        invoice["items"][0]["dgii_tax_indicator"] = None

        with self.assertRaisesRegex(ValueError, "indicador de facturación DGII"):
            build_ecf_xml(invoice, settings_data())

    def test_requires_the_source_doctype_defined_for_each_ecf_type(self):
        invoice = invoice_data("47")
        with self.assertRaisesRegex(ValueError, "Purchase Invoice"):
            build_ecf_xml(invoice, settings_data())

    def test_credit_note_requires_reference_total_and_reason(self):
        invoice = invoice_data("34")
        invoice["source_doctype"] = "Sales Invoice"
        invoice["reference"] = {
            "encf": "E3100000000009",
            "date": "2026-11-01",
            "modification_code": "1",
            "reason": "Ajuste de prueba",
        }
        with self.assertRaisesRegex(ValueError, "total del e-CF modificado"):
            build_ecf_xml(invoice, settings_data())

        invoice["reference"]["total"] = "236.00"
        invoice["reference"]["reason"] = ""
        with self.assertRaisesRegex(ValueError, "Razón de modificación"):
            build_ecf_xml(invoice, settings_data())

    def test_credit_notes_cannot_exceed_modified_ecf_total_in_aggregate(self):
        invoice = invoice_data("34")
        invoice["source_doctype"] = "Sales Invoice"
        invoice["reference"] = {
            "encf": "E3100000000009",
            "date": "2026-10-25",
            "modification_code": "3",
            "reason": "Ajuste de prueba",
            "total": "236.00",
            "previous_credit_note_totals": ["100.00", "136.00"],
        }

        with self.assertRaisesRegex(ValueError, "suma de las Notas de Crédito"):
            build_ecf_xml(invoice, settings_data())

        invoice["reference"]["previous_credit_note_totals"] = []
        self.assertIsNotNone(build_ecf_xml(invoice, settings_data()))

    def test_credit_note_itbis_indicator_obeys_the_30_calendar_day_limit(self):
        for reference_date, expected_indicator in (
            ("2026-10-26", "0"),
            ("2026-10-25", "1"),
        ):
            with self.subTest(reference_date=reference_date):
                invoice = invoice_data("34")
                invoice["posting_date"] = "2026-11-25"
                invoice["reference"] = {
                    "encf": "E3100000000009",
                    "date": reference_date,
                    "modification_code": "1",
                    "reason": "Ajuste de prueba",
                    "total": "236.00",
                }

                xml = build_ecf_xml(invoice, settings_data())
                root = etree.fromstring(xml)

                self.assertEqual(
                    root.findtext("./Encabezado/IdDoc/IndicadorNotaCredito"), expected_indicator
                )
                if expected_indicator == "1":
                    self.assertEqual(root.findtext("./Encabezado/Totales/TotalITBIS"), "36.00")
                self.assertEqual(
                    validate_credit_note_xml_indicator(xml, "2026-11-25", reference_date),
                    expected_indicator,
                )

    def test_credit_note_validation_rejects_wrong_indicator_and_future_reference(self):
        invoice = invoice_data("34")
        invoice["posting_date"] = "2026-11-25"
        invoice["reference"] = {
            "encf": "E3100000000009",
            "date": "2026-10-25",
            "modification_code": "1",
            "reason": "Ajuste de prueba",
            "total": "236.00",
        }
        xml = build_ecf_xml(invoice, settings_data())
        invalid_xml = xml.replace(b"<IndicadorNotaCredito>1</IndicadorNotaCredito>", b"<IndicadorNotaCredito>0</IndicadorNotaCredito>")

        with self.assertRaisesRegex(ValueError, "no se rebaja"):
            validate_credit_note_xml_indicator(invalid_xml, "2026-11-25", "2026-10-25")

        invoice["reference"]["date"] = "2026-11-26"
        with self.assertRaisesRegex(ValueError, "no puede ser posterior"):
            build_ecf_xml(invoice, settings_data())

    def test_credit_and_debit_note_xml_include_the_affected_encf(self):
        for ecf_type, modification_code, modified_date in (
            ("33", "3", "2026-11-01"),
            ("34", "1", "2026-10-25"),
        ):
            with self.subTest(ecf_type=ecf_type):
                invoice = invoice_data(ecf_type)
                invoice["source_doctype"] = "Sales Invoice"
                invoice["reference"] = {
                    "encf": "E3100000000009",
                    "date": modified_date,
                    "modification_code": modification_code,
                    "reason": "Ajuste de prueba",
                    "total": "236.00",
                }

                root = etree.fromstring(build_ecf_xml(invoice, settings_data()))

                self.assertEqual(root.findtext("./InformacionReferencia/NCFModificado"), "E3100000000009")
                self.assertEqual(root.findtext("./InformacionReferencia/FechaNCFModificado"), "01-11-2026" if ecf_type == "33" else "25-10-2026")

    def test_modification_reason_choices_write_numeric_codes_to_xml(self):
        choices = (
            ("34", "1 - Anula el NCF modificado (anulación total)", "1"),
            ("34", "2 - Corrige el texto del comprobante fiscal modificado", "2"),
            ("34", "3 - Corrige los montos del NCF modificado", "3"),
            ("33", "3 - Corrige los montos del NCF modificado", "3"),
        )
        for ecf_type, selected_choice, expected_code in choices:
            with self.subTest(ecf_type=ecf_type, selected_choice=selected_choice):
                invoice = invoice_data(ecf_type)
                invoice["source_doctype"] = "Sales Invoice"
                invoice["reference"] = {
                    "encf": "E3100000000009",
                    "date": "2026-10-25" if ecf_type == "34" else "2026-11-01",
                    "modification_code": selected_choice,
                    "reason": "Corrección de prueba",
                    "total": "236.00",
                }

                root = etree.fromstring(build_ecf_xml(invoice, settings_data()))

                self.assertEqual(root.findtext("./InformacionReferencia/CodigoModificacion"), expected_code)

    def test_debit_note_rejects_credit_only_modification_code(self):
        invoice = invoice_data("33")
        invoice["reference"] = {
            "encf": "E3100000000009",
            "date": "2026-11-01",
            "modification_code": "2 - Corrige el texto del comprobante fiscal modificado",
            "reason": "Corrección de prueba",
        }

        with self.assertRaisesRegex(ValueError, "Nota de Débito.*solo admite.*3"):
            build_ecf_xml(invoice, settings_data())

    def test_type_47_requires_an_isr_withholding_value_per_line(self):
        invoice = invoice_data("47")
        invoice["source_doctype"] = "Purchase Invoice"
        invoice["buyer"]["foreign_id"] = "EXT-123"
        invoice["items"][0].update(
            {
                "dgii_tax_indicator": "4",
                "withholding_indicator": "1",
            }
        )
        invoice["grand_total"] = "200.00"
        invoice["total_taxes_and_charges"] = "0.00"
        with self.assertRaisesRegex(ValueError, "ISR retenido"):
            build_ecf_xml(invoice, settings_data())

    def test_refuses_non_dop_invoice_without_currency_conversion(self):
        invoice = invoice_data()
        invoice["currency"] = "USD"

        with self.assertRaisesRegex(ValueError, "solo admite DOP"):
            build_ecf_xml(invoice, settings_data())

    def test_type_32_above_rfce_threshold_requires_buyer_identity(self):
        invoice = invoice_data("32")
        invoice["buyer"] = {"tax_id": "", "name": ""}
        invoice["items"] = [
            {
                "item_name": "Servicio de prueba",
                "qty": "2",
                "rate": "125000.00",
                "net_amount": "250000.00",
                "discount_amount": "0.00",
                "dgii_tax_indicator": "1",
                "is_stock_item": 0,
            }
        ]
        invoice["total_taxes_and_charges"] = "45000.00"
        invoice["grand_total"] = "295000.00"
        invoice["outstanding_amount"] = "295000.00"

        with self.assertRaisesRegex(ValueError, "identificación y nombre"):
            build_ecf_xml(invoice, settings_data())


if __name__ == "__main__":
    unittest.main()