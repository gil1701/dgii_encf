import unittest
from decimal import Decimal

from dgii_encf.dgii_fiscal_reports.ir1_catalog import get_ir1_line
from dgii_encf.dgii_fiscal_reports.ir1_reporting import (
	build_ir1_workpaper,
	calculate_ir1_account_balances,
	get_ir1_mapping_rows,
)


class IR1ReportingTests(unittest.TestCase):
	def test_account_balances_use_year_end_for_ira_and_year_activity_for_irb(self):
		entries = [
			{"account": "Cash", "posting_date": "2025-12-31", "debit": 100, "credit": 0},
			{"account": "Cash", "posting_date": "2026-03-01", "debit": 0, "credit": 25},
			{"account": "Income", "posting_date": "2025-12-31", "debit": 0, "credit": 100},
			{"account": "Income", "posting_date": "2026-01-01", "debit": 0, "credit": 400},
			{"account": "Income", "posting_date": "2026-06-30", "debit": 50, "credit": 0},
			{"account": "Expense", "posting_date": "2026-02-01", "debit": 200, "credit": 0},
			{"account": "Cash", "posting_date": "2026-03-02", "is_cancelled": 1, "debit": 500, "credit": 0},
			{"account": "Expense", "posting_date": "2027-01-01", "debit": 900, "credit": 0},
		]

		balances = calculate_ir1_account_balances(
			entries,
			{"Cash": "Asset", "Income": "Income", "Expense": "Expense"},
			"2026-01-01",
			"2026-12-31",
		)

		self.assertEqual(balances, {
			"Cash": Decimal("75.00"),
			"Income": Decimal("350.00"),
			"Expense": Decimal("200.00"),
		})

	def test_mapping_combines_legacy_rows_with_account_classification_for_selected_mapping(self):
		rows = get_ir1_mapping_rows(
			[{"account": "Legacy Cash", "annex_code": "IRA", "line_code": "1", "line_label": "Solares"}],
			[
				{
					"name": "Account Cash",
					"dgii_ir1_account_mapping": "MAP-IR1-2026",
					"dgii_ir1_annex_code": "IRA",
					"dgii_ir1_line_code": "2",
					"dgii_ir1_line_label": "Mejoras",
				},
				{
					"name": "Other Mapping Account",
					"dgii_ir1_account_mapping": "MAP-IR1-OLD",
					"dgii_ir1_annex_code": "IRA",
					"dgii_ir1_line_code": "3",
					"dgii_ir1_line_label": "Terrenos rurales",
				},
			],
			"MAP-IR1-2026",
		)

		self.assertEqual(
			[(row["account"], row["line_code"]) for row in rows],
			[("Legacy Cash", "1"), ("Account Cash", "2")],
		)

	def test_workpaper_uses_official_2018_annex_order_codes_and_derived_totals(self):
		def mapping(account, annex, code, root_type):
			line = get_ir1_line("IR-1-2018", annex, code)
			return {
				"account": account,
				"annex_code": annex,
				"line_code": code,
				"line_label": line["label"],
				"root_type": root_type,
			}

		mappings = [
			mapping("Land", "IRA", "1", "Asset"),
			mapping("Mortgage Debt", "IRA", "18", "Liability"),
			mapping("Pledged Debt", "IRA", "19", "Liability"),
			mapping("Other Debt", "IRA", "20", "Liability"),
			mapping("Interest Withheld", "IRA", "22", "Asset"),
			mapping("Other Withheld", "IRA", "27", "Asset"),
			mapping("Local Sales", "IRB", "1", "Income"),
			mapping("Sales Returns", "IRB", "7", "Income"),
			mapping("Discounts", "IRB", "8", "Income"),
			mapping("Opening Inventory", "IRB", "15", "Expense"),
			mapping("Ending Inventory", "IRB", "19", "Expense"),
			mapping("Payroll", "IRB", "21", "Expense"),
		]
		balances = {
			"Land": Decimal("500"),
			"Mortgage Debt": Decimal("100"),
			"Pledged Debt": Decimal("50"),
			"Other Debt": Decimal("25"),
			"Interest Withheld": Decimal("15"),
			"Other Withheld": Decimal("5"),
			"Local Sales": Decimal("1000"),
			"Sales Returns": Decimal("-50"),
			"Discounts": Decimal("-25"),
			"Opening Inventory": Decimal("300"),
			"Ending Inventory": Decimal("-20"),
			"Payroll": Decimal("50"),
		}

		workpaper = build_ir1_workpaper(
			mappings,
			balances,
			{row["account"]: row["root_type"] for row in mappings},
			"IR-1-2018",
		)
		lines = {(row["annex_code"], row["line_code"]): row for row in workpaper["line_rows"]}

		self.assertEqual(len([row for row in workpaper["line_rows"] if row["annex_code"] == "IRA"]), 28)
		self.assertEqual(len([row for row in workpaper["line_rows"] if row["annex_code"] == "IRB"]), 67)
		self.assertEqual(lines[("IRA", "17")]["amount"], Decimal("500.00"))
		self.assertEqual(lines[("IRA", "21")]["amount"], Decimal("325.00"))
		self.assertEqual(lines[("IRA", "28")]["amount"], Decimal("20.00"))
		self.assertTrue(lines[("IRA", "28")]["is_calculated"])
		self.assertEqual(lines[("IRB", "7")]["amount"], Decimal("50.00"))
		self.assertEqual(lines[("IRB", "8")]["amount"], Decimal("25.00"))
		self.assertEqual(lines[("IRB", "14")]["amount"], Decimal("925.00"))
		self.assertEqual(lines[("IRB", "20")]["amount"], Decimal("280.00"))
		self.assertEqual(lines[("IRB", "27")]["amount"], Decimal("50.00"))
		self.assertEqual(lines[("IRB", "67")]["amount"], Decimal("595.00"))
		self.assertTrue(lines[("IRB", "67")]["is_calculated"])
		self.assertEqual(workpaper["mapped_account_count"], len(mappings))

	def test_workpaper_rejects_accounts_mapped_to_formula_casillas(self):
		line = get_ir1_line("IR-1-2018", "IRB", "14")
		with self.assertRaisesRegex(ValueError, "casilla totalizadora"):
			build_ir1_workpaper(
				[{"account": "Income Total", "annex_code": "IRB", "line_code": "14", "line_label": line["label"]}],
				{"Income Total": Decimal("10")},
				{"Income Total": "Income"},
				"IR-1-2018",
			)

	def test_2017_workpaper_calculates_its_distinct_income_and_net_benefit_formulas(self):
		def mapping(code, root_type):
			line = get_ir1_line("IR-1-2017", "IRB", code)
			return {
				"account": f"Account {code}",
				"annex_code": "IRB",
				"line_code": code,
				"line_label": line["label"],
				"root_type": root_type,
			}

		mappings = [
			mapping("1", "Income"),
			mapping("7", "Income"),
			mapping("8", "Income"),
			mapping("10", "Income"),
			mapping("16", "Expense"),
			mapping("20", "Expense"),
		]
		balances = {
			"Account 1": Decimal("500"),
			"Account 7": Decimal("-20"),
			"Account 8": Decimal("-5"),
			"Account 10": Decimal("40"),
			"Account 16": Decimal("100"),
			"Account 20": Decimal("-10"),
		}
		workpaper = build_ir1_workpaper(
			mappings,
			balances,
			{row["account"]: row["root_type"] for row in mappings},
			"IR-1-2017",
		)
		lines = {(row["annex_code"], row["line_code"]): row for row in workpaper["line_rows"]}

		self.assertEqual(lines[("IRB", "9")]["amount"], Decimal("475.00"))
		self.assertEqual(lines[("IRB", "14")]["amount"], Decimal("40.00"))
		self.assertEqual(lines[("IRB", "15")]["amount"], Decimal("515.00"))
		self.assertEqual(lines[("IRB", "21")]["amount"], Decimal("90.00"))
		self.assertEqual(lines[("IRB", "69")]["amount"], Decimal("425.00"))

	def test_workpaper_rejects_incompatible_accounts_and_unsupported_version(self):
		line = get_ir1_line("IR-1-2018", "IRA", "1")
		with self.assertRaisesRegex(ValueError, "no corresponde al tipo"):
			build_ir1_workpaper(
				[{"account": "Sales", "annex_code": "IRA", "line_code": "1", "line_label": line["label"]}],
				{"Sales": Decimal("10")},
				{"Sales": "Income"},
				"IR-1-2018",
			)
		with self.assertRaisesRegex(ValueError, "versión IR-1"):
			build_ir1_workpaper([], {}, {}, "IR-1-2026")


if __name__ == "__main__":
	unittest.main()