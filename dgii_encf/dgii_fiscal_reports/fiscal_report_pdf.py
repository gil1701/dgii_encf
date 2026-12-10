"""Private PDF generation endpoints for the 606 and 607 review reports."""

import re

import frappe
from frappe import _

from dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report.dgii_fiscal_report import (
    _get_company_tax_id,
    _save_report_attachment,
)
from dgii_encf.dgii_fiscal_reports.fiscal_report_printing import render_fiscal_report_review_html


@frappe.whitelist()
def generate_review_pdf_606(name):
    report = frappe.get_doc("DGII Fiscal Report 606", name)
    return _generate_review_pdf(report, "606")


@frappe.whitelist()
def generate_review_pdf_607(name):
    report = frappe.get_doc("DGII Fiscal Report 607", name)
    return _generate_review_pdf(report, "607")


def _generate_review_pdf(report, report_type):
    report.check_permission("write")
    report._validate_header()
    company = frappe.get_cached_doc("Company", report.company)
    html = render_fiscal_report_review_html(report, company, report_type)
    from frappe.utils.pdf import get_pdf

    content = get_pdf(html, options={"orientation": "Landscape", "page-size": "A3"})
    if not content:
        frappe.throw(_("No se pudo generar el PDF de revisión del Formato {0}.").format(report_type))

    tax_id = re.sub(r"\D", "", str(_get_company_tax_id(report.company) or "")) or "sin_RNC"
    audit_suffix = (
        f"_AUDITORIA_{report.report_environment}"
        if report_type == "607" and report.get("include_ecf_for_audit")
        else ""
    )
    filename = f"DGII_F_{report_type}_{tax_id}_{report.fiscal_period}{audit_suffix}_REVISION.pdf"
    _delete_existing_review_pdf(report, filename)
    report_file = _save_report_attachment(report, filename, content, "review_pdf")
    report.review_pdf = report_file.file_url
    report.save()
    return {"file_url": report.review_pdf, "file_name": filename}


def _delete_existing_review_pdf(report, filename):
    report_doctype = getattr(report, "doctype", None) or "DGII Fiscal Report"
    attachment_filters = {
        "attached_to_doctype": report_doctype,
        "attached_to_name": report.name,
    }
    existing_files = set()

    file_name = frappe.db.get_value(
        "File", {**attachment_filters, "file_name": filename}, "name"
    )
    if file_name:
        existing_files.add(file_name)

    review_pdf = report.get("review_pdf")
    if review_pdf:
        file_name = frappe.db.get_value(
            "File", {**attachment_filters, "file_url": review_pdf}, "name"
        )
        if file_name:
            existing_files.add(file_name)

    for file_name in sorted(existing_files):
        frappe.delete_doc("File", file_name, ignore_permissions=True)