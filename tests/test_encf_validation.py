import unittest

from dgii_encf.dgii_encf.doctype.ecf_document.validation import (
    can_reuse_amended_ecf,
    generate_encf,
    normalize_sequence_number,
    validate_ecf_type,
    validate_ecf41_supplier_registration,
    validate_encf,
    validate_purchase_ecf_details,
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

    def test_supplier_ecf_may_be_omitted_for_unregistered_supplier(self):
        validate_supplier_encf_requirement("31", None, True)

    def test_supplier_ecf_is_not_required_when_no_type_is_selected(self):
        validate_supplier_encf_requirement(None, None, False)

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