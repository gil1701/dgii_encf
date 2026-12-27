import ast
import json
from pathlib import Path
import unittest


APP_ROOT = Path(__file__).resolve().parents[1] / "dgii_encf"
IR1_DOCTYPES = (
	"DGII IR1 Account Mapping",
	"DGII IR1 Account Mapping Line",
	"DGII IR1 Account Mapping Catalog Line",
	"DGII IR1 Catalog Line",
	"DGII IR1 Workpaper",
	"DGII IR1 Workpaper Line",
	"DGII IR1 Workpaper Account",
	"DGII IR1 Unmapped Account",
)


class IR1AccountMappingLayoutTests(unittest.TestCase):
	def test_ir1_mapping_doctypes_and_fields_are_available(self):
		definitions = {}
		for path in (APP_ROOT / "dgii_fiscal_reports" / "doctype").glob("dgii_ir1_*/dgii_ir1_*.json"):
			definition = json.loads(path.read_text(encoding="utf-8"))
			definitions[definition["name"]] = definition

		self.assertEqual(set(definitions), set(IR1_DOCTYPES))
		mapping = definitions["DGII IR1 Account Mapping"]
		fields = {field["fieldname"]: field for field in mapping["fields"]}
		self.assertEqual(mapping["autoname"], "DFR-IR1-MAP-.YYYY.-.#####")
		self.assertEqual(fields["company"]["options"], "Company")
		self.assertEqual(fields["catalog_version"]["options"].splitlines(), ["", "IR-1-2018", "IR-1-2017"])
		self.assertTrue(fields["form_version"]["hidden"])
		self.assertTrue(fields["form_version"]["read_only"])
		self.assertEqual(fields["accounts"]["options"], "DGII IR1 Account Mapping Line")
		self.assertEqual(fields["line_catalog"]["options"], "DGII IR1 Account Mapping Catalog Line")
		self.assertIn("!doc.catalog_version", fields["line_catalog"]["depends_on"])

		line = definitions["DGII IR1 Account Mapping Line"]
		line_fields = {field["fieldname"]: field for field in line["fields"]}
		self.assertEqual(line_fields["annex_code"]["options"].splitlines(), ["IRA", "IRB"])
		self.assertEqual(line_fields["line_catalog"]["options"], "DGII IR1 Catalog Line")
		self.assertEqual(line_fields["line_code"]["fieldtype"], "Data")
		self.assertEqual(line_fields["line_label"]["fieldtype"], "Data")
		mapping_js = (APP_ROOT / "public/js/dgii_ir1_account_mapping.js").read_text(encoding="utf-8")
		self.assertIn('frm.set_query("line_catalog", "accounts"', mapping_js)
		self.assertIn('"DGII IR1 Catalog Line"', mapping_js)

		catalog = definitions["DGII IR1 Account Mapping Catalog Line"]
		catalog_fields = {field["fieldname"]: field for field in catalog["fields"]}
		self.assertTrue(catalog["istable"])
		self.assertEqual(catalog_fields["annex_code"]["options"].splitlines(), ["IRA", "IRB"])
		self.assertEqual(catalog_fields["line_code"]["fieldtype"], "Data")
		self.assertEqual(catalog_fields["line_label"]["fieldtype"], "Data")

		official_catalog = definitions["DGII IR1 Catalog Line"]
		self.assertFalse(official_catalog.get("istable"))
		self.assertTrue(all(permission.get("read") for permission in official_catalog["permissions"]))

		for doctype_name in IR1_DOCTYPES:
			module_name = doctype_name.lower().replace(" ", "_")
			controller_path = (
				APP_ROOT
				/ "dgii_fiscal_reports"
				/ "doctype"
				/ module_name
				/ f"{module_name}.py"
			)
			controller = ast.parse(controller_path.read_text(encoding="utf-8"))
			class_names = {node.name for node in controller.body if isinstance(node, ast.ClassDef)}
			self.assertIn(doctype_name.replace(" ", ""), class_names)

	def test_ir1_mapping_is_wired_to_navigation_hooks_and_installation(self):
		hooks_tree = ast.parse((APP_ROOT / "hooks.py").read_text(encoding="utf-8"))
		doctype_js = next(
			ast.literal_eval(node.value)
			for node in hooks_tree.body
			if isinstance(node, ast.Assign)
			and any(isinstance(target, ast.Name) and target.id == "doctype_js" for target in node.targets)
		)
		self.assertEqual(doctype_js["DGII IR1 Account Mapping"], "public/js/dgii_ir1_account_mapping.js")
		self.assertTrue((APP_ROOT / "public/js/dgii_ir1_account_mapping.js").is_file())

		sidebar = json.loads(
			(
				APP_ROOT
				/ "dgii_fiscal_reports/sidebar/reportes_fiscales/reportes_fiscales.json"
			).read_text(encoding="utf-8")
		)
		self.assertIn(
			"DGII IR1 Account Mapping",
			{item.get("link_to") for item in sidebar["items"]},
		)

		workspace_path = APP_ROOT / "dgii_fiscal_reports/workspace/fiscal_reports/fiscal_reports.json"
		workspace = json.loads(workspace_path.read_text(encoding="utf-8"))
		workspace_links = {
			item.get("link_to")
			for item in workspace.get("links", [])
			if item.get("type") == "Link"
		}
		self.assertIn("DGII IR1 Account Mapping", workspace_links)
		self.assertIn("DGII IR2 Account Mapping", workspace_links)
		self.assertIn("DGII IR1 Workpaper", workspace_links)

		installation_source = (APP_ROOT / "installation.py").read_text(encoding="utf-8")
		for doctype_name in IR1_DOCTYPES:
			self.assertIn(f'"{doctype_name}"', installation_source)
		hooks_source = (APP_ROOT / "hooks.py").read_text(encoding="utf-8")
		self.assertIn("ir1_catalog.sync_ir1_catalog_lines", hooks_source)
		self.assertIn("ir1_catalog.verify_ir1_catalog_lines", hooks_source)

		ir1_controller = (
			APP_ROOT
			/ "dgii_fiscal_reports/doctype/dgii_ir1_account_mapping/dgii_ir1_account_mapping.py"
		).read_text(encoding="utf-8")
		self.assertIn('require_taxpayer_id_type(company.tax_id, "IR-1")', ir1_controller)
		self.assertIn("validate_ir1_account_mapping_rows", ir1_controller)
		ir2_controller = (
			APP_ROOT
			/ "dgii_fiscal_reports/doctype/dgii_ir2_account_mapping/dgii_ir2_account_mapping.py"
		).read_text(encoding="utf-8")
		self.assertIn('require_taxpayer_id_type(company.tax_id, "IR-2")', ir2_controller)
		account_validation = (APP_ROOT / "dgii_fiscal_reports/account_mapping.py").read_text(encoding="utf-8")
		self.assertIn('require_taxpayer_id_type(company_tax_id, "IR-2")', account_validation)
		ir2_workpaper = (
			APP_ROOT
			/ "dgii_fiscal_reports/doctype/dgii_ir2_workpaper/dgii_ir2_workpaper.py"
		).read_text(encoding="utf-8")
		self.assertIn('require_taxpayer_id_type(company.tax_id, "IR-2")', ir2_workpaper)

	def test_account_form_selects_mapping_by_company_tax_identifier(self):
		account_form = (APP_ROOT / "public/js/account_ir2_mapping.js").read_text(encoding="utf-8")
		self.assertIn('.get_value("Company", company, "tax_id")', account_form)
		self.assertIn(r"/^\d{11}$/.test(identifier)", account_form)
		self.assertIn(r"/^\d{9}$/.test(identifier)", account_form)
		self.assertIn('toggle_ir2_fields(frm, false)', account_form)
		self.assertIn('toggle_ir1_fields(frm, true)', account_form)
		self.assertIn('toggle_ir2_fields(frm, true)', account_form)
		self.assertIn('frm.set_query("dgii_ir1_account_mapping"', account_form)
		self.assertIn('frappe.db.get_list("DGII IR1 Account Mapping Line"', account_form)
		self.assertIn('frm.set_query("dgii_ir1_catalog_line"', account_form)
		self.assertIn("get_ir1_catalog_filters(frm.__ir1_form_version", account_form)
		self.assertIn('"IR-1-2018"', account_form)
		self.assertIn('"IR-1-2017"', account_form)
		self.assertIn('"DGII IR1 Catalog Line"', account_form)
		self.assertIn("dgii_ir1_annex_code(frm)", account_form)
		self.assertIn("dgii_ir1_catalog_line(frm)", account_form)
		self.assertIn("if (frm.__setting_ir1_mapping_line)", account_form)
		self.assertNotIn('frappe.set_route("List", "DGII IR1 Account Mapping")', account_form)

		account_fields = {
			field["fieldname"]: field
			for field in json.loads((APP_ROOT / "fixtures/custom_field.json").read_text(encoding="utf-8"))
			if field.get("dt") == "Account"
		}
		self.assertEqual(account_fields["dgii_ir1_catalog_line"]["fieldtype"], "Link")
		self.assertEqual(account_fields["dgii_ir1_catalog_line"]["options"], "DGII IR1 Catalog Line")
		self.assertEqual(account_fields["dgii_ir1_line_code"]["fieldtype"], "Data")
		self.assertTrue(account_fields["dgii_ir1_line_code"]["read_only"])
		self.assertTrue(account_fields["dgii_ir1_line_label"]["read_only"])

		account_mapping = (APP_ROOT / "dgii_fiscal_reports/account_mapping.py").read_text(encoding="utf-8")
		self.assertIn("def validate_account_ir1_mapping", account_mapping)
		self.assertIn("def sync_account_ir1_mapping", account_mapping)
		hooks = (APP_ROOT / "hooks.py").read_text(encoding="utf-8")
		self.assertIn('"on_update": "dgii_encf.dgii_fiscal_reports.account_mapping.sync_account_ir1_mapping"', hooks)


if __name__ == "__main__":
	unittest.main()