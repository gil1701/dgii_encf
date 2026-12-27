from decimal import Decimal, ROUND_HALF_UP
import re

import frappe
from frappe import _

from dgii_encf.dgii_fiscal_reports.ir17_reporting import (
    is_valid_retention_rate,
    normalize_retention_category,
)
from dgii_encf.dgii_fiscal_reports.payment_entries import (
    get_dgii_payment_method_for_mode,
    lock_purchase_invoice_state,
    validate_purchase_outstanding_currency,
)
from dgii_encf.dgii_fiscal_reports.reporting import _as_decimal


CENT = Decimal("0.01")
CONSTRUCTION_ISR_RATE = Decimal("0.03")
CONSTRUCTION_ISR_PRE_JULY_2026_RATE = Decimal("0.02")
CONSTRUCTION_DISTRIBUTION_RATE = Decimal("0.02")
IR17_TO_606_RETENTION_TYPES = {
    "1 - Alquileres": "1 - Alquileres",
    "2 - Honorarios por servicios independientes": "2 - Honorarios por servicios",
    "12 - Pagos a proveedores del Estado (Ley 253-12)": "7 - Retención por proveedores del Estado",
    "13 - Juegos telefónicos": "8 - Juegos telefónicos",
    "19 - Intereses de entidades financieras a personas jurídicas residentes": (
        "5 - Intereses pagados a personas jurídicas residentes"
    ),
    "20 - Intereses de entidades financieras a personas físicas residentes": (
        "6 - Intereses pagados a personas físicas residentes"
    ),
    "21 - Compra de ganado bovino a proveedores informales": (
        "9 - Retenciones subsector de ganadería de carne bovina"
    ),
}


