from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import json
import mimetypes
import re

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.model.naming import make_autoname
from frappe.utils.file_manager import get_content_hash

from dgii_encf.dgii_fiscal_reports.reporting import (
    CURRENCY_ROUNDING_TOLERANCE,
    ReportValidationError,
    build_606_txt,
    build_607_txt,
    build_minor_expense_606_row,
    build_payment_abroad_606_row,
    format_report_validation_errors,
    get_607_consumer_threshold,
    get_invoice_outstanding_amount,
    is_accepted_ecf,
    is_accepted_received_ecf,
    is_reportable_607_invoice,
    report_validation_diagnostic,
    summarize_payment_entries,
)
from dgii_encf.dgii_fiscal_reports.payment_entries import (
    get_invoice_payment_entries,
    get_purchase_invoice_payment_entries_for_period,
    get_sales_invoice_withholding_entries_for_period,
)
from dgii_encf.dgii_fiscal_reports.purchase_invoice import (
    get_purchase_invoice_606_amounts,
    get_purchase_invoice_606_expense_type,
)

RFCE_32_OFV_THRESHOLD = Decimal("250000.00")
INCOME_TYPE_LABELS = {
    "1": "1 - Ingresos por operaciones (no financieros)",
    "2": "2 - Ingresos financieros",
    "3": "3 - Ingresos extraordinarios",
    "4": "4 - Ingresos por arrendamientos",
    "5": "5 - Ingresos por venta de activos depreciables",
    "6": "6 - Otros ingresos",
}
CONSUMER_SUMMARY_PAYMENT_FIELDS = {
    "consumer_summary_cash_amount": "cash_amount",
    "consumer_summary_bank_amount": "bank_amount",
    "consumer_summary_card_amount": "card_amount",
    "consumer_summary_credit_amount": "credit_amount",
    "consumer_summary_gift_amount": "gift_amount",
    "consumer_summary_barter_amount": "barter_amount",
    "consumer_summary_other_payment_amount": "other_payment_amount",
    "consumer_summary_unclassified_amount": "unclassified_amount",
}
REPORT_SOURCE_DOCTYPES = {"606": "Purchase Invoice", "607": "Sales Invoice"}
REPORT_OVERRIDE_FIELDNAMES = {"606": "dgii_606_report_overrides", "607": "dgii_607_report_overrides"}
REPORT_ROW_OVERRIDE_FIELDS = {
    "606": {
        "supplier_tax_id", "identification_type", "ncf", "modified_ncf", "issue_date", "expense_type",
        "services_amount", "goods_amount", "itbis_amount", "itbis_proportionality", "itbis_cost",
        "isr_retention_type", "isc_amount", "other_taxes", "legal_tip",
    },
    "607": {
        "buyer_tax_id", "identification_type", "ncf", "modified_ncf", "income_type", "issue_date",
        "retention_date", "amount", "itbis_amount", "itbis_withheld", "isr_withheld", "isc_amount",
        "other_taxes", "legal_tip", "cash_amount", "bank_amount", "card_amount", "credit_amount",
        "gift_amount", "barter_amount", "other_payment_amount",
    },
}
REPORT_SOURCE_FIELD_MAP = {
    "606": {
        "expense_type": "dgii_606_expense_type",
        "services_amount": "dgii_606_services_amount",
        "goods_amount": "dgii_606_goods_amount",
        "itbis_proportionality": "dgii_606_itbis_proportionality",
        "itbis_cost": "dgii_606_itbis_cost",
        "isr_retention_type": "dgii_606_isr_retention_type",
    },
}
REPORT_CURRENCY_SOURCE_FIELDS = {"606": {"services_amount", "goods_amount", "itbis_proportionality", "itbis_cost"}}


class DGIIFiscalReport(Document):
    def autoname(self):
        report_type = str(self.get("report_type") or "")
        if report_type not in {"606", "607"}:
            frappe.throw(_("El reporte debe crearse desde el acceso específico del formato 606 o 607."))
        self.name = make_autoname(f"DFR-{report_type}-.YYYY.-.#####")

    def validate(self):
        self._validate_report_type_is_immutable()
        self._validate_header()
        self.total_records = len(self.get("rows") or [])
        self._clear_stale_file()

    def on_trash(self):
        if self.get("generation_status") != "Borrador" or self.get("report_file"):
            frappe.throw(
                _("Solo se pueden eliminar reportes fiscales en borrador sin archivo TXT generado."),
                frappe.ValidationError,
            )

    def _validate_report_type_is_immutable(self):
        if self.is_new():
            return

        previous = self.get_doc_before_save()
        saved_report_type = previous.get("report_type") if previous else None
        if saved_report_type and str(saved_report_type) != str(self.report_type):
            frappe.throw(
                _("No se puede cambiar el formato de un reporte existente. Cree un reporte independiente para el otro formato."),
                frappe.ValidationError,
            )

    def on_update(self):
        if self.flags.get("skip_source_override_sync"):
            return
        previous = self.get_doc_before_save()
        if previous:
            persist_report_source_overrides(self, previous)

    def _validate_header(self):
        if self.report_type not in {"606", "607"}:
            frappe.throw(_("Selecciona el Formato DGII 606 o 607."), frappe.ValidationError)
        self.report_environment = self.report_environment or "eCF"
        if self.report_environment not in {"TesteCF", "CerteCF", "eCF"}:
            frappe.throw(_("Selecciona un ambiente DGII válido: TesteCF, CerteCF o eCF."), frappe.ValidationError)
        if self.report_type != "607":
            self.include_ecf_for_audit = 0
        period = str(self.fiscal_period or "")
        if not re.fullmatch(r"\d{6}", period) or not 1 <= int(period[4:]) <= 12:
            frappe.throw(_("El período debe tener el formato AAAAMM con un mes válido."), frappe.ValidationError)
        company = frappe.db.get_value(
            "Company", self.company, ["tax_id", "default_currency"], as_dict=True
        )
        if not company or not company.tax_id:
            frappe.throw(_("Completa el RNC o cédula de la empresa antes de crear el reporte."), frappe.ValidationError)
        if company.default_currency != "DOP":
            frappe.throw(
                _("Los formatos fiscales 606/607 se generan en DOP; la moneda base de la empresa debe ser DOP."),
                frappe.ValidationError,
            )
        self.currency = company.default_currency
        existing_report = frappe.db.get_value(
            "DGII Fiscal Report",
            {"company": self.company, "report_type": self.report_type, "fiscal_period": period},
            "name",
        )
        if existing_report and existing_report != self.name:
            frappe.throw(
                _("Ya existe un reporte {0} para esta empresa y período: {1}.").format(
                    self.report_type, existing_report
                ),
                frappe.ValidationError,
            )

    def _clear_stale_file(self):
        previous = self.get_doc_before_save()
        if previous and previous.report_file and _report_data(previous) != _report_data(self):
            self.report_file = None
            self.generation_status = "Borrador"


