"""Local-only provider simulator for testing the inbound e-CF endpoints."""

import hashlib
import json
import os
import re
import secrets
from email.parser import BytesParser
from email.policy import default
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock
from urllib.parse import urlsplit

import requests
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import NameOID
from lxml import etree
from dgii_encf.dgii_encf.doctype.ecf_document.schema_validation import (
    validate_acecf_schema,
    validate_arecf_schema,
    validate_ecf_xml,
    validate_seed_xml,
)
from dgii_encf.dgii_encf.doctype.ecf_document.signing import sign_xml, verify_xml_signature
from dgii_encf.dgii_encf.doctype.ecf_document.xml_generation import build_ecf_xml
from dgii_encf.dgii_encf.inbound_services import (
    build_arecf_xml,
    certificate_fingerprint,
    normalize_tax_id,
    parse_ecf_metadata,
    parse_xml_root,
)


DEFAULT_TEST_PASSWORD = "local-provider-mock-only"
DEFAULT_SUPPLIER_RNC = "00112226261"
MAX_REQUEST_BYTES = 4096
ALLOWED_TEST_SITE_HOSTS = {"ecf.gutitravel.com.do", "erp.oproser.com"}


class ProviderMockError(Exception):
    pass


def create_test_provider_identity(supplier_rnc=DEFAULT_SUPPLIER_RNC, password=DEFAULT_TEST_PASSWORD):
    supplier_rnc = normalize_tax_id(supplier_rnc)
    if not re.fullmatch(r"(?:\d{9}|\d{11})", supplier_rnc):
        raise ValueError("El RNC/cédula de prueba debe tener 9 u 11 dígitos.")

    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = x509.Name(
        [
            x509.NameAttribute(NameOID.COMMON_NAME, "Proveedor local de prueba e-CF"),
            x509.NameAttribute(NameOID.SERIAL_NUMBER, supplier_rnc),
        ]
    )
    now = datetime.now(timezone.utc)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(private_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=1))
        .not_valid_after(now + timedelta(days=365))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .sign(private_key, hashes.SHA256())
    )
    p12 = pkcs12.serialize_key_and_certificates(
        b"local-provider-mock",
        private_key,
        certificate,
        None,
        serialization.BestAvailableEncryption(password.encode("utf-8")),
    )
    return p12, certificate


def load_or_create_test_provider_identity(path, supplier_rnc=DEFAULT_SUPPLIER_RNC, password=DEFAULT_TEST_PASSWORD):
    """Keep the mock sender identity stable across simulator restarts."""
    path = Path(path)
    supplier_rnc = normalize_tax_id(supplier_rnc)
    if path.exists():
        p12 = path.read_bytes()
        try:
            _, certificate, _ = pkcs12.load_key_and_certificates(p12, password.encode("utf-8"))
        except (ValueError, TypeError) as error:
            raise RuntimeError("No se pudo leer la identidad persistida del proveedor de prueba.") from error
        serial_numbers = certificate.subject.get_attributes_for_oid(NameOID.SERIAL_NUMBER) if certificate else []
        if not serial_numbers or serial_numbers[0].value != supplier_rnc:
            raise RuntimeError("El RNC configurado no coincide con la identidad persistida del proveedor simulado.")
        return p12, certificate

    p12, certificate = create_test_provider_identity(supplier_rnc, password)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(p12)
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return p12, certificate


def build_sample_supplier_ecf(supplier_rnc, buyer_rnc, encf=None):
    """Build a synthetic, schema-valid e-CF 31 for inbound integration tests."""
    supplier_rnc = normalize_tax_id(supplier_rnc)
    buyer_rnc = normalize_tax_id(buyer_rnc)
    if not re.fullmatch(r"(?:\d{9}|\d{11})", supplier_rnc):
        raise ValueError("El RNC/cédula del emisor de prueba debe tener 9 u 11 dígitos.")
    if not re.fullmatch(r"(?:\d{9}|\d{11})", buyer_rnc):
        raise ValueError("El RNC/cédula del comprador debe tener 9 u 11 dígitos.")
    encf = encf or f"E31{secrets.randbelow(10**10):010d}"
    today = date.today()
    invoice = {
        "ecf_type": "31",
        "encf": encf,
        "sequence_expiry_date": (today + timedelta(days=365)).isoformat(),
        "posting_date": today.isoformat(),
        "due_date": (today + timedelta(days=30)).isoformat(),
        "company": {
            "tax_id": supplier_rnc,
            "company_name": "Proveedor local de prueba",
            "address": "Dirección ficticia para prueba local",
        },
        "buyer": {"tax_id": buyer_rnc, "name": "Empresa receptora de prueba"},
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
                "item_name": "Artículo ficticio de prueba",
                "qty": "2",
                "rate": "100.00",
                "net_amount": "200.00",
                "discount_amount": "0.00",
                "dgii_tax_indicator": "1",
                "is_stock_item": 0,
            }
        ],
    }
    return build_ecf_xml(invoice, {"income_type": "01", "default_payment_form": "4"})


