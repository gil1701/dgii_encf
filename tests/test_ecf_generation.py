import base64
import copy
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal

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
    DGII_CURRENCIES,
    build_ecf_xml,
    build_rfce_xml,
    is_rfce_required,
    _invoice_tax_totals,
    _validate_additional_tax_item_data,
    validate_credit_note_xml_indicator,
)
from dgii_encf.dgii_encf.doctype.ecf_sequence.tax_integration import (
    map_native_withholding_allocations,
    purchase_ecf_gross_totals,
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
        "taxes": [
            {
                "account_head": "ITBIS - Prueba",
                "description": "ITBIS",
                "tax_amount": "36.00",
                "tax_amount_after_discount_amount": "36.00",
                "included_in_print_rate": 0,
            }
        ],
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
    def test_deferred_indicator_is_valid_for_each_supported_full_ecf_type(self):
        p12, password = make_test_certificate()
        settings = settings_data()
        settings.update({"environment": "eCF", "dgii_deferred_submission_authorized": 1})

        for ecf_type in ("31", "32", "33", "34", "44", "45", "46"):
            invoice = invoice_data(ecf_type)
            invoice["deferred_submission"] = True
            invoice["source_doctype"] = "Sales Invoice"
            if ecf_type in {"33", "34"}:
                invoice["reference"] = {
                    "encf": "E3100000000009",
                    "date": "2026-11-01" if ecf_type == "33" else "2026-10-25",
                    "modification_code": "3",
                    "reason": "Ajuste de prueba",
                    "total": "236.00",
                }
            elif ecf_type == "32":
                invoice["items"][0].update(
                    {"dgii_tax_indicator": "3", "rate": "125000.00", "net_amount": "250000.00"}
                )
                invoice.update(
                    {"grand_total": "250000.00", "total_taxes_and_charges": "0.00", "taxes": [], "outstanding_amount": "250000.00"}
                )
            elif ecf_type == "44":
                invoice["items"][0].update({"dgii_tax_indicator": "4", "rate": "100.00", "net_amount": "200.00"})
                invoice.update(
                    {"grand_total": "200.00", "total_taxes_and_charges": "0.00", "taxes": [], "outstanding_amount": "200.00"}
                )
            elif ecf_type == "46":
                invoice["items"][0].update({"dgii_tax_indicator": "3", "rate": "100.00", "net_amount": "200.00"})
                invoice.update(
                    {"grand_total": "200.00", "total_taxes_and_charges": "0.00", "taxes": [], "outstanding_amount": "200.00"}
                )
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

            with self.subTest(ecf_type=ecf_type):
                signed_xml = sign_xml(build_ecf_xml(invoice, settings), p12, password)
                root = etree.fromstring(signed_xml)
                self.assertEqual(root.findtext("./Encabezado/IdDoc/IndicadorEnvioDiferido"), "1")
                validate_ecf_xml(signed_xml, ecf_type, f"E{ecf_type}0000000001")

    def test_deferred_type_32_below_rfce_threshold_is_rejected(self):
        invoice = invoice_data("32")
        invoice["deferred_submission"] = True
        settings = settings_data()
        settings.update({"environment": "eCF", "dgii_deferred_submission_authorized": 1})

        with self.assertRaisesRegex(ValueError, "RFCE.*no admite el indicador"):
            build_ecf_xml(invoice, settings)

    def test_authorized_deferred_submission_is_marked_in_the_signed_ecf_payload(self):
        p12, password = make_test_certificate()
        invoice = invoice_data("31")
        invoice["deferred_submission"] = True
        settings = settings_data()
        settings.update(
            {
                "environment": "eCF",
                "dgii_deferred_submission_authorized": 1,
            }
        )

        xml = sign_xml(build_ecf_xml(invoice, settings), p12, password)
        root = etree.fromstring(xml)

        self.assertEqual(root.findtext("Encabezado/IdDoc/IndicadorEnvioDiferido"), "1")
        validate_ecf_xml(xml, "31", "E310000000001")

    def test_deferred_submission_rejects_missing_authorization_and_non_production(self):
        invoice = invoice_data("31")
        invoice["deferred_submission"] = True

        for environment, authorized, message in (
            ("eCF", 0, "autorización previa"),
            ("TesteCF", 1, "solo puede usarse en producción"),
        ):
            settings = settings_data()
            settings.update(
                {
                    "environment": environment,
                    "dgii_deferred_submission_authorized": authorized,
                }
            )
            with self.subTest(environment=environment):
                with self.assertRaisesRegex(ValueError, message):
                    build_ecf_xml(invoice, settings)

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
                invoice["taxes"] = []
                invoice["outstanding_amount"] = "200.00"
            elif ecf_type == "44":
                invoice["items"][0]["dgii_tax_indicator"] = "4"
                invoice["items"][0]["net_amount"] = "200.00"
                invoice["items"][0]["rate"] = "100.00"
                invoice["grand_total"] = "200.00"
                invoice["total_taxes_and_charges"] = "0.00"
                invoice["taxes"] = []
                invoice["outstanding_amount"] = "200.00"
            elif ecf_type == "46":
                invoice["items"][0]["dgii_tax_indicator"] = "3"
                invoice["items"][0]["net_amount"] = "200.00"
                invoice["items"][0]["rate"] = "100.00"
                invoice["grand_total"] = "200.00"
                invoice["total_taxes_and_charges"] = "0.00"
                invoice["taxes"] = []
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
                invoice["taxes"] = []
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

                foreign_invoice = copy.deepcopy(invoice)
                foreign_invoice.update({"currency": "USD", "conversion_rate": "60.0000"})
                if ecf_type == "34":
                    foreign_invoice["reference"]["total"] = "14160.00"
                foreign_xml = build_ecf_xml(foreign_invoice, settings_data())
                foreign_signed = sign_xml(foreign_xml, p12, password)
                foreign_result = validate_ecf_xml(foreign_signed, ecf_type, f"E{ecf_type}0000000001")
                self.assertEqual(foreign_result["ecf_type"], ecf_type)
                foreign_root = etree.fromstring(foreign_signed)
                self.assertEqual(foreign_root.findtext("./Encabezado/OtraMoneda/TipoMoneda"), "USD")

    def test_type_41_exempt_line_zero_itbis_withholding_validates_dgii_schema(self):
        p12, password = make_test_certificate()
        invoice = invoice_data("41")
        invoice["source_doctype"] = "Purchase Invoice"
        invoice["grand_total"] = "200.00"
        invoice["total_taxes_and_charges"] = "0.00"
        invoice["taxes"] = []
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

    def test_native_erpnext_withholding_does_not_reduce_ecf_payable_total(self):
        p12, password = make_test_certificate()
        invoice = invoice_data("41")
        invoice.update(
            {
                "source_doctype": "Purchase Invoice",
                "grand_total": "226.00",
                "base_grand_total": "226.00",
                "outstanding_amount": "226.00",
                "conversion_rate": "1.0000",
                "taxes": [
                    *invoice["taxes"],
                    {
                        "source_row_name": "withholding-1",
                        "account_head": "ITBIS retenido - Company",
                        "description": "ITBIS retenido",
                        "tax_amount_after_discount_amount": "10.00",
                        "base_tax_amount_after_discount_amount": "10.00",
                        "category": "Total",
                        "add_deduct_tax": "Deduct",
                        "is_tax_withholding_account": 1,
                        "dgii_withholding_type": "ITBIS",
                    },
                ],
                "item_wise_tax_details": [
                    {
                        "item_row": "item-1",
                        "tax_row": "withholding-1",
                        "amount": "-10.00",
                        "base_amount": "-10.00",
                    }
                ],
            }
        )
        invoice["items"][0].update(
            {
                "source_row_name": "item-1",
                "withholding_indicator": "1",
            }
        )
        gross_totals = purchase_ecf_gross_totals(
            invoice["grand_total"],
            invoice["base_grand_total"],
            invoice["taxes"],
            invoice["conversion_rate"],
        )
        allocations = map_native_withholding_allocations(
            [{"name": "item-1"}],
            invoice["taxes"],
            invoice["item_wise_tax_details"],
            invoice["conversion_rate"],
        )
        invoice["grand_total"] = str(gross_totals["grand_total"])
        invoice["base_grand_total"] = str(gross_totals["base_grand_total"])
        invoice["items"][0].update(allocations["item-1"])

        signed = sign_xml(build_ecf_xml(invoice, settings_data()), p12, password)
        result = validate_ecf_xml(signed, "41", "E410000000001")
        root = etree.fromstring(signed)

        self.assertEqual(result["ecf_type"], "41")
        self.assertEqual(root.findtext("./Encabezado/Totales/MontoTotal"), "236.00")
        self.assertEqual(root.findtext("./Encabezado/Totales/ValorPagar"), "236.00")
        self.assertEqual(root.findtext("./Encabezado/Totales/TotalITBISRetenido"), "10.00")
        self.assertEqual(root.findtext("./DetallesItems/Item/Retencion/MontoITBISRetenido"), "10.00")

    def test_purchase_itbis_add_row_with_retention_label_is_counted_as_tax(self):
        invoice = invoice_data("41")
        invoice.update(
            {
                "source_doctype": "Purchase Invoice",
                "grand_total": "570000.00",
                "base_grand_total": "570000.00",
                "outstanding_amount": "525000.00",
                "total_taxes_and_charges": "0.00",
                "taxes": [
                    {
                        "source_row_name": "itbis-add",
                        "account_head": "ITBIS - OPSO",
                        "description": "Retención 100% ITBIS Proveedor Informal (Bienes)",
                        "tax_amount": "45000.00",
                        "tax_amount_after_discount_amount": "45000.00",
                        "category": "Valuation and Total",
                        "add_deduct_tax": "Add",
                        "is_tax_withholding_account": 0,
                    },
                    {
                        "source_row_name": "itbis-deduct",
                        "account_head": "230010 - ITBIS retenidos 100% - OPSO",
                        "description": "ITBIS retenidos 100%",
                        "tax_amount": "45000.00",
                        "tax_amount_after_discount_amount": "45000.00",
                        "category": "Total",
                        "add_deduct_tax": "Deduct",
                        "is_tax_withholding_account": 0,
                        "dgii_withholding_type": "ITBIS",
                    },
                ],
                "items": [
                    {
                        "item_name": "Producto Exento",
                        "qty": "150",
                        "rate": "1250.00",
                        "net_amount": "187500.00",
                        "dgii_tax_indicator": "4",
                        "withholding_indicator": "1",
                        "itbis_withheld": "0.00",
                        "isr_withheld": "0.00",
                    },
                    {
                        "item_name": "Producto 0%",
                        "qty": "150",
                        "rate": "500.00",
                        "net_amount": "75000.00",
                        "dgii_tax_indicator": "3",
                        "withholding_indicator": "1",
                        "itbis_withheld": "0.00",
                        "isr_withheld": "0.00",
                    },
                    {
                        "item_name": "Producto ITBIS 16%",
                        "qty": "150",
                        "rate": "750.00",
                        "net_amount": "112500.00",
                        "dgii_tax_indicator": "2",
                        "withholding_indicator": "1",
                        "itbis_withheld": "18000.00",
                        "isr_withheld": "0.00",
                    },
                    {
                        "item_name": "Producto ITBIS 18%",
                        "qty": "150",
                        "rate": "1000.00",
                        "net_amount": "150000.00",
                        "dgii_tax_indicator": "1",
                        "withholding_indicator": "1",
                        "itbis_withheld": "27000.00",
                        "isr_withheld": "0.00",
                    },
                ],
            }
        )

        root = etree.fromstring(build_ecf_xml(invoice, settings_data()))

        self.assertEqual(root.findtext("./Encabezado/Totales/TotalITBIS"), "45000.00")
        self.assertEqual(root.findtext("./Encabezado/Totales/TotalITBISRetenido"), "45000.00")
        self.assertEqual(root.findtext("./Encabezado/Totales/MontoTotal"), "570000.00")
        self.assertEqual(root.findtext("./Encabezado/Totales/ValorPagar"), "570000.00")

    def test_native_sales_invoice_withholding_is_serialized_and_xsd_validated(self):
        p12, password = make_test_certificate()
        invoice = invoice_data("31")
        invoice.update(
            {
                "grand_total": "236.00",
                "base_grand_total": "236.00",
                "outstanding_amount": "221.00",
                "conversion_rate": "1.0000",
                "taxes": [
                    *invoice["taxes"],
                    {
                        "source_row_name": "withholding-itbis",
                        "account_head": "Cuenta de ITBIS retenido - Company",
                        "description": "Retención de ITBIS",
                        "tax_amount_after_discount_amount": "-10.00",
                        "base_tax_amount_after_discount_amount": "-10.00",
                        "category": "Total",
                        "add_deduct_tax": "Deduct",
                        "is_tax_withholding_account": 1,
                        "dgii_withholding_type": "ITBIS",
                    },
                    {
                        "source_row_name": "withholding-isr",
                        "account_head": "Cuenta de ISR retenido - Company",
                        "description": "Retención de ISR",
                        "tax_amount_after_discount_amount": "-5.00",
                        "base_tax_amount_after_discount_amount": "-5.00",
                        "category": "Total",
                        "add_deduct_tax": "Deduct",
                        "is_tax_withholding_account": 1,
                        "dgii_withholding_type": "ISR",
                    },
                ],
                "item_wise_tax_details": [
                    {"item_row": "item-1", "tax_row": "withholding-itbis", "amount": "-10.00"},
                    {"item_row": "item-1", "tax_row": "withholding-isr", "amount": "-5.00"},
                ],
            }
        )
        invoice["items"][0].update(
            {
                "source_row_name": "item-1",
                "itbis_withheld": "10.00",
                "isr_withheld": "5.00",
            }
        )

        signed = sign_xml(build_ecf_xml(invoice, settings_data()), p12, password)
        result = validate_ecf_xml(signed, "31", "E310000000001")
        root = etree.fromstring(signed)

        self.assertEqual(result["ecf_type"], "31")
        self.assertEqual(root.findtext("./Encabezado/Totales/MontoTotal"), "236.00")
        self.assertEqual(root.findtext("./Encabezado/Totales/ValorPagar"), "236.00")
        self.assertEqual(root.findtext("./Encabezado/Totales/TotalITBISRetenido"), "10.00")
        self.assertEqual(root.findtext("./Encabezado/Totales/TotalISRRetencion"), "5.00")
        retention = root.find("./DetallesItems/Item/Retencion")
        self.assertEqual(retention.findtext("IndicadorAgenteRetencionoPercepcion"), "1")
        self.assertEqual(retention.findtext("MontoITBISRetenido"), "10.00")
        self.assertEqual(retention.findtext("MontoISRRetenido"), "5.00")

    def test_native_sales_withholding_is_xsd_valid_for_debit_and_credit_notes(self):
        p12, password = make_test_certificate()
        for ecf_type, modification_code, reference_date in (
            ("33", "3", "2026-11-01"),
            ("34", "1", "2026-10-25"),
        ):
            with self.subTest(ecf_type=ecf_type):
                invoice = invoice_data(ecf_type)
                invoice["reference"] = {
                    "encf": "E3100000000009",
                    "date": reference_date,
                    "modification_code": modification_code,
                    "reason": "Ajuste de prueba",
                    "total": "236.00",
                }
                invoice.update(
                    {
                        "grand_total": "236.00",
                        "base_grand_total": "236.00",
                        "outstanding_amount": "221.00",
                        "taxes": [
                            *invoice["taxes"],
                            {
                                "source_row_name": "withholding-itbis",
                                "account_head": "Cuenta de ITBIS retenido - Company",
                                "tax_amount_after_discount_amount": "-10.00",
                                "category": "Total",
                                "add_deduct_tax": "Deduct",
                                "is_tax_withholding_account": 1,
                                "dgii_withholding_type": "ITBIS",
                            },
                            {
                                "source_row_name": "withholding-isr",
                                "account_head": "Cuenta de ISR retenido - Company",
                                "tax_amount_after_discount_amount": "-5.00",
                                "category": "Total",
                                "add_deduct_tax": "Deduct",
                                "is_tax_withholding_account": 1,
                                "dgii_withholding_type": "ISR",
                            },
                        ],
                        "item_wise_tax_details": [
                            {"item_row": "item-1", "tax_row": "withholding-itbis", "amount": "-10.00"},
                            {"item_row": "item-1", "tax_row": "withholding-isr", "amount": "-5.00"},
                        ],
                    }
                )
                invoice["items"][0].update(
                    {
                        "source_row_name": "item-1",
                        "itbis_withheld": "10.00",
                        "isr_withheld": "5.00",
                    }
                )

                signed = sign_xml(build_ecf_xml(invoice, settings_data()), p12, password)
                result = validate_ecf_xml(signed, ecf_type, invoice["encf"])
                root = etree.fromstring(signed)

                self.assertEqual(result["ecf_type"], ecf_type)
                self.assertEqual(root.findtext("./Encabezado/Totales/ValorPagar"), "236.00")
                self.assertEqual(
                    root.findtext("./DetallesItems/Item/Retencion/MontoISRRetenido"), "5.00"
                )

    def test_native_erpnext_isr_withholding_maps_to_type_47_xml(self):
        p12, password = make_test_certificate()
        invoice = invoice_data("47")
        invoice.update(
            {
                "source_doctype": "Purchase Invoice",
                "buyer": {"foreign_id": "EXT-123", "name": "Proveedor extranjero", "country": "Estados Unidos"},
                "grand_total": "170.00",
                "base_grand_total": "170.00",
                "outstanding_amount": "170.00",
                "conversion_rate": "1.0000",
                "taxes": [
                    {
                        "source_row_name": "withholding-isr",
                        "account_head": "ISR retenido - Company",
                        "description": "ISR retenido",
                        "tax_amount_after_discount_amount": "30.00",
                        "base_tax_amount_after_discount_amount": "30.00",
                        "category": "Total",
                        "add_deduct_tax": "Deduct",
                        "is_tax_withholding_account": 1,
                        "dgii_withholding_type": "ISR",
                    }
                ],
                "item_wise_tax_details": [
                    {
                        "item_row": "item-1",
                        "tax_row": "withholding-isr",
                        "amount": "-30.00",
                        "base_amount": "-30.00",
                    }
                ],
            }
        )
        invoice["items"][0].update(
            {
                "source_row_name": "item-1",
                "dgii_tax_indicator": "4",
                "withholding_indicator": "1",
            }
        )
        gross_totals = purchase_ecf_gross_totals(
            invoice["grand_total"],
            invoice["base_grand_total"],
            invoice["taxes"],
            invoice["conversion_rate"],
        )
        allocations = map_native_withholding_allocations(
            [{"name": "item-1"}],
            invoice["taxes"],
            invoice["item_wise_tax_details"],
            invoice["conversion_rate"],
        )
        invoice["grand_total"] = str(gross_totals["grand_total"])
        invoice["base_grand_total"] = str(gross_totals["base_grand_total"])
        invoice["items"][0].update(allocations["item-1"])

        signed = sign_xml(build_ecf_xml(invoice, settings_data()), p12, password)
        result = validate_ecf_xml(signed, "47", "E470000000001")
        root = etree.fromstring(signed)

        self.assertEqual(result["ecf_type"], "47")
        self.assertEqual(root.findtext("./Encabezado/Totales/MontoTotal"), "200.00")
        self.assertEqual(root.findtext("./Encabezado/Totales/ValorPagar"), "200.00")
        self.assertEqual(root.findtext("./Encabezado/Totales/TotalISRRetencion"), "30.00")
        self.assertEqual(root.findtext("./DetallesItems/Item/Retencion/MontoISRRetenido"), "30.00")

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

    def test_contingency_replacement_uses_full_ecf_and_references_physical_receipt(self):
        p12, password = make_test_certificate()
        receipt_types = {
            "31": "B01",
            "32": "B02",
            "33": "B03",
            "34": "B04",
            "44": "B14",
            "45": "B15",
            "46": "B16",
        }
        for ecf_type, receipt_type in receipt_types.items():
            with self.subTest(ecf_type=ecf_type):
                invoice = invoice_data(ecf_type)
                invoice["contingency_replacement"] = True
                invoice["reference"] = {
                    "encf": f"{receipt_type}00000001",
                    "date": "2026-11-20",
                    "modification_code": "4",
                }
                if ecf_type == "44":
                    invoice["items"][0]["dgii_tax_indicator"] = "4"
                    invoice["items"][0]["net_amount"] = "200.00"
                    invoice["grand_total"] = "200.00"
                    invoice["total_taxes_and_charges"] = "0.00"
                    invoice["taxes"] = []
                    invoice["outstanding_amount"] = "200.00"
                elif ecf_type == "46":
                    invoice["items"][0]["dgii_tax_indicator"] = "3"
                    invoice["items"][0]["net_amount"] = "200.00"
                    invoice["grand_total"] = "200.00"
                    invoice["total_taxes_and_charges"] = "0.00"
                    invoice["taxes"] = []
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

                xml = build_ecf_xml(invoice, settings_data())
                root = etree.fromstring(xml)
                self.assertEqual(
                    root.findtext("./InformacionReferencia/NCFModificado"),
                    f"{receipt_type}00000001",
                )
                self.assertEqual(root.findtext("./InformacionReferencia/FechaNCFModificado"), "20-11-2026")
                self.assertEqual(root.findtext("./InformacionReferencia/CodigoModificacion"), "4")
                signed = sign_xml(xml, p12, password)
                validate_ecf_xml(signed, ecf_type, invoice["encf"])

        self.assertFalse(is_rfce_required("32", "DOP", "236.00", contingency_replacement=True))

    def test_rfce_generation_rejects_amount_at_or_above_250000(self):
        invoice = invoice_data("32")
        invoice["grand_total"] = "250000.00"
        invoice["total_taxes_and_charges"] = "0.00"
        invoice["taxes"] = []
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

    def test_purchase_credit_note_xml_can_reference_an_own_purchase_ecf_41(self):
        invoice = invoice_data("34")
        invoice["source_doctype"] = "Purchase Invoice"
        invoice["grand_total"] = "-236.00"
        invoice["outstanding_amount"] = "-236.00"
        invoice["total_taxes_and_charges"] = "-36.00"
        invoice["taxes"][0]["tax_amount"] = "-36.00"
        invoice["taxes"][0]["tax_amount_after_discount_amount"] = "-36.00"
        invoice["items"][0]["qty"] = "-2"
        invoice["items"][0]["rate"] = "-100.00"
        invoice["items"][0]["net_amount"] = "-200.00"
        invoice["reference"] = {
            "encf": "E4100000000001",
            "ecf_type": "41",
            "date": "2026-11-01",
            "modification_code": "1",
            "reason": "Anulación de compra",
            "total": "236.00",
        }

        xml = build_ecf_xml(invoice, settings_data())
        p12, password = make_test_certificate()
        signed = sign_xml(xml, p12, password)
        validate_ecf_xml(signed, "34", invoice["encf"])
        root = etree.fromstring(signed)

        self.assertEqual(
            root.findtext("./InformacionReferencia/NCFModificado"),
            "E4100000000001",
        )
        self.assertIsNone(root.find("./Encabezado/IdDoc/TipoIngresos"))

    def test_credit_note_can_modify_traditional_ncf_and_keeps_b02_threshold_rules(self):
        invoice = invoice_data("34")
        invoice["source_doctype"] = "Sales Invoice"
        invoice["buyer"]["tax_id"] = None
        invoice["buyer"]["name"] = ""
        invoice["reference"] = {
            "encf": "B0200000001",
            "ecf_type": "32",
            "date": "2026-11-01",
            "modification_code": "3",
            "reason": "Ajuste de prueba",
            "total": "236.00",
        }

        xml = build_ecf_xml(invoice, settings_data())
        p12, password = make_test_certificate()
        validate_ecf_xml(sign_xml(xml, p12, password), "34", invoice["encf"])
        root = etree.fromstring(xml)
        self.assertEqual(root.findtext("./InformacionReferencia/NCFModificado"), "B0200000001")
        self.assertEqual(root.findtext("./Encabezado/IdDoc/IndicadorNotaCredito"), "0")

        invoice["reference"]["total"] = "250000.00"
        with self.assertRaisesRegex(ValueError, "requiere RNC/Cédula"):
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
        invoice["taxes"] = []
        with self.assertRaisesRegex(ValueError, "ISR retenido"):
            build_ecf_xml(invoice, settings_data())

    def test_generates_foreign_currency_xml_with_dop_and_currency_amounts(self):
        p12, password = make_test_certificate()
        invoice = invoice_data()
        invoice["currency"] = "USD"
        invoice["conversion_rate"] = "60.0000"

        xml = build_ecf_xml(invoice, settings_data())
        signed = sign_xml(xml, p12, password)
        root = etree.fromstring(signed)
        result = validate_ecf_xml(signed, "31", invoice["encf"])

        self.assertEqual(root.findtext("./Encabezado/Totales/MontoGravadoTotal"), "12000.00")
        self.assertEqual(root.findtext("./Encabezado/Totales/MontoTotal"), "14160.00")
        self.assertEqual(root.findtext("./Encabezado/OtraMoneda/TipoMoneda"), "USD")
        self.assertEqual(root.findtext("./Encabezado/OtraMoneda/TipoCambio"), "60.0000")
        self.assertEqual(root.findtext("./Encabezado/OtraMoneda/MontoTotalOtraMoneda"), "236.00")
        item = root.find("./DetallesItems/Item")
        self.assertEqual(item.findtext("PrecioUnitarioItem"), "6000.0000")
        self.assertEqual(item.findtext("MontoItem"), "12000.00")
        self.assertEqual(item.findtext("./OtraMonedaDetalle/PrecioOtraMoneda"), "100.0000")
        self.assertEqual(item.findtext("./OtraMonedaDetalle/MontoItemOtraMoneda"), "200.00")
        self.assertEqual(result["ecf_type"], "31")

    def test_rejects_unlisted_currency_and_missing_or_invalid_exchange_rate(self):
        invoice = invoice_data()
        invoice.update({"currency": "XYZ", "conversion_rate": "60"})
        with self.assertRaisesRegex(ValueError, "no está admitida por DGII"):
            build_ecf_xml(invoice, settings_data())

        for conversion_rate in (None, "0", "0.00001", "1000"):
            with self.subTest(conversion_rate=conversion_rate):
                invoice = invoice_data()
                invoice.update({"currency": "USD", "conversion_rate": conversion_rate})
                with self.assertRaisesRegex(ValueError, "TipoCambio"):
                    build_ecf_xml(invoice, settings_data())

        invoice = invoice_data()
        invoice["currency"] = "USD"
        invoice["conversion_rate"] = "60"
        invoice["company"]["default_currency"] = "USD"
        with self.assertRaisesRegex(ValueError, "moneda base.*DOP"):
            build_ecf_xml(invoice, settings_data())

    def test_supports_every_currency_code_listed_by_the_local_dgii_xsd(self):
        p12, password = make_test_certificate()
        for currency in sorted(DGII_CURRENCIES):
            with self.subTest(currency=currency):
                invoice = invoice_data()
                invoice["currency"] = currency
                invoice["conversion_rate"] = "60"
                signed_xml = sign_xml(build_ecf_xml(invoice, settings_data()), p12, password)
                result = validate_ecf_xml(signed_xml, "31", invoice["encf"])
                self.assertEqual(result["ecf_type"], "31")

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
        invoice["taxes"][0]["tax_amount"] = "45000.00"
        invoice["taxes"][0]["tax_amount_after_discount_amount"] = "45000.00"
        invoice["grand_total"] = "295000.00"
        invoice["outstanding_amount"] = "295000.00"

        with self.assertRaisesRegex(ValueError, "identificación y nombre"):
            build_ecf_xml(invoice, settings_data())

    def test_credit_note_for_low_value_type_32_allows_missing_buyer_identity_and_validates_xsd(self):
        p12, password = make_test_certificate()
        invoice = invoice_data("34")
        invoice["buyer"] = {"tax_id": "", "name": ""}
        invoice["reference"] = {
            "encf": "E3200000000009",
            "ecf_type": "32",
            "date": "2026-11-01",
            "modification_code": "3",
            "reason": "Devolución parcial",
            "total": "249999.99",
        }

        signed = sign_xml(build_ecf_xml(invoice, settings_data()), p12, password)
        result = validate_ecf_xml(signed, "34", invoice["encf"])
        root = etree.fromstring(signed)

        self.assertEqual(result["ecf_type"], "34")
        self.assertEqual(root.findtext("./Encabezado/IdDoc/IndicadorNotaCredito"), "0")
        self.assertIsNone(root.findtext("./Encabezado/Comprador/RNCComprador"))
        self.assertEqual(root.findtext("./InformacionReferencia/NCFModificado"), "E3200000000009")

    def test_credit_note_indicator_uses_same_calendar_day_boundaries_and_rejects_retroactive_date(self):
        invoice = invoice_data("34")
        invoice["reference"] = {
            "encf": "E3100000000009",
            "date": "2026-11-20",
            "modification_code": "3",
            "reason": "Devolución parcial",
            "total": "236.00",
        }

        invoice["posting_date"] = "2026-12-20"
        root = etree.fromstring(build_ecf_xml(invoice, settings_data()))
        self.assertEqual(root.findtext("./Encabezado/IdDoc/IndicadorNotaCredito"), "0")

        invoice["posting_date"] = "2026-12-21"
        root = etree.fromstring(build_ecf_xml(invoice, settings_data()))
        self.assertEqual(root.findtext("./Encabezado/IdDoc/IndicadorNotaCredito"), "1")

        invoice["posting_date"] = "2026-11-19"
        with self.assertRaisesRegex(ValueError, "posterior"):
            build_ecf_xml(invoice, settings_data())

    def test_debit_note_for_low_value_type_32_allows_missing_buyer_identity(self):
        p12, password = make_test_certificate()
        invoice = invoice_data("33")
        invoice["buyer"] = {"tax_id": "", "name": ""}
        invoice["reference"] = {
            "encf": "E3200000000009",
            "ecf_type": "32",
            "date": "2026-11-01",
            "modification_code": "3",
            "reason": "Ajuste de monto",
            "total": "249999.99",
        }

        signed = sign_xml(build_ecf_xml(invoice, settings_data()), p12, password)
        result = validate_ecf_xml(signed, "33", invoice["encf"])

        self.assertEqual(result["ecf_type"], "33")

    def test_credit_note_for_high_value_type_32_accepts_foreign_buyer_identifier(self):
        p12, password = make_test_certificate()
        invoice = invoice_data("34")
        invoice["buyer"] = {
            "tax_id": "",
            "foreign_id": "PASSPORT-123",
            "name": "Comprador extranjero",
        }
        invoice["reference"] = {
            "encf": "E3200000000009",
            "ecf_type": "32",
            "date": "2026-11-01",
            "modification_code": "3",
            "reason": "Devolución parcial",
            "total": "250000.00",
        }

        signed = sign_xml(build_ecf_xml(invoice, settings_data()), p12, password)
        result = validate_ecf_xml(signed, "34", invoice["encf"])
        root = etree.fromstring(signed)

        self.assertEqual(result["ecf_type"], "34")
        self.assertIsNone(root.findtext("./Encabezado/Comprador/RNCComprador"))
        self.assertEqual(
            root.findtext("./Encabezado/Comprador/IdentificadorExtranjero"),
            "PASSPORT-123",
        )

    def test_notes_modifying_type_32_at_threshold_require_buyer_identity(self):
        for ecf_type, modification_code in (("33", "3"), ("34", "3")):
            with self.subTest(ecf_type=ecf_type):
                invoice = invoice_data(ecf_type)
                invoice["buyer"] = {"tax_id": "", "name": ""}
                invoice["reference"] = {
                    "encf": "E3200000000009",
                    "ecf_type": "32",
                    "date": "2026-11-01",
                    "modification_code": modification_code,
                    "reason": "Ajuste de prueba",
                    "total": "250000.00",
                }

                with self.assertRaisesRegex(ValueError, "razón social del comprador"):
                    build_ecf_xml(invoice, settings_data())

    def test_itbis_only_validation_and_xml_totals_for_31_32_and_45(self):
        for ecf_type in ("31", "32", "45"):
            with self.subTest(ecf_type=ecf_type):
                invoice = invoice_data(ecf_type)
                root = etree.fromstring(build_ecf_xml(invoice, settings_data()))

                self.assertEqual(root.findtext("./Encabezado/Totales/TotalITBIS"), "36.00")
                self.assertEqual(root.findtext("./Encabezado/Totales/MontoTotal"), "236.00")
                self.assertEqual(root.findtext("./Encabezado/IdDoc/IndicadorMontoGravado"), "0")

    def test_itbis_included_in_price_is_not_emitted_as_an_exclusive_line(self):
        invoice = invoice_data("31")
        invoice["taxes"][0]["included_in_print_rate"] = 1

        with self.assertRaisesRegex(ValueError, "ITBIS incluido en el precio"):
            build_ecf_xml(invoice, settings_data())

    def test_itbis_comparison_uses_the_post_discount_tax_amount(self):
        invoice = invoice_data("31")
        invoice["taxes"][0]["tax_amount_after_discount_amount"] = "32.40"

        itbis, additional = _invoice_tax_totals(invoice, "31")

        self.assertEqual(itbis, Decimal("32.40"))
        self.assertEqual(additional, Decimal("0.00"))

    def test_serializes_additional_tax_by_dgii_code_and_line(self):
        invoice = invoice_data("31")
        invoice["items"][0]["source_row_name"] = "item-1"
        invoice["taxes"].append(
            {
                "name": "tax-1",
                "account_head": "Propina Legal - Prueba",
                "description": "Propina Legal",
                "rate": "10",
                "tax_amount": "10.00",
                "tax_amount_after_discount_amount": "10.00",
                "included_in_print_rate": 0,
                "dgii_additional_tax_code": "001 - Propina legal (10%)",
            }
        )
        invoice["item_wise_tax_details"] = [
            {"item_row": "item-1", "tax_row": "tax-1", "rate": "10", "amount": "10.00"}
        ]
        invoice["total_taxes_and_charges"] = "46.00"
        invoice["grand_total"] = "246.00"
        invoice["outstanding_amount"] = "246.00"

        xml = build_ecf_xml(invoice, settings_data())
        root = etree.fromstring(xml)
        additional = root.find("./Encabezado/Totales/ImpuestosAdicionales/ImpuestoAdicional")

        self.assertEqual(root.findtext("./Encabezado/Totales/MontoImpuestoAdicional"), "10.00")
        self.assertEqual(root.findtext("./Encabezado/Totales/MontoTotal"), "246.00")
        self.assertEqual(additional.findtext("TipoImpuesto"), "001")
        self.assertEqual(additional.findtext("TasaImpuestoAdicional"), "10.00")
        self.assertEqual(additional.findtext("OtrosImpuestosAdicionales"), "10.00")
        self.assertEqual(
            root.findtext("./DetallesItems/Item/TablaImpuestoAdicional/ImpuestoAdicional/TipoImpuesto"),
            "001",
        )

        signed = sign_xml(xml, *make_test_certificate())
        validate_ecf_xml(signed, "31", invoice["encf"], expected_total="246.00")

    def test_additional_tax_schema_support_for_types_32_33_34_and_45(self):
        p12, password = make_test_certificate()
        for ecf_type in ("32", "33", "34", "45"):
            with self.subTest(ecf_type=ecf_type):
                invoice = invoice_data(ecf_type)
                invoice["items"][0]["source_row_name"] = "item-1"
                invoice["taxes"].append(
                    {
                        "name": "tax-1",
                        "account_head": "Propina Legal - Prueba",
                        "description": "Propina Legal",
                        "rate": "5",
                        "tax_amount": "10.00",
                        "tax_amount_after_discount_amount": "10.00",
                        "dgii_additional_tax_code": "001",
                    }
                )
                invoice["item_wise_tax_details"] = [
                    {"item_row": "item-1", "tax_row": "tax-1", "amount": "10.00"}
                ]
                invoice["total_taxes_and_charges"] = "46.00"
                invoice["grand_total"] = "246.00"
                invoice["outstanding_amount"] = "246.00"
                if ecf_type in {"33", "34"}:
                    invoice["reference"] = {
                        "encf": "E3100000000009",
                        "date": "2026-10-25" if ecf_type == "34" else "2026-11-01",
                        "modification_code": "3",
                        "reason": "Ajuste de prueba",
                        "total": "246.00",
                    }

                xml = build_ecf_xml(invoice, settings_data())
                signed = sign_xml(xml, p12, password)
                result = validate_ecf_xml(signed, ecf_type, invoice["encf"], expected_total="246.00")

                self.assertEqual(result["ecf_type"], ecf_type)
                root = etree.fromstring(signed)
                self.assertEqual(
                    root.findtext("./Encabezado/Totales/MontoImpuestoAdicional"),
                    "10.00",
                )

    def test_zero_default_optional_dgii_item_values_are_omitted_from_xml(self):
        invoice = invoice_data("31")
        invoice["items"][0].update(
            {
                "dgii_reference_quantity": 0.0,
                "dgii_reference_unit": None,
                "dgii_subquantity": 0.0,
                "dgii_subquantity_unit": None,
                "dgii_alcohol_degrees": 0.0,
                "dgii_reference_unit_price": 0.0,
            }
        )

        root = etree.fromstring(build_ecf_xml(invoice, settings_data()))
        item = root.find("./DetallesItems/Item")

        self.assertIsNone(item.find("CantidadReferencia"))
        self.assertIsNone(item.find("TablaSubcantidad"))
        self.assertIsNone(item.find("GradosAlcohol"))
        self.assertIsNone(item.find("PrecioUnitarioReferencia"))

    def test_zero_default_isc_fields_remain_required_when_applicable(self):
        line = {
            "additional_tax_codes": [19],
            "reference_quantity": 0.0,
            "reference_unit": None,
            "subquantity": 0.0,
            "subquantity_unit": None,
            "alcohol_degrees": 0.0,
            "reference_unit_price": 0.0,
        }
        with self.assertRaisesRegex(ValueError, "Cantidad de referencia y unidad DGII son obligatorias"):
            _validate_additional_tax_item_data(line)

        line.update(
            {
                "additional_tax_codes": [6],
                "reference_quantity": 1.0,
                "reference_unit": "7",
            }
        )
        with self.assertRaisesRegex(ValueError, "grados de alcohol DGII son obligatorios"):
            _validate_additional_tax_item_data(line)

    def test_serializes_isc_specific_tax_and_validates_its_required_item_fields(self):
        invoice = invoice_data("31")
        invoice["items"][0].update(
            {
                "source_row_name": "item-1",
                "dgii_reference_quantity": "1.00",
                "dgii_reference_unit": "7",
            }
        )
        invoice["taxes"][0]["tax_amount"] = "37.80"
        invoice["taxes"][0]["tax_amount_after_discount_amount"] = "37.80"
        invoice["taxes"].append(
            {
                "name": "tax-isc",
                "account_head": "ISC - Prueba",
                "description": "ISC específico",
                "rate": "10",
                "tax_amount": "10.00",
                "tax_amount_after_discount_amount": "10.00",
                "included_in_print_rate": 0,
                "dgii_additional_tax_code": "019",
            }
        )
        invoice["item_wise_tax_details"] = [
            {"item_row": "item-1", "tax_row": "tax-isc", "rate": "10", "amount": "10.00"}
        ]
        invoice["total_taxes_and_charges"] = "47.80"
        invoice["grand_total"] = "247.80"
        invoice["outstanding_amount"] = "247.80"

        root = etree.fromstring(build_ecf_xml(invoice, settings_data()))

        self.assertEqual(root.findtext("./Encabezado/Totales/TotalITBIS"), "37.80")
        self.assertEqual(
            root.findtext("./Encabezado/Totales/ImpuestosAdicionales/ImpuestoAdicional/MontoImpuestoSelectivoConsumoEspecifico"),
            "10.00",
        )
        self.assertEqual(root.findtext("./DetallesItems/Item/CantidadReferencia"), "1.00")
        self.assertEqual(root.findtext("./DetallesItems/Item/UnidadReferencia"), "7")

        invoice["items"][0]["dgii_reference_quantity"] = None
        with self.assertRaisesRegex(ValueError, "Cantidad de referencia"):
            build_ecf_xml(invoice, settings_data())

    def test_additional_tax_requires_known_code_rate_and_item_allocation(self):
        invoice = invoice_data("31")
        invoice["items"][0]["source_row_name"] = "item-1"
        invoice["taxes"].append(
            {
                "name": "tax-1",
                "description": "Cargo adicional",
                "rate": "2",
                "tax_amount": "4.00",
                "dgii_additional_tax_code": "",
            }
        )
        invoice["item_wise_tax_details"] = [
            {"item_row": "item-1", "tax_row": "tax-1", "amount": "4.00"}
        ]
        invoice["total_taxes_and_charges"] = "40.00"
        invoice["grand_total"] = "240.00"
        invoice["outstanding_amount"] = "240.00"

        with self.assertRaisesRegex(ValueError, "código de impuesto adicional DGII"):
            build_ecf_xml(invoice, settings_data())

        invoice["taxes"][1]["dgii_additional_tax_code"] = "040"
        with self.assertRaisesRegex(ValueError, "entre 001 y 039"):
            build_ecf_xml(invoice, settings_data())

        invoice["taxes"][1]["dgii_additional_tax_code"] = "001"
        invoice["taxes"][1]["tax_amount"] = "5.00"
        invoice["taxes"][1]["tax_amount_after_discount_amount"] = "5.00"
        with self.assertRaisesRegex(ValueError, "desglose por línea"):
            build_ecf_xml(invoice, settings_data())

        invoice["taxes"][1]["tax_amount"] = "4.00"
        invoice["taxes"][1]["tax_amount_after_discount_amount"] = "4.00"
        invoice["item_wise_tax_details"] = []
        with self.assertRaisesRegex(ValueError, "desglose por línea"):
            build_ecf_xml(invoice, settings_data())

    def test_serializes_advalorem_tax_and_multiple_codes_in_the_item(self):
        invoice = invoice_data("31")
        invoice["items"][0]["source_row_name"] = "item-1"
        invoice["taxes"][0]["tax_amount"] = "37.80"
        invoice["taxes"][0]["tax_amount_after_discount_amount"] = "37.80"
        invoice["taxes"].extend(
            [
                {
                    "name": "tax-tip",
                    "account_head": "Propina Legal - Prueba",
                    "description": "Propina Legal",
                    "rate": "5",
                    "tax_amount": "10.00",
                    "tax_amount_after_discount_amount": "10.00",
                    "dgii_additional_tax_code": "001",
                },
                {
                    "name": "tax-advalorem",
                    "account_head": "ISC Advalorem - Prueba",
                    "description": "ISC Advalorem",
                    "rate": "5",
                    "tax_amount": "10.00",
                    "tax_amount_after_discount_amount": "10.00",
                    "dgii_additional_tax_code": "023",
                },
            ]
        )
        invoice["item_wise_tax_details"] = [
            {"item_row": "item-1", "tax_row": "tax-tip", "amount": "10.00"},
            {"item_row": "item-1", "tax_row": "tax-advalorem", "amount": "10.00"},
        ]
        invoice["total_taxes_and_charges"] = "57.80"
        invoice["grand_total"] = "257.80"
        invoice["outstanding_amount"] = "257.80"

        root = etree.fromstring(build_ecf_xml(invoice, settings_data()))
        additional_taxes = root.findall("./Encabezado/Totales/ImpuestosAdicionales/ImpuestoAdicional")
        item_codes = root.findall("./DetallesItems/Item/TablaImpuestoAdicional/ImpuestoAdicional/TipoImpuesto")

        self.assertEqual(root.findtext("./Encabezado/Totales/MontoImpuestoAdicional"), "20.00")
        self.assertEqual(additional_taxes[0].findtext("TipoImpuesto"), "001")
        self.assertEqual(additional_taxes[0].findtext("OtrosImpuestosAdicionales"), "10.00")
        self.assertEqual(additional_taxes[1].findtext("TipoImpuesto"), "023")
        self.assertEqual(additional_taxes[1].findtext("MontoImpuestoSelectivoConsumoAdvalorem"), "10.00")
        self.assertEqual([code.text for code in item_codes], ["001", "023"])

    def test_rfce_preserves_additional_tax_totals_without_ecf_rate_field(self):
        invoice = invoice_data("32")
        invoice["items"][0]["source_row_name"] = "item-1"
        invoice["taxes"].append(
            {
                "name": "tax-1",
                "account_head": "Propina Legal - Prueba",
                "description": "Propina Legal",
                "rate": "10",
                "tax_amount": "10.00",
                "tax_amount_after_discount_amount": "10.00",
                "dgii_additional_tax_code": "001",
            }
        )
        invoice["item_wise_tax_details"] = [
            {"item_row": "item-1", "tax_row": "tax-1", "amount": "10.00"}
        ]
        invoice["total_taxes_and_charges"] = "46.00"
        invoice["grand_total"] = "246.00"
        invoice["outstanding_amount"] = "246.00"

        signed_ecf = sign_xml(build_ecf_xml(invoice, settings_data()), *make_test_certificate())
        rfce = build_rfce_xml(signed_ecf)
        signed_rfce = sign_xml(rfce, *make_test_certificate())
        root = etree.fromstring(signed_rfce)
        additional = root.find("./Encabezado/Totales/ImpuestosAdicionales/ImpuestoAdicional")

        self.assertEqual(root.findtext("./Encabezado/Totales/MontoImpuestoAdicional"), "10.00")
        self.assertEqual(additional.findtext("OtrosImpuestosAdicionales"), "10.00")
        self.assertIsNone(additional.find("TasaImpuestoAdicional"))
        self.assertEqual(validate_rfce_xml(signed_rfce)["encf"], invoice["encf"])

    def test_missing_itbis_tax_rows_cannot_be_replaced_by_the_aggregate_total(self):
        invoice = invoice_data("31")
        invoice["taxes"] = []

        with self.assertRaisesRegex(ValueError, "ITBIS calculado desde los indicadores"):
            build_ecf_xml(invoice, settings_data())

    def test_real_itbis_discrepancy_above_existing_tolerance_is_rejected(self):
        invoice = invoice_data("31")
        invoice["taxes"][0]["tax_amount"] = "35.97"
        invoice["taxes"][0]["tax_amount_after_discount_amount"] = "35.97"
        invoice["total_taxes_and_charges"] = "35.97"
        invoice["grand_total"] = "235.97"
        invoice["outstanding_amount"] = "235.97"

        with self.assertRaisesRegex(ValueError, "ITBIS calculado desde los indicadores"):
            build_ecf_xml(invoice, settings_data())

    def test_itbis_rounding_is_applied_per_line_before_the_total_comparison(self):
        invoice = invoice_data("31")
        invoice["items"] = [
            {
                "item_name": f"Línea de prueba {index}",
                "qty": "1",
                "rate": "0.03",
                "amount": "0.03",
                "net_amount": "0.03",
                "dgii_tax_indicator": "1",
            }
            for index in range(1, 4)
        ]
        invoice["taxes"][0]["tax_amount"] = "0.03"
        invoice["taxes"][0]["tax_amount_after_discount_amount"] = "0.03"
        invoice["total_taxes_and_charges"] = "0.03"
        invoice["grand_total"] = "0.12"
        invoice["outstanding_amount"] = "0.12"

        root = etree.fromstring(build_ecf_xml(invoice, settings_data()))

        self.assertEqual(root.findtext("./Encabezado/Totales/TotalITBIS"), "0.03")
        self.assertEqual(root.findtext("./Encabezado/Totales/MontoGravadoI1"), "0.09")

    def test_zero_rate_includes_zero_itbis_total_and_exempt_does_not(self):
        for indicator, total_field in (("3", "MontoGravadoI3"), ("4", "MontoExento")):
            with self.subTest(indicator=indicator):
                invoice = invoice_data("31")
                invoice["items"][0]["dgii_tax_indicator"] = indicator
                invoice["taxes"] = []
                invoice["total_taxes_and_charges"] = "0.00"
                invoice["grand_total"] = "200.00"
                invoice["outstanding_amount"] = "200.00"

                root = etree.fromstring(build_ecf_xml(invoice, settings_data()))
                totals = root.find("./Encabezado/Totales")

                self.assertEqual(root.findtext(f"./Encabezado/Totales/{total_field}"), "200.00")
                if indicator == "3":
                    self.assertEqual(totals.findtext("TotalITBIS"), "0.00")
                    self.assertEqual(totals.findtext("TotalITBIS3"), "0.00")
                    signed_xml = sign_xml(build_ecf_xml(invoice, settings_data()), *make_test_certificate())
                    validate_ecf_xml(signed_xml, "31", invoice["encf"])
                else:
                    self.assertIsNone(totals.find("TotalITBIS"))
                    self.assertIsNone(totals.find("TotalITBIS3"))

    def test_type_44_still_requires_exempt_indicator_and_zero_itbis(self):
        invoice = invoice_data("44")
        invoice["items"][0]["dgii_tax_indicator"] = "1"
        invoice["taxes"] = []
        invoice["total_taxes_and_charges"] = "0.00"
        invoice["grand_total"] = "200.00"
        invoice["outstanding_amount"] = "200.00"
        root = etree.fromstring(build_ecf_xml(invoice, settings_data()))

        self.assertEqual(root.findtext("./DetallesItems/Item/IndicadorFacturacion"), "4")
        self.assertEqual(root.findtext("./Encabezado/Totales/MontoExento"), "200.00")
        self.assertIsNone(root.find("./Encabezado/Totales/TotalITBIS"))

    def test_type_46_places_direccion_comprador_before_pais_comprador_and_validates_xsd(self):
        p12, password = make_test_certificate()
        invoice = invoice_data("46")
        invoice["items"][0]["dgii_tax_indicator"] = "3"
        invoice["items"][0]["net_amount"] = "200.00"
        invoice["items"][0]["rate"] = "100.00"
        invoice["grand_total"] = "200.00"
        invoice["total_taxes_and_charges"] = "0.00"
        invoice["taxes"] = []
        invoice["outstanding_amount"] = "200.00"
        invoice["buyer"].update(
            {
                "foreign_id": "EXT-123",
                "address": "100 Main Street, Miami, FL",
                "country": "United States",
            }
        )
        invoice["export"] = {"destination_country": "United States"}

        xml = build_ecf_xml(invoice, settings_data())
        signed = sign_xml(xml, p12, password)
        result = validate_ecf_xml(signed, "46", invoice["encf"])
        root = etree.fromstring(signed)
        buyer_tags = [child.tag for child in root.find("./Encabezado/Comprador")]

        self.assertEqual(result["ecf_type"], "46")
        self.assertLess(buyer_tags.index("DireccionComprador"), buyer_tags.index("PaisComprador"))
        self.assertEqual(root.findtext("./Encabezado/Transporte/PaisDestino"), "United States")


if __name__ == "__main__":
    unittest.main()