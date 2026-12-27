import re
from datetime import date
from decimal import Decimal, InvalidOperation

import frappe
from frappe import _
from frappe.model.document import Document

from dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report.dgii_fiscal_report import (
    _invoice_base_amount,
)
from dgii_encf.dgii_fiscal_reports.payment_entries import get_dgii_payment_methods_for_modes
from dgii_encf.dgii_fiscal_reports.payment_withholding import native_withholding_totals
from dgii_encf.dgii_fiscal_reports.ir17_reporting import (
    build_ir17_form_casillas,
    build_ir17_workpaper,
    calculate_ir17_liquidation,
    get_ir17_form_version,
)
from dgii_encf.dgii_fiscal_reports.ir17_printing import render_ir17_workpaper_html
from dgii_encf.dgii_fiscal_reports.reporting import is_accepted_ecf, is_accepted_received_ecf


IR17_PRINT_FORMAT = "DGII IR-17 Papel de Trabajo"


class DGIIFiscalReportIR17(Document):
    def validate(self):
        self._validate_period()
        self._validate_declaration_type()
        self._set_company_currency()
        self._prevent_duplicate_period()
        self.form_version = get_ir17_form_version(self.fiscal_period)
        self._calculate_ir17_totals()

    def _validate_declaration_type(self):
        if self.declaration_type not in {"Normal", "Rectificativa", "Informativa"}:
            frappe.throw(_("Seleccione Normal, Rectificativa o Informativa como tipo de declaración."))

    def _validate_period(self):
        period = str(self.fiscal_period or "")
        if not re.fullmatch(r"\d{6}", period) or not 1 <= int(period[4:]) <= 12:
            frappe.throw(_("El período debe tener formato AAAAMM y un mes válido."))
        if period < "202607":
            frappe.throw(
                _("La versión IR-17/IR-6 incluida aplica desde 202607; verifique la versión oficial para períodos anteriores.")
            )
        if not self.ecf_environment:
            self.ecf_environment = "eCF"

    def _calculate_ir17_totals(self):
        for fieldname in (
            "r9c_withholding_total",
            "ir9_tax",
            "authorized_credits",
            "payments_on_account",
            "prior_balance",
            "surcharges",
            "interest",
        ):
            if _decimal(self.get(fieldname)) < 0:
                frappe.throw(_("El campo {0} no puede ser negativo.").format(fieldname))

        ir6_total = sum(
            (_decimal(row["withheld_amount"]) for row in build_ir17_form_casillas(self.get("payment_rows") or [])),
            Decimal("0.00"),
        )
        self.total_ir6_withheld = ir6_total
        totals = calculate_ir17_liquidation(
            ir6_total=ir6_total,
            r9c_total=self.r9c_withholding_total,
            ir9_tax=self.ir9_tax,
            authorized_credits=self.authorized_credits,
            payments_on_account=self.payments_on_account,
            prior_balance=self.prior_balance,
            surcharges=self.surcharges,
            interest=self.interest,
        )
        self.total_ir17_tax = totals["total_tax"]
        self.difference_to_pay = totals["difference_to_pay"]
        self.new_credit_balance = totals["new_credit_balance"]
        self.total_to_pay = totals["total_to_pay"]

    def _set_company_currency(self):
        if self.company:
            self.currency = frappe.db.get_value("Company", self.company, "default_currency") or "DOP"

    def _prevent_duplicate_period(self):
        filters = {"company": self.company, "fiscal_period": self.fiscal_period}
        if self.name:
            filters["name"] = ["!=", self.name]
        existing = frappe.db.get_value(self.doctype, filters, "name")
        if existing:
            frappe.throw(
                _("Ya existe una hoja de trabajo IR-17 para esta empresa y período: {0}").format(existing)
            )

    def load_period_sources(self):
        self.check_permission("write")
        self._validate_period()
        start_date, end_date = _period_dates(self.fiscal_period)
        invoice_sources = {}
        unaccepted_ecf_names = set()

        invoice_names = frappe.get_all(
            "Purchase Invoice",
            filters={
                "company": self.company,
                "docstatus": 1,
                "is_return": 0,
                "posting_date": ["between", [start_date, end_date]],
            },
            pluck="name",
        )
        for invoice_name in invoice_names:
            invoice = frappe.get_doc("Purchase Invoice", invoice_name)
            if not _invoice_ecf_is_accepted(invoice, self.ecf_environment):
                unaccepted_ecf_names.add(invoice_name)
                continue
            invoice_sources[invoice_name] = _invoice_source(invoice, include_invoice=True)

        payment_sources, payment_invoice_names = _get_payment_sources(
            self.company, start_date, end_date
        )
        for invoice_name in payment_invoice_names:
            if invoice_name in invoice_sources:
                continue
            invoice = frappe.get_doc("Purchase Invoice", invoice_name)
            if invoice.docstatus != 1 or invoice.company != self.company or invoice.is_return:
                continue
            if not _invoice_ecf_is_accepted(invoice, self.ecf_environment):
                unaccepted_ecf_names.add(invoice_name)
                continue
            invoice_sources[invoice_name] = _invoice_source(invoice, include_invoice=False)

        for payment in payment_sources:
            invoice_source = invoice_sources.get(payment["source_document"], {})
            conversion_rate = _decimal(invoice_source.get("conversion_rate") or 1)
            conversion_rate = _decimal(payment.get("conversion_rate") or conversion_rate)
            if not payment.get("amounts_in_company_currency"):
                for fieldname in ("payment_amount", "taxable_amount", "withheld_amount"):
                    payment[fieldname] = _decimal(payment[fieldname]) * conversion_rate
            payment.pop("amounts_in_company_currency", None)

        workpaper = build_ir17_workpaper(invoice_sources.values(), payment_sources)
        self.set("invoice_rows", [])
        self.set("payment_rows", [])
        for row in workpaper["invoices"]:
            invoice_row = dict(row)
            invoice_row["retention_category"] = invoice_row.pop("retention_category_label")
            invoice_row.pop("include_invoice", None)
            invoice_row.pop("conversion_rate", None)
            invoice_row.pop("posting_date", None)
            self.append("invoice_rows", invoice_row)
        for row in workpaper["payment_rows"]:
            payment_row = dict(row)
            payment_row["retention_category"] = payment_row.pop("retention_category_label")
            payment_row.pop("retention_category_code", None)
            payment_row.pop("payment_method", None)
            payment_row.pop("retention_rate", None)
            payment_row.pop("conversion_rate", None)
            self.append("payment_rows", payment_row)

        self.form_version = get_ir17_form_version(self.fiscal_period)
        self.invoice_record_count = len(workpaper["invoices"])
        self.payment_record_count = len(workpaper["payment_rows"])
        self.unclassified_invoice_count = workpaper["unclassified_invoice_count"]
        self.unclassified_payment_count = workpaper["unclassified_payment_count"]
        self.unsupported_payment_form_count = workpaper["unsupported_payment_form_count"]
        self.rate_mismatch_invoice_count = workpaper["rate_mismatch_invoice_count"]
        self.rate_mismatch_payment_count = workpaper["rate_mismatch_payment_count"]
        self.unaccepted_ecf_count = len(unaccepted_ecf_names)
        self.total_isr_withheld = workpaper["total_isr_withheld"]
        self.total_payment_allocated = workpaper["total_payment_allocated"]
        self.total_ir6_withheld = workpaper["ir17_other_retention_total"]
        self.generation_status = "Datos cargados"
        self.report_pdf = None
        self.save()
        return {
            "invoice_records": self.invoice_record_count,
            "payment_records": self.payment_record_count,
            "unclassified_invoices": self.unclassified_invoice_count,
            "unclassified_payments": self.unclassified_payment_count,
            "unsupported_payment_forms": self.unsupported_payment_form_count,
            "rate_mismatch_invoices": self.rate_mismatch_invoice_count,
            "rate_mismatch_payments": self.rate_mismatch_payment_count,
            "unaccepted_ecf": self.unaccepted_ecf_count,
            "total_isr_withheld": self.total_isr_withheld,
            "total_payment_allocated": self.total_payment_allocated,
            "total_ir6_withheld": self.total_ir6_withheld,
        }

    def generate_pdf(self):
        self.check_permission("write")
        if (
            not self.get("invoice_rows")
            and not self.get("payment_rows")
            and self.generation_status != "Datos cargados"
        ):
            frappe.throw(_("Primero cargue las facturas y pagos del período."))

        pdf_content = frappe.get_print(
            self.doctype,
            self.name,
            print_format=IR17_PRINT_FORMAT,
            as_pdf=True,
            no_letterhead=1,
        )
        if not pdf_content:
            frappe.throw(_("No se pudo generar el PDF de conciliación IR-17."))

        company_tax_id = frappe.db.get_value("Company", self.company, "tax_id") or "sin_RNC"
        safe_tax_id = re.sub(r"[^A-Za-z0-9_-]", "", str(company_tax_id)) or "sin_RNC"
        filename = f"DGII_IR17_{safe_tax_id}_{self.fiscal_period}_PAPEL_TRABAJO.pdf"
        report_file = _save_private_pdf(self, filename, pdf_content)
        self.report_pdf = report_file.file_url
        self.generation_status = "PDF generado"
        self.save()
        return {"file_url": self.report_pdf, "file_name": filename}


