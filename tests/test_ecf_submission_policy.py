import unittest

from requests.exceptions import ConnectTimeout, ConnectionError, ReadTimeout
from urllib3.exceptions import NewConnectionError

from dgii_encf.dgii_encf.doctype.ecf_document.submission_policy import (
    MAX_AUTOMATIC_STATUS_CHECKS,
    MAX_AUTOMATIC_SUBMISSION_RETRIES,
    MAX_STATUS_CHECKS_PER_RUN,
    is_bulk_candidate,
    is_definite_connection_failure,
    is_anecf_state_blocking,
    is_manual_invoice_retry_allowed,
    build_submission_idempotency_key,
    is_contingency_ri_allowed,
    is_deferred_submission_ri_allowed,
    deferred_submission_deadline,
    deferred_submission_deadline_status,
    recovery_deadline_status,
    submission_retry_backoff_minutes,
    is_minor_expense_auto_submission_ready,
    is_sales_invoice_auto_submission_ready,
    is_purchase_invoice_auto_submission_ready,
    is_submission_allowed,
    status_check_backoff_minutes,
    recovery_retry_is_allowed,
    should_escalate_status_checks,
    should_escalate_submission_retry,
    validate_submission_payload_hash,
    validate_deferred_submission,
)


class ECFSubmissionPolicyTests(unittest.TestCase):
    def test_deferred_submission_requires_production_authorization_and_supported_type(self):
        self.assertFalse(validate_deferred_submission(0, "31", "TesteCF", 0))
        self.assertTrue(validate_deferred_submission("1", "31", "eCF", 1))

        for ecf_type, environment, authorized, message in (
            ("31", "eCF", 0, "autorización previa"),
            ("31", "TesteCF", 1, "solo puede usarse en producción"),
            ("41", "eCF", 1, "no admite el indicador"),
        ):
            with self.subTest(ecf_type=ecf_type, environment=environment):
                with self.assertRaisesRegex(ValueError, message):
                    validate_deferred_submission(1, ecf_type, environment, authorized)

    def test_deferred_ri_requires_signed_production_xml_and_non_rejected_state(self):
        self.assertTrue(is_deferred_submission_ri_allowed("En proceso", True, "eCF", True))
        self.assertTrue(is_deferred_submission_ri_allowed("Aceptado", True, "eCF", True))
        self.assertFalse(is_deferred_submission_ri_allowed("Rechazado", True, "eCF", True))
        self.assertFalse(is_deferred_submission_ri_allowed("En proceso", False, "eCF", True))
        self.assertFalse(is_deferred_submission_ri_allowed("En proceso", True, "TesteCF", True))
        self.assertFalse(is_deferred_submission_ri_allowed("En proceso", True, "eCF", False))
        self.assertFalse(
            is_deferred_submission_ri_allowed("En proceso", True, "eCF", True, "Resultado incierto")
        )

    def test_deferred_submission_deadline_supports_only_the_authorized_windows(self):
        from datetime import datetime, timedelta

        issue_date = "2026-12-08"
        issue_time = "07:18:00"
        deadline_24h = deferred_submission_deadline(issue_date, issue_time, "24")
        deadline_96h = deferred_submission_deadline(issue_date, issue_time, "96")
        self.assertEqual(deadline_24h, datetime(2026, 12, 9, 7, 18))
        self.assertEqual(deadline_96h, datetime(2026, 12, 12, 7, 18))
        with self.assertRaisesRegex(ValueError, "24 horas o 96 horas"):
            deferred_submission_deadline(issue_date, issue_time, "48")

        self.assertEqual(
            deferred_submission_deadline_status(deadline_24h, deadline_24h), "Dentro del plazo"
        )
        self.assertEqual(
            deferred_submission_deadline_status(deadline_24h, deadline_24h + timedelta(seconds=1)),
            "Plazo excedido",
        )
        self.assertEqual(deferred_submission_deadline_status(None, deadline_24h), "No aplica")

    def test_status_check_backoff_grows_exponentially_and_repeated_states_slow_down(self):
        self.assertEqual(
            [status_check_backoff_minutes(attempt) for attempt in range(1, 8)],
            [1, 2, 4, 8, 16, 32, 60],
        )
        self.assertEqual(status_check_backoff_minutes(100), 60)
        self.assertEqual(status_check_backoff_minutes(2, repeated_state_count=1), 4)
        self.assertEqual(status_check_backoff_minutes(2, repeated_state_count=10), 1440)

    def test_automatic_status_and_submission_retries_have_explicit_limits(self):
        self.assertEqual(MAX_AUTOMATIC_STATUS_CHECKS, 24)
        self.assertEqual(MAX_AUTOMATIC_SUBMISSION_RETRIES, 10)
        self.assertEqual(MAX_STATUS_CHECKS_PER_RUN, 10)
        self.assertFalse(should_escalate_status_checks(MAX_AUTOMATIC_STATUS_CHECKS - 1))
        self.assertTrue(should_escalate_status_checks(MAX_AUTOMATIC_STATUS_CHECKS))
        self.assertFalse(should_escalate_submission_retry(MAX_AUTOMATIC_SUBMISSION_RETRIES - 1))
        self.assertTrue(should_escalate_submission_retry(MAX_AUTOMATIC_SUBMISSION_RETRIES))

    def test_submission_retry_backoff_grows_and_is_capped(self):
        self.assertEqual(
            [submission_retry_backoff_minutes(attempt) for attempt in range(1, 8)],
            [1, 2, 4, 8, 16, 32, 60],
        )
        self.assertEqual(submission_retry_backoff_minutes(100), 60)

    def test_retry_identity_is_stable_and_rejects_changed_signed_payload(self):
        key = build_submission_idempotency_key("TesteCF", "00112226261", "E310000000001")
        self.assertEqual(key, build_submission_idempotency_key("TesteCF", "00112226261", "E310000000001"))
        self.assertNotEqual(key, build_submission_idempotency_key("eCF", "00112226261", "E310000000001"))

        payload_hash = validate_submission_payload_hash(None, b"signed-xml")
        self.assertEqual(validate_submission_payload_hash(payload_hash, b"signed-xml"), payload_hash)
        with self.assertRaisesRegex(ValueError, "XML firmado cambió"):
            validate_submission_payload_hash(payload_hash, b"different-xml")

    def test_contingency_print_is_limited_to_signed_confirmed_network_failures(self):
        self.assertTrue(is_contingency_ri_allowed("Fallo de red", True, "eCF"))
        self.assertFalse(is_contingency_ri_allowed("Fallo de red", False, "eCF"))
        self.assertFalse(is_contingency_ri_allowed("Fallo de red", True, "TesteCF"))
        self.assertFalse(is_contingency_ri_allowed("Envío incierto", True, "eCF"))
        self.assertFalse(is_contingency_ri_allowed("Rechazado", True, "eCF"))
        for anecf_status in (
            "Preparada",
            "Anulando",
            "Anulación confirmada",
            "Rechazada",
            "Resultado parcial",
            "Resultado incierto",
        ):
            self.assertTrue(is_anecf_state_blocking(anecf_status))
            self.assertFalse(is_contingency_ri_allowed("Fallo de red", True, "eCF", anecf_status))
        self.assertFalse(is_anecf_state_blocking("Error de autenticación"))

    def test_recovery_deadline_allows_retries_only_through_the_deadline(self):
        from datetime import datetime, timedelta

        deadline = datetime(2026, 12, 10, 12, 0, 0)
        self.assertEqual(recovery_deadline_status(deadline, deadline - timedelta(seconds=1)), "Dentro del plazo")
        self.assertEqual(recovery_deadline_status(deadline, deadline), "Dentro del plazo")
        self.assertEqual(recovery_deadline_status(deadline, deadline + timedelta(seconds=1)), "Plazo excedido")
        self.assertEqual(recovery_deadline_status(None, deadline), "Sin ventana de recuperación")
        self.assertTrue(recovery_retry_is_allowed(deadline, deadline - timedelta(seconds=1)))
        self.assertTrue(recovery_retry_is_allowed(deadline, deadline))
        self.assertFalse(recovery_retry_is_allowed(deadline, deadline + timedelta(seconds=1)))
        self.assertFalse(recovery_retry_is_allowed(None, deadline))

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
        self.assertFalse(is_sales_invoice_auto_submission_ready("31", "No enviado", True, True))

    def test_auto_submission_covers_only_signed_unsent_purchase_ecfs(self):
        for ecf_type in ("34", "41", "47"):
            with self.subTest(ecf_type=ecf_type):
                self.assertTrue(is_purchase_invoice_auto_submission_ready(ecf_type, "No enviado", True))

        for values in (
            ("41", "Aceptado", True),
            ("47", "Envío incierto", True),
            ("41", "No enviado", False),
            ("34", "Aceptado", True),
            ("31", "No enviado", True),
        ):
            with self.subTest(values=values):
                self.assertFalse(is_purchase_invoice_auto_submission_ready(*values))

    def test_auto_submission_covers_only_signed_unsent_minor_expense_ecfs(self):
        self.assertTrue(is_minor_expense_auto_submission_ready("43", "No enviado", True))
        for values in (
            ("43", "Aceptado", True),
            ("43", "Envío incierto", True),
            ("43", "No enviado", False),
            ("41", "No enviado", True),
        ):
            with self.subTest(values=values):
                self.assertFalse(is_minor_expense_auto_submission_ready(*values))


if __name__ == "__main__":
    unittest.main()