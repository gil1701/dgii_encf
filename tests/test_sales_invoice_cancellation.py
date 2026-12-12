import importlib
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import frappe
from frappe.model.document import Document

from dgii_encf import hooks
from dgii_encf.dgii_encf.doctype.ecf_document import sales_invoice_cancellation
from dgii_encf.dgii_encf.doctype.ecf_document.credit_note_utils import validate_credit_note_source


class Record(dict):
    __getattr__ = dict.__getitem__


class ValidationError(Exception):
    pass


class SalesInvoiceCancellationTests(unittest.TestCase):
    def _invoice(self):
        return Record(name="SINV-001", company="Company A", owner="accounts@example.com")

    def _frappe_stub(self, ecf_document, existing_todo=None):
        def get_value(doctype, filters, fields=None, **kwargs):
            if doctype == "ECF Document":
                return ecf_document
            if doctype == "ToDo":
                return existing_todo
            return None

        todo = SimpleNamespace(name="TODO-001", insert=Mock())

        def sql(query, *args, **kwargs):
            if "tabSales Invoice" in query:
                return [Record(name="SINV-001", docstatus=1, company="Company A")]
            if "tabECF Document" in query:
                return [ecf_document] if ecf_document else []
            return []

        database = SimpleNamespace(
            get_value=Mock(side_effect=get_value),
            exists=Mock(return_value=True),
            get_all=Mock(return_value=[]),
            sql=Mock(side_effect=sql),
        )

        def throw(message, exception):
            raise exception(message)

        fake_frappe = SimpleNamespace(
            db=database,
            get_doc=Mock(return_value=todo),
            logger=Mock(return_value=Mock()),
            throw=throw,
            ValidationError=ValidationError,
        )
        return fake_frappe, todo

    def _ecf_document(self, **values):
        document = {
            "name": "ECF-001",
            "company": "Company A",
            "encf": "E310000000001",
            "dgii_status": "Envío incierto",
            "track_id": "",
            "anecf_status": "No solicitada",
            "buyer_delivery_status": "No evaluado",
            "grand_total": "118.00",
            "currency": "DOP",
        }
        document.update(values)
        return Record(document)

    def test_accepted_ecf_cancellation_creates_native_todo_for_manual_review(self):
        fake_frappe, todo = self._frappe_stub(self._ecf_document(dgii_status="Aceptado"))

        with (
            patch.object(sales_invoice_cancellation, "frappe", fake_frappe),
            patch.object(sales_invoice_cancellation, "_", lambda message: message),
        ):
            result = sales_invoice_cancellation.create_ecf_cancellation_followup(self._invoice())

        self.assertEqual(result, "TODO-001")
        todo_document = fake_frappe.get_doc.call_args.args[0]
        self.assertEqual(todo_document["doctype"], "ToDo")
        self.assertEqual(todo_document["reference_type"], "Sales Invoice")
        self.assertEqual(todo_document["reference_name"], "SINV-001")
        self.assertEqual(todo_document["allocated_to"], "accounts@example.com")
        self.assertIn("revisión fiscal y contable manual", todo_document["description"])
        self.assertIn("factura original ya está cancelada", todo_document["description"])
        self.assertIn("No uses ANECF", todo_document["description"])
        self.assertNotIn("dgii_status", todo_document)
        todo.insert.assert_called_once_with(ignore_permissions=True)

    def test_unsent_ecf_cancellation_creates_todo_requiring_manual_confirmation(self):
        fake_frappe, _ = self._frappe_stub(
            self._ecf_document(dgii_status="No enviado", buyer_delivery_status="No evaluado")
        )

        with (
            patch.object(sales_invoice_cancellation, "frappe", fake_frappe),
            patch.object(sales_invoice_cancellation, "_", lambda message: message),
        ):
            sales_invoice_cancellation.create_ecf_cancellation_followup(self._invoice())

        description = fake_frappe.get_doc.call_args.args[0]["description"]
        self.assertIn("Confirma que el e-NCF nunca se transmitió", description)
        self.assertIn("acción explícita ANECF", description)

    def test_uncertain_ecf_cancellation_never_suggests_anecf_or_resend(self):
        fake_frappe, _ = self._frappe_stub(self._ecf_document(dgii_status="Envío incierto"))

        with (
            patch.object(sales_invoice_cancellation, "frappe", fake_frappe),
            patch.object(sales_invoice_cancellation, "_", lambda message: message),
        ):
            sales_invoice_cancellation.create_ecf_cancellation_followup(self._invoice())

        description = fake_frappe.get_doc.call_args.args[0]["description"]
        self.assertIn("Verifica primero el estado", description)
        self.assertIn("No envíes ANECF", description)

    def test_confirmed_anecf_does_not_create_followup(self):
        fake_frappe, _ = self._frappe_stub(
            self._ecf_document(anecf_status="Anulación confirmada")
        )

        with (
            patch.object(sales_invoice_cancellation, "frappe", fake_frappe),
            patch.object(sales_invoice_cancellation, "_", lambda message: message),
        ):
            result = sales_invoice_cancellation.create_ecf_cancellation_followup(self._invoice())

        self.assertIsNone(result)
        fake_frappe.get_doc.assert_not_called()

    def test_existing_followup_is_not_duplicated(self):
        fake_frappe, _ = self._frappe_stub(
            self._ecf_document(dgii_status="Aceptado"), existing_todo="TODO-EXISTING"
        )

        with (
            patch.object(sales_invoice_cancellation, "frappe", fake_frappe),
            patch.object(sales_invoice_cancellation, "_", lambda message: message),
        ):
            result = sales_invoice_cancellation.create_ecf_cancellation_followup(self._invoice())

        self.assertEqual(result, "TODO-EXISTING")
        fake_frappe.get_doc.assert_not_called()

    def test_todo_failure_does_not_block_local_cancellation(self):
        fake_frappe, todo = self._frappe_stub(self._ecf_document(dgii_status="Aceptado"))
        fake_frappe.get_doc.side_effect = RuntimeError("ToDo unavailable")
        logger = Mock()
        fake_frappe.logger.return_value = logger

        with (
            patch.object(sales_invoice_cancellation, "frappe", fake_frappe),
            patch.object(sales_invoice_cancellation, "_", lambda message: message),
        ):
            result = sales_invoice_cancellation.create_ecf_cancellation_followup(self._invoice())

        self.assertIsNone(result)
        logger.exception.assert_called_once()
        todo.insert.assert_not_called()

    def test_before_cancel_hook_is_registered_without_removing_existing_hook(self):
        sales_hooks = hooks.doc_events["Sales Invoice"]
        self.assertEqual(
            sales_hooks["before_cancel"],
            "dgii_encf.dgii_encf.doctype.ecf_document.sales_invoice_cancellation.prevent_unsafe_ecf_cancellation",
        )
        self.assertTrue(sales_hooks["on_cancel"].endswith(".create_ecf_cancellation_followup"))

    def test_cancelled_original_is_not_eligible_for_credit_note(self):
        with self.assertRaisesRegex(ValueError, "factura original debe estar enviada"):
            validate_credit_note_source(Record(docstatus=2), None)

    def test_accepted_or_conditionally_accepted_invoice_is_blocked_before_cancel(self):
        for status in ("Aceptado", "Aceptado condicional"):
            with self.subTest(status=status):
                fake, _ = self._frappe_stub(self._ecf_document(dgii_status=status))
                with patch.object(sales_invoice_cancellation, "frappe", fake), patch.object(
                    sales_invoice_cancellation, "_", lambda message: message
                ):
                    with self.assertRaisesRegex(ValidationError, "nota de crédito e-CF 34"):
                        sales_invoice_cancellation.prevent_unsafe_ecf_cancellation(self._invoice())
                fake.get_doc.assert_not_called()

    def test_uncertain_or_in_flight_status_requires_manual_verification(self):
        for status in ("Envío incierto", "Envío en curso", "Enviado", "En proceso", "No encontrado"):
            with self.subTest(status=status):
                fake, _ = self._frappe_stub(self._ecf_document(dgii_status=status))
                with patch.object(sales_invoice_cancellation, "frappe", fake), patch.object(
                    sales_invoice_cancellation, "_", lambda message: message
                ):
                    with self.assertRaisesRegex(ValidationError, "verifica"):
                        sales_invoice_cancellation.prevent_unsafe_ecf_cancellation(self._invoice())

    def test_terminal_anecf_or_rejected_ecf_allows_cancel(self):
        for values in (
            {"dgii_status": "No enviado", "anecf_status": "Anulación confirmada"},
            {"dgii_status": "Rechazado"},
        ):
            with self.subTest(values=values):
                fake, _ = self._frappe_stub(self._ecf_document(**values))
                with patch.object(sales_invoice_cancellation, "frappe", fake), patch.object(
                    sales_invoice_cancellation, "_", lambda message: message
                ):
                    self.assertIsNone(sales_invoice_cancellation.prevent_unsafe_ecf_cancellation(self._invoice()))

    def test_accepted_note_for_total_cancellation_allows_guard_to_pass(self):
        fake, _ = self._frappe_stub(self._ecf_document(dgii_status="Aceptado"))
        fake.db.get_all.return_value = [
            Record(sales_invoice="NOTE-001", anecf_status="No solicitada", grand_total="118.00", currency="DOP")
        ]
        with patch.object(sales_invoice_cancellation, "frappe", fake), patch.object(
            sales_invoice_cancellation, "_", lambda message: message
        ):
            self.assertIsNone(sales_invoice_cancellation.prevent_unsafe_ecf_cancellation(self._invoice()))
        filters = fake.db.get_all.call_args.kwargs["filters"]
        self.assertEqual(filters["modified_ecf_document"], "ECF-001")
        self.assertEqual(filters["company"], "Company A")
        self.assertEqual(filters["ecf_type"], "34")
        self.assertIn("Aceptado", filters["dgii_status"][1])
        self.assertEqual(filters["modification_code"], "1 - Anula el NCF modificado (anulación total)")
        self.assertEqual(fake.db.exists.call_args.args[1]["return_against"], "SINV-001")
        self.assertEqual(fake.db.exists.call_args.args[1]["docstatus"], 1)

    def test_note_with_unverified_or_cancelled_source_is_not_terminal(self):
        for note_status, source_exists in (("Resultado incierto", True), ("No solicitada", False)):
            fake, _ = self._frappe_stub(self._ecf_document(dgii_status="Aceptado"))
            fake.db.get_all.return_value = [
                Record(sales_invoice="NOTE-001", anecf_status=note_status, grand_total="118.00", currency="DOP")
            ]
            fake.db.exists.return_value = source_exists
            with self.subTest(note_status=note_status, source_exists=source_exists), patch.object(
                sales_invoice_cancellation, "frappe", fake
            ), patch.object(sales_invoice_cancellation, "_", lambda message: message):
                with self.assertRaises(ValidationError):
                    sales_invoice_cancellation.prevent_unsafe_ecf_cancellation(self._invoice())

    def test_cancellation_locks_invoice_before_ecf_and_rejects_submission_in_progress(self):
        fake, _ = self._frappe_stub(self._ecf_document(dgii_status="Envío en curso"))

        with patch.object(sales_invoice_cancellation, "frappe", fake), patch.object(
            sales_invoice_cancellation, "_", lambda message: message
        ):
            with self.assertRaisesRegex(ValidationError, "estado fiscal o de entrega es incierto"):
                sales_invoice_cancellation.prevent_unsafe_ecf_cancellation(self._invoice())

        statements = [call.args[0] for call in fake.db.sql.call_args_list]
        self.assertIn("tabSales Invoice", statements[0])
        self.assertIn("FOR UPDATE", statements[0])
        self.assertIn("tabECF Document", statements[1])
        self.assertIn("FOR UPDATE", statements[1])

    def test_unsent_ecf_and_invoice_without_ecf_keep_local_cancellation_path(self):
        for delivery in ("No evaluado", "Pendiente"):
            fake, _ = self._frappe_stub(
                self._ecf_document(dgii_status="No enviado", buyer_delivery_status=delivery)
            )
            with self.subTest(delivery=delivery), patch.object(sales_invoice_cancellation, "frappe", fake):
                self.assertIsNone(sales_invoice_cancellation.prevent_unsafe_ecf_cancellation(self._invoice()))
        fake, _ = self._frappe_stub(None)
        with patch.object(sales_invoice_cancellation, "frappe", fake):
            self.assertIsNone(sales_invoice_cancellation.prevent_unsafe_ecf_cancellation(self._invoice()))

    def test_only_complete_matching_note_amount_and_currency_are_terminal(self):
        for amount, currency in (("100.00", "DOP"), ("118.00", "USD"), ("NaN", "DOP")):
            fake, _ = self._frappe_stub(self._ecf_document(dgii_status="Aceptado"))
            fake.db.get_all.return_value = [
                Record(sales_invoice="NOTE-001", anecf_status="No solicitada", grand_total=amount, currency=currency)
            ]
            with self.subTest(amount=amount, currency=currency), patch.object(
                sales_invoice_cancellation, "frappe", fake
            ), patch.object(sales_invoice_cancellation, "_", lambda message: message):
                with self.assertRaises(ValidationError):
                    sales_invoice_cancellation.prevent_unsafe_ecf_cancellation(self._invoice())

    def test_contradictory_anecf_and_dgii_status_does_not_allow_cancellation(self):
        fake, _ = self._frappe_stub(
            self._ecf_document(dgii_status="Aceptado", anecf_status="Anulación confirmada")
        )
        with patch.object(sales_invoice_cancellation, "frappe", fake), patch.object(
            sales_invoice_cancellation, "_", lambda message: message
        ):
            with self.assertRaisesRegex(ValidationError, "contradictorio"):
                sales_invoice_cancellation.prevent_unsafe_ecf_cancellation(self._invoice())

    def test_multiple_ecfs_are_all_checked_before_cancellation(self):
        fake, _ = self._frappe_stub(None)
        ecf_documents = [
            self._ecf_document(dgii_status="Rechazado"),
            self._ecf_document(name="ECF-002", dgii_status="Aceptado"),
        ]
        fake.db.sql.side_effect = lambda query, *args, **kwargs: (
            [Record(name="SINV-001", docstatus=1, company="Company A")]
            if "tabSales Invoice" in query
            else ecf_documents
        )
        with patch.object(sales_invoice_cancellation, "frappe", fake), patch.object(
            sales_invoice_cancellation, "_", lambda message: message
        ):
            with self.assertRaisesRegex(ValidationError, "nota de crédito e-CF 34"):
                sales_invoice_cancellation.prevent_unsafe_ecf_cancellation(self._invoice())

    def test_tracking_or_delivery_evidence_overrides_unsent_status(self):
        for values in ({"track_id": "TRACK-001"}, {"buyer_delivery_status": "Entregado"}):
            fake, _ = self._frappe_stub(self._ecf_document(dgii_status="No enviado", **values))
            with self.subTest(values=values), patch.object(sales_invoice_cancellation, "frappe", fake), patch.object(
                sales_invoice_cancellation, "_", lambda message: message
            ):
                with self.assertRaisesRegex(ValidationError, "incierto"):
                    sales_invoice_cancellation.prevent_unsafe_ecf_cancellation(self._invoice())

    def test_database_failure_does_not_allow_cancellation(self):
        fake, _ = self._frappe_stub(None)
        fake.db.sql.side_effect = RuntimeError("database unavailable")
        with patch.object(sales_invoice_cancellation, "frappe", fake):
            with self.assertRaisesRegex(RuntimeError, "database unavailable"):
                sales_invoice_cancellation.prevent_unsafe_ecf_cancellation(self._invoice())

    def test_frappe_dispatches_registered_before_cancel_hook(self):
        fake, _ = self._frappe_stub(self._ecf_document(dgii_status="Aceptado"))
        invoice = SimpleNamespace(doctype="Sales Invoice", name="SINV-001", company="Company A", get=lambda _: None)
        event = hooks.doc_events["Sales Invoice"]["before_cancel"]
        module_name, function_name = event.rsplit(".", 1)
        with (
            patch.object(frappe, "get_doc_hooks", return_value={"Sales Invoice": {"before_cancel": [event]}}),
            patch.object(frappe, "get_attr", return_value=getattr(importlib.import_module(module_name), function_name)),
            patch.object(frappe, "db", SimpleNamespace(_disable_transaction_control=0)),
            patch.object(sales_invoice_cancellation, "frappe", fake),
            patch.object(sales_invoice_cancellation, "_", lambda message: message),
        ):
            with self.assertRaisesRegex(ValidationError, "nota de crédito e-CF 34"):
                Document.run_method(invoice, "before_cancel")


if __name__ == "__main__":
    unittest.main()