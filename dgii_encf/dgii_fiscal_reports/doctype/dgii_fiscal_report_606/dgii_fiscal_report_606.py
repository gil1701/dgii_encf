from datetime import date
import re

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.model.naming import make_autoname

from dgii_encf.dgii_fiscal_reports.reporting import (
    ReportValidationError,
    build_606_txt,
    format_report_validation_errors,
    report_validation_diagnostic,
)
from dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report.dgii_fiscal_report import (
    _days_in_month,
    _get_company_tax_id,
    _get_minor_expense_rows,
    _get_purchase_invoice_rows,
    _report_data,
    _save_report_txt_file,
    persist_report_source_overrides,
)


class DGIIFiscalReport606(Document):
    def autoname(self):
        self.name = make_autoname("DFR-606-.YYYY.-.#####")

    def validate(self):
        self._validate_header()
        self.total_records = len(self.get("rows") or [])
        self._clear_stale_file()

    def _validate_header(self):
        self.report_environment = self.get("report_environment") or "eCF"
        if self.report_environment not in {"TesteCF", "CerteCF", "eCF"}:
            frappe.throw(
                _("Selecciona un ambiente DGII válido: TesteCF, CerteCF o eCF."),
                frappe.ValidationError,
            )
        period = str(self.get("fiscal_period") or "")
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
        existing = frappe.db.get_value(
            self.doctype,
            {"company": self.company, "fiscal_period": period},
            "name",
        )
        if existing and existing != self.name:
            frappe.throw(
                _("Ya existe un reporte 606 para esta empresa y período: {0}.").format(existing),
                frappe.ValidationError,
            )

    def _clear_stale_file(self):
        previous = self.get_doc_before_save()
        if previous and (previous.report_file or previous.review_pdf) and _report_data(previous, "606") != _report_data(self, "606"):
            self.report_file = None
            self.review_pdf = None
            self.generation_status = "Borrador"

    def on_update(self):
        if self.flags.get("skip_source_override_sync"):
            return
        previous = self.get_doc_before_save()
        if previous:
            persist_report_source_overrides(self, previous, "606")

    def on_trash(self):
        if self.get("generation_status") != "Borrador" or self.get("report_file") or self.get("review_pdf"):
            frappe.throw(
                _("Solo se pueden eliminar reportes fiscales en borrador sin archivos TXT o PDF generados."),
                frappe.ValidationError,
            )


@frappe.whitelist()
def load_report_documents_606(name):
    report = frappe.get_doc("DGII Fiscal Report 606", name)
    report.check_permission("write")
    report._validate_header()
    year, month = int(report.fiscal_period[:4]), int(report.fiscal_period[4:])
    start_date = date(year, month, 1).isoformat()
    end_date = date(year, month, _days_in_month(year, month)).isoformat()
    purchase_rows, ignored, unaccepted = _get_purchase_invoice_rows(
        report.company, start_date, end_date, report.report_environment
    )
    minor_expense_rows, unaccepted_minor = _get_minor_expense_rows(
        report.company, start_date, end_date, report.report_environment
    )
    rows = purchase_rows + minor_expense_rows
    report.set("rows", [])
    allowed_fields = {field.fieldname for field in frappe.get_meta("DGII Fiscal Report 606 Line").fields}
    for row in rows:
        report.append("rows", {key: value for key, value in row.items() if key in allowed_fields})
    report.ignored_sources = ignored
    report.ignored_unaccepted_ecf = unaccepted + unaccepted_minor
    report.total_records = len(rows)
    report.flags.skip_source_override_sync = True
    report.save()
    return {
        "loaded": len(rows),
        "ignored": ignored,
        "unaccepted_ecf": unaccepted + unaccepted_minor,
        "report_environment": report.report_environment,
    }


@frappe.whitelist()
def generate_report_txt_606(name):
    report = frappe.get_doc("DGII Fiscal Report 606", name)
    report.check_permission("write")
    try:
        report._validate_header()
    except frappe.ValidationError as error:
        return format_report_validation_errors(
            "606", [report_validation_diagnostic("606", str(error))]
        )
    rows = [row.as_dict() for row in (report.get("rows") or [])]
    if not rows:
        return format_report_validation_errors(
            "606",
            [report_validation_diagnostic("606", "No hay registros para el detalle TXT del período seleccionado.")],
        )
    company_tax_id = _get_company_tax_id(report.company)
    try:
        contents = build_606_txt(company_tax_id, report.fiscal_period, rows)
    except ReportValidationError as error:
        return format_report_validation_errors(error.report_type, error.diagnostics)
    except ValueError as error:
        return format_report_validation_errors("606", [report_validation_diagnostic("606", str(error))])

    safe_tax_id = re.sub(r"\D", "", str(company_tax_id or ""))
    filename = f"DGII_F_606_{safe_tax_id}_{report.fiscal_period}.TXT"
    report_file = _save_report_txt_file(report, filename, contents.encode("utf-8"))
    report.report_file = report_file.file_url
    report.generation_status = "TXT generado"
    report.total_records = len(rows)
    report.save()
    return {"file_url": report.report_file, "total_records": report.total_records}