def prepare_payment_entry_withholdings(doc, method=None):
    """Prepare DGII metadata and use ERPNext Tax Withholding Entry as the amount source."""
    _remove_generated_tax_rows(doc)
    if doc.get("payment_type") == "Receive":
        _prepare_sales_invoice_607_withholdings(doc)
        return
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
    previous_actual_withholdings = {}
    current_actual_withholdings = {}
    actual_history_loaded = set()
    for reference in references:
        invoice_name = reference.get("reference_name")
        invoice = invoices.setdefault(invoice_name, frappe.get_doc("Purchase Invoice", invoice_name))
        if invoice_name in invoice_states:
            _set_doc_value(invoice, "outstanding_amount", invoice_states[invoice_name].get("outstanding_amount"))
        configured = _invoice_retention_configuration(invoice)
        previous = previous_withholdings.setdefault(
            invoice_name, _posted_invoice_withholdings(invoice_name, doc.name, doc.company)
        )
        actual_previous = previous_actual_withholdings.setdefault(
            invoice_name, {"taxable": Decimal("0.00"), "ISR": Decimal("0.00"), "ITBIS": Decimal("0.00")}
        )
        actual_values = (
            _as_decimal(reference.get("dgii_ir17_actual_taxable_amount")),
            _as_decimal(reference.get("dgii_ir17_actual_withheld_amount")),
            _as_decimal(reference.get("dgii_itbis_actual_withheld_amount")),
        )
        if any(actual_values) and invoice_name not in actual_history_loaded:
            actual_previous.update(_posted_actual_invoice_withholdings(invoice_name, doc.name, doc.company))
            actual_history_loaded.add(invoice_name)
        actual_current = current_actual_withholdings.setdefault(
            invoice_name, {"taxable": Decimal("0.00"), "ISR": Decimal("0.00"), "ITBIS": Decimal("0.00")}
        )
        actual_prior = {
            key: actual_previous[key] + actual_current[key]
            for key in ("taxable", "ISR", "ITBIS")
        }
        allocation = _as_decimal(reference.get("allocated_amount"))
        _validate_actual_purchase_withholdings(reference, configured, actual_prior, invoice_name, allocation)
        actual_current["taxable"] += _as_decimal(reference.get("dgii_ir17_actual_taxable_amount"))
        actual_current["ISR"] += _as_decimal(reference.get("dgii_ir17_actual_withheld_amount"))
        actual_current["ITBIS"] += _as_decimal(reference.get("dgii_itbis_actual_withheld_amount"))
        grand_total = (
            _invoice_total_in_party_currency(invoice, doc)
            if allocation > 0 and (configured["ISR"] > 0 or configured["ITBIS"] > 0)
            else _as_decimal(invoice.get("grand_total"))
        )
        if allocation <= 0 or grand_total <= 0:
            _set_reference_value(reference, "dgii_ir17_taxable_amount", 0)
            _set_reference_value(reference, "dgii_ir17_withheld_amount", 0)
            _set_reference_value(reference, "dgii_itbis_withheld_amount", 0)
            continue

        category = configured["category"]
        taxable_cap = configured["taxable"]
        configured_isr = configured["ISR"]
        configured_itbis = configured["ITBIS"]
        rate = configured["rate"]
        if configured_isr > 0 and category and not is_valid_retention_rate(category, rate):
            frappe.throw(
                _("La retención ISR configurada en la factura no coincide con la tasa permitida para su concepto."),
                frappe.ValidationError,
            )
        _set_reference_value(reference, "dgii_ir17_rate", rate * 100 if category and rate > 0 else 0)
        remaining_isr = max(configured_isr - previous["ISR"], Decimal("0.00"))
        remaining_itbis = max(configured_itbis - previous["ITBIS"], Decimal("0.00"))
        if previous["ISR"] > configured_isr + CENT or previous["ITBIS"] > configured_itbis + CENT:
            frappe.throw(
                _("Las retenciones contabilizadas exceden las configuradas en la factura {0}.").format(invoice_name),
                frappe.ValidationError,
            )

        ratio = min(allocation / grand_total, Decimal("1"))
        is_final_allocation = allocation + CENT >= _as_decimal(invoice.get("outstanding_amount"))
        taxable = (
            _money(max(taxable_cap - previous["taxable"], Decimal("0.00")))
            if is_final_allocation and configured_isr > 0
            else _money(taxable_cap * ratio) if configured_isr > 0 else Decimal("0.00")
        )
        isr_withheld = (
            remaining_isr if is_final_allocation else _money(configured_isr * ratio)
        ) if configured_isr > 0 else Decimal("0.00")
        itbis_withheld = remaining_itbis if is_final_allocation else _money(configured_itbis * ratio)
        isr_withheld = min(isr_withheld, remaining_isr)
        itbis_withheld = min(itbis_withheld, remaining_itbis)

        _set_reference_value(reference, "dgii_ir17_retention_category", category or "")
        _set_reference_value(reference, "dgii_ir17_taxable_amount", taxable)
        _set_reference_value(reference, "dgii_ir17_withheld_amount", isr_withheld)
        _set_reference_value(reference, "dgii_itbis_withheld_amount", itbis_withheld)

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

        if itbis_withheld > 0:
            if configured_itbis <= 0 or itbis_withheld > remaining_itbis + CENT:
                frappe.throw(
                    _("El ITBIS retenido en este pago excede el saldo configurado para {0}.").format(invoice_name),
                    frappe.ValidationError,
                )
            previous["ITBIS"] += itbis_withheld

        if isr_withheld > 0 or itbis_withheld > 0:
            payment_method = get_dgii_payment_method_for_mode(doc.get("mode_of_payment"), frappe)
            if not normalize_payment_method_for_ir6(payment_method):
                frappe.throw(
                    _("Selecciona una forma de pago admitida por IR-6 para registrar la retención de esta referencia."),
                    frappe.ValidationError,
                )

def validate_construction_payment_entry(doc, method=None):
    """Revalidate construction withholding after standard Payment Entry validation."""
    if not doc.get("dgii_construction_withholding"):
        return
    if doc.get("payment_type") != "Pay" or doc.get("references"):
        frappe.throw(
            _("El pago a maestro/ajustero sin NCF debe ser un comprobante de pago tipo Pago y no tener facturas vinculadas."),
            frappe.ValidationError,
        )
    gross = _as_decimal(doc.get("dgii_construction_gross_amount"))
    expected_rate = _construction_rate(doc.get("dgii_construction_payment_type"), doc.get("posting_date"))
    native = native_withholding_totals(doc)["ISR"]
    if (
        gross <= 0
        or native["withheld"] <= 0
        or abs(native["taxable"] - gross) > CENT
        or abs(native["rate"] - expected_rate) > Decimal("0.0001")
        or abs(_money(gross * expected_rate) - native["withheld"]) > CENT
        or normalize_retention_category(native["category"]) != "18"
    ):
        frappe.throw(
            _("La retención nativa de ERPNext no coincide con la base y la tasa del tipo de pago de construcción."),
            frappe.ValidationError,
        )
    _set_doc_value(doc, "dgii_construction_isr_withheld", native["withheld"])
    _set_doc_value(doc, "dgii_construction_rate", native["rate"] * 100)


