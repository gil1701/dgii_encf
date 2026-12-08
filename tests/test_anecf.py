import unittest
from datetime import datetime

from lxml import etree

from dgii_encf.dgii_encf.doctype.ecf_document.anecf import (
    anecf_response_outcome,
    build_anecf_xml,
    validate_anecf_xml,
)
from dgii_encf.dgii_encf.doctype.ecf_document.signing import sign_xml, verify_xml_signature
from tests.test_ecf_generation import make_test_certificate


class ANECFTests(unittest.TestCase):
    def test_build_sign_and_validate_single_ecf_cancellation(self):
        p12, password = make_test_certificate()
        xml = build_anecf_xml(
            "101010101",
            "31",
            "E310000000001",
            datetime(2026, 12, 7, 18, 30, 45),
        )
        signed = sign_xml(xml, p12, password)

        validate_anecf_xml(signed)
        verify_xml_signature(signed)
        root = etree.fromstring(signed)
        self.assertEqual(root.findtext("./Encabezado/RncEmisor"), "101010101")
        self.assertEqual(root.findtext("./Encabezado/CantidadeNCFAnulados"), "1")
        self.assertEqual(root.findtext("./Encabezado/FechaHoraAnulacioneNCF"), "07-12-2026 18:30:45")
        self.assertEqual(root.findtext("./DetalleAnulacion/Anulacion/TipoeCF"), "31")
        self.assertEqual(
            root.findtext("./DetalleAnulacion/Anulacion/TablaRangoSecuenciasAnuladaseNCF/Secuencias/SecuenciaeNCFDesde"),
            "E310000000001",
        )
        self.assertEqual(
            root.findtext("./DetalleAnulacion/Anulacion/TablaRangoSecuenciasAnuladaseNCF/Secuencias/SecuenciaeNCFHasta"),
            "E310000000001",
        )

    def test_builder_rejects_mismatched_type_or_invalid_issuer(self):
        with self.assertRaisesRegex(ValueError, "corresponde al tipo"):
            build_anecf_xml("101010101", "31", "E320000000001", datetime(2026, 12, 7))
        with self.assertRaisesRegex(ValueError, "RNC emisor"):
            build_anecf_xml("123", "31", "E310000000001", datetime(2026, 12, 7))
        with self.assertRaisesRegex(ValueError, "no puede ser menor"):
            build_anecf_xml(
                "101010101",
                "31",
                "E310000000011",
                datetime(2026, 12, 7),
                end_encf="E310000000001",
            )

    def test_builds_a_range_with_matching_cancelled_count(self):
        p12, password = make_test_certificate()
        xml = build_anecf_xml(
            "101010101",
            "31",
            "E310000000001",
            datetime(2026, 12, 7, 18, 30, 45),
            end_encf="E310000000011",
        )
        signed = sign_xml(xml, p12, password)

        validate_anecf_xml(signed)
        root = etree.fromstring(signed)
        self.assertEqual(root.findtext("./Encabezado/CantidadeNCFAnulados"), "11")
        self.assertEqual(root.findtext("./DetalleAnulacion/Anulacion/CantidadeNCFAnulados"), "11")
        self.assertEqual(
            root.findtext("./DetalleAnulacion/Anulacion/TablaRangoSecuenciasAnuladaseNCF/Secuencias/SecuenciaeNCFHasta"),
            "E310000000011",
        )

    def test_response_requires_explicit_full_success_message(self):
        self.assertEqual(
            anecf_response_outcome(
                {"codigo": "1", "mensajes": ["Las secuencias fueron anuladas correctamente."]}
            ),
            "Anulación confirmada",
        )
        self.assertEqual(
            anecf_response_outcome(
                {
                    "codigo": "1",
                    "mensajes": ["Las secuencias fueron anuladas correctamente, con excepción de las secuencias del detalle."],
                }
            ),
            "Resultado parcial",
        )
        self.assertEqual(
            anecf_response_outcome({"codigo": "2", "mensajes": ["Las secuencias que intenta anular han sido utilizadas."]}),
            "Rechazada",
        )
        self.assertEqual(anecf_response_outcome({"codigo": "1", "mensajes": []}), "Resultado incierto")
        self.assertEqual(
            anecf_response_outcome({"codigo": "1", "mensajes": "Las secuencias fueron anuladas correctamente."}),
            "Anulación confirmada",
        )


if __name__ == "__main__":
    unittest.main()