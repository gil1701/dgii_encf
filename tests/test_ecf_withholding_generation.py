import unittest
from decimal import Decimal
from unittest.mock import patch

import frappe
from erpnext.accounts.doctype.tax_withholding_entry.tax_withholding_entry import SalesTaxWithholding
from lxml import etree

from dgii_encf.dgii_encf.doctype.ecf_document import ecf_document
from dgii_encf.dgii_encf.doctype.ecf_document.schema_validation import validate_ecf_xml
from dgii_encf.dgii_encf.doctype.ecf_document.signing import sign_xml
from dgii_encf.dgii_encf.doctype.ecf_document.xml_generation import build_ecf_xml
from dgii_encf.dgii_encf.doctype.ecf_sequence import generation
from dgii_encf.dgii_encf.doctype.ecf_sequence.tax_integration import (
    ecf_gross_totals,
    map_native_withholding_allocations,
    native_withholding_deduction_totals,
    native_withholding_type_for_tax_row,
)
from tests.test_ecf_generation import invoice_data, make_test_certificate, settings_data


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
            invoice["taxes"][0].update({
                "doctype": "Purchase Taxes and Charges",
                "tax_amount_after_discount_amount": "15.00",
                "base_tax_amount_after_discount_amount": "15.00",
            })
        else:
            invoice.update({"customer": "Customer-1", "dgii_ecf_type": ecf_type})
            invoice["taxes"][0].update({"doctype": "Sales Taxes and Charges"})
            invoice["taxes"][0].pop("category")
            invoice["taxes"][0].pop("add_deduct_tax")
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

    def test_sales_negative_actual_tax_survives_tax_row_mapping_and_restores_gross(self):
        invoice = self._invoice("Sales Invoice", "31")
        row = invoice["taxes"][0]
        row["charge_type"] = "Actual"
        mapped = ecf_document._tax_rows_mapping(
            {"taxes": [type("Row", (dict,), {"name": "withholding-1"})(row)]},
            {"Retenciones ISR - Company": "ISR"},
            "Sales Invoice",
        )

        self.assertIsNone(mapped[0]["category"])
        self.assertIsNone(mapped[0]["add_deduct_tax"])
        self.assertEqual(
            map_native_withholding_allocations(
                invoice["items"], mapped, invoice["item_wise_tax_details"], source_doctype="Sales Invoice"
            ),
            {"item-1": {"isr_withheld": Decimal("15.00"), "base_isr_withheld": Decimal("15.00")}},
        )
        self.assertEqual(
            ecf_gross_totals("221", "221", mapped, source_doctype="Sales Invoice")["grand_total"],
            Decimal("236.00"),
        )

    def test_source_total_does_not_confuse_incomplete_purchase_with_sale(self):
        sales = self._invoice("Sales Invoice", "31")
        purchase = self._invoice("Purchase Invoice", "41")
        purchase_row = purchase["taxes"][0]
        purchase_row.update({
            "tax_amount": "-15.00", "base_tax_amount": "-15.00",
            "tax_amount_after_discount_amount": "-15.00", "base_tax_amount_after_discount_amount": "-15.00",
        })
        for field in ("doctype", "parenttype", "category", "add_deduct_tax"):
            purchase_row.pop(field, None)

        with patch.object(frappe, "get_cached_doc", side_effect=self._cached_doc):
            with self.assertRaisesRegex(ValueError, "configurada como Deduct"):
                generation._source_total(purchase, "Purchase Invoice")
            self.assertEqual(generation._source_total(sales, "Sales Invoice"), Decimal("236.00"))
            purchase_row.update({"category": "Total", "add_deduct_tax": "Deduct"})
            self.assertEqual(generation._source_total(purchase, "Purchase Invoice"), Decimal("236.00"))

    def test_sales_negative_withholding_with_multiple_lines_and_foreign_currency(self):
        row = self._invoice("Sales Invoice", "31")["taxes"][0]
        row.update({"tax_amount_after_discount_amount": "-10", "base_tax_amount_after_discount_amount": "-500"})
        details = [
            {"item_row": "item-1", "tax_row": "withholding-1", "amount": "-200"},
            {"item_row": "item-2", "tax_row": "withholding-1", "amount": "-300"},
        ]
        allocations = map_native_withholding_allocations(
            [{"name": "item-1"}, {"name": "item-2"}], [row], details, 50, source_doctype="Sales Invoice"
        )
        self.assertEqual(allocations["item-1"]["itbis_withheld"], Decimal("4.00"))
        self.assertEqual(allocations["item-2"]["base_itbis_withheld"], Decimal("300.00"))
        self.assertEqual(ecf_gross_totals("221", "11050", [row], 50, source_doctype="Sales Invoice"), {
            "grand_total": Decimal("231.00"), "base_grand_total": Decimal("11550.00")
        })

    def test_sales_deductions_flow_to_signed_valid_ecf_xml(self):
        rows = [
            {
                "source_row_name": "ret-itbis", "account_head": "ITBIS retenido",
                "tax_amount_after_discount_amount": "-10", "base_tax_amount_after_discount_amount": "-10",
                "is_tax_withholding_account": 1, "dgii_withholding_type": "ITBIS",
            },
            {
                "source_row_name": "ret-isr", "account_head": "ISR retenido",
                "tax_amount_after_discount_amount": "-5", "base_tax_amount_after_discount_amount": "-5",
                "is_tax_withholding_account": 1, "dgii_withholding_type": "ISR",
            },
        ]
        details = [
            {"item_row": "item-1", "tax_row": "ret-itbis", "amount": "-10"},
            {"item_row": "item-1", "tax_row": "ret-isr", "amount": "-5"},
        ]
        allocations = map_native_withholding_allocations(
            [{"name": "item-1"}], rows, details, source_doctype="Sales Invoice"
        )
        gross = ecf_gross_totals("221", "221", rows, source_doctype="Sales Invoice")
        invoice = invoice_data("31")
        invoice.update({
            "grand_total": str(gross["grand_total"]),
            "base_grand_total": str(gross["base_grand_total"]),
            "outstanding_amount": "221",
            "conversion_rate": "1",
        })
        invoice["taxes"].extend(rows)
        invoice["items"][0].update(allocations["item-1"])

        certificate, password = make_test_certificate()
        signed = sign_xml(build_ecf_xml(invoice, settings_data()), certificate, password)
        validate_ecf_xml(signed, "31", "E310000000001")
        root = etree.fromstring(signed)
        self.assertEqual(root.findtext("./Encabezado/Totales/MontoTotal"), "236.00")
        self.assertEqual(root.findtext("./Encabezado/Totales/ValorPagar"), "221.00")
        self.assertEqual(root.findtext("./Encabezado/Totales/TotalITBISRetenido"), "10.00")
        self.assertEqual(root.findtext("./Encabezado/Totales/TotalISRRetencion"), "5.00")
        self.assertEqual(root.findtext("./DetallesItems/Item/Retencion/MontoISRRetenido"), "5.00")

    def test_purchase_xml_rejects_negative_withholding_without_purchase_fields(self):
        invoice = invoice_data("41")
        invoice["source_doctype"] = "Purchase Invoice"
        invoice["taxes"].append({
            "account_head": "ISR retenido", "dgii_withholding_type": "ISR",
            "tax_amount": "-15.00", "base_tax_amount": "-15.00",
        })

        with self.assertRaisesRegex(ValueError, "configurada como Deduct"):
            build_ecf_xml(invoice, settings_data())

    def test_positive_sales_withholding_is_not_a_deduction(self):
        invoice = self._invoice("Sales Invoice", "31")
        invoice["taxes"][0].update({
            "tax_amount_after_discount_amount": "15.00",
            "base_tax_amount_after_discount_amount": "15.00",
        })
        with patch.object(generation.frappe, "get_cached_doc", side_effect=self._cached_doc):
            with self.assertRaisesRegex(ValueError, "no es una deducción"):
                generation._source_total(invoice, "Sales Invoice")
        with self.assertRaisesRegex(ValueError, "no es una deducción"):
            native_withholding_deduction_totals(invoice["taxes"], source_doctype="Sales Invoice")
        transient_row = {**invoice["taxes"][0], "category": "Total", "add_deduct_tax": "Add"}
        with self.assertRaises(ValueError):
            native_withholding_deduction_totals([transient_row])

    def test_native_sales_controller_creates_a_positive_addition_not_a_deduction(self):
        class Invoice(frappe._dict):
            def precision(self, *args):
                return 2

            def append(self, field, values):
                row = frappe._dict(values)
                self[field].append(row)
                return row

            def calculate_taxes_and_totals(self):
                self.recalculated = True

        invoice = Invoice({
            "name": "INV-1", "customer": "Customer-1", "cost_center": "Cost Center",
            "conversion_rate": 1, "taxes": [], "items": [],
            "tax_withholding_entries": [frappe._dict({
                "withholding_name": "INV-1", "tax_withholding_category": "ISR Category",
                "withholding_amount": 15,
            })],
        })
        controller = SalesTaxWithholding(invoice)
        controller.category_details = {
            "ISR Category": frappe._dict({"account_head": "Retenciones ISR - Company"})
        }
        with patch.object(frappe, "get_system_settings", return_value="Banker's Rounding (legacy)"):
            controller.update_tax_rows()
        row = invoice.taxes[0]
        self.assertTrue(invoice.recalculated)
        self.assertEqual((row.tax_amount, row.category, row.add_deduct_tax), (15, "Total", "Add"))
        persisted_row = {
            "doctype": "Sales Taxes and Charges", "account_head": row.account_head,
            "is_tax_withholding_account": row.is_tax_withholding_account,
            "tax_amount": row.tax_amount, "dgii_withholding_type": "ISR",
        }
        with self.assertRaisesRegex(ValueError, "no es una deducción"):
            native_withholding_deduction_totals([persisted_row], source_doctype="Sales Invoice")

    def test_sales_itbis_account_classification_uses_negative_sales_amount(self):
        row = {
            "account_head": "ITBIS retenido - Company",
            "tax_amount": "-10",
            "base_tax_amount": "-10",
        }
        self.assertEqual(native_withholding_type_for_tax_row(row, {}, "Sales Invoice"), "ITBIS")
        self.assertEqual(native_withholding_type_for_tax_row({**row, "tax_amount": "10"}, {}, "Sales Invoice"), "")

    def test_sales_multiple_items_require_consistent_native_allocation(self):
        row = self._invoice("Sales Invoice", "31")["taxes"][0]
        items = [{"name": "item-1"}, {"name": "item-2"}]
        with self.assertRaisesRegex(ValueError, "no se distribuirá entre varias líneas"):
            map_native_withholding_allocations(items, [row], [], source_doctype="Sales Invoice")
        with self.assertRaisesRegex(ValueError, "no coincide con el importe"):
            map_native_withholding_allocations(
                items, [row], [{"item_row": "item-1", "tax_row": "withholding-1", "amount": "-14"}],
                source_doctype="Sales Invoice",
            )

    def test_partial_or_inconsistent_sales_metadata_is_not_treated_as_a_deduction(self):
        row = self._invoice("Sales Invoice", "31")["taxes"][0]
        for changes in (
            {"category": "Total"},
            {"add_deduct_tax": "Add"},
            {"base_tax_amount_after_discount_amount": "15"},
        ):
            with self.subTest(changes=changes):
                with self.assertRaises(ValueError):
                    native_withholding_deduction_totals([{**row, **changes}], source_doctype="Sales Invoice")

    def test_purchase_missing_deduction_metadata_is_still_rejected(self):
        row = self._invoice("Purchase Invoice", "41")["taxes"][0]
        row.pop("category")
        row.pop("add_deduct_tax")
        row["tax_amount_after_discount_amount"] = "-15"
        row["base_tax_amount_after_discount_amount"] = "-15"
        with self.assertRaisesRegex(ValueError, "configurada como Deduct"):
            native_withholding_deduction_totals([row])


if __name__ == "__main__":
    unittest.main()