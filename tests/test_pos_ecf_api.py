import unittest
from datetime import date
from types import SimpleNamespace
from unittest.mock import Mock, patch

from dgii_encf.dgii_encf import api as public_api_package
from dgii_encf.dgii_encf.api import v1


class Record(dict):
    __getattr__ = dict.__getitem__
    __setattr__ = dict.__setitem__

    def set(self, fieldname, value):
        self[fieldname] = value


def fake_frappe():
    def get_value(doctype, *args, **kwargs):
        return "Company" if doctype == "POS Profile" else None

    database = SimpleNamespace(
        exists=Mock(return_value=True),
        table_exists=Mock(return_value=True),
        get_value=Mock(side_effect=get_value),
    )

    def throw(message, error_type=None):
        raise (error_type or ValueError)(message)

    return SimpleNamespace(
        db=database,
        session=SimpleNamespace(user="pos-user"),
        has_permission=Mock(return_value=True),
        get_all=Mock(return_value=[]),
        get_cached_doc=Mock(return_value=Record(environment="TesteCF")),
        get_meta=Mock(return_value=SimpleNamespace(has_field=Mock(return_value=True))),
        throw=throw,
        PermissionError=PermissionError,
        ValidationError=ValueError,
    )


class PublicPOSIntegrationAPITests(unittest.TestCase):
    def setUp(self):
        self.translation_patcher = patch.object(v1, "_", side_effect=lambda message: message)
        self.translation_patcher.start()
        self.addCleanup(self.translation_patcher.stop)

    def test_api_is_versioned_and_exposed_from_app_package(self):
        self.assertEqual(v1.API_VERSION, 1)
        self.assertIs(public_api_package.v1, v1)

    def test_capabilities_expose_available_types_and_expiry_not_sequence_number(self):
        fake = fake_frappe()
        fake.get_all.return_value = [
            Record(ecf_type="31", next_number=12, last_number=99, expiry_date="2027-12-31"),
            Record(ecf_type="32", next_number=100, last_number=99, expiry_date="2027-12-31"),
        ]

        with (
            patch.object(v1, "frappe", fake),
            patch.object(v1, "_is_ecf_enabled", return_value=True),
            patch.object(v1, "getdate", side_effect=lambda value: value),
            patch.object(v1, "today", return_value="2026-01-01"),
        ):
            capabilities = v1.get_capabilities("Company")

        self.assertEqual(capabilities["api_version"], 1)
        self.assertEqual(capabilities["environment"], "TesteCF")
        self.assertEqual(capabilities["available_types"], ["31"])
        self.assertTrue(capabilities["type_options"][0]["available"])
        self.assertFalse(capabilities["type_options"][1]["available"])
        self.assertEqual(capabilities["type_options"][0]["expiry_date"], "2027-12-31")
        self.assertNotIn("next_number", str(capabilities))
        self.assertNotIn("last_number", str(capabilities))

    def test_capabilities_prioritize_earliest_expiring_sequence_without_sql_expression(self):
        fake = fake_frappe()
        fake.get_all.return_value = [
            Record(
                ecf_type="31",
                next_number=1,
                last_number=10,
                expiry_date=None,
                creation="2026-01-01 00:00:00",
            ),
            Record(
                ecf_type="31",
                next_number=2,
                last_number=10,
                expiry_date="2027-12-31",
                creation="2026-01-03 00:00:00",
            ),
            Record(
                ecf_type="31",
                next_number=3,
                last_number=10,
                expiry_date="2026-12-31",
                creation="2026-01-02 00:00:00",
            ),
        ]

        with (
            patch.object(v1, "frappe", fake),
            patch.object(v1, "_is_ecf_enabled", return_value=True),
            patch.object(v1, "getdate", side_effect=lambda value: value),
            patch.object(v1, "today", return_value="2026-01-01"),
        ):
            capabilities = v1.get_capabilities("Company")

        self.assertEqual(capabilities["type_options"][0]["expiry_date"], "2026-12-31")
        self.assertNotIn("order_by", fake.get_all.call_args.kwargs)

    def test_buyer_identity_policy_is_central_and_checks_rfce_boundary(self):
        self.assertTrue(v1.requires_buyer_tax_id("31", 0))
        self.assertTrue(v1.requires_buyer_tax_id("44", 0))
        self.assertFalse(v1.requires_buyer_tax_id("32", 249999.99))
        self.assertTrue(v1.requires_buyer_tax_id("32", 250000))

    def test_capabilities_reject_guest_and_a_pos_profile_from_another_company(self):
        fake = fake_frappe()
        fake.session.user = "Guest"
        with patch.object(v1, "frappe", fake), self.assertRaises(PermissionError):
            v1.get_capabilities("Company")

        fake = fake_frappe()
        fake.db.get_value.side_effect = lambda doctype, *args, **kwargs: (
            "Different Company" if doctype == "POS Profile" else None
        )
        with patch.object(v1, "frappe", fake), self.assertRaises(PermissionError):
            v1.get_capabilities("Company", pos_profile="Profile")

    def test_pos_invoice_rejects_unsupported_type_before_sequence_or_taxpayer_lookup(self):
        fake = fake_frappe()
        invoice = Record(doctype="Sales Invoice", company="Company", dgii_ecf_type="34", grand_total=100)

        with patch.object(v1, "frappe", fake), patch.object(v1, "_is_ecf_enabled", return_value=True):
            with self.assertRaisesRegex(ValueError, "POS sales can issue e-CF"):
                v1.prepare_pos_sales_invoice(invoice)

        fake.get_all.assert_not_called()

    def test_pos_invoice_requires_rnc_for_full_invoice_type(self):
        fake = fake_frappe()
        invoice = Record(doctype="Sales Invoice", company="Company", dgii_ecf_type="31", grand_total=100)

        with patch.object(v1, "frappe", fake), patch.object(v1, "_is_ecf_enabled", return_value=True), patch.object(
            v1, "_sequence_options", return_value=[{"ecf_type": "31", "available": True}]
        ):
            with self.assertRaisesRegex(ValueError, "requiere un RNC/Cédula"):
                v1.prepare_pos_sales_invoice(invoice)

    def test_pos_invoice_uses_central_sequence_and_identity_rules(self):
        fake = fake_frappe()
        invoice = Record(
            doctype="Sales Invoice",
            company="Company",
            pos_profile="Profile",
            is_pos=1,
            dgii_ecf_type="32",
            grand_total=249999,
            currency="DOP",
        )

        with patch.object(v1, "frappe", fake), patch.object(v1, "_is_ecf_enabled", return_value=True), patch.object(
            v1, "_sequence_options", return_value=[{"ecf_type": "32", "available": True}]
        ):
            result = v1.prepare_pos_sales_invoice(invoice)

        self.assertEqual(result["ecf_type"], "32")
        self.assertFalse(result["requires_buyer_tax_id"])
        self.assertEqual(invoice.dgii_ecf_type, "32")

    def test_before_submit_applies_ecf44_tax_exemption_then_payment_preparation(self):
        fake = fake_frappe()
        invoice = Record(
            dgii_ecf_type="44",
            taxes=[{"account_head": "ITBIS - Company", "tax_amount": 180}],
            calculate_taxes_and_totals=Mock(),
        )

        with (
            patch.object(v1, "frappe", fake),
            patch.object(
                v1,
                "prepare_pos_sales_invoice_payments",
            ) as prepare_payments,
            patch(
                "dgii_encf.dgii_encf.doctype.ecf_sequence.generation.apply_sales_invoice_ecf_44_exemption",
                return_value=True,
            ) as exempt,
        ):
            v1.prepare_sales_invoice_before_submit(invoice)

        exempt.assert_called_once_with(invoice)
        invoice.calculate_taxes_and_totals.assert_called_once_with()
        prepare_payments.assert_called_once_with(invoice, None)

    def test_before_submit_revalidates_selected_pos_type_and_buyer_identity(self):
        fake = fake_frappe()
        invoice = Record(
            is_pos=1,
            dgii_ecf_type="31",
            company="Company",
            pos_profile="Profile",
            tax_id="001234567",
            grand_total=100,
        )

        with (
            patch.object(v1, "frappe", fake),
            patch.object(v1, "prepare_pos_sales_invoice", return_value={"ecf_type": "31"}) as validate,
            patch.object(v1, "prepare_pos_sales_invoice_payments") as prepare_payments,
        ):
            v1.prepare_sales_invoice_before_submit(invoice)

        validate.assert_called_once_with(
            invoice, {"dgii_ecf_type": "31", "pos_profile": "Profile"}
        )
        prepare_payments.assert_called_once_with(invoice, None)

    def test_pos_payment_mapping_is_central_and_invalid_classification_blocks_submit(self):
        fake = fake_frappe()
        invoice = Record(
            is_pos=1,
            is_return=0,
            dgii_ecf_type="31",
            grand_total=100,
            outstanding_amount=100,
            payments=[Record(mode_of_payment="Bank", amount=100)],
            taxes=[],
        )

        with (
            patch.object(v1, "frappe", fake),
            patch.object(v1, "prepare_sales_invoice_payment_classifications") as prepare,
            patch(
                "dgii_encf.dgii_fiscal_reports.payment_entries.get_dgii_payment_methods_for_modes",
                return_value={"Bank": "Transferencia"},
            ),
            patch.object(v1, "_reconcile_pos_sales_invoice_outstanding"),
            patch.object(v1, "_ensure_pos_sales_invoice_base_outstanding"),
        ):
            v1.prepare_pos_sales_invoice_payments(invoice)
        self.assertEqual(invoice.payments[0]["dgii_encf_payment_method"], "Transferencia")
        prepare.assert_called_once_with(invoice)

        with (
            patch.object(v1, "frappe", fake),
            patch.object(v1, "prepare_sales_invoice_payment_classifications"),
            patch(
                "dgii_encf.dgii_fiscal_reports.payment_entries.get_dgii_payment_methods_for_modes",
                return_value={},
            ),
            self.assertRaisesRegex(ValueError, "Configure a valid DGII payment method"),
        ):
            v1.prepare_pos_sales_invoice_payments(invoice)

    def test_credit_note_preparation_uses_original_buyer_identity(self):
        fake = fake_frappe()
        return_invoice = Record(
            name="SINV-RETURN",
            is_return=1,
            return_against="SINV-ORIGINAL",
            company="Company",
            customer="Customer",
            tax_id="001-234-567",
            customer_name="Buyer Name",
            grand_total=-100,
            base_grand_total=-100,
        )
        original_ecf = Record(
            name="ECF-ORIGINAL",
            ecf_type="31",
            encf="E310000000001",
            issue_date="2026-01-01",
            grand_total=100,
            currency="DOP",
            buyer_rnc=None,
            buyer_foreign_id=None,
            buyer_name=None,
        )
        document = Record(ecf_type="34", sales_invoice=return_invoice.name)
        fake.get_cached_doc.return_value = return_invoice

        with patch.object(v1, "frappe", fake), patch.object(v1, "_get_ecf_for_invoice", return_value=original_ecf):
            v1.prepare_ecf_note_document(document)

        self.assertEqual(document.modified_ecf_document, original_ecf.name)
        self.assertEqual(document.buyer_rnc, "001234567")
        self.assertEqual(document.buyer_name, "Buyer Name")
        self.assertEqual(document.modification_code, v1.FULL_ANNULMENT_MODIFICATION_CODE)

    def test_credit_note_rejects_missing_required_original_buyer_identity(self):
        fake = fake_frappe()
        return_invoice = Record(
            name="SINV-RETURN",
            is_return=1,
            return_against="SINV-ORIGINAL",
            company="Company",
            customer="Customer",
            tax_id=None,
            customer_name="Buyer Name",
            grand_total=-100,
            base_grand_total=-100,
        )
        original_ecf = Record(
            name="ECF-ORIGINAL",
            ecf_type="31",
            encf="E310000000001",
            issue_date="2026-01-01",
            grand_total=100,
            currency="DOP",
            buyer_rnc=None,
            buyer_foreign_id=None,
            buyer_name="Buyer Name",
        )
        document = Record(ecf_type="34", sales_invoice=return_invoice.name)
        fake.get_cached_doc.return_value = return_invoice

        with (
            patch.object(v1, "frappe", fake),
            patch.object(v1, "_get_ecf_for_invoice", return_value=original_ecf),
            self.assertRaisesRegex(ValueError, "debe contener identificación fiscal"),
        ):
            v1.prepare_ecf_note_document(document)

    def test_sales_invoice_qr_uses_png_builder_after_signed_xml_validation(self):
        fake = fake_frappe()
        ecf = Record(
            name="ECF-TEST-1",
            signed_xml="/private/files/signed-ecf.xml",
            dgii_environment="TesteCF",
            ecf_type="31",
            encf="E310000000001",
            buyer_foreign_id=None,
            buyer_rnc="131234567",
            company="Company",
            issue_date="2026-01-01",
            grand_total=118,
            currency="DOP",
        )
        signed_file = SimpleNamespace(is_private=1, get_content=Mock(return_value=b"<ECF/>"))
        fake.get_all.return_value = [Record(name=ecf.name, dgii_status="Aceptado", track_id=None)]
        fake.get_doc = Mock(side_effect=[ecf, signed_file])
        fake.db.get_value.side_effect = lambda doctype, *args, **kwargs: {
            "File": "FILE-TEST-1",
            "Company": "001234567",
        }.get(doctype)

        print_data = {
            "ecf_type": "31",
            "issuer": {"tax_id": "001234567"},
            "buyer": {"tax_id": "131234567"},
            "encf": "E310000000001",
            "issue_date": "01-01-2026",
            "totals": {"MontoTotal": "118.00"},
            "signature_datetime": "01-01-2026 10:00:00",
            "security_code": "AbC123",
        }
        qr_url = "https://ecf.dgii.gov.do/testecf/ConsultaTimbre?ENCF=E310000000001"
        qr_data_uri = "data:image/png;base64,cG5n"

        with (
            patch.object(v1, "frappe", fake),
            patch.object(v1, "_has_doctype", return_value=True),
            patch.object(v1, "getdate", return_value=date(2026, 1, 1)),
            patch(
                "dgii_encf.dgii_encf.doctype.ecf_document.schema_validation.validate_ecf_xml"
            ) as validate_xml,
            patch(
                "dgii_encf.dgii_encf.doctype.ecf_document.signing.verify_xml_signature"
            ) as verify_signature,
            patch(
                "dgii_encf.dgii_encf.doctype.ecf_document.printing.extract_ecf_print_data",
                return_value=print_data,
            ),
            patch(
                "dgii_encf.dgii_encf.doctype.ecf_document.printing.build_dgii_qr_url",
                return_value=qr_url,
            ),
            patch(
                "dgii_encf.dgii_encf.doctype.ecf_document.printing._make_qr_png_data_uri",
                return_value=qr_data_uri,
            ) as make_qr,
        ):
            result = v1.get_sales_invoice_qr("SINV-TEST-1")

        validate_xml.assert_called_once_with(
            b"<ECF/>",
            "31",
            "E310000000001",
            expected_rnc_emisor="001234567",
            expected_rnc_comprador="131234567",
            expected_issue_date="01-01-2026",
            expected_total=118,
        )
        verify_signature.assert_called_once_with(b"<ECF/>")
        make_qr.assert_called_once_with(qr_url)
        self.assertEqual(
            result,
            {
                "qr_data_uri": qr_data_uri,
                "security_code": "AbC123",
                "signature_datetime": "01-01-2026 10:00:00",
            },
        )

    def test_sales_invoice_ecf_numbers_are_returned_in_one_profile_scoped_batch(self):
        fake = fake_frappe()
        fake.get_all.return_value = [
            Record(name="POS-INV-1", dgii_ecf_type="31", dgii_encf="E310000000001"),
            Record(name="POS-INV-2", dgii_ecf_type="", dgii_encf=""),
        ]

        with (
            patch.object(v1, "frappe", fake),
            patch.object(v1, "_assert_pos_profile_read_access") as assert_profile_access,
        ):
            result = v1.get_sales_invoice_ecf_numbers(
                ["POS-INV-1", "POS-INV-2", "POS-INV-1"], pos_profile="POS-TEST"
            )

        assert_profile_access.assert_called_once_with("POS-TEST")
        fake.get_all.assert_called_once_with(
            "Sales Invoice",
            filters={"name": ["in", ["POS-INV-1", "POS-INV-2"]], "pos_profile": "POS-TEST"},
            fields=["name", "dgii_ecf_type", "dgii_encf"],
            limit_page_length=100,
        )
        self.assertEqual(result, {"POS-INV-1": "E310000000001"})

    def test_sales_invoice_ecf_numbers_require_read_permission_without_pos_profile(self):
        fake = fake_frappe()
        fake.has_permission.return_value = False

        with (
            patch.object(v1, "frappe", fake),
            self.assertRaises(PermissionError),
        ):
            v1.get_sales_invoice_ecf_numbers(["POS-INV-1"])

        fake.get_all.assert_not_called()

    def test_sales_invoice_ecf_numbers_reject_more_than_one_page(self):
        fake = fake_frappe()

        with (
            patch.object(v1, "frappe", fake),
            self.assertRaisesRegex(ValueError, "At most 100 invoice names"),
        ):
            v1.get_sales_invoice_ecf_numbers([f"POS-INV-{index}" for index in range(101)])


if __name__ == "__main__":
    unittest.main()