import importlib.util
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock, patch


def load_recipient_delivery_module():
    app_root = Path(__file__).resolve().parents[1] / "dgii_encf"
    module_path = (
        app_root
        / "dgii_encf"
        / "doctype"
        / "ecf_document"
        / "recipient_delivery.py"
    )
    frappe = ModuleType("frappe")
    frappe._ = lambda message: message
    frappe.whitelist = lambda *args, **kwargs: lambda function: function
    frappe.db = SimpleNamespace(get_value=Mock())
    frappe.enqueue = Mock()
    frappe.session = SimpleNamespace(user="test@example.com")
    frappe.set_user = Mock()
    frappe.log_error = Mock()

    frappe_utils = ModuleType("frappe.utils")
    frappe_utils.now_datetime = Mock()
    frappe.utils = frappe_utils

    spec = importlib.util.spec_from_file_location("_recipient_delivery_under_test", module_path)
    module = importlib.util.module_from_spec(spec)
    with patch.dict("sys.modules", {"frappe": frappe, "frappe.utils": frappe_utils}):
        spec.loader.exec_module(module)
    module._test_frappe = frappe
    return module


recipient_delivery = load_recipient_delivery_module()


class RecipientDeliveryQueueTests(unittest.TestCase):
    def setUp(self):
        self.frappe = recipient_delivery._test_frappe
        self.frappe.db.get_value.reset_mock()
        self.frappe.enqueue.reset_mock()

    def test_accepted_ecf_with_initial_delivery_status_is_queued(self):
        self.frappe.db.get_value.return_value = SimpleNamespace(
            sales_invoice="SI-0001",
            dgii_status="Aceptado",
            buyer_delivery_status="No evaluado",
            contingency_replacement=0,
        )

        queued = recipient_delivery.enqueue_accepted_ecf_delivery("ECF-0001")

        self.assertTrue(queued)
        self.frappe.enqueue.assert_called_once_with(
            "dgii_encf.dgii_encf.doctype.ecf_document.recipient_delivery.process_accepted_ecf_delivery",
            queue="long",
            timeout=300,
            enqueue_after_commit=True,
            document_name="ECF-0001",
        )

    def test_does_not_queue_unaccepted_or_already_processed_documents(self):
        cases = (
            ("En proceso", "Pendiente"),
            ("Aceptado", "XML recibido"),
            ("Aceptado", "En curso"),
        )
        for dgii_status, delivery_status in cases:
            with self.subTest(dgii_status=dgii_status, delivery_status=delivery_status):
                self.frappe.db.get_value.return_value = SimpleNamespace(
                    sales_invoice="SI-0001",
                    dgii_status=dgii_status,
                    buyer_delivery_status=delivery_status,
                    contingency_replacement=0,
                )

                queued = recipient_delivery.enqueue_accepted_ecf_delivery("ECF-0001")

                self.assertFalse(queued)
                self.frappe.enqueue.assert_not_called()

    def test_contingency_replacement_is_never_queued_to_the_buyer(self):
        self.frappe.db.get_value.return_value = SimpleNamespace(
            sales_invoice="SI-0001",
            dgii_status="Aceptado",
            buyer_delivery_status="No evaluado",
            contingency_replacement=1,
        )

        queued = recipient_delivery.enqueue_accepted_ecf_delivery("ECF-0001")

        self.assertFalse(queued)
        self.frappe.enqueue.assert_not_called()


if __name__ == "__main__":
    unittest.main()