from decimal import Decimal, ROUND_HALF_UP
import re

import frappe
from frappe import _

from dgii_encf.dgii_fiscal_reports.ir17_reporting import (
    RETENTION_RATES,
    is_valid_retention_rate,
    normalize_retention_category,
    resolve_retention_rate,
)
from dgii_encf.dgii_fiscal_reports.payment_entries import lock_purchase_invoice_state
from dgii_encf.dgii_fiscal_reports.reporting import _as_decimal


CENT = Decimal("0.01")
CONSTRUCTION_ISR_RATE = Decimal("0.03")
CONSTRUCTION_ISR_PRE_JULY_2026_RATE = Decimal("0.02")
CONSTRUCTION_DISTRIBUTION_RATE = Decimal("0.02")
RETENTION_ACCOUNT_FIELDS = {
    "ITBIS": "dgii_itbis_withholding_account",
    "ISR": "dgii_isr_withholding_account",
    "CONSTRUCTION_ISR": "dgii_construction_withholding_account",
}
RETENTION_ACCOUNT_NAMES = {
    "ITBIS": "ITBIS Retenido por Pagar",
    "ISR": "ISR Retenido por Pagar",
    "CONSTRUCTION_ISR": "ISR Construcción Retenido por Pagar",
}


def prepare_payment_entry_withholdings(doc, method=None):
    """Populate audited payment-level retention rows before ERPNext calculates the entry."""
    _remove_generated_tax_rows(doc)
    if doc.get("payment_type") != "Pay":
        if doc.get("dgii_construction_withholding"):
            frappe.throw(_("La retención de maestros/ajusteros solo aplica a pagos tipo Pay."), frappe.ValidationError)
        return

    if doc.get("dgii_construction_withholding"):
        _prepare_construction_payment(doc)
        return

    references = [
        reference
        for reference in (doc.get("references") or [])
        if reference.get("reference_doctype") == "Purchase Invoice"
    ]
    if not references:
        return

    invoice_states = _validate_purchase_invoice_allocations(doc, references) or {}
    invoices = {}
    previous_withholdings = {}
    totals = {"ITBIS": Decimal("0.00"), "ISR": Decimal("0.00")}
    for reference in references:
        invoice_name = reference.get("reference_name")
        invoice = invoices.setdefault(invoice_name, frappe.get_doc("Purchase Invoice", invoice_name))
        if invoice_name in invoice_states:
            _set_doc_value(invoice, "outstanding_amount", invoice_states[invoice_name].get("outstanding_amount"))
        configured = _invoice_retention_configuration(invoice)
        previous = previous_withholdings.setdefault(
            invoice_name, _posted_invoice_withholdings(invoice_name, doc.name, doc.company)
        )
        allocation = _as_decimal(reference.get("allocated_amount"))
        grand_total = _as_decimal(invoice.get("grand_total"))
        if allocation <= 0 or grand_total <= 0:
            _set_reference_value(reference, "dgii_ir17_taxable_amount", 0)
            _set_reference_value(reference, "dgii_ir17_withheld_amount", 0)
            _set_reference_value(reference, "dgii_itbis_withheld_amount", 0)
            continue

        category = normalize_retention_category(
            reference.get("dgii_ir17_retention_category") or invoice.get("dgii_ir17_retention_category")
        )
        if category and not reference.get("dgii_ir17_retention_category"):
            _set_reference_value(
                reference,
                "dgii_ir17_retention_category",
                invoice.get("dgii_ir17_retention_category"),
            )
        taxable_cap = _as_decimal(invoice.get("dgii_ir17_taxable_amount"))
        configured_isr = configured["ISR"]
        configured_itbis = configured["ITBIS"]
        rate = (
            resolve_retention_rate(category, taxable_cap, configured_isr)
            if configured_isr > 0 and taxable_cap > 0
            else _retention_rate_for_payment(category, doc.get("posting_date"))
        )
        if configured_isr > 0 and category and not is_valid_retention_rate(category, rate):
            frappe.throw(
                _("La retención ISR configurada en la factura no coincide con la tasa permitida para su concepto."),
                frappe.ValidationError,
            )
        if category and rate > 0:
            _set_reference_value(reference, "dgii_ir17_rate", rate * 100)
        remaining_isr = max(configured_isr - previous["ISR"], Decimal("0.00"))
        remaining_itbis = max(configured_itbis - previous["ITBIS"], Decimal("0.00"))
        if previous["ISR"] > configured_isr + CENT or previous["ITBIS"] > configured_itbis + CENT:
            frappe.throw(
                _("Las retenciones contabilizadas exceden las configuradas en la factura {0}.").format(invoice_name),
                frappe.ValidationError,
            )

        manual = bool(reference.get("dgii_withholding_manual"))
        taxable = _as_decimal(reference.get("dgii_ir17_taxable_amount"))
        isr_withheld = _as_decimal(reference.get("dgii_ir17_withheld_amount"))
        itbis_withheld = _as_decimal(reference.get("dgii_itbis_withheld_amount"))
        if not manual:
            ratio = min(allocation / grand_total, Decimal("1"))
            is_final_allocation = allocation + CENT >= _as_decimal(invoice.get("outstanding_amount"))
            taxable = (
                _money(max(taxable_cap - previous["taxable"], Decimal("0.00")))
                if is_final_allocation and configured_isr > 0
                else _money(taxable_cap * ratio) if configured_isr > 0 else Decimal("0.00")
            )
            isr_withheld = (remaining_isr if is_final_allocation else _money(configured_isr * ratio)) if configured_isr > 0 else Decimal("0.00")
            itbis_withheld = remaining_itbis if is_final_allocation else _money(configured_itbis * ratio)
            isr_withheld = min(isr_withheld, remaining_isr)
            itbis_withheld = min(itbis_withheld, remaining_itbis)
            _set_reference_value(reference, "dgii_ir17_taxable_amount", taxable)
            _set_reference_value(reference, "dgii_ir17_withheld_amount", isr_withheld)
            _set_reference_value(reference, "dgii_itbis_withheld_amount", itbis_withheld)

        if manual and remaining_isr > 0 and configured_isr > 0 and isr_withheld <= 0:
            frappe.throw(
                _("La factura tiene ISR configurado y esta cuota debe registrar la retención efectivamente practicada."),
                frappe.ValidationError,
            )
        if manual and remaining_itbis > 0 and configured_itbis > 0 and itbis_withheld <= 0:
            frappe.throw(
                _("La factura tiene ITBIS retenido configurado y esta cuota debe registrar la retención efectivamente practicada."),
                frappe.ValidationError,
            )

        if isr_withheld > 0:
            if not category or taxable <= 0:
                frappe.throw(
                    _("Completa en la referencia la categoría IR-6 y la base imponible del ISR retenido."),
                    frappe.ValidationError,
                )
            if configured_isr <= 0 or isr_withheld > remaining_isr + CENT:
                frappe.throw(
                    _("El ISR retenido en este pago excede el saldo de retención configurado para {0}.").format(
                        invoice_name
                    ),
                    frappe.ValidationError,
                )
            taxable_remaining = max(taxable_cap - previous["taxable"], Decimal("0.00"))
            if taxable > taxable_remaining + CENT:
                frappe.throw(
                    _("La base sujeta del pago excede el monto sujeto configurado para {0}.").format(invoice_name),
                    frappe.ValidationError,
                )
            previous["taxable"] += taxable
            previous["ISR"] += isr_withheld
            totals["ISR"] += isr_withheld * _as_decimal(invoice.get("conversion_rate") or 1)

        if itbis_withheld > 0:
            if configured_itbis <= 0 or itbis_withheld > remaining_itbis + CENT:
                frappe.throw(
                    _("El ITBIS retenido en este pago excede el saldo configurado para {0}.").format(invoice_name),
                    frappe.ValidationError,
                )
            previous["ITBIS"] += itbis_withheld
            totals["ITBIS"] += itbis_withheld * _as_decimal(invoice.get("conversion_rate") or 1)

        if (isr_withheld > 0 or itbis_withheld > 0) and not normalize_payment_method_for_ir6(
            doc.get("dgii_payment_method")
        ):
            frappe.throw(
                _("Selecciona la forma de pago real de DGII en el Payment Entry que aplica una retención."),
                frappe.ValidationError,
            )

    _append_retention_tax_rows(doc, totals)


