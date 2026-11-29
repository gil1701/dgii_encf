from decimal import Decimal

import frappe
from frappe import _
from frappe.utils import now, today

from dgii_encf.dgii_encf.doctype.ecf_document.validation import (
    can_reuse_amended_ecf,
    generate_encf,
    validate_ecf41_supplier_registration,
    validate_ecf_type,
    validate_sales_invoice_ecf_type,
)


def validate_sales_invoice_ecf(invoice, method=None):
    try:
        validate_sales_invoice_ecf_type(
            invoice.get("dgii_ecf_type"),
            invoice.get("is_return"),
            invoice.get("is_debit_note"),
        )
    except ValueError as error:
        frappe.throw(_(str(error)), frappe.ValidationError)


def generate_ecf_for_sales_invoice(invoice, method=None):
    validate_sales_invoice_ecf(invoice, method)
    return _generate_ecf_for_source(
        invoice,
        source_doctype="Sales Invoice",
        type_field="dgii_ecf_type",
        encf_field="dgii_encf",
        source_field="sales_invoice",
        allowed_types={"31", "32", "33", "34", "44", "45", "46"},
    )


def generate_ecf_for_purchase_invoice(invoice, method=None):
    return _generate_ecf_for_source(
        invoice,
        source_doctype="Purchase Invoice",
        type_field="dgii_generate_ecf_type",
        encf_field="dgii_generated_encf",
        source_field="purchase_invoice",
        allowed_types={"41", "47"},
    )


def generate_ecf_for_minor_expense(expense, method=None):
    return _generate_ecf_for_source(
        expense,
        source_doctype="ECF Minor Expense",
        type_field="dgii_ecf_type",
        encf_field="dgii_encf",
        source_field="minor_expense",
        allowed_types={"43"},
    )


def _generate_ecf_for_source(source, source_doctype, type_field, encf_field, source_field, allowed_types):
    """Reserve an authorized e-NCF and create its draft record on source submit."""
    ecf_type = source.get(type_field)
    if not ecf_type:
        return

    try:
        ecf_type = validate_ecf_type(ecf_type)
    except ValueError as error:
        frappe.throw(_(str(error)), frappe.ValidationError)
    if ecf_type not in allowed_types:
        frappe.throw(
            _("El tipo de e-CF {0} no puede emitirse desde {1}.").format(ecf_type, source_doctype),
            frappe.ValidationError,
        )

    buyer_rnc, buyer_name = _source_buyer(source, source_doctype)
    if ecf_type == "41":
        supplier_not_registered = frappe.db.get_value("Supplier", source.supplier, "dgii_not_registered")
        try:
            validate_ecf41_supplier_registration(supplier_not_registered)
        except ValueError as error:
            frappe.throw(_(str(error)), frappe.ValidationError)
        if not buyer_rnc or not buyer_name:
            frappe.throw(
                _("El e-CF 41 requiere la cédula/RNC (9 u 11 dígitos) y el nombre del proveedor informal."),
                frappe.ValidationError,
            )

    frappe.db.sql(f"SELECT name FROM `tab{source_doctype}` WHERE name = %s FOR UPDATE", (source.name,))
    existing = frappe.db.get_value(
        "ECF Document",
        {source_field: source.name},
        ["ecf_type", "encf"],
        as_dict=True,
    )
    if existing:
        if existing.ecf_type != ecf_type:
            frappe.throw(_("El documento ya tiene un e-CF de otro tipo asociado."), frappe.ValidationError)
        source.db_set(encf_field, existing.encf, update_modified=False)
        return

    amended_from = source.get("amended_from")
    if amended_from:
        frappe.db.sql(f"SELECT name FROM `tab{source_doctype}` WHERE name = %s FOR UPDATE", (amended_from,))
        amended_ecf = frappe.db.get_value(
            "ECF Document",
            {source_field: amended_from},
            [
                "name",
                "ecf_type",
                "encf",
                "signed_xml",
                "submission_xml",
                "dgii_status",
                "track_id",
                "sequence_usage_status",
            ],
            as_dict=True,
        )
        try:
            reuse_reserved_number = can_reuse_amended_ecf(amended_ecf, ecf_type)
        except ValueError as error:
            frappe.throw(_(str(error)), frappe.ValidationError)
        if reuse_reserved_number:
            ecf_document = _reassign_amended_ecf(
                amended_ecf,
                source,
                source_field,
                encf_field,
                buyer_rnc,
                buyer_name,
                ecf_type,
            )
            _generate_xml_if_configured(ecf_document, ecf_type, source.company)
            return

    sequence = _reserve_sequence_number(source.company, ecf_type)
    encf = generate_encf(ecf_type, sequence.next_number)
    if ecf_type in {"46", "47"}:
        buyer_rnc = ""
    grand_total = _source_total(source, source_doctype)
    if ecf_type == "34":
        grand_total = abs(grand_total)

    document_values = {
        "doctype": "ECF Document",
        "company": source.company,
        source_field: source.name,
        "ecf_type": ecf_type,
        "encf": encf,
        "ecf_sequence": sequence.name,
        "sequence_expiry_date": sequence.expiry_date,
        "issue_date": source.get("posting_date") or source.get("transaction_date") or today(),
        "buyer_rnc": buyer_rnc,
        "buyer_name": buyer_name,
        "currency": source.get("currency") or "DOP",
        "grand_total": grand_total,
    }
    if source_doctype == "Sales Invoice" and source.get("return_against") and ecf_type in {"33", "34"}:
        modified = frappe.db.get_value(
            "ECF Document",
            {"sales_invoice": source.return_against},
            ["name", "encf", "issue_date", "grand_total"],
            as_dict=True,
        )
        if modified:
            document_values.update(
                {
                    "modified_ecf_document": modified.name,
                    "modified_ecf_encf": modified.encf,
                    "modified_ecf_issue_date": modified.issue_date,
                    "modified_ecf_total": abs(Decimal(str(modified.grand_total or 0))),
                }
            )
    ecf_document = frappe.get_doc(document_values)
    ecf_document.insert(ignore_permissions=True)
    source.db_set(encf_field, encf, update_modified=False)
    _generate_xml_if_configured(ecf_document, ecf_type, source.company)


