import unittest
from decimal import Decimal

from dgii_encf.dgii_encf.doctype.ecf_document.validation import (
    calculate_invoice_balance_after_notes,
    validate_sales_invoice_ecf_type,
)


class SalesInvoiceECFTypeTests(unittest.TestCase):
    def test_credit_note_only_allows_type_34(self):
        self.assertEqual(validate_sales_invoice_ecf_type("34", 1, 0), "34")
        with self.assertRaisesRegex(ValueError, "solo puede usar.*34"):
            validate_sales_invoice_ecf_type("31", 1, 0)

    def test_type_34_is_rejected_for_non_credit_invoices(self):
        with self.assertRaisesRegex(ValueError, "e-CF 34 solo se permite"):
            validate_sales_invoice_ecf_type("34", 0, 0)

    def test_debit_note_only_allows_type_33(self):
        self.assertEqual(validate_sales_invoice_ecf_type("33", 0, 1), "33")
        with self.assertRaisesRegex(ValueError, "solo puede usar.*33"):
            validate_sales_invoice_ecf_type("31", 0, 1)

    def test_ordinary_invoice_keeps_supported_regular_types(self):
        self.assertEqual(validate_sales_invoice_ecf_type("31", 0, 0), "31")
        self.assertIsNone(validate_sales_invoice_ecf_type("", 0, 0))
        with self.assertRaisesRegex(ValueError, "Tipo de e-CF no soportado"):
            validate_sales_invoice_ecf_type("99", 0, 0)


class InvoiceBalanceAfterNotesTests(unittest.TestCase):
    def test_balance_subtracts_credit_notes_and_adds_debit_notes(self):
        balance = calculate_invoice_balance_after_notes(
            "10000.00",
            [
                {"ecf_type": "34", "grand_total": "5000.00"},
                {"ecf_type": "33", "grand_total": "750.00"},
                ("34", "250.00"),
            ],
        )

        self.assertEqual(balance, Decimal("5500.00"))

    def test_balance_does_not_go_below_zero(self):
        balance = calculate_invoice_balance_after_notes(
            "100.00", [{"ecf_type": "34", "grand_total": "125.00"}]
        )

        self.assertEqual(balance, Decimal("0.00"))


if __name__ == "__main__":
    unittest.main()