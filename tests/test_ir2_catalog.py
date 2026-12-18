import unittest

from dgii_encf.dgii_fiscal_reports.ir2_catalog import (
	get_ir2_catalog,
	get_ir2_catalog_line_name,
	get_ir2_line,
	iter_ir2_catalog_lines,
	validate_ir2_catalog_line,
)


class IR2CatalogTests(unittest.TestCase):
	def test_catalog_matches_the_current_published_ir2_version(self):
		catalog = get_ir2_catalog()

		self.assertEqual(catalog["version"], "IR-2-2026")
		self.assertEqual(catalog["published_date"], "2026-09-01")
		self.assertEqual(
			{annex: len(data["items"]) for annex, data in catalog["annexes"].items()},
			{"A1": 49, "A2": 56, "A3": 39, "B1": 73, "B2": 64, "B3": 61, "B4": 66},
		)
		self.assertEqual(len(list(iter_ir2_catalog_lines())), 408)

	def test_catalog_selection_resolves_official_code_and_description(self):
		line = get_ir2_line("IR-2-2026", "B1", "1.1")

		self.assertEqual(line["label"], "INGRESOS VENTAS LOCALES")
		self.assertEqual(
			get_ir2_catalog_line_name("IR-2-2026", "B1", "1.1"),
			"2026-B1-1-1",
		)
		self.assertEqual(
			validate_ir2_catalog_line("IR-2-2026", "B1", "1.1", line["label"]),
			line,
		)

	def test_catalog_rejects_nonpublished_codes_and_mismatched_labels(self):
		with self.assertRaisesRegex(ValueError, "no existe en el catálogo oficial"):
			validate_ir2_catalog_line("IR-2-2026", "B1", "999")
		with self.assertRaisesRegex(ValueError, "no coincide con la publicada"):
			validate_ir2_catalog_line("IR-2-2026", "B1", "1.1", "Ventas")
		with self.assertRaisesRegex(ValueError, "No hay un catálogo oficial instalado"):
			validate_ir2_catalog_line("IR-2-2025", "B1", "1.1")


if __name__ == "__main__":
	unittest.main()