def run_provider_test(receiver_url, site_host, supplier_rnc, buyer_rnc, p12, password):
    """Authenticate a synthetic provider and submit a signed e-CF to the local receiver."""
    supplier_rnc = normalize_tax_id(supplier_rnc)
    buyer_rnc = normalize_tax_id(buyer_rnc)
    unsigned_ecf = build_sample_supplier_ecf(supplier_rnc, buyer_rnc)
    unsigned_metadata = parse_ecf_metadata(unsigned_ecf)
    signed_ecf = sign_xml(unsigned_ecf, p12, password)
    return deliver_signed_ecf_to_local_receiver(
        receiver_url,
        site_host,
        supplier_rnc,
        buyer_rnc,
        p12,
        password,
        signed_ecf,
        unsigned_metadata["encf"],
    )


def deliver_signed_ecf_to_local_receiver(
    receiver_url, site_host, supplier_rnc, buyer_rnc, p12, password, signed_ecf, encf=None
):
    """Authenticate to a local receiver and submit an already signed type-31 e-CF."""
    _validate_local_receiver(receiver_url, site_host)
    supplier_rnc = normalize_tax_id(supplier_rnc)
    buyer_rnc = normalize_tax_id(buyer_rnc)
    metadata = validate_ecf_xml(
        signed_ecf,
        "31",
        encf,
        expected_rnc_emisor=supplier_rnc,
        expected_rnc_comprador=buyer_rnc,
    )
    verify_xml_signature(signed_ecf)
    headers = {"Host": site_host, "Accept": "application/xml"}
    try:
        seed_response = requests.get(
            f"{receiver_url.rstrip('/')}/fe/autenticacion/api/semilla",
            headers=headers,
            timeout=15,
        )
        _raise_for_receiver_response(seed_response, "obtener la semilla")
        signed_seed = sign_xml(seed_response.content, p12, password)
        validate_seed_xml(signed_seed)

        auth_response = requests.post(
            f"{receiver_url.rstrip('/')}/fe/autenticacion/api/validacioncertificado",
            headers={"Host": site_host, "Accept": "application/json"},
            files={"xml": ("semilla-firmada.xml", signed_seed, "application/xml")},
            timeout=15,
        )
        _raise_for_receiver_response(auth_response, "autenticar al proveedor de prueba")
        try:
            token = auth_response.json().get("token")
        except (ValueError, AttributeError) as error:
            raise ProviderMockError("El endpoint no devolvió una respuesta de autenticación JSON válida.") from error
        if not token:
            raise ProviderMockError("El endpoint de autenticación no devolvió un Bearer token.")

        ecf_response = requests.post(
            f"{receiver_url.rstrip('/')}/fe/recepcion/api/ecf",
            headers={"Host": site_host, "Accept": "application/xml", "Authorization": f"Bearer {token}"},
            files={"xml": (f"{supplier_rnc}{metadata['encf']}.xml", signed_ecf, "application/xml")},
            timeout=30,
        )
        _raise_for_receiver_response(ecf_response, "entregar el e-CF de prueba")
    except requests.RequestException as error:
        raise ProviderMockError(
            "No se pudo conectar con el sitio aislado. Verifica que el frontend de Frappe esté iniciado."
        ) from error

    try:
        ack_xml = ecf_response.content
        validate_arecf_schema(ack_xml)
        verify_xml_signature(ack_xml)
        ack_root = parse_xml_root(ack_xml, "ARECF")
    except ValueError as error:
        raise ProviderMockError("El endpoint respondió, pero el ARECF no pasó la validación local.") from error

    detail = ack_root.find("./DetalleAcusedeRecibo")
    if detail is None:
        raise ProviderMockError("La respuesta ARECF no contiene DetalleAcusedeRecibo.")
    status = detail.findtext("./Estado") or ""
    return {
        "autenticacion": "Token temporal obtenido y usado; no se muestra ni conserva en este simulador.",
        "encf": metadata["encf"],
        "rnc_emisor": supplier_rnc,
        "rnc_comprador": normalize_tax_id(buyer_rnc),
        "estado_arecf": status,
        "codigo_motivo_no_recibido": detail.findtext("./CodigoMotivoNoRecibido") or None,
        "mensaje": "Recepción técnica confirmada por el ERPNext local." if status == "0" else "El receptor no aceptó técnicamente el documento; revisa el código del ARECF.",
        "fiscalmente_valido": False,
    }


