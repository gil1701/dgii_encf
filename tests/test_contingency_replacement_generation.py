import inspect
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import Mock, patch

from dgii_encf.dgii_encf.doctype.ecf_document import ecf_document


class ContingencyReplacementGenerationTests(unittest.TestCase):
    def setUp(self):
        self.exit_date = datetime(2026, 12, 1, 10, 0)
        self.receipt = SimpleNamespace(
            receipt_type="B01",
            receipt_number="B0100000001",
            issue_date=datetime(2026, 12, 1, 9, 0),
            dgii_notification_date=datetime(2026, 12, 1, 11, 0),
            dgii_notification_reference="OFV-REFERENCE-1",
            replacement_sales_invoice=None,
        )
        self.contingency = SimpleNamespace(
            status="Pendiente de regularización",
            company="ACME",
            ofv_exit_date=self.exit_date,
            receipts=[self.receipt],
        )
        self.document = SimpleNamespace(
            contingency_record="CONT-1",
            contingency_receipt_number=self.receipt.receipt_number,
            ecf_type="31",
        )
        self.invoice = SimpleNamespace(company="ACME", name="SINV-1")

    def _fake_frappe(self):
        def throw(message, exception=None):
            raise (exception or ValueError)(message)

        return SimpleNamespace(
            ValidationError=ValueError,
            get_doc=Mock(return_value=self.contingency),
            throw=throw,
        )

    def test_sales_invoice_mapping_uses_the_context_guard_before_building_reference(self):
        source = inspect.getsource(ecf_document._sales_invoice_mapping)
        self.assertIn("_contingency_replacement_reference(document, invoice)", source)

        with (
            patch.object(ecf_document, "frappe", self._fake_frappe()),
            patch.object(ecf_document, "_", side_effect=lambda message: message),
            patch.object(ecf_document, "now_datetime", return_value=datetime(2026, 12, 20, 10, 0)),
        ):
            reference = ecf_document._contingency_replacement_reference(self.document, self.invoice)

        self.assertEqual(reference["encf"], "B0100000001")
        self.assertEqual(reference["date"], self.receipt.issue_date)
        self.assertEqual(reference["modification_code"], "4")

    def test_sales_invoice_mapping_rejects_replacement_after_thirty_days(self):
        with (
            patch.object(ecf_document, "frappe", self._fake_frappe()),
            patch.object(ecf_document, "_", side_effect=lambda message: message),
            patch.object(
                ecf_document,
                "now_datetime",
                return_value=datetime(2026, 12, 31, 10, 0, 1),
            ),
        ):
            with self.assertRaisesRegex(ValueError, "30 días calendario"):
                ecf_document._contingency_replacement_reference(self.document, self.invoice)


if __name__ == "__main__":
    unittest.main()