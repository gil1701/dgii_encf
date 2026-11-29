"""Local-only DGII protocol simulator for development and integration tests."""

from datetime import datetime, timedelta, timezone
from email.parser import BytesParser
from email.policy import default
import json
import os
from threading import RLock
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from lxml import etree

from dgii_encf.dgii_encf.doctype.ecf_document.schema_validation import (
    validate_acecf_schema,
    validate_ecf_xml,
    validate_rfce_xml,
)
from dgii_encf.dgii_encf.doctype.ecf_document.signing import verify_xml_signature


MOCK_TOKEN = "dgii-encf-local-mock-token"


class MockDGIIHandler(BaseHTTPRequestHandler):
    server_version = "DGIIeCFLocalMock/1.0"

    def do_GET(self):
        parsed = urlsplit(self.path)
        if parsed.path == "/health":
            self._send_json(200, {"status": "ok", "service": "DGII mock; no fiscal validity"})
            return
        if parsed.path.casefold() == "/api/autenticacion/semilla":
            self._send_seed()
            return
        if parsed.path.casefold() == "/api/consultas/estado":
            if not self._authorized():
                self._send_json(401, {"error": "Token inválido"})
                return
            query = parse_qs(parsed.query)
            track_id = (query.get("TrackId") or [""])[0]
            if track_id:
                with self.server.state_lock:
                    result = self.server.tracks.get(track_id)
            else:
                rnc_emisor = (query.get("rncemisor") or [""])[0]
                encf = (query.get("ncfelectronico") or [""])[0]
                with self.server.state_lock:
                    result = self.server.ecf_statuses.get((rnc_emisor, encf))
                if not result and rnc_emisor and encf:
                    result = {
                        "codigo": "0",
                        "estado": self.server.ecf_status,
                        "rncEmisor": rnc_emisor,
                        "ncfElectronico": encf,
                        "respuestaSimulada": True,
                        "aviso": "Estado ficticio del simulador local; no es una consulta a DGII.",
                    }
            if not result:
                self._send_json(
                    200,
                    {
                        "codigo": "0",
                        "estado": "No encontrado",
                        "rncemisor": (query.get("rncemisor") or [""])[0],
                        "ncfelectronico": (query.get("ncfelectronico") or [""])[0],
                    },
                )
                return
            self._send_json(200, result)
            return
        self._send_json(404, {"error": "Endpoint no simulado"})

    def do_POST(self):
        path = urlsplit(self.path).path.casefold()
        if path == "/api/autenticacion/validarsemilla":
            self._validate_seed()
            return
        if path in {"/api/recepcion/ecf", "/api/recepcion/rfce"}:
            if not self._authorized():
                self._send_json(401, {"error": "Token inválido"})
                return
            self._receive_document(path.endswith("/rfce"))
            return
        if path == "/api/aprobacioncomercial":
            if not self._authorized():
                self._send_json(401, {"error": "Token inválido"})
                return
            self._receive_commercial_approval()
            return
        self._send_json(404, {"error": "Endpoint no simulado"})

    def _send_seed(self):
        root = etree.Element("SemillaModel")
        etree.SubElement(root, "valor").text = str(uuid4())
        etree.SubElement(root, "fecha").text = datetime.now(timezone.utc).isoformat()
        content = etree.tostring(root, encoding="UTF-8", xml_declaration=True)
        self.send_response(200)
        self.send_header("Content-Type", "application/xml; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def _validate_seed(self):
        try:
            seed_xml = self._multipart_xml()
            verify_xml_signature(seed_xml)
        except ValueError as error:
            self._send_json(400, {"token": "", "error": str(error)})
            return
        self._send_json(
            200,
            {
                "token": MOCK_TOKEN,
                "expedido": datetime.now(timezone.utc).isoformat(),
                "expira": (datetime.now(timezone.utc) + timedelta(hours=1)).replace(microsecond=0).isoformat(),
            },
        )

    def _receive_document(self, is_rfce):
        try:
            xml_content = self._multipart_xml()
            if is_rfce:
                metadata = validate_rfce_xml(xml_content)
                root = etree.fromstring(xml_content)
                rnc = root.findtext("./Encabezado/Emisor/RNCEmisor", "")
            else:
                root = etree.fromstring(xml_content)
                ecf_type = root.findtext("./Encabezado/IdDoc/TipoeCF", "")
                encf = root.findtext("./Encabezado/IdDoc/eNCF", "")
                metadata = validate_ecf_xml(xml_content, ecf_type, encf)
                verify_xml_signature(xml_content)
                rnc = root.findtext("./Encabezado/Emisor/RNCEmisor", "")
            track_id = str(uuid4())
            result = {
                "codigo": "1",
                "estado": self.server.ecf_status,
                "rnc": rnc,
                "encf": metadata["encf"],
                "secuenciaUtilizada": True,
                "fechaRecepcion": datetime.now(timezone.utc).isoformat(),
                "mensajes": [{"valor": "Respuesta generada por el simulador local; no es una aceptación DGII.", "codigo": 0}],
            }
            if is_rfce:
                self._send_json(
                    200,
                    {
                        "codigo": 1,
                        "estado": result["estado"],
                        "mensajes": result["mensajes"],
                        "encf": result["encf"],
                        "secuenciaUtilizada": True,
                    },
                )
                return
            result["trackId"] = track_id
            with self.server.state_lock:
                self.server.tracks[track_id] = result
                if not is_rfce:
                    self.server.ecf_statuses[(rnc, metadata["encf"])] = {
                        "codigo": "1",
                        "estado": self.server.ecf_status,
                        "rncEmisor": rnc,
                        "ncfElectronico": metadata["encf"],
                        "rncComprador": root.findtext("./Encabezado/Comprador/RNCComprador", ""),
                        "trackId": track_id,
                    }
            self._send_json(200, {"trackId": track_id, "error": "", "mensaje": "Documento recibido por el simulador local."})
        except (ValueError, etree.XMLSyntaxError) as error:
            self._send_json(400, {"trackId": "", "error": "XML_INVALIDO", "mensaje": str(error)})

    def _receive_commercial_approval(self):
        try:
            xml_content = self._multipart_xml()
            metadata = validate_acecf_schema(xml_content)
            verify_xml_signature(xml_content)
            self.server.commercial_approvals.append(metadata)
            self._send_json(
                200,
                {
                    "codigo": "1",
                    "estado": "Aprobacion Comercial Recibida",
                    "encf": metadata["encf"],
                    "rnc": metadata["rnc_comprador"],
                    "mensaje": "Respuesta simulada localmente; no tiene validez fiscal.",
                },
            )
        except (ValueError, etree.XMLSyntaxError) as error:
            self._send_json(400, {"codigo": "2", "estado": "Rechazada", "mensaje": str(error)})

    def _multipart_xml(self):
        content_type = self.headers.get("Content-Type", "")
        if not content_type.casefold().startswith("multipart/form-data"):
            raise ValueError("El endpoint espera multipart/form-data con el campo xml.")
        length = int(self.headers.get("Content-Length", "0"))
        if not 0 < length <= 10 * 1024 * 1024:
            raise ValueError("El tamaño del archivo está vacío o supera el límite local de 10 MB.")
        body = self.rfile.read(length)
        message = BytesParser(policy=default).parsebytes(
            b"MIME-Version: 1.0\r\nContent-Type: "
            + content_type.encode("ascii")
            + b"\r\n\r\n"
            + body
        )
        for part in message.iter_parts():
            if part.get_param("name", header="content-disposition") == "xml":
                data = part.get_payload(decode=True)
                if data:
                    return data
        raise ValueError("No se encontró el archivo en el campo multipart xml.")

    def _authorized(self):
        return self.headers.get("Authorization", "") == f"Bearer {MOCK_TOKEN}"

    def _send_json(self, status_code, value):
        content = json.dumps(value, ensure_ascii=False).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def log_message(self, format_string, *args):
        return


def create_mock_server(host="127.0.0.1", port=8090, ecf_status="Aceptado"):
    server = ThreadingHTTPServer((host, port), MockDGIIHandler)
    server.tracks = {}
    server.ecf_statuses = {}
    server.commercial_approvals = []
    server.state_lock = RLock()
    server.ecf_status = ecf_status
    return server


def main():
    host = os.environ.get("DGII_MOCK_BIND", "0.0.0.0")
    port = int(os.environ.get("DGII_MOCK_PORT", "8090"))
    status = os.environ.get("DGII_MOCK_STATUS", "Aceptado")
    server = create_mock_server(host, port, status)
    print(f"DGII mock escuchando en {host}:{port}; respuestas simuladas, sin validez fiscal.", flush=True)
    try:
        server.serve_forever()
    finally:
        server.server_close()


if __name__ == "__main__":
    main()