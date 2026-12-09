import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from dgii_encf import installation


class InstallationVerificationTests(unittest.TestCase):
    def setUp(self):
        self.app_path = Path(__file__).resolve().parents[1] / "dgii_encf"

    def test_verifies_all_app_doctypes_custom_fields_and_print_formats(self):
        database = SimpleNamespace(exists=Mock(return_value=True))
        fake_frappe = SimpleNamespace(
            get_app_path=Mock(return_value=str(self.app_path)),
            get_all=Mock(return_value=[]),
            db=database,
        )

        with patch.object(installation, "frappe", fake_frappe):
            result = installation.verify_app_installation()

        self.assertEqual(result["verified"], True)
        self.assertEqual(result["doctypes"], 19)
        self.assertGreater(result["custom_fields"], 0)
        self.assertEqual(result["print_formats"], 4)
        self.assertGreaterEqual(database.exists.call_count, 19 + result["custom_fields"] + 4)

    def test_reports_missing_fresh_site_install_components(self):
        missing = {
            ("DocType", "DGII Fiscal Report 607"),
            ("DocType", "DGII Fiscal Report IR17"),
            ("DocType", "DGII Electronic Issuer"),
            ("DocType", "ECF Technical Contingency"),
            ("DocType", "ECF Contingency Receipt"),
            ("DocType", "ECF Deferred Submission"),
            ("Custom Field", "Sales Invoice-dgii_ecf_type"),
            ("Custom Field", "Tax Withholding Category-dgii_withholding_type"),
            ("Custom Field", "Tax Withholding Category-dgii_ir17_retention_category"),
            ("Print Format", "DGII e-CF RI"),
            ("Print Format", "DGII e-CF envío diferido temporal"),
            ("Print Format", "DGII IR-17 Papel de Trabajo"),
        }
        database = SimpleNamespace(
            exists=Mock(side_effect=lambda doctype, name: (doctype, name) not in missing)
        )

        def throw(message, title=None):
            raise RuntimeError(message)

        fake_frappe = SimpleNamespace(
            get_app_path=Mock(return_value=str(self.app_path)),
            get_all=Mock(return_value=[]),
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
            "Tax Withholding Category-dgii_withholding_type",
            "Tax Withholding Category-dgii_ir17_retention_category",
            "DGII e-CF RI",
            "DGII e-CF envío diferido temporal",
            "DGII IR-17 Papel de Trabajo",
        ):
            self.assertIn(name, str(error.exception))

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


if __name__ == "__main__":
    unittest.main()