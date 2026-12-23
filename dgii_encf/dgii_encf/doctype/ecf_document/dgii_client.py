from datetime import datetime, timedelta, timezone
import json
import os
import re
from threading import local

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from lxml import etree

from dgii_encf.dgii_encf.doctype.ecf_document.signing import sign_xml, verify_xml_signature
from dgii_encf.dgii_encf.doctype.ecf_document.recipient_directory import (
    RECIPIENT_AUTH_SEED_PATH,
    RECIPIENT_AUTH_VALIDATE_PATH,
    RECIPIENT_RECEPTION_PATH,
    build_recipient_service_url,
    normalize_directory_entry,
    normalize_rnc,
    validate_arecf_response,
)


HTTP_POOL_CONNECTIONS = 4
HTTP_POOL_MAXSIZE = 8
_HTTP_SESSION_STATE = local()


def get_http_session():
    """Return a per-worker-thread keep-alive session with retries disabled."""
    session = getattr(_HTTP_SESSION_STATE, "session", None)
    if session is None:
        session = requests.Session()
        adapter = HTTPAdapter(
            pool_connections=HTTP_POOL_CONNECTIONS,
            pool_maxsize=HTTP_POOL_MAXSIZE,
            max_retries=Retry(total=0, connect=0, read=0, redirect=0, status=0),
            pool_block=True,
        )
        session.mount("http://", adapter)
        session.mount("https://", adapter)
        _HTTP_SESSION_STATE.session = session
    return session


class SubmissionUncertainError(ValueError):
    """The request may have been accepted but DGII returned no usable receipt."""

    def __init__(self, message, response_data=None):
        super().__init__(message)
        self.response_data = response_data or {}


class DGIIAPIError(ValueError):
    """DGII returned an HTTP error response with a structured payload."""

    def __init__(self, message, response_data=None):
        super().__init__(message)
        self.response_data = response_data or {}


