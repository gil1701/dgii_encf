import frappe
from frappe import _

from dgii_encf.dgii_encf.doctype.ecf_document.purchase_credit_note_utils import (
    PURCHASE_CREDIT_NOTE_MODIFICATION_CODES,
    prepare_purchase_credit_note_document,
    validate_own_purchase_ecf_source,
    validate_received_purchase_credit_note,
)
from dgii_encf.dgii_encf.doctype.ecf_settings.feature_control import ensure_electronic_invoicing_enabled
from dgii_encf.dgii_encf.inbound_services import (
    certificate_fingerprint,
    digest_xml,
    normalize_tax_id,
    parse_ecf_metadata,
)


@frappe.whitelist()
def get_purchase_invoice_credit_note_context(return_against):
    if not frappe.has_permission("Purchase Invoice", "read"):
        frappe.throw(_("No tienes permiso para consultar la factura de compra."), frappe.PermissionError)
    try:
        source_invoice, original_ecf = _get_own_purchase_ecf(return_against)
        source_invoice.check_permission("read")
        original_ecf.check_permission("read")
        validate_own_purchase_ecf_source(source_invoice, original_ecf)
        settings = frappe.get_cached_doc("ECF Settings", source_invoice.company)
        if original_ecf.dgii_environment != settings.environment:
            raise ValueError("El e-CF original pertenece a otro ambiente DGII; no puede generar una nota en este ambiente.")
    except ValueError as error:
        return {"eligible": False, "message": _(str(error))}
    except frappe.ValidationError as error:
        return {"eligible": False, "message": str(error)}
    return {"eligible": True, "modification_codes": list(PURCHASE_CREDIT_NOTE_MODIFICATION_CODES)}


@frappe.whitelist()
def make_purchase_credit_note_from_ecf41(source_name, target_doc=None):
    if not frappe.has_permission("Purchase Invoice", "create"):
        frappe.throw(_("No tienes permiso para crear devoluciones de compra."), frappe.PermissionError)
    source_invoice, original_ecf = _get_own_purchase_ecf(source_name)
    source_invoice.check_permission("read")
    original_ecf.check_permission("read")
    ensure_electronic_invoicing_enabled(source_invoice.company)
    try:
        validate_own_purchase_ecf_source(source_invoice, original_ecf)
    except ValueError as error:
        frappe.throw(_(str(error)), frappe.ValidationError)
    settings = frappe.get_cached_doc("ECF Settings", source_invoice.company)
    if original_ecf.dgii_environment != settings.environment:
        frappe.throw(
            _("El e-CF original pertenece a otro ambiente DGII; no se puede generar la nota en este ambiente."),
            frappe.ValidationError,
        )

    from erpnext.accounts.doctype.purchase_invoice.purchase_invoice import make_debit_note

    credit_note = make_debit_note(source_invoice.name, target_doc)
    return prepare_purchase_credit_note_document(
        credit_note,
        source_invoice.name,
        None,
        None,
    )


@frappe.whitelist()
def make_purchase_return_from_received_ecf(source_name, target_doc=None):
    if not frappe.has_permission("Purchase Invoice", "create"):
        frappe.throw(_("No tienes permiso para crear devoluciones de compra."), frappe.PermissionError)
    received = frappe.get_doc("ECF Received Document", source_name)
    received.check_permission("read")
    if received.purchase_invoice:
        frappe.throw(_("Este e-CF 34 ya está asociado a una factura de compra."), frappe.ValidationError)
    if frappe.db.exists(
        "Purchase Invoice",
        {"dgii_received_document": received.name, "docstatus": ["!=", 2]},
    ):
        frappe.throw(_("Ya existe una devolución de compra asociada a este e-CF recibido."), frappe.ValidationError)

    source_invoice, original_received, metadata = _get_received_credit_note_source(received)
    source_invoice.check_permission("read")
    original_received.check_permission("read")
    try:
        validate_received_purchase_credit_note(received, metadata, source_invoice, original_received)
    except ValueError as error:
        frappe.throw(_(str(error)), frappe.ValidationError)

    from erpnext.accounts.doctype.purchase_invoice.purchase_invoice import make_debit_note

    purchase_return = make_debit_note(source_invoice.name, target_doc)
    purchase_return.dgii_ecf_type = received.ecf_type
    purchase_return.dgii_encf = received.encf
    purchase_return.dgii_received_document = received.name
    purchase_return.dgii_generate_ecf_type = None
    purchase_return.dgii_generated_encf = None
    purchase_return.dgii_generated_modification_code = None
    purchase_return.dgii_generated_modification_reason = None
    purchase_return.bill_no = received.encf
    purchase_return.bill_date = _issue_date(received.issue_date)
    return purchase_return


