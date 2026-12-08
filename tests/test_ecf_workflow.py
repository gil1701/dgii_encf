import unittest

from dgii_encf.dgii_encf.doctype.ecf_document.validation_workflow import (
    poll_dgii_status_until_terminal,
    process_pending_status_checks,
    run_validate_sign_send,
)


class ECFValidationWorkflowTests(unittest.TestCase):
    def test_generates_signs_persists_and_sends_in_order(self):
        actions = []

        result = run_validate_sign_send(
            has_generated_xml=False,
            has_signed_xml=False,
            generate_xml=lambda: actions.append("generate"),
            sign_xml=lambda: actions.append("sign"),
            persist=lambda: actions.append("persist"),
            send=lambda: actions.append("send") or {"status": "Enviado"},
        )

        self.assertEqual(actions, ["generate", "sign", "persist", "send"])
        self.assertEqual(result, {"status": "Enviado"})

    def test_reuses_generated_and_signed_xml_without_signing_twice(self):
        actions = []

        run_validate_sign_send(
            has_generated_xml=True,
            has_signed_xml=True,
            generate_xml=lambda: actions.append("generate"),
            sign_xml=lambda: actions.append("sign"),
            persist=lambda: actions.append("persist"),
            send=lambda: actions.append("send"),
        )

        self.assertEqual(actions, ["persist", "send"])

    def test_does_not_persist_or_send_if_signing_fails(self):
        actions = []

        def fail_signing():
            actions.append("sign")
            raise ValueError("XML inválido")

        with self.assertRaisesRegex(ValueError, "XML inválido"):
            run_validate_sign_send(
                has_generated_xml=True,
                has_signed_xml=False,
                generate_xml=lambda: actions.append("generate"),
                sign_xml=fail_signing,
                persist=lambda: actions.append("persist"),
                send=lambda: actions.append("send"),
            )

        self.assertEqual(actions, ["sign"])

    def test_queries_dgii_after_a_submission_with_track_id(self):
        actions = []

        result = run_validate_sign_send(
            has_generated_xml=True,
            has_signed_xml=True,
            generate_xml=lambda: actions.append("generate"),
            sign_xml=lambda: actions.append("sign"),
            persist=lambda: actions.append("persist"),
            send=lambda: actions.append("send") or {"status": "Enviado", "track_id": "track-1"},
            query_status=lambda: actions.append("query") or {"status": "Aceptado"},
        )

        self.assertEqual(actions, ["persist", "send", "query"])
        self.assertEqual(result["status"], "Aceptado")
        self.assertEqual(result["track_id"], "track-1")

    def test_does_not_query_synchronous_rfce_or_failed_submission(self):
        for send_result in (
            {"status": "Aceptado"},
            {"status": "Fallo de red"},
            {"status": "Envío incierto"},
        ):
            with self.subTest(status=send_result["status"]):
                actions = []
                result = run_validate_sign_send(
                    has_generated_xml=True,
                    has_signed_xml=True,
                    generate_xml=lambda: None,
                    sign_xml=lambda: None,
                    persist=lambda: None,
                    send=lambda: send_result,
                    query_status=lambda: actions.append("query"),
                )
                self.assertEqual(actions, [])
                self.assertEqual(result, send_result)

    def test_polls_track_id_until_dgii_accepts_and_preserves_submission_details(self):
        statuses = iter(
            [
                {"status": "En proceso"},
                {"status": "No encontrado"},
                {"status": "Aceptado"},
            ]
        )
        waits = []

        result = poll_dgii_status_until_terminal(
            {"status": "En proceso", "track_id": "track-1", "message": "Recibido"},
            query_status=lambda: next(statuses),
            wait=waits.append,
            attempts=4,
            interval=5,
        )

        self.assertEqual(result["status"], "Aceptado")
        self.assertEqual(result["track_id"], "track-1")
        self.assertEqual(result["submission_message"], "Recibido")
        self.assertEqual(waits, [5, 5, 5])

    def test_does_not_poll_without_track_id_or_after_terminal_status(self):
        for result in ({"status": "Enviado"}, {"status": "Aceptado", "track_id": "track-1"}):
            with self.subTest(result=result):
                queries = []
                waits = []
                self.assertEqual(
                    poll_dgii_status_until_terminal(
                        result,
                        query_status=lambda: queries.append("query"),
                        wait=waits.append,
                    ),
                    result,
                )
                self.assertEqual(queries, [])
                self.assertEqual(waits, [])

    def test_polls_rfce_by_ecfn_when_no_track_id_was_returned(self):
        waits = []

        result = poll_dgii_status_until_terminal(
            {"status": "No encontrado"},
            query_status=lambda: {"status": "Aceptado"},
            wait=waits.append,
            attempts=1,
            interval=5,
        )

        self.assertEqual(result["status"], "Aceptado")
        self.assertNotIn("track_id", result)
        self.assertEqual(waits, [5])

    def test_polls_uncertain_signed_ecf_by_ecfn_before_resuming_recovery(self):
        result = poll_dgii_status_until_terminal(
            {"status": "Envío incierto"},
            query_status=lambda: {"status": "Aceptado"},
            wait=lambda _interval: None,
            attempts=1,
        )

        self.assertEqual(result["status"], "Aceptado")

    def test_pending_status_batch_keeps_processing_after_a_query_error(self):
        actions = []

        def query_status(name):
            actions.append(("query", name))
            if name == "broken":
                raise RuntimeError("DGII temporalmente no disponible")

        result = process_pending_status_checks(
            ["accepted", "broken", "pending"],
            query_status=query_status,
            commit=lambda: actions.append(("commit",)),
            rollback=lambda: actions.append(("rollback",)),
            log_error=lambda name, error: actions.append(("error", name, str(error))),
        )

        self.assertEqual(result, {"checked": 2, "failed": 1})
        self.assertEqual(
            actions,
            [
                ("query", "accepted"),
                ("commit",),
                ("query", "broken"),
                ("rollback",),
                ("error", "broken", "DGII temporalmente no disponible"),
                ("query", "pending"),
                ("commit",),
            ],
        )

    def test_pending_status_batch_records_schedule_for_success_and_failure(self):
        actions = []

        def query_status(name):
            actions.append(("query", name))
            if name == "broken":
                raise RuntimeError("DGII temporalmente no disponible")
            return {"status": "En proceso"}

        result = process_pending_status_checks(
            ["pending", "broken"],
            query_status=query_status,
            commit=lambda: actions.append(("commit",)),
            rollback=lambda: actions.append(("rollback",)),
            log_error=lambda name, error: actions.append(("error", name, str(error))),
            on_success=lambda name, response: actions.append(("scheduled", name, response["status"])),
            on_failure=lambda name, error: actions.append(("scheduled", name, str(error))),
        )

        self.assertEqual(result, {"checked": 1, "failed": 1})
        self.assertEqual(
            actions,
            [
                ("query", "pending"),
                ("scheduled", "pending", "En proceso"),
                ("commit",),
                ("query", "broken"),
                ("rollback",),
                ("scheduled", "broken", "DGII temporalmente no disponible"),
                ("commit",),
                ("error", "broken", "DGII temporalmente no disponible"),
            ],
        )


if __name__ == "__main__":
    unittest.main()