def validate_construction_payment_entry(doc, method=None):
    """Revalidate construction withholding after standard Payment Entry validation."""
    if not doc.get("dgii_construction_withholding"):
        return
    if doc.get("payment_type") != "Pay" or doc.get("references"):
        frappe.throw(
            _("El pago a maestro/ajustero sin NCF debe ser un Payment Entry tipo Pay sin facturas vinculadas."),
            frappe.ValidationError,
        )
    gross = _as_decimal(doc.get("dgii_construction_gross_amount"))
    withheld = _as_decimal(doc.get("dgii_construction_isr_withheld"))
    rate = _construction_rate(doc.get("dgii_construction_payment_type"), doc.get("posting_date"))
    expected = _money(gross * rate)
    if gross <= 0 or abs(expected - withheld) > CENT or _as_decimal(doc.get("dgii_construction_rate")) != rate * 100:
        frappe.throw(
            _("La tasa de construcción guardada no coincide con el tipo de operación y la fecha del pago."),
            frappe.ValidationError,
        )


def validate_payment_withholding_accounts(settings):
    for fieldname in RETENTION_ACCOUNT_FIELDS.values():
        account_name = settings.get(fieldname)
        if not account_name:
            continue
        account = frappe.db.get_value(
            "Account", account_name, ["company", "is_group", "root_type", "account_currency"], as_dict=True
        )
        company_currency = frappe.db.get_value("Company", settings.company, "default_currency")
        if (
            not account
            or account.company != settings.company
            or account.is_group
            or account.root_type != "Liability"
            or account.account_currency != company_currency
        ):
            frappe.throw(
                _("Cada cuenta para retenciones debe ser una cuenta contable de pasivo, de detalle y de la misma empresa."),
                frappe.ValidationError,
            )


