import calendar
from datetime import date
from decimal import Decimal, InvalidOperation
import html
import json
import re

import frappe
from frappe import _

from dgii_encf.dgii_fiscal_reports.payment_entries import (
    LEGACY_SALES_INVOICE_PAYMENT_DGII_FIELD,
    MODE_OF_PAYMENT_DGII_FIELD,
    SALES_INVOICE_PAYMENT_DGII_FIELD,
    VALID_PAYMENT_METHODS,
    get_dgii_payment_method_for_mode,
    get_dgii_payment_methods_for_modes,
)


MODE_OF_PAYMENT_FIELD = MODE_OF_PAYMENT_DGII_FIELD
INVOICE_PAYMENT_FIELD = SALES_INVOICE_PAYMENT_DGII_FIELD
REPAIR_ROLES = {"Accounts Manager", "System Manager"}
PREVIEW_LIMIT = 100


@frappe.whitelist()
def repair_pos_payment_classifications(report_name, apply_changes=False, candidate_rows=None):
    """Preview or backfill missing DGII classifications on posted POS payments."""
    report = frappe.get_doc("DGII Fiscal Report 607", report_name)
    report.check_permission("write")
    if not REPAIR_ROLES.intersection(frappe.get_roles()):
        frappe.throw(
            _("Solo el Gerente de cuentas o el Administrador del sistema puede corregir clasificaciones de pagos POS."),
            frappe.PermissionError,
        )
    start_date, end_date = _period_dates(report.fiscal_period)
    _invoice_payment_meta = frappe.get_meta("Sales Invoice Payment")
    mode_of_payment_meta = frappe.get_meta("Mode of Payment")
    sales_invoice_meta = frappe.get_meta("Sales Invoice")
    if not _invoice_payment_meta.has_field(INVOICE_PAYMENT_FIELD):
        frappe.throw(
            _("Falta el campo de clasificación en los pagos de facturas de venta; ejecuta la migración de dgii_encf."),
            frappe.ValidationError,
        )
    if not mode_of_payment_meta.has_field(MODE_OF_PAYMENT_FIELD):
        frappe.throw(
            _("Falta la clasificación DGII en la forma de pago; ejecuta la migración de dgii_encf antes de corregir los datos."),
            frappe.ValidationError,
        )
    if not sales_invoice_meta.has_field("dgii_ecf_type") or not sales_invoice_meta.has_field("dgii_607_ncf"):
        frappe.throw(_("Faltan los campos fiscales de la factura de venta; ejecuta la migración de dgii_encf."), frappe.ValidationError)

    invoices = frappe.get_all(
        "Sales Invoice",
        filters={
            "company": report.company,
            "docstatus": 1,
            "is_pos": 1,
            "posting_date": ["between", [start_date, end_date]],
        },
        fields=["name", "posting_date", "dgii_ecf_type", "dgii_607_ncf"],
        order_by="posting_date asc, name asc",
    )
    invoice_by_name = {
        invoice.name: invoice
        for invoice in invoices
        if str(invoice.get("dgii_ecf_type") or "").strip()
        or str(invoice.get("dgii_607_ncf") or "").strip()
    }
    invoice_names = list(invoice_by_name)
    payment_rows = []
    for offset in range(0, len(invoice_names), 500):
        payment_fields = ["name", "parent", "mode_of_payment", "amount", INVOICE_PAYMENT_FIELD]
        if _invoice_payment_meta.has_field(LEGACY_SALES_INVOICE_PAYMENT_DGII_FIELD):
            payment_fields.append(LEGACY_SALES_INVOICE_PAYMENT_DGII_FIELD)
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

    mode_names = sorted({row.get("mode_of_payment") for row in payment_rows if row.get("mode_of_payment")})
    mode_mappings = get_dgii_payment_methods_for_modes(mode_names, frappe)

    result = _classify_rows(payment_rows, invoice_by_name, mode_mappings)
    apply_changes = _is_true(apply_changes)
    if apply_changes:
        selected_rows = _parse_candidate_rows(candidate_rows)
        selected_names = {candidate["payment_row"] for candidate in result["candidates"]}
        result["not_eligible"] = len(selected_rows - selected_names)
        result["candidates"] = [
            candidate for candidate in result["candidates"] if candidate["payment_row"] in selected_rows
        ]
        result = _apply_classifications(result, report, start_date, end_date)
    return _response(result, report, apply_changes)


def _period_dates(fiscal_period):
    period = str(fiscal_period or "")
    if not re.fullmatch(r"\d{4}(0[1-9]|1[0-2])", period):
        frappe.throw(_("El período del reporte debe tener el formato AAAAMM con un mes válido."), frappe.ValidationError)
    year, month = int(period[:4]), int(period[4:])
    return date(year, month, 1).isoformat(), date(year, month, calendar.monthrange(year, month)[1]).isoformat()


def _is_true(value):
    return value is True or value == 1 or str(value).strip().lower() in {"1", "true", "yes"}


def _parse_candidate_rows(candidate_rows):
    if isinstance(candidate_rows, str):
        try:
            candidate_rows = json.loads(candidate_rows)
        except (TypeError, ValueError):
            frappe.throw(_("La vista previa de pagos no es válida; vuelve a ejecutarla."), frappe.ValidationError)
    if not isinstance(candidate_rows, (list, tuple)):
        frappe.throw(_("La aplicación requiere seleccionar filas desde una vista previa."), frappe.ValidationError)
    selected_rows = {row for row in candidate_rows if isinstance(row, str) and row.strip()}
    if not selected_rows or len(selected_rows) != len(candidate_rows):
        frappe.throw(_("La lista de filas seleccionadas está vacía o contiene valores no válidos."), frappe.ValidationError)
    return selected_rows


