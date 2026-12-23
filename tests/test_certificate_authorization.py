import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import frappe
from cryptography import x509
from cryptography.x509.oid import NameOID
from dgii_encf.dgii_encf.doctype.ecf_settings.certificate_authorization import (
    build_certificate_authorization_fingerprint,
    certificate_authorization_is_current,
    certificate_subject_serial_number,
    validate_certificate_subject_identity,
)
from dgii_encf.dgii_encf.doctype.ecf_settings import ecf_settings as ecf_settings_module
from dgii_encf.dgii_encf.doctype.ecf_settings.ecf_settings import ECFSettings
from dgii_encf.dgii_encf.doctype.ecf_document.ecf_document import (
    _assert_production_certificate_authorization,
)


class CertificateAuthorizationTests(unittest.TestCase):
    def setUp(self):
        from pathlib import Path

        self.settings_path = (
            Path(__file__).resolve().parents[1]
            / "dgii_encf"
            / "dgii_encf"
            / "doctype"
            / "ecf_settings"
            / "ecf_settings.json"
        )

    def test_certificate_subject_serial_number_accepts_rnc_cedula_or_passport_identifiers(self):
        for value, expected in (
            ("101-01010-1", "101010101"),
            ("001-0101010-1", "00101010101"),
            ("ab-1234567", "AB1234567"),
        ):
            with self.subTest(value=value):
                certificate = SimpleNamespace(
                    subject=x509.Name([x509.NameAttribute(NameOID.SERIAL_NUMBER, value)])
                )
                self.assertEqual(certificate_subject_serial_number(certificate), expected)

    def test_certificate_subject_must_include_an_owner_identifier(self):
        certificate = SimpleNamespace(
            subject=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Representative")])
        )
        with self.assertRaisesRegex(ValueError, "SN"):
            certificate_subject_serial_number(certificate)

    def test_certificate_subject_serial_number_must_match_declared_holder_identity(self):
        certificate = SimpleNamespace(
            subject=x509.Name([x509.NameAttribute(NameOID.SERIAL_NUMBER, "001-0101010-1")])
        )

        self.assertEqual(
            validate_certificate_subject_identity(certificate, "00101010101"),
            "00101010101",
        )
        with self.assertRaisesRegex(ValueError, "no coincide"):
            validate_certificate_subject_identity(certificate, "101010101")

    def test_ecf_settings_has_encrypted_optional_certificate_holder_identifier(self):
        import json

        settings = json.loads(self.settings_path.read_text(encoding="utf-8"))
        field = next(
            field
            for field in settings["fields"]
            if field["fieldname"] == "dgii_certificate_holder_identifier"
        )
        self.assertEqual(field["fieldtype"], "Password")
        self.assertEqual(field["depends_on"], "eval:doc.environment == 'eCF'")
        self.assertIn("certificate_password", settings["field_order"])
        self.assertIn("dgii_certificate_holder_identifier", settings["field_order"])

    def test_production_fingerprint_checks_certificate_sn_against_encrypted_holder_identifier(self):
        certificate = SimpleNamespace(
            subject=x509.Name([x509.NameAttribute(NameOID.SERIAL_NUMBER, "101-01010-1")]),
            fingerprint=Mock(return_value=SimpleNamespace(hex=lambda: "a" * 64)),
        )
        file_doc = SimpleNamespace(is_private=True, get_content=Mock(return_value=b"pkcs12"))

        def throw(message, exception=None):
            raise (exception or ValueError)(message)

        fake_frappe = SimpleNamespace(
            ValidationError=ValueError,
            db=SimpleNamespace(
                get_value=Mock(
                    side_effect=lambda doctype, *args, **kwargs: (
                        "FILE-1" if doctype == "File" else "00112226261"
                    )
                )
            ),
            get_doc=Mock(return_value=file_doc),
            throw=throw,
        )
        settings = SimpleNamespace(
            certificate_file="/private/company.p12",
            company="COMPANY-1",
            get_password=Mock(
                side_effect=lambda fieldname, **kwargs: {
                    "certificate_password": "secret",
                    "dgii_certificate_holder_identifier": "101-01010-1",
                }.get(fieldname)
            ),
        )

        with (
            patch.object(ecf_settings_module, "frappe", fake_frappe),
            patch.object(ecf_settings_module, "_", side_effect=lambda message: message),
            patch(
                "dgii_encf.dgii_encf.doctype.ecf_document.signing.load_pkcs12_certificate",
                return_value=b"certificate-pem",
            ),
            patch.object(ecf_settings_module.x509, "load_pem_x509_certificate", return_value=certificate),
        ):
            fingerprint = ecf_settings_module.production_certificate_authorization_fingerprint(settings)

        self.assertEqual(
            fingerprint,
            build_certificate_authorization_fingerprint("COMPANY-1", "00112226261", "a" * 64),
        )
        settings.get_password.assert_any_call("dgii_certificate_holder_identifier", raise_exception=False)

    def test_production_fingerprint_rejects_holder_identity_mismatch(self):
        certificate = SimpleNamespace(
            subject=x509.Name([x509.NameAttribute(NameOID.SERIAL_NUMBER, "101-01010-1")]),
            fingerprint=Mock(return_value=SimpleNamespace(hex=lambda: "a" * 64)),
        )
        file_doc = SimpleNamespace(is_private=True, get_content=Mock(return_value=b"pkcs12"))

        def throw(message, exception=None):
            raise (exception or ValueError)(message)

        fake_frappe = SimpleNamespace(
            ValidationError=ValueError,
            db=SimpleNamespace(
                get_value=Mock(side_effect=lambda doctype, *args, **kwargs: (
                    "FILE-1" if doctype == "File" else "00112226261"
                ))
            ),
            get_doc=Mock(return_value=file_doc),
            throw=throw,
        )
        settings = SimpleNamespace(
            certificate_file="/private/company.p12",
            certificate_password="",
            company="COMPANY-1",
            get_password=Mock(
                side_effect=lambda fieldname, **kwargs: {
                    "certificate_password": "secret",
                    "dgii_certificate_holder_identifier": "001-1222626-1",
                }.get(fieldname)
            ),
        )

        with (
            patch.object(ecf_settings_module, "frappe", fake_frappe),
            patch.object(ecf_settings_module, "_", side_effect=lambda message: message),
            patch(
                "dgii_encf.dgii_encf.doctype.ecf_document.signing.load_pkcs12_certificate",
                return_value=b"certificate-pem",
            ),
            patch.object(ecf_settings_module.x509, "load_pem_x509_certificate", return_value=certificate),
        ):
            with self.assertRaisesRegex(ValueError, "SN del certificado no coincide"):
                ecf_settings_module.production_certificate_authorization_fingerprint(settings)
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