class DGIIClient:
    """Small REST client for DGII authentication, reception and e-CF status queries."""

    def __init__(
        self,
        urls,
        p12_content,
        password,
        timeout=30,
        token=None,
        token_expires_at=None,
        on_authentication=None,
        rate_limiter=None,
    ):
        self.urls = urls
        self.p12_content = p12_content
        self.password = password
        self.timeout = int(timeout)
        self._token = str(token) if token_is_valid(token, token_expires_at) else None
        self._token_expires_at = token_expires_at
        self.on_authentication = on_authentication
        self.rate_limiter = rate_limiter

    @property
    def session(self):
        return get_http_session()

    def authenticate(self):
        seed_url = self._required_url("seed_url")
        validation_url = self._required_url("validate_seed_url")
        return self._authenticate(seed_url, validation_url, persist_authentication=True)

    def authenticate_recipient(self, authentication_base_url):
        seed_url = build_recipient_service_url(authentication_base_url, RECIPIENT_AUTH_SEED_PATH)
        validation_url = build_recipient_service_url(authentication_base_url, RECIPIENT_AUTH_VALIDATE_PATH)
        return self._authenticate(
            seed_url,
            validation_url,
            persist_authentication=False,
            allow_redirects=False,
        )

    def _authenticate(self, seed_url, validation_url, persist_authentication, allow_redirects=True):
        self._rate_limit(seed_url)
        response = self.session.get(
            seed_url,
            headers={"Accept": "application/xml"},
            timeout=self.timeout,
            allow_redirects=allow_redirects,
        )
        _raise_for_status(response)
        _validate_seed_response(response.content)
        signed_seed = sign_xml(response.content, self.p12_content, self.password)
        verify_xml_signature(signed_seed)
        self._rate_limit(validation_url)
        response = self.session.post(
            validation_url,
            files={"xml": ("semilla.xml", signed_seed, "text/xml")},
            headers={"Accept": "application/json"},
            timeout=self.timeout,
            allow_redirects=allow_redirects,
        )
        _raise_for_status(response)
        result = _response_data(response)
        token = _get_case_insensitive(result, "token")
        if not token:
            raise ValueError("DGII no devolvió un token válido al validar la semilla.")
        self._token = str(token)
        self._token_expires_at = _get_case_insensitive(result, "expira")
        if persist_authentication and self.on_authentication:
            self.on_authentication(result)
        return result

    def query_recipient_directory(self, directory_url, rnc):
        rnc = normalize_rnc(rnc)
        if not re.fullmatch(r"\d{9}|\d{11}", rnc):
            raise ValueError("El RNC comprador debe contener 9 u 11 dígitos para consultar el directorio DGII.")
        token = self._get_token()
        self._rate_limit(directory_url)
        response = self.session.get(
            directory_url,
            params={"RNC": rnc},
            headers={"Accept": "application/json", "Authorization": f"Bearer {token}"},
            timeout=self.timeout,
            allow_redirects=False,
        )
        if response.status_code == 204:
            return None
        _raise_for_status(response)
        try:
            payload = response.json()
        except (ValueError, json.JSONDecodeError) as error:
            raise ValueError("La consulta del directorio DGII no devolvió JSON válido.") from error
        return normalize_directory_entry(payload, rnc)

    def deliver_ecf_to_recipient(
        self,
        directory_entry,
        xml_content,
        filename,
        issuer_rnc,
        buyer_rnc,
        encf,
        on_delivery_start=None,
    ):
        if not re.fullmatch(r"\d{9,11}E\d{12}\.xml", os.path.basename(filename), re.IGNORECASE):
            raise ValueError("El nombre del XML e-CF debe seguir el formato RNC+e-NCF.xml de DGII.")
        if normalize_rnc(directory_entry.get("rnc")) != normalize_rnc(buyer_rnc):
            raise ValueError("El RNC del directorio DGII no coincide con el comprador del e-CF.")
        if not os.path.basename(filename).upper().startswith(f"{normalize_rnc(issuer_rnc)}E"):
            raise ValueError("El nombre del XML no corresponde al RNC emisor del e-CF.")
        if not os.path.basename(filename).upper().endswith(f"{str(encf or '').upper()}.XML"):
            raise ValueError("El nombre del XML no corresponde al e-NCF que se va a entregar.")
        endpoint = build_recipient_service_url(
            directory_entry.get("reception_url"), RECIPIENT_RECEPTION_PATH
        )
        headers = {"Accept": "application/xml"}
        authentication_url = directory_entry.get("authentication_url")
        if authentication_url:
            self.authenticate_recipient(authentication_url)
            headers["Authorization"] = f"Bearer {self._token}"

        self._rate_limit(endpoint)
        if on_delivery_start:
            on_delivery_start()
        response = self.session.post(
            endpoint,
            files={"xml": (os.path.basename(filename), xml_content, "text/xml")},
            headers=headers,
            timeout=self.timeout,
            allow_redirects=False,
        )
        _raise_for_status(response)
        acknowledgement = validate_arecf_response(response.content, issuer_rnc, buyer_rnc, encf)
        return {"acknowledgement": acknowledgement, "xml_content": response.content}

    def submit_xml(self, xml_content, filename, rfce=False, token=None):
        endpoint_key = "receive_rfce_url" if rfce else "receive_ecf_url"
        endpoint = self._required_url(endpoint_key)
        if not re.fullmatch(r"\d{9,11}E\d{12}\.xml", os.path.basename(filename), re.IGNORECASE):
            raise ValueError("El nombre del XML debe seguir el formato RNC+e-NCF.xml de DGII.")
        token = token or self._get_token()
        self._rate_limit(endpoint)
        response = self.session.post(
            endpoint,
            files={"xml": (os.path.basename(filename), xml_content, "text/xml")},
            headers={"Accept": "application/json", "Authorization": f"Bearer {token}"},
            timeout=self.timeout,
        )
        _raise_for_status(response)
        result = _response_data(response)
        if rfce:
            if not _get_case_insensitive(result, "estado"):
                raise SubmissionUncertainError(
                    "DGII no devolvió un estado síncrono utilizable para el RFCE.", response_data=result
                )
            return result
        track_id = _get_case_insensitive(result, "trackId")
        error_message = _get_case_insensitive(result, "error")
        if error_message:
            message = _get_case_insensitive(result, "mensaje") or error_message
            raise DGIIAPIError(f"DGII no aceptó la recepción del archivo: {message}", response_data=result)
        if not track_id:
            raise SubmissionUncertainError(
                "DGII no devolvió TrackId; verifica el e-NCF antes de reintentar.", response_data=result
            )
        return result

    def submit_commercial_approval(self, xml_content, filename):
        endpoint = self._required_url("commercial_approval_url")
        if not re.fullmatch(r"\d{9,11}E\d{12}\.xml", os.path.basename(filename), re.IGNORECASE):
            raise ValueError("El nombre del ACECF debe seguir el formato RNCComprador+e-NCF.xml de DGII.")
        token = self._get_token()
        self._rate_limit(endpoint)
        response = self.session.post(
            endpoint,
            files={"xml": (os.path.basename(filename), xml_content, "text/xml")},
            headers={"Accept": "application/json", "Authorization": f"Bearer {token}"},
            timeout=self.timeout,
        )
        _raise_for_status(response)
        return _response_data(response)

    def submit_anecf(self, endpoint, xml_content, filename, token=None):
        endpoint = str(endpoint or "").strip()
        if not endpoint:
            raise ValueError("Configura la URL oficial de anulación de e-NCF en Configuración e-CF.")
        token = token or self._get_token()
        self._rate_limit(endpoint)
        response = self.session.post(
            endpoint,
            files={"xml": (os.path.basename(filename), xml_content, "text/xml")},
            headers={"Accept": "application/json", "Authorization": f"Bearer {token}"},
            timeout=self.timeout,
            allow_redirects=False,
        )
        _raise_for_status(response)
        return _response_data(response)

    def query_status(self, track_id):
        endpoint = self._required_url("status_url")
        if not track_id:
            raise ValueError("Se requiere el TrackId devuelto por DGII para consultar el resultado.")
        token = self._get_token()
        self._rate_limit(endpoint)
        response = self.session.get(
            endpoint,
            params={"TrackId": track_id},
            headers={"Accept": "application/json", "Authorization": f"Bearer {token}"},
            timeout=self.timeout,
        )
        _raise_for_status(response)
        return _response_data(response)

    def query_ecf_status(self, rnc_emisor, encf, rnc_comprador, security_code):
        endpoint = self._required_url("ecf_status_url")
        rnc_emisor = str(rnc_emisor or "").strip()
        encf = str(encf or "").strip()
        rnc_comprador = str(rnc_comprador or "").strip()
        security_code = str(security_code or "").strip()
        if not re.fullmatch(r"\d{9}|\d{11}", rnc_emisor):
            raise ValueError("El RNC emisor requerido para consultar el e-CF no es válido.")
        if not re.fullmatch(r"E\d{12}", encf, re.IGNORECASE):
            raise ValueError("El e-NCF requerido para consultar el e-CF no es válido.")
        if rnc_comprador and not re.fullmatch(r"\d{9}|\d{11}", rnc_comprador):
            raise ValueError("El RNC comprador requerido para consultar el e-CF no es válido.")
        if not re.fullmatch(r"[A-Za-z0-9+/]{6}", security_code):
            raise ValueError("El código de seguridad del e-CF debe contener seis caracteres Base64.")

        params = {
            "rncemisor": rnc_emisor,
            "ncfelectronico": encf,
            "codigoseguridad": security_code,
        }
        if rnc_comprador:
            params["rnccomprador"] = rnc_comprador
        token = self._get_token()
        self._rate_limit(endpoint)
        response = self.session.get(
            endpoint,
            params=params,
            headers={"Accept": "application/json", "Authorization": f"Bearer {token}"},
            timeout=self.timeout,
        )
        _raise_for_status(response)
        return _response_data(response)

    def query_track_ids(self, rnc_emisor, encf):
        endpoint = self._required_url("track_ids_url")
        rnc_emisor = re.sub(r"\D", "", str(rnc_emisor or ""))
        encf = str(encf or "").strip().upper()
        if not re.fullmatch(r"\d{9}|\d{11}", rnc_emisor):
            raise ValueError("El RNC emisor requerido para consultar TrackIds no es válido.")
        if not re.fullmatch(r"E\d{12}", encf):
            raise ValueError("El e-NCF requerido para consultar TrackIds no es válido.")

        token = self._get_token()
        self._rate_limit(endpoint)
        response = self.session.get(
            endpoint,
            params={"RncEmisor": rnc_emisor, "Encf": encf},
            headers={"Accept": "application/json", "Authorization": f"Bearer {token}"},
            timeout=self.timeout,
            allow_redirects=False,
        )
        _raise_for_status(response)
        return _response_data(response)

    def _required_url(self, key):
        value = str(self.urls.get(key) or "").strip()
        if not value:
            raise ValueError(f"Configura la URL {key} en Configuración e-CF.")
        return value

    def _get_token(self):
        if not token_is_valid(self._token, self._token_expires_at):
            self.authenticate()
        return self._token

    def ensure_authenticated(self):
        return self._get_token()

    def _rate_limit(self, endpoint):
        if callable(self.rate_limiter):
            self.rate_limiter(endpoint)


