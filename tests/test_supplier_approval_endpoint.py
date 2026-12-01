import unittest
from unittest.mock import patch

from dgii_encf.dgii_encf.doctype.ecf_received_document.approval_endpoint import (
    APPROVAL_ENDPOINT_PATH,
    get_supplier_approval_endpoint,
)


class SupplierApprovalEndpointTests(unittest.TestCase):
    def test_allows_http_for_local_simulator_on_its_configured_port(self):
        endpoint = get_supplier_approval_endpoint(
            "http://ecf-provider-mock:8091",
            "Local/Personalizado",
        )

        self.assertEqual(endpoint, f"http://ecf-provider-mock:8091{APPROVAL_ENDPOINT_PATH}")

    def test_rejects_http_for_provider_services(self):
        with self.assertRaisesRegex(ValueError, "proveedores deben usar HTTPS"):
            get_supplier_approval_endpoint("http://supplier.example", "eCF")

    def test_rejects_http_to_other_local_ports(self):
        with self.assertRaisesRegex(ValueError, "Solo se permite HTTP"):
            get_supplier_approval_endpoint(
                "http://ecf-provider-mock:8092",
                "Local/Personalizado",
            )

    def test_accepts_https_for_public_provider_endpoint(self):
        with patch(
            "dgii_encf.dgii_encf.doctype.ecf_received_document.approval_endpoint.socket.getaddrinfo",
            return_value=[(None, None, None, None, ("8.8.8.8", 443))],
        ):
            endpoint = get_supplier_approval_endpoint("https://supplier.example", "eCF")

        self.assertEqual(endpoint, f"https://supplier.example{APPROVAL_ENDPOINT_PATH}")

    def test_allows_http_for_test_mock_without_receiver_port_dependency(self):
        endpoint = get_supplier_approval_endpoint("http://ecf-provider-mock:8091", "TesteCF")

        self.assertEqual(endpoint, f"http://ecf-provider-mock:8091{APPROVAL_ENDPOINT_PATH}")

    def test_rejects_http_for_non_mock_host_in_test_environment(self):
        with self.assertRaisesRegex(ValueError, "proveedores deben usar HTTPS"):
            get_supplier_approval_endpoint("http://supplier.example", "TesteCF")

    def test_rejects_http_to_test_mock_on_other_ports(self):
        with self.assertRaisesRegex(ValueError, "Solo se permite HTTP"):
            get_supplier_approval_endpoint("http://ecf-provider-mock:8092", "TesteCF")


if __name__ == "__main__":
    unittest.main()