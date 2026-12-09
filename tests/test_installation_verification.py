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
            "DGII e-CF RI",
            "DGII e-CF envío diferido temporal",
            "DGII IR-17 Papel de Trabajo",
        ):
            self.assertIn(name, str(error.exception))

    def test_verifies_retention_accounts_are_company_liabilities(self):
        settings = SimpleNamespace(
            company="COMPANY-TEST",
            dgii_itbis_withholding_account="ITBIS-PAYABLE",
            dgii_isr_withholding_account="ISR-PAYABLE",
            dgii_construction_withholding_account="CONSTRUCTION-ISR-PAYABLE",
            get=lambda fieldname: getattr(settings, fieldname),
        )
        account = SimpleNamespace(
            company="COMPANY-TEST", is_group=0, root_type="Liability", account_currency="DOP"
        )
        database = SimpleNamespace(
            exists=Mock(return_value=True),
            get_value=Mock(side_effect=lambda doctype, name, *args, **kwargs: "DOP" if doctype == "Company" else account),
        )
        fake_frappe = SimpleNamespace(
            get_app_path=Mock(return_value=str(self.app_path)),
            get_all=Mock(return_value=[settings]),
            db=database,
        )

        with patch.object(installation, "frappe", fake_frappe):
            result = installation.verify_app_installation()

        self.assertEqual(result["retention_accounts"], 3)
        account_lookups = [call for call in database.get_value.call_args_list if call.args[0] == "Account"]
        company_lookups = [call for call in database.get_value.call_args_list if call.args[0] == "Company"]
        self.assertEqual(len(account_lookups), 3)
        self.assertEqual(len(company_lookups), 3)

    def test_reports_retention_account_with_wrong_root_type(self):
        settings = SimpleNamespace(
            company="COMPANY-TEST",
            dgii_itbis_withholding_account="ITBIS-PAYABLE",
            dgii_isr_withholding_account="ISR-PAYABLE",
            dgii_construction_withholding_account="CONSTRUCTION-ISR-PAYABLE",
            get=lambda fieldname: getattr(settings, fieldname),
        )
        account = SimpleNamespace(
            company="COMPANY-TEST", is_group=0, root_type="Expense", account_currency="DOP"
        )
        database = SimpleNamespace(
            exists=Mock(return_value=True),
            get_value=Mock(side_effect=lambda doctype, name, *args, **kwargs: "DOP" if doctype == "Company" else account),
        )

        def throw(message, title=None):
            raise RuntimeError(message)

        fake_frappe = SimpleNamespace(
            get_app_path=Mock(return_value=str(self.app_path)),
            get_all=Mock(return_value=[settings]),
            db=database,
            throw=throw,
        )

        with patch.object(installation, "frappe", fake_frappe):
            with self.assertRaisesRegex(RuntimeError, "Cuentas pasivas de retención"):
                installation.verify_app_installation()


if __name__ == "__main__":
    unittest.main()