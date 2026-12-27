import sys
import unittest
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock, patch

from dgii_encf.dgii_fiscal_reports import account_mapping
from dgii_encf.dgii_fiscal_reports.doctype.dgii_ir1_account_mapping import dgii_ir1_account_mapping
from dgii_encf.dgii_fiscal_reports.ir1_account_mapping import (
	classify_taxpayer_id,
	get_ir1_line_options,
	require_taxpayer_id_type,
	validate_ir1_account_line_selection,
	validate_ir1_line_catalog_rows,
	validate_ir1_account_mapping_rows,
)
from dgii_encf.dgii_fiscal_reports.ir1_catalog import get_ir1_line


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
				{"account": "Inventory", "annex_code": "IRB", "line_code": "15", "line_label": "INVENTARIO INICIAL"},
			],
			{
				"Cash": {"company": "Persona", "root_type": "Asset", "is_group": 0},
				"Sales": {"company": "Persona", "root_type": "Income", "is_group": 0},
				"Inventory": {"company": "Persona", "root_type": "Expense", "is_group": 0},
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

	def test_catalog_lines_are_version_mapping_scoped_and_unique_per_annex(self):
		validate_ir1_line_catalog_rows(
			[
				{"annex_code": "IRA", "line_code": "1", "line_label": "Bienes"},
				{"annex_code": "IRB", "line_code": "1", "line_label": "Ingresos"},
			]
		)
		with self.assertRaisesRegex(ValueError, "código de partida IRA 1 ya está definido"):
			validate_ir1_line_catalog_rows(
				[
					{"annex_code": "IRA", "line_code": "1", "line_label": "Bienes"},
					{"annex_code": "IRA", "line_code": "1", "line_label": "Otro"},
				]
			)

	def test_account_line_selection_must_exist_for_selected_annex(self):
		catalog = [
			{"annex_code": "IRA", "line_code": "1", "line_label": "Bienes"},
			{"annex_code": "IRB", "line_code": "1", "line_label": "Ingresos"},
		]
		validate_ir1_account_line_selection(
			{"annex_code": "IRA", "line_code": "1", "line_label": "Bienes"}, catalog
		)
		with self.assertRaisesRegex(ValueError, "no está disponible en el catálogo IRA"):
			validate_ir1_account_line_selection(
				{"annex_code": "IRA", "line_code": "2", "line_label": "Ingresos"}, catalog
			)

	def test_account_line_selection_is_validated_against_the_selected_official_version(self):
		self.assertEqual(
			validate_ir1_account_line_selection(
				{
					"annex_code": "IRB",
					"line_code": "9",
					"line_label": "INGRESOS POR SALARIOS",
				},
				[],
				catalog_version="IR-1-2018",
			),
			{"code": "9", "label": "INGRESOS POR SALARIOS"},
		)
		with self.assertRaisesRegex(ValueError, "no coincide con la publicada"):
			validate_ir1_account_line_selection(
				{
					"annex_code": "IRB",
					"line_code": "9",
					"line_label": "TOTAL INGRESOS POR OPERACIONES",
				},
				[],
				catalog_version="IR-1-2018",
			)

	def test_line_options_are_filtered_by_annex_and_include_legacy_mappings(self):
		class MappingDocument:
			line_catalog = [
				{"annex_code": "IRA", "line_code": "1", "line_label": "Bienes"},
				{"annex_code": "IRB", "line_code": "1", "line_label": "Ingresos"},
			]
			accounts = [
				{"annex_code": "IRA", "line_code": "2", "line_label": "Deudas"},
				{"annex_code": "IRB", "line_code": "2", "line_label": "Gastos"},
			]

			def get(self, fieldname):
				return getattr(self, fieldname)

			def check_permission(self, permission_type):
				self.permission_type = permission_type

		mapping = MappingDocument()
		with patch.object(account_mapping.frappe, "get_doc", return_value=mapping):
			options = get_ir1_line_options("DFR-IR1-MAP-2026-00001", "IRA")

		self.assertEqual(
			options,
			[
				{"line_code": "1", "line_label": "Bienes"},
				{"line_code": "2", "line_label": "Deudas"},
			],
		)
		self.assertEqual(mapping.permission_type, "read")

	def test_mapping_rejects_formula_lines_and_incompatible_ira_root_types(self):
		line = get_ir1_line("IR-1-2018", "IRB", "14")
		with self.assertRaisesRegex(ValueError, "casilla IRB 14 es calculada"):
			validate_ir1_account_mapping_rows(
				[{"account": "Income Total", "annex_code": "IRB", "line_code": "14", "line_label": line["label"]}],
				{"Income Total": {"company": "Persona", "root_type": "Income", "is_group": 0}},
				"Persona",
				catalog_version="IR-1-2018",
			)

		line = get_ir1_line("IR-1-2018", "IRA", "1")
		with self.assertRaisesRegex(ValueError, "no corresponde al tipo de cuenta Equity"):
			validate_ir1_account_mapping_rows(
				[{"account": "Equity", "annex_code": "IRA", "line_code": "1", "line_label": line["label"]}],
				{"Equity": {"company": "Persona", "root_type": "Equity", "is_group": 0}},
				"Persona",
				catalog_version="IR-1-2018",
			)

	def test_line_options_load_all_official_items_for_the_selected_version_without_duplicates(self):
		class MappingDocument:
			catalog_version = "IR-1-2018"
			line_catalog = [{"annex_code": "IRB", "line_code": "9", "line_label": "Etiqueta antigua"}]
			accounts = [
				{"annex_code": "IRB", "line_code": "9", "line_label": "Etiqueta antigua"},
				{"annex_code": "IRB", "line_code": "9", "line_label": "Etiqueta antigua"},
			]

			def get(self, fieldname):
				return getattr(self, fieldname)

			def check_permission(self, permission_type):
				self.permission_type = permission_type

		mapping = MappingDocument()
		with patch.object(account_mapping.frappe, "get_doc", return_value=mapping):
			options = get_ir1_line_options("DFR-IR1-MAP-2026-00001", "IRB")

		self.assertEqual(len(options), 57)
		self.assertEqual(len({row["line_code"] for row in options}), 57)
		self.assertEqual(options[8], {"line_code": "9", "line_label": "INGRESOS POR SALARIOS"})
		self.assertNotIn("14", {row["line_code"] for row in options})

	def test_account_form_accepts_official_line_from_selected_mapping_version(self):
		account = {
			"name": "Salaries - Persona",
			"company": "Persona",
			"root_type": "Income",
			"is_group": 0,
			"dgii_ir1_account_mapping": "DFR-IR1-MAP-2026-00001",
			"dgii_ir1_annex_code": "IRB",
			"dgii_ir1_catalog_line": "2018-IRB-9",
			"dgii_ir1_line_code": "9",
			"dgii_ir1_line_label": "INGRESOS POR SALARIOS",
		}
		fake_frappe = SimpleNamespace(
			db=SimpleNamespace(
				get_value=Mock(
					side_effect=[
						SimpleNamespace(company="Persona", catalog_version="IR-1-2018", form_version="2026"),
						"00112345678",
						SimpleNamespace(
							form_version="IR-1-2018",
							annex_code="IRB",
							line_code="9",
							line_label="INGRESOS POR SALARIOS",
						),
					]
				)
			),
			get_doc=Mock(
				return_value={"catalog_version": "IR-1-2018", "line_catalog": [], "accounts": []}
			),
			throw=Mock(side_effect=AssertionError("No se esperaba un error de validación")),
		)
		with patch.object(account_mapping, "frappe", fake_frappe):
			account_mapping.validate_account_ir1_mapping(account)

	def test_account_form_populates_code_from_the_selected_official_catalog_line(self):
		class AccountDocument(dict):
			def __getattr__(self, fieldname):
				return self.get(fieldname)

			def __setattr__(self, fieldname, value):
				self[fieldname] = value

		account = AccountDocument(
			name="Cash - Persona",
			company="Persona",
			root_type="Asset",
			is_group=0,
			dgii_ir1_account_mapping="DFR-IR1-MAP-2026-00001",
			dgii_ir1_annex_code="IRA",
			dgii_ir1_catalog_line="2018-IRA-1",
			dgii_ir1_line_code="",
			dgii_ir1_line_label="",
		)
		fake_frappe = SimpleNamespace(
			db=SimpleNamespace(
				get_value=Mock(
					side_effect=[
						SimpleNamespace(company="Persona", catalog_version="IR-1-2018", form_version="2026"),
						"00112345678",
						SimpleNamespace(
							form_version="IR-1-2018",
							annex_code="IRA",
							line_code="1",
							line_label="INMUEBLES URBANOS: SOLARES",
						),
					]
				)
			),
			get_doc=Mock(return_value={"catalog_version": "IR-1-2018", "line_catalog": [], "accounts": []}),
			throw=Mock(side_effect=AssertionError("No se esperaba un error de validación")),
		)
		with patch.object(account_mapping, "frappe", fake_frappe):
			account_mapping.validate_account_ir1_mapping(account)

		self.assertEqual(account.dgii_ir1_line_code, "1")
		self.assertEqual(account.dgii_ir1_line_label, "INMUEBLES URBANOS: SOLARES")

	def test_account_form_rejects_catalog_line_from_another_annex(self):
		class AccountDocument(dict):
			def __getattr__(self, fieldname):
				return self.get(fieldname)

		account = AccountDocument(
			name="Cash - Persona",
			company="Persona",
			root_type="Asset",
			is_group=0,
			dgii_ir1_account_mapping="DFR-IR1-MAP-2026-00001",
			dgii_ir1_annex_code="IRA",
			dgii_ir1_catalog_line="2018-IRB-9",
			dgii_ir1_line_code="",
			dgii_ir1_line_label="",
		)
		fake_frappe = SimpleNamespace(
			db=SimpleNamespace(
				get_value=Mock(
					side_effect=[
						SimpleNamespace(company="Persona", catalog_version="IR-1-2018", form_version="2026"),
						"00112345678",
						SimpleNamespace(
							form_version="IR-1-2018",
							annex_code="IRB",
							line_code="9",
							line_label="INGRESOS POR SALARIOS",
						),
					]
				)
			),
			get_doc=Mock(return_value={"catalog_version": "IR-1-2018", "line_catalog": [], "accounts": []}),
			throw=Mock(side_effect=RuntimeError("La partida seleccionada no coincide con la versión o el anexo.")),
		)
		with (
			patch.object(account_mapping, "frappe", fake_frappe),
			patch.object(account_mapping, "_", side_effect=lambda message: message),
		):
			with self.assertRaisesRegex(RuntimeError, "no coincide con la versión o el anexo"):
				account_mapping.validate_account_ir1_mapping(account)

	def test_mapping_persists_the_official_catalog_reference_for_selected_version(self):
		row = SimpleNamespace(
			annex_code="IRB",
			line_catalog="",
			line_code="9",
			line_label="INGRESOS POR SALARIOS",
		)
		mapping = SimpleNamespace(catalog_version="IR-1-2018", get=lambda fieldname: [row])
		frappe_module = ModuleType("frappe")
		frappe_module.db = SimpleNamespace(get_value=Mock(return_value="2018-IRB-9"))
		with patch.dict(sys.modules, {"frappe": frappe_module}):
			dgii_ir1_account_mapping.DGIIIR1AccountMapping._prepare_catalog_lines(mapping)

		self.assertEqual(row.line_catalog, "2018-IRB-9")
		self.assertEqual(row.line_code, "9")
		self.assertEqual(row.line_label, "INGRESOS POR SALARIOS")
		frappe_module.db.get_value.assert_called_once()

	def test_mapping_save_accepts_unchanged_catalog_version_with_legacy_form_version(self):
		class MappingDocument:
			company = "Persona"
			catalog_version = "IR-1-2018"
			form_version = "2026"

			def get_doc_before_save(self):
				return SimpleNamespace(catalog_version="IR-1-2018", form_version="2026")

			def _prepare_catalog_lines(self):
				pass

			def _validate_unique_version(self):
				pass

			def _validate_accounts(self):
				pass

		company = SimpleNamespace(tax_id="00112345678", check_permission=Mock())
		frappe_module = SimpleNamespace(
			get_doc=Mock(return_value=company),
			throw=Mock(side_effect=RuntimeError("Crea un mapeo nuevo")),
		)
		mapping = MappingDocument()
		with (
			patch.object(dgii_ir1_account_mapping, "frappe", frappe_module),
			patch.object(dgii_ir1_account_mapping, "_", side_effect=lambda message: message),
			patch.object(dgii_ir1_account_mapping, "require_taxpayer_id_type"),
			patch.object(dgii_ir1_account_mapping, "get_supported_ir1_versions", return_value=["IR-1-2018"]),
		):
			dgii_ir1_account_mapping.DGIIIR1AccountMapping.validate(mapping)

		self.assertEqual(mapping.form_version, "IR-1-2018")
		frappe_module.throw.assert_not_called()

	def test_mapping_save_still_rejects_changing_catalog_version(self):
		class MappingDocument:
			company = "Persona"
			catalog_version = "IR-1-2017"
			form_version = "IR-1-2018"

			def get_doc_before_save(self):
				return SimpleNamespace(catalog_version="IR-1-2018", form_version="IR-1-2018")

			def _prepare_catalog_lines(self):
				pass

			def _validate_unique_version(self):
				pass

			def _validate_accounts(self):
				pass

		company = SimpleNamespace(tax_id="00112345678", check_permission=Mock())
		frappe_module = SimpleNamespace(
			get_doc=Mock(return_value=company),
			throw=Mock(side_effect=RuntimeError("Crea un mapeo nuevo")),
		)
		mapping = MappingDocument()
		with (
			patch.object(dgii_ir1_account_mapping, "frappe", frappe_module),
			patch.object(dgii_ir1_account_mapping, "_", side_effect=lambda message: message),
			patch.object(dgii_ir1_account_mapping, "require_taxpayer_id_type"),
			patch.object(dgii_ir1_account_mapping, "get_supported_ir1_versions", return_value=["IR-1-2017"]),
		):
			with self.assertRaisesRegex(RuntimeError, "Crea un mapeo nuevo"):
				dgii_ir1_account_mapping.DGIIIR1AccountMapping.validate(mapping)

	def test_line_options_reject_an_invalid_annex_without_loading_mapping(self):
		with patch.object(account_mapping.frappe, "get_doc") as get_doc:
			self.assertEqual(get_ir1_line_options("DFR-IR1-MAP-2026-00001", "IR1"), [])
		get_doc.assert_not_called()

	def test_account_form_mapping_validates_version_company_and_account_classification(self):
		account = {
			"name": "Cash - Persona",
			"company": "Persona",
			"root_type": "Asset",
			"is_group": 0,
			"dgii_ir1_account_mapping": "DFR-IR1-MAP-2026-00001",
			"dgii_ir1_annex_code": "IRA",
			"dgii_ir1_line_code": "1",
			"dgii_ir1_line_label": "Efectivo",
		}
		fake_frappe = SimpleNamespace(
			db=SimpleNamespace(
				get_value=Mock(
					side_effect=[SimpleNamespace(company="Persona", form_version="IR-1-2026"), "00112345678"]
				)
			),
			get_doc=Mock(
				return_value={
					"line_catalog": [{"annex_code": "IRA", "line_code": "1", "line_label": "Efectivo"}],
					"accounts": [],
				}
			),
			throw=Mock(side_effect=AssertionError("No se esperaba un error de validación")),
		)
		with patch.object(account_mapping, "frappe", fake_frappe):
			account_mapping.validate_account_ir1_mapping(account)

	def test_account_form_rejects_ir1_mapping_for_another_company(self):
		account = {
			"name": "Cash - Persona",
			"company": "Persona",
			"root_type": "Asset",
			"is_group": 0,
			"dgii_ir1_account_mapping": "DFR-IR1-MAP-2026-00001",
			"dgii_ir1_annex_code": "IRA",
			"dgii_ir1_line_code": "1",
			"dgii_ir1_line_label": "Efectivo",
		}
		fake_frappe = SimpleNamespace(
			db=SimpleNamespace(
				get_value=Mock(return_value=SimpleNamespace(company="Otra empresa", form_version="IR-1-2026"))
			),
			throw=Mock(side_effect=ValueError("empresa distinta")),
		)
		with (
			patch.object(account_mapping, "frappe", fake_frappe),
			patch.object(account_mapping, "_", side_effect=lambda message: message),
		):
			with self.assertRaisesRegex(ValueError, "empresa distinta"):
				account_mapping.validate_account_ir1_mapping(account)

	def test_account_form_saves_mapping_line_without_replacing_other_accounts(self):
		class MappingDocument:
			def __init__(self):
				self.accounts = [
					{"account": "Cash - Persona", "annex_code": "IRA", "line_code": "old", "line_label": "Anterior"},
					{"account": "Bank - Persona", "annex_code": "IRA", "line_code": "2", "line_label": "Bancos"},
				]
				self.save = Mock()

			def get(self, fieldname):
				return getattr(self, fieldname)

			def set(self, fieldname, value):
				setattr(self, fieldname, value)

		class AccountDocument(dict):
			def get_doc_before_save(self):
				return None

		mapping = MappingDocument()
		account = AccountDocument(
			name="Cash - Persona",
			dgii_ir1_account_mapping="DFR-IR1-MAP-2026-00001",
			dgii_ir1_annex_code="IRA",
			dgii_ir1_line_code="1",
			dgii_ir1_line_label="Efectivo",
		)
		with patch.object(account_mapping.frappe, "get_doc", return_value=mapping):
			account_mapping.sync_account_ir1_mapping(account)

		self.assertEqual(
			mapping.accounts,
			[
				{"account": "Bank - Persona", "annex_code": "IRA", "line_code": "2", "line_label": "Bancos"},
				{
					"account": "Cash - Persona",
					"annex_code": "IRA",
					"line_code": "1",
					"line_label": "Efectivo",
				},
			],
		)
		mapping.save.assert_called_once_with()

	def test_clearing_account_mapping_removes_its_old_mapping_row(self):
		class MappingDocument:
			def __init__(self):
				self.accounts = [
					{"account": "Cash - Persona", "annex_code": "IRA", "line_code": "1", "line_label": "Efectivo"}
				]
				self.saved = False

			def get(self, fieldname):
				return getattr(self, fieldname)

			def set(self, fieldname, value):
				setattr(self, fieldname, value)

			def save(self):
				self.saved = True

		class AccountDocument(dict):
			def get_doc_before_save(self):
				return {"dgii_ir1_account_mapping": "DFR-IR1-MAP-2026-00001"}

		mapping = MappingDocument()
		account = AccountDocument(name="Cash - Persona")
		with patch.object(account_mapping.frappe, "get_doc", return_value=mapping):
			account_mapping.sync_account_ir1_mapping(account)

		self.assertEqual(mapping.accounts, [])
		self.assertTrue(mapping.saved)


if __name__ == "__main__":
	unittest.main()