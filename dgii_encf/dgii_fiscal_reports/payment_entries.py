from decimal import Decimal

import frappe
from frappe import _

from dgii_encf.dgii_fiscal_reports.reporting import _as_decimal
from dgii_encf.dgii_fiscal_reports.ir17_reporting import (
    RETENTION_RATES,
    is_valid_retention_rate,
    normalize_ir6_payment_form,
    normalize_retention_category,
)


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
MODE_OF_PAYMENT_DGII_FIELD = "dgii_encf_payment_method"
LEGACY_MODE_OF_PAYMENT_DGII_FIELD = "posnext_dgii_payment_method"
SALES_INVOICE_PAYMENT_DGII_FIELD = "dgii_encf_payment_method"
LEGACY_SALES_INVOICE_PAYMENT_DGII_FIELD = "dgii_payment_method"
CASH_PAYMENT_LIMIT_DOP = Decimal("50000.00")
BANK_INTERMEDIATION_PAYMENT_METHODS = {
    "Cheque",
    "Transferencia",
    "Depósito",
    "Tarjeta de débito",
    "Tarjeta de crédito",
}


def get_dgii_payment_methods_for_modes(mode_of_payments, frappe_module=None):
    """Resolve fiscal payment categories from the configured Mode of Payment records."""
    frappe_api = frappe_module or frappe
    mode_names = sorted({str(name).strip() for name in mode_of_payments or [] if str(name or "").strip()})
    if not mode_names:
        return {}
    mode_meta = frappe_api.get_meta("Mode of Payment")
    mapping_fields = [
        fieldname
        for fieldname in (MODE_OF_PAYMENT_DGII_FIELD, LEGACY_MODE_OF_PAYMENT_DGII_FIELD)
        if mode_meta.has_field(fieldname)
    ]
    if not mapping_fields:
        return {name: "" for name in mode_names}

    fields = ["name", *mapping_fields]
    rows = []
    for offset in range(0, len(mode_names), 500):
        rows.extend(
            frappe_api.get_all(
                "Mode of Payment",
                filters={"name": ["in", mode_names[offset : offset + 500]]},
                fields=fields,
            )
        )
    return {
        row.name: _mode_payment_classification(row)
        for row in rows
    }


def get_dgii_payment_method_for_mode(mode_of_payment, frappe_module=None):
    """Resolve one fiscal payment category without inferring it from an account or payment state."""
    mode_name = str(mode_of_payment or "").strip()
    if not mode_name:
        return ""
    return get_dgii_payment_methods_for_modes([mode_name], frappe_module).get(mode_name, "")


def _mode_payment_classification(row):
    return str(
        row.get(MODE_OF_PAYMENT_DGII_FIELD) or row.get(LEGACY_MODE_OF_PAYMENT_DGII_FIELD) or ""
    ).strip()


def prepare_sales_invoice_payment_classifications(doc, method=None):
    """Snapshot explicit Mode of Payment mappings on draft POS invoice payment rows."""
    if int(doc.get("docstatus") or 0) != 0 or int(doc.get("is_pos") or 0) != 1:
        return

    payment_rows = doc.get("payments") or []
    mode_names = [row.get("mode_of_payment") for row in payment_rows if row.get("mode_of_payment")]
    if not mode_names or not frappe.get_meta("Sales Invoice Payment").has_field(
        SALES_INVOICE_PAYMENT_DGII_FIELD
    ):
        return

    mappings = get_dgii_payment_methods_for_modes(mode_names, frappe)
    payment_meta = frappe.get_meta("Sales Invoice Payment")
    has_legacy_snapshot = payment_meta.has_field(LEGACY_SALES_INVOICE_PAYMENT_DGII_FIELD)
    for row in payment_rows:
        mode_name = str(row.get("mode_of_payment") or "").strip()
        if not mode_name:
            continue
        snapshot = row.get(SALES_INVOICE_PAYMENT_DGII_FIELD)
        if not snapshot and has_legacy_snapshot:
            snapshot = row.get(LEGACY_SALES_INVOICE_PAYMENT_DGII_FIELD)
        if snapshot:
            if not row.get(SALES_INVOICE_PAYMENT_DGII_FIELD):
                row[SALES_INVOICE_PAYMENT_DGII_FIELD] = snapshot
            continue
        row[SALES_INVOICE_PAYMENT_DGII_FIELD] = mappings.get(mode_name, "")


