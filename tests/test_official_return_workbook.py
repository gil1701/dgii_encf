import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from decimal import Decimal
from datetime import datetime
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from lxml import etree as LXML_ET

from dgii_encf.dgii_fiscal_reports.official_return_workbook import (
	build_ir1_workbook_updates,
	build_ir2_workbook_updates,
	get_official_return_template_path,
	render_official_return_workbook,
	save_official_return_workbook,
)
from dgii_encf.dgii_fiscal_reports.ir1_catalog import iter_ir1_catalog_lines
from dgii_encf.dgii_fiscal_reports.ir2_catalog import iter_ir2_catalog_lines


NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}


class OfficialReturnWorkbookTests(unittest.TestCase):
	def test_ir1_maps_workpaper_lines_to_2018_annexes_without_replacing_formulas(self):
		workpaper = {
			"form_version": "IR-1-2018",
			"irb_line_rows": [{"line_code": "1", "amount": Decimal("123.45")}],
			"ira_line_rows": [{"line_code": "1", "amount": Decimal("67.89")}],
		}
		updates = build_ir1_workbook_updates(workpaper)

		self.assertEqual(updates[("Anexo B", "J14")], {"type": "number", "value": Decimal("123.45")})
		self.assertEqual(updates[("Anexo A", "U16")], {"type": "number", "value": Decimal("67.89")})
		self.assertNotIn(("Anexo B", "L27"), updates)
		self.assertNotIn(("Anexo A", "U32"), updates)

	def test_ir1_2017_uses_its_own_numbered_form_rows(self):
		workpaper = {
			"form_version": "IR-1-2017",
			"irb_line_rows": [{"line_code": "1", "amount": Decimal("25.00")}],
			"ira_line_rows": [],
		}
		updates = build_ir1_workbook_updates(workpaper)

		self.assertEqual(updates[("Anexo B", "J13")]["value"], Decimal("25.00"))

	def test_ir1_2017_rejects_nonzero_amount_for_a_locked_form_cell(self):
		with self.assertRaisesRegex(ValueError, "celda de entrada desbloqueada"):
			build_ir1_workbook_updates(
				{
					"form_version": "IR-1-2017",
					"irb_line_rows": [{"line_code": "66", "amount": Decimal("1.00")}],
					"ira_line_rows": [],
				}
			)

	def test_ir2_maps_selected_profile_and_annex_d_inputs(self):
		workpaper = {
			"form_version": "IR-2-2026",
			"activity_profile": "Manufactura, Comercio, Agropecuaria",
			"line_rows": [
				{"annex_code": "A1", "line_code": "1.1", "amount": Decimal("100.00")},
				{"annex_code": "B1", "line_code": "1.1", "amount": Decimal("200.00")},
			],
			"annex_d_opening_inventory": Decimal("10.00"),
			"annex_d_local_purchases": Decimal("20.00"),
			"annex_d_import_purchases": Decimal("30.00"),
			"annex_d_itbis_to_cost": Decimal("4.00"),
			"annex_d_ending_inventory": Decimal("5.00"),
			"annex_d_cost_of_sales": Decimal("59.00"),
		}
		updates = build_ir2_workbook_updates(workpaper)

		self.assertEqual(updates[("A-1", "I17")]["value"], Decimal("100.00"))
		self.assertEqual(updates[("B-1", "I17")]["value"], Decimal("200.00"))
		self.assertEqual(updates[("D", "L56")]["value"], Decimal("10.00"))
		self.assertEqual(updates[("D", "L57")]["value"], Decimal("20.00"))
		self.assertNotIn(("D", "L61"), updates)

	def test_real_ir1_xlsx_templates_accept_updates_and_keep_formulas(self):
		for version, rows, expected_cell in (
			("IR-1-2017", [{"line_code": "1", "amount": Decimal("25.00")}], "J13"),
			("IR-1-2018", [{"line_code": "1", "amount": Decimal("25.00")}], "J14"),
		):
			with self.subTest(version=version):
				template = get_official_return_template_path(version)
				self.assertEqual(template.suffix, ".xlsx")
				workpaper = {
					"form_version": version,
					"irb_line_rows": rows,
					"ira_line_rows": [{"line_code": "1", "amount": Decimal("67.00")}],
				}
				updates = build_ir1_workbook_updates(workpaper)
				output = render_official_return_workbook(template, updates)
				with zipfile.ZipFile(template) as original, zipfile.ZipFile(BytesIO(output)) as generated:
					self.assertEqual(generated.testzip(), None)
					self.assertNotIn("xl/vbaProject.bin", original.namelist())
					self.assertNotIn("xl/vbaProject.bin", generated.namelist())
					for sheet_path, value_cell, expected_value, formula_cell in (
						("xl/worksheets/sheet3.xml", expected_cell, "25.00", "L27"),
						("xl/worksheets/sheet4.xml", "U16", "67.00", "U32"),
					):
						root = ET.fromstring(generated.read(sheet_path))
						cells = {cell.attrib["r"]: cell for cell in root.findall(".//m:sheetData/m:row/m:c", NS)}
						self.assertEqual(cells[value_cell].find("m:v", NS).text, expected_value)
						self.assertIsNotNone(cells[formula_cell].find("m:f", NS))

	def test_official_return_exports_preserve_markup_compatibility_namespace_bindings(self):
		compatibility_namespace = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
		test_cases = (
			(
				"IR-1-2017",
				build_ir1_workbook_updates,
				{
					"form_version": "IR-1-2017",
					"irb_line_rows": [{"line_code": "1", "amount": Decimal("25.00")}],
					"ira_line_rows": [{"line_code": "1", "amount": Decimal("67.00")}],
				},
			),
			(
				"IR-1-2018",
				build_ir1_workbook_updates,
				{
					"form_version": "IR-1-2018",
					"irb_line_rows": [{"line_code": "1", "amount": Decimal("25.00")}],
					"ira_line_rows": [{"line_code": "1", "amount": Decimal("67.00")}],
				},
			),
			(
				"IR-2-2026",
				build_ir2_workbook_updates,
				{
					"form_version": "IR-2-2026",
					"line_rows": [
						{"annex_code": "A1", "line_code": "1.1", "amount": Decimal("100.00")},
						{"annex_code": "B1", "line_code": "1.1", "amount": Decimal("200.00")},
					],
					"annex_d_local_purchases": Decimal("20.00"),
				},
			),
		)

		for version, update_builder, workpaper in test_cases:
			with self.subTest(version=version):
				template = get_official_return_template_path(version)
				output = render_official_return_workbook(template, update_builder(workpaper))
				with zipfile.ZipFile(template) as original, zipfile.ZipFile(BytesIO(output)) as generated:
					changed_xml_parts = [
						part
						for part in original.namelist()
						if part.endswith((".xml", ".rels")) and original.read(part) != generated.read(part)
					]
					self.assertIn("xl/workbook.xml", changed_xml_parts)
					self.assertTrue(any(part.startswith("xl/worksheets/") for part in changed_xml_parts))
					for part in changed_xml_parts:
						root = LXML_ET.fromstring(generated.read(part))
						unbound_prefixes = []
						for element in root.iter():
							prefixes = []
							ignorable = element.get(compatibility_namespace + "Ignorable")
							requires = element.get("Requires")
							for value in (ignorable, requires):
								if value:
									prefixes.extend(value.split())
							unbound_prefixes.extend(prefix for prefix in prefixes if prefix not in element.nsmap)
						self.assertEqual(unbound_prefixes, [], f"{version} {part} contiene prefijos MC sin declarar")

	def test_real_ir2_xlsx_template_accepts_updates_and_keeps_formulas(self):
		workpaper = {
			"form_version": "IR-2-2026",
			"activity_profile": "Manufactura, Comercio, Agropecuaria",
			"line_rows": [
				{"annex_code": "A1", "line_code": "1.1", "amount": Decimal("100.00")},
				{"annex_code": "B1", "line_code": "1.1", "amount": Decimal("200.00")},
			],
			"annex_d_opening_inventory": Decimal("10.00"),
			"annex_d_local_purchases": Decimal("20.00"),
			"annex_d_import_purchases": Decimal("30.00"),
			"annex_d_itbis_to_cost": Decimal("4.00"),
			"annex_d_ending_inventory": Decimal("5.00"),
		}
		template = get_official_return_template_path("IR-2-2026")
		self.assertEqual(template.suffix, ".xlsx")
		output = render_official_return_workbook(template, build_ir2_workbook_updates(workpaper))
		with zipfile.ZipFile(template) as original, zipfile.ZipFile(BytesIO(output)) as generated:
			self.assertEqual(generated.testzip(), None)
			self.assertNotIn("xl/vbaProject.bin", original.namelist())
			self.assertNotIn("xl/vbaProject.bin", generated.namelist())
			for sheet_path, value_cell, formula_cell, expected_value in (
				("xl/worksheets/sheet4.xml", "I17", "I16", "100.00"),
				("xl/worksheets/sheet7.xml", "I17", "I16", "200.00"),
				("xl/worksheets/sheet3.xml", "L56", "L61", "10.00"),
			):
				root = ET.fromstring(generated.read(sheet_path))
				cells = {cell.attrib["r"]: cell for cell in root.findall(".//m:sheetData/m:row/m:c", NS)}
				self.assertEqual(cells[value_cell].find("m:v", NS).text, expected_value)
				self.assertIsNotNone(cells[formula_cell].find("m:f", NS))

	def test_all_catalog_lines_fit_unlocked_input_cells_in_their_real_templates(self):
		for version in ("IR-1-2017", "IR-1-2018"):
			with self.subTest(version=version):
				annexes = {"IRA": [], "IRB": []}
				for row in iter_ir1_catalog_lines(version):
					annexes[row["annex_code"]].append({"line_code": row["line_code"], "amount": Decimal("0")})
				updates = build_ir1_workbook_updates(
					{
						"form_version": version,
						"ira_line_rows": annexes["IRA"],
						"irb_line_rows": annexes["IRB"],
					}
				)
				output = render_official_return_workbook(get_official_return_template_path(version), updates)
				with zipfile.ZipFile(BytesIO(output)) as generated:
					self.assertEqual(generated.testzip(), None)

		ir2_rows = [
			{
				"annex_code": row["annex_code"],
				"line_code": row["line_code"],
				"amount": Decimal("0"),
			}
			for row in iter_ir2_catalog_lines()
		]
		ir2_updates = build_ir2_workbook_updates({"form_version": "IR-2-2026", "line_rows": ir2_rows})
		ir2_output = render_official_return_workbook(get_official_return_template_path("IR-2-2026"), ir2_updates)
		with zipfile.ZipFile(BytesIO(ir2_output)) as generated:
			self.assertEqual(generated.testzip(), None)

	def test_export_saves_private_xlsx_only_after_review_and_account_mapping(self):
		report = _fake_ir1_report()
		file_doc = SimpleNamespace(file_name="synthetic-ir1.xlsx", file_url="/private/files/synthetic-ir1.xlsx")
		with (
			patch("frappe.utils.now_datetime", return_value=datetime(2026, 12, 27, 15, 0, 0)),
			patch("frappe.utils.file_manager.save_file", return_value=file_doc) as save_file,
		):
			result = save_official_return_workbook(report, build_ir1_workbook_updates)

		report.check_permission.assert_called_once_with("write")
		save_file.assert_called_once()
		self.assertEqual(save_file.call_args.kwargs["is_private"], 1)
		self.assertTrue(save_file.call_args.args[0].endswith(".xlsx"))
		self.assertEqual(result["file_url"], file_doc.file_url)
		self.assertTrue(result["draft"])
		with zipfile.ZipFile(BytesIO(save_file.call_args.args[1])) as generated:
			self.assertEqual(generated.testzip(), None)

	def test_export_rejects_unconfirmed_fields_and_unmapped_accounts(self):
		for field_updates, message in (
			({"manual_inputs_confirmed": 0}, "confirma los campos pendientes"),
			({"unmapped_account_count": 1}, "cuentas con saldo sin clasificar"),
		):
			report = _fake_ir1_report()
			for fieldname, value in field_updates.items():
				setattr(report, fieldname, value)
			with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
				save_official_return_workbook(report, build_ir1_workbook_updates)

	def test_manual_inputs_preserve_formula_cells_in_xlsx(self):
		template = _create_synthetic_workbook()
		self.addCleanup(template.unlink, missing_ok=True)
		manual_fields = [
			{
				"sheet_name": "Formulario",
				"cell_reference": "A1",
				"value_type": "Texto",
				"value": "00123456789",
			}
		]

		output = render_official_return_workbook(template, {}, manual_fields)
		with zipfile.ZipFile(BytesIO(output)) as generated:
			self.assertNotIn("xl/vbaProject.bin", generated.namelist())
			root = ET.fromstring(generated.read("xl/worksheets/sheet1.xml"))
			cells = {cell.attrib["r"]: cell for cell in root.findall(".//m:sheetData/m:row/m:c", NS)}
			self.assertEqual(cells["A1"].find("m:is/m:t", NS).text, "00123456789")
			self.assertEqual(cells["B1"].find("m:f", NS).text, "1+1")

	def test_manual_text_that_looks_like_a_formula_stays_text(self):
		template = _create_synthetic_workbook()
		self.addCleanup(template.unlink, missing_ok=True)
		manual_fields = [
			{
				"sheet_name": "Formulario",
				"cell_reference": "A1",
				"value_type": "Texto",
				"value": "=WEBSERVICE(\"https://example.invalid\")",
			}
		]

		output = render_official_return_workbook(template, {}, manual_fields)
		with zipfile.ZipFile(BytesIO(output)) as generated:
			root = ET.fromstring(generated.read("xl/worksheets/sheet1.xml"))
			cell = next(cell for cell in root.findall(".//m:sheetData/m:row/m:c", NS) if cell.attrib["r"] == "A1")
			self.assertIsNone(cell.find("m:f", NS))
			self.assertEqual(cell.find("m:is/m:t", NS).text, '=WEBSERVICE("https://example.invalid")')

	def test_manual_input_rejects_formula_locked_and_duplicate_cells(self):
		template = _create_synthetic_workbook()
		self.addCleanup(template.unlink, missing_ok=True)
		formula_field = _manual_field("B1", "10")
		locked_field = _manual_field("C1", "10")
		duplicate_fields = [_manual_field("A1", "first"), _manual_field("A1", "second")]

		for fields, message in (
			([formula_field], "fórmula"),
			([locked_field], "desbloqueada"),
			(duplicate_fields, "duplicada"),
		):
			with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
				render_official_return_workbook(template, {}, fields)


