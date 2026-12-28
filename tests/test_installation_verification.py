import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from dgii_encf import installation


class Record(dict):
    __getattr__ = dict.__getitem__


class InstallationVerificationTests(unittest.TestCase):
    def setUp(self):
        self.app_path = Path(__file__).resolve().parents[1] / "dgii_encf"

    def test_verifies_all_app_doctypes_custom_fields_and_print_formats(self):
        database = SimpleNamespace(
            exists=Mock(return_value=True),
            has_column=Mock(return_value=True),
        )
        fake_frappe = SimpleNamespace(
            get_app_path=Mock(return_value=str(self.app_path)),
            get_all=Mock(return_value=[]),
            get_meta=Mock(return_value=SimpleNamespace(has_field=Mock(return_value=True))),
            db=database,
        )

        with patch.object(installation, "frappe", fake_frappe):
            result = installation.verify_app_installation()

        self.assertEqual(result["verified"], True)
        self.assertEqual(result["doctypes"], 36)
        self.assertGreater(result["custom_fields"], 0)
        self.assertEqual(result["print_formats"], 12)
        self.assertGreaterEqual(database.exists.call_count, 36 + result["custom_fields"] + 12)

    def test_reports_missing_fresh_site_install_components(self):
        missing = {
            ("DocType", "DGII Fiscal Report 607"),
            ("DocType", "DGII Fiscal Report IR17"),
            ("DocType", "DGII IR1 Account Mapping"),
            ("DocType", "DGII IR1 Account Mapping Line"),
            ("DocType", "DGII IR1 Account Mapping Catalog Line"),
            ("DocType", "DGII IR1 Catalog Line"),
            ("DocType", "DGII IR1 Workpaper"),
            ("DocType", "DGII IR1 Workpaper Line"),
            ("DocType", "DGII IR1 Workpaper Account"),
            ("DocType", "DGII IR1 Unmapped Account"),
            ("DocType", "DGII Return Workbook Manual Field"),
            ("DocType", "DGII IR2 Account Mapping"),
            ("DocType", "DGII IR2 Account Mapping Line"),
            ("DocType", "DGII IR2 Catalog Line"),
            ("DocType", "DGII IR2 Workpaper"),
            ("DocType", "DGII IR2 Workpaper Line"),
            ("DocType", "DGII IR2 Workpaper Account"),
            ("DocType", "DGII IR2 Unmapped Account"),
            ("DocType", "DGII Electronic Issuer"),
            ("DocType", "ECF Technical Contingency"),
            ("DocType", "ECF Contingency Receipt"),
            ("DocType", "ECF Deferred Submission"),
            ("Custom Field", "Sales Invoice-dgii_ecf_type"),
            ("Custom Field", "Account-dgii_ir2_catalog_line"),
            ("Custom Field", "Mode of Payment-dgii_encf_payment_method"),
            ("Custom Field", "Sales Invoice Payment-dgii_encf_payment_method"),
            ("Custom Field", "Payment Entry-dgii_payment_method"),
            ("Custom Field", "Tax Withholding Category-dgii_withholding_type"),
            ("Custom Field", "Tax Withholding Category-dgii_606_isr_retention_type"),
            ("Custom Field", "Tax Withholding Category-dgii_ir17_retention_category"),
            ("Print Format", "DGII e-CF RI"),
            ("Print Format", "DGII e-CF RI - Sales Invoice"),
            ("Print Format", "DGII e-CF RI - Purchase Invoice"),
            ("Print Format", "DGII e-CF RI - Sales Credit Note"),
            ("Print Format", "DGII e-CF RI - Sales Debit Note"),
            ("Print Format", "DGII e-CF RI - Purchase Credit Note"),
            ("Print Format", "DGII e-CF RI - Purchase Debit Note"),
            ("Print Format", "DGII e-CF recibido RI"),
            ("Print Format", "DGII e-CF envío diferido temporal"),
            ("Print Format", "DGII IR-17 Papel de Trabajo"),
            ("Print Format", "DGII IR-1 Papel de Trabajo"),
            ("Print Format", "DGII e-CF Secuencia autorizada"),
        }
        database = SimpleNamespace(
            exists=Mock(side_effect=lambda doctype, name: (doctype, name) not in missing),
            has_column=Mock(return_value=True),
        )

        def throw(message, title=None):
            raise RuntimeError(message)

        fake_frappe = SimpleNamespace(
            get_app_path=Mock(return_value=str(self.app_path)),
            get_all=Mock(return_value=[]),
            get_meta=Mock(return_value=SimpleNamespace(has_field=Mock(return_value=True))),
            db=database,
            throw=throw,
        )

        with patch.object(installation, "frappe", fake_frappe):
            with self.assertRaisesRegex(RuntimeError, "DGII Fiscal Report IR17") as error:
                installation.verify_app_installation()

        for name in (
            "DGII Electronic Issuer",
            "ECF Technical Contingency",
            "ECF Contingency Receipt",
            "ECF Deferred Submission",
            "Sales Invoice-dgii_ecf_type",
            "Mode of Payment-dgii_encf_payment_method",
            "Sales Invoice Payment-dgii_encf_payment_method",
            "Payment Entry-dgii_payment_method",
            "Tax Withholding Category-dgii_withholding_type",
            "Tax Withholding Category-dgii_606_isr_retention_type",
            "Tax Withholding Category-dgii_ir17_retention_category",
            "DGII e-CF RI",
            "DGII e-CF RI - Sales Invoice",
            "DGII e-CF RI - Purchase Invoice",
            "DGII e-CF RI - Sales Credit Note",
            "DGII e-CF RI - Sales Debit Note",
            "DGII e-CF RI - Purchase Credit Note",
            "DGII e-CF RI - Purchase Debit Note",
            "DGII e-CF recibido RI",
            "DGII e-CF envío diferido temporal",
            "DGII IR-17 Papel de Trabajo",
            "DGII IR-1 Papel de Trabajo",
            "DGII e-CF Secuencia autorizada",
            "DGII IR1 Account Mapping",
            "DGII IR1 Account Mapping Line",
            "DGII IR1 Account Mapping Catalog Line",
            "DGII IR1 Catalog Line",
            "DGII IR1 Workpaper",
            "DGII IR1 Workpaper Line",
            "DGII IR1 Workpaper Account",
            "DGII IR1 Unmapped Account",
            "DGII Return Workbook Manual Field",
            "DGII IR2 Account Mapping",
            "DGII IR2 Account Mapping Line",
            "DGII IR2 Catalog Line",
            "Account-dgii_ir2_catalog_line",
            "DGII IR2 Workpaper",
            "DGII IR2 Workpaper Line",
            "DGII IR2 Workpaper Account",
            "DGII IR2 Unmapped Account",
        ):
            self.assertIn(name, str(error.exception))

    def test_verifies_manual_table_fields_through_doctype_metadata(self):
        database = SimpleNamespace(
            exists=Mock(return_value=True),
            has_column=Mock(return_value=True),
        )

        def has_field(fieldname):
            return fieldname != "manual_fields"

        def throw(message, title=None):
            raise RuntimeError(message)

        fake_frappe = SimpleNamespace(
            get_app_path=Mock(return_value=str(self.app_path)),
            get_all=Mock(return_value=[]),
            get_meta=Mock(return_value=SimpleNamespace(has_field=has_field)),
            db=database,
            throw=throw,
        )

        with patch.object(installation, "frappe", fake_frappe):
            with self.assertRaisesRegex(RuntimeError, "Campos de metadatos DocType") as error:
                installation.verify_app_installation()

        self.assertIn("DGII IR1 Workpaper.manual_fields", str(error.exception))
        self.assertIn("DGII IR2 Workpaper.manual_fields", str(error.exception))

    def test_reports_missing_ecf_type_description_fields(self):
        database = SimpleNamespace(
            exists=Mock(return_value=True),
            has_column=Mock(
                side_effect=lambda doctype, fieldname: not (
                    doctype == "ECF Document" and fieldname == "ecf_type_description"
                )
            ),
        )

        def throw(message, title=None):
            raise RuntimeError(message)

        fake_frappe = SimpleNamespace(
            get_app_path=Mock(return_value=str(self.app_path)),
            get_all=Mock(return_value=[]),
            get_meta=Mock(return_value=SimpleNamespace(has_field=Mock(return_value=True))),
            db=database,
            throw=throw,
        )

        with patch.object(installation, "frappe", fake_frappe):
            with self.assertRaisesRegex(RuntimeError, "ECF Document.ecf_type_description"):
                installation.verify_app_installation()

    def test_reports_missing_single_doctype_holder_identifier_field(self):
        database = SimpleNamespace(
            exists=Mock(return_value=True),
            has_column=Mock(return_value=True),
        )

        def throw(message, title=None):
            raise RuntimeError(message)

        fake_frappe = SimpleNamespace(
            get_app_path=Mock(return_value=str(self.app_path)),
            get_all=Mock(return_value=[]),
            get_meta=Mock(
                return_value=SimpleNamespace(
                    has_field=Mock(return_value=False)
                )
            ),
            db=database,
            throw=throw,
        )

        with patch.object(installation, "frappe", fake_frappe):
            with self.assertRaisesRegex(
                RuntimeError,
                "ECF Settings.dgii_certificate_holder_identifier",
            ):
                installation.verify_app_installation()

    def test_backfill_blocks_legacy_retry_rows_that_already_exceed_limits(self):
        now = "2026-12-22 12:00:00"
        database = SimpleNamespace(has_column=Mock(return_value=True), sql=Mock())
        fake_frappe = SimpleNamespace(db=database)

        with patch.object(installation, "frappe", fake_frappe), patch.object(
            installation, "now_datetime", return_value=now
        ):
            self.assertTrue(installation.backfill_ecf_retry_escalations())

        self.assertEqual(database.sql.call_count, 2)
        submission_sql, status_sql = [call.args[0] for call in database.sql.call_args_list]
        self.assertIn("submission_retry_attempts, 0) >= 10", submission_sql)
        self.assertIn("submission_retry_blocked_at = COALESCE", submission_sql)
        self.assertIn("status_check_attempts, 0) >= 24", status_sql)
        self.assertIn("status_check_escalated_at IS NULL", status_sql)
        self.assertEqual(database.sql.call_args_list[0].args[1][0], now)
        self.assertEqual(database.sql.call_args_list[1].args[1][0], now)

    def test_retry_escalation_backfill_stops_when_new_fields_are_missing(self):
        database = SimpleNamespace(
            has_column=Mock(side_effect=lambda doctype, fieldname: fieldname != "status_check_escalated_at"),
            sql=Mock(),
        )
        with patch.object(installation, "frappe", SimpleNamespace(db=database)):
            self.assertFalse(installation.backfill_ecf_retry_escalations())
        database.sql.assert_not_called()

    def test_ecf_settings_does_not_duplicate_erpnext_account_mappings(self):
        settings_path = self.app_path / "dgii_encf" / "doctype" / "ecf_settings" / "ecf_settings.json"
        settings = json.loads(settings_path.read_text(encoding="utf-8"))
        fieldnames = {field.get("fieldname") for field in settings.get("fields", [])}

        self.assertTrue(
            {
                "dgii_cash_payment_account",
                "dgii_check_payment_account",
                "dgii_transfer_payment_account",
                "dgii_card_payment_account",
                "dgii_itbis_withholding_account",
                "dgii_isr_withholding_account",
                "dgii_construction_withholding_account",
            }.isdisjoint(fieldnames)
        )

    def test_dgii_payment_classification_is_installed_without_external_apps(self):
        fields = json.loads(
            (self.app_path / "fixtures" / "custom_field.json").read_text(encoding="utf-8")
        )
        fields_by_name = {field["name"]: field for field in fields}

        mode_mapping = fields_by_name["Mode of Payment-dgii_encf_payment_method"]
        payment_snapshot = fields_by_name["Sales Invoice Payment-dgii_encf_payment_method"]
        payment_entry_snapshot = fields_by_name["Payment Entry-dgii_payment_method"]

        self.assertEqual(mode_mapping["dt"], "Mode of Payment")
        self.assertEqual(mode_mapping["fieldtype"], "Select")
        self.assertEqual(mode_mapping["label"], "Clasificación DGII del medio de pago")
        self.assertIn("\nEfectivo", mode_mapping["options"])
        self.assertEqual(payment_snapshot["dt"], "Sales Invoice Payment")
        self.assertEqual(payment_snapshot["fieldtype"], "Select")
        self.assertEqual(payment_snapshot["label"], "Clasificación DGII del pago")
        self.assertEqual(payment_snapshot["read_only"], 1)
        self.assertEqual(payment_snapshot["hidden"], 1)
        self.assertEqual(payment_entry_snapshot["label"], "Clasificación DGII del pago")
        self.assertEqual(payment_entry_snapshot["read_only"], 1)
        self.assertEqual(payment_entry_snapshot["hidden"], 1)
        self.assertNotIn("Mode of Payment-posnext_dgii_payment_method", fields_by_name)
        self.assertNotIn("Sales Invoice Payment-dgii_payment_method", fields_by_name)

    def test_consolidates_and_hides_legacy_payment_classifications(self):
        legacy_names = {
            "Mode of Payment-posnext_dgii_payment_method",
            "Mode of Payment-dgii_encf_payment_method",
            "Sales Invoice Payment-dgii_payment_method",
            "Sales Invoice Payment-dgii_encf_payment_method",
        }
        rows_by_doctype = {
            "Mode of Payment": [
                Record(
                    name="Cash",
                    dgii_encf_payment_method="",
                    posnext_dgii_payment_method="Efectivo",
                )
            ],
            "Sales Invoice Payment": [],
        }
        database = SimpleNamespace(
            exists=Mock(side_effect=lambda doctype, name: name in legacy_names),
            has_column=Mock(return_value=True),
            set_value=Mock(),
        )
        fake_frappe = SimpleNamespace(
            db=database,
            get_doc=Mock(return_value=SimpleNamespace(module="POS Next")),
            get_all=Mock(side_effect=lambda doctype, **kwargs: rows_by_doctype[doctype]),
            delete_doc=Mock(),
            logger=Mock(return_value=SimpleNamespace(warning=Mock())),
        )

        with patch.object(installation, "frappe", fake_frappe):
            result = installation.consolidate_legacy_payment_classifications()

        self.assertEqual(
            result,
            {
                "copied": [
                    {"name": "Mode of Payment-posnext_dgii_payment_method", "count": 1}
                ],
                "hidden": [
                    "Mode of Payment-posnext_dgii_payment_method",
                    "Sales Invoice Payment-dgii_payment_method",
                ],
                "retained": [],
            },
        )
        database.set_value.assert_any_call(
            "Mode of Payment",
            "Cash",
            "dgii_encf_payment_method",
            "Efectivo",
            update_modified=False,
        )
        database.set_value.assert_any_call(
            "Custom Field",
            "Mode of Payment-posnext_dgii_payment_method",
            {"hidden": 1, "read_only": 1, "allow_on_submit": 0, "no_copy": 1},
            update_modified=False,
        )
        database.set_value.assert_any_call(
            "Custom Field",
            "Sales Invoice Payment-dgii_payment_method",
            {"hidden": 1, "read_only": 1, "allow_on_submit": 0, "no_copy": 1},
            update_modified=False,
        )
        fake_frappe.delete_doc.assert_not_called()
        self.assertEqual(database.set_value.call_count, 3)

    def test_keeps_legacy_payment_field_hidden_when_classifications_conflict(self):
        field_name = "Mode of Payment-posnext_dgii_payment_method"
        existing_fields = {
            field_name,
            "Mode of Payment-dgii_encf_payment_method",
        }
        database = SimpleNamespace(
            exists=Mock(side_effect=lambda doctype, name: name in existing_fields),
            has_column=Mock(return_value=True),
            set_value=Mock(),
        )
        fake_frappe = SimpleNamespace(
            db=database,
            get_doc=Mock(return_value=SimpleNamespace(module="POS Next")),
            get_all=Mock(
                return_value=[
                    Record(
                        name="Cash",
                        dgii_encf_payment_method="Transferencia",
                        posnext_dgii_payment_method="Efectivo",
                    )
                ]
            ),
            delete_doc=Mock(),
            logger=Mock(return_value=SimpleNamespace(warning=Mock())),
        )

        with patch.object(installation, "frappe", fake_frappe):
            result = installation.consolidate_legacy_payment_classifications()

        self.assertEqual(result["hidden"], [field_name])
        self.assertEqual(result["retained"], [{"name": field_name, "conflict_count": 1}])
        database.set_value.assert_called_once_with(
            "Custom Field",
            field_name,
            {"hidden": 1, "read_only": 1, "allow_on_submit": 0, "no_copy": 1},
            update_modified=False,
        )
        fake_frappe.delete_doc.assert_not_called()

    def test_does_not_remove_payment_field_owned_by_another_module(self):
        database = SimpleNamespace(
            exists=Mock(return_value=True),
            has_column=Mock(),
            set_value=Mock(),
        )
        fake_frappe = SimpleNamespace(
            db=database,
            get_doc=Mock(return_value=SimpleNamespace(module="Other App")),
            get_all=Mock(),
            delete_doc=Mock(),
            logger=Mock(return_value=SimpleNamespace(warning=Mock())),
        )

        with patch.object(installation, "frappe", fake_frappe):
            result = installation.consolidate_legacy_payment_classifications()

        self.assertEqual(result["hidden"], [])
        self.assertEqual(
            result["retained"],
            [
                {"name": "Mode of Payment-posnext_dgii_payment_method", "reason": "unexpected owner"},
                {"name": "Sales Invoice Payment-dgii_payment_method", "reason": "unexpected owner"},
            ],
        )
        fake_frappe.get_all.assert_not_called()
        fake_frappe.delete_doc.assert_not_called()

    def test_syncs_spanish_payment_mapping_to_posnext_compatibility_field(self):
        database = SimpleNamespace(
            exists=Mock(return_value=True),
            has_column=Mock(return_value=True),
            set_value=Mock(),
        )
        fake_frappe = SimpleNamespace(
            db=database,
            get_doc=Mock(return_value=SimpleNamespace(module="POS Next")),
        )

        with patch.object(installation, "frappe", fake_frappe):
            installation.sync_legacy_mode_of_payment_classification(
                Record(name="Cash", dgii_encf_payment_method="Tarjeta de crédito")
            )

        database.set_value.assert_called_once_with(
            "Mode of Payment",
            "Cash",
            "posnext_dgii_payment_method",
            "Tarjeta de crédito",
            update_modified=False,
        )

    def test_schedules_legacy_field_cleanup_after_transaction_commit(self):
        fake_frappe = SimpleNamespace(
            db=SimpleNamespace(
                exists=Mock(return_value=True),
                after_commit=SimpleNamespace(add=Mock()),
            ),
        )

        with patch.object(installation, "frappe", fake_frappe):
            scheduled = installation.schedule_legacy_payment_classification_cleanup()

        self.assertTrue(scheduled)
        fake_frappe.db.after_commit.add.assert_called_once_with(
            installation.consolidate_legacy_payment_classifications
        )

    def test_removes_legacy_payment_entry_method_field_during_migration(self):
        fake_frappe = SimpleNamespace(
            db=SimpleNamespace(exists=Mock(return_value=True)),
            delete_doc=Mock(),
        )

        with patch.object(installation, "frappe", fake_frappe):
            installation.remove_legacy_payment_entry_dgii_method_field()

        fake_frappe.delete_doc.assert_called_once_with(
            "Custom Field", "Payment Entry-dgii_payment_method", ignore_permissions=True
        )

    def test_legacy_payment_entry_method_removal_is_idempotent(self):
        fake_frappe = SimpleNamespace(
            db=SimpleNamespace(exists=Mock(return_value=False)),
            delete_doc=Mock(),
        )

        with patch.object(installation, "frappe", fake_frappe):
            installation.remove_legacy_payment_entry_dgii_method_field()

        fake_frappe.delete_doc.assert_not_called()

    def test_removes_empty_legacy_fiscal_fields_and_preserves_populated_history(self):
        legacy_values = {
            ("Purchase Invoice Item", "dgii_withholding_indicator"): 0,
            ("Purchase Invoice Item", "dgii_itbis_withheld"): 1,
            ("Purchase Invoice Item", "dgii_isr_withheld"): 0,
            ("Purchase Invoice", "dgii_606_payment_date"): 0,
            ("Purchase Invoice", "dgii_606_payment_method"): 0,
            ("Purchase Invoice", "dgii_ir17_retention_category"): 1,
            ("Purchase Invoice", "dgii_ir17_taxable_amount"): 7,
            ("Payment Entry Reference", "dgii_withholding_manual"): 0,
            ("Sales Invoice", "dgii_607_payment_section"): 0,
            ("Sales Invoice", "dgii_607_cash_amount"): 0,
            ("Sales Invoice", "dgii_607_bank_amount"): 0,
            ("Sales Invoice", "dgii_607_card_amount"): 0,
            ("Sales Invoice", "dgii_607_credit_amount"): 1,
            ("Sales Invoice", "dgii_607_gift_amount"): 0,
            ("Sales Invoice", "dgii_607_barter_amount"): 0,
            ("Sales Invoice", "dgii_607_other_payment_amount"): 0,
        }

        def count_values(doctype, filters):
            fieldname = next(iter(filters))
            return legacy_values[(doctype, fieldname)]

        database = SimpleNamespace(
            exists=Mock(return_value=True),
            has_column=Mock(return_value=True),
            count=Mock(side_effect=count_values),
            set_value=Mock(),
        )
        fake_frappe = SimpleNamespace(
            db=database,
            delete_doc=Mock(),
            logger=Mock(return_value=SimpleNamespace(warning=Mock())),
        )

        with patch.object(installation, "frappe", fake_frappe):
            result = installation.remove_legacy_fiscal_custom_fields()

        self.assertEqual(
            result["removed"],
            [
                "Purchase Invoice Item-dgii_withholding_indicator",
                "Purchase Invoice Item-dgii_isr_withheld",
                "Purchase Invoice-dgii_606_payment_date",
                "Purchase Invoice-dgii_606_payment_method",
                "Payment Entry Reference-dgii_withholding_manual",
                "Sales Invoice-dgii_607_payment_section",
                "Sales Invoice-dgii_607_cash_amount",
                "Sales Invoice-dgii_607_bank_amount",
                "Sales Invoice-dgii_607_card_amount",
                "Sales Invoice-dgii_607_gift_amount",
                "Sales Invoice-dgii_607_barter_amount",
                "Sales Invoice-dgii_607_other_payment_amount",
            ],
        )
        self.assertEqual(
            result["retained"],
            [
                {"name": "Purchase Invoice Item-dgii_itbis_withheld", "nonempty_count": 1},
                {"name": "Purchase Invoice-dgii_ir17_retention_category", "nonempty_count": 1},
                {"name": "Purchase Invoice-dgii_ir17_taxable_amount", "nonempty_count": 7},
                {"name": "Sales Invoice-dgii_607_credit_amount", "nonempty_count": 1},
            ],
        )
        self.assertEqual(fake_frappe.delete_doc.call_count, 12)
        self.assertEqual(database.set_value.call_count, 5)
        database.set_value.assert_any_call(
            "Custom Field",
            "Purchase Invoice Item-dgii_itbis_withheld",
            {
                "hidden": 1,
                "read_only": 1,
                "allow_on_submit": 0,
                "no_copy": 1,
                "insert_after": "amount",
            },
            update_modified=False,
        )
        database.set_value.assert_any_call(
            "Custom Field",
            "Sales Invoice-dgii_607_report_overrides",
            "insert_after",
            "dgii_607_retention_date",
            update_modified=False,
        )
        database.set_value.assert_any_call(
            "Custom Field",
            "Sales Invoice-dgii_607_credit_amount",
            {
                "hidden": 1,
                "read_only": 1,
                "allow_on_submit": 0,
                "no_copy": 1,
                "insert_after": "dgii_607_retention_date",
            },
            update_modified=False,
        )

    def test_legacy_fiscal_field_removal_is_idempotent(self):
        fake_frappe = SimpleNamespace(
            db=SimpleNamespace(
                exists=Mock(return_value=False), has_column=Mock(), count=Mock()
            ),
            delete_doc=Mock(),
            logger=Mock(),
        )

        with patch.object(installation, "frappe", fake_frappe):
            result = installation.remove_legacy_fiscal_custom_fields()

        self.assertEqual(result, {"removed": [], "retained": []})
        fake_frappe.db.count.assert_not_called()
        fake_frappe.delete_doc.assert_not_called()

    def test_normalizes_retained_legacy_fields_to_safe_anchors(self):
        existing_fields = {
            "Purchase Invoice Item-dgii_itbis_withheld",
            "Purchase Invoice-dgii_ir17_retention_category",
            "Purchase Invoice-dgii_ir17_taxable_amount",
        }
        database = SimpleNamespace(
            exists=Mock(
                side_effect=lambda doctype, name: name in existing_fields
            ),
            set_value=Mock(),
        )
        fake_frappe = SimpleNamespace(db=database)

        with patch.object(installation, "frappe", fake_frappe):
            normalized = installation.normalize_retained_legacy_fiscal_field_anchors()

        self.assertEqual(normalized, sorted(existing_fields))
        self.assertEqual(database.set_value.call_count, 3)
        database.set_value.assert_any_call(
            "Custom Field",
            "Purchase Invoice-dgii_ir17_taxable_amount",
            {
                "hidden": 1,
                "read_only": 1,
                "allow_on_submit": 0,
                "no_copy": 1,
                "insert_after": "dgii_606_isr_retention_type",
            },
            update_modified=False,
        )

    def test_removes_legacy_purchase_invoice_snapshots_after_safe_ecf_link(self):
        invoice = Record(
            name="PINV-001",
            company="Company A",
            supplier="Supplier A",
            bill_no="E310000000001",
            dgii_encf="E310000000001",
            dgii_received_document="",
            dgii_received_ecf_total="118.00",
            dgii_received_ecf_itbis="18.00",
            dgii_supplier_created_from_ecf=1,
        )
        received = Record(
            name="ECF-001",
            company="Company A",
            rnc_emisor="00112226261",
            encf="E310000000001",
        )
        database = SimpleNamespace(
            exists=Mock(return_value=True),
            has_column=Mock(return_value=True),
            sql=Mock(return_value=[invoice]),
            get_value=Mock(
                side_effect=lambda doctype, name, *args, **kwargs: (
                    "00112226261" if doctype == "Supplier" else received
                )
            ),
            set_value=Mock(),
        )
        fake_frappe = SimpleNamespace(
            db=database,
            delete_doc=Mock(),
            logger=Mock(return_value=SimpleNamespace(warning=Mock())),
        )

        with patch.object(installation, "frappe", fake_frappe):
            result = installation.remove_legacy_purchase_invoice_received_ecf_fields()

        self.assertEqual(
            result["removed"],
            [
                "dgii_received_ecf_total",
                "dgii_received_ecf_itbis",
                "dgii_supplier_created_from_ecf",
            ],
        )
        database.set_value.assert_any_call(
            "Purchase Invoice",
            "PINV-001",
            "dgii_received_document",
            "ECF-001",
            update_modified=False,
        )
        database.set_value.assert_any_call(
            "ECF Received Document",
            "ECF-001",
            "purchase_invoice",
            "PINV-001",
            update_modified=False,
        )
        self.assertEqual(fake_frappe.delete_doc.call_count, 3)

    def test_preserves_legacy_fields_when_purchase_invoice_ecf_cannot_be_matched(self):
        invoice = Record(
            name="PINV-AMBIGUOUS",
            company="Company A",
            supplier="Supplier A",
            bill_no="E310000000001",
            dgii_encf="E310000000001",
            dgii_received_document="",
            dgii_received_ecf_total="118.00",
            dgii_received_ecf_itbis="18.00",
            dgii_supplier_created_from_ecf=0,
        )
        database = SimpleNamespace(
            exists=Mock(return_value=True),
            has_column=Mock(return_value=True),
            sql=Mock(return_value=[invoice]),
            get_value=Mock(side_effect=["00112226261", None]),
            set_value=Mock(),
        )
        warning = Mock()
        fake_frappe = SimpleNamespace(
            db=database,
            delete_doc=Mock(),
            logger=Mock(return_value=SimpleNamespace(warning=warning)),
        )

        with patch.object(installation, "frappe", fake_frappe):
            result = installation.remove_legacy_purchase_invoice_received_ecf_fields()

        self.assertEqual(result["removed"], [])
        self.assertEqual(len(result["retained"]), 3)
        self.assertEqual(result["unresolved"], ["PINV-AMBIGUOUS"])
        fake_frappe.delete_doc.assert_not_called()
        self.assertEqual(database.set_value.call_count, 4)
        warning.assert_called_once()

    def test_preserves_legacy_fields_when_received_ecf_belongs_to_another_invoice(self):
        invoice = Record(
            name="PINV-AMBIGUOUS",
            company="Company A",
            supplier="Supplier A",
            bill_no="E310000000001",
            dgii_encf="E310000000001",
            dgii_received_document="",
            dgii_received_ecf_total="118.00",
            dgii_received_ecf_itbis="18.00",
            dgii_supplier_created_from_ecf=0,
        )
        received = Record(
            name="ECF-001",
            company="Company A",
            rnc_emisor="00112226261",
            encf="E310000000001",
            purchase_invoice="PINV-OTHER",
        )
        database = SimpleNamespace(
            exists=Mock(return_value=True),
            has_column=Mock(return_value=True),
            sql=Mock(return_value=[invoice]),
            get_value=Mock(
                side_effect=lambda doctype, name, *args, **kwargs: (
                    "00112226261" if doctype == "Supplier" else received
                )
            ),
            set_value=Mock(),
        )
        fake_frappe = SimpleNamespace(
            db=database,
            delete_doc=Mock(),
            logger=Mock(return_value=SimpleNamespace(warning=Mock())),
        )

        with patch.object(installation, "frappe", fake_frappe):
            result = installation.remove_legacy_purchase_invoice_received_ecf_fields()

        self.assertEqual(result["removed"], [])
        self.assertEqual(result["unresolved"], ["PINV-AMBIGUOUS"])
        self.assertEqual(database.set_value.call_count, 4)
        database.set_value.assert_any_call(
            "Custom Field",
            "Purchase Invoice-dgii_606_data_section",
            "insert_after",
            "dgii_received_document",
            update_modified=False,
        )
        fake_frappe.delete_doc.assert_not_called()

    def test_preserves_legacy_fields_when_purchase_invoice_link_is_unavailable(self):
        database = SimpleNamespace(
            exists=Mock(return_value=True),
            has_column=Mock(side_effect=lambda doctype, fieldname: fieldname != "dgii_received_document"),
            sql=Mock(),
            set_value=Mock(),
        )
        fake_frappe = SimpleNamespace(db=database, delete_doc=Mock())

        with patch.object(installation, "frappe", fake_frappe):
            result = installation.remove_legacy_purchase_invoice_received_ecf_fields()

        self.assertEqual(result["removed"], [])
        self.assertEqual(len(result["retained"]), 3)
        database.sql.assert_not_called()
        fake_frappe.delete_doc.assert_not_called()


if __name__ == "__main__":
    unittest.main()