import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import frappe
import requests

from dgii_encf.dgii_encf.doctype.ecf_document.dgii_client import DGIIAPIError
from dgii_encf.dgii_encf.doctype.ecf_settings import ecf_settings


class TestCFAccessDiagnosticTests(unittest.TestCase):
    def setUp(self):
        self.settings = SimpleNamespace(
            company="COMPANY-1",
            environment="TesteCF",
            check_permission=Mock(),
        )
        self.client = SimpleNamespace(
            authenticate=Mock(return_value={"token": "hidden-token"}),
            query_track_ids=Mock(return_value={"trackId": "test-track", "estado": "Aceptado"}),
            query_ecf_status=Mock(
                return_value={
                    "codigo": 1,
                    "estado": "Aceptado",
                    "rncEmisor": "101010101",
                    "ncfElectronico": "E310000000001",
                    "rncComprador": "131313131",
                    "codigoSeguridad": "AbC+/1",
                }
            ),
        )

    def _run_diagnostic(
        self,
        encf="E310000000001",
        buyer_rnc="131313131",
        security_code="AbC+/1",
        issuer_encf="",
    ):
        with patch.object(frappe, "get_doc", return_value=self.settings), patch.object(
            frappe.db, "get_value", return_value="101-01010-1"
        ), patch(
            "dgii_encf.dgii_encf.doctype.ecf_document.ecf_document._certificate_material",
            return_value=(b"private-test-certificate", "test-password"),
        ), patch(
            "dgii_encf.dgii_encf.doctype.ecf_document.ecf_document._dgii_client",
            return_value=self.client,
        ), patch.object(ecf_settings, "_save_auth_response"):
            return ecf_settings.diagnose_testcf_access(
                "COMPANY-1",
                encf=encf,
                rnc_comprador=buyer_rnc,
                security_code=security_code,
                issuer_encf=issuer_encf,
            )

    def test_confirms_delegated_issuer_access_only_when_dgii_returns_track_id(self):
        result = self._run_diagnostic(issuer_encf="E310000000001")

        self.assertEqual(result["delegation"]["status"], "confirmed")
        self.assertIn("emisor", result["delegation"]["message"])
        self.client.query_track_ids.assert_called_once_with("101010101", "E310000000001")

    def test_track_id_not_found_does_not_confirm_delegation(self):
        self.client.query_track_ids.return_value = {"trackId": None, "estado": None}

        result = self._run_diagnostic(issuer_encf="E310000000001")

        self.assertEqual(result["delegation"]["status"], "not_confirmed")

    def test_track_id_forbidden_does_not_claim_delegate_role_is_missing(self):
        self.client.query_track_ids.side_effect = DGIIAPIError("forbidden", response_data={"http_status": 403})

        result = self._run_diagnostic(issuer_encf="E310000000001")

        self.assertEqual(result["delegation"]["status"], "denied")
        self.assertIn("delegación", result["delegation"]["message"].casefold())
        self.assertEqual(result["representative"]["status"], "pending")

    def test_confirms_authentication_and_only_matching_existing_ecf_query(self):
        result = self._run_diagnostic()

        self.assertTrue(result["technical_access_confirmed"])
        self.assertEqual(result["authentication"]["status"], "confirmed")
        self.assertEqual(result["query"]["status"], "confirmed")
        self.assertEqual(result["query"]["dgii_status"], "Aceptado")
        self.assertEqual(result["representative"]["status"], "pending")
        self.client.query_ecf_status.assert_called_once_with(
            "101010101", "E310000000001", "131313131", "AbC+/1"
        )

    def test_authentication_only_diagnostic_does_not_query_or_issue_ecf(self):
        result = self._run_diagnostic(encf="", buyer_rnc="", security_code="")

        self.assertFalse(result["technical_access_confirmed"])
        self.assertEqual(result["authentication"]["status"], "confirmed")
        self.assertEqual(result["query"]["status"], "not_requested")
        self.client.query_ecf_status.assert_not_called()

    def test_partial_ecf_details_are_not_sent_to_dgii(self):
        result = self._run_diagnostic(encf="E310000000001", buyer_rnc="", security_code="")

        self.assertEqual(result["query"]["status"], "incomplete")
        self.client.query_ecf_status.assert_not_called()

    def test_authentication_failure_skips_query(self):
        self.client.authenticate.side_effect = ValueError("certificado de prueba inválido")

        result = self._run_diagnostic()

        self.assertEqual(result["authentication"]["status"], "failed")
        self.assertEqual(result["query"]["status"], "not_run")
        self.client.query_ecf_status.assert_not_called()

    def test_authentication_failure_skips_issuer_delegation_query(self):
        self.client.authenticate.side_effect = ValueError("certificado de prueba inválido")

        result = self._run_diagnostic(issuer_encf="E310000000001")

        self.assertEqual(result["delegation"]["status"], "not_run")
        self.client.query_track_ids.assert_not_called()

    def test_dgii_forbidden_response_does_not_claim_legal_role_failure(self):
        self.client.query_ecf_status.side_effect = DGIIAPIError(
            "forbidden", response_data={"http_status": 403}
        )

        result = self._run_diagnostic()

        self.assertEqual(result["query"]["status"], "denied")
        self.assertEqual(result["representative"]["status"], "pending")
        self.assertIn("OFV", result["query"]["message"])

    def test_mismatching_dgii_response_does_not_confirm_query_access(self):
        self.client.query_ecf_status.return_value["codigoSeguridad"] = "ZZ9999"

        result = self._run_diagnostic()

        self.assertFalse(result["technical_access_confirmed"])
        self.assertEqual(result["query"]["status"], "not_confirmed")
        self.assertNotIn("dgii_status", result["query"])

    def test_not_found_ecf_status_does_not_confirm_query_access(self):
        self.client.query_ecf_status.return_value["codigo"] = 0
        self.client.query_ecf_status.return_value["estado"] = "El e-CF no fue encontrado"

        result = self._run_diagnostic()

        self.assertEqual(result["query"]["status"], "not_confirmed")

    def test_missing_dgii_result_code_does_not_confirm_query_access(self):
        del self.client.query_ecf_status.return_value["codigo"]

        result = self._run_diagnostic()

        self.assertEqual(result["query"]["status"], "not_confirmed")

    def test_connection_error_does_not_echo_security_code(self):
        self.client.query_ecf_status.side_effect = requests.exceptions.ConnectionError(
            "request to endpoint failed with codigoseguridad=AbC+/1"
        )

        result = self._run_diagnostic()

        self.assertEqual(result["query"]["status"], "error")
        self.assertNotIn("AbC+/1", result["query"]["message"])

    def test_diagnostic_is_restricted_to_testecf(self):
        self.settings.environment = "eCF"
        with patch.object(frappe, "get_doc", return_value=self.settings):
            with self.assertRaises(frappe.ValidationError):
                ecf_settings.diagnose_testcf_access("COMPANY-1")


if __name__ == "__main__":
    unittest.main()