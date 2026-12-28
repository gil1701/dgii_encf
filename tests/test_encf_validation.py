import unittest

from dgii_encf.dgii_encf.doctype.ecf_document.validation import (
    can_reuse_amended_ecf,
    get_purchase_invoice_ecf_duplicate_exclusions,
    get_received_ecf_validation_invoice_name,
    is_verified_amended_purchase_invoice,
    generate_encf,
    normalize_sequence_number,
    received_ecf_link_belongs_to_invoice,
    validate_ecf_type,
    validate_ecf41_supplier_registration,
    validate_purchase_invoice_generated_ecf_type,
    validate_encf,
    validate_purchase_ecf_details,
    validate_received_document_for_purchase_invoice,
    validate_received_ecf_deletion,
    validate_supplier_encf_requirement,
)


class ECFValidationTests(unittest.TestCase):
    def test_accepts_supported_ecf_types(self):
        for ecf_type in ("31", "32", "33", "34", "41", "43", "44", "45", "46", "47"):
            with self.subTest(ecf_type=ecf_type):
                self.assertEqual(validate_ecf_type(ecf_type), ecf_type)

    def test_rejects_unsupported_ecf_type(self):
        with self.assertRaises(ValueError):
            validate_ecf_type("35")

    def test_accepts_well_formed_encf(self):
        self.assertEqual(validate_encf("E310000000001", "31"), "E310000000001")

    def test_generates_encf_with_ten_digit_sequence(self):
        self.assertEqual(generate_encf("31", 1), "E310000000001")
        self.assertEqual(generate_encf("32", 9_999_999_999), "E329999999999")
        self.assertEqual(generate_encf("31", "0000000001"), "E310000000001")

    def test_rejects_sequence_outside_ten_digit_positive_range(self):
        for sequence_number in (0, -1, 10_000_000_000, True, "1.5"):
            with self.subTest(sequence_number=sequence_number), self.assertRaises(ValueError):
                generate_encf("31", sequence_number)

    def test_rejects_unsupported_type_when_generating_encf(self):
        with self.assertRaises(ValueError):
            generate_encf("35", 1)

    def test_normalizes_sequence_numbers_to_ten_digits(self):
        self.assertEqual(normalize_sequence_number("1"), "0000000001")
        self.assertEqual(normalize_sequence_number("9999999999"), "9999999999")

    def test_rejects_invalid_sequence_values(self):
        for value in (None, True, 0, "-1", "10000000000", "1.5", "１２"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                normalize_sequence_number(value)

    def test_rejects_wrong_length_or_prefix(self):
        for encf in ("E31000000001", "E3100000000001", "A310000000001", "E3A0000000001"):
            with self.subTest(encf=encf):
                with self.assertRaises(ValueError):
                    validate_encf(encf)

    def test_rejects_type_mismatch(self):
        with self.assertRaises(ValueError):
            validate_encf("E320000000001", "31")

    def test_rejects_non_string_encf(self):
        with self.assertRaises(ValueError):
            validate_encf(None)

    def test_validates_supplier_ecf_and_infers_type_from_encf(self):
        self.assertEqual(
            validate_purchase_ecf_details(None, " E310000000001 "),
            ("31", "E310000000001"),
        )

    def test_validates_supplier_ecf_type_when_provided(self):
        self.assertEqual(
            validate_purchase_ecf_details("32", "E320000000001"),
            ("32", "E320000000001"),
        )

    def test_rejects_supplier_ecf_type_mismatch(self):
        with self.assertRaises(ValueError):
            validate_purchase_ecf_details("31", "E320000000001")

    def test_allows_purchase_invoice_without_supplier_ecf_details(self):
        self.assertEqual(validate_purchase_ecf_details(None, None), (None, None))

    def test_supplier_ecf_is_required_for_registered_supplier_when_type_is_selected(self):
        with self.assertRaisesRegex(ValueError, "e-NCF del proveedor"):
            validate_supplier_encf_requirement("31", None, False)

    def test_unregistered_supplier_cannot_be_associated_with_supplier_ecf(self):
        for ecf_type, encf, received_document in (
            ("31", None, None),
            ("31", "E310000000001", None),
            (None, "E310000000001", None),
            (None, None, "ECF-RECEIVED-001"),
        ):
            with self.subTest(ecf_type=ecf_type, encf=encf), self.assertRaisesRegex(
                ValueError, "no registrado.*e-CF"
            ):
                validate_supplier_encf_requirement(ecf_type, encf, True, received_document)

    def test_unregistered_supplier_can_only_generate_ecf41_from_purchase_invoice(self):
        self.assertEqual(validate_purchase_invoice_generated_ecf_type("41", True), "41")
        self.assertIsNone(validate_purchase_invoice_generated_ecf_type(None, True))
        for ecf_type in ("31", "43", "47"):
            with self.subTest(ecf_type=ecf_type), self.assertRaises(ValueError):
                validate_purchase_invoice_generated_ecf_type(ecf_type, True)

    def test_ecf41_requires_an_unregistered_supplier_and_ecf47_remains_supported(self):
        with self.assertRaisesRegex(ValueError, "no registrado en DGII"):
            validate_purchase_invoice_generated_ecf_type("41", False)
        self.assertEqual(validate_purchase_invoice_generated_ecf_type("47", False), "47")

    def test_supplier_ecf_is_not_required_when_no_type_is_selected(self):
        validate_supplier_encf_requirement(None, None, False)

    def test_received_ecf_can_remain_linked_when_editing_same_purchase_invoice(self):
        validate_received_document_for_purchase_invoice(
            {
                "document_kind": "e-CF recibido",
                "acknowledgement_status": "Recibido",
                "company": "Company A",
                "rnc_emisor": "101010101",
                "supplier": "Supplier A",
                "ecf_type": "31",
                "encf": "E310000000001",
                "purchase_invoice": "PINV-0001",
            },
            "Company A",
            "Supplier A",
            "101010101",
            "31",
            "E310000000001",
            "PINV-0001",
        )

    def test_existing_purchase_invoice_link_is_preserved_when_reverse_link_is_stale(self):
        validate_received_document_for_purchase_invoice(
            {
                "name": "ECF-RECEIVED-1",
                "document_kind": "e-CF recibido",
                "acknowledgement_status": "Recibido",
                "company": "Company A",
                "rnc_emisor": "101010101",
                "supplier": "Supplier A",
                "ecf_type": "31",
                "encf": "E310000000001",
                "purchase_invoice": "PINV-OLD",
            },
            "Company A",
            "Supplier A",
            "101010101",
            "31",
            "E310000000001",
            "PINV-0001",
            existing_invoice_received_document="ECF-RECEIVED-1",
        )

    def test_amended_purchase_invoice_can_inherit_received_ecf_from_original(self):
        validate_received_document_for_purchase_invoice(
            {
                "document_kind": "e-CF recibido",
                "acknowledgement_status": "Recibido",
                "company": "Company A",
                "rnc_emisor": "101010101",
                "supplier": "Supplier A",
                "ecf_type": "31",
                "encf": "E310000000001",
                "purchase_invoice": "PINV-0001",
            },
            "Company A",
            "Supplier A",
            "101010101",
            "31",
            "E310000000001",
            "PINV-0002",
            amended_from="PINV-0001",
        )

    def test_amended_purchase_invoice_can_reuse_ecf_when_reverse_link_is_stale(self):
        validate_received_document_for_purchase_invoice(
            {
                "name": "ECF-RECEIVED-1",
                "document_kind": "e-CF recibido",
                "acknowledgement_status": "Recibido",
                "company": "Company A",
                "rnc_emisor": "101010101",
                "supplier": "Supplier A",
                "ecf_type": "31",
                "encf": "E310000000001",
                "purchase_invoice": "PINV-OLD",
            },
            "Company A",
            "Supplier A",
            "101010101",
            "31",
            "E310000000001",
            "PINV-AMENDED",
            amended_from="PINV-VERIFIED-SOURCE",
        )

    def test_amended_invoice_uses_source_name_with_legacy_validation_signature(self):
        received = {
            "document_kind": "e-CF recibido",
            "acknowledgement_status": "Recibido",
            "company": "Company A",
            "rnc_emisor": "101010101",
            "supplier": "Supplier A",
            "ecf_type": "31",
            "encf": "E310000000001",
            "purchase_invoice": "PINV-0001",
        }
        validation_invoice_name = get_received_ecf_validation_invoice_name(
            "new-purchase-invoice", received, verified_amended_from="PINV-0001"
        )

        self.assertEqual(validation_invoice_name, "PINV-0001")
        validate_received_document_for_purchase_invoice(
            received,
            "Company A",
            "Supplier A",
            "101010101",
            "31",
            "E310000000001",
            validation_invoice_name,
        )

    def test_amended_source_is_excluded_from_e_ncf_duplicate_check(self):
        self.assertEqual(
            get_purchase_invoice_ecf_duplicate_exclusions(
                "new-purchase-invoice", "PINV-0001"
            ),
            ["new-purchase-invoice", "PINV-0001"],
        )

    def test_amended_invoice_source_is_verified_by_received_document_reverse_link(self):
        source_invoice = {
            "name": "PINV-0001",
            "docstatus": 2,
            "company": "Company A",
            "supplier": "Supplier A",
            "dgii_received_document": None,
        }

        self.assertTrue(
            is_verified_amended_purchase_invoice(
                source_invoice,
                "Company A",
                "Supplier A",
                "ECF-RECEIVED-1",
                "PINV-0001",
            )
        )

    def test_amended_invoice_source_requires_matching_cancelled_invoice_details(self):
        source_invoice = {
            "name": "PINV-0001",
            "docstatus": 2,
            "company": "Company A",
            "supplier": "Supplier A",
            "dgii_received_document": None,
        }

        self.assertFalse(
            is_verified_amended_purchase_invoice(
                source_invoice,
                "Company A",
                "Supplier A",
                "ECF-RECEIVED-1",
                "PINV-OTHER",
            )
        )
        self.assertFalse(
            is_verified_amended_purchase_invoice(
                {**source_invoice, "docstatus": 1},
                "Company A",
                "Supplier A",
                "ECF-RECEIVED-1",
                "PINV-0001",
            )
        )

    def test_cancelled_purchase_invoice_only_owns_its_matching_received_ecf_link(self):
        self.assertTrue(received_ecf_link_belongs_to_invoice("PINV-0001", "PINV-0001"))
        self.assertTrue(received_ecf_link_belongs_to_invoice(" PINV-0001 ", "PINV-0001"))
        self.assertFalse(received_ecf_link_belongs_to_invoice("PINV-0001", "PINV-0002"))
        self.assertFalse(received_ecf_link_belongs_to_invoice("PINV-0001", None))

    def test_received_ecf_may_be_deleted_before_commercial_approval(self):
        validate_received_ecf_deletion(
            {
                "document_kind": "e-CF recibido",
                "commercial_status": None,
                "commercial_approval_file": None,
                "dgii_approval_submission_status": None,
                "supplier_approval_delivery_status": None,
            }
        )

    def test_received_ecf_deletion_is_blocked_after_any_commercial_decision_or_send(self):
        for fieldname, value in (
            ("document_kind", "Aprobación comercial"),
            ("commercial_status", "Aceptado"),
            ("commercial_status", "Rechazado"),
            ("commercial_approval_file", "/private/files/ACECF.xml"),
            ("dgii_approval_submission_status", "Envío incierto"),
            ("supplier_approval_delivery_status", "ARECF recibido"),
        ):
            with self.subTest(fieldname=fieldname, value=value), self.assertRaises(ValueError):
                validate_received_ecf_deletion(
                    {
                        "document_kind": "e-CF recibido",
                        fieldname: value,
                    }
                )

    def test_received_ecf_remains_reserved_for_an_unrelated_purchase_invoice(self):
        with self.assertRaisesRegex(ValueError, "asociado a otra factura"):
            validate_received_document_for_purchase_invoice(
                {
                    "document_kind": "e-CF recibido",
                    "acknowledgement_status": "Recibido",
                    "company": "Company A",
                    "rnc_emisor": "101010101",
                    "supplier": "Supplier A",
                    "ecf_type": "31",
                    "encf": "E310000000001",
                    "purchase_invoice": "PINV-0001",
                },
                "Company A",
                "Supplier A",
                "101010101",
                "31",
                "E310000000001",
                "PINV-0002",
            )

    def test_type_41_requires_supplier_marked_not_registered(self):
        with self.assertRaisesRegex(ValueError, "no registrado en DGII"):
            validate_ecf41_supplier_registration(False)
        validate_ecf41_supplier_registration(True)

    def test_amended_invoice_can_reuse_reserved_unsigned_unsubmitted_ecf(self):
        self.assertTrue(
            can_reuse_amended_ecf(
                {
                    "ecf_type": "41",
                    "generated_xml": "/private/unsigned.xml",
                    "signed_xml": None,
                    "submission_xml": None,
                    "dgii_status": "No enviado",
                    "track_id": None,
                },
                "41",
            )
        )

    def test_amended_invoice_does_not_reuse_signed_or_transmitted_ecf(self):
        for document in (
            {"ecf_type": "41", "signed_xml": "/private/signed.xml", "dgii_status": "No enviado"},
            {"ecf_type": "41", "dgii_status": "Envío incierto", "track_id": "track"},
        ):
            with self.subTest(document=document), self.assertRaisesRegex(ValueError, "no se reutilizará"):
                can_reuse_amended_ecf(document, "41")

    def test_amended_invoice_with_different_ecf_type_does_not_reuse_previous_number(self):
        self.assertFalse(
            can_reuse_amended_ecf(
                {"ecf_type": "41", "dgii_status": "No enviado"},
                "47",
            )
        )


if __name__ == "__main__":
    unittest.main()