def _prepare_construction_payment(doc):
    if doc.get("references"):
        frappe.throw(
            _("Los pagos de maestros/ajusteros sin NCF no pueden vincularse a una factura de compra."),
            frappe.ValidationError,
        )
    if doc.get("party_type") != "Supplier" or not doc.get("party"):
        frappe.throw(_("Selecciona el proveedor/beneficiario del pago de construcción."), frappe.ValidationError)
    payment_method = get_dgii_payment_method_for_mode(doc.get("mode_of_payment"), frappe)
    if not normalize_payment_method_for_ir6(payment_method):
        frappe.throw(
            _("Selecciona la forma de pago real para incluir la retención de construcción en IR-6."),
            frappe.ValidationError,
        )

    supplier = frappe.db.get_value(
        "Supplier", doc.party, ["supplier_name", "tax_id", "tax_withholding_category"], as_dict=True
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
            _("El monto bruto de construcción debe coincidir con el monto bruto del comprobante de pago antes de descontar ISR."),
            frappe.ValidationError,
        )
    payment_kind = doc.get("dgii_construction_payment_type")
    rate = _construction_rate(payment_kind, doc.get("posting_date"))
    if not rate:
        frappe.throw(_("Selecciona el tipo de operación de construcción antes de registrar el pago."), frappe.ValidationError)
    category_name = str(doc.get("tax_withholding_category") or (supplier or {}).get("tax_withholding_category") or "").strip()
    if not category_name:
        frappe.throw(
            _("Selecciona una categoría de retención de ISR en el comprobante de pago o en el proveedor."),
            frappe.ValidationError,
        )
    category = frappe.get_cached_doc("Tax Withholding Category", category_name)
    if str(category.get("dgii_withholding_type") or "").strip().upper() != "ISR":
        frappe.throw(
            _("La categoría de retención del pago de construcción debe estar clasificada como ISR para la DGII."),
            frappe.ValidationError,
        )
    if normalize_retention_category(category.get("dgii_ir17_retention_category")) != "18":
        frappe.throw(
            _("La categoría de retención del pago de construcción debe corresponder a la casilla 18 del IR-6."),
            frappe.ValidationError,
        )

    company_currency = frappe.db.get_value("Company", doc.company, "default_currency")
    payment_currency = doc.get("paid_from_account_currency")
    if not payment_currency and doc.get("paid_from"):
        payment_currency = frappe.db.get_value("Account", doc.paid_from, "account_currency")
    if (
        payment_currency and company_currency and payment_currency != company_currency
    ) or abs(_as_decimal(doc.get("source_exchange_rate") or 1) - 1) > Decimal("0.0001"):
        frappe.throw(
            _("La retención de construcción requiere una cuenta de salida en moneda base de la empresa."),
            frappe.ValidationError,
        )

    _set_doc_value(doc, "tax_withholding_category", category_name)
    _set_doc_value(doc, "apply_tds", 1)
    _set_doc_value(doc, "dgii_construction_beneficiary_name", beneficiary_name)
    _set_doc_value(doc, "dgii_construction_beneficiary_id", digits)
    _set_doc_value(doc, "dgii_construction_isr_withheld", 0)
    _set_doc_value(doc, "dgii_construction_rate", 0)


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
        validate_purchase_outstanding_currency(doc, invoice, invoice_name, frappe)
        if allocated > _as_decimal(state.get("outstanding_amount")):
            frappe.throw(
                _("La suma asignada excede el saldo pendiente de la factura de compra {0}.").format(invoice_name),
                frappe.ValidationError,
            )
    return states