def ensure_withholding_accounts_for_settings(settings):
    """Create missing company-specific retention liabilities and link them in ECF Settings."""
    company = settings.get("company")
    if not company:
        return {}
    company_info = frappe.db.get_value("Company", company, ["abbr", "default_currency"], as_dict=True)
    if not company_info:
        return {}
    parent_account = _liability_parent_account(company)
    updates = {}
    for retention_type, fieldname in RETENTION_ACCOUNT_FIELDS.items():
        account_name = settings.get(fieldname)
        if account_name:
            continue
        label = RETENTION_ACCOUNT_NAMES[retention_type]
        account = frappe.db.get_value("Account", {"company": company, "account_name": label}, "name")
        if not account:
            account_doc = frappe.new_doc("Account")
            account_doc.update(
                {
                    "account_name": label,
                    "company": company,
                    "parent_account": parent_account,
                    "root_type": "Liability",
                    "report_type": "Balance Sheet",
                    "account_type": "Tax",
                    "is_group": 0,
                }
            )
            account_doc.insert(ignore_permissions=True)
            account = account_doc.name
        updates[fieldname] = account
    if updates:
        frappe.db.set_value("ECF Settings", company, updates, update_modified=False)
        for fieldname, account_name in updates.items():
            settings.set(fieldname, account_name)
    validate_payment_withholding_accounts(settings)
    return {fieldname: settings.get(fieldname) for fieldname in RETENTION_ACCOUNT_FIELDS.values()}


def ensure_withholding_accounts_for_all_settings():
    for name in frappe.get_all("ECF Settings", pluck="name"):
        settings = frappe.get_doc("ECF Settings", name)
        ensure_withholding_accounts_for_settings(settings)


