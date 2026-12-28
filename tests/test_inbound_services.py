import base64
import json
import unittest
from datetime import datetime, timedelta, timezone

from lxml import etree

from dgii_encf.dgii_encf.doctype.ecf_document.schema_validation import (
    get_acecf_schema,
    get_arecf_schema,
    validate_acecf_schema,
)
from dgii_encf.dgii_encf.inbound_services import (
    INBOUND_ENDPOINTS,
    build_arecf_xml,
    create_bearer_token,
    digest_xml,
    match_supplier_by_rnc,
    normalize_endpoint_path,
    parse_ecf_metadata,
    parse_trusted_sender_certificates,
)
from dgii_encf.dgii_encf.doctype.ecf_document.validation import (
    validate_received_document_for_purchase_invoice,
)
from dgii_encf.dgii_encf.doctype.ecf_received_document.approval import (
    approval_response_state,
    build_acecf_xml,
    parse_ecf_issue_date,
    received_ecf_status,
)


class InboundServiceTests(unittest.TestCase):
    def test_parses_received_ecf_issue_date_in_dgii_and_iso_formats(self):
        self.assertEqual(parse_ecf_issue_date("28-11-2026").isoformat(), "2026-11-28")
        self.assertEqual(parse_ecf_issue_date("2026-11-28").isoformat(), "2026-11-28")
        self.assertEqual(parse_ecf_issue_date(datetime(2026, 11, 28)).isoformat(), "2026-11-28")

    def test_digest_xml_accepts_text_and_bytes(self):
        xml = "<ECF>prueba</ECF>"

        self.assertEqual(digest_xml(xml), digest_xml(xml.encode("utf-8")))

    def test_maps_dgii_received_ecf_statuses_and_blocks_unknown_results(self):
        self.assertEqual(received_ecf_status({"estado": "Aceptado"}), "Aceptado")
        self.assertEqual(received_ecf_status({"estado": "Aceptado condicional"}), "Aceptado condicional")
        self.assertEqual(received_ecf_status({"estado": "No encontrado"}), "No encontrado")
        self.assertEqual(received_ecf_status({"estado": "Respuesta inesperada"}), "Error de consulta")

    def test_public_routes_match_emitter_receiver_specification(self):
        self.assertEqual(
            INBOUND_ENDPOINTS,
            {
                "/fe/autenticacion/api/semilla": "GET",
                "/fe/autenticacion/api/validacioncertificado": "POST",
                "/fe/recepcion/api/ecf": "POST",
                "/fe/aprobacioncomercial/api/ecf": "POST",
            },
        )

    def test_endpoint_paths_are_case_insensitive_and_ignore_outer_slashes(self):
        self.assertEqual(normalize_endpoint_path("/FE/Recepcion/API/ECF/"), "/fe/recepcion/api/ecf")

    def test_trusted_sender_certificate_is_bound_to_a_valid_rnc(self):
        fingerprint = "a1" * 32
        trusted = parse_trusted_sender_certificates(f"{':'.join(fingerprint[i:i + 2] for i in range(0, 64, 2))}|101010101")

        self.assertEqual(trusted, {fingerprint: "101010101"})

    def test_authentication_token_has_the_documented_hs256_claims(self):
        issued = datetime(2026, 11, 27, tzinfo=timezone.utc)
        expires = issued + timedelta(hours=1)
        token = create_bearer_token("101010101", "site-secret", issued, expires, "token-id")
        header, payload, signature = token.split(".")
        decoded_header = json.loads(base64.urlsafe_b64decode(header + "=="))
        claims = json.loads(base64.urlsafe_b64decode(payload + "=="))

        self.assertEqual(decoded_header, {"alg": "HS256", "typ": "JWT"})
        self.assertEqual(claims["http://schemas.xmlsoap.org/ws/2005/05/identity/claims/name"], "101010101")
        self.assertEqual(claims["iss"], "DGII.FE")
        self.assertEqual(claims["aud"], "USUARIOS.DGII.FE")
        self.assertEqual(claims["jti"], "token-id")
        self.assertEqual(claims["exp"] - claims["nbf"], 3600)
        self.assertTrue(signature)

    def test_rejects_malformed_trusted_sender_configuration(self):
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            parse_trusted_sender_certificates("not-a-fingerprint|101010101")
        with self.assertRaisesRegex(ValueError, "RNC debe"):
            parse_trusted_sender_certificates(f"{'a' * 64}|123")

    def test_builds_arecf_for_received_and_rejected_documents(self):
        metadata = {
            "rnc_emisor": "101010101",
            "rnc_comprador": "131313131",
            "encf": "E310000000001",
        }
        signature_tag = "{http://www.w3.org/2000/09/xmldsig#}Signature"

        for accepted, reason in ((True, None), (False, "4")):
            with self.subTest(accepted=accepted):
                root = etree.fromstring(build_arecf_xml(metadata, accepted, reason))
                etree.SubElement(root, signature_tag)
                self.assertTrue(get_arecf_schema().validate(root), get_arecf_schema().error_log)
                detail = root.find("./DetalleAcusedeRecibo")
                self.assertEqual(detail.findtext("./Estado"), "0" if accepted else "1")
                if reason:
                    self.assertEqual(detail.findtext("./CodigoMotivoNoRecibido"), reason)

    def test_extracts_commercial_approval_fields_after_xsd_validation(self):
        xml = """<?xml version='1.0' encoding='utf-8'?>
        <ACECF><DetalleAprobacionComercial>
          <Version>1.0</Version><RNCEmisor>101010101</RNCEmisor>
          <eNCF>E310000000001</eNCF><FechaEmision>27-11-2026</FechaEmision>
          <MontoTotal>100.00</MontoTotal><RNCComprador>131313131</RNCComprador>
          <Estado>2</Estado><DetalleMotivoRechazo>Mercancía no recibida</DetalleMotivoRechazo>
          <FechaHoraAprobacionComercial>27-11-2026 10:00:00</FechaHoraAprobacionComercial>
        </DetalleAprobacionComercial></ACECF>""".encode("utf-8")

        self.assertTrue(get_acecf_schema().validate(etree.fromstring(xml)))
        approval = validate_acecf_schema(xml)
        self.assertEqual(approval["rnc_comprador"], "131313131")
        self.assertEqual(approval["status"], "2")
        self.assertEqual(approval["reason"], "Mercancía no recibida")

    def test_builds_schema_valid_acceptance_and_rejection_approvals(self):
        metadata = {
            "rnc_emisor": "101010101",
            "rnc_comprador": "131313131",
            "encf": "E310000000001",
            "issue_date": "2026-11-27",
            "total": "100.00",
        }

        accepted = validate_acecf_schema(build_acecf_xml(metadata, True))
        rejected = validate_acecf_schema(build_acecf_xml(metadata, False, "Mercancía no recibida"))
        dgii_date = etree.fromstring(
            build_acecf_xml({**metadata, "issue_date": "28-11-2026"}, True)
        ).findtext("./DetalleAprobacionComercial/FechaEmision")

        self.assertEqual(accepted["status"], "1")
        self.assertEqual(accepted["reason"], "")
        self.assertEqual(rejected["status"], "2")
        self.assertEqual(rejected["reason"], "Mercancía no recibida")
        self.assertEqual(dgii_date, "28-11-2026")

    def test_rejection_approval_requires_valid_reason_and_document_metadata(self):
        metadata = {
            "rnc_emisor": "101010101",
            "rnc_comprador": "131313131",
            "encf": "E310000000001",
            "issue_date": "2026-11-27",
            "total": "100.00",
        }

        with self.assertRaisesRegex(ValueError, "motivo"):
            build_acecf_xml(metadata, False, " ")
        with self.assertRaisesRegex(ValueError, "250"):
            build_acecf_xml(metadata, False, "x" * 251)
        with self.assertRaisesRegex(ValueError, "fecha"):
            build_acecf_xml({**metadata, "issue_date": "invalid"}, True)

    def test_classifies_dgii_commercial_approval_responses_conservatively(self):
        self.assertEqual(approval_response_state({"codigo": "1", "estado": "Recibida"}), "accepted")
        self.assertEqual(approval_response_state({"codigo": "02", "estado": "Rechazada"}), "rejected")
        self.assertEqual(approval_response_state({"codigo": "0", "estado": "En proceso"}), "unknown")
        self.assertEqual(approval_response_state({"codigo": "0", "estado": "Aprobada"}), "unknown")

    def test_extracts_ecf_metadata_without_enabling_external_entities(self):
        xml = b"""<ECF><Encabezado><IdDoc><TipoeCF>31</TipoeCF><eNCF>E310000000001</eNCF></IdDoc>
        <Emisor><RNCEmisor>101010101</RNCEmisor><RazonSocialEmisor>Proveedor de prueba</RazonSocialEmisor><FechaEmision>27-11-2026</FechaEmision></Emisor>
        <Comprador><RNCComprador>131313131</RNCComprador></Comprador><Totales><TotalITBIS>18.00</TotalITBIS><MontoTotal>118.00</MontoTotal></Totales>
        <InformacionReferencia><NCFModificado>E310000000099</NCFModificado><FechaNCFModificado>01-11-2026</FechaNCFModificado><CodigoModificacion>3</CodigoModificacion><RazonModificacion>Devolucion parcial</RazonModificacion></InformacionReferencia>
        </Encabezado></ECF>"""

        metadata = parse_ecf_metadata(xml)
        self.assertEqual(metadata["encf"], "E310000000001")
        self.assertEqual(metadata["supplier_name"], "Proveedor de prueba")
        self.assertEqual(metadata["rnc_comprador"], "131313131")
        self.assertEqual(metadata["total"], "118.00")
        self.assertEqual(metadata["total_itbis"], "18.00")
        self.assertEqual(metadata["modified_encf"], "E310000000099")
        self.assertEqual(metadata["modified_ecf_type"], "31")
        self.assertEqual(metadata["modified_issue_date"], "01-11-2026")
        self.assertEqual(metadata["modification_code"], "3")
        self.assertEqual(metadata["modification_reason"], "Devolucion parcial")
        rate_totals_xml = xml.replace(
            b"<TotalITBIS>18.00</TotalITBIS>",
            b"<TotalITBIS1>18.00</TotalITBIS1>",
        )
        self.assertEqual(parse_ecf_metadata(rate_totals_xml)["total_itbis"], "18.00")
        with self.assertRaisesRegex(ValueError, "DOCTYPE"):
            parse_ecf_metadata(b"<!DOCTYPE ECF [<!ENTITY x 'test'>]><ECF/>")

    def test_matches_supplier_by_normalized_rnc_only_when_unique(self):
        suppliers = [
            {"name": "Supplier A", "tax_id": "101-01010-1"},
            {"name": "Supplier B", "tax_id": "202020202"},
        ]

        self.assertEqual(match_supplier_by_rnc("101010101", suppliers), "Supplier A")
        self.assertIsNone(match_supplier_by_rnc("303030303", suppliers))
        self.assertIsNone(
            match_supplier_by_rnc(
                "101010101",
                suppliers + [{"name": "Supplier duplicate", "tax_id": "101010101"}],
            )
        )

    def test_received_ecf_must_match_purchase_invoice_before_linking(self):
        received = {
            "document_kind": "e-CF recibido",
            "acknowledgement_status": "Recibido",
            "company": "Company A",
            "supplier": "Supplier A",
            "rnc_emisor": "101010101",
            "ecf_type": "31",
            "encf": "E310000000001",
            "purchase_invoice": None,
        }

        validate_received_document_for_purchase_invoice(
            received, "Company A", "Supplier A", "101-01010-1", "31", "E310000000001", "PINV-1"
        )
        with self.assertRaisesRegex(ValueError, "RNC del proveedor"):
            validate_received_document_for_purchase_invoice(
                received, "Company A", "Supplier B", "202020202", "31", "E310000000001", "PINV-1"
            )
        with self.assertRaisesRegex(ValueError, "recibidos técnicamente"):
            validate_received_document_for_purchase_invoice(
                {**received, "acknowledgement_status": "No recibido"},
                "Company A", "Supplier A", "101010101", "31", "E310000000001", "PINV-1"
            )
        with self.assertRaisesRegex(ValueError, "otra factura"):
            validate_received_document_for_purchase_invoice(
                {**received, "purchase_invoice": "PINV-OTHER"},
                "Company A", "Supplier A", "101010101", "31", "E310000000001", "PINV-1"
            )


if __name__ == "__main__":
    unittest.main()