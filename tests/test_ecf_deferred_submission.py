import json
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from dgii_encf.dgii_encf.doctype.ecf_sequence import generation

from dgii_encf.dgii_encf.doctype.ecf_document.deferred_submission_policy import (
    build_deferred_consultation_url,
    deferred_temporary_state,
    hash_consultation_token,
    normalize_temporary_reason,
    run_generation_with_fallback,
    validate_consultation_base_url,
)
from dgii_encf.dgii_encf.doctype.ecf_document.printing import render_deferred_temporary_html
from dgii_encf.dgii_encf.doctype.ecf_document import deferred_submission as deferred_submission_api


class ECFDeferredSubmissionTests(unittest.TestCase):
    def test_temporary_document_reason_is_limited_to_dgii_model_32_cases(self):
        self.assertEqual(
            normalize_temporary_reason("e-CF no generado o no validado integralmente"),
            "e-CF no generado o no validado integralmente",
        )
        self.assertEqual(
            normalize_temporary_reason("Representación impresa no disponible"),
            "Representación impresa no disponible",
        )
        with self.assertRaisesRegex(ValueError, "motivo temporal"):
            normalize_temporary_reason("Otro motivo")

    def test_temporary_submission_doctype_is_read_only_for_direct_desk_writes(self):
        doctype_path = (
            Path(__file__).resolve().parents[1]
            / "dgii_encf"
            / "dgii_encf"
            / "doctype"
            / "ecf_deferred_submission"
            / "ecf_deferred_submission.json"
        )
        doctype = json.loads(doctype_path.read_text(encoding="utf-8"))

        self.assertEqual(doctype["name"], "ECF Deferred Submission")
        self.assertTrue(doctype["permissions"])
        self.assertTrue(all(permission.get("read") for permission in doctype["permissions"]))
        self.assertFalse(any(permission.get("create") or permission.get("write") for permission in doctype["permissions"]))
        self.assertFalse(any(permission.get("delete") for permission in doctype["permissions"]))

    def test_public_consultation_link_requires_https_and_a_valid_capability_token(self):
        token = "a" * 43
        self.assertEqual(
            build_deferred_consultation_url("https://ecf.example.do", token),
            "https://ecf.example.do/api/method/dgii_encf.dgii_encf.doctype.ecf_document.deferred_submission.get_deferred_ecf?token="
            + token,
        )
        self.assertEqual(len(hash_consultation_token(token)), 64)
        self.assertEqual(validate_consultation_base_url("https://ecf.example.do/"), "https://ecf.example.do")
        with self.assertRaisesRegex(ValueError, "HTTPS"):
            build_deferred_consultation_url("http://ecf.example.do", token)
        with self.assertRaisesRegex(ValueError, "HTTPS"):
            validate_consultation_base_url("https://ecf.example.do/path")
        with self.assertRaisesRegex(ValueError, "token"):
            hash_consultation_token("short")

    def test_public_xml_is_available_only_after_delay_and_dgii_acceptance(self):
        available_at = datetime(2026, 12, 9, 8, 0)
        before = available_at - timedelta(seconds=1)
        after = available_at + timedelta(seconds=1)
        args = {
            "environment": "eCF",
            "deferred_submission": True,
            "signed_xml": True,
            "anecf_status": "No solicitada",
            "available_at": available_at,
        }

        self.assertEqual(
            deferred_temporary_state(dgii_status="En proceso", now=after, **args),
            "Pendiente de aceptación DGII",
        )
        self.assertEqual(
            deferred_temporary_state(dgii_status="Aceptado", now=before, **args),
            "Disponible a partir de la fecha indicada",
        )
        self.assertEqual(
            deferred_temporary_state(dgii_status="Aceptado condicional", now=after, **args),
            "Disponible",
        )
        self.assertEqual(
            deferred_temporary_state(dgii_status="Rechazado", now=after, **args),
            "Rechazado por DGII",
        )
        self.assertEqual(
            deferred_temporary_state(
                dgii_status="Aceptado", now=after, **{**args, "anecf_status": "Resultado incierto"}
            ),
            "No disponible",
        )
        self.assertEqual(
            deferred_temporary_state(
                dgii_status="Aceptado", now=after, **{**args, "environment": "TesteCF"}
            ),
            "No disponible",
        )

    def test_failed_generation_rolls_back_before_creating_temporary_document(self):
        calls = []

        def generate():
            calls.append("generate")
            raise ValueError("local XSD validation failed")

        result = run_generation_with_fallback(
            lambda: calls.append("savepoint"),
            lambda: calls.append("rollback"),
            generate,
            lambda error: calls.append(f"temporary:{error}") or "temporary-record",
        )

        self.assertEqual(result, "temporary-record")
        self.assertEqual(
            calls,
            ["savepoint", "generate", "rollback", "temporary:local XSD validation failed"],
        )

    def test_deferred_invoice_validation_error_is_retried_inside_the_savepoint(self):
        calls = []

        def validate_invoice(*args):
            calls.append("invoice-validation")
            raise ValueError("required fiscal note reference is missing")

        with patch.object(generation, "validate_sales_invoice_ecf", side_effect=validate_invoice):
            result = run_generation_with_fallback(
                lambda: calls.append("savepoint"),
                lambda: calls.append("rollback"),
                lambda: generation._validate_and_generate_deferred_sales_invoice_ecf(
                    SimpleNamespace(name="SINV-TEST"), None
                ),
                lambda error: calls.append(f"temporary:{error}") or "temporary-record",
            )

        self.assertEqual(result, "temporary-record")
        self.assertEqual(
            calls,
            [
                "savepoint",
                "invoice-validation",
                "rollback",
                "temporary:required fiscal note reference is missing",
            ],
        )

    def test_deferred_validation_defers_only_fiscal_validation_errors(self):
        invoice_data = {
            "dgii_deferred_submission": 1,
            "dgii_ecf_type": "34",
            "is_return": 1,
            "is_debit_note": 0,
        }
        invoice = SimpleNamespace(company="Test Company", get=invoice_data.get)
        validation_error = generation.frappe.ValidationError("Missing e-CF note reference")
        with (
            patch.object(generation, "is_electronic_invoicing_enabled", return_value=True),
            patch.object(generation, "validate_sales_invoice_ecf_type", return_value="34"),
            patch.object(generation, "_validate_deferred_submission_request") as validate_deferred,
            patch.object(generation, "_validate_sales_invoice_note", side_effect=validation_error),
        ):
            generation.validate_sales_invoice_ecf(invoice)

        validate_deferred.assert_called_once_with(invoice, "34")

    def test_public_endpoint_does_not_read_xml_before_dgii_acceptance(self):
        api_frappe, database = _public_endpoint_frappe("En proceso", is_private=True)
        with (
            patch.object(deferred_submission_api, "frappe", api_frappe),
            patch.object(deferred_submission_api, "now_datetime", return_value=datetime(2026, 12, 10)),
        ):
            response = deferred_submission_api.get_deferred_ecf("a" * 43)

        self.assertEqual(response["status"], "Pendiente de aceptación DGII")
        self.assertNotIn("signed_xml", response)
        self.assertFalse(any(call.args[0] == "File" for call in database.get_value.call_args_list))

    def test_public_endpoint_returns_only_private_xml_after_validation(self):
        api_frappe, _ = _public_endpoint_frappe("Aceptado", is_private=True)
        with (
            patch.object(deferred_submission_api, "frappe", api_frappe),
            patch.object(deferred_submission_api, "now_datetime", return_value=datetime(2026, 12, 10)),
            patch.object(deferred_submission_api, "_validate_public_ecf") as validate_xml,
        ):
            response = deferred_submission_api.get_deferred_ecf("a" * 43)

        self.assertEqual(response["status"], "Disponible")
        self.assertEqual(response["encf"], "E310000000001")
        self.assertEqual(response["signed_xml"], "<eCF/>")
        validate_xml.assert_called_once()

    def test_public_endpoint_rejects_non_private_xml(self):
        api_frappe, _ = _public_endpoint_frappe("Aceptado", is_private=False)
        with (
            patch.object(deferred_submission_api, "frappe", api_frappe),
            patch.object(deferred_submission_api, "now_datetime", return_value=datetime(2026, 12, 10)),
            patch.object(deferred_submission_api, "_validate_public_ecf") as validate_xml,
        ):
            response = deferred_submission_api.get_deferred_ecf("a" * 43)

        self.assertEqual(response["status"], "No disponible")
        self.assertNotIn("signed_xml", response)
        validate_xml.assert_not_called()

    def test_temporary_representation_is_not_a_fiscal_ri_and_includes_consultation_link(self):
        html = render_deferred_temporary_html(
            {
                "issuer_name": "Empresa de prueba",
                "issuer_tax_id": "101010101",
                "issuer_address": "Calle de prueba 10",
                "buyer_name": "Cliente de prueba",
                "buyer_tax_id": "131313131",
                "issue_date": "08-12-2026",
                "items": [
                    {"description": "Servicio de prueba", "quantity": "2", "unit_price": "100.00", "amount": "200.00"}
                ],
                "subtotal": "200.00",
                "taxes": [{"label": "ITBIS", "amount": "36.00"}],
                "total": "236.00",
                "consultation_url": "https://ecf.example.do/api/method/consult?token=" + "a" * 43,
                "available_at": "09-12-2026 08:00",
            }
        )

        self.assertIn("Documento no válido para fines fiscales", html)
        self.assertIn("a partir de las veinticuatro (24) horas", html)
        self.assertIn("https://ecf.example.do/api/method/consult?token=", html)
        self.assertIn("Servicio de prueba", html)
        self.assertIn("236.00", html)
        self.assertNotIn("Aceptado por DGII", html)
        self.assertNotIn("e-NCF:", html)


