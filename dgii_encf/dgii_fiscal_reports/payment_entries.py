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
SALES_INVOICE_PAYMENT_DGII_FIELD = "dgii_encf_payment_method"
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
    mapping_fields = [MODE_OF_PAYMENT_DGII_FIELD] if mode_meta.has_field(MODE_OF_PAYMENT_DGII_FIELD) else []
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
    return str(row.get(MODE_OF_PAYMENT_DGII_FIELD) or "").strip()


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
    for row in payment_rows:
        mode_name = str(row.get("mode_of_payment") or "").strip()
        if not mode_name:
            continue
        snapshot = row.get(SALES_INVOICE_PAYMENT_DGII_FIELD)
        if snapshot:
            continue
        value = mappings.get(mode_name, "")
        if isinstance(row, dict):
            row[SALES_INVOICE_PAYMENT_DGII_FIELD] = value
        else:
            row.set(SALES_INVOICE_PAYMENT_DGII_FIELD, value)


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
                fields=["parent", "reference_name", "allocated_amount", "exchange_rate"],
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
                fields=["name", "payment_type", "posting_date", "mode_of_payment", "paid_from_account_currency", "paid_to_account_currency"],
            )
        )
    entries_by_name = {entry.name: entry for entry in entries}
    payment_methods = get_dgii_payment_methods_for_modes(
        [getattr(entry, "mode_of_payment", None) for entry in entries]
    )
    relevant_invoices = {ref.reference_name for ref in references if ref.parent in entries_by_name}
    if not relevant_invoices:
        return grouped
    currencies = _invoice_currency_contexts(frappe, company, reference_doctype, relevant_invoices)
    company_currency = frappe.db.get_value("Company", company, "default_currency")
    for reference in references:
        entry = entries_by_name.get(reference.parent)
        if not entry:
            continue
        amount = _allocation_in_company_currency(reference, entry, currencies.get(reference.reference_name), company_currency)
        grouped.setdefault(reference.reference_name, []).append(
            {
                "payment_method": payment_methods.get(getattr(entry, "mode_of_payment", None), ""),
                "amount": str(amount),
                "posting_date": entry.posting_date,
            }
        )
    return grouped


def get_sales_invoice_withholding_entries_for_period(company, start_date, end_date, frappe_module=None):
    """Return explicitly recorded customer withholdings on submitted invoice allocations in a period."""
    frappe_api = frappe_module or frappe
    fieldnames = [
        fieldname
        for fieldname in ("dgii_607_itbis_withheld_amount", "dgii_607_isr_withheld_amount")
        if frappe_api.get_meta("Payment Entry Reference").has_field(fieldname)
    ]
    if not fieldnames:
        return {}

    payments = frappe_api.get_all(
        "Payment Entry",
        filters={
            "company": company,
            "docstatus": 1,
            "payment_type": "Receive",
            "posting_date": ["between", [start_date, end_date]],
        },
        fields=["name", "posting_date"],
    )
    payment_by_name = {payment.name: payment for payment in payments}
    if not payment_by_name:
        return {}

    references = []
    for offset in range(0, len(payment_by_name), 500):
        references.extend(
            frappe_api.get_all(
                "Payment Entry Reference",
                filters={
                    "parenttype": "Payment Entry",
                    "docstatus": 1,
                    "parent": ["in", list(payment_by_name)[offset : offset + 500]],
                    "reference_doctype": "Sales Invoice",
                },
                fields=["parent", "reference_name", *fieldnames],
            )
        )
    if not references:
        return {}

    invoice_names = list({reference.reference_name for reference in references})
    invoices = []
    for offset in range(0, len(invoice_names), 500):
        invoices.extend(
            frappe_api.get_all(
                "Sales Invoice",
                filters={
                    "name": ["in", invoice_names[offset : offset + 500]],
                    "company": company,
                    "docstatus": 1,
                },
                fields=["name", "conversion_rate"],
            )
        )
    invoice_rates = {
        invoice.name: _as_decimal(invoice.get("conversion_rate"))
        for invoice in invoices
    }

    grouped = {}
    for reference in references:
        payment = payment_by_name.get(reference.parent)
        invoice_rate = invoice_rates.get(reference.reference_name)
        itbis_withheld = _as_decimal(reference.get("dgii_607_itbis_withheld_amount"))
        isr_withheld = _as_decimal(reference.get("dgii_607_isr_withheld_amount"))
        if not payment or invoice_rate is None or itbis_withheld <= 0 and isr_withheld <= 0:
            continue
        if invoice_rate <= 0:
            frappe_api.throw(
                _("La factura {0} necesita una tasa de conversión positiva para reportar sus retenciones 607.").format(
                    reference.reference_name
                ),
                frappe_api.ValidationError,
            )
        grouped.setdefault(reference.reference_name, []).append(
            {
                "payment_entry": payment.name,
                "posting_date": payment.posting_date,
                "itbis_withheld_amount": str(itbis_withheld * invoice_rate),
                "isr_withheld_amount": str(isr_withheld * invoice_rate),
            }
        )
    return grouped