@frappe.whitelist()
def load_ir17_period_sources(name):
    return frappe.get_doc("DGII Fiscal Report IR17", name).load_period_sources()


@frappe.whitelist()
def generate_ir17_workpaper_pdf(name):
    return frappe.get_doc("DGII Fiscal Report IR17", name).generate_pdf()


def ir17_workpaper_print_html(name):
    from markupsafe import Markup

    report = frappe.get_doc("DGII Fiscal Report IR17", name)
    report.check_permission("read")
    company = frappe.get_cached_doc("Company", report.company)
    return Markup(render_ir17_workpaper_html(report, company))


def _invoice_source(invoice, include_invoice):
    invoice_dict = invoice.as_dict()
    native_withholdings = native_withholding_totals(invoice)
    isr_withheld = native_withholdings["ISR"]["withheld"]

    supplier_tax_id = invoice.get("tax_id")
    if not supplier_tax_id and invoice.get("supplier"):
        supplier_tax_id = frappe.db.get_value("Supplier", invoice.supplier, "tax_id")
    conversion_rate = _decimal(invoice.get("conversion_rate") or 1)
    category = native_withholdings["ISR"]["category"]
    taxable_amount = native_withholdings["ISR"]["taxable"]
    return {
        "source_document": invoice.name,
        "supplier_name": invoice.get("supplier_name") or invoice.get("supplier"),
        "supplier_tax_id": supplier_tax_id or "",
        "beneficiary_address": _supplier_address(invoice),
        "ncf": invoice.get("dgii_encf") or invoice.get("bill_no") or "",
        "issue_date": invoice.get("bill_date") or invoice.get("posting_date"),
        "posting_date": invoice.get("posting_date"),
        "retention_category": category,
        "source_amount": _invoice_base_amount(invoice_dict, "base_net_total", "net_total"),
        "gross_total": _invoice_base_amount(invoice_dict, "base_grand_total", "grand_total"),
        "taxable_amount": taxable_amount,
        "isr_withheld": isr_withheld,
        "retention_rate": native_withholdings["ISR"]["rate"] if taxable_amount > 0 and isr_withheld > 0 else None,
        "conversion_rate": conversion_rate,
        "include_invoice": bool(include_invoice),
    }


