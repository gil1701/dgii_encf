import unittest
from datetime import datetime, timedelta, timezone
from threading import Thread

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import NameOID

from dgii_encf.dgii_encf.doctype.ecf_document.dgii_client import DGIIClient
from dgii_encf.dgii_encf.doctype.ecf_document.schema_validation import get_ecf_security_code
from dgii_encf.dgii_encf.doctype.ecf_document.signing import sign_xml
from dgii_encf.dgii_encf.doctype.ecf_document.xml_generation import build_ecf_xml, build_rfce_xml
from dgii_encf.dgii_encf.doctype.ecf_received_document.approval import build_acecf_xml
from dgii_encf.dgii_encf.api_mock import create_mock_server


def make_test_certificate():
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "DGII Mock Test")])
    certificate = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(private_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(datetime.now(timezone.utc) - timedelta(minutes=1))
        .not_valid_after(datetime.now(timezone.utc) + timedelta(days=30))
        .sign(private_key, hashes.SHA256())
    )
    password = b"mock-test-only"
    p12 = pkcs12.serialize_key_and_certificates(
        b"test", private_key, certificate, None, serialization.BestAvailableEncryption(password)
    )
    return p12, password


class DGIIMockTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = create_mock_server("127.0.0.1", 0, ecf_status="Aceptado")
        cls.thread = Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base_url = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)

    def test_authenticate_send_and_query_against_mock_dgii(self):
        p12, password = make_test_certificate()
        client = DGIIClient(
            {
                "seed_url": f"{self.base_url}/api/autenticacion/semilla",
                "validate_seed_url": f"{self.base_url}/api/autenticacion/validarsemilla",
                "receive_ecf_url": f"{self.base_url}/api/recepcion/ecf",
                "receive_rfce_url": f"{self.base_url}/api/recepcion/rfce",
                "status_url": f"{self.base_url}/api/consultas/estado",
                "ecf_status_url": f"{self.base_url}/api/consultas/estado",
                "commercial_approval_url": f"{self.base_url}/api/aprobacioncomercial",
            },
            p12,
            password,
        )
        invoice = {
            "ecf_type": "31",
            "encf": "E310000000001",
            "sequence_expiry_date": "2027-12-31",
            "posting_date": "2026-11-25",
            "due_date": "2026-12-25",
            "company": {
                "tax_id": "101010101",
                "company_name": "Empresa de Prueba",
                "address": "Avenida de Prueba 123",
            },
            "buyer": {"tax_id": "131313131", "name": "Cliente de Prueba"},
            "currency": "DOP",
            "grand_total": "236.00",
            "total_taxes_and_charges": "36.00",
            "taxes": [
                {
                    "account_head": "ITBIS - Prueba",
                    "description": "ITBIS",
                    "tax_amount": "36.00",
                    "included_in_print_rate": 0,
                }
            ],
            "outstanding_amount": "236.00",
            "items": [
                {
                    "item_name": "Servicio de prueba",
                    "qty": "2",
                    "rate": "100.00",
                    "net_amount": "200.00",
                    "discount_amount": "0.00",
                    "dgii_tax_indicator": "1",
                    "is_stock_item": 0,
                }
            ],
        }
        settings = {"income_type": "01", "default_payment_form": "4"}
        signed_ecf = sign_xml(build_ecf_xml(invoice, settings), p12, password)

        result = client.submit_xml(signed_ecf, "101010101E310000000001.xml")
        status = client.query_status(result["trackId"])
        received_status = client.query_ecf_status(
            "101010101",
            "E310000000001",
            "131313131",
            get_ecf_security_code(signed_ecf),
        )

        self.assertEqual(status["estado"], "Aceptado")
        self.assertEqual(received_status["estado"], "Aceptado")

        approval_xml = sign_xml(
            build_acecf_xml(
                {
                    "rnc_emisor": "101010101",
                    "rnc_comprador": "131313131",
                    "encf": "E310000000001",
                    "issue_date": "2026-11-25",
                    "total": "236.00",
                },
                True,
            ),
            p12,
            password,
        )
        approval_result = client.submit_commercial_approval(
            approval_xml,
            "131313131E310000000001.xml",
        )
        self.assertEqual(approval_result["codigo"], "1")
        self.assertEqual(len(self.server.commercial_approvals), 1)
        self.assertEqual(self.server.commercial_approvals[0]["status"], "1")

        invoice_32 = {**invoice, "ecf_type": "32", "encf": "E320000000001", "sequence_expiry_date": None}
        signed_32 = sign_xml(build_ecf_xml(invoice_32, settings), p12, password)
        signed_rfce = sign_xml(build_rfce_xml(signed_32), p12, password)
        rfce_result = client.submit_xml(
            signed_rfce,
            "101010101E320000000001.xml",
            rfce=True,
        )

        self.assertEqual(rfce_result["estado"], "Aceptado")
        self.assertNotIn("trackId", rfce_result)


if __name__ == "__main__":
    unittest.main()