def _invoice_currency_contexts(frappe_api, company, doctype, invoice_names):
    invoices = []
    names = list(invoice_names)
    for offset in range(0, len(names), 500):
        invoices.extend(frappe_api.get_all(
            doctype, filters={"name": ["in", names[offset : offset + 500]], "company": company},
            fields=["name", "currency", "party_account_currency", "conversion_rate"],
        ))
    return {invoice.name: invoice for invoice in invoices}


def _allocation_in_company_currency(reference, payment=None, invoice=None, company_currency=None, frappe_module=None):
    amount = _as_decimal(reference.allocated_amount)
    if not amount:
        return amount
    reference_rate = _as_decimal(getattr(reference, "exchange_rate", None))
    if reference_rate <= 0:
        frappe_api = frappe_module or frappe
        frappe_api.throw(
            _("El pago {0}, referencia {1}, necesita una tasa de cambio positiva para convertir la asignación.").format(
                getattr(reference, "parent", "") or "", getattr(reference, "reference_name", "") or ""
            ),
            frappe_api.ValidationError,
        )
    frappe_api = frappe_module or frappe
    party_currency = getattr(payment, "paid_from_account_currency", None) if getattr(payment, "payment_type", None) == "Receive" else getattr(payment, "paid_to_account_currency", None)
    invoice_currency = invoice.get("currency") if invoice else None
    invoice_party_currency = invoice.get("party_account_currency") if invoice else None
    invoice_rate = _as_decimal(invoice.get("conversion_rate")) if invoice else Decimal("0")
    expected_rate = None
    if company_currency and party_currency and invoice_currency and party_currency == invoice_party_currency:
        if party_currency == company_currency:
            expected_rate = Decimal("1")
        elif party_currency == invoice_currency and invoice_rate > 0:
            expected_rate = invoice_rate
    if expected_rate is None or reference_rate != expected_rate:
        frappe_api.throw(
            _("El pago {0}, referencia {1}, tiene monedas o tasa incompatibles con la valoración histórica de la factura; revisa las cuentas y tasas.").format(
                getattr(reference, "parent", "") or "", getattr(reference, "reference_name", "") or ""
            ),
            frappe_api.ValidationError,
        )
    return amount * reference_rate


