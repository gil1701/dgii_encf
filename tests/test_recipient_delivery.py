import importlib.util
import unittest
from datetime import datetime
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
    frappe_utils.now_datetime = Mock(return_value=datetime(2026, 12, 22, 12, 0))
    frappe.utils = frappe_utils

    spec = importlib.util.spec_from_file_location("_recipient_delivery_under_test", module_path)
    module = importlib.util.module_from_spec(spec)
    with patch.dict("sys.modules", {"frappe": frappe, "frappe.utils": frappe_utils}):
        spec.loader.exec_module(module)
    module._test_frappe = frappe
    return module


recipient_delivery = load_recipient_delivery_module()


class MemoryCache:
    def __init__(self):
        self.values = {}
        self.expiries = {}

    def get_value(self, key):
        return self.values.get(key)

    def set_value(self, key, value, expires_in_sec=None):
        self.values[key] = value
        self.expiries[key] = expires_in_sec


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

    def test_directory_lookup_cache_reuses_environment_and_endpoint_scoped_results(self):
        cache = MemoryCache()
        client = SimpleNamespace(
            query_recipient_directory=Mock(return_value={
                "rnc": "123456789",
                "legal_name": "Comprador de prueba",
                "reception_url": "https://receiver.example",
                "commercial_approval_url": "",
                "authentication_url": "",
            })
        )
        lookup = recipient_delivery._get_or_query_recipient_directory_entry

        first = lookup(
            client,
            "TesteCF",
            "https://directory.example/lookup",
            "123-456-789",
            cache=cache,
        )
        first_entry, first_checked_at = first
        second = lookup(
            client,
            "TesteCF",
            "https://directory.example/lookup",
            "123-456-789",
            cache=cache,
        )
        second_entry, second_checked_at = second
        lookup(
            client,
            "eCF",
            "https://directory.example/lookup",
            "123-456-789",
            cache=cache,
        )

        self.assertEqual(first_entry, second_entry)
        self.assertEqual(first_checked_at, second_checked_at)
        self.assertEqual(client.query_recipient_directory.call_count, 2)
        self.assertEqual(
            set(cache.expiries.values()),
            {recipient_delivery.RECIPIENT_DIRECTORY_CACHE_TTL_SECONDS},
        )

    def test_directory_not_found_is_short_cached_but_lookup_errors_are_not_cached(self):
        cache = MemoryCache()
        not_found = SimpleNamespace(query_recipient_directory=Mock(return_value=None))
        lookup = recipient_delivery._get_or_query_recipient_directory_entry

        self.assertIsNone(
            lookup(not_found, "TesteCF", "https://directory.example/lookup", "123456789", cache=cache)[0]
        )
        self.assertIsNone(
            lookup(not_found, "TesteCF", "https://directory.example/lookup", "123456789", cache=cache)[0]
        )
        self.assertEqual(not_found.query_recipient_directory.call_count, 1)
        self.assertEqual(
            set(cache.expiries.values()),
            {recipient_delivery.RECIPIENT_DIRECTORY_NEGATIVE_CACHE_TTL_SECONDS},
        )
        error_cache = MemoryCache()
        error_client = SimpleNamespace(query_recipient_directory=Mock(side_effect=ValueError("timeout")))
        with self.assertRaisesRegex(ValueError, "timeout"):
            lookup(
                error_client,
                "TesteCF",
                "https://directory.example/lookup",
                "123456789",
                cache=error_cache,
            )
        self.assertEqual(error_cache.values, {})

    def test_invalid_arecf_after_recipient_post_is_classified_as_uncertain(self):
        document = SimpleNamespace(
            name="ECF-0001",
            sales_invoice="SI-0001",
            dgii_status="Aceptado",
            contingency_replacement=0,
            buyer_rnc="123456789",
            company="COMPANY-1",
            dgii_environment="TesteCF",
            encf="E310000000001",
            signed_xml="private-signed-xml",
            buyer_delivery_status="Pendiente",
            db_set=Mock(),
        )
        settings = SimpleNamespace(environment="TesteCF")
        self.frappe.get_doc = Mock(side_effect=lambda doctype, name: document if doctype == "ECF Document" else settings)
        self.frappe.db.sql = Mock(return_value=[SimpleNamespace(buyer_delivery_status="Pendiente")])
        self.frappe.db.set_value = Mock()
        self.frappe.db.commit = Mock()
        self.frappe.db.rollback = Mock()
        client = SimpleNamespace(
            query_recipient_directory=Mock(
                return_value={
                    "rnc": "123456789",
                    "legal_name": "Comprador de prueba",
                    "reception_url": "https://recipient.example.do",
                    "commercial_approval_url": "",
                    "authentication_url": "",
                }
            ),
        )

        def deliver_with_invalid_arecf(*args, **kwargs):
            kwargs["on_delivery_start"]()
            raise ValueError("El ARECF no cumple el XSD.")

        client.deliver_ecf_to_recipient = Mock(side_effect=deliver_with_invalid_arecf)
        ecf_document = SimpleNamespace(
            _certificate_material=Mock(return_value=(b"certificate", "password")),
            _dgii_client=Mock(return_value=client),
            _issuer_rnc=Mock(return_value="987654321"),
            _private_file_content=Mock(return_value=b"signed XML"),
            _save_private_xml=Mock(),
        )
        directory_entry = SimpleNamespace(
            name="TesteCF-123456789",
            rnc="123456789",
            reception_url="https://recipient.example.do",
            commercial_approval_url="",
            authentication_url="",
        )

        with patch.dict(
            "sys.modules",
            {"dgii_encf.dgii_encf.doctype.ecf_document.ecf_document": ecf_document},
        ), patch.object(recipient_delivery, "_save_directory_entry", return_value=directory_entry):
            result = recipient_delivery.process_accepted_ecf_delivery("ECF-0001")

        self.assertEqual(result["status"], "Envío incierto")
        document.db_set.assert_any_call("buyer_delivery_status", "Envío incierto", update_modified=False)


if __name__ == "__main__":
    unittest.main()