def _classify_rows(payment_rows, invoice_by_name, mode_mappings):
    result = {
        "invoices_scanned": len(invoice_by_name),
        "payment_rows_scanned": len(payment_rows),
        "already_classified": 0,
        "zero_amount": 0,
        "missing_mapping": 0,
        "candidates": [],
    }
    for row in payment_rows:
        if row.get(INVOICE_PAYMENT_FIELD) or row.get(LEGACY_SALES_INVOICE_PAYMENT_DGII_FIELD):
            result["already_classified"] += 1
            continue
        try:
            amount = Decimal(str(row.get("amount") or "0"))
        except (InvalidOperation, ValueError):
            amount = Decimal("0")
        if not amount:
            result["zero_amount"] += 1
            continue
        method = mode_mappings.get(row.get("mode_of_payment"))
        if method not in VALID_PAYMENT_METHODS:
            result["missing_mapping"] += 1
            continue
        invoice_name = row.get("parent")
        invoice = invoice_by_name.get(invoice_name)
        if not invoice:
            continue
        result["candidates"].append(
            {
                "invoice": invoice_name,
                "payment_row": row.name,
                "mode_of_payment": row.get("mode_of_payment") or "",
                "amount": str(amount),
                "method": method,
            }
        )
    return result


def _apply_classifications(result, report, start_date, end_date):
    updated_by_invoice = {}
    updated_rows = []
    unchanged = 0
    for candidate in result["candidates"]:
        current_invoice = frappe.db.get_value(
            "Sales Invoice",
            candidate["invoice"],
            ["company", "docstatus", "is_pos", "posting_date", "dgii_ecf_type", "dgii_607_ncf"],
            as_dict=True,
        )
        if (
            not current_invoice
            or current_invoice.get("company") != report.company
            or current_invoice.get("docstatus") != 1
            or not current_invoice.get("is_pos")
            or str(current_invoice.get("posting_date") or "") < start_date
            or str(current_invoice.get("posting_date") or "") > end_date
            or not (
                str(current_invoice.get("dgii_ecf_type") or "").strip()
                or str(current_invoice.get("dgii_607_ncf") or "").strip()
            )
        ):
            unchanged += 1
            continue
        current_fields = ["parent", "mode_of_payment", "amount", INVOICE_PAYMENT_FIELD]
        if frappe.get_meta("Sales Invoice Payment").has_field(LEGACY_SALES_INVOICE_PAYMENT_DGII_FIELD):
            current_fields.append(LEGACY_SALES_INVOICE_PAYMENT_DGII_FIELD)
        current = frappe.db.get_value(
            "Sales Invoice Payment", candidate["payment_row"], current_fields, as_dict=True
        )
        if (
            not current
            or current.get("parent") != candidate["invoice"]
            or current.get("mode_of_payment") != candidate["mode_of_payment"]
            or current.get(INVOICE_PAYMENT_FIELD)
            or current.get(LEGACY_SALES_INVOICE_PAYMENT_DGII_FIELD)
        ):
            unchanged += 1
            continue
        try:
            if not Decimal(str(current.get("amount") or "0")):
                unchanged += 1
                continue
        except (InvalidOperation, ValueError):
            unchanged += 1
            continue
        current_mapping = get_dgii_payment_method_for_mode(candidate["mode_of_payment"], frappe)
        if current_mapping != candidate["method"]:
            unchanged += 1
            continue

        frappe.db.set_value(
            "Sales Invoice Payment",
            candidate["payment_row"],
            INVOICE_PAYMENT_FIELD,
            candidate["method"],
            update_modified=False,
        )
        updated_by_invoice.setdefault(candidate["invoice"], []).append(candidate)
        updated_rows.append(candidate)

    for invoice_name, rows in updated_by_invoice.items():
        _details = "<br>".join(
            _("Fila {0}: {1} → {2}").format(
                html.escape(row["payment_row"]),
                html.escape(row["mode_of_payment"]),
                html.escape(row["method"]),
            )
            for row in rows
        )
        comment = frappe.get_doc(
            {
                "doctype": "Comment",
                "comment_type": "Info",
                "reference_doctype": "Sales Invoice",
                "reference_name": invoice_name,
                "content": _(
                    "Reparación de clasificación de pagos DGII: se completó únicamente el campo "
                    "dgii_encf_payment_method desde el mapeo explícito de cada Mode of Payment. "
                    "No se modificaron importes ni movimientos contables.<br>{0}"
                ).format(_details),
            }
        )
        comment.insert(ignore_permissions=True)

    result["updated"] = len(updated_rows)
    result["unchanged_during_apply"] = unchanged
    result["updated_rows"] = updated_rows
    result["updated_invoices"] = len(updated_by_invoice)
    return result


def _response(result, report, applied):
    candidates = result["candidates"]
    details = result.get("updated_rows") if applied else candidates
    return {
        "applied": applied,
        "company": report.company,
        "fiscal_period": report.fiscal_period,
        "invoices_scanned": result["invoices_scanned"],
        "payment_rows_scanned": result["payment_rows_scanned"],
        "already_classified": result["already_classified"],
        "zero_amount": result["zero_amount"],
        "missing_mapping": result["missing_mapping"],
        "candidate_count": len(details) if applied else len(candidates),
        "candidate_ids": [candidate["payment_row"] for candidate in candidates] if not applied else [],
        "updated": result.get("updated", 0),
        "updated_invoices": result.get("updated_invoices", 0),
        "unchanged_during_apply": result.get("unchanged_during_apply", 0),
        "not_eligible": result.get("not_eligible", 0),
        "details": details[:PREVIEW_LIMIT],
        "details_truncated": len(details) > PREVIEW_LIMIT,
        "reload_report_required": bool(applied and result.get("updated")),
    }