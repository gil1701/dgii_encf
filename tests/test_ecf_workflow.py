import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import Mock, patch

from dgii_encf.dgii_encf.doctype.ecf_document.validation_workflow import (
    poll_dgii_status_until_terminal,
    process_pending_status_checks,
    run_validate_sign_send,
)
from dgii_encf.dgii_encf.doctype.ecf_document import ecf_document as ecf_document_controller


class ECFValidationWorkflowTests(unittest.TestCase):
    def test_submission_claim_rechecks_source_status_under_lock(self):
        statements = []
        set_value = Mock()
        db = SimpleNamespace(
            sql=Mock(side_effect=lambda query, *args, **kwargs: (
                statements.append(query)
                or ([SimpleNamespace(name="SINV-1", docstatus=0)] if "tabSales Invoice" in query else [])
            )),
            get_value=Mock(return_value=SimpleNamespace(dgii_status="No enviado", anecf_status="No solicitada")),
            set_value=set_value,
            rollback=Mock(),
            commit=Mock(),
        )

        def throw(message, error_type=None):
            raise (error_type or ValueError)(message)

        fake_frappe = SimpleNamespace(db=db, throw=throw, ValidationError=ValueError)
        document = SimpleNamespace(
            name="ECF-1",
            company="Company A",
            sales_invoice="SINV-1",
            purchase_invoice=None,
            minor_expense=None,
            ecf_type="31",
            dgii_status="No enviado",
            track_id=None,
            anecf_status="No solicitada",
        )

        with patch.object(ecf_document_controller, "frappe", fake_frappe), patch.object(
            ecf_document_controller, "lock_electronic_invoicing_enabled", return_value=True
        ), patch.object(ecf_document_controller, "_", lambda message: message):
            with self.assertRaisesRegex(ValueError, "fuente debe estar enviado"):
                ecf_document_controller._claim_ecf_submission(document)

        self.assertIn("tabSales Invoice", statements[0])
        self.assertIn("FOR UPDATE", statements[0])
        self.assertEqual(len(statements), 1)
        db.rollback.assert_called_once_with()
        set_value.assert_not_called()
        db.commit.assert_not_called()

    def test_submission_claim_locks_source_before_ecf_and_marks_in_flight(self):
        statements = []
        db = SimpleNamespace(
            sql=Mock(side_effect=lambda query, *args, **kwargs: (
                statements.append(query)
                or ([SimpleNamespace(name="SINV-1", docstatus=1)] if "tabSales Invoice" in query else [])
            )),
            get_value=Mock(return_value=SimpleNamespace(dgii_status="No enviado", anecf_status="No solicitada")),
            set_value=Mock(),
            rollback=Mock(),
            commit=Mock(),
        )

        def throw(message, error_type=None):
            raise (error_type or ValueError)(message)

        fake_frappe = SimpleNamespace(db=db, throw=throw, ValidationError=ValueError)
        document = SimpleNamespace(
            name="ECF-1",
            company="Company A",
            sales_invoice="SINV-1",
            purchase_invoice=None,
            minor_expense=None,
            ecf_type="31",
            dgii_status="No enviado",
            track_id=None,
            anecf_status="No solicitada",
        )

        with patch.object(ecf_document_controller, "frappe", fake_frappe), patch.object(
            ecf_document_controller, "lock_electronic_invoicing_enabled", return_value=True
        ), patch.object(ecf_document_controller, "_", lambda message: message):
            ecf_document_controller._claim_ecf_submission(document)

        self.assertIn("tabSales Invoice", statements[0])
        self.assertIn("FOR UPDATE", statements[0])
        self.assertIn("tabECF Document", statements[1])
        self.assertIn("FOR UPDATE", statements[1])
        db.set_value.assert_called_once_with(
            "ECF Document", "ECF-1", "dgii_status", "Envío en curso", update_modified=False
        )
        db.commit.assert_called_once_with()
        self.assertEqual(document.dgii_status, "Envío en curso")

    def test_deferred_xml_requires_matching_document_flag_and_current_authorization(self):
        document = SimpleNamespace(deferred_submission=1, ecf_type="31")
        settings = SimpleNamespace(
            environment="eCF",
            dgii_deferred_submission_authorized=0,
        )
        xml = b"<ECF><Encabezado><IdDoc><IndicadorEnvioDiferido>1</IndicadorEnvioDiferido></IdDoc></Encabezado></ECF>"

        def throw(message, error_type=None):
            raise (error_type or ValueError)(message)

        fake_frappe = SimpleNamespace(ValidationError=ValueError, throw=throw)
        with patch.object(ecf_document_controller, "frappe", fake_frappe), patch.object(
            ecf_document_controller, "_", lambda message: message
        ):
            with self.assertRaisesRegex(ValueError, "autorización previa"):
                ecf_document_controller._assert_deferred_submission_configuration(document, settings, xml)

    def test_deferred_xml_indicator_must_match_document_state(self):
        document = SimpleNamespace(deferred_submission=0, ecf_type="31")
        settings = SimpleNamespace(environment="eCF", dgii_deferred_submission_authorized=1)
        xml = b"<ECF><Encabezado><IdDoc><IndicadorEnvioDiferido>1</IndicadorEnvioDiferido></IdDoc></Encabezado></ECF>"

        def throw(message, error_type=None):
            raise (error_type or ValueError)(message)

        fake_frappe = SimpleNamespace(ValidationError=ValueError, throw=throw)
        with patch.object(ecf_document_controller, "frappe", fake_frappe), patch.object(
            ecf_document_controller, "_", lambda message: message
        ):
            with self.assertRaisesRegex(ValueError, "no coincide con su XML firmado"):
                ecf_document_controller._assert_deferred_submission_configuration(document, settings, xml)

    def test_deferred_configuration_parses_unicode_xml_with_encoding_declaration(self):
        document = SimpleNamespace(deferred_submission=0, ecf_type="32")
        settings = SimpleNamespace(environment="TesteCF", dgii_deferred_submission_authorized=0)
        xml = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            "<ECF><Encabezado><IdDoc><IndicadorEnvioDiferido>0</IndicadorEnvioDiferido>"
            "</IdDoc></Encabezado></ECF>"
        )

        ecf_document_controller._assert_deferred_submission_configuration(document, settings, xml)

    def test_deadline_scheduler_marks_only_past_due_unsent_deferred_documents(self):
        now = datetime(2026, 12, 9, 7, 18, 1)
        get_all = Mock(return_value=[SimpleNamespace(name="ECF-1")])
        set_value = Mock()
        fake_frappe = SimpleNamespace(get_all=get_all, db=SimpleNamespace(set_value=set_value))

        with patch.object(ecf_document_controller, "frappe", fake_frappe), patch.object(
            ecf_document_controller, "now_datetime", return_value=now
        ):
            self.assertEqual(ecf_document_controller.update_deferred_submission_deadlines(), 1)

        self.assertEqual(
            get_all.call_args.kwargs["filters"],
            {
                "deferred_submission": 1,
                "deferred_submission_deadline_status": "Dentro del plazo",
                "deferred_submission_deadline_at": ["<", now],
                "dgii_status": ["in", ["No enviado", "Fallo de red"]],
            },
        )
        set_value.assert_called_once_with(
            "ECF Document",
            "ECF-1",
            "deferred_submission_deadline_status",
            "Plazo excedido",
            update_modified=False,
        )

    def test_submission_attempt_updates_an_expired_deferred_window(self):
        set_value = Mock()
        fake_frappe = SimpleNamespace(db=SimpleNamespace(set_value=set_value))
        now = datetime(2026, 12, 9, 7, 18, 1)
        deadline = datetime(2026, 12, 9, 7, 18)
        document = SimpleNamespace(
            name="ECF-1",
            deferred_submission=1,
            deferred_submission_deadline_at=deadline,
            deferred_submission_deadline_status="Dentro del plazo",
        )

        with patch.object(ecf_document_controller, "frappe", fake_frappe), patch.object(
            ecf_document_controller, "now_datetime", return_value=now
        ), patch.object(ecf_document_controller, "get_datetime", return_value=deadline):
            ecf_document_controller._update_deferred_submission_deadline_status(document)

        set_value.assert_called_once_with(
            "ECF Document",
            "ECF-1",
            "deferred_submission_deadline_status",
            "Plazo excedido",
            update_modified=False,
        )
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

    def test_purchase_invoice_submission_worker_sends_and_checks_status(self):
        document = SimpleNamespace(
            name="ECF-PINV-1",
            company="Company A",
            purchase_invoice="PINV-1",
            ecf_type="41",
            encf="E410000000001",
            anecf_status="No solicitada",
            dgii_status="No enviado",
        )
        source = SimpleNamespace(
            docstatus=1,
            dgii_generate_ecf_type="41",
            dgii_generated_encf="E410000000001",
        )
        fake_frappe = SimpleNamespace(
            session=SimpleNamespace(user="worker"),
            set_user=Mock(),
            get_doc=Mock(side_effect=[document, source]),
            ValidationError=ValueError,
            throw=lambda message, error_type=None: (_ for _ in ()).throw(
                (error_type or ValueError)(message)
            ),
        )
        sent_result = {"status": "Enviado", "track_id": "TRACK-1"}
        accepted_result = {"status": "Aceptado", "track_id": "TRACK-1"}

        def poll_status(result, query_status, wait):
            self.assertEqual(result, sent_result)
            return query_status()

        with (
            patch.object(ecf_document_controller, "frappe", fake_frappe),
            patch.object(ecf_document_controller, "is_electronic_invoicing_enabled", return_value=True),
            patch.object(ecf_document_controller, "is_submission_allowed", return_value=True),
            patch.object(ecf_document_controller, "validate_sign_and_send_ecf", return_value=sent_result) as send,
            patch.object(
                ecf_document_controller, "poll_dgii_status_until_terminal", side_effect=poll_status
            ) as poll,
            patch.object(ecf_document_controller, "query_dgii_status", return_value=accepted_result) as query,
        ):
            actual = ecf_document_controller.process_purchase_invoice_ecf_submission("ECF-PINV-1")

        self.assertEqual(actual, accepted_result)
        send.assert_called_once_with("ECF-PINV-1")
        poll.assert_called_once()
        query.assert_called_once_with("ECF-PINV-1")
        fake_frappe.set_user.assert_any_call("Administrator")
        fake_frappe.set_user.assert_any_call("worker")

    def test_purchase_invoice_submission_worker_rejects_source_mismatch(self):
        document = SimpleNamespace(
            name="ECF-PINV-2",
            company="Company A",
            purchase_invoice="PINV-2",
            ecf_type="41",
            encf="E410000000002",
            anecf_status="No solicitada",
            dgii_status="No enviado",
        )
        source = SimpleNamespace(
            docstatus=1,
            dgii_generate_ecf_type="47",
            dgii_generated_encf="E470000000002",
        )
        fake_frappe = SimpleNamespace(
            session=SimpleNamespace(user="worker"),
            set_user=Mock(),
            get_doc=Mock(side_effect=[document, source]),
            ValidationError=ValueError,
            throw=lambda message, error_type=None: (_ for _ in ()).throw(
                (error_type or ValueError)(message)
            ),
        )

        with (
            patch.object(ecf_document_controller, "frappe", fake_frappe),
            patch.object(ecf_document_controller, "_", lambda message: message),
            patch.object(ecf_document_controller, "is_electronic_invoicing_enabled", return_value=True),
            patch.object(ecf_document_controller, "is_submission_allowed", return_value=True),
            patch.object(ecf_document_controller, "validate_sign_and_send_ecf") as send,
        ):
            with self.assertRaisesRegex(ValueError, "no coinciden"):
                ecf_document_controller.process_purchase_invoice_ecf_submission("ECF-PINV-2")

        send.assert_not_called()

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


