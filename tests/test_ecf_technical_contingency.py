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

    def test_get_maintenance_windows_reuses_ecf_settings_endpoint(self):
        fake_frappe = SimpleNamespace(
            db=SimpleNamespace(
                get_value=Mock(return_value=SimpleNamespace(name="SET-1", environment="eCF"))
            ),
            ValidationError=ValueError,
            throw=Mock(side_effect=lambda msg, exc=ValueError: (_ for _ in ()).throw(exc(msg))),
        )
        windows = [{"environment": "Produccion", "start_time": "9:00 AM", "end_time": "12:00 PM", "days": ["12-01-2027"]}]
        with (
            patch.object(ecf_technical_contingency, "frappe", fake_frappe),
            patch.object(ecf_technical_contingency, "_", side_effect=lambda text: text),
            patch(
                "dgii_encf.dgii_encf.doctype.ecf_settings.ecf_settings.get_dgii_maintenance_windows",
                return_value=windows,
            ) as mock_get_windows,
        ):
            result = ecf_technical_contingency.get_maintenance_windows_for_contingency("COMPANY-TEST")

        mock_get_windows.assert_called_once_with("SET-1", environment="eCF")
        self.assertEqual(result["settings_name"], "SET-1")
        self.assertEqual(result["environment"], "eCF")
        self.assertEqual(result["windows"], windows)

    def test_get_maintenance_windows_rejects_incompatible_environment_and_missing_api_key(self):
        fake_frappe = SimpleNamespace(
            db=SimpleNamespace(
                get_value=Mock(return_value=SimpleNamespace(name="SET-1", environment="eCF"))
            ),
            ValidationError=ValueError,
            throw=Mock(side_effect=lambda msg, exc=ValueError: (_ for _ in ()).throw(exc(msg))),
        )
        with (
            patch.object(ecf_technical_contingency, "frappe", fake_frappe),
            patch.object(ecf_technical_contingency, "_", side_effect=lambda text: text),
            self.assertRaisesRegex(ValueError, "no es compatible"),
        ):
            ecf_technical_contingency.get_maintenance_windows_for_contingency("COMPANY-TEST", environment="Otro")

        with (
            patch.object(ecf_technical_contingency, "frappe", fake_frappe),
            patch.object(ecf_technical_contingency, "_", side_effect=lambda text: text),
            patch(
                "dgii_encf.dgii_encf.doctype.ecf_settings.ecf_settings.get_dgii_maintenance_windows",
                side_effect=ValueError("Configura la API Key del servicio de estatus DGII."),
            ),
            self.assertRaisesRegex(ValueError, "API Key"),
        ):
            ecf_technical_contingency.get_maintenance_windows_for_contingency("COMPANY-TEST")

    def test_build_maintenance_prefill_keeps_draft_status(self):
        fake_frappe = SimpleNamespace(
            db=SimpleNamespace(get_value=Mock(return_value="eCF")),
            ValidationError=ValueError,
            throw=Mock(side_effect=lambda msg, exc=ValueError: (_ for _ in ()).throw(exc(msg))),
        )
        with (
            patch.object(ecf_technical_contingency, "frappe", fake_frappe),
            patch.object(ecf_technical_contingency, "_", side_effect=lambda text: text),
        ):
            prefill = ecf_technical_contingency.build_maintenance_contingency_prefill(
                "COMPANY-TEST",
                window_day="12-01-2027",
                start_time="9:00 AM",
                end_time="12:00 PM",
                environment="Produccion",
            )

        self.assertEqual(prefill["status"], "Borrador")
        self.assertEqual(prefill["incident_started_at"], "2027-01-12 09:00:00")
        self.assertIn("12-01-2027", prefill["reason"])
        self.assertIn("OFV", prefill["reason"])

    def test_bulk_replacement_processes_eligible_skips_linked_and_isolates_failures(self):
        exit_date = self.started_at + timedelta(days=2)
        receipt_ok = SimpleNamespace(
            name="ROW-1",
            receipt_type="B01",
            receipt_number="B0100000001",
            issue_date=self.started_at,
            source_sales_invoice="SINV-B-1",
            dgii_notification_date=self.started_at + timedelta(days=1),
            dgii_notification_reference="OFV-NOT-1",
            replacement_sales_invoice=None,
            replacement_ecf_document=None,
        )
        receipt_already = SimpleNamespace(
            name="ROW-2",
            receipt_type="B01",
            receipt_number="B0100000002",
            issue_date=self.started_at,
            source_sales_invoice="SINV-B-2",
            dgii_notification_date=self.started_at + timedelta(days=1),
            dgii_notification_reference="OFV-NOT-2",
            replacement_sales_invoice="SINV-E-2",
            replacement_ecf_document="ECF-E-2",
        )
        receipt_unnotified = SimpleNamespace(
            name="ROW-3",
            receipt_type="B01",
            receipt_number="B0100000003",
            issue_date=self.started_at,
            source_sales_invoice="SINV-B-3",
            dgii_notification_date=None,
            dgii_notification_reference=None,
            replacement_sales_invoice=None,
            replacement_ecf_document=None,
        )
        contingency = self.make_record(
            name="ECF-CONT-1",
            status="Pendiente de regularización",
            ofv_exit_date=exit_date,
            ofv_exit_reference="OFV-EXIT-1",
            receipts=[receipt_ok, receipt_already, receipt_unnotified],
            check_permission=Mock(),
        )
        fake_db = SimpleNamespace(
            savepoint=Mock(),
            rollback=Mock(),
            get_value=Mock(return_value="ECF-E-1"),
            set_value=Mock(),
        )
        replacement_inv = SimpleNamespace(name="SINV-E-1", insert=Mock(), submit=Mock())
        fake_frappe = SimpleNamespace(
            db=fake_db,
            get_doc=Mock(side_effect=[contingency, SimpleNamespace(name="SINV-B-1")]),
            copy_doc=Mock(return_value=replacement_inv),
            has_permission=Mock(return_value=True),
            ValidationError=ValueError,
            throw=Mock(side_effect=lambda msg, exc=ValueError: (_ for _ in ()).throw(exc(msg))),
        )
        with (
            patch.object(ecf_technical_contingency, "frappe", fake_frappe),
            patch.object(ecf_technical_contingency, "_", side_effect=lambda text: text),
            patch.object(ecf_technical_contingency, "now_datetime", return_value=exit_date + timedelta(days=5)),
        ):
            summary = ecf_technical_contingency.replace_contingency_receipts_bulk("ECF-CONT-1")

        self.assertEqual(len(summary["replaced"]), 1)
        self.assertEqual(summary["replaced"][0]["receipt_number"], "B0100000001")
        self.assertEqual(summary["replaced"][0]["modification_code"], "4")
        self.assertEqual(
            summary["replaced"][0]["buyer_delivery_status"],
            ecf_technical_contingency.NO_BUYER_DELIVERY_STATUS,
        )
        self.assertEqual(len(summary["skipped"]), 1)
        self.assertEqual(summary["skipped"][0]["receipt_number"], "B0100000002")
        self.assertEqual(len(summary["failed"]), 1)
        self.assertEqual(summary["failed"][0]["receipt_number"], "B0100000003")
        self.assertIn("Notifica el comprobante físico", summary["failed"][0]["error"])
        fake_db.rollback.assert_called_once_with(save_point="dgii_cont_repl_3")

    def test_bulk_replacement_rejects_after_30_days(self):
        exit_date = self.started_at + timedelta(days=2)
        receipt = SimpleNamespace(
            name="ROW-1",
            receipt_type="B01",
            receipt_number="B0100000001",
            issue_date=self.started_at,
            source_sales_invoice="SINV-B-1",
            dgii_notification_date=self.started_at + timedelta(days=1),
            dgii_notification_reference="OFV-NOT-1",
            replacement_sales_invoice=None,
            replacement_ecf_document=None,
        )
        contingency = self.make_record(
            name="ECF-CONT-1",
            status="Pendiente de regularización",
            ofv_exit_date=exit_date,
            ofv_exit_reference="OFV-EXIT-1",
            receipts=[receipt],
            check_permission=Mock(),
        )
        fake_db = SimpleNamespace(savepoint=Mock(), rollback=Mock())
        fake_frappe = SimpleNamespace(
            db=fake_db,
            get_doc=Mock(return_value=contingency),
            has_permission=Mock(return_value=True),
            ValidationError=ValueError,
            throw=Mock(side_effect=lambda msg, exc=ValueError: (_ for _ in ()).throw(exc(msg))),
        )
        with (
            patch.object(ecf_technical_contingency, "frappe", fake_frappe),
            patch.object(ecf_technical_contingency, "_", side_effect=lambda text: text),
            patch.object(
                ecf_technical_contingency,
                "now_datetime",
                return_value=exit_date + timedelta(days=31),
            ),
        ):
            summary = ecf_technical_contingency.replace_contingency_receipts_bulk("ECF-CONT-1")

        self.assertEqual(len(summary["replaced"]), 0)
        self.assertEqual(len(summary["failed"]), 1)
        self.assertIn("30 días", summary["failed"][0]["error"])


if __name__ == "__main__":
    unittest.main()