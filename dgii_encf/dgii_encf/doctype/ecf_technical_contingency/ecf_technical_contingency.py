import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import get_datetime, getdate, now_datetime

from dgii_encf.dgii_encf.doctype.ecf_document.technical_contingency_policy import (
    MAX_CONTINGENCY_DAYS,
    REPLACEMENT_DEADLINE_DAYS,
    contingency_term_status,
    deadline_after_days,
    is_contingency_replacement,
    replacement_deadline_status,
    validate_physical_receipt_number,
)


STATUS_ORDER = {
    "Borrador": 0,
    "En contingencia": 1,
    "Pendiente de regularización": 2,
    "Regularizada": 3,
}
ACCEPTED_DGII_STATUSES = {"Aceptado", "Aceptado condicional"}
NO_BUYER_DELIVERY_STATUS = "No requerida: reemplazo de contingencia"


class ECFTechnicalContingency(Document):
    def validate(self):
        try:
            self._validate_record()
        except ValueError as error:
            frappe.throw(_(str(error)), frappe.ValidationError)

    def _validate_record(self):
        if self.mode not in {"Total", "Parcial"}:
            raise ValueError("Selecciona la modalidad total o parcial declarada en OFV.")
        if self.mode == "Parcial" and not str(self.affected_scope or "").strip():
            raise ValueError("Indica las sucursales o unidades afectadas en una contingencia parcial.")

        previous_status = frappe.db.get_value("ECF Technical Contingency", self.name, "status") if self.name else None
        if previous_status and STATUS_ORDER.get(self.status, -1) < STATUS_ORDER.get(previous_status, -1):
            raise ValueError("El estado de contingencia no puede retroceder; conserva el historial y registra la salida en OFV.")

        if self.status not in STATUS_ORDER:
            raise ValueError("El estado de contingencia no es válido.")
        now = now_datetime()
        if get_datetime(self.incident_started_at) > now:
            raise ValueError("El inicio de la imposibilidad técnica no puede ser futuro.")
        if self.status != "Borrador":
            if not self.ofv_entry_date or not str(self.ofv_entry_reference or "").strip():
                raise ValueError("Registra la fecha y referencia de la declaración de entrada realizada en OFV.")
            if get_datetime(self.ofv_entry_date) < get_datetime(self.incident_started_at):
                raise ValueError("La declaración de entrada no puede ser anterior al inicio de la imposibilidad técnica.")
            if get_datetime(self.ofv_entry_date) > now:
                raise ValueError("La declaración de entrada en OFV no puede estar fechada en el futuro.")
        if self.status in {"Pendiente de regularización", "Regularizada"}:
            if not self.ofv_exit_date or not str(self.ofv_exit_reference or "").strip():
                raise ValueError("Registra la fecha y referencia de la declaración de salida realizada en OFV.")
            if get_datetime(self.ofv_exit_date) < get_datetime(self.ofv_entry_date):
                raise ValueError("La declaración de salida no puede ser anterior a la declaración de entrada.")
            if get_datetime(self.ofv_exit_date) > now:
                raise ValueError("La declaración de salida en OFV no puede estar fechada en el futuro.")
        elif self.ofv_exit_date or self.ofv_exit_reference:
            raise ValueError("Actualiza el estado a pendiente de regularización después de declarar la salida en OFV.")

        self.contingency_deadline = deadline_after_days(self.ofv_entry_date, MAX_CONTINGENCY_DAYS)
        if self.status == "En contingencia":
            if now > self.contingency_deadline:
                raise ValueError("El plazo máximo de 15 días venció; declara la salida en OFV y cambia el estado.")
            active_record = frappe.db.get_value(
                "ECF Technical Contingency",
                {"company": self.company, "status": "En contingencia"},
                "name",
            )
            if active_record and active_record != self.name:
                raise ValueError("Ya existe una contingencia técnica activa para esta empresa.")
        self.contingency_term_status = contingency_term_status(
            self.ofv_entry_date, self.ofv_exit_date, now
        )
        self.replacement_deadline = deadline_after_days(self.ofv_exit_date, REPLACEMENT_DEADLINE_DAYS)
        self.replacement_deadline_status = replacement_deadline_status(self.ofv_exit_date, now)

        seen_receipts = set()
        for receipt in self.receipts or []:
            receipt_number = str(receipt.receipt_number or "").strip()
            identity = receipt_number
            if not receipt.receipt_type or not receipt_number or not receipt.issue_date:
                raise ValueError("Cada comprobante físico requiere tipo, número y fecha de emisión.")
            validate_physical_receipt_number(receipt.receipt_type, receipt_number)
            if identity in seen_receipts:
                raise ValueError("No repitas el mismo comprobante no electrónico en el registro.")
            seen_receipts.add(identity)
            if getdate(receipt.issue_date) < getdate(self.incident_started_at):
                raise ValueError("La fecha del comprobante físico no puede ser anterior al inicio de la contingencia.")
            if self.ofv_exit_date and getdate(receipt.issue_date) > getdate(self.ofv_exit_date):
                raise ValueError("La fecha del comprobante físico no puede ser posterior a la salida de contingencia.")
            if receipt.dgii_notification_date:
                if get_datetime(receipt.dgii_notification_date) > now:
                    raise ValueError("La fecha de notificación del comprobante físico no puede estar en el futuro.")
                if get_datetime(receipt.dgii_notification_date) < get_datetime(receipt.issue_date):
                    raise ValueError("La notificación a DGII no puede ser anterior a la emisión del comprobante físico.")
            elif receipt.dgii_notification_reference:
                raise ValueError("La referencia de notificación a DGII requiere su fecha y hora.")

            if self.status == "Regularizada" and (
                not receipt.dgii_notification_date or not str(receipt.dgii_notification_reference or "").strip()
            ):
                raise ValueError("Registra la notificación a DGII de cada comprobante no electrónico antes de regularizar.")

            if receipt.replacement_sales_invoice and not receipt.replacement_ecf_document:
                raise ValueError("El vínculo de factura de reemplazo requiere su registro e-CF asociado.")
            if receipt.replacement_ecf_document:
                replacement = frappe.db.get_value(
                    "ECF Document",
                    receipt.replacement_ecf_document,
                    [
                        "company",
                        "sales_invoice",
                        "contingency_replacement",
                        "contingency_record",
                        "contingency_receipt_number",
                        "dgii_status",
                        "buyer_delivery_status",
                    ],
                    as_dict=True,
                )
                if (
                    not replacement
                    or replacement.company != self.company
                    or not is_contingency_replacement(replacement.contingency_replacement)
                    or replacement.contingency_record != self.name
                    or str(replacement.contingency_receipt_number or "").strip() != receipt_number
                    or replacement.buyer_delivery_status != NO_BUYER_DELIVERY_STATUS
                    or replacement.sales_invoice != receipt.replacement_sales_invoice
                ):
                    raise ValueError("El e-CF de reemplazo debe conservar el vínculo con esta contingencia y no haberse entregado al comprador.")
                if self.status == "Regularizada" and replacement.dgii_status not in ACCEPTED_DGII_STATUSES:
                    raise ValueError("El e-CF de reemplazo debe estar aceptado por DGII antes de regularizar.")
            elif self.status == "Regularizada":
                raise ValueError("Cada comprobante físico debe tener asociado su e-CF de reemplazo antes de regularizar.")

    def on_trash(self):
        if self.status != "Borrador":
            frappe.throw(
                _("Los registros de contingencia declarados se conservan para auditoría y no se pueden eliminar."),
                frappe.ValidationError,
            )