def validate_purchase_outstanding_currency(payment, invoice, invoice_name, frappe_module=None):
    frappe_api = frappe_module or frappe
    payment_account = payment.get("paid_to")
    invoice_account = invoice.get("credit_to")
    payment_currency = payment.get("paid_to_account_currency")
    invoice_currency = invoice.get("party_account_currency")
    if payment_account and payment_account == invoice_account and (
        (not payment_currency and not invoice_currency)
        or (payment_currency and payment_currency == invoice_currency)
    ):
        return
    if not payment_currency and payment_account:
        payment_currency = frappe_api.db.get_value("Account", payment_account, "account_currency")
    if not invoice_currency and invoice_account:
        invoice_currency = frappe_api.db.get_value("Account", invoice_account, "account_currency")
    if not payment_currency or not invoice_currency or payment_currency != invoice_currency:
        frappe_api.throw(
            _("No se puede comparar la moneda de la asignación con el saldo pendiente de la factura {0}; revisa las cuentas y sus monedas.").format(invoice_name),
            frappe_api.ValidationError,
        )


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
            SELECT name, company, docstatus, is_return, outstanding_amount, credit_to, party_account_currency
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
        ["name", "company", "docstatus", "is_return", "outstanding_amount", "credit_to", "party_account_currency"],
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
        fields=["name", "posting_date", "mode_of_payment", "payment_type", "paid_to_account_currency"],
    )
    payment_names = [payment.name for payment in payments]
    if not payment_names:
        return {}
    payment_methods = get_dgii_payment_methods_for_modes(
        [payment.get("mode_of_payment") for payment in payments], frappe_api
    )

    reference_fields = ["parent", "reference_name", "allocated_amount", "exchange_rate"]
    for fieldname in (
        "dgii_itbis_withheld_amount",
        "dgii_ir17_retention_category",
        "dgii_ir17_taxable_amount",
        "dgii_ir17_withheld_amount",
        "dgii_ir17_rate",
        "dgii_actual_withholdings_confirmed",
        "dgii_ir17_actual_taxable_amount",
        "dgii_ir17_actual_withheld_amount",
        "dgii_itbis_actual_withheld_amount",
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
        fields=["name", "currency", "party_account_currency", "conversion_rate"],
    )
    invoice_rates = {invoice.name: _as_decimal(invoice.get("conversion_rate")) for invoice in invoices}
    invoices_by_name = {invoice.name: invoice for invoice in invoices}
    company_currency = frappe_api.db.get_value("Company", company, "default_currency")
    payments_by_name = {payment.name: payment for payment in payments}
    grouped = {}
    for reference in references:
        payment = payments_by_name.get(reference.parent)
        invoice_rate = invoice_rates.get(reference.reference_name)
        if not payment or invoice_rate is None:
            continue
        actuals_confirmed = _is_checked(reference.get("dgii_actual_withholdings_confirmed"))
        actual_taxable = _as_decimal(
            reference.get("dgii_ir17_actual_taxable_amount")
            if actuals_confirmed
            else reference.get("dgii_ir17_taxable_amount")
        )
        actual_isr = _as_decimal(
            reference.get("dgii_ir17_actual_withheld_amount")
            if actuals_confirmed
            else reference.get("dgii_ir17_withheld_amount")
        )
        actual_itbis = _as_decimal(
            reference.get("dgii_itbis_actual_withheld_amount")
            if actuals_confirmed
            else reference.get("dgii_itbis_withheld_amount")
        )
        if invoice_rate <= 0:
            if any((actual_itbis, actual_taxable, actual_isr)):
                frappe_api.throw(
                    _("La factura {0} necesita una tasa de conversión positiva para reportar sus retenciones.").format(reference.reference_name),
                    frappe_api.ValidationError,
                )
            invoice_rate = Decimal("1")
        retention_rate = _as_decimal(reference.get("dgii_ir17_rate"))
        grouped.setdefault(reference.reference_name, []).append(
            {
                "payment_entry": payment.name,
                "payment_method": payment_methods.get(payment.get("mode_of_payment"), ""),
                "amount": str(_allocation_in_company_currency(reference, payment, invoices_by_name.get(reference.reference_name), company_currency, frappe_api)),
                "posting_date": payment.posting_date,
                "itbis_withheld_amount": str(
                    actual_itbis * invoice_rate
                ),
                "retention_category": reference.get("dgii_ir17_retention_category") or "",
                "taxable_amount": str(actual_taxable * invoice_rate),
                "retention_rate": str(retention_rate / 100) if retention_rate > 0 else None,
                "isr_withheld_amount": str(
                    actual_isr * invoice_rate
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
    snapshot_fields = (
        [SALES_INVOICE_PAYMENT_DGII_FIELD]
        if payment_meta.has_field(SALES_INVOICE_PAYMENT_DGII_FIELD)
        else []
    )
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
    return str(row.get(SALES_INVOICE_PAYMENT_DGII_FIELD) or "").strip()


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
        if state:
            validate_purchase_outstanding_currency(doc, state, invoice_name)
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
        taxable_value = reference.get("dgii_ir17_actual_taxable_amount")
        withheld_value = reference.get("dgii_ir17_actual_withheld_amount")
        if not _as_decimal(taxable_value) and not _as_decimal(withheld_value):
            continue

        if not _is_checked(reference.get("dgii_actual_withholdings_confirmed")):
            frappe.throw(
                _("Confirma que los importes ISR de esta cuota coinciden con el soporte real."),
                frappe.ValidationError,
            )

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


def validate_payment_entry_607_withholdings(doc, method=None):
    """Keep customer withholding snapshots limited to Receive allocations for sales invoices."""
    for reference in doc.get("references") or []:
        itbis_withheld = _as_decimal(reference.get("dgii_607_itbis_withheld_amount"))
        isr_withheld = _as_decimal(reference.get("dgii_607_isr_withheld_amount"))
        if itbis_withheld < 0 or isr_withheld < 0:
            frappe.throw(
                _("Los importes retenidos para el 607 deben ser positivos o cero."),
                frappe.ValidationError,
            )
        if not itbis_withheld and not isr_withheld:
            continue
        if doc.get("payment_type") != "Receive" or reference.get("reference_doctype") != "Sales Invoice":
            frappe.throw(
                _("Las retenciones 607 solo se registran en referencias a facturas de venta de un pago recibido."),
                frappe.ValidationError,
            )


def _is_checked(value):
    return str(value or "").strip().casefold() in {"1", "true", "yes", "on"}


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