def validate_purchase_invoice_cash_payment(doc, method=None):
    """Require a traceable financial intermediary for high-value supplier payments."""
    if doc.get("payment_type") != "Pay":
        return

    invoice_names = sorted(
        {
            str(reference.get("reference_name") or "").strip()
            for reference in (doc.get("references") or [])
            if reference.get("reference_doctype") == "Purchase Invoice"
            and str(reference.get("reference_name") or "").strip()
        }
    )
    if not invoice_names:
        return

    company_currency = (frappe.db.get_value("Company", doc.get("company"), "default_currency") or "DOP").upper()
    if company_currency != "DOP":
        return

    high_value_invoices = []
    for invoice_name in invoice_names:
        invoice = frappe.get_doc("Purchase Invoice", invoice_name)
        base_total = invoice.get("base_grand_total")
        invoice_total = _as_decimal(base_total if base_total not in (None, "") else invoice.get("grand_total"))
        if invoice_total > CASH_PAYMENT_LIMIT_DOP:
            high_value_invoices.append(invoice_name)

    base_paid_amount = doc.get("base_paid_amount")
    payment_amount = _as_decimal(
        base_paid_amount if base_paid_amount not in (None, "") else doc.get("paid_amount")
    )
    payment_exceeds_limit = payment_amount > CASH_PAYMENT_LIMIT_DOP
    if not high_value_invoices and not payment_exceeds_limit:
        return

    payment_method = get_dgii_payment_method_for_mode(doc.get("mode_of_payment"), frappe)
    if not payment_method:
        frappe.throw(
            _(
                "Para pagar facturas de compra superiores a RD$50,000 o realizar desembolsos mayores a ese monto, "
                "configura una clasificación DGII explícita en la forma de pago."
            ),
            frappe.ValidationError,
        )

    if payment_method == "Efectivo":
        if high_value_invoices:
            frappe.throw(
                _(
                    "La factura de compra {0} supera RD$50,000; debe pagarse mediante cheque, transferencia, "
                    "depósito o tarjeta, no en efectivo."
                ).format(", ".join(high_value_invoices)),
                frappe.ValidationError,
            )
        frappe.throw(
            _("Los desembolsos superiores a RD$50,000 no pueden registrarse en efectivo."),
            frappe.ValidationError,
        )

    if payment_method not in BANK_INTERMEDIATION_PAYMENT_METHODS:
        frappe.throw(
            _(
                "Para montos superiores a RD$50,000, utiliza una forma de pago clasificada como cheque, "
                "transferencia, depósito o tarjeta."
            ),
            frappe.ValidationError,
        )


def get_invoice_payment_entries(company, reference_doctype, invoice_rates, payment_date_to=None):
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
                    **({"posting_date": ["<=", payment_date_to]} if payment_date_to else {}),
                },
                fields=["name", "payment_type", "posting_date", "mode_of_payment"],
            )
        )
    entries_by_name = {entry.name: entry for entry in entries}
    payment_methods = get_dgii_payment_methods_for_modes(
        [getattr(entry, "mode_of_payment", None) for entry in entries]
    )
    for reference in references:
        entry = entries_by_name.get(reference.parent)
        if not entry:
            continue
        amount = _as_decimal(reference.allocated_amount) * _as_decimal(invoice_rates.get(reference.reference_name) or 1)
        grouped.setdefault(reference.reference_name, []).append(
            {
                "payment_method": payment_methods.get(getattr(entry, "mode_of_payment", None), ""),
                "amount": str(amount),
                "posting_date": entry.posting_date,
            }
        )
    return grouped


def lock_purchase_invoice_state(invoice_name):
    """Lock a purchase invoice while validating its outstanding amount and retention caps."""
    if hasattr(frappe.db, "sql"):
        rows = frappe.db.sql(
            """
            SELECT name, company, docstatus, is_return, outstanding_amount
            FROM `tabPurchase Invoice`
            WHERE name = %s
            FOR UPDATE
            """,
            (invoice_name,),
            as_dict=True,
        )
        return rows[0] if rows else None

    state = frappe.db.get_value(
        "Purchase Invoice",
        invoice_name,
        ["name", "company", "docstatus", "is_return", "outstanding_amount"],
        as_dict=True,
    )
    if state is not None and not hasattr(state, "get"):
        return {"outstanding_amount": state}
    return state


