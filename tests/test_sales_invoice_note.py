import unittest

from dgii_encf.dgii_encf.doctype.ecf_document.validation import (
    validate_sales_invoice_note_fields,
)


class SalesInvoiceNoteFieldTests(unittest.TestCase):
    def test_accepts_credit_and_debit_note_codes_and_normalizes_the_reason(self):
        self.assertEqual(
            validate_sales_invoice_note_fields(
                "33", "3 - Corrige los montos del NCF modificado", "  Ajuste de débito  "
            ),
            ("3", "Ajuste de débito"),
        )
        self.assertEqual(
            validate_sales_invoice_note_fields("34", "1 - Anula el NCF modificado", "Anulación"),
            ("1", "Anulación"),
        )

    def test_requires_modification_code_and_reason_for_both_note_types(self):
        for ecf_type in ("33", "34"):
            with self.subTest(ecf_type=ecf_type):
                with self.assertRaisesRegex(ValueError, "código de modificación"):
                    validate_sales_invoice_note_fields(ecf_type, "", "Motivo")
                with self.assertRaisesRegex(ValueError, "razón de modificación"):
                    validate_sales_invoice_note_fields(ecf_type, "3", "  ")

    def test_debit_note_only_allows_code_three(self):
        for code in ("1", "2", "4"):
            with self.subTest(code=code):
                with self.assertRaisesRegex(ValueError, "e-CF 33 solo admite"):
                    validate_sales_invoice_note_fields("33", code, "Ajuste")

    def test_credit_note_only_allows_codes_one_through_three(self):
        with self.assertRaisesRegex(ValueError, "e-CF 34 requiere"):
            validate_sales_invoice_note_fields("34", "4", "Ajuste")

    def test_rejects_reasons_longer_than_ninety_characters(self):
        with self.assertRaisesRegex(ValueError, "90 caracteres"):
            validate_sales_invoice_note_fields("34", "3", "x" * 91)

    def test_regular_sales_invoices_are_not_changed(self):
        self.assertIsNone(validate_sales_invoice_note_fields("31", None, None))


if __name__ == "__main__":
    unittest.main()