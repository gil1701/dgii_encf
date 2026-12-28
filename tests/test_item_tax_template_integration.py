import unittest
from decimal import Decimal
from types import ModuleType, SimpleNamespace
import sys
from unittest.mock import Mock, patch

from dgii_encf.dgii_encf.doctype.ecf_sequence.tax_integration import (
    apply_sales_invoice_item_tax_defaults,
    ensure_default_item_tax_templates_for_item,
    indicator_for_rate,
    map_native_withholding_allocations,
    native_withholding_deduction_totals,
    native_withholding_deduction_totals_by_type,
    native_withholding_account_types_from_categories,
    native_withholding_account_types_for_invoice,
    annotate_native_withholding_types,
    purchase_ecf_gross_totals,
    resolve_dgii_tax_indicator,
)


class Row(dict):
    __getattr__ = dict.__getitem__


class ItemTaxTemplateIntegrationTests(unittest.TestCase):
    def test_itbis_rates_map_to_dgii_indicators_and_keep_zero_distinct_from_exempt(self):
        self.assertEqual(indicator_for_rate(18), "1")
        self.assertEqual(indicator_for_rate("16.00"), "2")
        self.assertEqual(indicator_for_rate(0), "3")
        self.assertEqual(indicator_for_rate(0, not_applicable=1), "4")
        self.assertIsNone(indicator_for_rate(10))

    def test_selected_template_indicator_is_authoritative(self):
        template = {
            "name": "DGII Exento - Company",
            "dgii_tax_indicator": "4",
            "taxes": [{"tax_type": "ITBIS - Company", "tax_rate": 0}],
        }

        self.assertEqual(resolve_dgii_tax_indicator(template), "4")

    def test_legacy_template_maps_by_identifiable_itbis_rate(self):
        template = {
            "name": "ITBIS 16 - Company",
            "taxes": [{"tax_type": "ITBIS por pagar - Company", "tax_rate": 16}],
        }

        self.assertEqual(resolve_dgii_tax_indicator(template), "2")

    def test_multiple_output_and_input_itbis_accounts_resolve_to_one_indicator(self):
        template = {
            "name": "DGII ITBIS 18% - Company",
            "taxes": [
                {"tax_type": "ITBIS por pagar - Company", "tax_rate": 18},
                {"tax_type": "ITBIS adelantado - Company", "tax_rate": 18},
            ],
        }

        self.assertEqual(resolve_dgii_tax_indicator(template), "1")

    def test_zero_rate_and_not_applicable_template_details_are_not_collapsed(self):
        zero_template = {
            "name": "Cero - Company",
            "taxes": [{"tax_type": "ITBIS - Company", "tax_rate": 0, "not_applicable": 0}],
        }
        exempt_template = {
            "name": "Exento - Company",
            "taxes": [{"tax_type": "ITBIS - Company", "tax_rate": 0, "not_applicable": 1}],
        }

        self.assertEqual(resolve_dgii_tax_indicator(zero_template), "3")
        self.assertEqual(resolve_dgii_tax_indicator(exempt_template), "4")

    def test_item_tax_rate_can_map_template_when_account_is_itbis(self):
        self.assertEqual(
            resolve_dgii_tax_indicator(
                {"name": "Personalizada - Company"},
                item_tax_rate='{"ITBIS - Company": 16}',
            ),
            "2",
        )

    def test_normal_itbis_tax_rows_are_not_confused_with_withholdings(self):
        indicator = resolve_dgii_tax_indicator(
            invoice_tax_rows=[
                {
                    "account_head": "ITBIS retenido - Company",
                    "description": "ITBIS retenido",
                    "rate": 100,
                    "is_tax_withholding_account": 1,
                }
            ]
        )

        self.assertEqual(indicator, "1")

    def test_ambiguous_template_and_unidentified_selected_template_fail_clearly(self):
        ambiguous = {
            "name": "Ambigua - Company",
            "taxes": [
                {"tax_type": "ITBIS 18 - Company", "tax_rate": 18},
                {"tax_type": "ITBIS 16 - Company", "tax_rate": 16},
            ],
        }
        with self.assertRaisesRegex(ValueError, "ambiguas"):
            resolve_dgii_tax_indicator(ambiguous)
        with self.assertRaisesRegex(ValueError, "no tiene un indicador DGII"):
            resolve_dgii_tax_indicator({"name": "ISC - Company", "taxes": []})
        with self.assertRaisesRegex(ValueError, "no tiene un indicador DGII"):
            resolve_dgii_tax_indicator(
                {
                    "name": "Retenciones ITBIS - Company",
                    "taxes": [{"tax_type": "ITBIS retenido - Company", "tax_rate": 18}],
                }
            )
        with self.assertRaisesRegex(ValueError, "no tiene un indicador DGII"):
            resolve_dgii_tax_indicator(
                {"name": "Retenciones - Company"},
                item_tax_rate='{"ITBIS retenido - Company": 18}',
            )


