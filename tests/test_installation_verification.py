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
            db=database,
        )

        with patch.object(installation, "frappe", fake_frappe):
            result = installation.verify_app_installation()

        self.assertEqual(result["verified"], True)
        self.assertEqual(result["doctypes"], 15)
        self.assertGreater(result["custom_fields"], 0)
        self.assertEqual(result["print_formats"], 3)
        self.assertGreaterEqual(database.exists.call_count, 15 + result["custom_fields"] + 3)

    def test_reports_missing_fresh_site_install_components(self):
        missing = {
            ("DocType", "DGII Fiscal Report 607"),
            ("DocType", "DGII Fiscal Report IR17"),
            ("Custom Field", "Sales Invoice-dgii_ecf_type"),
            ("Print Format", "DGII e-CF RI"),
            ("Print Format", "DGII IR-17 Papel de Trabajo"),
        }
        database = SimpleNamespace(
            exists=Mock(side_effect=lambda doctype, name: (doctype, name) not in missing)
        )

        def throw(message, title=None):
            raise RuntimeError(message)

        fake_frappe = SimpleNamespace(
            get_app_path=Mock(return_value=str(self.app_path)),
            db=database,
            throw=throw,
        )

        with patch.object(installation, "frappe", fake_frappe):
            with self.assertRaisesRegex(RuntimeError, "DGII Fiscal Report IR17") as error:
                installation.verify_app_installation()

        for name in (
            "Sales Invoice-dgii_ecf_type",
            "DGII e-CF RI",
            "DGII IR-17 Papel de Trabajo",
        ):
            self.assertIn(name, str(error.exception))


if __name__ == "__main__":
    unittest.main()