def _invoice_retention_configuration(invoice):
    native = native_withholding_totals(invoice)
    conversion_rate = _as_decimal(invoice.get("conversion_rate"))
    if conversion_rate == 0:
        has_amounts = any(native[kind]["withheld"] or native[kind]["taxable"] for kind in ("ISR", "ITBIS"))
        company_currency = invoice.get("company_currency") if has_amounts else None
        if has_amounts and not company_currency and invoice.get("company"):
            company_currency = frappe.db.get_value("Company", invoice.get("company"), "default_currency")
        if not has_amounts or (invoice.get("currency") and invoice.get("currency") == company_currency):
            conversion_rate = Decimal("1")
    if conversion_rate <= 0:
        frappe.throw(
            _("La tasa de conversión de la factura {0} debe ser positiva para consultar los registros de retención.").format(invoice.get("name") or ""),
            frappe.ValidationError,
        )

    native_isr = native["ISR"]
    return {
        "taxable": _money(native_isr["taxable"] / conversion_rate),
        "ISR": _money(native_isr["withheld"] / conversion_rate),
        "ITBIS": _money(native["ITBIS"]["withheld"] / conversion_rate),
        "rate": native_isr["rate"],
        "category": native_isr["category"],
    }


def _validate_actual_purchase_withholdings(reference, configured, previous, invoice_name, allocation):
    actual_taxable = _money(reference.get("dgii_ir17_actual_taxable_amount"))
    actual_isr = _money(reference.get("dgii_ir17_actual_withheld_amount"))
    actual_itbis = _money(reference.get("dgii_itbis_actual_withheld_amount"))
    amounts = (actual_taxable, actual_isr, actual_itbis)
    if any(amount < 0 for amount in amounts):
        frappe.throw(
            _("Los importes reales de retención no pueden ser negativos."),
            frappe.ValidationError,
        )

    if not any(amounts):
        return
    if not _is_checked(reference.get("dgii_actual_withholdings_confirmed")):
        frappe.throw(
            _("Confirma que las retenciones de esta cuota coinciden con el soporte real antes de guardar."),
            frappe.ValidationError,
        )
    if allocation <= 0:
        frappe.throw(
            _("No puedes registrar retenciones reales en una referencia sin importe asignado."),
            frappe.ValidationError,
        )
    if actual_isr + actual_itbis > allocation + CENT:
        frappe.throw(
            _("Las retenciones reales de la cuota no pueden exceder el importe asignado a la factura {0}.").format(
                invoice_name
            ),
            frappe.ValidationError,
        )
    if bool(actual_taxable) != bool(actual_isr):
        frappe.throw(
            _("Completa tanto la base sujeta como el ISR realmente retenido en esta cuota."),
            frappe.ValidationError,
        )

    if actual_isr:
        category = configured["category"]
        rate = configured["rate"]
        if not category or configured["ISR"] <= 0 or not is_valid_retention_rate(category, rate):
            frappe.throw(
                _("La factura {0} no tiene una categoría/tasa ISR nativa válida para validar el importe real.").format(
                    invoice_name
                ),
                frappe.ValidationError,
            )
        remaining_isr = max(configured["ISR"] - previous["ISR"], Decimal("0.00"))
        remaining_taxable = max(configured["taxable"] - previous["taxable"], Decimal("0.00"))
        if actual_isr > remaining_isr + CENT:
            frappe.throw(
                _("El ISR real de esta cuota excede el saldo configurado para la factura {0}.").format(invoice_name),
                frappe.ValidationError,
            )
        if actual_taxable > remaining_taxable + CENT:
            frappe.throw(
                _("La base ISR real de esta cuota excede el saldo sujeto configurado para la factura {0}.").format(
                    invoice_name
                ),
                frappe.ValidationError,
            )
        expected_isr = _money(actual_taxable * rate)
        if abs(expected_isr - actual_isr) > CENT * 2:
            frappe.throw(
                _("El ISR real no concuerda con la base y tasa de la categoría nativa configurada para {0}.").format(
                    invoice_name
                ),
                frappe.ValidationError,
            )

    if actual_itbis:
        remaining_itbis = max(configured["ITBIS"] - previous["ITBIS"], Decimal("0.00"))
        if configured["ITBIS"] <= 0 or actual_itbis > remaining_itbis + CENT:
            frappe.throw(
                _("El ITBIS real de esta cuota excede el saldo configurado para la factura {0}.").format(invoice_name),
                frappe.ValidationError,
            )


