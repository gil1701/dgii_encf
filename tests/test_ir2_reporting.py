import unittest
from datetime import datetime
from decimal import Decimal

from dgii_encf.dgii_fiscal_reports.ir2_reporting import (
    build_ir2_workpaper,
    calculate_ir2_account_balances,
)


class IR2ReportingTests(unittest.TestCase):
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


if __name__ == "__main__":
	unittest.main()