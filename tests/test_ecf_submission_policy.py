import unittest

from requests.exceptions import ConnectTimeout, ConnectionError, ReadTimeout
from urllib3.exceptions import NewConnectionError

from dgii_encf.dgii_encf.doctype.ecf_document.submission_policy import (
    is_bulk_candidate,
    is_definite_connection_failure,
    is_manual_invoice_retry_allowed,
    is_sales_invoice_auto_submission_ready,
    is_submission_allowed,
)


class ECFSubmissionPolicyTests(unittest.TestCase):
    def test_only_unsent_documents_and_known_network_failures_can_be_sent(self):
        self.assertTrue(is_submission_allowed("No enviado"))
        self.assertTrue(is_submission_allowed("Fallo de red"))

        for status in (
            "Envío en curso",
            "Enviado",
            "En proceso",
            "Aceptado",
            "Aceptado condicional",
            "Rechazado",
            "No encontrado",
            "Error de transmisión",
            "Envío incierto",
        ):
            with self.subTest(status=status):
                self.assertFalse(is_submission_allowed(status))

    def test_manual_invoice_retry_is_only_allowed_after_a_definite_network_failure(self):
        self.assertTrue(is_manual_invoice_retry_allowed("Fallo de red"))
        for status in ("No enviado", "Enviado", "Envío incierto", "Aceptado", "Rechazado"):
            with self.subTest(status=status):
                self.assertFalse(is_manual_invoice_retry_allowed(status))

    def test_only_connection_establishment_errors_are_safe_to_retry(self):
        self.assertTrue(is_definite_connection_failure(ConnectTimeout("connection timed out")))
        self.assertTrue(
            is_definite_connection_failure(ConnectionError(NewConnectionError(None, "connection refused")))
        )
        self.assertFalse(is_definite_connection_failure(ReadTimeout("response timed out")))
        self.assertFalse(is_definite_connection_failure(ConnectionError("connection reset during upload")))

    def test_bulk_actions_select_only_the_matching_unsigned_or_signed_documents(self):
        self.assertTrue(is_bulk_candidate("sign_and_send", True, False, "No enviado"))
        self.assertFalse(is_bulk_candidate("sign_and_send", True, True, "No enviado"))
        self.assertTrue(is_bulk_candidate("send_signed", True, True, "Fallo de red"))
        self.assertFalse(is_bulk_candidate("send_signed", True, False, "No enviado"))
        self.assertTrue(is_bulk_candidate("sign_only", True, False, "No enviado"))
        self.assertFalse(is_bulk_candidate("sign_only", False, False, "No enviado"))
        self.assertFalse(is_bulk_candidate("sign_only", True, False, "Aceptado"))
        self.assertFalse(is_bulk_candidate("unknown", True, False, "No enviado"))

    def test_auto_submission_covers_sales_invoices_and_credit_and_debit_notes(self):
        for ecf_type in ("31", "32", "33", "34", "44", "45", "46"):
            with self.subTest(ecf_type=ecf_type):
                self.assertTrue(is_sales_invoice_auto_submission_ready(ecf_type, "No enviado", True))

        self.assertFalse(is_sales_invoice_auto_submission_ready("33", "Aceptado", True))
        self.assertFalse(is_sales_invoice_auto_submission_ready("34", "No enviado", False))
        self.assertFalse(is_sales_invoice_auto_submission_ready("41", "No enviado", True))


if __name__ == "__main__":
    unittest.main()