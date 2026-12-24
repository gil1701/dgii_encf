import ast
import json
from pathlib import Path
import unittest


APP_ROOT = Path(__file__).resolve().parents[1] / "dgii_encf"
IR2_DOCTYPES = (
    "DGII IR2 Account Mapping",
    "DGII IR2 Account Mapping Line",
    "DGII IR2 Catalog Line",
    "DGII IR2 Workpaper",
    "DGII IR2 Workpaper Line",
    "DGII IR2 Workpaper Account",
    "DGII IR2 Unmapped Account",
)


class IR2DocTypeLayoutTests(unittest.TestCase):
    def test_ir2_account_mapping_controller_class_matches_doctype_name(self):
        doctype_name = "DGII IR2 Account Mapping"
        expected_class = doctype_name.replace(" ", "").replace("-", "")
        controller_path = (
            APP_ROOT
            / "dgii_fiscal_reports"
            / "doctype/dgii_ir2_account_mapping/dgii_ir2_account_mapping.py"
        )
        controller = ast.parse(controller_path.read_text(encoding="utf-8"))
        class_names = {node.name for node in controller.body if isinstance(node, ast.ClassDef)}

        self.assertIn(expected_class, class_names)

    def test_ir2_account_mapping_line_controller_class_matches_doctype_name(self):
        doctype_name = "DGII IR2 Account Mapping Line"
        expected_class = doctype_name.replace(" ", "").replace("-", "")
        controller_path = (
            APP_ROOT
            / "dgii_fiscal_reports"
            / "doctype/dgii_ir2_account_mapping_line/dgii_ir2_account_mapping_line.py"
        )
        controller = ast.parse(controller_path.read_text(encoding="utf-8"))
        class_names = {node.name for node in controller.body if isinstance(node, ast.ClassDef)}

        self.assertIn(expected_class, class_names)

    def test_ir2_controllers_match_their_doctype_names(self):
        doctype_root = APP_ROOT / "dgii_fiscal_reports" / "doctype"
        for doctype_name in IR2_DOCTYPES:
            module_name = doctype_name.lower().replace(" ", "_").replace("-", "_")
            controller_path = doctype_root / module_name / f"{module_name}.py"
            controller = ast.parse(controller_path.read_text(encoding="utf-8"))
            class_names = {node.name for node in controller.body if isinstance(node, ast.ClassDef)}

            with self.subTest(doctype=doctype_name):
                self.assertIn(doctype_name.replace(" ", "").replace("-", ""), class_names)

    def test_ir2_doctypes_are_versioned_company_scoped_and_auditable(self):
        definitions = {}
        for path in (APP_ROOT / "dgii_fiscal_reports" / "doctype").glob("dgii_ir2_*/dgii_ir2_*.json"):
            definition = json.loads(path.read_text(encoding="utf-8"))
            definitions[definition["name"]] = definition

        self.assertEqual(set(definitions), set(IR2_DOCTYPES))
        mapping = definitions["DGII IR2 Account Mapping"]
        self.assertEqual(mapping["autoname"], "DFR-IR2-MAP-.YYYY.-.#####")
        mapping_fields = {field["fieldname"]: field for field in mapping["fields"]}
        self.assertEqual(mapping_fields["company"]["options"], "Company")
        self.assertIn("form_version", mapping_fields)
        self.assertIn("activity_profile", mapping_fields)
        self.assertEqual(mapping_fields["catalog_version"]["fieldtype"], "Select")
        self.assertTrue(mapping_fields["catalog_version"]["reqd"])
        self.assertEqual(mapping_fields["catalog_version"]["options"], "IR-2-2026")
        self.assertEqual(mapping_fields["catalog_activity_profile"]["fieldtype"], "Select")
        self.assertTrue(mapping_fields["catalog_activity_profile"]["reqd"])
        self.assertIn("Instituciones Electricas", mapping_fields["catalog_activity_profile"]["options"])
        for fieldname in ("form_version", "activity_profile"):
            self.assertTrue(mapping_fields[fieldname]["hidden"])
            self.assertFalse(mapping_fields[fieldname].get("reqd", 0))
        self.assertFalse(mapping_fields["accounts"].get("reqd"))
        account_table = definitions["DGII IR2 Account Mapping Line"]
        self.assertTrue(account_table["istable"])
        self.assertEqual(
            next(field for field in account_table["fields"] if field["fieldname"] == "annex_code")["options"].splitlines(),
            ["A1", "A2", "A3", "B1", "B2", "B3", "B4"],
        )
        self.assertEqual(
            next(field for field in account_table["fields"] if field["fieldname"] == "line_catalog")["options"],
            "DGII IR2 Catalog Line",
        )
        self.assertTrue(next(field for field in account_table["fields"] if field["fieldname"] == "line_code")["read_only"])

        custom_fields = json.loads(
            (APP_ROOT / "fixtures" / "custom_field.json").read_text(encoding="utf-8")
        )
        account_fields = {
            field["fieldname"]: field for field in custom_fields if field["dt"] == "Account"
        }
        self.assertEqual(
            set(account_fields),
            {
                "dgii_ir2_section",
                "dgii_ir2_account_mapping",
                "dgii_ir2_catalog_line",
                "dgii_ir2_annex_code",
                "dgii_ir2_line_code",
                "dgii_ir2_line_label",
                "dgii_ir1_section",
                "dgii_ir1_account_mapping",
                "dgii_ir1_annex_code",
                "dgii_ir1_catalog_line",
                "dgii_ir1_line_code",
                "dgii_ir1_line_label",
            },
        )
        self.assertEqual(account_fields["dgii_ir2_section"]["insert_after"], "include_in_gross")
        self.assertEqual(account_fields["dgii_ir1_section"]["insert_after"], "dgii_ir2_line_label")
        self.assertEqual(account_fields["dgii_ir2_account_mapping"]["options"], "DGII IR2 Account Mapping")
        self.assertEqual(account_fields["dgii_ir2_annex_code"]["fieldtype"], "Select")
        self.assertEqual(account_fields["dgii_ir2_catalog_line"]["options"], "DGII IR2 Catalog Line")
        self.assertEqual(account_fields["dgii_ir2_line_code"]["fetch_from"], "dgii_ir2_catalog_line.line_code")
        self.assertEqual(account_fields["dgii_ir1_account_mapping"]["options"], "DGII IR1 Account Mapping")
        self.assertEqual(account_fields["dgii_ir1_annex_code"]["options"].splitlines(), ["", "IRA", "IRB"])
        self.assertEqual(account_fields["dgii_ir1_catalog_line"]["options"], "DGII IR1 Catalog Line")
        self.assertEqual(account_fields["dgii_ir1_line_code"]["fetch_from"], "dgii_ir1_catalog_line.line_code")
        self.assertTrue(account_fields["dgii_ir1_line_code"].get("read_only", 0))
        self.assertTrue(account_fields["dgii_ir1_line_label"].get("read_only", 0))

        workpaper = definitions["DGII IR2 Workpaper"]
        workpaper_fields = {field["fieldname"]: field for field in workpaper["fields"]}
        self.assertEqual(workpaper["autoname"], "DFR-IR2-.YYYY.-.#####")
        self.assertEqual(workpaper_fields["fiscal_year"]["options"], "Fiscal Year")
        self.assertIn("annex_d_opening_inventory", workpaper_fields)
        self.assertIn("annex_d_local_purchases", workpaper_fields)
        self.assertIn("annex_d_import_purchases", workpaper_fields)
        self.assertIn("annex_d_itbis_to_cost", workpaper_fields)
        self.assertIn("annex_d_ending_inventory", workpaper_fields)
        self.assertEqual(workpaper_fields["annex_d_inputs_confirmed"]["fieldtype"], "Check")
        self.assertIn("annex_d_source_references", workpaper_fields)
        self.assertTrue(workpaper_fields["annex_d_cost_of_sales"]["read_only"])
        self.assertTrue(workpaper_fields["annex_b1_cost_of_sales"]["read_only"])
        self.assertIn("no sustituye", workpaper_fields["annex_d_ledger_cost_of_sales"]["description"])
        self.assertTrue(workpaper_fields["line_rows"]["read_only"])
        self.assertTrue(workpaper_fields["account_rows"]["read_only"])
        self.assertTrue(workpaper_fields["unmapped_rows"]["read_only"])
        for doctype_name in ("DGII IR2 Account Mapping", "DGII IR2 Workpaper"):
            permissions = {row["role"]: row for row in definitions[doctype_name]["permissions"]}
            self.assertEqual(permissions["Accounts User"]["delete"], 0)
            self.assertEqual(permissions["Accounts Manager"]["delete"], 1)

    def test_ir2_workpaper_is_connected_to_navigation_hooks_and_installation_check(self):
        hooks_tree = ast.parse((APP_ROOT / "hooks.py").read_text(encoding="utf-8"))
        doctype_js = next(
            ast.literal_eval(node.value)
            for node in hooks_tree.body
            if isinstance(node, ast.Assign)
            and any(isinstance(target, ast.Name) and target.id == "doctype_js" for target in node.targets)
        )
        self.assertEqual(doctype_js["DGII IR2 Workpaper"], "public/js/dgii_ir2_workpaper.js")
        self.assertEqual(
            doctype_js["DGII IR2 Account Mapping"], "public/js/dgii_ir2_account_mapping.js"
        )
        self.assertEqual(doctype_js["Account"], "public/js/account_ir2_mapping.js")
        doc_events = ast.literal_eval(
            next(
                node.value
                for node in hooks_tree.body
                if isinstance(node, ast.Assign) and node.targets[0].id == "doc_events"
            )
        )
        self.assertEqual(
            doc_events["Account"]["on_update"],
            "dgii_encf.dgii_fiscal_reports.account_mapping.sync_account_ir1_mapping",
        )
        self.assertIn(
            "dgii_encf.dgii_fiscal_reports.ir2_catalog.sync_ir2_catalog_lines",
            ast.literal_eval(next(node.value for node in hooks_tree.body if isinstance(node, ast.Assign) and node.targets[0].id == "after_migrate")),
        )

        catalog = json.loads(
            (APP_ROOT / "dgii_fiscal_reports" / "data" / "ir2_2026_catalog.json").read_text(encoding="utf-8")
        )
        self.assertEqual(catalog["version"], "IR-2-2026")
        self.assertIn("IR-2-2026.zip", catalog["source_url"])
        catalog_doctype = json.loads(
            (
                APP_ROOT
                / "dgii_fiscal_reports"
                / "doctype/dgii_ir2_catalog_line/dgii_ir2_catalog_line.json"
            ).read_text(encoding="utf-8")
        )
        self.assertEqual(catalog_doctype["title_field"], "line_label")
        self.assertEqual(catalog_doctype["search_fields"], "line_code,line_label,annex_code")

        sidebar = json.loads(
            (APP_ROOT / "dgii_fiscal_reports" / "sidebar" / "reportes_fiscales" / "reportes_fiscales.json").read_text(
                encoding="utf-8"
            )
        )
        links = {item.get("link_to") for item in sidebar["items"]}
        self.assertTrue({"DGII IR2 Account Mapping", "DGII IR2 Workpaper"}.issubset(links))

        installation_source = (APP_ROOT / "installation.py").read_text(encoding="utf-8")
        for doctype_name in IR2_DOCTYPES:
            self.assertIn(f'"{doctype_name}"', installation_source)

        mapping_controller = (
            APP_ROOT
            / "dgii_fiscal_reports"
            / "doctype/dgii_ir2_account_mapping/dgii_ir2_account_mapping.py"
        ).read_text(encoding="utf-8")
        workpaper_controller = (
            APP_ROOT
            / "dgii_fiscal_reports"
            / "doctype/dgii_ir2_workpaper/dgii_ir2_workpaper.py"
        ).read_text(encoding="utf-8")
        self.assertIn('frappe.get_list(\n                "Account"', mapping_controller)
        account_mapping_controller = (
            APP_ROOT / "dgii_fiscal_reports" / "account_mapping.py"
        ).read_text(encoding="utf-8")
        self.assertIn("validate_ir2_account_mapping", account_mapping_controller)
        self.assertIn('company = frappe.get_doc("Company", self.company)', workpaper_controller)
        self.assertIn('company.check_permission("read")', workpaper_controller)
        self.assertIn('fiscal_year.check_permission("read")', workpaper_controller)
        self.assertIn("get_ir2_mapping_rows(", workpaper_controller)

        guide = APP_ROOT.parent / "GUIA_IR2_PAPEL_TRABAJO.md"
        self.assertTrue(guide.exists())
        self.assertIn("no presenta datos a la DGII", guide.read_text(encoding="utf-8"))
        manifest = (APP_ROOT.parent / "MANIFEST.in").read_text(encoding="utf-8")
        self.assertIn("include GUIA_IR2_PAPEL_TRABAJO.md", manifest)


if __name__ == "__main__":
    unittest.main()