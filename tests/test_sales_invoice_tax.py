import json
import sys
import unittest
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock, patch

from dgii_encf.dgii_encf.doctype.ecf_sequence.sales_invoice_tax import (
    exempt_sales_invoice_for_ecf_44,
)


class SalesInvoiceTaxTests(unittest.TestCase):
    @patch(
        "dgii_encf.dgii_encf.doctype.ecf_sequence.sales_invoice_tax._load_template_taxes",
        return_value=[{"tax_type": "ITBIS - IE"}],
    )
    def test_type_44_removes_itbis_rows_and_item_rates(self, load_template):
        invoice = {
            "dgii_ecf_type": "44",
            "taxes": [
                {"account_head": "ITBIS - IE", "description": "ITBIS", "rate": 18},
                {"account_head": "Flete - IE", "description": "Transporte", "rate": 5},
            ],
            "items": [
                {
                    "item_tax_template": "Dominican Republic Tax - IE",
                    "item_tax_rate": '{"ITBIS - IE": 18.0, "ISC - IE": 10.0}',
                }
            ],
        }

        changed = exempt_sales_invoice_for_ecf_44(invoice)

        self.assertTrue(changed)
        self.assertEqual(
            invoice["taxes"],
            [{"account_head": "Flete - IE", "description": "Transporte", "rate": 5}],
        )
        self.assertEqual(invoice["items"][0]["item_tax_template"], "")
        self.assertEqual(invoice["items"][0]["item_tax_rate"], '{"ISC - IE": 10.0}')

    def test_type_44_rejects_ambiguous_description_without_changes(self):
        invoice = {
            "dgii_ecf_type": "44",
            "taxes": [{"account_head": "Impuestos - IE", "description": "ITBIS 18%"}],
            "items": [],
        }
        original = deepcopy(invoice)

        with self.assertRaisesRegex(ValueError, "cuenta"):
            exempt_sales_invoice_for_ecf_44(invoice)
        self.assertEqual(invoice, original)

    def test_unrelated_tax_mentioning_itbis_is_not_deleted(self):
        invoice = {
            "dgii_ecf_type": "44",
            "taxes": [{"account_head": "ISC - IE", "description": "ISC calculado sobre ITBIS"}],
            "items": [],
        }
        original = deepcopy(invoice)
        with self.assertRaisesRegex(ValueError, "cuenta"):
            exempt_sales_invoice_for_ecf_44(invoice)
        self.assertEqual(invoice, original)

    def test_other_ecf_types_are_not_changed(self):
        invoice = {
            "dgii_ecf_type": "31",
            "taxes": [{"account_head": "ITBIS - IE", "description": "ITBIS", "rate": 18}],
            "items": [{"item_tax_template": "Dominican Republic Tax - IE", "item_tax_rate": "{}"}],
        }

        changed = exempt_sales_invoice_for_ecf_44(invoice)

        self.assertFalse(changed)
        self.assertEqual(len(invoice["taxes"]), 1)
        self.assertEqual(invoice["items"][0]["item_tax_template"], "Dominican Republic Tax - IE")

    def test_type_44_exemption_is_idempotent(self):
        invoice = {
            "dgii_ecf_type": "44",
            "taxes": [],
            "items": [{"item_tax_template": "", "item_tax_rate": "{}"}],
        }

        self.assertFalse(exempt_sales_invoice_for_ecf_44(invoice))
        self.assertFalse(exempt_sales_invoice_for_ecf_44(invoice))

    def test_type_44_rejects_an_unreadable_item_tax_map_without_changes(self):
        invoice = {
            "dgii_ecf_type": "44",
            "taxes": [{"account_head": "ITBIS - IE"}],
            "items": [{"item_tax_template": "", "item_tax_rate": "invalid"}],
        }
        original = deepcopy(invoice)

        with self.assertRaisesRegex(ValueError, "item_tax_rate"):
            exempt_sales_invoice_for_ecf_44(invoice)
        self.assertEqual(invoice, original)

    def test_withholdings_and_their_item_rates_are_preserved(self):
        invoice = {
            "dgii_ecf_type": "44",
            "taxes": [
                {"account_head": "ITBIS - IE", "idx": 1},
                {"account_head": "Retención ITBIS - IE", "idx": 2},
                {
                    "account_head": "Pasivo - IE", "description": "ITBIS",
                    "is_tax_withholding_account": 1, "idx": 3,
                },
                {
                    "account_head": "Otro - IE", "description": "ITBIS", "category": "Total",
                    "add_deduct_tax": "Deduct", "idx": 4,
                },
            ],
            "items": [{"item_tax_rate": '{"ITBIS - IE": 18, "Retención ITBIS - IE": 30}'}],
        }

        self.assertTrue(exempt_sales_invoice_for_ecf_44(invoice))
        self.assertEqual(
            [tax["account_head"] for tax in invoice["taxes"]],
            ["Retención ITBIS - IE", "Pasivo - IE", "Otro - IE"],
        )
        self.assertEqual([tax["idx"] for tax in invoice["taxes"]], [1, 2, 3])
        self.assertEqual(json.loads(invoice["items"][0]["item_tax_rate"]), {"Retención ITBIS - IE": 30})
        self.assertFalse(exempt_sales_invoice_for_ecf_44(invoice))

    @patch(
        "dgii_encf.dgii_encf.doctype.ecf_sequence.sales_invoice_tax._load_template_taxes",
        return_value=[{"tax_type": "ISC - IE"}],
    )
    def test_unrelated_template_is_preserved(self, load_template):
        invoice = {
            "dgii_ecf_type": "44",
            "taxes": [],
            "items": [{"item_tax_template": "ISC", "item_tax_rate": '{"ISC - IE": 10}'}],
        }
        self.assertFalse(exempt_sales_invoice_for_ecf_44(invoice))
        self.assertEqual(invoice["items"][0]["item_tax_template"], "ISC")

    @patch(
        "dgii_encf.dgii_encf.doctype.ecf_sequence.sales_invoice_tax._load_template_taxes",
        return_value=[{"tax_type": "ITBIS - IE"}, {"tax_type": "ISC - IE"}],
    )
    def test_mixed_template_requires_review_before_any_change(self, load_template):
        invoice = {
            "dgii_ecf_type": "44",
            "taxes": [{"account_head": "ITBIS - IE"}],
            "items": [
                {"item_tax_rate": '{"ITBIS - IE": 18}'},
                {"item_tax_template": "Mixta", "item_tax_rate": '{"ITBIS - IE": 18, "ISC - IE": 10}'},
            ],
        }
        original = deepcopy(invoice)
        with self.assertRaisesRegex(ValueError, "Mixta"):
            exempt_sales_invoice_for_ecf_44(invoice)
        self.assertEqual(invoice, original)

    def test_dependent_rows_require_review_without_partial_changes(self):
        for charge_type, row_id in [
            ("On Previous Row Amount", "1"),
            ("On Previous Row Total", "2"),
            ("On Previous Row Amount", "bad"),
        ]:
            with self.subTest(charge_type=charge_type, row_id=row_id):
                invoice = {
                    "dgii_ecf_type": "44",
                    "taxes": [
                        {"account_head": "ITBIS - IE", "idx": 1},
                        {"account_head": "Flete - IE", "idx": 2},
                        {"account_head": "ISC - IE", "idx": 3, "charge_type": charge_type, "row_id": row_id},
                    ],
                    "items": [{"item_tax_rate": '{"ITBIS - IE": 18}'}],
                }
                original = deepcopy(invoice)
                with self.assertRaisesRegex(ValueError, "fila"):
                    exempt_sales_invoice_for_ecf_44(invoice)
                self.assertEqual(invoice, original)

    def test_reference_to_earlier_row_is_kept_when_itbis_is_later(self):
        invoice = {
            "dgii_ecf_type": "44",
            "taxes": [
                {"account_head": "Flete - IE", "idx": 1},
                {"account_head": "ITBIS - IE", "idx": 2},
                {"account_head": "ISC - IE", "idx": 3, "charge_type": "On Previous Row Amount", "row_id": "1"},
            ],
            "items": [],
        }
        self.assertTrue(exempt_sales_invoice_for_ecf_44(invoice))
        self.assertEqual(invoice["taxes"][1]["row_id"], "1")
        self.assertEqual(invoice["taxes"][1]["idx"], 2)

    def test_description_only_withholding_rate_is_preserved(self):
        invoice = {
            "dgii_ecf_type": "44",
            "taxes": [
                {"account_head": "Pasivo - IE", "description": "Retención ITBIS", "is_tax_withholding_account": 1}
            ],
            "items": [{"item_tax_rate": '{"Pasivo - IE": 30}'}],
        }
        self.assertFalse(exempt_sales_invoice_for_ecf_44(invoice))
        self.assertEqual(invoice["items"][0]["item_tax_rate"], '{"Pasivo - IE": 30}')

    @patch(
        "dgii_encf.dgii_encf.doctype.ecf_sequence.sales_invoice_tax._load_sales_tax_template",
        return_value=[{"account_head": "ITBIS - IE", "charge_type": "On Net Total"}],
    )
    def test_type_44_clears_a_sales_template_that_contains_only_itbis(self, load_template):
        invoice = {
            "dgii_ecf_type": "44",
            "taxes_and_charges": "ITBIS 18% (Ventas) - IE",
            "taxes": [],
            "items": [{"item_tax_template": "", "item_tax_rate": "{}"}],
        }

        changed = exempt_sales_invoice_for_ecf_44(invoice)

        self.assertTrue(changed)
        self.assertEqual(invoice["taxes_and_charges"], "")
        self.assertEqual(invoice["taxes"], [])
        self.assertEqual(invoice["items"][0]["item_tax_rate"], "{}")
        load_template.assert_called_once_with("ITBIS 18% (Ventas) - IE")

    @patch(
        "dgii_encf.dgii_encf.doctype.ecf_sequence.sales_invoice_tax._load_sales_tax_template",
        return_value=[{"account_head": "ITBIS - IE"}],
    )
    def test_type_44_clears_sales_template_with_only_itbis(self, load_template):
        for taxes in ([], [{"account_head": "ITBIS - IE"}]):
            with self.subTest(taxes=taxes):
                invoice = {
                    "dgii_ecf_type": "44", "taxes_and_charges": "Plantilla ventas",
                    "taxes": deepcopy(taxes), "items": [],
                }
                self.assertTrue(exempt_sales_invoice_for_ecf_44(invoice))
                self.assertEqual(invoice["taxes_and_charges"], "")
                self.assertEqual(invoice["taxes"], [])

    @patch(
        "dgii_encf.dgii_encf.doctype.ecf_sequence.sales_invoice_tax._load_sales_tax_template",
        return_value=[
            {"account_head": "ITBIS - IE", "charge_type": "On Net Total"},
            {"account_head": "ISC - IE", "charge_type": "On Net Total"},
        ],
    )
    def test_type_44_rejects_mixed_sales_template_without_changing_invoice(self, load_template):
        invoice = {
            "dgii_ecf_type": "44",
            "taxes_and_charges": "Plantilla mixta",
            "taxes": [],
            "items": [],
        }
        original = deepcopy(invoice)

        with self.assertRaisesRegex(ValueError, "Plantilla mixta"):
            exempt_sales_invoice_for_ecf_44(invoice)

        self.assertEqual(invoice, original)

    @patch(
        "dgii_encf.dgii_encf.doctype.ecf_sequence.sales_invoice_tax._load_sales_tax_template",
        return_value=[{"account_head": "ISC - IE"}],
    )
    def test_sales_tax_template_without_itbis_is_not_blocked(self, load_template):
        invoice = {
            "dgii_ecf_type": "44", "taxes_and_charges": "ISC",
            "taxes": [{"account_head": "ITBIS - IE"}], "items": [],
        }
        self.assertTrue(exempt_sales_invoice_for_ecf_44(invoice))
        self.assertEqual(invoice["taxes"], [])
        self.assertEqual(invoice["taxes_and_charges"], "ISC")

    def test_shared_account_between_itbis_and_withholding_requires_review(self):
        invoice = {
            "dgii_ecf_type": "44",
            "taxes": [
                {"account_head": "ITBIS - IE"},
                {"account_head": "ITBIS - IE", "dgii_withholding_type": "ITBIS"},
            ],
            "items": [{"item_tax_rate": '{"ITBIS - IE": 18}'}],
        }
        original = deepcopy(invoice)
        with self.assertRaisesRegex(ValueError, "cuenta ITBIS"):
            exempt_sales_invoice_for_ecf_44(invoice)
        self.assertEqual(invoice, original)

    @patch(
        "dgii_encf.dgii_encf.doctype.ecf_sequence.sales_invoice_tax._load_template_taxes",
        return_value=[{"tax_type": "ITBIS - IE"}],
    )
    def test_template_for_an_explicit_itbis_withholding_is_preserved(self, load_template):
        invoice = {
            "dgii_ecf_type": "44",
            "taxes": [{"account_head": "ITBIS - IE", "dgii_withholding_type": "ITBIS"}],
            "items": [{"item_tax_template": "Retención", "item_tax_rate": '{"ITBIS - IE": 30}'}],
        }
        original = deepcopy(invoice)
        self.assertFalse(exempt_sales_invoice_for_ecf_44(invoice))
        self.assertEqual(invoice, original)

    def test_document_validation_reports_an_actionable_frappe_error(self):
        class UserVisibleError(Exception):
            pass

        invoice = SimpleNamespace(
            dgii_ecf_type="44",
            taxes=[{"account_head": "ISC - IE", "description": "ISC sobre ITBIS"}],
            items=[],
        )
        frappe = SimpleNamespace(local=SimpleNamespace(site="test"), throw=Mock(side_effect=UserVisibleError))
        with patch.dict(sys.modules, {"frappe": frappe}):
            with self.assertRaises(UserVisibleError):
                exempt_sales_invoice_for_ecf_44(invoice)
        self.assertIn("cuenta", frappe.throw.call_args.args[0])


if __name__ == "__main__":
    unittest.main()