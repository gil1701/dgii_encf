import unittest

from lxml import etree

from dgii_encf.dgii_encf.doctype.ecf_document.schema_validation import validate_ecf_xml
from dgii_encf.dgii_encf.doctype.ecf_document.signing import sign_xml
from dgii_encf.dgii_encf.test_ecf_simulator import (
    TEST_ECF_SEQUENCE_EXPIRY_DATE,
    TEST_ECF_SEQUENCE_MAX,
    TEST_ISSUER_RNC,
    build_random_ecf31,
    find_received_ecf_document,
    poll_dgii_acceptance,
)
from tests.test_ecf_generation import make_test_certificate


class FakeDGIIClient:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.queries = []

    def query_status(self, track_id):
        self.queries.append(track_id)
        return next(self.responses)


class FakeReceivedDocumentDB:
    def __init__(self, records):
        self.records = iter(records)
        self.lookups = []

    def get_value(self, doctype, name, fields, as_dict=False):
        self.lookups.append((doctype, name, fields, as_dict))
        return next(self.records)


class ECFSandboxSimulatorTests(unittest.TestCase):
    def setUp(self):
        self.issuer = {
            "tax_id": TEST_ISSUER_RNC,
            "company_name": "Emisor de Prueba",
            "address": "Avenida de Prueba 1",
        }
        self.buyer = {"tax_id": "131313131", "company_name": "Receptor de Prueba"}

    def test_generates_random_type_31_xml_that_validates_against_dgii_schema(self):
        xml, invoice = build_random_ecf31(self.issuer, self.buyer)
        p12, password = make_test_certificate()
        signed_xml = sign_xml(xml, p12, password)
        metadata = validate_ecf_xml(
            signed_xml,
            "31",
            invoice["encf"],
            expected_rnc_emisor=TEST_ISSUER_RNC,
            expected_rnc_comprador=self.buyer["tax_id"],
            expected_total=invoice["grand_total"],
        )

        self.assertEqual(metadata["encf"], invoice["encf"])
        self.assertRegex(invoice["encf"], r"^E31\d{10}$")
        sequence = int(invoice["encf"][3:])
        self.assertGreaterEqual(sequence, 1)
        self.assertLessEqual(sequence, TEST_ECF_SEQUENCE_MAX)
        self.assertEqual(invoice["sequence_expiry_date"], TEST_ECF_SEQUENCE_EXPIRY_DATE)
        self.assertEqual(
            etree.fromstring(xml).findtext("./Encabezado/IdDoc/FechaVencimientoSecuencia"),
            "31-12-2028",
        )
        self.assertGreater(float(invoice["grand_total"]), 0)
        self.assertGreaterEqual(len(invoice["items"]), 1)
        self.assertLessEqual(len(invoice["items"]), 3)
        self.assertEqual(etree.fromstring(xml).findtext("./Encabezado/Emisor/RNCEmisor"), TEST_ISSUER_RNC)

    def test_rejects_wrong_test_emitter_and_invalid_buyer_rnc(self):
        wrong_issuer = dict(self.issuer, tax_id="101010101")
        wrong_buyer = dict(self.buyer, tax_id="123")

        with self.assertRaisesRegex(ValueError, "RNC emisor de prueba"):
            build_random_ecf31(wrong_issuer, self.buyer)
        with self.assertRaisesRegex(ValueError, "empresa receptora"):
            build_random_ecf31(self.issuer, wrong_buyer)

    def test_allows_same_test_rnc_for_simulated_supplier_and_receiver(self):
        same_rnc_buyer = {
            "tax_id": TEST_ISSUER_RNC,
            "company_name": "Receptor de Prueba",
        }
        xml, invoice = build_random_ecf31(self.issuer, same_rnc_buyer)
        p12, password = make_test_certificate()
        signed_xml = sign_xml(xml, p12, password)

        metadata = validate_ecf_xml(
            signed_xml,
            "31",
            invoice["encf"],
            expected_rnc_emisor=TEST_ISSUER_RNC,
            expected_rnc_comprador=TEST_ISSUER_RNC,
            expected_total=invoice["grand_total"],
        )
        root = etree.fromstring(signed_xml)

        self.assertEqual(metadata["encf"], invoice["encf"])
        self.assertEqual(root.findtext("./Encabezado/Emisor/RNCEmisor"), TEST_ISSUER_RNC)
        self.assertEqual(root.findtext("./Encabezado/Comprador/RNCComprador"), TEST_ISSUER_RNC)

    def test_only_accepted_dgii_status_allows_the_simulator_to_continue(self):
        client = FakeDGIIClient([{"estado": "En proceso"}, {"estado": "Aceptado"}])
        sleeps = []

        status, response = poll_dgii_acceptance(client, "track-1", sleeps.append)

        self.assertEqual(status, "Aceptado")
        self.assertEqual(response["estado"], "Aceptado")
        self.assertEqual(client.queries, ["track-1", "track-1"])
        self.assertEqual(sleeps, [3])

    def test_rejected_invoice_is_terminal_and_is_not_repolled(self):
        client = FakeDGIIClient([{"estado": "Rechazado"}])

        status, response = poll_dgii_acceptance(client, "track-2", lambda _: self.fail("No debe esperar"))

        self.assertEqual(status, "Rechazado")
        self.assertEqual(response["estado"], "Rechazado")
        self.assertEqual(client.queries, ["track-2"])

    def test_received_document_lookup_uses_deterministic_source_key_and_retries(self):
        db = FakeReceivedDocumentDB(
            [
                None,
                {
                    "document_kind": "e-CF recibido",
                    "encf": "E310000013591",
                    "rnc_emisor": TEST_ISSUER_RNC,
                    "rnc_comprador": TEST_ISSUER_RNC,
                },
            ]
        )
        sleeps = []

        document_name = find_received_ecf_document(
            db,
            TEST_ISSUER_RNC,
            "E310000013591",
            TEST_ISSUER_RNC,
            sleeps.append,
        )

        self.assertEqual(document_name, "ECF-00112226261-E310000013591")
        self.assertEqual(db.lookups[0][1], "ECF-00112226261-E310000013591")
        self.assertEqual(sleeps, [0.2])

    def test_received_document_lookup_rejects_mismatched_buyer_rnc(self):
        db = FakeReceivedDocumentDB(
            [
                {
                    "document_kind": "e-CF recibido",
                    "encf": "E310000013591",
                    "rnc_emisor": TEST_ISSUER_RNC,
                    "rnc_comprador": "101010101",
                }
            ]
        )

        with self.assertRaisesRegex(ValueError, "no corresponde al e-CF recibido esperado"):
            find_received_ecf_document(
                db,
                TEST_ISSUER_RNC,
                "E310000013591",
                TEST_ISSUER_RNC,
                lambda _: None,
            )


if __name__ == "__main__":
    unittest.main()