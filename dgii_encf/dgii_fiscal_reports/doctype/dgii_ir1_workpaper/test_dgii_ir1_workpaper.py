import unittest
from unittest.mock import patch

import frappe

from dgii_encf.dgii_fiscal_reports.ir1_catalog import get_ir1_line


def _is_clean_ir1_workpaper_site():
	site = getattr(frappe.local, "site", None)
	return bool(site and site.startswith("ir1-clean-"))


@unittest.skipUnless(_is_clean_ir1_workpaper_site(), "requires an isolated clean ERPNext/IR-1 site")
class IR1WorkpaperSiteTests(unittest.TestCase):
	
	def test_workpaper_loads_installed_child_tables_from_synthetic_gl_entries(self):
		frappe.set_user("Administrator")
		mapping = frappe._dict(
			name="SYNTHETIC-IR1-MAP",
			company="Synthetic IR1 Company",
			catalog_version="IR-1-2018",
			form_version="IR-1-2018",
			modified="2026-12-27 12:00:00",
			accounts=[],
		)
		fiscal_year = frappe._dict(year_start_date="2026-01-01", year_end_date="2026-12-31")
		revenue = frappe._dict(
			name="Synthetic Revenue - SIR",
			account_name="Synthetic Revenue",
			root_type="Income",
			dgii_ir1_account_mapping=mapping.name,
			dgii_ir1_annex_code="IRB",
			dgii_ir1_line_code="1",
			dgii_ir1_line_label=get_ir1_line("IR-1-2018", "IRB", "1")["label"],
		)
		land = frappe._dict(
			name="Synthetic Land - SIR",
			account_name="Synthetic Land",
			root_type="Asset",
			dgii_ir1_account_mapping=mapping.name,
			dgii_ir1_annex_code="IRA",
			dgii_ir1_line_code="1",
			dgii_ir1_line_label=get_ir1_line("IR-1-2018", "IRA", "1")["label"],
		)
		workpaper = frappe.get_doc(
			{
				"doctype": "DGII IR1 Workpaper",
				"company": mapping.company,
				"fiscal_year": "2026",
				"account_mapping": mapping.name,
			}
		)
		entries = [
			{
				"account": revenue.name,
				"posting_date": "2026-04-15",
				"voucher_type": "Sales Invoice",
				"docstatus": 1,
				"debit": 0,
				"credit": 2500,
			},
			{
				"account": land.name,
				"posting_date": "2026-12-31",
				"voucher_type": "Journal Entry",
				"docstatus": 1,
				"debit": 700,
				"credit": 0,
			},
		]
		original_get_value = frappe.db.get_value

		def get_test_value(doctype, *args, **kwargs):
			if doctype == "Company":
				return "DOP"
			return original_get_value(doctype, *args, **kwargs)

		with (
			patch.object(workpaper, "check_permission"),
			patch.object(workpaper, "_get_sources", return_value=(mapping, fiscal_year)),
			patch("dgii_encf.dgii_fiscal_reports.doctype.dgii_ir1_workpaper.dgii_ir1_workpaper.frappe.get_list", return_value=[revenue, land]),
			patch("dgii_encf.dgii_fiscal_reports.doctype.dgii_ir1_workpaper.dgii_ir1_workpaper.frappe.db.get_value", side_effect=get_test_value),
			patch("dgii_encf.dgii_fiscal_reports.doctype.dgii_ir1_workpaper.dgii_ir1_workpaper._get_grouped_ledger_entries", return_value=entries),
			patch.object(workpaper, "save"),
		):
			result = workpaper.load_ledger_balances()

		self.assertEqual(workpaper.generation_status, "Datos cargados")
		self.assertEqual(workpaper.form_version, "IR-1-2018")
		self.assertEqual(workpaper.currency, "DOP")
		self.assertEqual(len(workpaper.irb_line_rows), 67)
		self.assertEqual(len(workpaper.ira_line_rows), 28)
		self.assertEqual(workpaper.irb_line_rows[0].line_code, "1")
		self.assertEqual(workpaper.irb_line_rows[0].amount, 2500)
		self.assertEqual(workpaper.ira_line_rows[0].line_code, "1")
		self.assertEqual(workpaper.ira_line_rows[0].amount, 700)
		self.assertEqual(workpaper.ira_line_rows[27].line_code, "28")
		self.assertEqual(workpaper.ira_line_rows[27].amount, 0)
		self.assertEqual(len(workpaper.account_rows), 2)
		self.assertEqual(result["mapped_accounts"], 2)
		self.assertEqual(result["unmapped_accounts"], 0)


def run_clean_ir1_workpaper_site_test():
	if not _is_clean_ir1_workpaper_site():
		frappe.throw("Esta comprobación requiere el sitio aislado ir1-clean-.")
	case = IR1WorkpaperSiteTests()
	case.test_workpaper_loads_installed_child_tables_from_synthetic_gl_entries()
	return {"passed": True, "site": frappe.local.site, "check": "synthetic IR-1 workpaper child tables"}