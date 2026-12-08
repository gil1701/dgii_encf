import re

import frappe
from frappe import _
from frappe.model.document import Document

from dgii_encf.dgii_encf.doctype.ecf_document.deferred_submission_policy import normalize_temporary_reason


class ECFDeferredSubmission(Document):
    def on_trash(self):
        frappe.throw(
            _("No se puede eliminar el registro de consulta temporal; consérvalo como evidencia del envío diferido."),
            frappe.ValidationError,
        )

    def validate(self):
        try:
            self.failure_reason = normalize_temporary_reason(self.failure_reason)
        except ValueError as error:
            frappe.throw(_(str(error)), frappe.ValidationError)

        invoice = frappe.db.get_value(
            "Sales Invoice", self.sales_invoice, ["company", "docstatus", "dgii_deferred_submission"], as_dict=True
        )
        if (
            not invoice
            or invoice.company != self.company
            or invoice.docstatus != 1
            or not invoice.dgii_deferred_submission
        ):
            frappe.throw(
                _("El registro temporal debe pertenecer a una factura enviada y marcada para envío diferido."),
                frappe.ValidationError,
            )
        if not re.fullmatch(r"[a-f0-9]{64}", str(self.consultation_token_hash or "")):
            frappe.throw(_("El token de consulta debe almacenarse como huella SHA-256."), frappe.ValidationError)

        if self.ecf_document:
            ecf_invoice = frappe.db.get_value(
                "ECF Document", self.ecf_document, ["sales_invoice", "company"], as_dict=True
            )
            if not ecf_invoice or ecf_invoice.sales_invoice != self.sales_invoice or ecf_invoice.company != self.company:
                frappe.throw(_("El e-CF debe corresponder a la misma factura y empresa."), frappe.ValidationError)