def _validate_local_receiver(receiver_url, site_host):
    parsed = urlsplit(receiver_url)
    if parsed.scheme != "http" or parsed.hostname not in {"frontend", "localhost", "127.0.0.1"}:
        raise ProviderMockError("El simulador solo puede llamar a un frontend HTTP local.")
    if parsed.path or parsed.query or parsed.fragment:
        raise ProviderMockError("La URL del receptor debe ser solo el origen local, sin ruta ni parámetros.")
    site_host = str(site_host or "").strip().casefold()
    if not (
        site_host == "localhost"
        or site_host.endswith(".local")
        or site_host in ALLOWED_TEST_SITE_HOSTS
    ):
        raise ProviderMockError(
            "El host del sitio debe ser localhost, un nombre local terminado en .local, "
            "ecf.gutitravel.com.do o erp.oproser.com."
        )


def _raise_for_receiver_response(response, operation):
    if response.ok:
        return
    try:
        body = response.json()
        message = body.get("mensaje") or body.get("error")
    except (ValueError, AttributeError):
        message = None
    suffix = f": {message}" if message else ""
    raise ProviderMockError(f"Falló {operation} (HTTP {response.status_code}){suffix}")


class ProviderMockHandler(BaseHTTPRequestHandler):
    server_version = "LocalECFProviderMock/1.0"

    def do_GET(self):
        if self.path == "/health":
            self._send_json(200, {"status": "ok", "service": "simulador local de proveedor; sin validez fiscal"})
            return
        if self.path == "/identity":
            self._send_json(
                200,
                {
                    "rnc_emisor": self.server.supplier_rnc,
                    "huella_sha256": certificate_fingerprint(self.server.certificate),
                    "instruccion": "Agrega huella_sha256|rnc_emisor a Certificados de remitentes autorizados en ECF Settings.",
                    "certificado": "Autofirmado y exclusivo para pruebas locales; no usar en producción.",
                },
            )
            return
        if self.path == "/approvals":
            with self.server.approvals_lock:
                approvals = [
                    {key: value for key, value in approval.items() if key != "ack_xml"}
                    for approval in self.server.commercial_approvals.values()
                ]
            self._send_json(200, {"aprobaciones": approvals, "fiscalmente_valido": False})
            return
        self._send_json(404, {"mensaje": "Usa GET /identity, GET /approvals o POST /send."})

    def do_POST(self):
        path = urlsplit(self.path).path.casefold().rstrip("/")
        if path == "/fe/aprobacioncomercial/api/ecf":
            self._receive_commercial_approval()
            return
        if path != "/send":
            self._send_json(404, {"mensaje": "Usa POST /send o POST /fe/aprobacioncomercial/api/ecf."})
            return
        try:
            payload = self._read_json()
            result = run_provider_test(
                self.server.receiver_url,
                self.server.site_host,
                self.server.supplier_rnc,
                payload.get("rnc_comprador", ""),
                self.server.p12,
                self.server.password,
            )
            self._send_json(200, result)
        except (ProviderMockError, ValueError) as error:
            self._send_json(400, {"mensaje": str(error), "fiscalmente_valido": False})
        except Exception:
            self._send_json(500, {"mensaje": "Falló el simulador local; revisa su configuración y el acceso al receptor."})

    def _receive_commercial_approval(self):
        try:
            content = self._read_multipart_xml()
            approval = validate_acecf_schema(content)
            verify_xml_signature(content)
            if normalize_tax_id(approval["rnc_emisor"]) != self.server.supplier_rnc:
                raise ValueError("El RNC emisor del ACECF no corresponde al proveedor simulado.")
            approval_key = (normalize_tax_id(approval["rnc_emisor"]), approval["encf"])
            content_digest = hashlib.sha256(content).hexdigest()
            with self.server.approvals_lock:
                previous = self.server.commercial_approvals.get(approval_key)
                if previous and previous["sha256"] != content_digest:
                    self._send_json(
                        409,
                        {
                            "mensaje": "Ya se recibió una decisión comercial distinta para este e-NCF.",
                            "fiscalmente_valido": False,
                        },
                    )
                    return
                if previous:
                    self._send_xml(200, previous["ack_xml"])
                    return

            ack_metadata = {
                "rnc_emisor": approval["rnc_emisor"],
                "rnc_comprador": approval["rnc_comprador"],
                "encf": approval["encf"],
            }
            ack_xml = sign_xml(
                build_arecf_xml(ack_metadata, True),
                self.server.p12,
                self.server.password,
            )
            validate_arecf_schema(ack_xml)
            verify_xml_signature(ack_xml)
            record = {
                "rnc_emisor": approval["rnc_emisor"],
                "rnc_comprador": approval["rnc_comprador"],
                "encf": approval["encf"],
                "decision": "Aceptado" if approval["status"] == "1" else "Rechazado",
                "received_at": datetime.now(timezone.utc).isoformat(),
                "sha256": content_digest,
                "ack_xml": ack_xml,
            }
            with self.server.approvals_lock:
                previous = self.server.commercial_approvals.get(approval_key)
                if previous and previous["sha256"] != content_digest:
                    self._send_json(
                        409,
                        {
                            "mensaje": "Ya se recibió una decisión comercial distinta para este e-NCF.",
                            "fiscalmente_valido": False,
                        },
                    )
                    return
                self.server.commercial_approvals.setdefault(approval_key, record)
            self._send_xml(200, ack_xml)
        except (ValueError, etree.XMLSyntaxError) as error:
            self._send_json(400, {"mensaje": str(error), "fiscalmente_valido": False})

    def _read_multipart_xml(self):
        content_type = self.headers.get("Content-Type", "")
        length = int(self.headers.get("Content-Length", "0"))
        if not content_type.casefold().startswith("multipart/form-data") or not 0 < length <= 10 * 1024 * 1024:
            raise ValueError("Envía un ACECF como multipart/form-data en el campo xml.")
        body = self.rfile.read(length)
        message = BytesParser(policy=default).parsebytes(
            b"MIME-Version: 1.0\r\nContent-Type: "
            + content_type.encode("ascii")
            + b"\r\n\r\n"
            + body
        )
        for part in message.iter_parts():
            if part.get_param("name", header="content-disposition") == "xml":
                content = part.get_payload(decode=True)
                if content:
                    return content
        raise ValueError("No se encontró el ACECF en el campo xml.")

    def _read_json(self):
        content_type = self.headers.get("Content-Type", "").split(";", 1)[0].strip().casefold()
        length = int(self.headers.get("Content-Length", "0"))
        if content_type != "application/json" or not 0 < length <= MAX_REQUEST_BYTES:
            raise ValueError("Envía un JSON pequeño con el campo rnc_comprador.")
        try:
            payload = json.loads(self.rfile.read(length))
        except (json.JSONDecodeError, UnicodeDecodeError) as error:
            raise ValueError("El cuerpo de la solicitud no es JSON válido.") from error
        if not isinstance(payload, dict):
            raise ValueError("El cuerpo JSON debe ser un objeto.")
        return payload

    def _send_json(self, status_code, payload):
        content = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(content)

    def _send_xml(self, status_code, content):
        self.send_response(status_code)
        self.send_header("Content-Type", "application/xml; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(content)

    def log_message(self, format_string, *args):
        return


def create_provider_mock_server(
    host="127.0.0.1",
    port=8091,
    receiver_url="http://frontend:8080",
    site_host="dgii.local",
    supplier_rnc=DEFAULT_SUPPLIER_RNC,
    p12_path="/data/provider-mock-00112226261.p12",
    password=DEFAULT_TEST_PASSWORD,
):
    _validate_local_receiver(receiver_url, site_host)
    p12, certificate = load_or_create_test_provider_identity(p12_path, supplier_rnc, password)
    server = ThreadingHTTPServer((host, port), ProviderMockHandler)
    server.daemon_threads = True
    server.receiver_url = receiver_url
    server.site_host = site_host
    server.supplier_rnc = normalize_tax_id(supplier_rnc)
    server.p12 = p12
    server.password = password
    server.certificate = certificate
    server.commercial_approvals = {}
    server.approvals_lock = Lock()
    return server


def main():
    host = os.environ.get("DGII_PROVIDER_MOCK_BIND", "127.0.0.1")
    port = int(os.environ.get("DGII_PROVIDER_MOCK_PORT", "8091"))
    receiver_url = os.environ.get("DGII_PROVIDER_RECEIVER_URL", "http://frontend:8080")
    site_host = os.environ.get("DGII_PROVIDER_SITE", "dgii.local")
    supplier_rnc = os.environ.get("DGII_PROVIDER_RNC", DEFAULT_SUPPLIER_RNC)
    p12_path = os.environ.get("DGII_PROVIDER_P12_PATH", "/data/provider-mock-00112226261.p12")
    password = os.environ.get("DGII_PROVIDER_P12_PASSWORD", DEFAULT_TEST_PASSWORD)
    server = create_provider_mock_server(
        host, port, receiver_url, site_host, supplier_rnc, p12_path, password
    )
    print(
        f"Simulador de proveedor local en {host}:{port}; RNC de prueba {server.supplier_rnc}; sin validez fiscal.",
        flush=True,
    )
    try:
        server.serve_forever()
    finally:
        server.server_close()


if __name__ == "__main__":
    main()