def _public_endpoint_frappe(dgii_status, *, is_private):
    record = SimpleNamespace(
        name="ECF-DIF-2026-00001",
        company="Test Company",
        sales_invoice="SINV-00001",
        ecf_document=None,
        available_from="2026-12-09 08:00:00",
    )
    ecf_document = SimpleNamespace(
        name="ECF-00001",
        sales_invoice="SINV-00001",
        company="Test Company",
        dgii_status=dgii_status,
        signed_xml="/private/files/signed.xml",
        dgii_environment="eCF",
        deferred_submission=1,
        anecf_status="No solicitada",
        encf="E310000000001",
    )
    private_file = SimpleNamespace(is_private=is_private, get_content=lambda: b"<eCF/>")

    def get_value(doctype, *args, **kwargs):
        return {
            "ECF Deferred Submission": record.name,
            "Sales Invoice": 1,
            "ECF Document": ecf_document.name,
            "File": "FILE-00001",
        }[doctype]

    def get_doc(doctype, name):
        return {
            ("ECF Deferred Submission", record.name): record,
            ("ECF Document", ecf_document.name): ecf_document,
            ("File", "FILE-00001"): private_file,
        }[(doctype, name)]

    database = SimpleNamespace(get_value=unittest.mock.Mock(side_effect=get_value))
    fake_frappe = SimpleNamespace(
        db=database,
        get_doc=get_doc,
        log_error=unittest.mock.Mock(),
        throw=lambda message, error=None: (_ for _ in ()).throw(error(message)),
        DoesNotExistError=Exception,
    )
    return fake_frappe, database


if __name__ == "__main__":
    unittest.main()