def lock_purchase_invoice_state(invoice_name):
    """Lock a purchase invoice while validating allocations/retentions in this transaction."""
    if hasattr(frappe.db, "sql"):
        rows = frappe.db.sql(
            """
            SELECT name, company, docstatus, is_return, outstanding_amount
            FROM `tabPurchase Invoice`
            WHERE name = %s
            FOR UPDATE
            """,
            (invoice_name,),
            as_dict=True,
        )
        return rows[0] if rows else None
    state = frappe.db.get_value(
        "Purchase Invoice",
        invoice_name,
        ["name", "company", "docstatus", "is_return", "outstanding_amount"],
        as_dict=True,
    )
    if state is not None and not hasattr(state, "get"):
        return {"outstanding_amount": state}
    return state


def get_purchase_invoice_payment_entries_for_period(company, start_date, end_date, frappe_module=None):
    """Return submitted purchase-invoice allocations and tax withholding for one payment period."""
    frappe_api = frappe_module or frappe
    payments = frappe_api.get_all(
        "Payment Entry",
        filters={
            "company": company,
            "docstatus": 1,
            "payment_type": "Pay",
            "posting_date": ["between", [start_date, end_date]],
        },
        fields=["name", "posting_date", "mode_of_payment"],
    )
    payment_names = [payment.name for payment in payments]
    if not payment_names:
        return {}
    payment_methods = get_dgii_payment_methods_for_modes(
        [payment.get("mode_of_payment") for payment in payments], frappe_api
    )

    reference_fields = ["parent", "reference_name", "allocated_amount"]
    for fieldname in (
        "dgii_itbis_withheld_amount",
        "dgii_ir17_retention_category",
        "dgii_ir17_taxable_amount",
        "dgii_ir17_withheld_amount",
        "dgii_ir17_rate",
    ):
        if frappe_api.get_meta("Payment Entry Reference").has_field(fieldname):
            reference_fields.append(fieldname)

    references = []
    for offset in range(0, len(payment_names), 500):
        references.extend(
            frappe_api.get_all(
                "Payment Entry Reference",
                filters={
                    "parenttype": "Payment Entry",
                    "docstatus": 1,
                    "parent": ["in", payment_names[offset : offset + 500]],
                    "reference_doctype": "Purchase Invoice",
                },
                fields=reference_fields,
            )
        )
    if not references:
        return {}

    invoice_names = list({reference.reference_name for reference in references})
    invoices = frappe_api.get_all(
        "Purchase Invoice",
        filters={"name": ["in", invoice_names], "company": company, "docstatus": 1, "is_return": 0},
        fields=["name", "conversion_rate"],
    )
    invoice_rates = {invoice.name: _as_decimal(invoice.get("conversion_rate") or 1) for invoice in invoices}
    payments_by_name = {payment.name: payment for payment in payments}
    grouped = {}
    for reference in references:
        payment = payments_by_name.get(reference.parent)
        invoice_rate = invoice_rates.get(reference.reference_name)
        if not payment or invoice_rate is None:
            continue
        retention_rate = _as_decimal(reference.get("dgii_ir17_rate"))
        grouped.setdefault(reference.reference_name, []).append(
            {
                "payment_entry": payment.name,
                "payment_method": payment_methods.get(payment.get("mode_of_payment"), ""),
                "amount": str(_as_decimal(reference.get("allocated_amount")) * invoice_rate),
                "posting_date": payment.posting_date,
                "itbis_withheld_amount": str(
                    _as_decimal(reference.get("dgii_itbis_withheld_amount")) * invoice_rate
                ),
                "retention_category": reference.get("dgii_ir17_retention_category") or "",
                "taxable_amount": str(_as_decimal(reference.get("dgii_ir17_taxable_amount")) * invoice_rate),
                "retention_rate": str(retention_rate / 100) if retention_rate > 0 else None,
                "isr_withheld_amount": str(
                    _as_decimal(reference.get("dgii_ir17_withheld_amount")) * invoice_rate
                ),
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
    payment_meta = frappe.get_meta("Sales Invoice Payment")
    snapshot_fields = [
        fieldname
        for fieldname in (
            SALES_INVOICE_PAYMENT_DGII_FIELD,
            LEGACY_SALES_INVOICE_PAYMENT_DGII_FIELD,
        )
        if payment_meta.has_field(fieldname)
    ]
    payment_fields.extend(snapshot_fields)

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
                "payment_method": _payment_row_classification(payment),
                "amount": str(amount),
                "posting_date": invoice_posting_dates.get(invoice_name),
            }
        )
    return grouped


def _payment_row_classification(row):
    return str(
        row.get(SALES_INVOICE_PAYMENT_DGII_FIELD)
        or row.get(LEGACY_SALES_INVOICE_PAYMENT_DGII_FIELD)
        or ""
    ).strip()


