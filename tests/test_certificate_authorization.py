import unittest
from types import SimpleNamespace
from unittest.mock import patch

import frappe
from dgii_encf.dgii_encf.doctype.ecf_settings.certificate_authorization import (
    build_certificate_authorization_fingerprint,
    certificate_authorization_is_current,
)
from dgii_encf.dgii_encf.doctype.ecf_settings.ecf_settings import ECFSettings
from dgii_encf.dgii_encf.doctype.ecf_document.ecf_document import (
    _assert_production_certificate_authorization,
)


class CertificateAuthorizationTests(unittest.TestCase):
    def test_fingerprint_binds_confirmation_to_company_tax_id_and_certificate(self):
        confirmed = build_certificate_authorization_fingerprint(
            "COMPANY-1", "1-01-12345-6", "a" * 64
        )

        self.assertEqual(
            confirmed,
            build_certificate_authorization_fingerprint("COMPANY-1", "101123456", "a" * 64),
        )
        self.assertNotEqual(
            confirmed,
            build_certificate_authorization_fingerprint("COMPANY-2", "101123456", "a" * 64),
        )
        self.assertNotEqual(
            confirmed,
            build_certificate_authorization_fingerprint("COMPANY-1", "101123457", "a" * 64),
        )
        self.assertNotEqual(
            confirmed,
            build_certificate_authorization_fingerprint("COMPANY-1", "101123456", "b" * 64),
        )

    def test_production_authorization_requires_a_matching_saved_fingerprint(self):
        fingerprint = build_certificate_authorization_fingerprint("COMPANY-1", "101123456", "a" * 64)

        self.assertTrue(certificate_authorization_is_current(1, fingerprint, fingerprint))
        self.assertFalse(certificate_authorization_is_current(0, fingerprint, fingerprint))
        self.assertFalse(certificate_authorization_is_current(1, "", fingerprint))
        self.assertFalse(certificate_authorization_is_current(1, fingerprint, "b" * 64))

    @patch(
        "dgii_encf.dgii_encf.doctype.ecf_settings.ecf_settings.production_certificate_authorization_fingerprint",
        return_value="b" * 64,
    )
    def test_settings_controller_invalidates_confirmation_when_context_changes(self, _fingerprint):
        settings = SimpleNamespace(
            environment="eCF",
            certificate_file="/private/certificate.p12",
            dgii_certificate_authorization_confirmed=1,
            dgii_certificate_authorization_fingerprint="a" * 64,
        )
        previous = SimpleNamespace(
            dgii_certificate_authorization_confirmed=1,
            get=lambda fieldname: "a" * 64,
        )

        ECFSettings._validate_production_certificate_authorization(settings, previous)

        self.assertEqual(settings.dgii_certificate_authorization_confirmed, 0)
        self.assertEqual(settings.dgii_certificate_authorization_fingerprint, "")

    @patch(
        "dgii_encf.dgii_encf.doctype.ecf_settings.ecf_settings.production_certificate_authorization_fingerprint",
        return_value="a" * 64,
    )
    def test_settings_controller_keeps_matching_authorization(self, _fingerprint):
        settings = SimpleNamespace(
            environment="eCF",
            certificate_file="/private/certificate.p12",
            dgii_certificate_authorization_confirmed=1,
            dgii_certificate_authorization_fingerprint="a" * 64,
        )
        previous = SimpleNamespace(
            dgii_certificate_authorization_confirmed=1,
            get=lambda fieldname: "a" * 64,
        )

        ECFSettings._validate_production_certificate_authorization(settings, previous)

        self.assertEqual(settings.dgii_certificate_authorization_confirmed, 1)
        self.assertEqual(settings.dgii_certificate_authorization_fingerprint, "a" * 64)

    @patch(
        "dgii_encf.dgii_encf.doctype.ecf_settings.ecf_settings.production_certificate_authorization_fingerprint",
        return_value="b" * 64,
    )
    def test_production_signing_rejects_a_changed_certificate_or_issuer(self, _fingerprint):
        settings = SimpleNamespace(
            environment="eCF",
            dgii_certificate_authorization_confirmed=1,
            dgii_certificate_authorization_fingerprint="a" * 64,
        )

        with patch(
            "dgii_encf.dgii_encf.doctype.ecf_document.ecf_document._",
            side_effect=lambda message: message,
        ), patch(
            "dgii_encf.dgii_encf.doctype.ecf_document.ecf_document.frappe.throw",
            side_effect=frappe.ValidationError,
        ):
            with self.assertRaises(frappe.ValidationError):
                _assert_production_certificate_authorization(settings)

    @patch(
        "dgii_encf.dgii_encf.doctype.ecf_settings.ecf_settings.production_certificate_authorization_fingerprint",
        return_value="a" * 64,
    )
    def test_production_signing_accepts_the_same_confirmed_identity(self, _fingerprint):
        settings = SimpleNamespace(
            environment="eCF",
            dgii_certificate_authorization_confirmed=1,
            dgii_certificate_authorization_fingerprint="a" * 64,
        )

        _assert_production_certificate_authorization(settings)


if __name__ == "__main__":
    unittest.main()