def _prepare_construction_payment(doc):
    if doc.get("references"):
        frappe.throw(
            _("Los pagos de maestros/ajusteros sin NCF no pueden vincularse a una factura de compra."),
            frappe.ValidationError,
        )
    if doc.get("party_type") != "Supplier" or not doc.get("party"):
        frappe.throw(_("Selecciona el proveedor/beneficiario del pago de construcción."), frappe.ValidationError)
    if not normalize_payment_method_for_ir6(doc.get("dgii_payment_method")):
        frappe.throw(
            _("Selecciona la forma de pago real para incluir la retención de construcción en IR-6."),
            frappe.ValidationError,
        )

    supplier = frappe.db.get_value(
        "Supplier", doc.party, ["supplier_name", "tax_id"], as_dict=True
    )
    beneficiary_name = doc.get("dgii_construction_beneficiary_name") or (supplier.supplier_name if supplier else "")
    beneficiary_id = doc.get("dgii_construction_beneficiary_id") or (supplier.tax_id if supplier else "")
    digits = re.sub(r"\D", "", str(beneficiary_id or ""))
    if not beneficiary_name or len(digits) != 11:
        frappe.throw(
            _("Registra el nombre y la cédula de 11 dígitos del maestro/ajustero para el anexo anual."),
            frappe.ValidationError,
        )

    gross = _money(doc.get("dgii_construction_gross_amount"))
    if gross <= 0:
        frappe.throw(
            _("Indica el monto bruto sujeto a retención; no uses automáticamente el neto pagado como base."),
            frappe.ValidationError,
        )
    if abs(gross - _money(doc.get("paid_amount"))) > CENT:
        frappe.throw(
            _("El monto bruto de construcción debe coincidir con el monto bruto del Payment Entry antes de descontar ISR."),
            frappe.ValidationError,
        )
    payment_kind = doc.get("dgii_construction_payment_type")
    rate = _construction_rate(payment_kind, doc.get("posting_date"))
    if not rate:
        frappe.throw(_("Selecciona el tipo de operación de construcción antes de registrar el pago."), frappe.ValidationError)
    withheld = _money(gross * rate)
    _set_doc_value(doc, "dgii_construction_beneficiary_name", beneficiary_name)
    _set_doc_value(doc, "dgii_construction_beneficiary_id", digits)
    _set_doc_value(doc, "dgii_construction_isr_withheld", withheld)
    _set_doc_value(doc, "dgii_construction_rate", rate * 100)
    _append_retention_tax_rows(doc, {"CONSTRUCTION_ISR": withheld * _as_decimal(doc.get("source_exchange_rate") or 1)})


def _validate_purchase_invoice_allocations(doc, references):
    totals = {}
    for reference in references:
        invoice_name = reference.get("reference_name")
        if invoice_name:
            totals[invoice_name] = totals.get(invoice_name, Decimal("0.00")) + _as_decimal(
                reference.get("allocated_amount")
            )
    states = {}
    for invoice_name in sorted(totals):
        state = lock_purchase_invoice_state(invoice_name)
        if not state:
            frappe.throw(_("No existe la factura de compra {0}.").format(invoice_name), frappe.ValidationError)
        states[invoice_name] = state
        allocated = totals[invoice_name]
        invoice = frappe.get_doc("Purchase Invoice", invoice_name)
        if (
            state.get("docstatus", invoice.docstatus) != 1
            or state.get("company", invoice.company) != doc.company
            or state.get("is_return", invoice.is_return)
        ):
            frappe.throw(_("La factura de compra {0} no está contabilizada o no es válida para este pago.").format(invoice_name))
        if allocated > _as_decimal(state.get("outstanding_amount")):
            frappe.throw(
                _("La suma asignada excede el saldo pendiente de la factura de compra {0}.").format(invoice_name),
                frappe.ValidationError,
            )
    return states


