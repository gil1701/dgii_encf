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

    def test_accepts_https_dgii_directory_base_path_prefix(self):
        with patch(
            "dgii_encf.dgii_encf.doctype.ecf_received_document.approval_endpoint.socket.getaddrinfo",
            return_value=[(None, None, None, None, ("8.8.8.8", 443))],
        ):
            endpoint = get_supplier_approval_endpoint(
                "https://ecf.dgii.gov.do/testecf/emisorreceptor",
                "TesteCF",
            )

        self.assertEqual(
            endpoint,
            f"https://ecf.dgii.gov.do/testecf/emisorreceptor{APPROVAL_ENDPOINT_PATH}",
        )

    def test_accepts_https_dgii_directory_full_approval_path(self):
        full_url = f"https://ecf.dgii.gov.do/testecf/emisorreceptor{APPROVAL_ENDPOINT_PATH}"
        with patch(
            "dgii_encf.dgii_encf.doctype.ecf_received_document.approval_endpoint.socket.getaddrinfo",
            return_value=[(None, None, None, None, ("8.8.8.8", 443))],
        ):
            endpoint = get_supplier_approval_endpoint(full_url, "TesteCF")

        self.assertEqual(endpoint, full_url)

    def test_rejects_invalid_fe_subpath_and_path_traversal(self):
        with self.assertRaisesRegex(ValueError, "ruta estándar"):
            get_supplier_approval_endpoint(
                "https://ecf.dgii.gov.do/testecf/emisorreceptor/fe/recepcion/api/ecf",
                "TesteCF",
            )
        with self.assertRaisesRegex(ValueError, "no es válida"):
            get_supplier_approval_endpoint(
                "https://ecf.dgii.gov.do/testecf/../admin",
                "TesteCF",
            )
        with self.assertRaisesRegex(ValueError, "ruta estándar"):
            get_supplier_approval_endpoint(
                "http://ecf-provider-mock:8091/testecf/emisorreceptor",
                "TesteCF",
            )


if __name__ == "__main__":
    unittest.main()