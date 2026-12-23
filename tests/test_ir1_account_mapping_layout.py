import ast
import json
from pathlib import Path
import unittest


APP_ROOT = Path(__file__).resolve().parents[1] / "dgii_encf"
IR1_DOCTYPES = ("DGII IR1 Account Mapping", "DGII IR1 Account Mapping Line")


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
		self.assertTrue(fields["form_version"]["reqd"])
		self.assertEqual(fields["accounts"]["options"], "DGII IR1 Account Mapping Line")

		line = definitions["DGII IR1 Account Mapping Line"]
		line_fields = {field["fieldname"]: field for field in line["fields"]}
		self.assertEqual(line_fields["annex_code"]["options"].splitlines(), ["IRA", "IRB"])
		self.assertEqual(line_fields["line_code"]["fieldtype"], "Data")
		self.assertEqual(line_fields["line_label"]["fieldtype"], "Data")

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

		installation_source = (APP_ROOT / "installation.py").read_text(encoding="utf-8")
		for doctype_name in IR1_DOCTYPES:
			self.assertIn(f'"{doctype_name}"', installation_source)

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


if __name__ == "__main__":
	unittest.main()