def _invoice_ecf_is_accepted(invoice, environment):
    generated_ncf = str(invoice.get("dgii_generated_encf") or "").strip().upper()
    generated_type = str(invoice.get("dgii_generate_ecf_type") or "").strip()
    if not generated_type and generated_ncf.startswith("E"):
        generated_type = generated_ncf[1:3]

    if generated_type in {"41", "47"}:
        documents = frappe.get_all(
            "ECF Document",
            filters={"purchase_invoice": invoice.name, "ecf_type": generated_type},
            fields=["encf", "dgii_status", "dgii_environment"],
        )
        document = next(
            (row for row in documents if not generated_ncf or str(row.encf).upper() == generated_ncf),
            None,
        )
        return bool(document and is_accepted_ecf(document, environment))

    ncf = str(invoice.get("dgii_encf") or invoice.get("bill_no") or "").strip().upper()
    if not ncf.startswith("E"):
        return True
    received_name = invoice.get("dgii_received_document")
    if not received_name:
        return False
    status = frappe.db.get_value(
        "ECF Received Document",
        received_name,
        ["dgii_ecf_status", "dgii_ecf_status_checked_at", "dgii_ecf_status_environment"],
        as_dict=True,
    )
    return bool(status and is_accepted_received_ecf(status, environment))


