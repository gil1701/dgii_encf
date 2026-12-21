import ast
import unittest
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from dgii_encf.dgii_encf.doctype.ecf_sequence import tax_integration

from dgii_encf.dgii_encf.doctype.ecf_sequence.tax_integration import (
    ecf_gross_totals,
    map_native_withholding_allocations,
    native_withholding_deduction_totals,
    purchase_ecf_gross_totals,
)


def load_production_functions(relative_path, names, namespace=None):
    path = Path(__file__).resolve().parents[1] / relative_path
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    functions = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in names]
    module = ast.Module(body=functions, type_ignores=[])
    namespace = dict(namespace or {})
    exec(compile(module, str(path), "exec"), namespace)
    return namespace


class Row(dict):
    __getattr__ = dict.__getitem__


class Invoice:
    def __init__(self, **values):
        self.__dict__.update(values)

    def get(self, field, default=None):
        return getattr(self, field, default)


class WithholdingOriginTests(unittest.TestCase):
    def setUp(self):
        self.row = {
            "name": "ret-1",
            "account_head": "ISR retenido",
            "dgii_withholding_type": "ISR",
            "tax_amount": "-15",
            "base_tax_amount": "-15",
        }

    def test_purchase_wrapper_rejects_negative_row_without_purchase_metadata(self):
        with self.assertRaisesRegex(ValueError, "configurada como Deduct"):
            purchase_ecf_gross_totals("221", "221", [self.row])

    def test_ambiguous_negative_row_without_origin_is_not_assumed_to_be_sales(self):
        with self.assertRaises(ValueError):
            native_withholding_deduction_totals([self.row])

    def test_explicit_origin_controls_both_totals_and_allocations(self):
        with self.assertRaises(ValueError):
            ecf_gross_totals("221", "221", [self.row], source_doctype="Purchase Invoice")
        with self.assertRaises(ValueError):
            map_native_withholding_allocations(
                [{"name": "item-1"}], [self.row], [], source_doctype="Purchase Invoice"
            )
        self.assertEqual(
            ecf_gross_totals("221", "221", [self.row], source_doctype="Sales Invoice")["grand_total"],
            Decimal("236.00"),
        )
        self.assertEqual(
            map_native_withholding_allocations(
                [{"name": "item-1"}], [self.row], [], source_doctype="Sales Invoice"
            )["item-1"]["isr_withheld"],
            Decimal("15.00"),
        )

    def test_origin_conflicting_with_row_metadata_is_rejected(self):
        for metadata in (
            {"doctype": "Purchase Taxes and Charges"},
            {"parenttype": "Purchase Invoice"},
        ):
            with self.subTest(metadata=metadata), self.assertRaises(ValueError):
                native_withholding_deduction_totals(
                    [{**self.row, **metadata}], source_doctype="Sales Invoice"
                )

    def test_valid_purchase_deduction_is_preserved(self):
        row = {**self.row, "category": "Total", "add_deduct_tax": "Deduct"}
        self.assertEqual(
            purchase_ecf_gross_totals("221", "221", [row])["grand_total"],
            Decimal("236.00"),
        )

    def test_purchase_mapping_tolerates_missing_base_outstanding_amount(self):
        supplier = Row(
            supplier_primary_address=None,
            supplier_name="Supplier",
            tax_id="00123456789",
        )
        functions = load_production_functions(
            "dgii_encf/dgii_encf/doctype/ecf_document/ecf_document.py",
            {"_purchase_invoice_mapping"},
            {
                "frappe": SimpleNamespace(get_cached_doc=lambda *_: supplier),
                "_issuer_mapping": lambda *_: (
                    SimpleNamespace(
                        tax_id="00112226261",
                        company_name="Company",
                        name="Company",
                        default_currency="DOP",
                    ),
                    "",
                ),
                "_address_text": lambda *_: "",
                "_address_country": lambda *_: "",
                "_tax_rows_mapping": lambda *_: [],
                "_item_wise_tax_details_mapping": lambda *_: [],
            },
        )
        invoice = Invoice(
            company="Company",
            supplier="Supplier",
            posting_date="2026-12-20",
            due_date="2027-01-19",
            currency="USD",
            conversion_rate="2",
            grand_total="50",
            base_grand_total="100",
            total_taxes_and_charges="0",
            base_total_taxes_and_charges="0",
            outstanding_amount="50",
            taxes=[],
            items=[],
        )
        document = SimpleNamespace(
            ecf_type="41",
            encf="E410000000005",
            sequence_expiry_date=None,
            buyer_foreign_id=None,
            buyer_country=None,
        )

        with (
            patch.object(tax_integration, "native_withholding_account_types_for_invoice", return_value={}),
            patch.object(
                tax_integration,
                "purchase_ecf_gross_totals",
                return_value={"grand_total": Decimal("50.00"), "base_grand_total": Decimal("100.00")},
            ),
            patch.object(tax_integration, "map_native_withholding_allocations", return_value={}),
        ):
            mapped = functions["_purchase_invoice_mapping"](invoice, document, None)

        self.assertFalse(hasattr(invoice, "base_outstanding_amount"))
        self.assertEqual(mapped["outstanding_amount"], "50")
        self.assertIsNone(mapped["base_outstanding_amount"])

    def test_source_total_uses_parent_origin_when_child_metadata_is_missing(self):
        functions = load_production_functions(
            "dgii_encf/dgii_encf/doctype/ecf_sequence/generation.py", {"_source_total"}
        )
        invoice = {
            "grand_total": "221", "base_grand_total": "221", "conversion_rate": "1",
            "dgii_ecf_type": "31", "dgii_generate_ecf_type": "41",
            "taxes": [self.row], "items": [{"name": "item-1"}],
        }
        with patch.object(tax_integration, "native_withholding_account_types_for_invoice", return_value={}):
            with self.assertRaisesRegex(ValueError, "configurada como Deduct"):
                functions["_source_total"](invoice, "Purchase Invoice")
            self.assertEqual(functions["_source_total"](invoice, "Sales Invoice"), Decimal("236.00"))
            invoice["taxes"] = [{**self.row, "category": "Total", "add_deduct_tax": "Deduct"}]
            self.assertEqual(functions["_source_total"](invoice, "Purchase Invoice"), Decimal("236.00"))

    def test_purchase_mapping_rejects_malformed_row_after_snapshot(self):
        functions = load_production_functions(
            "dgii_encf/dgii_encf/doctype/ecf_document/ecf_document.py",
            {"_purchase_invoice_mapping", "_tax_rows_mapping", "_tax_row_withholding_type",
             "_item_wise_tax_details_mapping"},
            {
                "frappe": SimpleNamespace(get_cached_doc=lambda *_: SimpleNamespace(supplier_primary_address=None)),
                "_issuer_mapping": lambda *_: (None, ""),
                "_address_text": lambda *_: "",
            },
        )
        invoice = Invoice(
            company="Company", supplier="Supplier", grand_total="221", base_grand_total="221",
            conversion_rate="1", taxes=[Row(self.row)], items=[Row(name="item-1")],
        )
        document = SimpleNamespace(ecf_type="41")
        with patch.object(tax_integration, "native_withholding_account_types_for_invoice", return_value={}):
            with self.assertRaisesRegex(ValueError, "configurada como Deduct"):
                functions["_purchase_invoice_mapping"](invoice, document, None)

    def test_sales_mapping_passes_origin_and_restores_gross_before_mapping_items(self):
        class ItemReached(Exception):
            pass

        def cached_doc(doctype, name):
            if doctype == "Customer":
                return SimpleNamespace(customer_primary_address=None)
            raise ItemReached()

        functions = load_production_functions(
            "dgii_encf/dgii_encf/doctype/ecf_document/ecf_document.py",
            {"_sales_invoice_mapping", "_tax_rows_mapping", "_tax_row_withholding_type",
             "_item_wise_tax_details_mapping"},
            {
                "frappe": SimpleNamespace(get_cached_doc=cached_doc),
                "_issuer_mapping": lambda *_: (None, ""),
                "_address_text": lambda *_: "",
                "_address_country": lambda *_: "",
            },
        )
        invoice = Invoice(
            company="Company", customer="Customer", customer_address=None,
            grand_total="221", base_grand_total="221", conversion_rate="1",
            taxes=[Row(self.row)], items=[Row(name="item-1", item_code="Item")],
        )
        results = []

        def capture_gross(*args, **kwargs):
            result = ecf_gross_totals(*args, **kwargs)
            results.append(result)
            return result

        with (
            patch.object(tax_integration, "native_withholding_account_types_for_invoice", return_value={}),
            patch.object(tax_integration, "ecf_gross_totals", side_effect=capture_gross) as gross,
            self.assertRaises(ItemReached),
        ):
            functions["_sales_invoice_mapping"](invoice, SimpleNamespace(ecf_type="31"), None)
        self.assertEqual(gross.call_args.kwargs["source_doctype"], "Sales Invoice")
        self.assertEqual(results[0]["grand_total"], Decimal("236.00"))

    def test_fiscal_report_uses_invoice_origin_for_itbis_deductions(self):
        functions = load_production_functions(
            "dgii_encf/dgii_fiscal_reports/payment_withholding.py",
            {"native_withholding_totals"},
            {"Decimal": Decimal, "_money": lambda value: Decimal(str(value)).quantize(Decimal("0.01"))},
        )
        row = {**self.row, "dgii_withholding_type": "ITBIS"}
        with patch.object(tax_integration, "native_withholding_account_types_for_invoice", return_value={}):
            sales = functions["native_withholding_totals"]({"doctype": "Sales Invoice", "taxes": [row]})
            self.assertEqual(sales["ITBIS"]["withheld"], Decimal("15.00"))
            with self.assertRaises(ValueError):
                functions["native_withholding_totals"]({"doctype": "Purchase Invoice", "taxes": [row]})

    def test_sales_rejects_positive_amount_even_with_purchase_style_metadata(self):
        row = {**self.row, "category": "Total", "add_deduct_tax": "Deduct", "tax_amount": "15"}
        with self.assertRaises(ValueError):
            native_withholding_deduction_totals([row], source_doctype="Sales Invoice")


if __name__ == "__main__":
    unittest.main()