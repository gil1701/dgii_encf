import ast
import json
from pathlib import Path
import unittest


APP_ROOT = Path(__file__).resolve().parents[1] / "dgii_encf"
IR2_DOCTYPES = (
    "DGII IR2 Account Mapping",
    "DGII IR2 Account Mapping Line",
    "DGII IR2 Workpaper",
    "DGII IR2 Workpaper Line",
    "DGII IR2 Workpaper Account",
    "DGII IR2 Unmapped Account",
)


class IR2DocTypeLayoutTests(unittest.TestCase):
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
        account_table = definitions["DGII IR2 Account Mapping Line"]
        self.assertTrue(account_table["istable"])
        self.assertEqual(
            next(field for field in account_table["fields"] if field["fieldname"] == "annex_code")["options"].splitlines(),
            ["A1", "A2", "A3", "B1", "B2", "B3", "B4"],
        )

        workpaper = definitions["DGII IR2 Workpaper"]
        workpaper_fields = {field["fieldname"]: field for field in workpaper["fields"]}
        self.assertEqual(workpaper["autoname"], "DFR-IR2-.YYYY.-.#####")
        self.assertEqual(workpaper_fields["fiscal_year"]["options"], "Fiscal Year")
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
        self.assertIn('get_doc("Company", self.company).check_permission("read")', workpaper_controller)
        self.assertIn('fiscal_year.check_permission("read")', workpaper_controller)

        guide = APP_ROOT.parent / "GUIA_IR2_PAPEL_TRABAJO.md"
        self.assertTrue(guide.exists())
        self.assertIn("no presenta datos a la DGII", guide.read_text(encoding="utf-8"))
        manifest = (APP_ROOT.parent / "MANIFEST.in").read_text(encoding="utf-8")
        self.assertIn("include GUIA_IR2_PAPEL_TRABAJO.md", manifest)


if __name__ == "__main__":
    unittest.main()