class ECFDocumentImmutabilityTests(unittest.TestCase):
    @staticmethod
    def _document(**values):
        class DocumentStub(SimpleNamespace):
            def get(self, fieldname):
                return getattr(self, fieldname, None)

        return DocumentStub(**values)

    @staticmethod
    def _fake_frappe():
        def throw(message, error_type=None):
            raise (error_type or ValueError)(message)

        return SimpleNamespace(ValidationError=ValueError, throw=throw)

    def _validate(self, current, previous):
        with patch.object(ecf_document_controller, "frappe", self._fake_frappe()), patch.object(
            ecf_document_controller, "_", lambda message: message
        ):
            ecf_document_controller.ECFDocument._validate_fiscal_payload_immutability(
                current, previous
            )

    def test_signed_document_rejects_changes_to_fiscal_identity_and_amount(self):
        previous = self._document(
            company="Company A",
            sales_invoice="SINV-0001",
            ecf_type="31",
            encf="E310000000001",
            grand_total="100.00",
            signed_xml="/private/files/signed.xml",
            dgii_status="No enviado",
        )
        current = self._document(
            company="Company B",
            sales_invoice="SINV-0001",
            ecf_type="31",
            encf="E310000000001",
            grand_total="100.00",
            signed_xml="/private/files/signed.xml",
            dgii_status="No enviado",
        )

        with self.assertRaisesRegex(ValueError, "inmutables"):
            self._validate(current, previous)

    def test_signed_xml_cannot_be_replaced(self):
        previous = self._document(
            encf="E310000000001",
            signed_xml="/private/files/signed.xml",
            dgii_status="No enviado",
        )
        current = self._document(
            encf="E310000000001",
            signed_xml="/private/files/other-signed.xml",
            dgii_status="No enviado",
        )

        with self.assertRaisesRegex(ValueError, "inmutables"):
            self._validate(current, previous)

    def test_transmitted_document_is_locked_even_if_signed_file_is_missing(self):
        previous = self._document(encf="E310000000001", dgii_status="Envío incierto")
        current = self._document(encf="E310000000002", dgii_status="Envío incierto")

        with self.assertRaisesRegex(ValueError, "inmutables"):
            self._validate(current, previous)

    def test_unsigned_document_without_generated_xml_can_still_be_corrected(self):
        previous = self._document(
            encf="E310000000001",
            grand_total="100.00",
            dgii_status="No enviado",
        )
        current = self._document(
            encf="E310000000001",
            grand_total="125.00",
            dgii_status="No enviado",
        )

        self._validate(current, previous)

    def test_generated_unsigned_document_locks_its_fiscal_payload(self):
        previous = self._document(
            encf="E310000000001",
            grand_total="100.00",
            generated_xml="/private/files/unsigned.xml",
            dgii_status="No enviado",
        )
        current = self._document(
            encf="E310000000001",
            grand_total="125.00",
            generated_xml="/private/files/unsigned.xml",
            dgii_status="No enviado",
        )

        with self.assertRaisesRegex(ValueError, "inmutables"):
            self._validate(current, previous)

    def test_workflow_status_and_polling_metadata_remain_mutable(self):
        previous = self._document(
            encf="E310000000001",
            grand_total="100.00",
            signed_xml="/private/files/signed.xml",
            dgii_status="En proceso",
            status_check_attempts=1,
            dgii_response_message="En proceso",
        )
        current = self._document(
            encf="E310000000001",
            grand_total="100.00",
            signed_xml="/private/files/signed.xml",
            dgii_status="Aceptado",
            status_check_attempts=2,
            dgii_response_message="Aceptado",
        )

        self._validate(current, previous)

    def test_anecf_attempt_locks_the_ecf_number_and_identity(self):
        previous = self._document(
            encf="E310000000001",
            anecf_signed_xml="/private/files/anecf.xml",
            anecf_status="Preparada",
            dgii_status="No enviado",
        )
        current = self._document(
            encf="E310000000002",
            anecf_signed_xml="/private/files/anecf.xml",
            anecf_status="Preparada",
            dgii_status="No enviado",
        )

        with self.assertRaisesRegex(ValueError, "inmutables"):
            self._validate(current, previous)


if __name__ == "__main__":
    unittest.main()