import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch

from requests import Request, Response

from dgii_encf.dgii_encf.doctype.ecf_document.dgii_client import (
    DGIIAPIError,
    DGIIClient,
    _raise_for_status,
    sanitize_dgii_response,
    token_is_valid,
)


class DGIITokenTests(unittest.TestCase):
    def test_token_is_reused_only_when_expiry_is_more_than_thirty_seconds_away(self):
        now = datetime(2026, 11, 26, 21, 0, tzinfo=timezone.utc)

        self.assertTrue(token_is_valid("test-token", now + timedelta(minutes=5), now))
        self.assertFalse(token_is_valid("test-token", now + timedelta(seconds=30), now))
        self.assertFalse(token_is_valid("test-token", "not-a-date", now))
        self.assertFalse(token_is_valid(None, now + timedelta(minutes=5), now))

    def test_client_initializes_with_a_valid_cached_token(self):
        expiry = datetime.now(timezone.utc) + timedelta(minutes=5)
        client = DGIIClient({}, b"", "", token="cached-token", token_expires_at=expiry)

        self.assertEqual(client._get_token(), "cached-token")

    def test_queries_received_ecf_using_dgii_recipient_lookup_parameters(self):
        expiry = datetime.now(timezone.utc) + timedelta(minutes=5)
        client = DGIIClient(
            {"ecf_status_url": "https://dgii.test/ConsultaEstado/api/consultas/estado"},
            b"",
            "",
            token="cached-token",
            token_expires_at=expiry,
        )
        response = Mock()
        response.json.return_value = {"codigo": 1, "estado": "Aceptado"}

        with patch("dgii_encf.dgii_encf.doctype.ecf_document.dgii_client.requests.get", return_value=response) as get:
            result = client.query_ecf_status("101010101", "E310000000001", "131313131", "AbC+/1")

        self.assertEqual(result["estado"], "Aceptado")
        self.assertEqual(get.call_args.args[0], "https://dgii.test/ConsultaEstado/api/consultas/estado")
        self.assertEqual(
            get.call_args.kwargs["params"],
            {
                "rncemisor": "101010101",
                "ncfelectronico": "E310000000001",
                "rnccomprador": "131313131",
                "codigoseguridad": "AbC+/1",
            },
        )
        prepared_request = Request(
            "GET",
            get.call_args.args[0],
            params=get.call_args.kwargs["params"],
        ).prepare()
        self.assertIn("codigoseguridad=AbC%2B%2F1", prepared_request.url)
        self.assertEqual(get.call_args.kwargs["headers"]["Authorization"], "Bearer cached-token")

    def test_received_ecf_lookup_without_official_endpoint_fails_before_network_request(self):
        client = DGIIClient({}, b"", "", token="cached-token")

        with patch("dgii_encf.dgii_encf.doctype.ecf_document.dgii_client.requests.get") as get:
            with self.assertRaisesRegex(ValueError, "ecf_status_url"):
                client.query_ecf_status("101010101", "E310000000001", "131313131", "AbC+/1")

        get.assert_not_called()

    def test_queries_track_ids_by_issuer_and_encf(self):
        expiry = datetime.now(timezone.utc) + timedelta(minutes=5)
        client = DGIIClient(
            {"track_ids_url": "https://ecf.dgii.gov.do/testecf/consultatrackids/api/TrackIds/Consulta"},
            b"",
            "",
            token="cached-token",
            token_expires_at=expiry,
        )
        response = Mock(status_code=200)
        response.json.return_value = {"trackId": "test-track", "estado": "Aceptado"}

        with patch(
            "dgii_encf.dgii_encf.doctype.ecf_document.dgii_client.requests.get",
            return_value=response,
        ) as get:
            result = client.query_track_ids("101010101", "E310000000001")

        self.assertEqual(result["trackId"], "test-track")
        self.assertEqual(
            get.call_args.kwargs["params"],
            {"RncEmisor": "101010101", "Encf": "E310000000001"},
        )
        self.assertEqual(get.call_args.kwargs["headers"]["Authorization"], "Bearer cached-token")

    def test_track_id_query_rejects_invalid_identifiers_before_network_request(self):
        client = DGIIClient(
            {"track_ids_url": "https://ecf.dgii.gov.do/testecf/consultatrackids/api/TrackIds/Consulta"},
            b"",
            "",
        )

        with patch("dgii_encf.dgii_encf.doctype.ecf_document.dgii_client.requests.get") as get:
            with self.assertRaises(ValueError):
                client.query_track_ids("bad-rnc", "E310000000001")
            with self.assertRaises(ValueError):
                client.query_track_ids("101010101", "invalid")

        get.assert_not_called()

    def test_queries_directory_by_rnc_using_the_configured_dgii_token(self):
        expiry = datetime.now(timezone.utc) + timedelta(minutes=5)
        client = DGIIClient({}, b"", "", token="cached-token", token_expires_at=expiry)
        response = Mock(status_code=200)
        response.json.return_value = {
            "rnc": "101010101",
            "nombre": "Comprador Electrónico",
            "urlRecepcion": "https://receiver.example",
        }

        with patch(
            "dgii_encf.dgii_encf.doctype.ecf_document.dgii_client.requests.get",
            return_value=response,
        ) as get:
            result = client.query_recipient_directory(
                "https://ecf.dgii.gov.do/testecf/consultadirectorio/api/Consultas/ObtenerDirectorioPorRnc",
                "101-01010-1",
            )

        self.assertEqual(result["rnc"], "101010101")
        self.assertEqual(get.call_args.kwargs["params"], {"RNC": "101010101"})
        self.assertEqual(get.call_args.kwargs["headers"]["Authorization"], "Bearer cached-token")

    def test_submits_signed_anecf_as_authenticated_xml_multipart(self):
        expiry = datetime.now(timezone.utc) + timedelta(minutes=5)
        client = DGIIClient({}, b"", "", timeout=7, token="cached-token", token_expires_at=expiry)
        response = Mock(status_code=200)
        response.json.return_value = {"codigo": "1", "mensajes": ["Las secuencias fueron anuladas correctamente."]}

        with patch(
            "dgii_encf.dgii_encf.doctype.ecf_document.dgii_client.requests.post",
            return_value=response,
        ) as post:
            result = client.submit_anecf(
                "https://ecf.dgii.gov.do/testecf/anulacionrangos/api/Operaciones/AnularRango",
                b"signed-anecf",
                "101010101E310000000001-ANECF.xml",
                token="cached-token",
            )

        self.assertEqual(result["codigo"], "1")
        self.assertEqual(
            post.call_args.args[0],
            "https://ecf.dgii.gov.do/testecf/anulacionrangos/api/Operaciones/AnularRango",
        )
        self.assertEqual(
            post.call_args.kwargs["files"],
            {"xml": ("101010101E310000000001-ANECF.xml", b"signed-anecf", "text/xml")},
        )
        self.assertEqual(post.call_args.kwargs["headers"]["Authorization"], "Bearer cached-token")
        self.assertEqual(post.call_args.kwargs["timeout"], 7)
        self.assertFalse(post.call_args.kwargs["allow_redirects"])

    def test_directory_404_is_an_error_even_when_message_says_not_found(self):
        client = DGIIClient({}, b"", "", token="cached-token", token_expires_at=datetime.now(timezone.utc) + timedelta(minutes=5))
        response = Response()
        response.status_code = 404
        response._content = b'{"mensaje":"RNC no encontrado"}'
        response.headers["Content-Type"] = "application/json"

        with (
            patch(
                "dgii_encf.dgii_encf.doctype.ecf_document.dgii_client.requests.get",
                return_value=response,
            ),
            self.assertRaises(DGIIAPIError),
        ):
            client.query_recipient_directory("https://ecf.dgii.gov.do/directory", "101010101")

    def test_directory_204_is_the_official_not_registered_result(self):
        expiry = datetime.now(timezone.utc) + timedelta(minutes=5)
        client = DGIIClient({}, b"", "", token="cached-token", token_expires_at=expiry)
        response = Mock(status_code=204)

        with patch(
            "dgii_encf.dgii_encf.doctype.ecf_document.dgii_client.requests.get",
            return_value=response,
        ) as get:
            result = client.query_recipient_directory(
                "https://ecf.dgii.gov.do/testecf/consultadirectorio/api/Consultas/ObtenerDirectorioPorRnc",
                "101010101",
            )

        self.assertIsNone(result)
        self.assertFalse(get.call_args.kwargs["allow_redirects"])

    def test_recipient_delivery_uses_recipient_authentication_not_dgii_token(self):
        expiry = datetime.now(timezone.utc) + timedelta(minutes=5)
        client = DGIIClient({}, b"", "", token="dgii-token", token_expires_at=expiry)
        client.authenticate_recipient = Mock(side_effect=lambda url: setattr(client, "_token", "recipient-token"))
        response = Mock(status_code=200, content=b"<ARECF/>")
        directory_entry = {
            "rnc": "131313131",
            "reception_url": "https://receiver.example",
            "authentication_url": "https://receiver.example",
        }

        with (
            patch(
                "dgii_encf.dgii_encf.doctype.ecf_document.dgii_client.requests.post",
                return_value=response,
            ) as post,
            patch(
                "dgii_encf.dgii_encf.doctype.ecf_document.dgii_client.validate_arecf_response",
                return_value={"status": "0"},
            ),
        ):
            client.deliver_ecf_to_recipient(
                directory_entry,
                b"<ECF/>",
                "101010101E310000000001.xml",
                "101010101",
                "131313131",
                "E310000000001",
            )

        self.assertEqual(
            client.authenticate_recipient.call_args.args[0], "https://receiver.example"
        )
        self.assertEqual(
            post.call_args.kwargs["headers"]["Authorization"], "Bearer recipient-token"
        )
        self.assertEqual(post.call_args.args[0], "https://receiver.example/fe/recepcion/api/ecf")

    def test_recipient_delivery_does_not_send_the_dgii_token_without_recipient_auth_url(self):
        expiry = datetime.now(timezone.utc) + timedelta(minutes=5)
        client = DGIIClient({}, b"", "", token="dgii-token", token_expires_at=expiry)
        response = Mock(status_code=200, content=b"<ARECF/>")

        with (
            patch(
                "dgii_encf.dgii_encf.doctype.ecf_document.dgii_client.requests.post",
                return_value=response,
            ) as post,
            patch(
                "dgii_encf.dgii_encf.doctype.ecf_document.dgii_client.validate_arecf_response",
                return_value={"status": "0"},
            ),
        ):
            client.deliver_ecf_to_recipient(
                {
                    "rnc": "131313131",
                    "reception_url": "https://receiver.example",
                    "authentication_url": "",
                },
                b"<ECF/>",
                "101010101E310000000001.xml",
                "101010101",
                "131313131",
                "E310000000001",
            )

        self.assertNotIn("Authorization", post.call_args.kwargs["headers"])

    def test_rejects_invalid_receiver_status_lookup_identifiers(self):
        client = DGIIClient({"ecf_status_url": "https://dgii.test/status"}, b"", "")

        with self.assertRaisesRegex(ValueError, "RNC emisor"):
            client.query_ecf_status("123", "E310000000001", "131313131", "a1b2c3")

    def test_dgii_response_redacts_secrets_recursively(self):
        response = {
            "token": "sensitive-token",
            "expira": "2026-11-26T22:00:00Z",
            "mensajes": [{"valor": "XML inválido", "authorization": "Bearer sensitive-token"}],
        }

        sanitized = sanitize_dgii_response(response)

        self.assertEqual(sanitized["token"], "[REDACTADO]")
        self.assertEqual(sanitized["mensajes"][0]["authorization"], "[REDACTADO]")
        self.assertNotIn("sensitive-token", repr(sanitized))

    def test_http_errors_include_the_server_body_when_it_is_not_json_or_xml(self):
        response = Response()
        response.status_code = 400
        response.url = "https://ecf.dgii.gov.do/TesteCF/Autenticacion/api/Autenticacion/ValidarSemilla"
        response._content = "Semilla firmada inválida".encode("utf-8")

        with self.assertRaises(DGIIAPIError) as raised:
            _raise_for_status(response)

        self.assertIn("HTTP 400", str(raised.exception))
        self.assertIn("Semilla firmada inválida", str(raised.exception))
        self.assertEqual(raised.exception.response_data["response"], "Semilla firmada inválida")
        self.assertEqual(raised.exception.response_data["http_status"], 400)


if __name__ == "__main__":
    unittest.main()