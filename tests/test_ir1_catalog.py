import sys
import unittest
from types import ModuleType
from unittest.mock import patch

from dgii_encf.dgii_fiscal_reports.ir1_catalog import (
	get_ir1_catalog,
	get_ir1_catalog_line_name,
	get_ir1_line,
	get_supported_ir1_versions,
	iter_ir1_catalog_lines,
	sync_ir1_catalog_lines,
	validate_ir1_catalog_line,
	verify_ir1_catalog_lines,
)


class IR1CatalogTests(unittest.TestCase):
	def test_official_catalogs_cover_the_two_supported_accounting_versions(self):
		catalog = get_ir1_catalog()

		self.assertEqual(get_supported_ir1_versions(), ("IR-1-2018", "IR-1-2017"))
		self.assertEqual(
			{
				version: {annex: len(data) for annex, data in version_data["annexes"].items()}
				for version, version_data in catalog["versions"].items()
			},
			{
				"IR-1-2018": {"IRA": 28, "IRB": 67},
				"IR-1-2017": {"IRA": 28, "IRB": 69},
			},
		)
		lines = list(iter_ir1_catalog_lines())
		keys = [(row["form_version"], row["annex_code"], row["line_code"]) for row in lines]
		self.assertEqual(len(lines), 192)
		self.assertEqual(len(keys), len(set(keys)))
		self.assertTrue(all(catalog["versions"][version]["source_url"].startswith("https://dgii.gov.do/") for version in catalog["versions"]))

	def test_selected_version_resolves_its_own_official_code_and_description(self):
		self.assertEqual(
			get_ir1_line("IR-1-2018", "IRB", "9")["label"],
			"INGRESOS POR SALARIOS",
		)
		self.assertTrue(get_ir1_line("IR-1-2017", "IRB", "9")["label"].startswith("TOTAL INGRESOS POR OPERACIONES"))
		self.assertEqual(get_ir1_catalog_line_name("IR-1-2018", "IRA", "1"), "2018-IRA-1")
		self.assertEqual(
			validate_ir1_catalog_line("IR-1-2018", "IRA", "1", "INMUEBLES URBANOS: SOLARES"),
			{"code": "1", "label": "INMUEBLES URBANOS: SOLARES"},
		)

	def test_catalog_validation_rejects_unknown_versions_codes_and_labels(self):
		with self.assertRaisesRegex(ValueError, "No hay un catálogo oficial instalado"):
			validate_ir1_catalog_line("IR-1-2016", "IRA", "1")
		with self.assertRaisesRegex(ValueError, "no existe en el catálogo oficial"):
			validate_ir1_catalog_line("IR-1-2018", "IRA", "999")
		with self.assertRaisesRegex(ValueError, "no coincide con la publicada"):
			validate_ir1_catalog_line("IR-1-2018", "IRA", "1", "Caja")

	def test_catalog_sync_is_idempotent_and_merges_duplicate_rows(self):
		first_line = next(iter(iter_ir1_catalog_lines()))
		rows = [
			{"name": "duplicate-a", **first_line},
			{"name": "duplicate-b", **first_line},
		]
		frappe = _FakeFrappe(rows)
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
			sync_ir1_catalog_lines()
			first_count = len(frappe.catalog)
			sync_ir1_catalog_lines()

		self.assertEqual(first_count, 192)
		self.assertEqual(len(frappe.catalog), 192)
		self.assertEqual(len(frappe.rename_calls), 1)
		self.assertTrue(frappe.rename_calls[0]["merge"])
		self.assertTrue(frappe.rename_calls[0]["ignore_permissions"])

	def test_catalog_install_verification_rejects_missing_or_duplicate_lines(self):
		rows = list(iter_ir1_catalog_lines())
		rows.pop()
		rows.append(rows[0])
		frappe_module = ModuleType("frappe")
		frappe_module.get_all = lambda *args, **kwargs: rows
		frappe_module.throw = lambda message: (_ for _ in ()).throw(RuntimeError(message))

		with patch.dict(sys.modules, {"frappe": frappe_module}):
			with self.assertRaisesRegex(RuntimeError, "catálogo IR-1"):
				verify_ir1_catalog_lines()


class _FakeFrappe:
	def __init__(self, rows):
		self.catalog = {row["name"]: dict(row) for row in rows}
		self.rename_calls = []
		self.next_name = 0
		self.db = _FakeDB(self)

	def get_all(self, doctype, filters=None, fields=None, **kwargs):
		if doctype != "DGII IR1 Catalog Line":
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
		row = self.catalog.pop(old_name)
		self.catalog[new_name] = {**row, "name": new_name}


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