def _response_data(response):
    try:
        data = response.json()
        if isinstance(data, dict):
            return data
    except (ValueError, json.JSONDecodeError):
        pass
    try:
        root = etree.fromstring(response.content, etree.XMLParser(resolve_entities=False, no_network=True))
    except etree.XMLSyntaxError as error:
        raise ValueError("La respuesta de DGII no es JSON ni XML válido.") from error
    return {etree.QName(element).localname: element.text or "" for element in root.iter() if element is not root}


def _raise_for_status(response):
    try:
        response.raise_for_status()
    except requests.exceptions.HTTPError as error:
        result = _error_response_data(response)
        result["http_status"] = response.status_code
        detail = next(
            (
                _get_case_insensitive(result, key)
                for key in ("mensaje", "error", "errors", "detail", "message", "title", "response")
                if _get_case_insensitive(result, key)
            ),
            None,
        )
        detail = _format_error_detail(detail)
        message = f"DGII respondió HTTP {response.status_code}"
        if detail:
            message = f"{message}: {detail}"
        else:
            message = f"{message}: {error}"
        raise DGIIAPIError(message, response_data=result) from error


def _error_response_data(response):
    try:
        return _response_data(response)
    except ValueError:
        content_type = response.headers.get("Content-Type", "")
        if re.search(r"charset\s*=", content_type, re.IGNORECASE):
            body = response.text or ""
        else:
            body = response.content.decode("utf-8", errors="replace")
        body = body.strip()
        return {"response": body[:2000]} if body else {}


