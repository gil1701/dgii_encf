import unittest
from datetime import datetime
from decimal import Decimal

from dgii_encf.dgii_fiscal_reports.ir2_reporting import (
	build_ir2_workpaper,
	calculate_ir2_account_balances,
	calculate_ir2_cost_of_sales,
	calculate_ir2_cost_of_sales_difference,
	get_ir2_mapping_rows,
	validate_ir2_account_mapping,
)


class IR2ReportingTests(unittest.TestCase):
	def test_annex_d_cost_of_sales_uses_official_formula_and_requires_all_inputs(self):
		self.assertEqual(
			calculate_ir2_cost_of_sales(Decimal("1500"), Decimal("8000"), Decimal("500"), Decimal("100"), Decimal("2000")),
			Decimal("8100.00"),
		)
		self.assertIsNone(calculate_ir2_cost_of_sales(Decimal("1500"), None, 0, 0, 0))
		self.assertEqual(
			calculate_ir2_cost_of_sales_difference(Decimal("8100.00"), 7999.99),
			Decimal("100.01"),
		)
		self.assertIsNone(calculate_ir2_cost_of_sales_difference(Decimal("8100.00"), None))
		with self.assertRaisesRegex(ValueError, "no pueden ser negativos"):
			calculate_ir2_cost_of_sales(0, -1, 0, 0, 0)

	def test_account_balances_use_year_to_date_for_balance_sheet_and_period_for_results(self):
		entries = [
			{"account": "Cash", "posting_date": "2025-12-31", "debit": 100, "credit": 0},
			{"account": "Cash", "posting_date": "2026-03-01", "debit": 0, "credit": 25},
			{"account": "Cash", "posting_date": datetime(2026, 6, 30, 23, 59), "debit": 10, "credit": 0},
			{"account": "Sales", "posting_date": "2025-12-31", "debit": 0, "credit": 100},
			{"account": "Sales", "posting_date": "2026-01-01", "debit": 0, "credit": 400},
			{"account": "Sales", "posting_date": "2026-06-30", "debit": 50, "credit": 0},
			{"account": "Expenses", "posting_date": "2026-02-01", "debit": 200, "credit": 0},
			{
				"account": "Expenses",
				"posting_date": "2026-06-30",
				"voucher_type": "Period Closing Voucher",
				"debit": 0,
				"credit": 200,
			},
			{"account": "Cash", "posting_date": "2026-03-02", "is_cancelled": 1, "debit": 500, "credit": 0},
			{"account": "Cash", "posting_date": "2026-03-03", "docstatus": 0, "debit": 500, "credit": 0},
			{"account": "Cash", "posting_date": "2026-07-01", "debit": 900, "credit": 0},
		]
		root_types = {"Cash": "Asset", "Sales": "Income", "Expenses": "Expense"}

		balances = calculate_ir2_account_balances(
			entries, root_types, "2026-01-01", "2026-06-30"
		)

		self.assertEqual(balances, {
			"Cash": Decimal("85.00"),
			"Sales": Decimal("350.00"),
			"Expenses": Decimal("200.00"),
		})

	def test_workpaper_groups_mapped_accounts_and_reports_nonzero_unmapped_accounts(self):
		mapping_rows = [
			{"account": "Sales A", "annex_code": "B1", "line_code": "1.1", "line_label": "Ventas"},
			{"account": "Sales B", "annex_code": "B1", "line_code": "1.1", "line_label": "Ventas"},
			{"account": "Cash", "annex_code": "A1", "line_code": "1.1", "line_label": "Efectivo"},
		]
		balances = {
			"Sales A": Decimal("100.00"),
			"Sales B": Decimal("50.00"),
			"Cash": Decimal("20.00"),
			"Unmapped Expense": Decimal("-5.00"),
			"Zero Balance": Decimal("0.00"),
		}
		root_types = {
			"Sales A": "Income",
			"Sales B": "Income",
			"Cash": "Asset",
			"Unmapped Expense": "Expense",
			"Zero Balance": "Expense",
		}

		workpaper = build_ir2_workpaper(mapping_rows, balances, root_types)

		self.assertEqual(
			[(row["annex_code"], row["line_code"], row["amount"]) for row in workpaper["line_rows"]],
			[("A1", "1.1", Decimal("20.00")), ("B1", "1.1", Decimal("150.00"))],
		)
		self.assertEqual(workpaper["mapped_account_count"], 3)
		self.assertEqual(workpaper["unmapped_account_count"], 1)
		self.assertEqual(workpaper["unmapped_rows"][0]["account"], "Unmapped Expense")
		self.assertEqual(workpaper["unmapped_rows"][0]["amount"], Decimal("-5.00"))

	def test_cost_of_goods_sold_accounts_are_reconciliation_only_not_a_b1_partida(self):
		workpaper = build_ir2_workpaper(
			[{"account": "Sales", "annex_code": "B1", "line_code": "1.1", "line_label": "Ventas"}],
			{"Sales": Decimal("500"), "COGS": Decimal("200"), "Other Expense": Decimal("50")},
			{"Sales": "Income", "COGS": "Expense", "Other Expense": "Expense"},
			cost_of_sales_accounts={"COGS"},
		)

		self.assertEqual([(row["annex_code"], row["line_code"]) for row in workpaper["line_rows"]], [("B1", "1.1")])
		self.assertEqual(workpaper["annex_d_ledger_cost_of_sales"], Decimal("200.00"))
		self.assertEqual([row["account"] for row in workpaper["unmapped_rows"]], ["Other Expense"])
		cogs_row = next(row for row in workpaper["account_rows"] if row["account"] == "COGS")
		self.assertEqual(cogs_row["annex_code"], "D (contable)")
		self.assertIn("no es casilla DGII", cogs_row["line_label"])

	def test_cost_of_goods_sold_account_cannot_be_mapped_to_b1(self):
		with self.assertRaisesRegex(ValueError, "se concilian con el Anexo D"):
			validate_ir2_account_mapping(
				{
					"name": "COGS",
					"company": "Company",
					"root_type": "Expense",
					"account_type": "Cost of Goods Sold",
					"dgii_ir2_account_mapping": "MAP",
					"dgii_ir2_annex_code": "B1",
					"dgii_ir2_line_code": "7.7",
					"dgii_ir2_line_label": "OTROS GASTOS",
				},
				mapping_company="Company",
			)

	def test_mapping_rejects_repeated_accounts_and_incompatible_annex_root_types(self):
		with self.assertRaisesRegex(ValueError, "más de una partida"):
			build_ir2_workpaper(
				[
					{"account": "Sales", "annex_code": "B1", "line_code": "1", "line_label": "Ventas"},
					{"account": "Sales", "annex_code": "B1", "line_code": "2", "line_label": "Otros ingresos"},
				],
				{"Sales": Decimal("10.00")},
				{"Sales": "Income"},
			)

		with self.assertRaisesRegex(ValueError, "no corresponde al tipo de cuenta"):
			build_ir2_workpaper(
				[{"account": "Sales", "annex_code": "A1", "line_code": "1", "line_label": "Ventas"}],
				{"Sales": Decimal("10.00")},
				{"Sales": "Income"},
			)

	def test_one_partida_cannot_have_conflicting_labels(self):
		with self.assertRaisesRegex(ValueError, "descripciones distintas"):
			build_ir2_workpaper(
				[
					{"account": "Sales A", "annex_code": "B1", "line_code": "1", "line_label": "Ventas"},
					{"account": "Sales B", "annex_code": "B1", "line_code": "1", "line_label": "Ingresos"},
				],
				{"Sales A": Decimal("10.00"), "Sales B": Decimal("5.00")},
				{"Sales A": "Income", "Sales B": "Income"},
			)

	def test_numeric_line_codes_are_sorted_naturally(self):
		mapping_rows = [
			{"account": "Sales 10", "annex_code": "B1", "line_code": "10", "line_label": "Partida 10"},
			{"account": "Sales 2", "annex_code": "B1", "line_code": "2", "line_label": "Partida 2"},
			{"account": "Sales 1", "annex_code": "B1", "line_code": "1", "line_label": "Partida 1"},
		]
		balances = {row["account"]: Decimal("1.00") for row in mapping_rows}
		root_types = {row["account"]: "Income" for row in mapping_rows}

		workpaper = build_ir2_workpaper(mapping_rows, balances, root_types)

		self.assertEqual([row["line_code"] for row in workpaper["line_rows"]], ["1", "2", "10"])

	def test_account_mappings_are_scoped_and_merged_with_legacy_rows(self):
		legacy_rows = [
			{"account": "Legacy account", "annex_code": "B1", "line_code": "2", "line_label": "Ventas"}
		]
		account_rows = [
			{
				"name": "Account mapped in form",
				"dgii_ir2_account_mapping": "MAP-2026",
				"dgii_ir2_annex_code": "B1",
				"dgii_ir2_line_code": "1",
				"dgii_ir2_line_label": "Ingresos ordinarios",
			},
			{
				"name": "Other version account",
				"dgii_ir2_account_mapping": "MAP-2025",
				"dgii_ir2_annex_code": "B1",
				"dgii_ir2_line_code": "9",
				"dgii_ir2_line_label": "Clasificación anterior",
			},
		]

		rows = get_ir2_mapping_rows(legacy_rows, account_rows, "MAP-2026")

		self.assertEqual(
			[(row["account"], row["line_code"]) for row in rows],
			[("Legacy account", "2"), ("Account mapped in form", "1")],
		)

	def test_account_and_legacy_classifications_must_not_conflict(self):
		with self.assertRaisesRegex(ValueError, "clasificación distinta"):
			get_ir2_mapping_rows(
				[
					{"account": "Sales", "annex_code": "B1", "line_code": "1", "line_label": "Ventas"}
				],
				[
					{
						"name": "Sales",
						"dgii_ir2_account_mapping": "MAP-2026",
						"dgii_ir2_annex_code": "B1",
						"dgii_ir2_line_code": "2",
						"dgii_ir2_line_label": "Otros ingresos",
					}
				],
				"MAP-2026",
			)

	def test_account_mapping_rejects_partial_or_wrong_company_classification(self):
		account = {
			"company": "Company A",
			"is_group": 0,
			"root_type": "Income",
			"dgii_ir2_account_mapping": "MAP-2026",
			"dgii_ir2_annex_code": "B1",
			"dgii_ir2_line_code": "1",
			"dgii_ir2_line_label": "Ingresos",
		}
		validate_ir2_account_mapping(account, mapping_company="Company A")
		validate_ir2_account_mapping(
			{
				**account,
				"dgii_ir2_line_code": "1.1",
				"dgii_ir2_line_label": "INGRESOS VENTAS LOCALES",
			},
			mapping_company="Company A",
			mapping_version="IR-2-2026",
		)

		with self.assertRaisesRegex(ValueError, "Completa el anexo"):
			validate_ir2_account_mapping({**account, "dgii_ir2_line_label": ""}, "Company A")
		with self.assertRaisesRegex(ValueError, "misma empresa"):
			validate_ir2_account_mapping(account, mapping_company="Company B")
		with self.assertRaisesRegex(ValueError, "cuentas agrupadoras"):
			validate_ir2_account_mapping({**account, "is_group": 1}, "Company A")
		with self.assertRaisesRegex(ValueError, "no corresponde al tipo"):
			validate_ir2_account_mapping(
				{**account, "dgii_ir2_annex_code": "A1"}, "Company A"
			)
		with self.assertRaisesRegex(ValueError, "no existe en el catálogo oficial"):
			validate_ir2_account_mapping(
				{
					**account,
					"dgii_ir2_line_code": "999",
					"dgii_ir2_line_label": "Partida inventada",
				},
				"Company A",
				"IR-2-2026",
			)


if __name__ == "__main__":
	unittest.main()