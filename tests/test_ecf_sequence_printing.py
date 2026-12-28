import ast
import json
import unittest
from pathlib import Path
from types import SimpleNamespace

from jinja2 import Environment


class ECFSequencePrintingTests(unittest.TestCase):
	def setUp(self):
		self.app_path = Path(__file__).resolve().parents[1] / "dgii_encf"

	def test_sequence_doctype_allows_printing_for_existing_reader_roles(self):
		doctype = json.loads(
			(
				self.app_path
				/ "dgii_encf"
				/ "doctype"
				/ "ecf_sequence"
				/ "ecf_sequence.json"
			).read_text(encoding="utf-8")
		)
		permissions = {permission["role"]: permission for permission in doctype["permissions"]}

		self.assertEqual(doctype.get("allow_print"), 1)
		self.assertEqual(permissions["Accounts Manager"]["print"], 1)
		self.assertEqual(permissions["System Manager"]["print"], 1)
		description = next(field for field in doctype["fields"] if field["fieldname"] == "description")
		self.assertEqual(description["label"], "Descripción")
		self.assertEqual(description["fieldtype"], "Small Text")
		self.assertFalse(description.get("reqd"))
		self.assertEqual(description.get("read_only"), 1)

	def test_sequence_print_format_is_distributed_and_omits_private_anecf_payloads(self):
		format_name = "DGII e-CF Secuencia autorizada"
		print_formats = json.loads(
			(self.app_path / "fixtures" / "print_format.json").read_text(encoding="utf-8")
		)
		print_format = next(item for item in print_formats if item["name"] == format_name)
		html = print_format["html"]
		self.assertEqual(print_format["doc_type"], "ECF Sequence")
		self.assertEqual(print_format["print_format_type"], "Jinja")
		for fieldname in (
			"company",
			"ecf_type",
			"description",
			"first_number",
			"last_number",
			"next_number",
			"expiry_date",
			"disabled",
			"anecf_status",
		):
			self.assertIn(f"doc.{fieldname}", html)
		for private_field in ("anecf_signed_xml", "anecf_payload_hash", "anecf_response"):
			self.assertNotIn(private_field, html)

	def test_print_format_renders_escaped_company_and_authorized_encf_range(self):
		print_formats = json.loads(
			(self.app_path / "fixtures" / "print_format.json").read_text(encoding="utf-8")
		)
		print_format = next(
			item for item in print_formats if item["name"] == "DGII e-CF Secuencia autorizada"
		)
		doc = SimpleNamespace(
			name="SECUENCIA <1>",
			company="Empresa & Hijos",
			ecf_type="43",
			description="Rango de prueba <interno> & control",
			first_number="0000000002",
			last_number="0000000200",
			next_number="0000000002",
			expiry_date="2028-12-31",
			disabled=0,
			anecf_status="No solicitada",
			anecf_cancelled_from=None,
			anecf_cancelled_through=None,
		)

		rendered = Environment(autoescape=False).from_string(print_format["html"]).render(doc=doc)

		self.assertIn("Empresa &amp; Hijos", rendered)
		self.assertIn("Rango de prueba &lt;interno&gt; &amp; control", rendered)
		self.assertIn("E430000000002", rendered)
		self.assertIn("E430000000200", rendered)
		self.assertIn("Siguiente e-NCF disponible", rendered)
		self.assertNotIn("SECUENCIA <1>", rendered)

	def test_print_format_omits_empty_description(self):
		print_formats = json.loads(
			(self.app_path / "fixtures" / "print_format.json").read_text(encoding="utf-8")
		)
		print_format = next(
			item for item in print_formats if item["name"] == "DGII e-CF Secuencia autorizada"
		)
		doc = SimpleNamespace(
			name="sequence-1",
			company="Empresa",
			ecf_type="31",
			description="",
			first_number="0000000001",
			last_number="0000000010",
			next_number="0000000001",
			expiry_date=None,
			disabled=0,
			anecf_status="No solicitada",
			anecf_cancelled_from=None,
			anecf_cancelled_through=None,
		)

		rendered = Environment(autoescape=False).from_string(print_format["html"]).render(doc=doc)

		self.assertNotIn("<th>Descripción</th>", rendered)

	def test_after_migrate_print_format_repair_preserves_sequence_description(self):
		printing_path = (
			self.app_path
			/ "dgii_encf"
			/ "doctype"
			/ "ecf_document"
			/ "printing.py"
		)
		printing_source = printing_path.read_text(encoding="utf-8")
		module = ast.parse(printing_source)
		ensure_function = next(
			node
			for node in module.body
			if isinstance(node, ast.FunctionDef) and node.name == "ensure_ecf_print_formats"
		)
		ensure_source = ast.get_source_segment(printing_source, ensure_function)

		self.assertIn("{% if doc.description %}", ensure_source)
		self.assertIn("{{ doc.description | e }}", ensure_source)

	def test_native_invoice_ri_formats_are_repaired_and_registered(self):
		printing_path = (
			self.app_path
			/ "dgii_encf"
			/ "doctype"
			/ "ecf_document"
			/ "printing.py"
		)
		printing_source = printing_path.read_text(encoding="utf-8")
		module = ast.parse(printing_source)
		ensure_function = next(
			node
			for node in module.body
			if isinstance(node, ast.FunctionDef) and node.name == "ensure_ecf_print_formats"
		)
		ensure_source = ast.get_source_segment(printing_source, ensure_function)

		for format_name, doctype in (
			("DGII e-CF RI - Sales Invoice", "Sales Invoice"),
			("DGII e-CF RI - Purchase Invoice", "Purchase Invoice"),
		):
			with self.subTest(format_name=format_name):
				self.assertIn(f'"name": "{format_name}"', ensure_source)
				self.assertIn(f'"doc_type": "{doctype}"', ensure_source)
				self.assertIn(f"ecf_invoice_print_html('{doctype}', doc.name)", ensure_source)

		for format_name, doctype, ecf_type in (
			("DGII e-CF RI - Sales Credit Note", "Sales Invoice", "34"),
			("DGII e-CF RI - Sales Debit Note", "Sales Invoice", "33"),
			("DGII e-CF RI - Purchase Credit Note", "Purchase Invoice", "34"),
			("DGII e-CF RI - Purchase Debit Note", "Purchase Invoice", "33"),
		):
			with self.subTest(format_name=format_name):
				self.assertIn(f'"name": "{format_name}"', ensure_source)
				self.assertIn(f'"doc_type": "{doctype}"', ensure_source)
				self.assertIn(f"ecf_note_print_html('{doctype}', doc.name, '{ecf_type}')", ensure_source)

	def test_print_format_is_included_in_fixtures_migration_and_installation_checks(self):
		format_name = "DGII e-CF Secuencia autorizada"
		hooks = (self.app_path / "hooks.py").read_text(encoding="utf-8")
		printing = (
			self.app_path
			/ "dgii_encf"
			/ "doctype"
			/ "ecf_document"
			/ "printing.py"
		).read_text(encoding="utf-8")
		installation = (self.app_path / "installation.py").read_text(encoding="utf-8")

		self.assertIn(f'"{format_name}"', hooks)
		self.assertIn(f'"name": "{format_name}"', printing)
		self.assertIn(f'"{format_name}"', installation)

	def test_bulk_print_action_uses_filtered_records_and_native_pdf_endpoint(self):
		hooks = (self.app_path / "hooks.py").read_text(encoding="utf-8")
		list_script = (
			self.app_path / "public" / "js" / "ecf_sequence_list.js"
		).read_text(encoding="utf-8")

		self.assertIn('"/assets/dgii_encf/js/ecf_sequence_list.js"', hooks)
		self.assertIn('"Accounts Manager", "System Manager"', list_script)
		self.assertIn("get_filters_for_args()", list_script)
		self.assertIn('method: "frappe.client.get_count"', list_script)
		self.assertIn('method: "frappe.client.get_list"', list_script)
		self.assertIn("MAX_SEQUENCE_BULK_PRINT = 500", list_script)
		self.assertIn('method: "frappe.utils.print_format.download_multi_pdf_async"', list_script)
		self.assertIn('"DGII e-CF Secuencia autorizada"', list_script)
		for private_field in ("anecf_signed_xml", "anecf_payload_hash", "anecf_response"):
			self.assertNotIn(private_field, list_script)

	def test_sequence_list_script_is_loaded_as_a_desk_asset(self):
		hooks = (self.app_path / "hooks.py").read_text(encoding="utf-8")
		self.assertIn('"/assets/dgii_encf/js/ecf_sequence_list.js"', hooks)
		self.assertIn('"/assets/dgii_encf/js/ecf_type_labels.js"', hooks)


if __name__ == "__main__":
	unittest.main()