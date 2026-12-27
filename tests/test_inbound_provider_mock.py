import unittest
from http.server import ThreadingHTTPServer
from threading import Lock, Thread
from unittest.mock import patch

import requests
from dgii_encf.dgii_encf.doctype.ecf_document.schema_validation import validate_arecf_schema, validate_ecf_xml
from dgii_encf.dgii_encf.doctype.ecf_document.signing import sign_xml, verify_xml_signature
from dgii_encf.dgii_encf.doctype.ecf_received_document.approval import build_acecf_xml
from dgii_encf.dgii_encf.inbound_services import (
    build_arecf_xml,
    build_seed_xml,
    certificate_fingerprint,
    parse_ecf_metadata,
)
from dgii_encf.dgii_encf.provider_mock import (
    DEFAULT_SUPPLIER_RNC,
    build_sample_supplier_ecf,
    create_test_provider_identity,
    ProviderMockHandler,
    ProviderMockError,
    _validate_local_receiver,
    run_provider_test,
)


class InboundProviderMockTests(unittest.TestCase):
    def test_isolated_provider_default_matches_requested_test_issuer(self):
        self.assertEqual(DEFAULT_SUPPLIER_RNC, "00112226261")

    def test_local_receiver_allows_explicit_test_site_hosts_only(self):
        for site_host in (
            "ecf.gutitravel.com.do",
            "ECF.GUTITRAVEL.COM.DO",
            "erp.oproser.com",
            "ERP.OPROSER.COM",
        ):
            with self.subTest(site_host=site_host):
                _validate_local_receiver("http://frontend:8080", site_host)

        with self.assertRaisesRegex(ProviderMockError, "host del sitio"):
            _validate_local_receiver("http://frontend:8080", "other.example.com")

    def test_local_receiver_still_rejects_nonlocal_receiver_urls(self):
        for receiver_url in (
            "https://frontend:8080",
            "http://example.com",
            "http://frontend:8080/fe/autenticacion/api/semilla",
        ):
            with self.subTest(receiver_url=receiver_url):
                with self.assertRaises(ProviderMockError):
                    _validate_local_receiver(receiver_url, "erp.oproser.com")

    def test_builds_signed_schema_valid_sample_for_inbound_reception(self):
        supplier_rnc = "101010101"
        buyer_rnc = "131313131"
        password = "test-password"
        p12, certificate = create_test_provider_identity(supplier_rnc, password)
        unsigned_ecf = build_sample_supplier_ecf(supplier_rnc, buyer_rnc, "E310000000001")

        signed_ecf = sign_xml(unsigned_ecf, p12, password)
        metadata = validate_ecf_xml(signed_ecf, "31", "E310000000001", expected_rnc_comprador=buyer_rnc)
        parsed_metadata = parse_ecf_metadata(signed_ecf)
        verified_certificate = verify_xml_signature(signed_ecf)

        self.assertEqual(parsed_metadata["rnc_emisor"], supplier_rnc)
        self.assertEqual(parsed_metadata["rnc_comprador"], buyer_rnc)
        self.assertEqual(metadata["encf"], "E310000000001")
        self.assertEqual(certificate_fingerprint(verified_certificate), certificate_fingerprint(certificate))

    def test_rejects_invalid_buyer_tax_id_before_building_fixture(self):
        with self.assertRaisesRegex(ValueError, "comprador"):
            build_sample_supplier_ecf("101010101", "123")

    def test_extracts_generated_provider_fixture_metadata(self):
        xml = build_sample_supplier_ecf("101010101", "131313131", "E310000000002")

        metadata = parse_ecf_metadata(xml)

        self.assertEqual(metadata["supplier_name"], "Proveedor local de prueba")
        self.assertEqual(metadata["encf"], "E310000000002")

    def test_authenticates_and_submits_through_local_receiver_without_returning_token(self):
        supplier_rnc = "101010101"
        buyer_rnc = "131313131"
        password = "test-password"
        p12, _ = create_test_provider_identity(supplier_rnc, password)
        receiver_p12, _ = create_test_provider_identity(buyer_rnc, password)
        seed = build_seed_xml("test-seed", "2026-11-27T23:00:00Z")
        supplier_ecf = build_sample_supplier_ecf(supplier_rnc, buyer_rnc, "E310000000003")
        supplier_metadata = parse_ecf_metadata(supplier_ecf)
        ack = sign_xml(build_arecf_xml(supplier_metadata, True), receiver_p12, password)

        class FakeResponse:
            ok = True
            status_code = 200

            def __init__(self, content=b"", payload=None):
                self.content = content
                self.payload = payload

            def json(self):
                return self.payload

        auth_response = FakeResponse(payload={"token": "temporary-test-token"})
        with (
            patch("dgii_encf.dgii_encf.provider_mock.requests.get", return_value=FakeResponse(seed)),
            patch(
                "dgii_encf.dgii_encf.provider_mock.requests.post",
                side_effect=[auth_response, FakeResponse(ack)],
            ) as post,
        ):
            result = run_provider_test(
                "http://frontend:8080", "dgii.local", supplier_rnc, buyer_rnc, p12, password
            )

        self.assertEqual(result["estado_arecf"], "0")
        self.assertNotIn("token", result)
        self.assertEqual(
            post.call_args_list[1].kwargs["headers"]["Authorization"],
            "Bearer temporary-test-token",
        )

    def test_supplier_mock_receives_signed_acecf_and_returns_signed_arecf(self):
        supplier_rnc = DEFAULT_SUPPLIER_RNC
        buyer_rnc = DEFAULT_SUPPLIER_RNC
        password = "test-password"
        p12, certificate = create_test_provider_identity(supplier_rnc, password)
        buyer_p12, _ = create_test_provider_identity(buyer_rnc, password)
        server = ThreadingHTTPServer(("127.0.0.1", 0), ProviderMockHandler)
        server.supplier_rnc = supplier_rnc
        server.p12 = p12
        server.password = password
        server.certificate = certificate
        server.commercial_approvals = {}
        server.approvals_lock = Lock()
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            approval_metadata = {
                "rnc_emisor": supplier_rnc,
                "rnc_comprador": buyer_rnc,
                "encf": "E310000000004",
                "issue_date": "2026-11-27",
                "total": "236.00",
            }
            approval_xml = sign_xml(
                build_acecf_xml(
                    approval_metadata,
                    True,
                ),
                buyer_p12,
                password,
            )
            approval_url = f"http://127.0.0.1:{server.server_address[1]}/fe/aprobacioncomercial/api/ecf"
            response = requests.post(
                approval_url,
                files={"xml": (f"{buyer_rnc}E310000000004.xml", approval_xml, "application/xml")},
                timeout=5,
            )

            self.assertEqual(response.status_code, 200)
            validate_arecf_schema(response.content)
            ack_certificate = verify_xml_signature(response.content)
            self.assertEqual(certificate_fingerprint(ack_certificate), certificate_fingerprint(certificate))

            received = requests.get(
                f"http://127.0.0.1:{server.server_address[1]}/approvals", timeout=5
            ).json()["aprobaciones"]
            self.assertEqual(len(received), 1)
            self.assertEqual(received[0]["encf"], "E310000000004")
            self.assertEqual(received[0]["decision"], "Aceptado")

            repeated = requests.post(
                approval_url,
                files={"xml": (f"{buyer_rnc}E310000000004.xml", approval_xml, "application/xml")},
                timeout=5,
            )
            self.assertEqual(repeated.status_code, 200)
            self.assertEqual(repeated.content, response.content)
            approval_log = requests.get(
                f"http://127.0.0.1:{server.server_address[1]}/approvals", timeout=5
            ).json()["aprobaciones"]
            self.assertEqual(len(approval_log), 1)

            conflicting_xml = sign_xml(
                build_acecf_xml(approval_metadata, False, "Mercancía no recibida"),
                buyer_p12,
                password,
            )
            conflicting = requests.post(
                approval_url,
                files={"xml": (f"{buyer_rnc}E310000000004.xml", conflicting_xml, "application/xml")},
                timeout=5,
            )
            self.assertEqual(conflicting.status_code, 409)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)


if __name__ == "__main__":
    unittest.main()