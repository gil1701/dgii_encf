import ipaddress
import socket
from urllib.parse import urlsplit


APPROVAL_ENDPOINT_PATH = "/fe/aprobacioncomercial/api/ecf"
LOCAL_APPROVAL_HOSTS = {"localhost", "127.0.0.1", "::1", "ecf-provider-mock"}
LOCAL_SIMULATOR_PORT = 8091


def get_supplier_approval_endpoint(value, environment):
    value = str(value or "").strip()
    if not value:
        return None

    parsed = urlsplit(value)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("La URL de aprobación del proveedor debe ser HTTP(S) y no incluir credenciales.")
    if parsed.query or parsed.fragment:
        raise ValueError("La URL de aprobación del proveedor no debe incluir query ni fragmento.")
    try:
        port = parsed.port
    except ValueError as error:
        raise ValueError("El puerto de la URL de aprobación del proveedor no es válido.") from error

    path = parsed.path.rstrip("/")
    path_lower = path.casefold()
    if "\\" in path or (path and any(segment in {"", ".", ".."} for segment in path.lstrip("/").split("/"))):
        raise ValueError(
            f"La ruta de aprobación del proveedor no es válida. Usa el host base del directorio DGII o {APPROVAL_ENDPOINT_PATH}."
        )
    has_full_approval_path = path_lower.endswith(APPROVAL_ENDPOINT_PATH)
    if path and not has_full_approval_path and ("/fe/" in path_lower or path_lower.endswith("/fe")):
        raise ValueError(
            f"Usa el host base del directorio DGII o la ruta estándar {APPROVAL_ENDPOINT_PATH}."
        )

    hostname = parsed.hostname.casefold()
    local_simulator = (
        environment == "Local/Personalizado"
        and hostname in LOCAL_APPROVAL_HOSTS
        and port == LOCAL_SIMULATOR_PORT
    )
    test_provider_mock = (
        environment == "TesteCF"
        and hostname == "ecf-provider-mock"
        and port == LOCAL_SIMULATOR_PORT
    )
    if parsed.scheme == "http" and not (local_simulator or test_provider_mock):
        raise ValueError(
            "Solo se permite HTTP para el simulador local; los servicios de proveedores deben usar HTTPS."
        )
    if parsed.scheme == "http" and path and path_lower != APPROVAL_ENDPOINT_PATH:
        raise ValueError(
            f"Usa el host base del directorio DGII o la ruta estándar {APPROVAL_ENDPOINT_PATH}."
        )

    if environment != "Local/Personalizado" and not test_provider_mock:
        try:
            addresses = {
                ipaddress.ip_address(result[4][0])
                for result in socket.getaddrinfo(hostname, port or 443, type=socket.SOCK_STREAM)
            }
        except (OSError, ValueError) as error:
            raise ValueError("No se pudo resolver el host público del endpoint de aprobación del proveedor.") from error
        if not addresses or any(not address.is_global for address in addresses):
            raise ValueError("El endpoint del proveedor debe resolver únicamente a direcciones públicas.")

    return value.rstrip("/") + ("" if has_full_approval_path else APPROVAL_ENDPOINT_PATH)