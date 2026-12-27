import unittest

from dgii_encf.dgii_encf.doctype.ecf_document.purchase_invoice_totals import (
    calculate_purchase_invoice_itbis,
    received_ecf_totals_differences,
    validate_received_ecf_totals,
)


class ReceivedPurchaseInvoiceTotalTests(unittest.TestCase):
    def test_accepts_invoice_totals_matching_received_ecf(self):
        validate_received_ecf_totals("118.000", "18", "118.00", "18.00")

    def test_accepts_mismatched_invoice_total_when_itbis_matches(self):
        validate_received_ecf_totals("117.99", "18.00", "118.00", "18.00")

    def test_accepts_mismatched_invoice_itbis(self):
        validate_received_ecf_totals("117.99", "17.99", "118.00", "18.00")

    def test_differences_are_informational_and_report_both_amounts(self):
        self.assertEqual(
            received_ecf_totals_differences("90", "17.99", "118", "18"),
            [("total", "90.00", "118.00"), ("ITBIS", "17.99", "18.00")],
        )

    def test_matching_amounts_and_unavailable_values_do_not_create_false_differences(self):
        self.assertEqual(received_ecf_totals_differences("118.001", "18", "118", "18.00"), [])
        self.assertEqual(received_ecf_totals_differences(None, "18", "118", "18"), [])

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

    def test_excludes_deduction_even_when_account_name_does_not_identify_withholding(self):
        self.assertEqual(
            calculate_purchase_invoice_itbis([
                {"account_head": "ITBIS", "tax_amount": "18.00"},
                {"account_head": "ITBIS", "tax_amount": "-18.00", "add_deduct_tax": "Deduct"},
            ]),
            "18.00",
        )

    def test_includes_itbis_charge_when_description_contains_retention(self):
        itbis = calculate_purchase_invoice_itbis(
            [
                {
                    "account_head": "ITBIS - Company",
                    "description": "Retención 100% ITBIS a Proveedor RST",
                    "tax_amount": "18.00",
                    "add_deduct_tax": "Add",
                },
                {
                    "account_head": "ITBIS retenido - Company",
                    "description": "ITBIS retenido",
                    "tax_amount": "18.00",
                    "add_deduct_tax": "Deduct",
                },
            ]
        )

        self.assertEqual(itbis, "18.00")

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

    def test_only_deduction_is_not_mistaken_for_invoice_itbis(self):
        self.assertEqual(
            calculate_purchase_invoice_itbis(
                [{"account_head": "ITBIS", "tax_amount": "-18", "add_deduct_tax": "Deduct"}], "-18"
            ),
            "0.00",
        )


if __name__ == "__main__":
    unittest.main()