def validate_received_purchase_credit_note_invoice(invoice):
    received = frappe.get_doc("ECF Received Document", invoice.dgii_received_document)
    source_invoice, original_received, metadata = _get_received_credit_note_source(received)
    if source_invoice.name != invoice.get("return_against"):
        frappe.throw(
            _("La devolución debe referenciar la factura original indicada dentro del e-CF 34 recibido."),
            frappe.ValidationError,
        )
    try:
        validate_received_purchase_credit_note(received, metadata, source_invoice, original_received)
    except ValueError as error:
        frappe.throw(_(str(error)), frappe.ValidationError)
    return received


def _get_own_purchase_ecf(source_name):
    source_invoice = frappe.get_doc("Purchase Invoice", source_name)
    documents = frappe.get_all(
        "ECF Document",
        filters={"purchase_invoice": source_invoice.name},
        fields=["name"],
        limit_page_length=2,
    )
    if len(documents) != 1:
        frappe.throw(
            _("La factura de compra debe tener un único e-CF propio para preparar la nota de crédito."),
            frappe.ValidationError,
        )
    return source_invoice, frappe.get_doc("ECF Document", documents[0].name)


def _get_received_credit_note_source(received):
    from dgii_encf.dgii_encf.doctype.ecf_document.ecf_document import _private_file_content
    from dgii_encf.dgii_encf.doctype.ecf_document.schema_validation import validate_ecf_xml
    from dgii_encf.dgii_encf.doctype.ecf_document.signing import verify_xml_signature
    from dgii_encf.dgii_encf.doctype.ecf_received_document.approval import parse_ecf_issue_date

    if not received.document_xml or not received.xml_sha256:
        frappe.throw(_("El e-CF 34 no conserva un XML original verificable."), frappe.ValidationError)
    settings = frappe.get_cached_doc("ECF Settings", received.company)
    if (
        not received.dgii_ecf_status_checked_at
        or received.dgii_ecf_status_environment != settings.environment
        or received.dgii_ecf_status not in {"Aceptado", "Aceptado condicional"}
    ):
        frappe.throw(
            _("Consulta y confirma en el mismo ambiente el estado DGII del e-CF 34 antes de preparar la devolución."),
            frappe.ValidationError,
        )

    source_xml = _private_file_content(received.document_xml)
    if digest_xml(source_xml) != received.xml_sha256:
        frappe.throw(_("El XML recibido cambió desde su recepción."), frappe.ValidationError)
    try:
        company_tax_id = frappe.db.get_value("Company", received.company, "tax_id")
        validate_ecf_xml(
            source_xml,
            received.ecf_type,
            received.encf,
            expected_rnc_emisor=normalize_tax_id(received.rnc_emisor),
            expected_rnc_comprador=normalize_tax_id(company_tax_id),
            expected_issue_date=parse_ecf_issue_date(received.issue_date).strftime("%d-%m-%Y"),
            expected_total=received.total,
        )
        sender_certificate = verify_xml_signature(source_xml)
        if certificate_fingerprint(sender_certificate) != received.signature_fingerprint:
            raise ValueError("El certificado del e-CF 34 no coincide con la huella registrada al recibirlo.")
        metadata = parse_ecf_metadata(source_xml)
    except ValueError as error:
        frappe.throw(_(str(error)), frappe.ValidationError)

    candidates = frappe.get_all(
        "Purchase Invoice",
        filters={
            "company": received.company,
            "dgii_encf": metadata["modified_encf"],
            "dgii_ecf_type": metadata["modified_ecf_type"],
            "docstatus": 1,
            "is_return": 0,
        },
        fields=["name"],
        limit_page_length=2,
    )
    if len(candidates) != 1:
        frappe.throw(
            _("La referencia del e-CF 34 no identifica una única factura de compra enviada de este proveedor."),
            frappe.ValidationError,
        )
    source_invoice = frappe.get_doc("Purchase Invoice", candidates[0].name)
    supplier_tax_id = frappe.db.get_value("Supplier", source_invoice.supplier, "tax_id")
    if normalize_tax_id(supplier_tax_id) != normalize_tax_id(received.rnc_emisor):
        frappe.throw(_("El RNC emisor del e-CF 34 no coincide con el proveedor de la factura original."), frappe.ValidationError)
    if not source_invoice.dgii_received_document:
        frappe.throw(_("La factura original no está enlazada a su e-CF recibido."), frappe.ValidationError)
    original_received = frappe.get_doc("ECF Received Document", source_invoice.dgii_received_document)
    if original_received.dgii_ecf_status_environment != settings.environment:
        frappe.throw(_("El e-CF original pertenece a otro ambiente DGII."), frappe.ValidationError)
    return source_invoice, original_received, metadata


def _issue_date(value):
    from dgii_encf.dgii_encf.doctype.ecf_received_document.approval import parse_ecf_issue_date

    return parse_ecf_issue_date(value).date()