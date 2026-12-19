import sys
import unittest
from types import ModuleType
from unittest.mock import patch

from dgii_encf.dgii_fiscal_reports.ir2_catalog import (
	get_ir2_catalog,
	get_ir2_catalog_line_name,
	get_ir2_line,
	iter_ir2_catalog_lines,
	sync_ir2_catalog_lines,
	verify_ir2_catalog_lines,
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

	def test_catalog_sync_is_idempotent_and_merges_existing_duplicates(self):
		frappe = _FakeFrappe(
			[
				{
					"name": "hash-a",
					"form_version": "IR-2-2026",
					"annex_code": "B1",
					"line_code": "1.1",
					"line_label": "INGRESOS VENTAS LOCALES",
				},
				{
					"name": "hash-b",
					"form_version": "IR-2-2026",
					"annex_code": "B1",
					"line_code": "1.1",
					"line_label": "INGRESOS VENTAS LOCALES",
				},
			]
		)
		frappe_module = ModuleType("frappe")
		frappe_module.__path__ = []
		frappe_module.db = frappe.db
		frappe_module.get_all = frappe.get_all
		frappe_module.get_doc = frappe.get_doc
		frappe_module.model = ModuleType("frappe.model")
		frappe_module.model.__path__ = []
		rename_module = ModuleType("frappe.model.rename_doc")
		rename_module.rename_doc = frappe.rename_doc
		frappe_module.model.rename_doc = rename_module

		with patch.dict(
			sys.modules,
			{
				"frappe": frappe_module,
				"frappe.model": frappe_module.model,
				"frappe.model.rename_doc": rename_module,
			},
		):
			sync_ir2_catalog_lines()
			first_count = len(frappe.catalog)
			sync_ir2_catalog_lines()

		self.assertEqual(first_count, 408)
		self.assertEqual(len(frappe.catalog), 408)
		self.assertEqual(len(frappe.rename_calls), 1)
		self.assertTrue(frappe.rename_calls[0]["merge"])
		self.assertTrue(frappe.rename_calls[0]["ignore_permissions"])

	def test_catalog_install_verification_requires_every_unique_current_line(self):
		rows = list(iter_ir2_catalog_lines())
		frappe_module = ModuleType("frappe")
		frappe_module.get_all = lambda *args, **kwargs: rows
		frappe_module.throw = lambda message: (_ for _ in ()).throw(RuntimeError(message))

		with patch.dict(sys.modules, {"frappe": frappe_module}):
			result = verify_ir2_catalog_lines()

		self.assertEqual(result, {"version": "IR-2-2026", "lines": 408})

	def test_catalog_install_verification_rejects_missing_or_duplicate_lines(self):
		rows = list(iter_ir2_catalog_lines())
		rows.pop()
		rows.append(rows[0])
		frappe_module = ModuleType("frappe")
		frappe_module.get_all = lambda *args, **kwargs: rows
		frappe_module.throw = lambda message: (_ for _ in ()).throw(RuntimeError(message))

		with patch.dict(sys.modules, {"frappe": frappe_module}):
			with self.assertRaisesRegex(RuntimeError, "catálogo IR-2"):
				verify_ir2_catalog_lines()


class _FakeFrappe:
	def __init__(self, rows):
		self.catalog = {row["name"]: dict(row) for row in rows}
		self.rename_calls = []
		self.next_name = 0
		self.db = _FakeDB(self)

	def get_all(self, doctype, filters=None, fields=None, **kwargs):
		if doctype != "DGII IR2 Catalog Line":
			return []
		filters = filters or {}
		results = []
		for row in self.catalog.values():
			if all(row.get(fieldname) == value for fieldname, value in filters.items()):
				results.append({fieldname: row.get(fieldname) for fieldname in fields or row})
		return sorted(results, key=lambda row: row["name"])

	def get_doc(self, values):
		return _FakeDocument(self, values)

	def rename_doc(self, doctype, old_name, new_name, **kwargs):
		self.rename_calls.append({"doctype": doctype, "old": old_name, "new": new_name, **kwargs})
		self.catalog.pop(old_name)


class _FakeDB:
	def __init__(self, frappe):
		self.frappe = frappe

	def exists(self, doctype, name):
		return doctype != "DocType" and name in self.frappe.catalog

	def get_value(self, doctype, name, fields, as_dict=False):
		row = self.frappe.catalog.get(name)
		if not row:
			return None
		values = {fieldname: row.get(fieldname) for fieldname in fields}
		return values if as_dict else tuple(values.values())

	def set_value(self, doctype, name, values, update_modified=False):
		self.frappe.catalog[name].update(values)


class _FakeDocument:
	def __init__(self, frappe, values):
		self.frappe = frappe
		self.values = values

	def insert(self, ignore_permissions=False):
		self.frappe.next_name += 1
		name = f"hash-new-{self.frappe.next_name}"
		self.frappe.catalog[name] = {"name": name, **self.values}


if __name__ == "__main__":
	unittest.main()