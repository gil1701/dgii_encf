import frappe
from frappe import _

from dgii_encf.dgii_fiscal_reports.reporting import _as_decimal
from dgii_encf.dgii_fiscal_reports.ir17_reporting import (
    RETENTION_RATES,
    normalize_ir6_payment_form,
    normalize_retention_category,
)


PAYMENT_ACCOUNT_FIELDS = {
    "Efectivo": "dgii_cash_payment_account",
    "Cheque": "dgii_check_payment_account",
    "Transferencia": "dgii_transfer_payment_account",
    "Depósito": "dgii_transfer_payment_account",
    "Tarjeta de débito": "dgii_card_payment_account",
    "Tarjeta de crédito": "dgii_card_payment_account",
}
VALID_PAYMENT_METHODS = {
    "Efectivo",
    "Cheque",
    "Transferencia",
    "Depósito",
    "Tarjeta de débito",
    "Tarjeta de crédito",
    "Bono o certificado de regalo",
    "Permuta",
    "Notas de crédito",
    "Otra forma",
}


def get_invoice_payment_entries(company, reference_doctype, invoice_rates):
    """Return posted payment sources grouped by invoice name."""
    invoice_names = list(invoice_rates)
    if not invoice_names:
        return {}

    grouped = {}
    if reference_doctype == "Sales Invoice":
        grouped = _get_posted_pos_invoice_payments(company, invoice_names, invoice_rates)

    references = []
    for offset in range(0, len(invoice_names), 500):
        references.extend(
            frappe.get_all(
                "Payment Entry Reference",
                filters={
                    "parenttype": "Payment Entry",
                    "docstatus": 1,
                    "reference_doctype": reference_doctype,
                    "reference_name": ["in", invoice_names[offset : offset + 500]],
                },
                fields=["parent", "reference_name", "allocated_amount"],
            )
        )
    if not references:
        return grouped

    parent_names = list({reference.parent for reference in references})
    expected_type = "Receive" if reference_doctype == "Sales Invoice" else "Pay"
    entries = []
    for offset in range(0, len(parent_names), 500):
        entries.extend(
            frappe.get_all(
                "Payment Entry",
                filters={
                    "name": ["in", parent_names[offset : offset + 500]],
                    "company": company,
                    "docstatus": 1,
                    "payment_type": expected_type,
                },
                fields=["name", "payment_type", "posting_date", "dgii_payment_method"],
            )
        )
    entries_by_name = {entry.name: entry for entry in entries}
    for reference in references:
        entry = entries_by_name.get(reference.parent)
        if not entry:
            continue
        amount = _as_decimal(reference.allocated_amount) * _as_decimal(invoice_rates.get(reference.reference_name) or 1)
        grouped.setdefault(reference.reference_name, []).append(
            {
                "payment_method": entry.dgii_payment_method,
                "amount": str(amount),
                "posting_date": entry.posting_date,
            }
        )
    return grouped


def _get_posted_pos_invoice_payments(company, invoice_names, invoice_rates):
    """Return posted POS invoice payment rows in company currency, without inferring methods."""
    invoices = []
    for offset in range(0, len(invoice_names), 500):
        invoices.extend(
            frappe.get_all(
                "Sales Invoice",
                filters={
                    "name": ["in", invoice_names[offset : offset + 500]],
                    "company": company,
                    "docstatus": 1,
                    "is_pos": 1,
                },
                fields=["name", "posting_date"],
            )
        )
    if not invoices:
        return {}

    invoice_names = [invoice.name for invoice in invoices]
    invoice_posting_dates = {invoice.name: invoice.posting_date for invoice in invoices}
    payment_fields = ["parent", "amount", "base_amount", "idx"]
    if frappe.get_meta("Sales Invoice Payment").has_field("dgii_payment_method"):
        payment_fields.append("dgii_payment_method")

    payment_rows = []
    for offset in range(0, len(invoice_names), 500):
        payment_rows.extend(
            frappe.get_all(
                "Sales Invoice Payment",
                filters={
                    "parent": ["in", invoice_names[offset : offset + 500]],
                    "parenttype": "Sales Invoice",
                    "parentfield": "payments",
                },
                fields=payment_fields,
                order_by="parent asc, idx asc",
            )
        )

    grouped = {}
    for payment in payment_rows:
        invoice_name = payment.parent
        base_amount = payment.get("base_amount")
        amount = (
            _as_decimal(base_amount)
            if base_amount not in (None, "")
            else _as_decimal(payment.get("amount")) * _as_decimal(invoice_rates.get(invoice_name) or 1)
        )
        grouped.setdefault(invoice_name, []).append(
            {
                "payment_method": payment.get("dgii_payment_method") or "",
                "amount": str(amount),
                "posting_date": invoice_posting_dates.get(invoice_name),
            }
        )
    return grouped


