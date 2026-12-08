import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock, patch

from dgii_encf.dgii_encf.doctype.ecf_technical_contingency import ecf_technical_contingency


class ECFTechnicalContingencyTests(unittest.TestCase):
    def setUp(self):
        self.started_at = datetime(2026, 12, 1, 10, 30)
        self.fake_database = SimpleNamespace(get_value=Mock(return_value=None))
        self.frappe_patch = patch.object(
            ecf_technical_contingency,
            "frappe",
            SimpleNamespace(db=self.fake_database),
        )
        self.frappe_patch.start()
        self.addCleanup(self.frappe_patch.stop)

    def make_record(self, **overrides):
        values = {
            "name": None,
            "company": "COMPANY-TEST",
            "mode": "Total",
            "affected_scope": None,
            "status": "En contingencia",
            "incident_started_at": self.started_at,
            "ofv_entry_date": self.started_at,
            "ofv_entry_reference": "OFV-ENTRY-1",
            "ofv_exit_date": None,
            "ofv_exit_reference": None,
            "receipts": [],
            "contingency_deadline": None,
            "contingency_term_status": None,
            "replacement_deadline": None,
            "replacement_deadline_status": None,
        }
        values.update(overrides)
        return SimpleNamespace(**values)

    def test_partial_contingency_requires_affected_scope(self):
        record = self.make_record(mode="Parcial")
        with self.assertRaisesRegex(ValueError, "sucursales o unidades afectadas"):
            ecf_technical_contingency.ECFTechnicalContingency._validate_record(record)

    def test_active_contingency_tracks_deadline_and_rejects_duplicate_active_record(self):
        record = self.make_record()
        with (
            patch.object(ecf_technical_contingency, "now_datetime", return_value=self.started_at + timedelta(days=5)),
            patch.object(self.fake_database, "get_value", return_value=None),
        ):
            ecf_technical_contingency.ECFTechnicalContingency._validate_record(record)
        self.assertEqual(record.contingency_deadline, self.started_at + timedelta(days=15))
        self.assertEqual(record.contingency_term_status, "En curso")

        with (
            patch.object(ecf_technical_contingency, "now_datetime", return_value=self.started_at + timedelta(days=5)),
            patch.object(
                self.fake_database,
                "get_value",
                return_value="ECF-CONT-OTHER",
            ),
            self.assertRaisesRegex(ValueError, "Ya existe una contingencia técnica activa"),
        ):
            ecf_technical_contingency.ECFTechnicalContingency._validate_record(record)

    def test_expired_active_contingency_must_be_closed_in_ofv(self):
        record = self.make_record()
        with (
            patch.object(
                ecf_technical_contingency,
                "now_datetime",
                return_value=self.started_at + timedelta(days=15, seconds=1),
            ),
            patch.object(self.fake_database, "get_value", return_value=None),
            self.assertRaisesRegex(ValueError, "plazo máximo de 15 días venció"),
        ):
            ecf_technical_contingency.ECFTechnicalContingency._validate_record(record)

    def test_exit_requires_ofv_reference_and_cannot_precede_entry(self):
        record = self.make_record(status="Pendiente de regularización", ofv_exit_date=None)
        with (
            patch.object(ecf_technical_contingency, "now_datetime", return_value=self.started_at + timedelta(days=1)),
            self.assertRaisesRegex(ValueError, "declaración de salida realizada en OFV"),
        ):
            ecf_technical_contingency.ECFTechnicalContingency._validate_record(record)
        record.ofv_exit_date = self.started_at - timedelta(seconds=1)
        record.ofv_exit_reference = "OFV-EXIT-1"
        with (
            patch.object(ecf_technical_contingency, "now_datetime", return_value=self.started_at + timedelta(days=1)),
            self.assertRaisesRegex(ValueError, "no puede ser anterior a la declaración de entrada"),
        ):
            ecf_technical_contingency.ECFTechnicalContingency._validate_record(record)

    def test_notification_must_follow_physical_receipt_and_not_be_future_dated(self):
        receipt = SimpleNamespace(
            receipt_type="B01",
            receipt_number="B0100000001",
            issue_date=self.started_at,
            dgii_notification_date=self.started_at - timedelta(seconds=1),
            dgii_notification_reference="OFV-NOT-1",
            replacement_sales_invoice=None,
            replacement_ecf_document=None,
        )
        record = self.make_record(receipts=[receipt])
        with (
            patch.object(ecf_technical_contingency, "now_datetime", return_value=self.started_at + timedelta(days=5)),
            patch.object(self.fake_database, "get_value", return_value=None),
            self.assertRaisesRegex(ValueError, "no puede ser anterior a la emisión"),
        ):
            ecf_technical_contingency.ECFTechnicalContingency._validate_record(record)

        receipt.dgii_notification_date = self.started_at + timedelta(days=6)
        with (
            patch.object(ecf_technical_contingency, "now_datetime", return_value=self.started_at + timedelta(days=5)),
            patch.object(self.fake_database, "get_value", return_value=None),
            self.assertRaisesRegex(ValueError, "no puede estar en el futuro"),
        ):
            ecf_technical_contingency.ECFTechnicalContingency._validate_record(record)

    def test_linked_replacement_must_keep_its_physical_receipt_association(self):
        receipt = SimpleNamespace(
            receipt_type="B01",
            receipt_number="B0100000001",
            issue_date=self.started_at,
            dgii_notification_date=self.started_at + timedelta(days=1),
            dgii_notification_reference="OFV-NOT-1",
            replacement_sales_invoice="SINV-1",
            replacement_ecf_document="ECF-1",
        )
        record = self.make_record(
            status="Pendiente de regularización",
            ofv_exit_date=self.started_at + timedelta(days=2),
            ofv_exit_reference="OFV-EXIT-1",
            receipts=[receipt],
        )
        replacement = SimpleNamespace(
            company=record.company,
            sales_invoice="SINV-1",
            contingency_replacement=1,
            contingency_record="ECF-CONT-1",
            contingency_receipt_number="B0100000002",
            dgii_status="En proceso",
            buyer_delivery_status="No requerida: reemplazo de contingencia",
        )
        record.name = "ECF-CONT-1"
        with (
            patch.object(ecf_technical_contingency, "now_datetime", return_value=self.started_at + timedelta(days=3)),
            patch.object(self.fake_database, "get_value", side_effect=[None, replacement]),
            self.assertRaisesRegex(ValueError, "conservar el vínculo con esta contingencia"),
        ):
            ecf_technical_contingency.ECFTechnicalContingency._validate_record(record)


if __name__ == "__main__":
    unittest.main()