def _posted_actual_invoice_withholdings(invoice_name, exclude_payment_entry=None, company=None):
    reference_meta = frappe.get_meta("Payment Entry Reference")
    required_fields = (
        "dgii_actual_withholdings_confirmed",
        "dgii_ir17_actual_taxable_amount",
        "dgii_ir17_actual_withheld_amount",
        "dgii_itbis_actual_withheld_amount",
    )
    if not all(reference_meta.has_field(fieldname) for fieldname in required_fields):
        return {"taxable": Decimal("0.00"), "ISR": Decimal("0.00"), "ITBIS": Decimal("0.00")}
    if hasattr(frappe.db, "sql"):
        rows = frappe.db.sql(
            """
            SELECT per.parent,
                   per.dgii_ir17_actual_taxable_amount AS taxable,
                   per.dgii_ir17_actual_withheld_amount AS isr,
                   per.dgii_itbis_actual_withheld_amount AS itbis
            FROM `tabPayment Entry Reference` per
            INNER JOIN `tabPayment Entry` pe ON pe.name = per.parent
            WHERE per.parenttype = 'Payment Entry'
              AND per.docstatus = 1
              AND per.reference_doctype = 'Purchase Invoice'
              AND per.reference_name = %s
              AND per.dgii_actual_withholdings_confirmed = 1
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
            "taxable": sum((_as_decimal(row.taxable) for row in rows), Decimal("0.00")),
            "ISR": sum((_as_decimal(row.isr) for row in rows), Decimal("0.00")),
            "ITBIS": sum((_as_decimal(row.itbis) for row in rows), Decimal("0.00")),
        }

    references = frappe.get_all(
        "Payment Entry Reference",
        filters={
            "parenttype": "Payment Entry",
            "docstatus": 1,
            "reference_doctype": "Purchase Invoice",
            "reference_name": invoice_name,
            "dgii_actual_withholdings_confirmed": 1,
        },
        fields=[
            "parent",
            "dgii_ir17_actual_taxable_amount",
            "dgii_ir17_actual_withheld_amount",
            "dgii_itbis_actual_withheld_amount",
        ],
    )
    parent_names = list({row.parent for row in references if row.parent != exclude_payment_entry})
    if not parent_names:
        return {"taxable": Decimal("0.00"), "ISR": Decimal("0.00"), "ITBIS": Decimal("0.00")}
    valid_parents = set(
        frappe.get_all(
            "Payment Entry",
            filters={"name": ["in", parent_names], "company": company, "docstatus": 1, "payment_type": "Pay"},
            pluck="name",
        )
    )
    applicable = [row for row in references if row.parent in valid_parents]
    return {
        "taxable": sum((_as_decimal(row.get("dgii_ir17_actual_taxable_amount")) for row in applicable), Decimal("0.00")),
        "ISR": sum((_as_decimal(row.get("dgii_ir17_actual_withheld_amount")) for row in applicable), Decimal("0.00")),
        "ITBIS": sum((_as_decimal(row.get("dgii_itbis_actual_withheld_amount")) for row in applicable), Decimal("0.00")),
    }


def _invoice_total_in_party_currency(invoice, payment):
    total = _as_decimal(invoice.get("grand_total"))
    invoice_currency = invoice.get("currency")
    is_receive = payment.get("payment_type") == "Receive"
    currency_field = "paid_from_account_currency" if is_receive else "paid_to_account_currency"
    account_field = "paid_from" if is_receive else "paid_to"
    party_currency = payment.get(currency_field)
    if not party_currency and payment.get(account_field):
        party_currency = frappe.db.get_value("Account", payment.get(account_field), "account_currency")
    if not invoice_currency or not party_currency:
        frappe.throw(
            _("No se puede determinar la moneda de la factura {0} o de la cuenta de la contraparte para prorratear la retención.").format(invoice.get("name") or ""),
            frappe.ValidationError,
        )
    if invoice_currency == party_currency:
        return total

    company_currency = invoice.get("company_currency") or frappe.db.get_value(
        "Company", payment.get("company"), "default_currency"
    )
    rate = _as_decimal(invoice.get("conversion_rate"))
    if not company_currency or party_currency != company_currency or rate <= 0:
        frappe.throw(
            _("No se puede determinar la conversión entre la moneda de la factura y la cuenta de la contraparte."),
            frappe.ValidationError,
        )
    base_total = _as_decimal(invoice.get("base_grand_total"))
    return base_total if base_total > 0 else total * rate


def _prepare_sales_invoice_607_withholdings(doc):
    references = [
        reference
        for reference in (doc.get("references") or [])
        if reference.get("reference_doctype") == "Sales Invoice"
    ]
    if not references:
        return

    invoices = {}
    previous_by_invoice = {}
    current_by_invoice = {}
    for reference in references:
        invoice_name = reference.get("reference_name")
        if invoice_name not in invoices:
            if hasattr(frappe.db, "sql"):
                frappe.db.sql(
                    "SELECT name FROM `tabSales Invoice` WHERE name = %s FOR UPDATE",
                    invoice_name,
                )
            invoices[invoice_name] = frappe.get_doc("Sales Invoice", invoice_name)
        invoice = invoices[invoice_name]
        if (
            int(invoice.get("docstatus") or 0) != 1
            or invoice.get("company") != doc.get("company")
            or _is_checked(invoice.get("is_return"))
        ):
            frappe.throw(
                _("La referencia {0} debe ser una factura de venta sometida y de la misma empresa.").format(invoice_name),
                frappe.ValidationError,
            )

        native = native_withholding_totals(invoice)
        conversion_rate = _as_decimal(invoice.get("conversion_rate") or 1)
        if conversion_rate <= 0 and any(native[kind]["withheld"] > 0 for kind in ("ITBIS", "ISR")):
            frappe.throw(
                _("La factura {0} necesita una tasa de conversión positiva para distribuir las retenciones.").format(invoice_name),
                frappe.ValidationError,
            )
        conversion_rate = conversion_rate or Decimal("1")
        configured = {
            "ITBIS": _money(native["ITBIS"]["withheld"] / conversion_rate),
            "ISR": _money(native["ISR"]["withheld"] / conversion_rate),
        }
        _set_reference_value(reference, "dgii_607_itbis_withheld_amount", 0)
        _set_reference_value(reference, "dgii_607_isr_withheld_amount", 0)
        if not any(configured.values()):
            continue

        total = _invoice_total_in_party_currency(invoice, doc)
        allocation = _as_decimal(reference.get("allocated_amount"))
        if total <= 0 or allocation <= 0:
            continue

        previous = previous_by_invoice.setdefault(
            invoice_name,
            _posted_sales_invoice_withholdings(invoice_name, doc.get("name"), doc.get("company")),
        )
        current = current_by_invoice.setdefault(
            invoice_name,
            {"allocated": Decimal("0.00"), "ITBIS": Decimal("0.00"), "ISR": Decimal("0.00")},
        )
        if previous["allocated"] + current["allocated"] + allocation > total + CENT:
            frappe.throw(
                _("Las asignaciones de pago exceden el total pendiente de la factura {0}.").format(invoice_name),
                frappe.ValidationError,
            )

        final_allocation = previous["allocated"] + current["allocated"] + allocation >= total - CENT
        ratio = min(allocation / total, Decimal("1.00"))
        amounts = {}
        for kind in ("ITBIS", "ISR"):
            remaining = max(configured[kind] - previous[kind] - current[kind], Decimal("0.00"))
            amounts[kind] = min(
                remaining if final_allocation else _money(configured[kind] * ratio),
                remaining,
            )

        _set_reference_value(reference, "dgii_607_itbis_withheld_amount", amounts["ITBIS"])
        _set_reference_value(reference, "dgii_607_isr_withheld_amount", amounts["ISR"])
        current["allocated"] += allocation
        current["ITBIS"] += amounts["ITBIS"]
        current["ISR"] += amounts["ISR"]


def _posted_sales_invoice_withholdings(invoice_name, exclude_payment_entry=None, company=None):
    if hasattr(frappe.db, "sql"):
        rows = frappe.db.sql(
            """
            SELECT per.allocated_amount,
                   per.dgii_607_itbis_withheld_amount,
                   per.dgii_607_isr_withheld_amount
            FROM `tabPayment Entry Reference` per
            INNER JOIN `tabPayment Entry` pe ON pe.name = per.parent
            WHERE per.parenttype = 'Payment Entry'
              AND per.docstatus = 1
              AND per.reference_doctype = 'Sales Invoice'
              AND per.reference_name = %s
              AND pe.company = %s
              AND pe.docstatus = 1
              AND pe.payment_type = 'Receive'
              AND pe.name != %s
            FOR UPDATE
            """,
            (invoice_name, company, exclude_payment_entry or ""),
            as_dict=True,
        )
    else:
        references = frappe.get_all(
            "Payment Entry Reference",
            filters={
                "parenttype": "Payment Entry",
                "docstatus": 1,
                "reference_doctype": "Sales Invoice",
                "reference_name": invoice_name,
            },
            fields=[
                "parent",
                "allocated_amount",
                "dgii_607_itbis_withheld_amount",
                "dgii_607_isr_withheld_amount",
            ],
        )
        parent_names = list(
            {row.parent for row in references if row.parent != exclude_payment_entry}
        )
        if not parent_names:
            rows = []
        else:
            valid_parents = set(
                frappe.get_all(
                    "Payment Entry",
                    filters={
                        "name": ["in", parent_names],
                        "company": company,
                        "docstatus": 1,
                        "payment_type": "Receive",
                    },
                    pluck="name",
                )
            )
            rows = [row for row in references if row.parent in valid_parents]
    return {
        "allocated": sum((_as_decimal(row.get("allocated_amount")) for row in rows), Decimal("0.00")),
        "ITBIS": sum((_as_decimal(row.get("dgii_607_itbis_withheld_amount")) for row in rows), Decimal("0.00")),
        "ISR": sum((_as_decimal(row.get("dgii_607_isr_withheld_amount")) for row in rows), Decimal("0.00")),
    }


def native_withholding_totals(doc):
    """Return company-currency amounts from ERPNext Tax Withholding Entry rows by DGII type."""
    totals = {
        kind: {"taxable": Decimal("0.00"), "withheld": Decimal("0.00"), "rates": set()}
        for kind in ("ISR", "ITBIS")
    }
    for entry in doc.get("tax_withholding_entries") or []:
        status = str(entry.get("status") or "").strip()
        if status in {"Cancelled", "Duplicate"}:
            continue
        category_name = str(entry.get("tax_withholding_category") or "").strip()
        if not category_name:
            continue
        category = frappe.get_cached_doc("Tax Withholding Category", category_name)
        kind = str(category.get("dgii_withholding_type") or "").strip().upper()
        if kind not in totals:
            continue
        taxable = _money(entry.get("taxable_amount"))
        withheld = _money(entry.get("withholding_amount"))
        if withheld <= 0:
            continue
        rate = _as_decimal(entry.get("tax_rate")) / 100
        if taxable <= 0 or rate <= 0:
            frappe.throw(
                _("El registro de retención de impuestos de {0} no tiene una base ni una tasa válidas.").format(category_name),
                frappe.ValidationError,
            )
        totals[kind]["taxable"] += taxable
        totals[kind]["withheld"] += withheld
        totals[kind]["rates"].add(rate)
        if kind == "ISR":
            ir6_category = str(category.get("dgii_ir17_retention_category") or "").strip()
            if not normalize_retention_category(ir6_category):
                frappe.throw(
                    _("Configura la casilla IR-6 en la categoría de retención {0} antes de usarla.").format(
                        category_name
                    ),
                    frappe.ValidationError,
                )
            totals[kind].setdefault("categories", set()).add(ir6_category)

    result = {}
    for kind, values in totals.items():
        rates = values.pop("rates")
        categories = values.pop("categories", set())
        if kind == "ISR" and len(rates) > 1:
            frappe.throw(
                _("Los registros de retención contienen tasas ISR distintas y no pueden clasificarse como una sola operación IR-6."),
                frappe.ValidationError,
            )
        if kind == "ISR" and len(categories) > 1:
            frappe.throw(
                _("Los registros de retención contienen varias casillas IR-6 para ISR; usa una categoría por operación."),
                frappe.ValidationError,
            )
        result[kind] = {
            "taxable": _money(values["taxable"]),
            "withheld": _money(values["withheld"]),
            "rate": next(iter(rates)) if rates else Decimal("0.00"),
            "category": next(iter(categories)) if categories else "",
        }

    # ERPNext's category engine calculates TDS on the item base. For a full
    # ITBIS withholding, the native tax table can instead deduct the ITBIS tax
    # row itself and tag it explicitly for DGII.
    tax_rows = doc.get("taxes") or []
    source_doctype = doc.get("doctype")
    if tax_rows and source_doctype in {"Purchase Invoice", "Sales Invoice"}:
        from dgii_encf.dgii_encf.doctype.ecf_sequence.tax_integration import (
            annotate_native_withholding_types,
            native_withholding_account_types_for_invoice,
        )

        account_types = native_withholding_account_types_for_invoice(doc, source_doctype)
        tax_rows = annotate_native_withholding_types(tax_rows, account_types, source_doctype)

    if tax_rows and result["ITBIS"]["withheld"] <= 0:
        from dgii_encf.dgii_encf.doctype.ecf_sequence.tax_integration import (
            native_withholding_deduction_totals_by_type,
        )

        itbis_rows = [
            tax
            for tax in tax_rows
            if str(tax.get("dgii_withholding_type") or "").strip().upper() == "ITBIS"
        ]
        if itbis_rows:
            itbis_totals = native_withholding_deduction_totals_by_type(
                itbis_rows,
                source_doctype=source_doctype if source_doctype in {"Purchase Invoice", "Sales Invoice"} else None,
            )["itbis"]
            result["ITBIS"]["taxable"] = _money(itbis_totals["base_amount"])
            result["ITBIS"]["withheld"] = _money(itbis_totals["base_amount"])
    return result


def get_invoice_606_isr_retention_type(invoice):
    """Return the 606 code, reusing the IR-6 category only for direct equivalents."""
    configured_types = {}
    for entry in invoice.get("tax_withholding_entries") or []:
        if str(entry.get("status") or "").strip() in {"Cancelled", "Duplicate"}:
            continue
        category_name = str(entry.get("tax_withholding_category") or "").strip()
        if not category_name:
            continue
        category = frappe.get_cached_doc("Tax Withholding Category", category_name)
        if str(category.get("dgii_withholding_type") or "").strip().upper() != "ISR":
            continue
        configured_type = str(category.get("dgii_606_isr_retention_type") or "").strip()
        ir17_type = str(category.get("dgii_ir17_retention_category") or "").strip()
        mapped_type = IR17_TO_606_RETENTION_TYPES.get(ir17_type, "")
        configured_code = configured_type.split(" - ", 1)[0].strip()
        mapped_code = mapped_type.split(" - ", 1)[0].strip()
        if mapped_type and configured_type and configured_code != mapped_code:
            frappe.throw(
                _("La clasificación ISR 606 de {0} contradice su categoría IR-6; deja vacío el tipo 606 para usar la equivalencia directa o corrige la configuración.").format(
                    category_name
                ),
                frappe.ValidationError,
            )
        retention_type = mapped_type or configured_type
        if not retention_type:
            continue
        code = retention_type.split(" - ", 1)[0].strip()
        if code not in {str(value) for value in range(1, 10)}:
            frappe.throw(
                _("La categoría {0} tiene un tipo ISR 606 inválido; selecciona un código del 1 al 9.").format(
                    category_name
                ),
                frappe.ValidationError,
            )
        configured_types[code] = retention_type
    if len(configured_types) > 1:
        frappe.throw(
            _("La factura contiene varias clasificaciones ISR 606; usa una sola clasificación por factura."),
            frappe.ValidationError,
        )
    return next(iter(configured_types.values()), "")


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


def _is_checked(value):
    return str(value or "").strip().casefold() in {"1", "true", "yes", "on"}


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


def normalize_payment_method_for_ir6(value):
    from dgii_encf.dgii_fiscal_reports.ir17_reporting import normalize_ir6_payment_form

    return normalize_ir6_payment_form(value)