def validate_payment_entry_dgii_method(doc, method=None):
    """Require a DGII payment classification for e-CF and B02 invoice payments."""
    invoice_references = [
        reference
        for reference in (doc.get("references") or [])
        if reference.get("reference_doctype") in {"Sales Invoice", "Purchase Invoice"}
    ]
    ecf_references = [reference for reference in invoice_references if _reference_is_ecf(reference)]
    b02_references = (
        [] if ecf_references else [reference for reference in invoice_references if _reference_is_b02(reference)]
    )
    if not ecf_references and not b02_references:
        return

    payment_method = str(doc.get("dgii_payment_method") or "").strip()
    if not payment_method:
        frappe.throw(
            _("Selecciona la forma de pago DGII en Payment Entry para los e-CF o B02 asociados."),
            frappe.ValidationError,
        )

    if payment_method not in VALID_PAYMENT_METHODS:
        frappe.throw(_("Selecciona una forma de pago DGII válida en Payment Entry."), frappe.ValidationError)

    account_field = PAYMENT_ACCOUNT_FIELDS.get(payment_method)
    if not account_field:
        return
    configured_account = frappe.db.get_value("ECF Settings", doc.company, account_field)
    if not configured_account:
        return

    payment_account = doc.get("paid_to") if doc.payment_type == "Receive" else doc.get("paid_from")
    if configured_account != payment_account:
        frappe.throw(
            _("La cuenta del Payment Entry no coincide con la cuenta configurada para {0} en ECF Settings.").format(
                payment_method
            ),
            frappe.ValidationError,
        )


def validate_payment_entry_ir17_references(doc, method=None):
    """Validate IR-6 data entered on each invoice allocation; do not infer or apportion it."""
    for reference in doc.get("references") or []:
        if reference.get("reference_doctype") != "Purchase Invoice":
            continue

        category_value = reference.get("dgii_ir17_retention_category")
        taxable_value = reference.get("dgii_ir17_taxable_amount")
        withheld_value = reference.get("dgii_ir17_withheld_amount")
        if not any(value not in (None, "", 0, 0.0) for value in (category_value, taxable_value, withheld_value)):
            continue

        category = normalize_retention_category(category_value)
        taxable = _as_decimal(taxable_value)
        withheld = _as_decimal(withheld_value)
        if not category or taxable <= 0 or withheld <= 0:
            frappe.throw(
                _("Completa concepto IR-17, monto sujeto y retención en la referencia de factura."),
                frappe.ValidationError,
            )

        invoice_category = frappe.db.get_value(
            "Purchase Invoice", reference.reference_name, "dgii_ir17_retention_category"
        )
        if normalize_retention_category(invoice_category) != category:
            frappe.throw(
                _("El concepto IR-17 del pago debe coincidir con la clasificación registrada en la factura."),
                frappe.ValidationError,
            )

        if not normalize_ir6_payment_form(doc.get("dgii_payment_method")):
            frappe.throw(
                _("Selecciona una forma de pago admitida por IR-6 para registrar una retención en esta referencia."),
                frappe.ValidationError,
            )

        expected = (taxable * RETENTION_RATES[category]).quantize(_as_decimal("0.01"))
        if abs(expected - withheld) > _as_decimal("0.02"):
            frappe.throw(
                _("La retención de la referencia no concuerda con la base y la tasa del concepto IR-17 seleccionado."),
                frappe.ValidationError,
            )


def validate_payment_accounts(settings):
    for fieldname in set(PAYMENT_ACCOUNT_FIELDS.values()):
        account_name = settings.get(fieldname)
        if not account_name:
            continue
        account = frappe.db.get_value("Account", account_name, ["company", "is_group"], as_dict=True)
        if not account or account.company != settings.company or account.is_group:
            frappe.throw(
                _("La cuenta configurada para pagos DGII debe ser una cuenta contable de la misma empresa."),
                frappe.ValidationError,
            )


def _reference_is_ecf(reference):
    doctype = reference.reference_doctype
    fields = (
        ["dgii_ecf_type", "dgii_encf", "dgii_607_ncf"]
        if doctype == "Sales Invoice"
        else [
            "dgii_ecf_type",
            "dgii_encf",
            "dgii_received_document",
            "dgii_generate_ecf_type",
            "dgii_generated_encf",
            "bill_no",
        ]
    )
    invoice = frappe.db.get_value(doctype, reference.reference_name, fields, as_dict=True)
    if not invoice:
        return False
    return bool(
        invoice.get("dgii_ecf_type")
        or invoice.get("dgii_received_document")
        or invoice.get("dgii_generate_ecf_type")
        or any(
            str(invoice.get(field) or "").strip().upper().startswith("E")
            for field in ("dgii_encf", "dgii_607_ncf", "dgii_generated_encf", "bill_no")
        )
    )


def _reference_is_b02(reference):
    if reference.get("reference_doctype") != "Sales Invoice":
        return False
    invoice = frappe.db.get_value(
        "Sales Invoice",
        reference.reference_name,
        ["dgii_ecf_type", "dgii_607_ncf"],
        as_dict=True,
    )
    if not invoice or invoice.get("dgii_ecf_type"):
        return False
    return str(invoice.get("dgii_607_ncf") or "").strip().upper().startswith("B02")