def _reassign_amended_ecf(
    amended_ecf,
    source,
    source_field,
    encf_field,
    buyer_rnc,
    buyer_name,
    ecf_type,
):
    """Move an unused reservation to its amended source and discard any unsigned XML."""
    ecf_document = frappe.get_doc("ECF Document", amended_ecf.name)
    setattr(ecf_document, source_field, source.name)
    ecf_document.issue_date = source.get("posting_date") or source.get("transaction_date") or today()
    ecf_document.buyer_rnc = "" if ecf_type in {"46", "47"} else buyer_rnc
    ecf_document.buyer_name = buyer_name
    ecf_document.currency = source.get("currency") or "DOP"
    ecf_document.grand_total = _source_total(source, source.doctype)
    if ecf_type == "34":
        ecf_document.grand_total = abs(ecf_document.grand_total)
    ecf_document.generated_xml = None
    ecf_document.xml_validation_status = "Pendiente"
    ecf_document.signed_xml = None
    ecf_document.submission_xml = None
    ecf_document.security_code = None
    ecf_document.dgii_response_message = None
    ecf_document.track_id = None
    ecf_document.sequence_usage_status = "No informado"
    ecf_document.save(ignore_permissions=True)
    source.db_set(encf_field, ecf_document.encf, update_modified=False)
    return ecf_document


def _generate_xml_if_configured(ecf_document, ecf_type, company):
    if ecf_type in {"31", "32", "43"} and frappe.db.exists("ECF Settings", company):
        from dgii_encf.dgii_encf.doctype.ecf_document.ecf_document import generate_ecf_xml_for_document

        generate_ecf_xml_for_document(ecf_document.name)


def _source_buyer(source, source_doctype):
    if source_doctype == "Sales Invoice":
        party_doctype = "Customer"
        party_name = source.customer
        tax_id = source.get("tax_id")
        buyer_name = source.get("customer_name")
    elif source_doctype == "Purchase Invoice":
        party_doctype = "Supplier"
        party_name = source.supplier
        tax_id = None
        buyer_name = source.get("supplier_name")
    else:
        return "", ""
    party = frappe.get_cached_doc(party_doctype, party_name)
    tax_id = tax_id or party.get("tax_id")
    digits = "".join(character for character in str(tax_id or "") if "0" <= character <= "9")
    return (digits if len(digits) in {9, 11} else ""), buyer_name or party.get("customer_name") or party.get("supplier_name") or party.name


def _source_total(source, source_doctype):
    return source.get("grand_total") or 0


def _reserve_sequence_number(company, ecf_type):
    sequences = frappe.db.sql(
        """
        SELECT name, next_number, last_number, expiry_date
        FROM `tabECF Sequence`
        WHERE company = %(company)s
          AND ecf_type = %(ecf_type)s
          AND disabled = 0
          AND next_number <= last_number
          AND (expiry_date IS NULL OR expiry_date >= %(today)s)
        ORDER BY (expiry_date IS NULL), expiry_date, creation
        FOR UPDATE
        """,
        {"company": company, "ecf_type": ecf_type, "today": today()},
        as_dict=True,
    )
    if not sequences:
        frappe.throw(
            _("No hay una secuencia autorizada vigente y disponible para la empresa y el tipo de e-CF seleccionados."),
            frappe.ValidationError,
        )

    sequence = sequences[0]
    current_number = int(sequence.next_number)
    next_number = (
        f"{current_number + 1:010d}"
        if current_number < int(sequence.last_number)
        else None
    )
    frappe.db.sql(
        """
        UPDATE `tabECF Sequence`
        SET next_number = %(next_number)s, modified = %(modified)s, modified_by = %(modified_by)s
        WHERE name = %(name)s AND next_number = %(current_number)s
        """,
        {
            "next_number": next_number,
            "modified": now(),
            "modified_by": frappe.session.user,
            "name": sequence.name,
            "current_number": current_number,
        },
    )
    return sequence