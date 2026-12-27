import shutil
import subprocess
import unittest

from dgii_encf.dgii_fiscal_reports.ir1_catalog import get_ir1_line
from dgii_encf.dgii_fiscal_reports.ir1_printing import render_ir1_workpaper_html


class IR1WorkpaperPrintTests(unittest.TestCase):
	def test_print_renders_2018_ira_28_total_retention_formula(self):
		line = get_ir1_line("IR-1-2018", "IRA", "28")
		report = {
			"company": "Persona Demo",
			"fiscal_year": "2026",
			"form_version": "IR-1-2018",
			"currency": "DOP",
			"generation_status": "Datos cargados",
			"line_rows": [{
				"annex_code": "IRA",
				"line_code": "28",
				"line_label": line["label"],
				"account_count": 0,
				"amount": "12.00",
				"is_calculated": 1,
			}],
		}

		rendered = render_ir1_workpaper_html(report, {"company_name": "Persona Demo", "tax_id": "00112345678"})

		self.assertIn("<tr class='calculated'>", rendered)
		self.assertIn("<td class='number'>12.00</td>", rendered)
		self.assertNotIn("fórmula(s) sin confirmar", rendered)

	@unittest.skipUnless(shutil.which("wkhtmltopdf"), "wkhtmltopdf no está disponible")
	def test_rendered_ir1_workpaper_generates_a_letter_pdf(self):
		line = get_ir1_line("IR-1-2018", "IRB", "1")
		report = {
			"company": "Persona Demo",
			"fiscal_year": "2026",
			"form_version": "IR-1-2018",
			"currency": "DOP",
			"start_date": "2026-01-01",
			"end_date": "2026-12-31",
			"generation_status": "Datos cargados",
			"line_rows": [{
				"annex_code": "IRB",
				"line_code": "1",
				"line_label": line["label"],
				"account_count": 1,
				"amount": "200.00",
				"is_calculated": 0,
			}],
			"account_rows": [],
			"unmapped_rows": [],
		}
		html = render_ir1_workpaper_html(report, {"company_name": "Persona Demo", "tax_id": "00112345678"})

		result = subprocess.run(
			["wkhtmltopdf", "--quiet", "--page-size", "Letter", "-", "-"],
			input=html.encode("utf-8"),
			stdout=subprocess.PIPE,
			stderr=subprocess.PIPE,
			check=False,
		)

		self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", errors="replace"))
		self.assertTrue(result.stdout.startswith(b"%PDF-"))

	def test_print_renders_annex_b_before_annex_a_with_dgii_catalog_labels(self):
		irb_line = get_ir1_line("IR-1-2018", "IRB", "1")
		ira_line = get_ir1_line("IR-1-2018", "IRA", "1")
		report = {
			"company": "Persona Demo",
			"fiscal_year": "2026",
			"form_version": "IR-1-2018",
			"currency": "DOP",
			"start_date": "2026-01-01",
			"end_date": "2026-12-31",
			"generation_status": "Datos cargados",
			"generated_at": "2026-12-27 13:00:00",
			"mapped_account_count": 2,
			"unmapped_account_count": 1,
			"line_rows": [
				{
					"annex_code": "IRA",
					"line_code": "1",
					"line_label": ira_line["label"],
					"account_count": 1,
					"amount": "100.00",
					"is_calculated": 0,
				},
				{
					"annex_code": "IRB",
					"line_code": "1",
					"line_label": irb_line["label"],
					"account_count": 1,
					"amount": "200.00",
					"is_calculated": 0,
				},
			],
			"account_rows": [],
			"unmapped_rows": [],
		}
		company = {"company_name": "Persona <Demo>", "tax_id": "00112345678"}

		rendered = render_ir1_workpaper_html(report, company)

		self.assertLess(rendered.index("Anexo B — Estado de resultados"), rendered.index("Anexo A — Detalle de bienes"))
		self.assertIn(irb_line["label"], rendered)
		self.assertIn(ira_line["label"], rendered)
		self.assertIn("00112345678", rendered)
		self.assertIn("Persona &lt;Demo&gt;", rendered)
		self.assertIn("<td class='number'>200.00</td>", rendered)
		self.assertIn("No es el formulario oficial ni se presenta a DGII", rendered)
		self.assertIn("1 cuenta(s) con saldo sin clasificar", rendered)

	def test_print_escapes_account_names_and_displays_empty_unmapped_lines_as_blank(self):
		line = get_ir1_line("IR-1-2018", "IRB", "1")
		report = {
			"company": "Persona Demo",
			"fiscal_year": "2026",
			"form_version": "IR-1-2018",
			"currency": "DOP",
			"start_date": "2026-01-01",
			"end_date": "2026-12-31",
			"generation_status": "Datos cargados",
			"line_rows": [{
				"annex_code": "IRB",
				"line_code": "1",
				"line_label": line["label"],
				"account_count": 0,
				"amount": "0.00",
				"is_calculated": 0,
			}],
			"account_rows": [{"account": "Expense <unsafe>", "account_name": "Name & description", "line_label": "Label <unsafe>", "amount": "10.00"}],
			"unmapped_rows": [],
		}

		rendered = render_ir1_workpaper_html(report, {"company_name": "Persona Demo", "tax_id": "00112345678"})

		self.assertIn("Expense &lt;unsafe&gt;", rendered)
		self.assertIn("Name &amp; description", rendered)
		self.assertNotIn("Expense <unsafe>", rendered)
		self.assertIn("<td class='number'></td>", rendered)


if __name__ == "__main__":
	unittest.main()