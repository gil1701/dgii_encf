import unittest

from dgii_encf.dgii_fiscal_reports.ir1_account_mapping import (
	classify_taxpayer_id,
	require_taxpayer_id_type,
	validate_ir1_account_mapping_rows,
)


class IR1AccountMappingTests(unittest.TestCase):
	def test_classifies_cedula_and_rnc_by_normalized_identifier_length(self):
		self.assertEqual(classify_taxpayer_id("001-1234567-8"), "cedula")
		self.assertEqual(classify_taxpayer_id("1-01-12345-6"), "rnc")
		self.assertEqual(classify_taxpayer_id("00112345678"), "cedula")
		self.assertEqual(classify_taxpayer_id("101123456"), "rnc")

	def test_ir1_and_ir2_require_the_corresponding_identifier_type(self):
		self.assertEqual(require_taxpayer_id_type("001-1234567-8", "IR-1"), "cedula")
		self.assertEqual(require_taxpayer_id_type("1-01-12345-6", "IR-2"), "rnc")
		with self.assertRaisesRegex(ValueError, "IR-1 requiere una cédula"):
			require_taxpayer_id_type("1-01-12345-6", "IR-1")
		with self.assertRaisesRegex(ValueError, "IR-2 requiere un RNC"):
			require_taxpayer_id_type("001-1234567-8", "IR-2")

	def test_rejects_missing_malformed_or_unsupported_tax_identifiers(self):
		for tax_id in (None, "", "12345678", "1234567890", "123456789012", "ABC123456"):
			with self.subTest(tax_id=tax_id):
				with self.assertRaisesRegex(ValueError, "cédula de 11 dígitos o un RNC de 9"):
					classify_taxpayer_id(tax_id)

	def test_validates_ir1_mapping_lines_against_account_company_and_root_type(self):
		validate_ir1_account_mapping_rows(
			[
				{"account": "Cash", "annex_code": "IRA", "line_code": "1", "line_label": "Efectivo"},
				{"account": "Sales", "annex_code": "IRB", "line_code": "1", "line_label": "Ingresos"},
				{"account": "Cost of Goods Sold", "annex_code": "IRB", "line_code": "2", "line_label": "Costos"},
			],
			{
				"Cash": {"company": "Persona", "root_type": "Asset", "is_group": 0},
				"Sales": {"company": "Persona", "root_type": "Income", "is_group": 0},
				"Cost of Goods Sold": {"company": "Persona", "root_type": "Expense", "is_group": 0},
			},
			"Persona",
		)

	def test_rejects_incomplete_lines_and_repeated_account_assignments(self):
		with self.assertRaisesRegex(ValueError, "código y descripción"):
			validate_ir1_account_mapping_rows(
				[{"account": "Cash", "annex_code": "IRA", "line_code": "1"}],
				{"Cash": {"company": "Persona", "root_type": "Asset", "is_group": 0}},
				"Persona",
			)

		with self.assertRaisesRegex(ValueError, "más de una partida"):
			validate_ir1_account_mapping_rows(
				[
					{"account": "Cash", "annex_code": "IRA", "line_code": "1", "line_label": "Efectivo"},
					{"account": "Cash", "annex_code": "IRA", "line_code": "2", "line_label": "Caja"},
				],
				{"Cash": {"company": "Persona", "root_type": "Asset", "is_group": 0}},
				"Persona",
			)

	def test_rejects_invalid_annex_company_or_account_type(self):
		invalid_cases = (
			(
				{"account": "Cash", "annex_code": "IR1", "line_code": "1", "line_label": "Efectivo"},
				{"Cash": {"company": "Persona", "root_type": "Asset", "is_group": 0}},
				"anexo IR-1 debe ser IRA o IRB",
			),
			(
				{"account": "Sales", "annex_code": "IRA", "line_code": "1", "line_label": "Ventas"},
				{"Sales": {"company": "Persona", "root_type": "Income", "is_group": 0}},
				"no corresponde al tipo de cuenta",
			),
			(
				{"account": "Cash", "annex_code": "IRA", "line_code": "1", "line_label": "Efectivo"},
				{"Cash": {"company": "Otra empresa", "root_type": "Asset", "is_group": 0}},
				"no existe o no pertenece a la empresa",
			),
			(
				{"account": "Cash Group", "annex_code": "IRA", "line_code": "1", "line_label": "Efectivo"},
				{"Cash Group": {"company": "Persona", "root_type": "Asset", "is_group": 1}},
				"cuentas agrupadoras",
			),
		)
		for row, account_details, message in invalid_cases:
			with self.subTest(row=row):
				with self.assertRaisesRegex(ValueError, message):
					validate_ir1_account_mapping_rows([row], account_details, "Persona")


if __name__ == "__main__":
	unittest.main()