def _get_payment_sources(company, start_date, end_date):
    entries = frappe.get_all(
        "Payment Entry",
        filters={
            "company": company,
            "docstatus": 1,
            "payment_type": "Pay",
            "posting_date": ["between", [start_date, end_date]],
        },
        fields=[
            "name",
            "posting_date",
            "mode_of_payment",
            "dgii_construction_withholding",
            "dgii_construction_payment_type",
            "dgii_construction_beneficiary_name",
            "dgii_construction_beneficiary_id",
            "dgii_construction_project",
        ],
        order_by="posting_date asc, name asc",
    )
    entry_by_name = {entry.name: entry for entry in entries}
    if not entry_by_name:
        return [], set()
    payment_methods = get_dgii_payment_methods_for_modes(
        [entry.get("mode_of_payment") for entry in entries], frappe
    )

    references = []
    payment_names = list(entry_by_name)
    withholding_entries = []
    reference_fields = [
        "parent",
        "reference_name",
        "allocated_amount",
        "dgii_ir17_retention_category",
        "dgii_ir17_taxable_amount",
        "dgii_ir17_withheld_amount",
        "dgii_ir17_rate",
    ]
    reference_meta = frappe.get_meta("Payment Entry Reference")
    for fieldname in (
        "dgii_actual_withholdings_confirmed",
        "dgii_ir17_actual_taxable_amount",
        "dgii_ir17_actual_withheld_amount",
    ):
        if reference_meta.has_field(fieldname):
            reference_fields.append(fieldname)
    for offset in range(0, len(payment_names), 500):
        batch = payment_names[offset : offset + 500]
        references.extend(
            frappe.get_all(
                "Payment Entry Reference",
                filters={
                    "parent": ["in", batch],
                    "parenttype": "Payment Entry",
                    "docstatus": 1,
                    "reference_doctype": "Purchase Invoice",
                },
                fields=reference_fields,
            )
        )
        withholding_entries.extend(
            frappe.get_all(
                "Tax Withholding Entry",
                filters={
                    "parent": ["in", batch],
                    "parenttype": "Payment Entry",
                    "parentfield": "tax_withholding_entries",
                },
                fields=[
                    "parent",
                    "tax_withholding_category",
                    "taxable_amount",
                    "tax_rate",
                    "withholding_amount",
                    "status",
                ],
            )
        )
    withholding_entries_by_payment = {}
    for withholding_entry in withholding_entries:
        withholding_entries_by_payment.setdefault(withholding_entry.parent, []).append(withholding_entry)
    payment_sources = []
    invoice_names = set()
    for reference in references:
        entry = entry_by_name.get(reference.parent)
        if not entry:
            continue
        actuals_confirmed = _is_checked(reference.get("dgii_actual_withholdings_confirmed"))
        taxable_amount = (
            reference.get("dgii_ir17_actual_taxable_amount")
            if actuals_confirmed
            else reference.get("dgii_ir17_taxable_amount")
        )
        withheld_amount = (
            reference.get("dgii_ir17_actual_withheld_amount")
            if actuals_confirmed
            else reference.get("dgii_ir17_withheld_amount")
        )
        if _decimal(withheld_amount) <= 0:
            continue
        invoice_names.add(reference.reference_name)
        payment_sources.append(
            {
                "source_document": reference.reference_name,
                "payment_entry": entry.name,
                "posting_date": entry.posting_date,
                "payment_method": payment_methods.get(entry.get("mode_of_payment"), ""),
                "retention_category": reference.dgii_ir17_retention_category,
                "payment_amount": reference.allocated_amount,
                "taxable_amount": taxable_amount,
                "retention_rate": _decimal(reference.dgii_ir17_rate or 0) / 100,
                "withheld_amount": withheld_amount,
            }
        )
    for entry in entries:
        if not entry.get("dgii_construction_withholding"):
            continue
        if any(reference.parent == entry.name for reference in references):
            continue
        native_withholdings = native_withholding_totals(
            {"tax_withholding_entries": withholding_entries_by_payment.get(entry.name, [])}
        )["ISR"]
        if native_withholdings["withheld"] <= 0:
            continue
        payment_sources.append(
            {
                "source_document": "",
                "payment_entry": entry.name,
                "posting_date": entry.posting_date,
                "payment_method": payment_methods.get(entry.get("mode_of_payment"), ""),
                "retention_category": native_withholdings["category"],
                "payment_amount": native_withholdings["taxable"],
                "taxable_amount": native_withholdings["taxable"],
                "withheld_amount": native_withholdings["withheld"],
                "supplier_name": entry.dgii_construction_beneficiary_name,
                "supplier_tax_id": entry.dgii_construction_beneficiary_id,
                "construction_payment_type": entry.dgii_construction_payment_type,
                "ncf": "",
                "construction_payment": 1,
                "construction_project": entry.dgii_construction_project or "",
                "retention_rate": native_withholdings["rate"],
                "amounts_in_company_currency": True,
            }
        )
    return payment_sources, invoice_names


def _is_checked(value):
    return str(value or "").strip().casefold() in {"1", "true", "yes", "on"}


def _supplier_address(invoice):
    address_name = invoice.get("supplier_address")
    if not address_name:
        return ""
    address = frappe.db.get_value(
        "Address",
        address_name,
        ["address_line1", "address_line2", "city", "state", "pincode", "country"],
        as_dict=True,
    )
    if not address:
        return ""
    return ", ".join(
        str(address.get(field)).strip()
        for field in ("address_line1", "address_line2", "city", "state", "pincode", "country")
        if address.get(field)
    )


def _period_dates(period):
    year, month = int(period[:4]), int(period[4:])
    return date(year, month, 1).isoformat(), date(year, month, _days_in_month(year, month)).isoformat()


def _decimal(value):
    try:
        amount = Decimal(str(value if value not in (None, "") else "0"))
        if not amount.is_finite():
            raise InvalidOperation
        return amount.quantize(Decimal("0.01"))
    except (InvalidOperation, TypeError, ValueError):
        return Decimal("0.00")


def _save_private_pdf(report, filename, content):
    from frappe.utils.file_manager import save_file

    return save_file(filename, content, report.doctype, report.name, is_private=1)


def _days_in_month(year, month):
    if month == 12:
        return 31
    return (date(year, month + 1, 1) - date(year, month, 1)).days