def _report_data(report, report_type=None):
    report_type = str(report_type or report.get("report_type") or "")
    fields = (
        "company", "currency", "fiscal_period", "ignored_sources", "ignored_unaccepted_ecf",
        "consumer_summary_count", "consumer_summary_total", "consumer_summary_itbis",
        *CONSUMER_SUMMARY_PAYMENT_FIELDS.keys(), "report_environment", "include_ecf_for_audit",
    )
    line_fields = (
        "source_doctype", "source_document", "requires_modified_ncf", "source_amount", "gross_total",
        "supplier_tax_id", "buyer_tax_id", "identification_type", "ncf", "modified_ncf", "income_type",
        "expense_type", "issue_date", "payment_date", "retention_date", "services_amount", "goods_amount",
        "amount", "itbis_amount", "itbis_withheld", "itbis_proportionality", "itbis_cost", "itbis_advance",
        "itbis_perceived", "isr_retention_type", "isr_withheld", "isr_perceived", "isc_amount", "other_taxes",
        "legal_tip", "payment_method", "cash_amount", "bank_amount", "card_amount", "credit_amount",
        "gift_amount", "barter_amount", "other_payment_amount",
    )
    return (
        (report_type, *(report.get(field) for field in fields)),
        _get_company_tax_id(report.company),
        tuple(tuple(line.get(field) for field in line_fields) for line in (report.get("rows") or [])),
    )


def apply_report_source_overrides(row, source, report_type):
    source_doctype = REPORT_SOURCE_DOCTYPES.get(str(report_type))
    if not source_doctype or row.get("source_doctype") != source_doctype:
        return row
    raw_overrides = source.get(REPORT_OVERRIDE_FIELDNAMES[report_type])
    if not raw_overrides:
        return row
    try:
        saved = json.loads(raw_overrides) if isinstance(raw_overrides, str) else raw_overrides
    except (TypeError, ValueError):
        return row
    overrides = saved.get(str(report_type), {}) if isinstance(saved, dict) else {}
    if isinstance(overrides, dict):
        row.update(
            (fieldname, value)
            for fieldname, value in overrides.items()
            if fieldname in REPORT_ROW_OVERRIDE_FIELDS[report_type]
            and not (
                report_type == "606"
                and fieldname == "isr_retention_type"
                and _decimal(row.get("isr_withheld")) <= 0
            )
            and not (
                report_type == "607"
                and fieldname == "amount"
                and _decimal(value) == 0
                and _decimal(row.get("amount")) != 0
            )
        )
    return row


def persist_report_source_overrides(report, previous, report_type=None):
    report_type = str(report_type or report.get("report_type") or "")
    expected_doctype = REPORT_SOURCE_DOCTYPES.get(report_type)
    allowed_fields = REPORT_ROW_OVERRIDE_FIELDS.get(report_type)
    previous_report_type = str(previous.get("report_type") or report_type)
    if not expected_doctype or not allowed_fields or previous_report_type != report_type:
        return

    previous_rows = {
        (row.get("source_doctype"), row.get("source_document")): row
        for row in (previous.get("rows") or [])
        if row.get("source_document")
    }
    for row in report.get("rows") or []:
        source_name = row.get("source_document")
        if row.get("source_doctype") != expected_doctype or not source_name:
            continue
        old_row = previous_rows.get((expected_doctype, source_name))
        if not old_row:
            continue
        changes = {
            fieldname: row.get(fieldname)
            for fieldname in allowed_fields
            if not _same_report_value(fieldname, row.get(fieldname), old_row.get(fieldname))
        }
        if not changes:
            continue

        source = frappe.get_doc(expected_doctype, source_name)
        if source.get("docstatus") != 1 or source.get("company") != report.company:
            frappe.throw(
                _("Solo se pueden guardar ajustes de reportes en la factura contabilizada y de la misma empresa."),
                frappe.ValidationError,
            )
        source.check_permission("write")
        override_field = REPORT_OVERRIDE_FIELDNAMES[report_type]
        try:
            saved = json.loads(source.get(override_field) or "{}")
        except (TypeError, ValueError):
            saved = {}
        if not isinstance(saved, dict):
            saved = {}
        overrides = saved.get(report_type)
        if not isinstance(overrides, dict):
            overrides = {}
        overrides.update(
            (fieldname, _json_report_value(value))
            for fieldname, value in changes.items()
        )
        saved[report_type] = overrides
        updates = {override_field: json.dumps(saved, ensure_ascii=False, sort_keys=True)}
        for fieldname, source_field in REPORT_SOURCE_FIELD_MAP.get(report_type, {}).items():
            if fieldname not in changes:
                continue
            value = changes[fieldname]
            if fieldname == "ncf" and str(value or "").strip().upper().startswith("E"):
                continue
            updates[source_field] = _source_report_value(report_type, fieldname, value, source)
        _set_source_report_values(expected_doctype, source_name, updates)


def _same_report_value(fieldname, left, right):
    if fieldname in {
        "services_amount", "goods_amount", "amount", "itbis_amount", "itbis_withheld", "itbis_proportionality",
        "itbis_cost", "isr_withheld", "isc_amount", "other_taxes", "legal_tip", "cash_amount", "bank_amount",
        "card_amount", "credit_amount", "gift_amount", "barter_amount", "other_payment_amount",
    }:
        return _decimal(left) == _decimal(right)
    return str(left or "") == str(right or "")