def _manual_field(cell, value):
	return {
		"sheet_name": "Formulario",
		"cell_reference": cell,
		"value_type": "Texto",
		"value": value,
	}


def _fake_ir1_report():
	class Mapping(dict):
		__getattr__ = dict.__getitem__

	return SimpleNamespace(
		doctype="DGII IR1 Workpaper",
		name="SYNTHETIC-IR1-WORKPAPER",
		generation_status="Datos cargados",
		manual_inputs_confirmed=1,
		manual_fields=[],
		unmapped_account_count=0,
		form_version="IR-1-2018",
		mapping_revision="2026-12-27 12:00:00",
		irb_line_rows=[{"line_code": "1", "amount": Decimal("250.00")}],
		ira_line_rows=[],
		check_permission=Mock(),
		_get_sources=Mock(
			return_value=(
				Mapping(catalog_version="IR-1-2018", modified="2026-12-27 12:00:00"),
				{},
			)
		),
	)


def _create_synthetic_workbook():
	with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as template:
		path = Path(template.name)
	with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as workbook:
		workbook.writestr(
			"xl/workbook.xml",
			'<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
			'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
			'<sheets><sheet name="Formulario" sheetId="1" r:id="rId1"/></sheets></workbook>',
		)
		workbook.writestr(
			"xl/_rels/workbook.xml.rels",
			'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
			'<Relationship Id="rId1" Target="worksheets/sheet1.xml" '
			'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet"/>'
			"</Relationships>",
		)
		workbook.writestr(
			"xl/styles.xml",
			'<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
			'<cellXfs count="3"><xf/><xf><protection locked="0"/></xf>'
			'<xf><protection locked="1"/></xf></cellXfs></styleSheet>',
		)
		workbook.writestr(
			"xl/worksheets/sheet1.xml",
			'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
			'<sheetData><row r="1"><c r="A1" s="1"/><c r="B1"><f>1+1</f><v>2</v></c>'
			'<c r="C1" s="2"/></row></sheetData></worksheet>',
		)
	return path


if __name__ == "__main__":
	unittest.main()