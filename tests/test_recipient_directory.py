import unittest

from dgii_encf.dgii_encf.doctype.ecf_document.recipient_directory import (
    build_recipient_service_url,
    directory_lookup_url,
    is_ri_alternative_allowed,
    normalize_directory_entry,
)


class RecipientDirectoryTests(unittest.TestCase):
    def test_builds_official_directory_lookup_urls_per_environment(self):
        self.assertEqual(
            directory_lookup_url("TesteCF"),
            "https://ecf.dgii.gov.do/testecf/consultadirectorio/api/Consultas/ObtenerDirectorioPorRnc",
        )
        self.assertEqual(
            directory_lookup_url("eCF"),
            "https://ecf.dgii.gov.do/eCF/ConsultaDirectorio/api/Consultas/ObtenerDirectorioPorRnc",
        )
        with self.assertRaisesRegex(ValueError, "directorio DGII"):
            directory_lookup_url("CerteCF")

    def test_normalizes_directory_response_and_strips_rnc_formatting(self):
        entry = normalize_directory_entry(
            [
                {
                    "nombre": "Comprador Electrónico, SRL",
                    "rnc": "1-01-01010-1",
                    "urlRecepcion": "https://receiver.example",
                    "urlAceptacion": "https://receiver.example/approval",
                    "urlOpcional": "https://receiver.example/auth",
                }
            ],
            "101010101",
        )

        self.assertEqual(
            entry,
            {
                "legal_name": "Comprador Electrónico, SRL",
                "rnc": "101010101",
                "reception_url": "https://receiver.example",
                "commercial_approval_url": "https://receiver.example/approval",
                "authentication_url": "https://receiver.example/auth",
            },
        )

    def test_empty_directory_response_means_not_registered(self):
        self.assertIsNone(normalize_directory_entry([], "101010101"))
        self.assertIsNone(normalize_directory_entry(None, "101010101"))

    def test_accepts_the_official_directory_model_and_optional_urls(self):
        entry = normalize_directory_entry(
            {
                "nombre": "Emisor Electrónico",
                "rnc": "101010101",
                "urlRecepcion": "https://receiver.example",
                "urlAceptacion": None,
                "urlOpcional": None,
            },
            "101010101",
        )

        self.assertEqual(entry["legal_name"], "Emisor Electrónico")
        self.assertEqual(entry["reception_url"], "https://receiver.example")
        self.assertEqual(entry["commercial_approval_url"], "")
        self.assertEqual(entry["authentication_url"], "")

    def test_representation_printing_is_allowed_for_electronic_buyers(self):
        for status in ("No registrado", "Sin RNC para consultar", "No evaluado", None, ""):
            with self.subTest(status=status):
                self.assertTrue(is_ri_alternative_allowed(status))
        self.assertTrue(is_ri_alternative_allowed("Encontrado"))
        for status in ("No consultado", "Error de consulta"):
            with self.subTest(status=status):
                self.assertFalse(is_ri_alternative_allowed(status))

    def test_rejects_directory_record_for_another_rnc(self):
        with self.assertRaisesRegex(ValueError, "no coincide"):
            normalize_directory_entry(
                {
                    "nombre": "Otro contribuyente",
                    "rnc": "131313131",
                    "urlRecepcion": "https://receiver.example",
                },
                "101010101",
            )

    def test_rejects_incomplete_or_insecure_directory_urls(self):
        with self.assertRaisesRegex(ValueError, "URL de recepción"):
            normalize_directory_entry(
                {"nombre": "Comprador", "rnc": "101010101"},
                "101010101",
            )
        with self.assertRaisesRegex(ValueError, "HTTPS"):
            normalize_directory_entry(
                {
                    "nombre": "Comprador",
                    "rnc": "101010101",
                    "urlRecepcion": "http://receiver.example",
                },
                "101010101",
            )

    def test_builds_standard_receiver_routes_and_rejects_unsafe_hosts(self):
        self.assertEqual(
            build_recipient_service_url("https://receiver.example", "/fe/recepcion/api/ecf"),
            "https://receiver.example/fe/recepcion/api/ecf",
        )
        self.assertEqual(
            build_recipient_service_url(
                "https://receiver.example/custom/fe/recepcion/api/ecf",
                "/fe/recepcion/api/ecf",
            ),
            "https://receiver.example/custom/fe/recepcion/api/ecf",
        )
        for unsafe in (
            "http://receiver.example",
            "https://user:password@receiver.example",
            "https://receiver.example/path?token=secret",
            "https://127.0.0.1/fe/recepcion/api/ecf",
            "https://receiver.local/fe/recepcion/api/ecf",
        ):
            with self.subTest(url=unsafe), self.assertRaises(ValueError):
                build_recipient_service_url(unsafe, "/fe/recepcion/api/ecf")


if __name__ == "__main__":
    unittest.main()