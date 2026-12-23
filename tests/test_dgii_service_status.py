import unittest
from unittest.mock import Mock, patch

from dgii_encf.dgii_encf.doctype.ecf_document.dgii_service_status import (
    query_reception_availability,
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


if __name__ == "__main__":
    unittest.main()