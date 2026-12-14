import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from dgii_encf.dgii_encf.doctype.ecf_settings.feature_control import (
    electronic_invoicing_enabled,
    is_electronic_invoicing_enabled,
    validate_electronic_invoicing_transition,
)


class ElectronicInvoicingFeatureControlTests(unittest.TestCase):
    def test_existing_installations_remain_enabled_unless_explicitly_paused(self):
        self.assertTrue(electronic_invoicing_enabled(None))
        self.assertTrue(electronic_invoicing_enabled(1))
        self.assertTrue(electronic_invoicing_enabled("1"))
        self.assertFalse(electronic_invoicing_enabled(0))
        self.assertFalse(electronic_invoicing_enabled("0"))
        self.assertFalse(electronic_invoicing_enabled(False))

    def test_company_state_is_read_from_its_ecf_settings(self):
        frappe_module = SimpleNamespace(
            db=SimpleNamespace(
                get_value=lambda *args, **kwargs: SimpleNamespace(
                    name="Company A", electronic_invoicing_enabled="0"
                )
            ),
        )
        with patch.dict("sys.modules", {"frappe": frappe_module}):
            self.assertFalse(is_electronic_invoicing_enabled("Company A"))

    def test_company_without_settings_defaults_to_normal_erpnext_flow(self):
        frappe_module = SimpleNamespace(
            db=SimpleNamespace(get_value=lambda *args, **kwargs: None),
        )
        with patch.dict("sys.modules", {"frappe": frappe_module}):
            self.assertFalse(is_electronic_invoicing_enabled("Company without settings"))

    def test_each_company_has_an_independent_feature_state(self):
        states = {"Company A": 0, "Company B": 1}
        frappe_module = SimpleNamespace(
            db=SimpleNamespace(
                get_value=lambda doctype, filters, fields, **kwargs: SimpleNamespace(
                    name=filters["company"],
                    electronic_invoicing_enabled=states[filters["company"]],
                )
            ),
        )
        with patch.dict("sys.modules", {"frappe": frappe_module}):
            self.assertFalse(is_electronic_invoicing_enabled("Company A"))
            self.assertTrue(is_electronic_invoicing_enabled("Company B"))

    def test_existing_settings_with_null_flag_are_treated_as_active(self):
        frappe_module = SimpleNamespace(
            db=SimpleNamespace(
                get_value=lambda *args, **kwargs: SimpleNamespace(
                    name="Company A", electronic_invoicing_enabled=None
                )
            ),
        )
        with patch.dict("sys.modules", {"frappe": frappe_module}):
            self.assertTrue(is_electronic_invoicing_enabled("Company A"))

    def test_missing_company_settings_disable_site_wide_electronic_services(self):
        frappe_module = SimpleNamespace(get_all=lambda *args, **kwargs: [])
        with patch.dict("sys.modules", {"frappe": frappe_module}):
            self.assertFalse(is_electronic_invoicing_enabled())

    def test_shared_fields_are_enabled_if_any_company_has_ecf_active(self):
        settings = [
            SimpleNamespace(electronic_invoicing_enabled=0),
            SimpleNamespace(electronic_invoicing_enabled=1),
        ]
        frappe_module = SimpleNamespace(get_all=lambda *args, **kwargs: settings)
        with patch.dict("sys.modules", {"frappe": frappe_module}):
            self.assertTrue(is_electronic_invoicing_enabled())

        settings[:] = [
            SimpleNamespace(electronic_invoicing_enabled=0),
            SimpleNamespace(electronic_invoicing_enabled=0),
        ]
        with patch.dict("sys.modules", {"frappe": frappe_module}):
            self.assertFalse(is_electronic_invoicing_enabled())

    def test_pausing_is_allowed_when_no_dgii_submission_is_in_progress(self):
        frappe_module = SimpleNamespace(
            db=SimpleNamespace(exists=Mock(return_value=False)),
            _=lambda message: message,
            ValidationError=ValueError,
            throw=Mock(side_effect=lambda message, error: (_ for _ in ()).throw(error(message))),
        )
        with patch.dict("sys.modules", {"frappe": frappe_module}):
            enabled = validate_electronic_invoicing_transition("Company A", True, False)

        self.assertFalse(enabled)
        frappe_module.db.exists.assert_called_once_with(
            "ECF Document", {"company": "Company A", "dgii_status": "Envío en curso"}
        )

    def test_pausing_is_rejected_while_dgii_submission_is_in_progress(self):
        frappe_module = SimpleNamespace(
            db=SimpleNamespace(exists=Mock(return_value=True)),
            _=lambda message: message,
            ValidationError=ValueError,
            throw=Mock(side_effect=lambda message, error: (_ for _ in ()).throw(error(message))),
        )
        with patch.dict("sys.modules", {"frappe": frappe_module}):
            with self.assertRaisesRegex(ValueError, "envío a DGII en curso"):
                validate_electronic_invoicing_transition("Company A", True, False)

    def test_activation_does_not_run_pause_checks(self):
        frappe_module = SimpleNamespace(db=SimpleNamespace(exists=Mock()), _=lambda message: message)
        with patch.dict("sys.modules", {"frappe": frappe_module}):
            enabled = validate_electronic_invoicing_transition("Company A", False, True)

        self.assertTrue(enabled)
        frappe_module.db.exists.assert_not_called()


if __name__ == "__main__":
    unittest.main()