def _format_error_detail(value):
    if isinstance(value, dict):
        return "; ".join(
            f"{key}: {_format_error_detail(detail)}" for key, detail in value.items() if detail
        )
    if isinstance(value, list):
        return "; ".join(_format_error_detail(item) for item in value if item)
    return str(value).strip() if value is not None else ""


def _get_case_insensitive(mapping, key):
    for candidate, value in mapping.items():
        if str(candidate).casefold() == key.casefold():
            return value
    return None


def sanitize_dgii_response(value):
    """Remove credentials from DGII payloads before they are stored or shown."""
    sensitive_keys = {"token", "accesstoken", "refreshtoken", "authorization", "password", "secret"}
    if isinstance(value, dict):
        return {
            key: "[REDACTADO]" if str(key).replace("_", "").casefold() in sensitive_keys else sanitize_dgii_response(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [sanitize_dgii_response(item) for item in value]
    return value


def token_is_valid(token, expires_at, now=None):
    if not token or not expires_at:
        return False
    try:
        expiry = expires_at if isinstance(expires_at, datetime) else datetime.fromisoformat(str(expires_at).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return False
    if expiry.tzinfo is None:
        expiry = expiry.replace(tzinfo=timezone.utc)
    current_time = now or datetime.now(timezone.utc)
    if current_time.tzinfo is None:
        current_time = current_time.replace(tzinfo=timezone.utc)
    return expiry > current_time + timedelta(seconds=30)


def _validate_seed_response(content):
    try:
        root = etree.fromstring(
            content,
            etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False),
        )
    except etree.XMLSyntaxError as error:
        raise ValueError("El servicio DGII no devolvió un XML de semilla válido.") from error
    if root.getroottree().docinfo.doctype:
        raise ValueError("La semilla de autenticación no puede incluir una declaración DOCTYPE.")
    if etree.QName(root).localname != "SemillaModel":
        raise ValueError("La respuesta de autenticación no tiene la raíz SemillaModel.")
    children = {etree.QName(child).localname: (child.text or "").strip() for child in root}
    if not children.get("valor") or not children.get("fecha"):
        raise ValueError("La semilla DGII debe contener los elementos valor y fecha.")
    try:
        datetime.fromisoformat(children["fecha"].replace("Z", "+00:00"))
    except ValueError as error:
        raise ValueError("La fecha de la semilla DGII no tiene formato ISO dateTime.") from error