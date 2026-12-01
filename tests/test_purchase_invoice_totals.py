import unittest

from dgii_encf.dgii_encf.doctype.ecf_document.purchase_invoice_totals import (
    calculate_purchase_invoice_itbis,
    validate_received_ecf_totals,
)


class ReceivedPurchaseInvoiceTotalTests(unittest.TestCase):
    def test_accepts_invoice_totals_matching_received_ecf(self):
        validate_received_ecf_totals("118.000", "18", "118.00", "18.00")

    def test_rejects_mismatched_invoice_total(self):
        with self.assertRaisesRegex(ValueError, "monto total del e-CF"):
            validate_received_ecf_totals("117.99", "18.00", "118.00", "18.00")

    def test_rejects_mismatched_invoice_itbis(self):
        with self.assertRaisesRegex(ValueError, "ITBIS total del e-CF"):
            validate_received_ecf_totals("118.00", "17.99", "118.00", "18.00")

    def test_calculates_only_itbis_tax_rows_and_excludes_withholdings(self):
        itbis = calculate_purchase_invoice_itbis(
            [
                {"account_head": "ITBIS Crédito Fiscal", "tax_amount": "18.00"},
                {"description": "ITBIS 16%", "tax_amount": "16.00"},
                {"account_head": "ISR", "tax_amount": "5.00"},
                {"description": "ITBIS retenido", "tax_amount": "-2.00"},
            ],
            "37.00",
        )

        self.assertEqual(itbis, "34.00")

    def test_falls_back_to_total_taxes_when_no_itbis_tax_row_is_identifiable(self):
        itbis = calculate_purchase_invoice_itbis(
            [{"description": "Impuestos varios", "tax_amount": "18.00"}],
            "18.00",
        )

        self.assertEqual(itbis, "18.00")

    def test_does_not_count_other_tax_types_as_itbis(self):
        itbis = calculate_purchase_invoice_itbis(
            [{"description": "Retención ISR", "tax_amount": "5.00"}],
            "5.00",
        )

        self.assertEqual(itbis, "0.00")


if __name__ == "__main__":
    unittest.main()