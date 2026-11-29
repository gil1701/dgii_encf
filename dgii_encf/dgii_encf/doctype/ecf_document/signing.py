import base64
import copy
import re
from datetime import datetime, timezone

from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.hazmat.primitives.asymmetric import rsa
from lxml import etree
from signxml import XMLSigner, XMLVerifier, methods


DSIG_NAMESPACE = "http://www.w3.org/2000/09/xmldsig#"
SIGNATURE_TAG = f"{{{DSIG_NAMESPACE}}}Signature"
PKCS12_LOAD_ERROR = (
    "No se pudo descifrar el certificado PKCS#12. Verifica que el archivo .p12/.pfx sea válido y esté completo, "
    "y que la contraseña sea exacta. La librería no puede distinguir de forma fiable entre una contraseña "
    "incorrecta, un archivo dañado o un cifrado no compatible."
)


def sign_xml(xml_content, p12_content, password):
    """Sign an XML document with the private key in a PKCS#12 certificate."""
    if isinstance(xml_content, str):
        xml_content = xml_content.encode("utf-8")
    private_key, certificate, certificate_chain = _load_pkcs12(p12_content, password)
    if private_key is None or certificate is None:
        raise ValueError("El PKCS#12 debe contener una llave privada y un certificado X.509.")
    if not isinstance(private_key, rsa.RSAPrivateKey) or not isinstance(certificate.public_key(), rsa.RSAPublicKey):
        raise ValueError("El certificado de firma DGII debe utilizar una llave RSA.")
    now = datetime.now(timezone.utc)
    if now < certificate.not_valid_before_utc or now > certificate.not_valid_after_utc:
        raise ValueError("El certificado de firma no está vigente en la fecha actual.")

    parser = etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        load_dtd=False,
        huge_tree=False,
        remove_blank_text=True,
    )
    try:
        root = etree.fromstring(xml_content, parser)
    except etree.XMLSyntaxError as error:
        raise ValueError(f"No se puede firmar un XML inválido: {error.msg}.") from error
    if root.getroottree().docinfo.doctype:
        raise ValueError("El XML no puede incluir una declaración DOCTYPE.")
    if root.find(f".//{SIGNATURE_TAG}") is not None:
        raise ValueError("El XML ya contiene una firma XMLDSig; no se firmará dos veces.")

    cert_pem = certificate.public_bytes(serialization.Encoding.PEM)
    if certificate_chain:
        cert_pem += b"".join(
            item.public_bytes(serialization.Encoding.PEM) for item in certificate_chain
        )
    key_pem = private_key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    signer = XMLSigner(
        method=methods.enveloped,
        signature_algorithm="rsa-sha256",
        digest_algorithm="sha256",
        c14n_algorithm="http://www.w3.org/TR/2001/REC-xml-c14n-20010315",
    )
    signed_root = signer.sign(root, key=key_pem, cert=cert_pem)
    return etree.tostring(signed_root, encoding="UTF-8", xml_declaration=True)