def _json_report_value(value):
    if value is None:
        return ""
    if isinstance(value, Decimal):
        return str(value)
    if hasattr(value, "isoformat"):
        return value.isoformat()
    if isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def _source_report_value(report_type, fieldname, value, source):
    if value in (None, ""):
        return ""
    if fieldname in REPORT_CURRENCY_SOURCE_FIELDS.get(report_type, set()):
        rate = _decimal(source.get("conversion_rate") or 1)
        if rate:
            return str((_decimal(value) / rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    return _json_report_value(value)


def _set_source_report_values(doctype, name, values):
    frappe.db.set_value(doctype, name, values, update_modified=True)


def _get_company_tax_id(company):
    return frappe.db.get_value("Company", company, "tax_id")


def _validate_audit_ecf_rows(report, report_type="607"):
    diagnostics = []
    for row_index, row in enumerate(report.get("rows") or [], start=1):
        ncf = str(row.get("ncf") or "").strip().upper()
        if not ncf.startswith("E"):
            continue
        if row.get("source_doctype") != "Sales Invoice" or not row.get("source_document"):
            diagnostics.append(
                report_validation_diagnostic(
                    report_type,
                    "Los e-CF del 607 de auditoría deben estar vinculados a una factura de venta.",
                    row_index,
                    row,
                )
            )
            continue
        documents = frappe.get_all(
            "ECF Document",
            filters={
                "company": report.company,
                "sales_invoice": row.source_document,
                "encf": ncf,
            },
            fields=["dgii_status", "dgii_environment"],
            limit_page_length=1,
        )
        if not documents or not is_accepted_ecf(documents[0], report.report_environment):
            diagnostics.append(
                report_validation_diagnostic(
                    report_type,
                    f"El e-CF {ncf} no está aceptado en el ambiente seleccionado; vuelve a cargar el reporte.",
                    row_index,
                    row,
                )
            )
    if diagnostics:
        raise ReportValidationError(report_type, diagnostics)


@frappe.whitelist()
def load_report_documents(name):
    report = frappe.get_doc("DGII Fiscal Report", name)
    report.check_permission("write")
    report._validate_header()
    (
        rows,
        ignored,
        unaccepted_ecf,
        consumer_count,
        consumer_total,
        consumer_itbis,
        consumer_payment_totals,
    ) = _get_source_rows(report)
    report.set("rows", [])
    for row in rows:
        report.append("rows", row)
    report.ignored_sources = ignored
    report.ignored_unaccepted_ecf = unaccepted_ecf
    report.consumer_summary_count = consumer_count
    report.consumer_summary_total = _money_string(consumer_total)
    report.consumer_summary_itbis = _money_string(consumer_itbis)
    for fieldname, payment_field in CONSUMER_SUMMARY_PAYMENT_FIELDS.items():
        setattr(report, fieldname, _money_string(consumer_payment_totals[payment_field]))
    report.total_records = len(rows)
    report.flags.skip_source_override_sync = True
    report.save()
    return {
        "loaded": len(rows),
        "ignored": ignored,
        "unaccepted_ecf": unaccepted_ecf,
        "consumer_summary_count": consumer_count,
        "consumer_summary_total": _money_string(consumer_total),
        "consumer_summary_itbis": _money_string(consumer_itbis),
        "consumer_summary_unclassified_amount": _money_string(
            consumer_payment_totals["unclassified_amount"]
        ),
        "report_environment": report.report_environment,
        "include_ecf_for_audit": bool(report.get("include_ecf_for_audit")),
    }


@frappe.whitelist()
def generate_report_txt(name):
    report = frappe.get_doc("DGII Fiscal Report", name)
    report.check_permission("write")
    try:
        report._validate_header()
    except frappe.ValidationError as error:
        return format_report_validation_errors(
            report.report_type,
            [report_validation_diagnostic(report.report_type, str(error))],
        )
    rows = [row.as_dict() for row in (report.get("rows") or [])]
    if not rows:
        message = (
            "No hay registros para el detalle TXT. Si solo tiene facturas de consumo menores de RD$250,000, "
            "complete el resumen en la Oficina Virtual; para períodos sin operaciones use la opción de declaración en cero."
        )
        return format_report_validation_errors(
            report.report_type,
            [report_validation_diagnostic(report.report_type, message)],
        )
    company_tax_id = frappe.db.get_value("Company", report.company, "tax_id")
    try:
        builder = build_606_txt if report.report_type == "606" else build_607_txt
        if report.report_type == "607" and report.get("include_ecf_for_audit"):
            _validate_audit_ecf_rows(report)
            contents = builder(
                company_tax_id,
                report.fiscal_period,
                rows,
                include_ecf_for_audit=True,
            )
        else:
            contents = builder(company_tax_id, report.fiscal_period, rows)
    except ReportValidationError as error:
        return format_report_validation_errors(error.report_type, error.diagnostics)
    except ValueError as error:
        return format_report_validation_errors(
            report.report_type,
            [report_validation_diagnostic(report.report_type, str(error))],
        )

    safe_tax_id = re.sub(r"\D", "", str(company_tax_id or ""))
    audit_suffix = (
        f"_AUDITORIA_{report.report_environment}"
        if report.report_type == "607" and report.get("include_ecf_for_audit")
        else ""
    )
    filename = f"DGII_F_{report.report_type}_{safe_tax_id}_{report.fiscal_period}{audit_suffix}.TXT"
    report_file = _save_report_txt_file(report, filename, contents.encode("utf-8"))
    report.report_file = report_file.file_url
    report.generation_status = "TXT generado"
    report.total_records = len(rows)
    report.save()
    return {"file_url": report.report_file, "total_records": report.total_records}


def _save_report_txt_file(report, filename, content):
    return _save_report_attachment(report, filename, content, "report_file")


def _save_report_attachment(report, filename, content, attachment_field):
    report_doctype = getattr(report, "doctype", None) or "DGII Fiscal Report"
    attachment_filters = {
        "attached_to_doctype": report_doctype,
        "attached_to_name": report.name,
    }
    file_name = frappe.db.get_value("File", {**attachment_filters, "file_name": filename}, "name")
    attached_url = getattr(report, attachment_field, None)
    if not file_name and isinstance(attached_url, str) and attached_url:
        file_name = frappe.db.get_value(
            "File", {**attachment_filters, "file_url": attached_url}, "name"
        )

    is_new_file = not file_name
    if is_new_file:
        report_file = frappe.new_doc("File")
        report_file.attached_to_doctype = report_doctype
        report_file.attached_to_name = report.name
        report_file.folder = "Home/Attachments"
    else:
        report_file = frappe.get_doc("File", file_name)
        report_file.flags.original_content = report_file.get_content()

    canonical_url = f"/private/files/{filename}"
    content_hash = get_content_hash(content)
    other_references = frappe.db.get_all(
        "File",
        filters={"file_url": canonical_url, **({"name": ["!=", report_file.name]} if report_file.name else {})},
        fields=["name", "content_hash", "attached_to_doctype", "attached_to_name"],
    )
    conflicting_references = [
        file_reference
        for file_reference in other_references
        if file_reference.content_hash != content_hash
        and not (
            file_reference.attached_to_doctype == report_doctype
            and file_reference.attached_to_name == report.name
        )
    ]
    if conflicting_references:
        frappe.throw(
            _("El nombre de archivo solicitado ya está asociado a otro archivo con contenido distinto.")
        )

    report_file.file_name = filename
    report_file.file_url = canonical_url
    report_file.is_private = 1
    report_file.content_hash = content_hash
    report_file.content_type = mimetypes.guess_type(filename)[0]
    report_file._content = content
    report_file.file_size = report_file.check_max_file_size()
    report_file.flags.ignore_permissions = True

    if is_new_file:
        report_file.flags.copy_from_existing_file = True
        report_file.flags.new_file = True

    report_file.write_file()
    if is_new_file:
        report_file.insert(ignore_permissions=True)
    else:
        report_file.save(ignore_permissions=True)
    return report_file


def _get_source_rows(report):
    year, month = int(report.fiscal_period[:4]), int(report.fiscal_period[4:])
    start_date = date(year, month, 1).isoformat()
    end_date = date(year, month, _days_in_month(year, month)).isoformat()
    if report.report_type == "606":
        environment = report.report_environment
        purchase_rows, ignored, unaccepted = _get_purchase_invoice_rows(
            report.company, start_date, end_date, environment
        )
        minor_expense_rows, unaccepted_minor = _get_minor_expense_rows(
            report.company, start_date, end_date, environment
        )
        return (
            purchase_rows + minor_expense_rows,
            ignored,
            unaccepted + unaccepted_minor,
            0,
            Decimal("0.00"),
            Decimal("0.00"),
            _empty_consumer_payment_totals(),
        )
    return _get_sales_invoice_rows(
        report.company,
        start_date,
        end_date,
        report.fiscal_period,
        report.report_environment,
        bool(report.get("include_ecf_for_audit")),
    )


def _get_valid_base_rounding_adjustment(invoice, gross_total, rounded_total, conversion_rate):
    base_adjustment_value = invoice.get("base_rounding_adjustment")
    transaction_adjustment_value = invoice.get("rounding_adjustment")
    if base_adjustment_value in (None, "") and transaction_adjustment_value in (None, ""):
        return None

    conversion_rate = _decimal(conversion_rate)
    if conversion_rate <= 0:
        return None

    if transaction_adjustment_value not in (None, ""):
        if invoice.get("grand_total") in (None, "") or invoice.get("rounded_total") in (None, ""):
            return None
        transaction_adjustment = _decimal(transaction_adjustment_value)
        if _decimal(invoice.get("grand_total")) + transaction_adjustment != _decimal(invoice.get("rounded_total")):
            return None
        expected_base_adjustment = (transaction_adjustment * conversion_rate).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        if (
            base_adjustment_value not in (None, "")
            and _decimal(base_adjustment_value) != expected_base_adjustment
        ):
            return None
        base_adjustment = expected_base_adjustment
    else:
        base_adjustment = _decimal(base_adjustment_value)

    if _decimal(gross_total) + base_adjustment != _decimal(rounded_total):
        return None
    rounding_limit = CURRENCY_ROUNDING_TOLERANCE * conversion_rate
    if abs(base_adjustment) > rounding_limit:
        return None
    return base_adjustment


def _get_purchase_invoice_rows(company, start_date, end_date, environment):
    filters = {"company": company, "docstatus": 1}
    payments_in_period = get_purchase_invoice_payment_entries_for_period(
        company, start_date, end_date, frappe_module=frappe
    )
    invoices = frappe.get_all(
        "Purchase Invoice",
        filters={**filters, "bill_date": ["between", [start_date, end_date]]},
        fields=["name", "bill_date", "posting_date", "conversion_rate"],
    )
    missing_bill_date = frappe.get_all(
        "Purchase Invoice",
        filters={
            **filters,
            "bill_date": ["is", "not set"],
            "posting_date": ["between", [start_date, end_date]],
        },
        fields=["name", "bill_date", "posting_date", "conversion_rate"],
    )
    invoice_names_in_period = {invoice.name for invoice in invoices}
    invoices.extend(invoice for invoice in missing_bill_date if invoice.name not in invoice_names_in_period)
    invoice_names_in_period.update(invoice.name for invoice in invoices)
    issue_period_invoice_names = set(invoice_names_in_period)
    paid_invoice_names = set(payments_in_period) - invoice_names_in_period
    if paid_invoice_names:
        paid_invoices = frappe.get_all(
            "Purchase Invoice",
            filters={**filters, "name": ["in", sorted(paid_invoice_names)]},
            fields=["name", "bill_date", "posting_date", "conversion_rate"],
        )
        invoices.extend(paid_invoices)
    invoices.sort(key=lambda invoice: (invoice.bill_date or invoice.posting_date or "", invoice.name))
    invoice_names = [invoice.name for invoice in invoices]
    invoice_rates = {invoice.name: invoice.get("conversion_rate") or 1 for invoice in invoices}
    payment_entries = get_invoice_payment_entries(
        company, "Purchase Invoice", invoice_rates, payment_date_to=end_date
    )
    generated_ecfs = {}
    if invoice_names:
        for ecf_document in frappe.get_all(
            "ECF Document",
            filters={"purchase_invoice": ["in", invoice_names], "ecf_type": ["in", ["41", "47"]]},
            fields=["name", "purchase_invoice", "ecf_type", "encf", "dgii_status", "dgii_environment"],
        ):
            generated_ecfs.setdefault(ecf_document.purchase_invoice, {})[str(ecf_document.ecf_type)] = ecf_document

    report_rows = []
    ignored = 0
    unaccepted_ecf = 0
    from dgii_encf.dgii_fiscal_reports.payment_withholding import get_invoice_606_isr_retention_type

    for invoice_ref in invoices:
        invoice = frappe.get_doc("Purchase Invoice", invoice_ref.name)
        supplier_tax_id = invoice.get("tax_id") or frappe.db.get_value("Supplier", invoice.supplier, "tax_id")
        generated_type = str(invoice.get("dgii_generate_ecf_type") or "")
        if not generated_type:
            generated_ncf = str(invoice.get("dgii_generated_encf") or "").strip().upper()
            generated_type = generated_ncf[1:3] if generated_ncf.startswith("E") else ""
        if not generated_type:
            generated_type = next(
                (ecf_type for ecf_type in ("41", "47") if ecf_type in generated_ecfs.get(invoice.name, {})),
                "",
            )
        current_period_payments = payments_in_period.get(invoice.name, [])
        if (
            invoice.name not in issue_period_invoice_names
            and generated_type != "47"
            and not _has_period_withholding(current_period_payments)
        ):
            continue
        generated_ecf = generated_ecfs.get(invoice.name, {}).get(generated_type)
        if generated_type in {"41", "47"}:
            if not generated_ecf or not is_accepted_ecf(generated_ecf, environment):
                unaccepted_ecf += 1
                continue
            ncf = generated_ecf.encf
        else:
            ncf = invoice.get("dgii_encf") or invoice.get("bill_no") or ""
        if not ncf:
            ignored += 1
            continue
        if str(ncf).strip().upper().startswith("E") and generated_type not in {"41", "47"}:
            received_name = invoice.get("dgii_received_document")
            received_status = (
                frappe.db.get_value(
                    "ECF Received Document",
                    received_name,
                    ["dgii_ecf_status", "dgii_ecf_status_checked_at", "dgii_ecf_status_environment"],
                    as_dict=True,
                )
                if received_name
                else None
            )
            if not received_status or not is_accepted_received_ecf(received_status, environment):
                unaccepted_ecf += 1
                continue
        modified_ncf = _purchase_invoice_modified_ncf(invoice) if invoice.get("is_return") else ""
        if generated_type == "47":
            report_rows.append(
                build_payment_abroad_606_row(
                    invoice.as_dict(),
                    frappe.db.get_value("Company", company, "tax_id"),
                    ncf,
                    modified_ncf=modified_ncf,
                )
            )
            continue
        identification_type, supplier_tax_id = _identification(supplier_tax_id)
        taxes = _tax_totals(invoice)
        conversion_rate = _decimal(invoice.get("conversion_rate") or 1)
        item_itbis_withheld = _get_period_itbis_withheld_amount(current_period_payments)
        item_isr_withheld = sum(
            (_decimal(payment.get("isr_withheld_amount")) for payment in current_period_payments),
            Decimal("0.00"),
        )
        configured_isr_retention_type = (
            get_invoice_606_isr_retention_type(invoice) if item_isr_withheld > 0 else ""
        )
        payment_amount = sum(
            (_decimal(payment.get("amount")) for payment in current_period_payments),
            Decimal("0.00"),
        )
        retention_payment_dates = [
            payment.get("posting_date")
            for payment in current_period_payments
            if payment.get("posting_date") and _has_period_withholding([payment])
        ]
        payment_dates = retention_payment_dates or [
            payment.get("posting_date")
            for payment in current_period_payments
            if payment.get("posting_date")
        ]
        accounting_total = _invoice_base_amount(invoice, "base_grand_total", "grand_total")
        rounded_total = _decimal(invoice.get("base_rounded_total"))
        if not rounded_total:
            rounded_total = _decimal(invoice.get("rounded_total")) * conversion_rate
        rounding_adjustment = _get_valid_base_rounding_adjustment(
            invoice, accounting_total, rounded_total, conversion_rate
        )
        outstanding = get_invoice_outstanding_amount(invoice)
        if not invoice.get("is_return"):
            paid_to_date = sum(
                (_decimal(payment.get("amount")) for payment in payment_entries.get(invoice.name, [])),
                Decimal("0.00"),
            )
            payment_basis_total = (
                rounded_total
                if rounded_total or rounding_adjustment is not None
                else accounting_total
            )
            outstanding = max(payment_basis_total - paid_to_date, Decimal("0.00"))
        payment_summary = summarize_payment_entries(
            payment_entries.get(invoice.name, []),
            accounting_total,
            outstanding_total=outstanding,
            rounded_total=rounded_total,
            rounding_adjustment=rounding_adjustment,
            rounding_tolerance=CURRENCY_ROUNDING_TOLERANCE * conversion_rate,
            require_valid_rounding_adjustment=True,
        )
        withholding_adjustment = taxes["withholding_deductions"]
        gross_total = accounting_total + withholding_adjustment if not invoice.get("is_return") else accounting_total
        expense_type = invoice.get("dgii_606_expense_type") or get_purchase_invoice_606_expense_type(invoice)
        goods_amount = _decimal(invoice.get("dgii_606_goods_amount"))
        services_amount = _decimal(invoice.get("dgii_606_services_amount"))
        if not goods_amount and not services_amount:
            suggested_amounts = get_purchase_invoice_606_amounts(invoice)
            if suggested_amounts:
                goods_amount = suggested_amounts["goods_amount"]
                services_amount = suggested_amounts["services_amount"]
        row = {
            "source_doctype": "Purchase Invoice",
            "source_document": invoice.name,
            "requires_modified_ncf": int(bool(invoice.get("is_return"))),
            "source_amount": _money_string(_invoice_base_amount(invoice, "base_net_total", "net_total")),
            "gross_total": _money_string(gross_total),
            "supplier_tax_id": supplier_tax_id,
            "identification_type": identification_type,
            "ncf": str(ncf).strip().upper(),
            "modified_ncf": str(modified_ncf).strip().upper(),
            "issue_date": invoice.get("bill_date") or invoice.get("posting_date"),
            "expense_type": expense_type,
            "services_amount": _money_string(services_amount * conversion_rate),
            "goods_amount": _money_string(goods_amount * conversion_rate),
            "payment_date": max(payment_dates) if payment_dates else "",
            "payment_amount": _money_string(payment_amount),
            "itbis_amount": _money_string(taxes["itbis"]),
            "itbis_withheld": _money_string(item_itbis_withheld),
            "itbis_proportionality": _money_string(
                _decimal(invoice.get("dgii_606_itbis_proportionality")) * conversion_rate
            ),
            "itbis_cost": _money_string(_decimal(invoice.get("dgii_606_itbis_cost")) * conversion_rate),
            "itbis_advance": _money_string(taxes["itbis"]),
            "itbis_perceived": "0.00",
            "isr_retention_type": (
                configured_isr_retention_type or invoice.get("dgii_606_isr_retention_type") or ""
                if item_isr_withheld > 0
                else ""
            ),
            "isr_withheld": _money_string(item_isr_withheld),
            "isr_perceived": "0.00",
            "isc_amount": _money_string(taxes["isc"]),
            "other_taxes": _money_string(taxes["other"]),
            "legal_tip": _money_string(taxes["legal_tip"]),
            "payment_method": payment_summary["payment_method"],
        }
        apply_report_source_overrides(row, invoice, "606")
        report_rows.append(row)
    return report_rows, ignored, unaccepted_ecf


def _get_minor_expense_rows(company, start_date, end_date, environment):
    expenses = frappe.get_all(
        "ECF Minor Expense",
        filters={"company": company, "docstatus": 1, "posting_date": ["between", [start_date, end_date]]},
        fields=["name"],
        order_by="posting_date asc, name asc",
    )
    expense_names = [expense.name for expense in expenses]
    ecf_documents = {}
    if expense_names:
        for ecf_document in frappe.get_all(
            "ECF Document",
            filters={"minor_expense": ["in", expense_names], "ecf_type": "43"},
            fields=["name", "minor_expense", "encf", "dgii_status", "dgii_environment"],
        ):
            ecf_documents[ecf_document.minor_expense] = ecf_document

    company_tax_id = frappe.db.get_value("Company", company, "tax_id")
    rows = []
    unaccepted = 0
    for expense_ref in expenses:
        expense = frappe.get_doc("ECF Minor Expense", expense_ref.name)
        ecf_document = ecf_documents.get(expense.name)
        if not ecf_document or not is_accepted_ecf(ecf_document, environment):
            unaccepted += 1
            continue
        rows.append(build_minor_expense_606_row(expense.as_dict(), company_tax_id, ecf_document.encf))
    return rows, unaccepted


def _purchase_invoice_modified_ncf(invoice):
    if not invoice.get("return_against"):
        return ""
    original = frappe.get_cached_doc("Purchase Invoice", invoice.return_against)
    return original.get("dgii_generated_encf") or original.get("dgii_encf") or original.get("bill_no") or ""


def _get_sales_invoice_rows(company, start_date, end_date, period, environment, include_ecf_for_audit=False):
    invoices = frappe.get_all(
        "Sales Invoice",
        filters={"company": company, "docstatus": 1, "posting_date": ["between", [start_date, end_date]]},
        fields=["name", "conversion_rate"],
        order_by="posting_date asc, name asc",
    )
    withholding_entries = get_sales_invoice_withholding_entries_for_period(company, start_date, end_date)
    issue_period_invoice_names = {invoice.name for invoice in invoices}
    prior_invoice_names = set(withholding_entries) - issue_period_invoice_names
    if prior_invoice_names:
        invoices.extend(
            frappe.get_all(
                "Sales Invoice",
                filters={
                    "company": company,
                    "docstatus": 1,
                    "name": ["in", sorted(prior_invoice_names)],
                    "posting_date": ["<=", end_date],
                },
                fields=["name", "conversion_rate"],
                order_by="posting_date asc, name asc",
            )
        )
    invoice_names = [invoice.name for invoice in invoices]
    invoice_rates = {invoice.name: invoice.get("conversion_rate") or 1 for invoice in invoices}
    payment_entries = get_invoice_payment_entries(
        company, "Sales Invoice", invoice_rates, payment_date_to=end_date
    )
    ecf_documents = {}
    if invoice_names:
        linked_documents = frappe.get_all(
            "ECF Document",
            filters={"company": company, "sales_invoice": ["in", invoice_names]},
            fields=["sales_invoice", "ecf_type", "encf", "dgii_status", "dgii_environment"],
        )
        for document in linked_documents:
            if document.sales_invoice:
                ecf_documents.setdefault(document.sales_invoice, []).append(document)

    report_rows = []
    ignored = 0
    unaccepted_ecf = 0
    consumer_summary_count = 0
    consumer_summary_total = Decimal("0.00")
    consumer_summary_itbis = Decimal("0.00")
    consumer_summary_payment_totals = _empty_consumer_payment_totals()
    consumer_threshold = get_607_consumer_threshold(period)
    for invoice_ref in invoices:
        invoice = frappe.get_doc("Sales Invoice", invoice_ref.name)
        linked_ecfs = ecf_documents.get(invoice.name, [])
        ecf_document = next(
            (
                document
                for document in linked_ecfs
                if str(document.ecf_type) == str(invoice.get("dgii_ecf_type"))
            ),
            None,
        )
        if not ecf_document and len(linked_ecfs) == 1:
            ecf_document = linked_ecfs[0]
        is_ecf_invoice = bool(invoice.get("dgii_ecf_type") or linked_ecfs)
        if include_ecf_for_audit and is_ecf_invoice and (
            not ecf_document or not is_accepted_ecf(ecf_document, environment)
        ):
            unaccepted_ecf += 1
            continue
        invoice_data = {
            "dgii_ecf_type": invoice.get("dgii_ecf_type"),
            "dgii_607_ncf": invoice.get("dgii_607_ncf"),
            "ecf_document": ecf_document,
        }
        if not is_reportable_607_invoice(
            invoice_data,
            include_ecf_for_audit=include_ecf_for_audit,
            report_environment=environment,
        ):
            if (
                not linked_ecfs
                and not invoice_data["dgii_ecf_type"]
                and not invoice_data["dgii_607_ncf"]
            ):
                ignored += 1
            continue

        ncf = (
            str(ecf_document.encf).strip().upper()
            if include_ecf_for_audit and ecf_document and str(ecf_document.encf or "").upper().startswith("E")
            else str(invoice.get("dgii_607_ncf") or "").strip().upper()
        )
        is_credit_note = (
            str(invoice.get("is_return") or "").strip().lower() in {"1", "true", "yes", "on"}
            and str(invoice.get("is_debit_note") or "").strip().lower() not in {"1", "true", "yes", "on"}
        )
        gross_total = _invoice_base_amount(invoice, "base_grand_total", "grand_total")
        taxes = _tax_totals(invoice)
        if is_credit_note:
            gross_total = abs(gross_total)
            taxes = {field: abs(value) for field, value in taxes.items()}
        amount_without_itbis = gross_total - taxes["itbis"]
        rounded_total = _decimal(invoice.get("base_rounded_total"))
        if not rounded_total:
            rounded_total = _decimal(invoice.get("rounded_total")) * _decimal(
                invoice.get("conversion_rate") or 1
            )
        invoice_payments = payment_entries.get(invoice.name, [])
        invoice_amount = _invoice_base_amount(invoice, "base_net_total", "net_total")
        if is_credit_note:
            rounded_total = abs(rounded_total)
            invoice_amount = abs(invoice_amount)
            invoice_payments = [
                {
                    **payment,
                    "amount": abs(_decimal(payment.get("amount") or payment.get("allocated_amount"))),
                }
                for payment in invoice_payments
            ]
        paid_to_period_end = sum(
            (max(_decimal(payment.get("amount") or payment.get("allocated_amount")), Decimal("0.00"))
             for payment in invoice_payments),
            Decimal("0.00"),
        )
        invoice_outstanding = max(gross_total - paid_to_period_end, Decimal("0.00"))
        payment_summary = summarize_payment_entries(
            invoice_payments,
            gross_total,
            outstanding_total=invoice_outstanding,
            rounded_total=rounded_total,
        )
        period_withholding_entries = withholding_entries.get(invoice.name, [])
        itbis_withheld = sum(
            (abs(_decimal(entry.get("itbis_withheld_amount"))) for entry in period_withholding_entries),
            Decimal("0.00"),
        )
        isr_withheld = sum(
            (abs(_decimal(entry.get("isr_withheld_amount"))) for entry in period_withholding_entries),
            Decimal("0.00"),
        )
        retention_dates = [
            entry.get("posting_date")
            for entry in period_withholding_entries
            if abs(_decimal(entry.get("itbis_withheld_amount")))
            or abs(_decimal(entry.get("isr_withheld_amount")))
        ]
        retention_date = max(retention_dates, default="")
        ecf_type = str(
            (ecf_document.get("ecf_type") if ecf_document else invoice.get("dgii_ecf_type")) or ""
        ).strip()
        if (
            include_ecf_for_audit
            and ecf_type == "32"
            and ncf.startswith("E32")
            and abs(gross_total) < RFCE_32_OFV_THRESHOLD
        ):
            consumer_summary_count += 1
            consumer_summary_total += amount_without_itbis
            consumer_summary_itbis += taxes["itbis"]
            _accumulate_consumer_summary_payments(
                consumer_summary_payment_totals, payment_summary, gross_total
            )
            continue
        is_consumption_invoice = ncf.startswith("B02")
        if is_consumption_invoice and consumer_threshold is not None:
            consumer_summary_count += 1
            consumer_summary_total += amount_without_itbis
            consumer_summary_itbis += taxes["itbis"]
            _accumulate_consumer_summary_payments(
                consumer_summary_payment_totals, payment_summary, gross_total
            )
            if abs(gross_total) < consumer_threshold:
                continue

        buyer_tax_id = invoice.get("tax_id") or frappe.db.get_value("Customer", invoice.customer, "tax_id")
        identification_type, buyer_tax_id = _identification(buyer_tax_id)
        modified_ncf = str(invoice.get("dgii_607_modified_ncf") or "").strip().upper()
        if invoice.get("return_against"):
            original = frappe.get_cached_doc("Sales Invoice", invoice.return_against)
            if not modified_ncf:
                modified_ncf = str(original.get("dgii_607_ncf") or "").strip().upper()
            if include_ecf_for_audit and not modified_ncf:
                original_ecf_documents = frappe.get_all(
                    "ECF Document",
                    filters={"company": company, "sales_invoice": original.name},
                    fields=["encf", "dgii_status", "dgii_environment"],
                )
                original_ecf = next(
                    (
                        document
                        for document in original_ecf_documents
                        if is_accepted_ecf(document, environment)
                    ),
                    None,
                )
                if original_ecf:
                    modified_ncf = str(original_ecf.encf or "").strip().upper()
        payment_amounts = {
            field: payment_summary[field]
            for field in (
                "cash_amount",
                "bank_amount",
                "card_amount",
                "credit_amount",
                "gift_amount",
                "barter_amount",
                "other_payment_amount",
            )
        }
        row = {
            "source_doctype": "Sales Invoice",
            "source_document": invoice.name,
            "requires_modified_ncf": int(bool(invoice.get("is_return") or invoice.get("is_debit_note"))),
            "gross_total": _money_string(gross_total),
            "buyer_tax_id": buyer_tax_id,
            "identification_type": identification_type,
            "ncf": ncf,
            "modified_ncf": str(modified_ncf).strip().upper(),
            "income_type": _income_type_label(invoice.get("dgii_607_income_type")),
            "issue_date": invoice.get("posting_date"),
            "payment_date": payment_summary["payment_date"],
            "retention_date": retention_date,
            "amount": _money_string(invoice_amount),
            "itbis_amount": _money_string(taxes["itbis"]),
            "itbis_withheld": _money_string(itbis_withheld),
            "itbis_perceived": "0.00",
            "isr_withheld": _money_string(isr_withheld),
            "isr_perceived": "0.00",
            "isc_amount": _money_string(taxes["isc"]),
            "other_taxes": _money_string(taxes["other"]),
            "legal_tip": _money_string(taxes["legal_tip"]),
            **{field: _money_string(value) for field, value in payment_amounts.items()},
        }
        apply_report_source_overrides(row, invoice, "607")
        report_rows.append(row)
    return (
        report_rows,
        ignored,
        unaccepted_ecf,
        consumer_summary_count,
        consumer_summary_total,
        consumer_summary_itbis,
        consumer_summary_payment_totals,
    )


def _empty_consumer_payment_totals():
    return {field: Decimal("0.00") for field in CONSUMER_SUMMARY_PAYMENT_FIELDS.values()}


def _accumulate_consumer_summary_payments(totals, payment_summary, gross_total):
    category_fields = tuple(
        field for field in CONSUMER_SUMMARY_PAYMENT_FIELDS.values() if field != "unclassified_amount"
    )
    categorized_total = sum((_decimal(payment_summary.get(field)) for field in category_fields), Decimal("0.00"))
    unclassified = max(
        _decimal(payment_summary.get("unclassified_amount")),
        abs(_decimal(gross_total) - categorized_total),
    )
    for field in category_fields:
        totals[field] += _decimal(payment_summary.get(field))
    totals["unclassified_amount"] += unclassified


def _tax_totals(invoice):
    result = {
        "itbis": Decimal("0.00"),
        "itbis_withheld": Decimal("0.00"),
        "isr_withheld": Decimal("0.00"),
        "withholding_deductions": Decimal("0.00"),
        "isc": Decimal("0.00"),
        "other": Decimal("0.00"),
        "legal_tip": Decimal("0.00"),
    }
    conversion_rate = _decimal(invoice.get("conversion_rate") or 1)
    for tax in invoice.get("taxes") or []:
        description = " ".join(str(tax.get(field) or "") for field in ("account_head", "description")).casefold()
        amount = tax.get("base_tax_amount_after_discount_amount")
        if amount in (None, ""):
            amount = tax.get("base_tax_amount")
        if amount in (None, ""):
            amount = _decimal(tax.get("tax_amount")) * conversion_rate
        amount = _decimal(amount)
        withholding_flag = str(tax.get("is_tax_withholding_account") or "").strip().casefold()
        withholding_type = str(tax.get("dgii_withholding_type") or "").strip().upper()
        if withholding_type not in {"ITBIS", "ISR"}:
            withholding_type = ""
        tax_operation = str(tax.get("add_deduct_tax") or "").strip().casefold()
        is_addition = tax_operation == "add"
        is_deduction = tax_operation == "deduct"
        is_withholding = (
            withholding_flag in {"1", "true", "yes", "on"}
            or withholding_type in {"ITBIS", "ISR"}
            or (
                not is_addition
                and any(word in description for word in ("reten", "withhold"))
            )
        )
        if is_withholding:
            if is_deduction or amount < 0:
                result["withholding_deductions"] += abs(amount)
            if withholding_type == "ITBIS" or (not withholding_type and "itbis" in description):
                result["itbis_withheld"] += abs(amount)
            elif withholding_type == "ISR" or (not withholding_type and "isr" in description):
                result["isr_withheld"] += abs(amount)
            continue
        if "itbis" in description:
            result["itbis"] += amount
            continue
        code = _tax_code(tax.get("dgii_additional_tax_code"))
        if code == "001" or "propina" in description:
            result["legal_tip"] += amount
        elif (
            code in {"003", "004"}
            or code and 6 <= int(code) <= 39
            or "isc" in description
            or "selectivo" in description
        ):
            result["isc"] += amount
        elif code or amount:
            result["other"] += amount
    return result


def _get_period_itbis_withheld_amount(payment_entries):
    return sum(
        (abs(_decimal(payment.get("itbis_withheld_amount"))) for payment in payment_entries or []),
        Decimal("0.00"),
    )


def _has_period_withholding(payment_entries):
    return any(
        abs(_decimal(payment.get(field))) > 0
        for payment in payment_entries or []
        for field in ("itbis_withheld_amount", "isr_withheld_amount")
    )


def _tax_code(value):
    match = re.match(r"\s*(\d{3})", str(value or ""))
    return match.group(1) if match else ""


def _identification(value):
    normalized = re.sub(r"[\s-]", "", str(value or "")).upper()
    if normalized.isdigit() and len(normalized) == 9:
        return "1 - RNC", normalized
    if normalized.isdigit() and len(normalized) == 11:
        return "2 - Cédula", normalized
    if normalized and len(normalized) <= 11:
        return "3 - Pasaporte / ID tributaria", normalized
    return "", normalized


def _income_type_label(value):
    if not value:
        return INCOME_TYPE_LABELS["1"]
    match = re.match(r"\s*(\d+)", str(value))
    if not match:
        return str(value)
    return INCOME_TYPE_LABELS.get(str(int(match.group(1))), str(value))


def _decimal(value, fallback=0):
    try:
        number = Decimal(str(value if value not in (None, "") else fallback)).quantize(Decimal("0.01"))
        if not number.is_finite():
            raise InvalidOperation
        return number
    except (InvalidOperation, TypeError, ValueError):
        return Decimal("0.00")


def _invoice_base_amount(invoice, base_field, transaction_field):
    base_value = invoice.get(base_field)
    transaction_value = invoice.get(transaction_field)
    if base_value not in (None, "") and (
        _decimal(base_value) != 0 or transaction_value in (None, "") or _decimal(transaction_value) == 0
    ):
        return _decimal(base_value)

    conversion_rate = _decimal(invoice.get("conversion_rate") or 1)
    return _decimal(_decimal(transaction_value) * conversion_rate)


def _money_string(value):
    return f"{_decimal(value):.2f}"


def _days_in_month(year, month):
    if month == 12:
        return 31
    return (date(year, month + 1, 1) - date(year, month, 1)).days