class ItemDefaultHookTests(unittest.TestCase):
    def _frappe_module(self, templates, group=None):
        frappe = ModuleType("frappe")
        frappe.db = SimpleNamespace(has_column=lambda *args: True)

        def get_all(doctype, **kwargs):
            if doctype == "ECF Settings":
                return [Row(company="Company A", electronic_invoicing_enabled=1)]
            filters = kwargs.get("filters") or {}
            return [
                row
                for row in templates
                if all(row.get(fieldname) == value for fieldname, value in filters.items())
            ]

        frappe.get_all = get_all
        frappe.get_cached_doc = lambda doctype, name: group
        return frappe

    def test_new_item_gets_18_percent_unless_item_or_group_already_has_a_tax(self):
        templates = [
            Row(name="tax-18", title="DGII ITBIS 18%", company="Company A", dgii_tax_indicator="1", disabled=0),
            Row(name="tax-16", title="DGII ITBIS 16%", company="Company A", dgii_tax_indicator="2", disabled=0),
        ]
        frappe = self._frappe_module(templates)

        with patch.dict(sys.modules, {"frappe": frappe}):
            item = {"item_group": None, "taxes": []}
            self.assertTrue(ensure_default_item_tax_templates_for_item(item))
            self.assertEqual(item["taxes"], [{"item_tax_template": "tax-18"}])

            selected = {
                "item_group": None,
                "taxes": [{"item_tax_template": "tax-16", "tax_category": ""}],
            }
            self.assertFalse(ensure_default_item_tax_templates_for_item(selected))
            self.assertEqual(len(selected["taxes"]), 1)

    def test_manual_item_tax_template_with_category_suppresses_company_default(self):
        templates = [
            Row(name="tax-18", title="DGII ITBIS 18%", company="Company A", dgii_tax_indicator="1", disabled=0),
            Row(name="manual-tax", title="Manual category rate", company="Company A", dgii_tax_indicator="2", disabled=0),
        ]
        frappe = self._frappe_module(templates)

        with patch.dict(sys.modules, {"frappe": frappe}):
            item = {
                "item_group": None,
                "taxes": [{"item_tax_template": "manual-tax", "tax_category": "Special"}],
            }
            original_taxes = [dict(row) for row in item["taxes"]]

            self.assertFalse(ensure_default_item_tax_templates_for_item(item))
            self.assertEqual(item["taxes"], original_taxes)

    def test_disabled_item_group_tax_does_not_suppress_automatic_default(self):
        templates = [
            Row(name="tax-18", title="DGII ITBIS 18%", company="Company A", dgii_tax_indicator="1", disabled=0),
            Row(name="group-tax", title="Disabled group rate", company="Company A", dgii_tax_indicator="4", disabled=1),
        ]
        group = {
            "taxes": [{"item_tax_template": "group-tax", "tax_category": "Special"}],
            "parent_item_group": "",
        }
        frappe = self._frappe_module(templates, group)

        with patch.dict(sys.modules, {"frappe": frappe}):
            item = {"item_group": "Exentos", "taxes": []}

            self.assertTrue(ensure_default_item_tax_templates_for_item(item))
            self.assertEqual(item["taxes"], [{"item_tax_template": "tax-18"}])

    def test_item_group_tax_is_preserved_and_default_does_not_depend_on_ecf_settings(self):
        templates = [
            Row(name="tax-18", title="DGII ITBIS 18%", company="Company A", dgii_tax_indicator="1", disabled=0),
            Row(name="group-tax", title="Group exempt", company="Company A", dgii_tax_indicator="4", disabled=0),
        ]
        group = {
            "taxes": [{"item_tax_template": "group-tax", "tax_category": ""}],
            "parent_item_group": "",
        }
        frappe = self._frappe_module(templates, group)

        with patch.dict(sys.modules, {"frappe": frappe}):
            item = {"item_group": "Exentos", "taxes": []}
            self.assertFalse(ensure_default_item_tax_templates_for_item(item))
            self.assertEqual(item["taxes"], [])

        frappe = self._frappe_module(templates[:1])
        frappe.get_all = lambda doctype, **kwargs: (
            [] if doctype == "ECF Settings" else templates[:1]
        )
        with patch.dict(sys.modules, {"frappe": frappe}):
            item = {"item_group": None, "taxes": []}
            self.assertTrue(ensure_default_item_tax_templates_for_item(item))
            self.assertEqual(item["taxes"], [{"item_tax_template": "tax-18"}])

    def test_sales_invoice_fills_missing_lines_but_keeps_existing_template(self):
        templates = [
            Row(name="tax-18", title="DGII ITBIS 18%", company="Company A", dgii_tax_indicator="1", disabled=0),
            Row(name="tax-16", title="DGII ITBIS 16%", company="Company A", dgii_tax_indicator="2", disabled=0),
            Row(name="tax-0", title="DGII ITBIS 0%", company="Company A", dgii_tax_indicator="3", disabled=0),
        ]
        frappe = self._frappe_module(templates)

        def get_cached_doc(doctype, name):
            if doctype == "Item Tax Template":
                return {
                    "title": "DGII ITBIS 18%",
                    "taxes": [{"tax_type": "ITBIS - Company A", "tax_rate": 18}],
                }
            return {
                "taxes": [],
                "item_group": None,
                "dgii_tax_indicator": "2" if name == "ITEM-OLD" else None,
            }

        frappe.get_cached_doc = get_cached_doc
        erpnext = ModuleType("erpnext")
        erpnext.__path__ = []
        stock = ModuleType("erpnext.stock")
        stock.__path__ = []
        item_details = ModuleType("erpnext.stock.get_item_details")
        item_details.get_item_tax_template = Mock(return_value=None)
        modules = {
            "frappe": frappe,
            "erpnext": erpnext,
            "erpnext.stock": stock,
            "erpnext.stock.get_item_details": item_details,
        }

        with patch.dict(sys.modules, modules):
            invoice = {
                "company": "Company A",
                "dgii_ecf_type": "",
                "items": [
                    {"item_code": "ITEM-1", "item_tax_template": None},
                    {"item_code": "ITEM-2", "item_tax_template": "manual-template"},
                    {"item_code": "ITEM-OLD", "item_tax_template": None},
                ],
            }
            self.assertTrue(apply_sales_invoice_item_tax_defaults(invoice))
            self.assertEqual(invoice["items"][0]["item_tax_template"], "tax-18")
            self.assertEqual(invoice["items"][1]["item_tax_template"], "manual-template")
            self.assertEqual(invoice["items"][2]["item_tax_template"], "tax-16")

            export_invoice = {
                "company": "Company A",
                "dgii_ecf_type": "46",
                "items": [
                    {"item_code": "ITEM-3", "item_tax_template": "tax-18"},
                    {"item_code": "ITEM-4", "item_tax_template": None},
                ],
            }
            self.assertTrue(apply_sales_invoice_item_tax_defaults(export_invoice))
            self.assertEqual(export_invoice["items"][0]["item_tax_template"], "tax-0")
            self.assertEqual(export_invoice["items"][1]["item_tax_template"], "tax-0")

    def test_sales_invoice_default_is_skipped_for_type_44_exemption(self):
        frappe = self._frappe_module([])
        with patch.dict(sys.modules, {"frappe": frappe}):
            invoice = {"company": "Company A", "dgii_ecf_type": "44", "items": [{"item_code": "ITEM"}]}
            self.assertFalse(apply_sales_invoice_item_tax_defaults(invoice))
            self.assertNotIn("item_tax_template", invoice["items"][0])


class NativeWithholdingIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.items = [{"name": "item-1"}, {"name": "item-2"}]

    def test_native_itbis_and_isr_withholdings_are_allocated_to_invoice_lines(self):
        taxes = [
            {
                "name": "tax-itbis",
                "account_head": "ITBIS retenido - Company",
                "tax_amount": "-12.00",
                "is_tax_withholding_account": 1,
                "category": "Total",
                "add_deduct_tax": "Deduct",
                "dgii_withholding_type": "ITBIS",
            },
            {
                "name": "tax-isr",
                "account_head": "ISR retenido - Company",
                "tax_amount": "-8.00",
                "is_tax_withholding_account": 1,
                "category": "Total",
                "add_deduct_tax": "Deduct",
                "dgii_withholding_type": "ISR",
            },
        ]
        item_wise = [
            {"item_row": "item-1", "tax_row": "tax-itbis", "amount": "-5.00"},
            {"item_row": "item-2", "tax_row": "tax-itbis", "amount": "-7.00"},
            {"item_row": "item-1", "tax_row": "tax-isr", "amount": "-3.00"},
            {"item_row": "item-2", "tax_row": "tax-isr", "amount": "-5.00"},
        ]

        result = map_native_withholding_allocations(self.items, taxes, item_wise)

        self.assertEqual(result["item-1"]["itbis_withheld"], Decimal("5.00"))
        self.assertEqual(result["item-1"]["isr_withheld"], Decimal("3.00"))
        self.assertEqual(result["item-2"]["itbis_withheld"], Decimal("7.00"))
        self.assertEqual(result["item-2"]["isr_withheld"], Decimal("5.00"))

    def test_rst_itbis_and_isr_withholdings_can_share_one_invoice_line(self):
        tax_rows = [
            {
                "name": "itbis-withholding",
                "account_head": "ITBIS retenido - Company",
                "tax_amount_after_discount_amount": "-180.00",
                "base_tax_amount_after_discount_amount": "-180.00",
                "rate": 100,
                "is_tax_withholding_account": 1,
                "category": "Total",
                "add_deduct_tax": "Deduct",
                "dgii_withholding_type": "ITBIS",
            },
            {
                "name": "isr-withholding",
                "account_head": "ISR retenido - Company",
                "tax_amount_after_discount_amount": "-100.00",
                "base_tax_amount_after_discount_amount": "-100.00",
                "rate": 10,
                "is_tax_withholding_account": 1,
                "category": "Total",
                "add_deduct_tax": "Deduct",
                "dgii_withholding_type": "ISR",
            },
        ]
        item_wise = [
            {"item_row": "item-1", "tax_row": "itbis-withholding", "amount": "-180.00"},
            {"item_row": "item-1", "tax_row": "isr-withholding", "amount": "-100.00"},
        ]

        allocations = map_native_withholding_allocations(self.items[:1], tax_rows, item_wise)
        totals = native_withholding_deduction_totals_by_type(tax_rows)

        self.assertEqual(allocations["item-1"]["itbis_withheld"], Decimal("180.00"))
        self.assertEqual(allocations["item-1"]["isr_withheld"], Decimal("100.00"))
        self.assertEqual(totals["itbis"]["base_amount"], Decimal("180.00"))
        self.assertEqual(totals["isr"]["base_amount"], Decimal("100.00"))

    def test_single_line_withholding_can_use_the_invoice_row_amount(self):
        result = map_native_withholding_allocations(
            [{"name": "item-1"}],
            [
                {
                    "name": "tax-itbis",
                    "account_head": "ITBIS retenido - Company",
                    "tax_amount": "-4.25",
                    "is_tax_withholding_account": 1,
                    "category": "Total",
                    "add_deduct_tax": "Deduct",
                    "dgii_withholding_type": "ITBIS",
                }
            ],
            [],
        )

        self.assertEqual(result["item-1"]["itbis_withheld"], Decimal("4.25"))

    def test_erpnext_base_currency_itemwise_details_allocate_foreign_currency_withholding(self):
        result = map_native_withholding_allocations(
            self.items,
            [
                {
                    "name": "tax-itbis",
                    "account_head": "ITBIS retenido - Company",
                    "tax_amount_after_discount_amount": "-10.00",
                    "base_tax_amount_after_discount_amount": "-500.00",
                    "is_tax_withholding_account": 1,
                    "category": "Total",
                    "add_deduct_tax": "Deduct",
                    "dgii_withholding_type": "ITBIS",
                }
            ],
            [
                {"item_row": "item-1", "tax_row": "tax-itbis", "amount": "-200.00"},
                {"item_row": "item-2", "tax_row": "tax-itbis", "amount": "-300.00"},
            ],
            conversion_rate=50,
        )

        self.assertEqual(result["item-1"]["itbis_withheld"], Decimal("4.00"))
        self.assertEqual(result["item-1"]["base_itbis_withheld"], Decimal("200.00"))
        self.assertEqual(result["item-2"]["itbis_withheld"], Decimal("6.00"))
        self.assertEqual(result["item-2"]["base_itbis_withheld"], Decimal("300.00"))

    def test_native_category_mapping_classifies_withholding_without_ecf_settings_accounts(self):
        result = map_native_withholding_allocations(
            [{"name": "item-1"}],
            [
                {
                    "name": "tax-isr",
                    "account_head": "Cuenta de retenciones - Company",
                    "tax_amount": "-4.25",
                    "is_tax_withholding_account": 1,
                    "category": "Total",
                    "add_deduct_tax": "Deduct",
                    "dgii_withholding_type": "ISR",
                }
            ],
            [],
        )

        self.assertEqual(result["item-1"]["isr_withheld"], Decimal("4.25"))

    def test_native_category_mapping_classifies_deductions_in_totals_without_ecf_settings(self):
        totals = native_withholding_deduction_totals(
            [
                {
                    "account_head": "Cuenta de ITBIS retenido - Company",
                    "tax_amount_after_discount_amount": "-4.25",
                    "is_tax_withholding_account": 1,
                    "category": "Total",
                    "add_deduct_tax": "Deduct",
                    "dgii_withholding_type": "ITBIS",
                }
            ],
        )

        self.assertEqual(totals["amount"], Decimal("4.25"))

    def test_native_withholding_category_maps_its_accounts_to_dgii_tax_type(self):
        account_types = native_withholding_account_types_from_categories(
            [
                {
                    "dgii_withholding_type": "ISR",
                    "accounts": [
                        {"account": "Retenciones ISR - Company"},
                        {"account": "ISR por pagar - Company"},
                    ],
                },
                {
                    "dgii_withholding_type": "ITBIS",
                    "accounts": [{"account": "ITBIS retenido - Company"}],
                },
            ]
        )

        self.assertEqual(
            account_types,
            {
                "Retenciones ISR - Company": "isr",
                "ISR por pagar - Company": "isr",
                "ITBIS retenido - Company": "itbis",
            },
        )

    def test_native_category_mapping_overrides_duplicated_tax_row_classification(self):
        for source_doctype in ("Sales Invoice", "Purchase Invoice"):
            with self.subTest(source_doctype=source_doctype):
                annotated = annotate_native_withholding_types(
                    [
                        {
                            "account_head": "Retenciones ISR - Company",
                            "is_tax_withholding_account": 1,
                            "dgii_withholding_type": "ITBIS",
                        }
                    ],
                    {"Retenciones ISR - Company": "isr"},
                )

                self.assertEqual(annotated[0]["dgii_withholding_type"], "ISR")

    def test_native_itbis_deduction_is_classified_from_explicit_description(self):
        tax_rows = annotate_native_withholding_types(
            [
                {
                    "account_head": "ITBIS Retenido por Pagar - Company",
                    "description": "ITBIS Retenido por Pagar",
                    "tax_amount_after_discount_amount": "-180.00",
                    "base_tax_amount_after_discount_amount": "-180.00",
                    "category": "Total",
                    "add_deduct_tax": "Deduct",
                    "is_tax_withholding_account": 0,
                }
            ],
            {},
        )

        self.assertEqual(tax_rows[0]["dgii_withholding_type"], "ITBIS")
        totals = native_withholding_deduction_totals_by_type(tax_rows)
        self.assertEqual(totals["itbis"]["amount"], Decimal("180.00"))

    def test_native_itbis_withholding_account_flag_classifies_plain_itbis_account(self):
        tax_rows = annotate_native_withholding_types(
            [
                {
                    "name": "itbis-withholding",
                    "account_head": "ITBIS - OPSO",
                    "description": "ITBIS - OPSO",
                    "tax_amount_after_discount_amount": "180.00",
                    "base_tax_amount_after_discount_amount": "180.00",
                    "category": "Total",
                    "add_deduct_tax": "Deduct",
                    "is_tax_withholding_account": 1,
                }
            ],
            {},
            source_doctype="Purchase Invoice",
        )

        allocations = map_native_withholding_allocations(
            [{"name": "item-1"}],
            tax_rows,
            [
                {
                    "item_row": "item-1",
                    "tax_row": "itbis-withholding",
                    "amount": "180.00",
                    "base_amount": "180.00",
                }
            ],
            source_doctype="Purchase Invoice",
        )

        self.assertEqual(tax_rows[0]["dgii_withholding_type"], "ITBIS")
        self.assertEqual(allocations["item-1"]["itbis_withheld"], Decimal("180.00"))

    def test_unmarked_plain_itbis_account_is_not_inferred_as_withholding(self):
        tax_rows = annotate_native_withholding_types(
            [
                {
                    "account_head": "ITBIS - OPSO",
                    "description": "ITBIS - OPSO",
                    "tax_amount_after_discount_amount": "180.00",
                    "category": "Total",
                    "add_deduct_tax": "Add",
                    "is_tax_withholding_account": 0,
                }
            ],
            {},
            source_doctype="Purchase Invoice",
        )

        self.assertEqual(tax_rows[0]["dgii_withholding_type"], "")

    def test_purchase_itbis_add_row_with_retention_label_is_not_mapped_as_withholding(self):
        tax_rows = annotate_native_withholding_types(
            [
                {
                    "name": "itbis-add",
                    "account_head": "ITBIS - OPSO",
                    "description": "Retención 100% ITBIS Proveedor Informal (Bienes)",
                    "tax_amount_after_discount_amount": "45000.00",
                    "base_tax_amount_after_discount_amount": "45000.00",
                    "category": "Valuation and Total",
                    "add_deduct_tax": "Add",
                    "is_tax_withholding_account": 0,
                },
                {
                    "name": "itbis-deduct",
                    "account_head": "230010 - ITBIS retenidos 100% - OPSO",
                    "description": "ITBIS retenidos 100%",
                    "tax_amount_after_discount_amount": "45000.00",
                    "base_tax_amount_after_discount_amount": "45000.00",
                    "category": "Total",
                    "add_deduct_tax": "Deduct",
                    "is_tax_withholding_account": 0,
                },
            ],
            {},
            source_doctype="Purchase Invoice",
        )

        allocations = map_native_withholding_allocations(
            [{"name": "item-1"}],
            tax_rows,
            [
                {"item_row": "item-1", "tax_row": "itbis-add", "amount": "45000.00"},
                {"item_row": "item-1", "tax_row": "itbis-deduct", "amount": "45000.00"},
            ],
            source_doctype="Purchase Invoice",
        )

        self.assertEqual(allocations["item-1"]["itbis_withheld"], Decimal("45000.00"))

    def test_conflicting_dgii_types_for_same_native_account_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "categorías DGII de retención incompatibles"):
            native_withholding_account_types_from_categories(
                [
                    {
                        "dgii_withholding_type": "ITBIS",
                        "accounts": [{"account": "Cuenta retenida - Company"}],
                    },
                    {
                        "dgii_withholding_type": "ISR",
                        "accounts": [{"account": "Cuenta retenida - Company"}],
                    },
                ]
            )

    def test_native_item_categories_are_resolved_for_sales_and_purchase_lines(self):
        fake_frappe = ModuleType("frappe")

        def get_cached_doc(doctype, name):
            if doctype in {"Customer", "Supplier"}:
                return {"tax_withholding_category": None}
            if doctype == "Item":
                return {
                    "purchase_tax_withholding_category": "Purchase ISR",
                    "sales_tax_withholding_category": "Sales ITBIS",
                }
            if name == "Purchase ISR":
                return {
                    "dgii_withholding_type": "ISR",
                    "accounts": [{"account": "ISR retenido - Company"}],
                }
            return {
                "dgii_withholding_type": "ITBIS",
                "accounts": [{"account": "ITBIS retenido - Company"}],
            }

        fake_frappe.get_cached_doc = get_cached_doc
        invoice_items = [{"item_code": "Item-1"}]

        with patch.dict(sys.modules, {"frappe": fake_frappe}):
            sales_account_types = native_withholding_account_types_for_invoice(
                {"customer": "Customer-1", "items": invoice_items}, "Sales Invoice"
            )
            purchase_account_types = native_withholding_account_types_for_invoice(
                {"supplier": "Supplier-1", "items": invoice_items}, "Purchase Invoice"
            )

        self.assertEqual(sales_account_types, {"ITBIS retenido - Company": "itbis"})
        self.assertEqual(purchase_account_types, {"ISR retenido - Company": "isr"})

    def test_native_tax_withholding_entry_categories_are_resolved_for_invoice_overrides(self):
        fake_frappe = ModuleType("frappe")

        def get_cached_doc(doctype, name):
            if doctype == "Customer":
                return {"tax_withholding_category": None}
            if doctype == "Tax Withholding Category":
                return {
                    "dgii_withholding_type": "ISR",
                    "accounts": [{"account": "Retenciones ISR - Company"}],
                }
            raise AssertionError(f"Unexpected document lookup: {doctype} {name}")

        fake_frappe.get_cached_doc = get_cached_doc
        invoice = {
            "customer": "Customer-1",
            "tax_withholding_entries": [
                {"tax_withholding_category": "Overridden ISR Category"}
            ],
            "items": [{"name": "item-1"}],
        }

        with patch.dict(sys.modules, {"frappe": fake_frappe}):
            account_types = native_withholding_account_types_for_invoice(
                invoice, "Sales Invoice"
            )

        self.assertEqual(account_types, {"Retenciones ISR - Company": "isr"})

    def test_regular_itbis_tax_row_is_not_reported_as_withholding(self):
        result = map_native_withholding_allocations(
            self.items,
            [
                {
                    "name": "tax-itbis",
                    "account_head": "ITBIS por pagar - Company",
                    "description": "ITBIS",
                    "rate": 18,
                    "tax_amount": "36.00",
                    "is_tax_withholding_account": 0,
                }
            ],
            [],
        )

        self.assertEqual(result, {})

    def test_multi_line_retention_without_allocation_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "no se distribuirá entre varias líneas"):
            map_native_withholding_allocations(
                self.items,
                [
                    {
                        "name": "tax-isr",
                        "account_head": "ISR retenido - Company",
                        "tax_amount": "-10.00",
                        "is_tax_withholding_account": 1,
                        "category": "Total",
                        "add_deduct_tax": "Deduct",
                        "dgii_withholding_type": "ISR",
                    }
                ],
                [],
            )

    def test_unknown_withholding_type_and_mismatched_line_totals_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "no se puede mapear a ITBIS o ISR"):
            map_native_withholding_allocations(
                self.items,
                [
                    {
                        "name": "tax-other",
                        "account_head": "Retenciones varias - Company",
                        "tax_amount": "-2.00",
                        "is_tax_withholding_account": 1,
                        "category": "Total",
                        "add_deduct_tax": "Deduct",
                        "dgii_withholding_type": "OTRO",
                    }
                ],
                [],
            )

        with self.assertRaisesRegex(ValueError, "no coincide con el importe"):
            map_native_withholding_allocations(
                self.items,
                [
                    {
                        "name": "tax-itbis",
                        "account_head": "ITBIS retenido - Company",
                        "tax_amount": "-10.00",
                        "is_tax_withholding_account": 1,
                        "category": "Total",
                        "add_deduct_tax": "Deduct",
                        "dgii_withholding_type": "ITBIS",
                    }
                ],
                [{"item_row": "item-1", "tax_row": "tax-itbis", "amount": "-9.00"}],
            )

    def test_purchase_totals_reject_misconfigured_native_withholdings(self):
        tax_row = {
            "account_head": "ISR retenido - Company",
            "is_tax_withholding_account": 1,
            "tax_amount_after_discount_amount": "10.00",
            "base_tax_amount_after_discount_amount": "500.00",
            "category": "Total",
            "add_deduct_tax": "Deduct",
            "dgii_withholding_type": "ISR",
        }

        result = native_withholding_deduction_totals([tax_row], conversion_rate=50)

        self.assertEqual(result, {"amount": Decimal("10.00"), "base_amount": Decimal("500.00")})
        for category, add_deduct in (
            ("Valuation", "Deduct"),
            ("Valuation and Total", "Deduct"),
            ("Total", "Add"),
        ):
            with self.subTest(category=category, add_deduct=add_deduct):
                with self.assertRaisesRegex(ValueError, "configurada como Deduct"):
                    native_withholding_deduction_totals(
                        [{**tax_row, "category": category, "add_deduct_tax": add_deduct}],
                        conversion_rate=50,
                    )

    def test_withholding_line_mapping_preserves_base_currency_allocations(self):
        result = map_native_withholding_allocations(
            self.items,
            [
                {
                    "name": "tax-itbis",
                    "account_head": "ITBIS retenido - Company",
                    "tax_amount_after_discount_amount": "10.00",
                    "base_tax_amount_after_discount_amount": "500.00",
                    "is_tax_withholding_account": 1,
                    "category": "Total",
                    "add_deduct_tax": "Deduct",
                    "dgii_withholding_type": "ITBIS",
                }
            ],
            [
                {"item_row": "item-1", "tax_row": "tax-itbis", "amount": "4.00", "base_amount": "200.00"},
                {"item_row": "item-2", "tax_row": "tax-itbis", "amount": "6.00", "base_amount": "300.00"},
            ],
            conversion_rate=50,
        )

        self.assertEqual(result["item-1"]["itbis_withheld"], Decimal("4.00"))
        self.assertEqual(result["item-1"]["base_itbis_withheld"], Decimal("200.00"))
        self.assertEqual(result["item-2"]["base_itbis_withheld"], Decimal("300.00"))

    def test_purchase_gross_totals_restore_only_native_deductions_in_both_currencies(self):
        tax_rows = [
            {
                "account_head": "ISR retenido - Company",
                "is_tax_withholding_account": 1,
                "tax_amount_after_discount_amount": "10.00",
                "base_tax_amount_after_discount_amount": "500.00",
                "category": "Total",
                "add_deduct_tax": "Deduct",
                "dgii_withholding_type": "ISR",
            }
        ]

        totals = purchase_ecf_gross_totals("226.00", "11300.00", tax_rows, 50)

        self.assertEqual(totals, {"grand_total": Decimal("236.00"), "base_grand_total": Decimal("11800.00")})


if __name__ == "__main__":
    unittest.main()