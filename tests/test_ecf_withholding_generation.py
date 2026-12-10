import unittest
from decimal import Decimal
from unittest.mock import patch

from dgii_encf.dgii_encf.doctype.ecf_document import ecf_document
from dgii_encf.dgii_encf.doctype.ecf_sequence import generation


class SourceDocument(dict):
    __getattr__ = dict.__getitem__


class ECFWithholdingGenerationTests(unittest.TestCase):
    def setUp(self):
        self.settings = {}
        self.category = {
            "dgii_withholding_type": "ISR",
            "accounts": [{"account": "Retenciones ISR - Company"}],
        }

    def _cached_doc(self, doctype, name):
        if doctype == "ECF Settings":
            return self.settings
        if doctype in {"Customer", "Supplier"}:
            return {"tax_withholding_category": None}
        if doctype == "Tax Withholding Category":
            return self.category
        raise AssertionError(f"Unexpected document lookup: {doctype} {name}")

    def _invoice(self, doctype, ecf_type):
        invoice = {
            "company": "Company",
            "grand_total": "221.00",
            "base_grand_total": "221.00",
            "conversion_rate": "1.0000",
            "items": [
                {
                    "name": "item-1",
                    "item_code": "ITEM-1",
                    "tax_withholding_category": "ISR Category",
                }
            ],
            "taxes": [
                {
                    "name": "withholding-1",
                    "account_head": "Retenciones ISR - Company",
                    "tax_amount_after_discount_amount": "-15.00",
                    "base_tax_amount_after_discount_amount": "-15.00",
                    "category": "Total",
                    "add_deduct_tax": "Deduct",
                    "is_tax_withholding_account": 1,
                    "dgii_withholding_type": "ITBIS",
                }
            ],
            "item_wise_tax_details": [
                {
                    "item_row": "item-1",
                    "tax_row": "withholding-1",
                    "amount": "-15.00",
                }
            ],
        }
        if doctype == "Purchase Invoice":
            invoice.update({"supplier": "Supplier-1", "dgii_generate_ecf_type": ecf_type})
        else:
            invoice.update({"customer": "Customer-1", "dgii_ecf_type": ecf_type})
        return SourceDocument(invoice)

    def test_sales_and_purchase_native_categories_restore_gross_before_sequence_reservation(self):
        with patch.object(generation.frappe, "get_cached_doc", side_effect=self._cached_doc):
            sales_total = generation._source_total(self._invoice("Sales Invoice", "31"), "Sales Invoice")
            purchase_total = generation._source_total(
                self._invoice("Purchase Invoice", "41"), "Purchase Invoice"
            )

        self.assertEqual(sales_total, Decimal("236.00"))
        self.assertEqual(purchase_total, Decimal("236.00"))

    def test_xml_mapping_prefers_native_category_over_legacy_tax_row_snapshot(self):
        withholding_type = ecf_document._tax_row_withholding_type(
            {
                "account_head": "Retenciones ISR - Company",
                "dgii_withholding_type": "ITBIS",
            },
            {"Retenciones ISR - Company": "ISR"},
        )

        self.assertEqual(withholding_type, "ISR")

    def test_sales_type_without_retention_block_fails_before_sequence_reservation(self):
        invoice = self._invoice("Sales Invoice", "32")

        with (
            patch.object(generation.frappe, "get_cached_doc", side_effect=self._cached_doc),
            self.assertRaisesRegex(ValueError, "El e-CF 32 no admite las retenciones"),
        ):
            generation._source_total(invoice, "Sales Invoice")


if __name__ == "__main__":
    unittest.main()