def _invoice_retention_configuration(invoice):
    itbis = sum(
        (_as_decimal(item.get("dgii_itbis_withheld")) for item in (invoice.get("items") or [])),
        Decimal("0.00"),
    )
    isr = sum(
        (_as_decimal(item.get("dgii_isr_withheld")) for item in (invoice.get("items") or [])),
        Decimal("0.00"),
    )
    category = normalize_retention_category(invoice.get("dgii_ir17_retention_category"))
    taxable = _as_decimal(invoice.get("dgii_ir17_taxable_amount"))
    if isr <= 0 and category and taxable > 0:
        isr = _money(taxable * RETENTION_RATES[category])
    if itbis <= 0 or isr <= 0:
        for tax in invoice.get("taxes") or []:
            if not tax.get("is_tax_withholding_account"):
                continue
            description = " ".join(
                str(tax.get(fieldname) or "") for fieldname in ("description", "account_head")
            ).casefold()
            if itbis <= 0 and "itbis" in description:
                itbis += _as_decimal(tax.get("tax_amount"))
            elif isr <= 0 and "isr" in description:
                isr += _as_decimal(tax.get("tax_amount"))
    return {"ITBIS": _money(itbis), "ISR": _money(isr)}


def _posted_invoice_withholdings(invoice_name, exclude_payment_entry=None, company=None):
    if hasattr(frappe.db, "sql"):
        rows = frappe.db.sql(
            """
            SELECT per.parent,
                   per.dgii_ir17_taxable_amount,
                   per.dgii_ir17_withheld_amount,
                   per.dgii_itbis_withheld_amount
            FROM `tabPayment Entry Reference` per
            INNER JOIN `tabPayment Entry` pe ON pe.name = per.parent
            WHERE per.parenttype = 'Payment Entry'
              AND per.docstatus = 1
              AND per.reference_doctype = 'Purchase Invoice'
              AND per.reference_name = %s
              AND pe.company = %s
              AND pe.docstatus = 1
              AND pe.payment_type = 'Pay'
              AND pe.name != %s
            FOR UPDATE
            """,
            (invoice_name, company, exclude_payment_entry or ""),
            as_dict=True,
        )
        return {
            "taxable": sum((_as_decimal(row.dgii_ir17_taxable_amount) for row in rows), Decimal("0.00")),
            "ISR": sum((_as_decimal(row.dgii_ir17_withheld_amount) for row in rows), Decimal("0.00")),
            "ITBIS": sum((_as_decimal(row.dgii_itbis_withheld_amount) for row in rows), Decimal("0.00")),
        }

    references = frappe.get_all(
        "Payment Entry Reference",
        filters={
            "parenttype": "Payment Entry",
            "docstatus": 1,
            "reference_doctype": "Purchase Invoice",
            "reference_name": invoice_name,
        },
        fields=[
            "parent",
            "dgii_ir17_taxable_amount",
            "dgii_ir17_withheld_amount",
            "dgii_itbis_withheld_amount",
        ],
    )
    parent_names = list({row.parent for row in references if row.parent != exclude_payment_entry})
    if not parent_names:
        return {"taxable": Decimal("0.00"), "ISR": Decimal("0.00"), "ITBIS": Decimal("0.00")}
    valid_parents = set(
        frappe.get_all(
            "Payment Entry",
            filters={"name": ["in", parent_names], "company": frappe.db.get_value("Purchase Invoice", invoice_name, "company"), "docstatus": 1, "payment_type": "Pay"},
            pluck="name",
        )
    )
    applicable = [row for row in references if row.parent in valid_parents]
    return {
        "taxable": sum((_as_decimal(row.get("dgii_ir17_taxable_amount")) for row in applicable), Decimal("0.00")),
        "ISR": sum((_as_decimal(row.get("dgii_ir17_withheld_amount")) for row in applicable), Decimal("0.00")),
        "ITBIS": sum((_as_decimal(row.get("dgii_itbis_withheld_amount")) for row in applicable), Decimal("0.00")),
    }