def verify_xml_signature(xml_content, expected_certificate=None):
    """Verify XMLDSig cryptographically and optionally pin the signing certificate."""
    if isinstance(xml_content, str):
        xml_content = xml_content.encode("utf-8")
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False)
    try:
        root = etree.fromstring(xml_content, parser)
    except (TypeError, etree.XMLSyntaxError) as error:
        raise ValueError("El XML firmado no es válido.") from error
    if root.getroottree().docinfo.doctype:
        raise ValueError("El XML no puede incluir una declaración DOCTYPE.")

    signature = root.find(f".//{SIGNATURE_TAG}")
    if signature is None:
        raise ValueError("El XML no contiene una firma XMLDSig.")
    reference = signature.find(f"./{{{DSIG_NAMESPACE}}}SignedInfo/{{{DSIG_NAMESPACE}}}Reference")
    signature_method_element = signature.find(
        f"./{{{DSIG_NAMESPACE}}}SignedInfo/{{{DSIG_NAMESPACE}}}SignatureMethod"
    )
    digest_method_element = signature.find(
        f"./{{{DSIG_NAMESPACE}}}SignedInfo/{{{DSIG_NAMESPACE}}}Reference/{{{DSIG_NAMESPACE}}}DigestMethod"
    )
    signature_method = signature_method_element.get("Algorithm") if signature_method_element is not None else None
    digest_method = digest_method_element.get("Algorithm") if digest_method_element is not None else None
    if reference is None or reference.get("URI") != "":
        raise ValueError("La firma DGII debe referenciar el documento XML completo (URI vacío).")
    if signature_method != "http://www.w3.org/2001/04/xmldsig-more#rsa-sha256":
        raise ValueError("La firma XMLDSig debe utilizar RSA-SHA256.")
    if digest_method != "http://www.w3.org/2001/04/xmlenc#sha256":
        raise ValueError("La firma XMLDSig debe utilizar SHA-256 para el digest.")

    embedded_certificate = signature.findtext(
        f".//{{{DSIG_NAMESPACE}}}X509Certificate"
    )
    if not embedded_certificate:
        raise ValueError("La firma XMLDSig debe incluir el certificado X.509 del firmante.")
    try:
        embedded_der = base64.b64decode("".join(embedded_certificate.split()), validate=True)
        certificate = x509.load_der_x509_certificate(embedded_der)
        embedded_pem = certificate.public_bytes(serialization.Encoding.PEM)
        if expected_certificate is not None:
            expected = _load_certificate(expected_certificate)
            if expected.fingerprint(hashes.SHA256()) != certificate.fingerprint(hashes.SHA256()):
                raise ValueError("El certificado de la firma no coincide con el configurado para la empresa.")
        try:
            XMLVerifier().verify(copy.deepcopy(root), x509_cert=embedded_pem)
        except Exception as original_error:
            normalized_root = copy.deepcopy(root)
            if not _remove_formatting_whitespace_outside_signature(normalized_root):
                raise ValueError("La firma XMLDSig no es criptográficamente válida.") from original_error
            try:
                XMLVerifier().verify(normalized_root, x509_cert=embedded_pem)
            except Exception as error:
                raise ValueError("La firma XMLDSig no es criptográficamente válida.") from error
    except ValueError:
        raise
    except Exception as error:
        raise ValueError("La firma XMLDSig no es criptográficamente válida.") from error
    return certificate


def _remove_formatting_whitespace_outside_signature(root):
    signature = root.find(f".//{SIGNATURE_TAG}")
    if signature is None:
        return False

    signature_elements = set(signature.iter())
    changed = False
    for element in root.iter():
        if element in signature_elements:
            continue
        if element.text and element.text.isspace():
            element.text = None
            changed = True
        for child in element:
            if child.tail and child.tail.isspace():
                child.tail = None
                changed = True
    return changed


def load_pkcs12_certificate(p12_content, password):
    """Return the PEM leaf certificate without exposing or persisting its private key."""
    _, certificate, _ = _load_pkcs12(p12_content, password)
    if certificate is None:
        raise ValueError("El PKCS#12 no contiene un certificado X.509.")
    return certificate.public_bytes(serialization.Encoding.PEM)


def _load_pkcs12(p12_content, password):
    try:
        return pkcs12.load_key_and_certificates(p12_content, _password_bytes(password))
    except (ValueError, TypeError) as error:
        raise ValueError(PKCS12_LOAD_ERROR) from error


def get_security_code(xml_content):
    """Return the first six Base64 characters from the XMLDSig SignatureValue."""
    if isinstance(xml_content, str):
        xml_content = xml_content.encode("utf-8")
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False)
    try:
        root = etree.fromstring(xml_content, parser)
    except (TypeError, etree.XMLSyntaxError) as error:
        raise ValueError("El XML firmado no es válido para calcular el código de seguridad.") from error
    signature_value = root.findtext(f".//{{{DSIG_NAMESPACE}}}SignatureValue")
    if not signature_value:
        raise ValueError("No se encontró SignatureValue para calcular el código de seguridad.")
    signature_value = "".join(signature_value.split())
    if len(signature_value) < 6 or not re.fullmatch(r"[A-Za-z0-9+/]+={0,2}", signature_value):
        raise ValueError("El SignatureValue no contiene un valor Base64 válido para el código de seguridad.")
    return signature_value[:6]


def _password_bytes(password):
    if password is None:
        return None
    return password.encode("utf-8") if isinstance(password, str) else password


def _load_certificate(value):
    if isinstance(value, x509.Certificate):
        return value
    if isinstance(value, str):
        value = value.encode("utf-8")
    try:
        return x509.load_pem_x509_certificate(value)
    except ValueError:
        return x509.load_der_x509_certificate(value)

