import unittest
from unittest.mock import Mock, patch

from dgii_encf.dgii_encf.doctype.ecf_document.dgii_service_status import (
    MAINTENANCE_WINDOWS_URL,
    VERIFY_STATE_URL,
    parse_maintenance_windows,
    parse_service_state,
    query_maintenance_windows,
    query_reception_availability,
    query_service_state,
    reception_is_available,
)


class DGIServiceStatusTests(unittest.TestCase):
    def test_matches_reception_status_by_service_and_environment(self):
        response = [
            {"servicio": "Recepción", "estatus": "Disponible", "ambiente": "Produccion"},
            {"servicio": "Recepción", "estatus": "No Disponible", "ambiente": "PreCertificacion"},
            {"servicio": "Recepción", "estatus": "Disponible", "ambiente": "Certificacion"},
        ]

        self.assertFalse(reception_is_available(response, "TesteCF"))
        self.assertTrue(reception_is_available(response, "CerteCF"))
        self.assertTrue(reception_is_available(response, "eCF"))

        numeric_response = [
            {"nombre": "Recepción", "estado": "Disponible", "ambiente": 1},
            {"nombre": "Recepción", "estado": "No Disponible", "ambiente": 2},
            {"nombre": "Recepción", "estado": "Disponible", "ambiente": 3},
        ]
        self.assertTrue(reception_is_available(numeric_response, "TesteCF"))
        self.assertFalse(reception_is_available(numeric_response, "eCF"))
        self.assertTrue(reception_is_available(numeric_response, "CerteCF"))

    def test_rfce_uses_its_specific_service_when_published(self):
        response = [
            {"servicio": "Recepción", "estatus": "Disponible", "ambiente": "Produccion"},
            {"servicio": "Recepción FC", "estatus": "No Disponible", "ambiente": "Produccion"},
        ]

        self.assertTrue(reception_is_available(response, "eCF", rfce=False))
        self.assertFalse(reception_is_available(response, "eCF", rfce=True))

    def test_unknown_or_incomplete_status_fails_closed(self):
        self.assertIsNone(reception_is_available([], "eCF"))
        self.assertIsNone(
            reception_is_available(
                [{"servicio": "Recepción", "estatus": "Disponible", "ambiente": "CerteCF"}],
                "eCF",
            )
        )
        self.assertIsNone(
            reception_is_available(
                [{"servicio": "Recepción", "estatus": "Desconocido", "ambiente": "Produccion"}],
                "eCF",
            )
        )

    @patch("dgii_encf.dgii_encf.doctype.ecf_document.dgii_service_status.get_http_session")
    def test_queries_status_api_with_authorized_api_key_header(self, get_http_session):
        response = Mock()
        response.json.return_value = [
            {"servicio": "Recepción", "estatus": "Disponible", "ambiente": "Produccion"}
        ]
        session = Mock()
        session.get.return_value = response
        get_http_session.return_value = session
        rate_limiter = Mock()

        result = query_reception_availability(
            "secret-api-key", "eCF", timeout=7, rate_limiter=rate_limiter
        )

        self.assertTrue(result)
        rate_limiter.assert_called_once_with(
            "https://statusecf.dgii.gov.do/api/EstatusServicios/ObtenerEstatus"
        )
        session.get.assert_called_once_with(
            "https://statusecf.dgii.gov.do/api/EstatusServicios/ObtenerEstatus",
            headers={"Accept": "application/json", "Authorization": "ApiKey secret-api-key"},
            timeout=7,
            allow_redirects=False,
        )
        response.raise_for_status.assert_called_once_with()

    def test_parses_and_filters_maintenance_windows(self):
        payload = {
            "ventanaMantenimientos": [
                {
                    "ambiente": "PreCertificacion",
                    "horaInicio": "1:00 PM",
                    "horaFin": "4:00 PM",
                    "dias": ["12-01-2027", "26-01-2027"],
                },
                {
                    "ambiente": "Produccion",
                    "horaInicio": "9:00 AM",
                    "horaFin": "12:00 PM",
                    "dias": ["09-02-2027"],
                },
                {
                    "ambiente": "Certificacion",
                    "horaInicio": "9:00 AM",
                    "horaFin": "12:00 PM",
                    "dias": ["23-02-2027"],
                },
            ]
        }

        all_windows = parse_maintenance_windows(payload)
        self.assertEqual(len(all_windows), 3)

        prod_windows = parse_maintenance_windows(payload, environment="eCF")
        self.assertEqual(
            prod_windows,
            [
                {
                    "environment": "Produccion",
                    "start_time": "9:00 AM",
                    "end_time": "12:00 PM",
                    "days": ["09-02-2027"],
                }
            ],
        )
        self.assertEqual(parse_maintenance_windows(None), [])
        self.assertEqual(parse_maintenance_windows({}), [])

    @patch("dgii_encf.dgii_encf.doctype.ecf_document.dgii_service_status.get_http_session")
    def test_queries_maintenance_windows_with_api_key_header(self, get_http_session):
        response = Mock()
        response.json.return_value = {
            "ventanaMantenimientos": [
                {
                    "ambiente": "Produccion",
                    "horaInicio": "9:00 AM",
                    "horaFin": "12:00 PM",
                    "dias": ["12-01-2027"],
                }
            ]
        }
        session = Mock()
        session.get.return_value = response
        get_http_session.return_value = session
        rate_limiter = Mock()

        result = query_maintenance_windows(
            "secret-api-key", environment="eCF", timeout=8, rate_limiter=rate_limiter
        )

        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["environment"], "Produccion")
        rate_limiter.assert_called_once_with(MAINTENANCE_WINDOWS_URL)
        session.get.assert_called_once_with(
            MAINTENANCE_WINDOWS_URL,
            headers={"Accept": "application/json", "Authorization": "ApiKey secret-api-key"},
            timeout=8,
            allow_redirects=False,
        )
        response.raise_for_status.assert_called_once_with()

    def test_parses_service_state_fail_closed(self):
        self.assertTrue(parse_service_state({"estado": "Disponible"}))
        self.assertFalse(parse_service_state({"estado": "No Disponible"}))
        self.assertIsNone(parse_service_state({"estado": "Desconocido"}))
        self.assertIsNone(parse_service_state({}))
        self.assertIsNone(parse_service_state([]))

    @patch("dgii_encf.dgii_encf.doctype.ecf_document.dgii_service_status.get_http_session")
    def test_queries_service_state_with_environment_code(self, get_http_session):
        response = Mock()
        response.json.return_value = {"estado": "Disponible"}
        session = Mock()
        session.get.return_value = response
        get_http_session.return_value = session
        rate_limiter = Mock()

        result = query_service_state(
            "secret-api-key", environment="eCF", timeout=6, rate_limiter=rate_limiter
        )

        self.assertTrue(result)
        rate_limiter.assert_called_once_with(VERIFY_STATE_URL)
        session.get.assert_called_once_with(
            VERIFY_STATE_URL,
            headers={"Accept": "application/json", "Authorization": "ApiKey secret-api-key"},
            timeout=6,
            allow_redirects=False,
            params={"ambiente": 2},
        )
        response.raise_for_status.assert_called_once_with()

    def test_rejects_missing_api_key_or_invalid_environment(self):
        with self.assertRaisesRegex(ValueError, "API Key"):
            query_maintenance_windows("")
        with self.assertRaisesRegex(ValueError, "ambiente"):
            query_maintenance_windows("secret-api-key", environment="Otro")
        with self.assertRaisesRegex(ValueError, "API Key"):
            query_service_state("")
        with self.assertRaisesRegex(ValueError, "ambiente"):
            query_service_state("secret-api-key", environment="Otro")


if __name__ == "__main__":
    unittest.main()