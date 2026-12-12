import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from dgii_encf.dgii_encf.doctype.ecf_document import sales_invoice_cancellation


class Record(dict):
    __getattr__ = dict.__getitem__


class SalesInvoiceCancellationTests(unittest.TestCase):
    def _invoice(self):
        return Record(name="SINV-001", owner="accounts@example.com")

    def _frappe_stub(self, ecf_document, existing_todo=None):
        def get_value(doctype, filters, fields=None, **kwargs):
            if doctype == "ECF Document":
                return ecf_document
            if doctype == "ToDo":
                return existing_todo
            return None

        todo = SimpleNamespace(name="TODO-001", insert=Mock())
        database = SimpleNamespace(
            get_value=Mock(side_effect=get_value),
            exists=Mock(return_value=True),
        )
        fake_frappe = SimpleNamespace(
            db=database,
            get_doc=Mock(return_value=todo),
            logger=Mock(return_value=Mock()),
        )
        return fake_frappe, todo

    def _ecf_document(self, **values):
        document = {
            "name": "ECF-001",
            "encf": "E310000000001",
            "dgii_status": "Envío incierto",
            "track_id": "",
            "anecf_status": "No solicitada",
            "buyer_delivery_status": "No evaluado",
        }
        document.update(values)
        return Record(document)

    def test_accepted_ecf_cancellation_creates_native_todo_for_credit_note(self):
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
        self.assertIn("nota de crédito e-CF 34", todo_document["description"])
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


if __name__ == "__main__":
    unittest.main()