import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from dgii_encf.dgii_encf.doctype.ecf_document import ecf_document as ecf_document_module
from dgii_encf.dgii_encf.doctype.ecf_document.ecf_type_labels import get_ecf_type_description
from dgii_encf.dgii_encf.doctype.ecf_document.printing import ECF_TYPE_LABELS
from dgii_encf.dgii_encf.doctype.ecf_sequence import ecf_sequence


class TestDocument(SimpleNamespace):
	def get(self, fieldname, default=None):
		return getattr(self, fieldname, default)

	def is_new(self):
		return getattr(self, "_is_new", True)

	def get_doc_before_save(self):
		return getattr(self, "_previous", None)


class ECFTypeDescriptionTests(unittest.TestCase):
	def setUp(self):
		self.app_path = Path(__file__).resolve().parents[1] / "dgii_encf"

	def _fake_frappe(self, source=None):
		def throw(message, exception=None):
			raise (exception or ValueError)(message)

		return SimpleNamespace(
			ValidationError=ValueError,
			db=SimpleNamespace(sql=Mock(return_value=[]), has_column=Mock(return_value=True)),
			get_cached_doc=Mock(return_value=source),
			throw=throw,
		)

	def _new_ecf_document(self, **overrides):
		values = {
			"_is_new": True,
			"company": "Test Company",
			"sales_invoice": "SINV-1",
			"purchase_invoice": None,
			"minor_expense": None,
			"ecf_type": "31",
			"ecf_type_description": "Texto ingresado manualmente",
			"encf": "E310000000001",
			"signed_xml": None,
			"dgii_status": "No enviado",
			"modified_ecf_document": None,
			"contingency_replacement": 0,
		}
		values.update(overrides)
		return TestDocument(**values)

	def test_official_ecf_type_descriptions_cover_all_supported_types(self):
		self.assertEqual(ECF_TYPE_LABELS["31"], "Factura de Crédito Fiscal Electrónica")
		self.assertEqual(
			set(ECF_TYPE_LABELS), {"31", "32", "33", "34", "41", "43", "44", "45", "46", "47"}
		)
		self.assertEqual(ECF_TYPE_LABELS["41"], "Comprobante Electrónico de Compras")
		self.assertEqual(
			ECF_TYPE_LABELS["43"], "Comprobante Electrónico para Gastos Menores"
		)
		self.assertEqual(
			get_ecf_type_description("31"), "Factura de Crédito Fiscal Electrónica"
		)
		self.assertEqual(get_ecf_type_description("unknown"), "")

	def test_sequence_description_is_read_only_and_derived_from_ecf_type(self):
		sequence_path = (
			self.app_path / "dgii_encf" / "doctype" / "ecf_sequence" / "ecf_sequence.json"
		)
		doctype = json.loads(sequence_path.read_text(encoding="utf-8"))
		description_field = next(
			field for field in doctype["fields"] if field["fieldname"] == "description"
		)
		self.assertEqual(description_field.get("read_only"), 1)

		sequence = TestDocument(
			name=None,
			company="Test Company",
			ecf_type="31",
			description="Texto ingresado manualmente",
			first_number="0000000001",
			last_number="0000000100",
			next_number=None,
			_is_new=True,
		)
		fake_frappe = self._fake_frappe()

		with patch.object(ecf_sequence, "frappe", fake_frappe):
			ecf_sequence.ECFSequence.validate(sequence)

		self.assertEqual(sequence.description, ECF_TYPE_LABELS["31"])

	def test_ecf_document_stores_type_description_and_overwrites_client_value(self):
		doctype_path = (
			self.app_path / "dgii_encf" / "doctype" / "ecf_document" / "ecf_document.json"
		)
		doctype = json.loads(doctype_path.read_text(encoding="utf-8"))
		self.assertIn("ecf_type_description", doctype["field_order"])
		description_field = next(
			field for field in doctype["fields"] if field["fieldname"] == "ecf_type_description"
		)
		self.assertEqual(description_field["read_only"], 1)

		source = SimpleNamespace(docstatus=1, company="Test Company")
		document = self._new_ecf_document()
		fake_frappe = self._fake_frappe(source)

		with (
			patch.object(ecf_document_module, "frappe", fake_frappe),
			patch.object(ecf_document_module, "ensure_electronic_invoicing_enabled"),
			patch.object(ecf_document_module, "validate_encf", side_effect=lambda encf, ecf_type: encf),
		):
			ecf_document_module.ECFDocument.validate(document)

		self.assertEqual(document.ecf_type_description, ECF_TYPE_LABELS["31"])

	def test_committed_ecf_document_keeps_its_description_snapshot(self):
		source = SimpleNamespace(docstatus=1, company="Test Company")
		original_description = "Factura de Crédito Fiscal Electrónica"
		previous = SimpleNamespace(
			dgii_status="Aceptado",
			ecf_type_description=original_description,
		)
		document = self._new_ecf_document(
			_is_new=False,
			_previous=previous,
			dgii_status="Aceptado",
			ecf_type_description="Texto manipulado",
			_validate_fiscal_payload_immutability=Mock(),
		)
		fake_frappe = self._fake_frappe(source)

		with (
			patch.object(ecf_document_module, "frappe", fake_frappe),
			patch.object(ecf_document_module, "_ecf_fiscal_payload_is_committed", return_value=True),
			patch.object(ecf_document_module, "validate_encf", side_effect=lambda encf, ecf_type: encf),
		):
			ecf_document_module.ECFDocument.validate(document)

		self.assertEqual(document.ecf_type_description, original_description)

	def test_after_migrate_backfills_sequence_and_ecf_document_descriptions(self):
		from dgii_encf import installation

		hooks = (self.app_path / "hooks.py").read_text(encoding="utf-8")
		self.assertIn("dgii_encf.installation.backfill_ecf_type_descriptions", hooks)
		fake_frappe = self._fake_frappe()

		with patch.object(installation, "frappe", fake_frappe):
			installation.backfill_ecf_type_descriptions()

		updates = [call.args[0] for call in fake_frappe.db.sql.call_args_list]
		self.assertTrue(any("tabECF Sequence" in query and "description" in query for query in updates))
		self.assertTrue(
			any("tabECF Document" in query and "ecf_type_description" in query for query in updates)
		)
		self.assertTrue(all("ecf_type = %s" in query for query in updates))


if __name__ == "__main__":
	unittest.main()