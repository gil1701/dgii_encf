import importlib
import json
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from dgii_encf.dgii_encf.doctype.ecf_sequence.tax_integration import DEFAULT_ITEM_TAX_TEMPLATES

try:
    installation = importlib.import_module("dgii_encf.installation")
except ModuleNotFoundError as error:
    if error.name != "frappe":
        raise
    with patch.dict(sys.modules, {"frappe": ModuleType("frappe")}):
        installation = importlib.import_module("dgii_encf.installation")


class ItemTaxIndicatorDefaultsTests(unittest.TestCase):
    def setUp(self):
        self.app_package = Path(__file__).resolve().parents[1] / "dgii_encf"

    def test_dgii_mapping_is_on_item_tax_template_not_item(self):
        custom_fields = json.loads(
            (self.app_package / "fixtures" / "custom_field.json").read_text(encoding="utf-8")
        )
        names = {field["name"] for field in custom_fields}

        self.assertNotIn("Item-dgii_tax_indicator", names)
        field = next(
            item for item in custom_fields
            if item["name"] == "Item Tax Template-dgii_tax_indicator"
        )
        self.assertEqual(field["dt"], "Item Tax Template")
        self.assertEqual(field["fieldtype"], "Select")
        self.assertEqual(field["options"].splitlines()[1:], ["1", "2", "3", "4"])

    def test_native_withholding_categories_have_a_dgii_classification(self):
        custom_fields = json.loads(
            (self.app_package / "fixtures" / "custom_field.json").read_text(encoding="utf-8")
        )
        field = next(
            item for item in custom_fields
            if item["name"] == "Tax Withholding Category-dgii_withholding_type"
        )

        self.assertEqual(field["dt"], "Tax Withholding Category")
        self.assertEqual(field["fieldtype"], "Select")
        self.assertEqual(field["options"].splitlines()[1:], ["ITBIS", "ISR"])

    def test_native_withholding_categories_map_to_ir6_casillas(self):
        custom_fields = json.loads(
            (self.app_package / "fixtures" / "custom_field.json").read_text(encoding="utf-8")
        )
        field = next(
            item for item in custom_fields
            if item["name"] == "Tax Withholding Category-dgii_ir17_retention_category"
        )

        self.assertEqual(field["dt"], "Tax Withholding Category")
        self.assertEqual(field["fieldtype"], "Select")
        self.assertEqual(len(field["options"].splitlines()[1:]), 24)
        self.assertEqual(field["depends_on"], "eval:doc.dgii_withholding_type == 'ISR'")

    def test_installation_seeds_all_supported_indicator_templates(self):
        self.assertEqual(
            [(row["indicator"], row["rate"], row["not_applicable"]) for row in DEFAULT_ITEM_TAX_TEMPLATES],
            [("1", 18, 0), ("2", 16, 0), ("3", 0, 0), ("4", 0, 1)],
        )

    def test_template_setup_skips_if_mapping_field_is_not_synced(self):
        database = SimpleNamespace(has_column=Mock(return_value=False))
        fake_frappe = SimpleNamespace(db=database)

        with patch.object(installation, "frappe", fake_frappe):
            result = installation.ensure_dgii_item_tax_templates()

        self.assertEqual(result, {"created": 0, "mapped": 0, "skipped_companies": []})

    def test_template_setup_is_idempotent_for_a_company_with_one_itbis_account(self):
        templates = {}
        inserted = []

        class Row(dict):
            __getattr__ = dict.__getitem__

        class TaxTemplate:
            def __init__(self, values):
                self.values = values
                self.title = values["title"]

            def insert(self, ignore_permissions=False):
                templates[self.title] = self.title
                inserted.append(self.values)

        database = SimpleNamespace(
            has_column=Mock(return_value=True),
            get_value=lambda doctype, filters, field: templates.get(filters.get("title")),
            exists=Mock(return_value=False),
        )

        def get_all(doctype, **kwargs):
            if doctype == "Item Tax Template":
                return []
            if doctype == "Company":
                return [Row(name="Company A")]
            if doctype == "Account":
                return [Row(name="ITBIS - Company A", account_name="ITBIS")]
            return []

        fake_frappe = SimpleNamespace(
            db=database,
            get_all=get_all,
            get_doc=lambda values: TaxTemplate(values),
            logger=lambda *args: SimpleNamespace(warning=Mock()),
        )

        with patch.object(installation, "frappe", fake_frappe):
            first = installation.ensure_dgii_item_tax_templates()
            second = installation.ensure_dgii_item_tax_templates()

        self.assertEqual(first["created"], 4)
        self.assertEqual(second["created"], 0)
        self.assertEqual(len(inserted), 4)
        self.assertEqual({row["company"] for row in inserted}, {"Company A"})
        self.assertEqual(
            [row["taxes"][0]["not_applicable"] for row in inserted],
            [0, 0, 0, 1],
        )

    def test_template_setup_includes_sales_and_purchase_accounts_but_excludes_withholdings(self):
        class Row(dict):
            __getattr__ = dict.__getitem__

        database = SimpleNamespace(
            has_column=Mock(return_value=True),
            get_value=Mock(return_value=None),
            exists=Mock(return_value=False),
        )
        logger = SimpleNamespace(warning=Mock())

        def get_all(doctype, **kwargs):
            if doctype == "Item Tax Template":
                return []
            if doctype == "Company":
                return [Row(name="Company A")]
            if doctype == "Account":
                return [
                    Row(name="ITBIS Venta - A", account_name="ITBIS Venta"),
                    Row(name="ITBIS Compra - A", account_name="ITBIS Compra"),
                    Row(name="ITBIS Retenido - A", account_name="ITBIS Retenido"),
                ]
            return []

        fake_frappe = SimpleNamespace(
            db=database,
            get_all=get_all,
            get_doc=Mock(
                side_effect=lambda values: SimpleNamespace(
                    insert=Mock(),
                    values=values,
                )
            ),
            logger=lambda *args: logger,
        )

        with patch.object(installation, "frappe", fake_frappe):
            result = installation.ensure_dgii_item_tax_templates()

        self.assertEqual(result["created"], 4)
        self.assertEqual(result["skipped_companies"], [])
        inserted = [call.args[0] for call in fake_frappe.get_doc.call_args_list]
        for template in inserted:
            self.assertEqual(
                {tax["tax_type"] for tax in template["taxes"]},
                {"ITBIS Venta - A", "ITBIS Compra - A"},
            )


if __name__ == "__main__":
    unittest.main()