def _append_retention_tax_rows(doc, totals):
    company_amounts = {kind: _money(totals.get(kind, 0)) for kind in RETENTION_ACCOUNT_FIELDS}
    company_amounts = {kind: amount for kind, amount in company_amounts.items() if amount > 0}
    if not company_amounts:
        return
    settings = frappe.db.get_value(
        "ECF Settings",
        doc.company,
        list(RETENTION_ACCOUNT_FIELDS.values()),
        as_dict=True,
    )
    if not settings:
        frappe.throw(_("Crea ECF Settings para la empresa antes de registrar retenciones."), frappe.ValidationError)
    company_currency = frappe.db.get_value("Company", doc.company, "default_currency")
    payment_currency = doc.get("paid_from_account_currency")
    if not payment_currency and doc.get("paid_from"):
        payment_currency = frappe.db.get_value("Account", doc.paid_from, "account_currency")
    source_exchange_rate = _as_decimal(doc.get("source_exchange_rate") or 1)
    if (
        payment_currency
        and company_currency
        and payment_currency != company_currency
    ) or abs(source_exchange_rate - 1) > Decimal("0.0001"):
        frappe.throw(
            _("La retención automática requiere que la cuenta de salida esté en moneda base de la empresa."),
            frappe.ValidationError,
        )

    for kind, company_amount in company_amounts.items():
        account = settings.get(RETENTION_ACCOUNT_FIELDS[kind])
        if not account:
            frappe.throw(
                _("No está configurada la cuenta de pasivo para la retención {0} en ECF Settings.").format(kind),
                frappe.ValidationError,
            )
        doc.append(
            "taxes",
            {
                "category": "Total",
                "charge_type": "Actual",
                "add_deduct_tax": "Deduct",
                "account_head": account,
                "description": RETENTION_ACCOUNT_NAMES[kind],
                "rate": 0,
                "tax_amount": company_amount,
                "base_tax_amount": company_amount,
                "tax_amount_after_discount_amount": company_amount,
                "base_tax_amount_after_discount_amount": company_amount,
                "included_in_paid_amount": 0,
                "is_tax_withholding_account": 0,
                "dont_recompute_tax": 1,
                "dgii_withholding_generated": 1,
                "dgii_withholding_type": kind,
                "cost_center": doc.get("cost_center"),
            },
        )


def _liability_parent_account(company):
    groups = frappe.get_all(
        "Account",
        filters={"company": company, "root_type": "Liability", "is_group": 1},
        fields=["name", "account_name", "lft"],
        order_by="lft asc",
    )
    preferred = (
        "Duties and Taxes",
        "Impuestos y Aranceles",
        "IMPUESTOS Y ARANCELES",
        "Current Liabilities",
        "Other Current Liabilities",
        "Pasivo circulante",
    )
    for label in preferred:
        match = next((row for row in groups if row.account_name == label), None)
        if match:
            return match.name
    if groups:
        return groups[0].name
    frappe.throw(_("No existe un grupo de cuentas de pasivo para crear las cuentas de retención."), frappe.ValidationError)


def _remove_generated_tax_rows(doc):
    existing = list(doc.get("taxes") or [])
    if not existing:
        return
    doc.set("taxes", [row for row in existing if not row.get("dgii_withholding_generated")])


def _set_reference_value(reference, fieldname, value):
    if hasattr(reference, "set"):
        reference.set(fieldname, value)
    elif isinstance(reference, dict):
        reference[fieldname] = value
    else:
        setattr(reference, fieldname, value)


def _set_doc_value(doc, fieldname, value):
    if hasattr(doc, "set"):
        doc.set(fieldname, value)
    elif isinstance(doc, dict):
        doc[fieldname] = value
    else:
        setattr(doc, fieldname, value)


def _money(value):
    return _as_decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def _construction_rate(payment_kind, posting_date):
    payment_kind = str(payment_kind or "")
    if payment_kind.startswith("DISTRIBUTION"):
        return CONSTRUCTION_DISTRIBUTION_RATE
    if payment_kind.startswith("LABOR"):
        if str(posting_date or "") < "2026-07-01":
            return CONSTRUCTION_ISR_PRE_JULY_2026_RATE
        return CONSTRUCTION_ISR_RATE
    return Decimal("0.00")


def _retention_rate_for_payment(category, posting_date):
    return RETENTION_RATES.get(category, Decimal("0.00"))


def normalize_payment_method_for_ir6(value):
    from dgii_encf.dgii_fiscal_reports.ir17_reporting import normalize_ir6_payment_form

    return normalize_ir6_payment_form(value)