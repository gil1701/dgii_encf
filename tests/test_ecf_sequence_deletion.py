import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from dgii_encf.dgii_encf.doctype.ecf_sequence import ecf_sequence


class ECFSequenceDeletionTests(unittest.TestCase):
	def _sequence(self, **overrides):
		values = {
			"name": "sequence-43",
			"ecf_type": "43",
			"disabled": 1,
			"first_number": "0000000002",
			"next_number": "0000000002",
			"anecf_status": "No solicitada",
			"anecf_cancelled_from": None,
			"anecf_cancelled_through": None,
			"anecf_last_attempt_at": None,
			"anecf_signed_xml": None,
			"anecf_payload_hash": None,
			"anecf_response": None,
		}
		values.update(overrides)
		return SimpleNamespace(**values)

	def _fake_frappe(self, linked_document=False):
		def throw(message, exception=None):
			raise (exception or ValueError)(message)

		return SimpleNamespace(
			ValidationError=ValueError,
			throw=throw,
			db=SimpleNamespace(exists=Mock(return_value=linked_document)),
		)

	def test_disabled_unused_type_43_sequence_can_be_deleted(self):
		sequence = self._sequence()
		fake_frappe = self._fake_frappe()

		with patch.object(ecf_sequence, "frappe", fake_frappe):
			result = ecf_sequence.ECFSequence.on_trash(sequence)

		self.assertIsNone(result)
		fake_frappe.db.exists.assert_called_once_with(
			"ECF Document", {"ecf_sequence": "sequence-43"}
		)

	def test_sequences_with_history_or_non_43_type_cannot_be_deleted(self):
		cases = (
			("other type", {"ecf_type": "41"}, False),
			("active", {"disabled": 0}, False),
			("number reserved", {"next_number": "0000000003"}, False),
			("sequence exhausted", {"next_number": None}, False),
			("ANECF uncertain", {"anecf_status": "Resultado incierto"}, False),
			("ANECF payload", {"anecf_signed_xml": "/private/anecf.xml"}, False),
			("linked e-CF", {}, True),
		)

		for label, overrides, linked_document in cases:
			with self.subTest(label=label):
				sequence = self._sequence(**overrides)
				fake_frappe = self._fake_frappe(linked_document)

				with patch.object(ecf_sequence, "frappe", fake_frappe):
					with self.assertRaises(ValueError):
						ecf_sequence.ECFSequence.on_trash(sequence)

	def test_only_system_manager_has_sequence_delete_permission(self):
		app_root = Path(__file__).resolve().parents[1]
		doctype_path = (
			app_root
			/ "dgii_encf"
			/ "dgii_encf"
			/ "doctype"
			/ "ecf_sequence"
			/ "ecf_sequence.json"
		)
		doctype = json.loads(doctype_path.read_text(encoding="utf-8"))
		permissions = {permission["role"]: permission for permission in doctype["permissions"]}

		self.assertEqual(permissions["System Manager"]["delete"], 1)
		self.assertEqual(permissions["Accounts Manager"]["delete"], 0)


if __name__ == "__main__":
	unittest.main()