def validate_payment_entry_dgii_method(doc, method=None):
    """Require a DGII payment classification for e-CF and B02 invoice payments."""
    validate_purchase_invoice_cash_payment(doc)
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

    mode_of_payment = str(doc.get("mode_of_payment") or "").strip()
    payment_method = get_dgii_payment_method_for_mode(mode_of_payment, frappe)
    if not payment_method:
        frappe.throw(
            _("Configura la clasificación DGII de la forma de pago utilizada para los e-CF o B02 asociados."),
            frappe.ValidationError,
        )

    if payment_method not in VALID_PAYMENT_METHODS:
        frappe.throw(_("Selecciona una forma de pago DGII válida en el comprobante de pago."), frappe.ValidationError)

    if not mode_of_payment:
        return
    mapped_account = frappe.db.get_value(
        "Mode of Payment Account",
        {"parent": mode_of_payment, "company": doc.company},
        "default_account",
    )
    if not mapped_account:
        return

    payment_account = doc.get("paid_to") if doc.payment_type == "Receive" else doc.get("paid_from")
    if mapped_account != payment_account:
        frappe.throw(
            _("La cuenta del comprobante de pago no coincide con la cuenta predeterminada de la forma de pago {0}.").format(
                mode_of_payment
            ),
            frappe.ValidationError,
        )


def validate_payment_entry_ir17_references(doc, method=None):
    """Validate invoice balances and prevent payment retentions from exceeding configured caps."""
    allocated_by_invoice = {}
    for reference in doc.get("references") or []:
        if reference.get("reference_doctype") != "Purchase Invoice":
            continue
        invoice_name = reference.get("reference_name")
        allocated = _as_decimal(reference.get("allocated_amount"))
        if invoice_name and allocated > 0:
            allocated_by_invoice[invoice_name] = allocated_by_invoice.get(invoice_name, _as_decimal(0)) + allocated

    for invoice_name in sorted(allocated_by_invoice):
        allocated = allocated_by_invoice[invoice_name]
        state = lock_purchase_invoice_state(invoice_name)
        outstanding = _as_decimal(state.get("outstanding_amount") if state else 0)
        if allocated > outstanding:
            frappe.throw(
                _("La suma asignada excede el saldo pendiente de la factura de compra {0}.").format(invoice_name),
                frappe.ValidationError,
            )

    for reference in doc.get("references") or []:
        if reference.get("reference_doctype") != "Purchase Invoice":
            continue

        category_value = reference.get("dgii_ir17_retention_category")
        taxable_value = reference.get("dgii_ir17_taxable_amount")
        withheld_value = reference.get("dgii_ir17_withheld_amount")
        if not any(value not in (None, "", 0, 0.0) for value in (taxable_value, withheld_value)):
            continue

        category = normalize_retention_category(category_value)
        taxable = _as_decimal(taxable_value)
        withheld = _as_decimal(withheld_value)
        if not category or taxable <= 0 or withheld <= 0:
            frappe.throw(
                _("Completa concepto IR-17, monto sujeto y retención en la referencia de factura."),
                frappe.ValidationError,
            )

        from dgii_encf.dgii_fiscal_reports.payment_withholding import native_withholding_totals

        invoice = frappe.get_doc("Purchase Invoice", reference.reference_name)
        invoice_category = native_withholding_totals(invoice)["ISR"]["category"]
        if normalize_retention_category(invoice_category) != category:
            frappe.throw(
                _("El concepto IR-17 del pago debe coincidir con la categoría nativa de retención de ERPNext."),
                frappe.ValidationError,
            )

        payment_method = get_dgii_payment_method_for_mode(doc.get("mode_of_payment"), frappe)
        if not normalize_ir6_payment_form(payment_method):
            frappe.throw(
                _("Selecciona una forma de pago admitida por IR-6 para registrar una retención en esta referencia."),
                frappe.ValidationError,
            )

        rate_percent = _as_decimal(reference.get("dgii_ir17_rate"))
        rate = rate_percent / 100 if rate_percent > 0 else RETENTION_RATES[category]
        if not is_valid_retention_rate(category, rate):
            frappe.throw(
                _("La tasa IR-17 no corresponde a la clasificación seleccionada."),
                frappe.ValidationError,
            )
        expected = (taxable * rate).quantize(_as_decimal("0.01"))
        if abs(expected - withheld) > _as_decimal("0.02"):
            frappe.throw(
                _("La retención de la referencia no concuerda con la base y la tasa del concepto IR-17 seleccionado."),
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