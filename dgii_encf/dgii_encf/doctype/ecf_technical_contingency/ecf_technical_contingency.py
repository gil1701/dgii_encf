import frappe
from datetime import datetime
from frappe import _
from frappe.model.document import Document
from frappe.utils import get_datetime, getdate, now_datetime

from dgii_encf.dgii_encf.doctype.ecf_document.dgii_service_status import ENVIRONMENT_NAMES, _normalized_text
from dgii_encf.dgii_encf.doctype.ecf_document.technical_contingency_policy import (
    MAX_CONTINGENCY_DAYS,
    PHYSICAL_RECEIPT_ECF_TYPES,
    REPLACEMENT_DEADLINE_DAYS,
    contingency_term_status,
    deadline_after_days,
    is_contingency_replacement,
    replacement_deadline_status,
    validate_physical_receipt_number,
    validate_replacement_context,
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


def _parse_maintenance_start_datetime(window_day, start_time):
    day_text = str(window_day or "").strip()
    time_text = str(start_time or "").strip()
    if not day_text:
        raise ValueError("Selecciona una fecha de ventana de mantenimiento DGII.")

    parsed_date = None
    for date_fmt in ("%d-%m-%Y", "%Y-%m-%d", "%d/%m/%Y"):
        try:
            parsed_date = datetime.strptime(day_text, date_fmt).date()
            break
        except ValueError:
            continue
    if parsed_date is None:
        raise ValueError(f"La fecha de la ventana de mantenimiento no es válida: {day_text}.")

    if not time_text:
        return datetime.combine(parsed_date, datetime.min.time()).strftime("%Y-%m-%d %H:%M:%S")

    parsed_time = None
    for time_fmt in ("%I:%M %p", "%I:%M%p", "%H:%M:%S", "%H:%M"):
        try:
            parsed_time = datetime.strptime(time_text.upper(), time_fmt).time()
            break
        except ValueError:
            continue
    if parsed_time is None:
        raise ValueError(f"La hora de inicio de la ventana de mantenimiento no es válida: {time_text}.")

    return datetime.combine(parsed_date, parsed_time).strftime("%Y-%m-%d %H:%M:%S")


def _build_maintenance_prefill(window_day, start_time, end_time, environment):
    incident_started_at = _parse_maintenance_start_datetime(window_day, start_time)
    env_label = str(environment or "").strip() or "DGII"
    time_range = f" de {start_time} a {end_time}" if start_time and end_time else ""
    reason = (
        f"Ventana de mantenimiento programado DGII ({env_label}): {window_day}{time_range}. "
        "Confirmar entrada y salida manualmente en OFV."
    )
    return {
        "incident_started_at": incident_started_at,
        "reason": reason,
        "status": "Borrador",
        "environment": env_label,
    }


@frappe.whitelist()
def get_maintenance_windows_for_contingency(company, environment=None):
    company = str(company or "").strip()
    if not company:
        frappe.throw(_("Selecciona la empresa antes de consultar las ventanas de mantenimiento DGII."), frappe.ValidationError)

    settings_row = frappe.db.get_value(
        "ECF Settings",
        {"company": company},
        ["name", "environment"],
        as_dict=True,
    )
    if not settings_row:
        frappe.throw(_("No existe configuración ECF Settings para la empresa seleccionada."), frappe.ValidationError)

    configured_environment = settings_row.environment
    target_environment = str(environment or configured_environment or "").strip()
    if target_environment not in ENVIRONMENT_NAMES:
        frappe.throw(
            _("El ambiente {0} no es compatible para consultar ventanas de mantenimiento DGII.").format(
                target_environment
            ),
            frappe.ValidationError,
        )

    from dgii_encf.dgii_encf.doctype.ecf_settings.ecf_settings import get_dgii_maintenance_windows

    try:
        windows = get_dgii_maintenance_windows(settings_row.name, environment=target_environment)
    except ValueError as error:
        frappe.throw(_(str(error)), frappe.ValidationError)

    return {
        "settings_name": settings_row.name,
        "environment": target_environment,
        "windows": windows,
    }


@frappe.whitelist()
def build_maintenance_contingency_prefill(company, window_day, start_time=None, end_time=None, environment=None):
    company = str(company or "").strip()
    if not company:
        frappe.throw(_("Selecciona la empresa antes de prellenar la contingencia."), frappe.ValidationError)

    configured_environment = frappe.db.get_value("ECF Settings", {"company": company}, "environment")
    if not configured_environment:
        frappe.throw(_("No existe configuración ECF Settings para la empresa seleccionada."), frappe.ValidationError)

    selected_environment = str(environment or configured_environment).strip()
    allowed_aliases = ENVIRONMENT_NAMES.get(configured_environment, set())
    if (
        selected_environment != configured_environment
        and selected_environment not in ENVIRONMENT_NAMES
        and _normalized_text(selected_environment) not in allowed_aliases
    ):
        frappe.throw(
            _("El ambiente {0} no es compatible con la configuración de la empresa.").format(selected_environment),
            frappe.ValidationError,
        )

    try:
        return _build_maintenance_prefill(window_day, start_time, end_time, selected_environment)
    except ValueError as error:
        frappe.throw(_(str(error)), frappe.ValidationError)


def _create_and_submit_replacement_invoice(contingency, receipt, ecf_type):
    source_name = str(receipt.source_sales_invoice or "").strip()
    if not source_name:
        raise ValueError("Falta la factura de venta origen para generar el reemplazo automático.")

    source_invoice = frappe.get_doc("Sales Invoice", source_name)
    replacement_invoice = frappe.copy_doc(source_invoice)
    replacement_invoice.dgii_ecf_type = ecf_type
    replacement_invoice.dgii_encf = None
    replacement_invoice.dgii_607_ncf = None
    replacement_invoice.dgii_contingency_replacement = 1
    replacement_invoice.dgii_contingency_record = contingency.name
    replacement_invoice.dgii_contingency_receipt_number = str(receipt.receipt_number or "").strip()
    replacement_invoice.insert()
    replacement_invoice.submit()

    ecf_doc_name = frappe.db.get_value(
        "ECF Document", {"sales_invoice": replacement_invoice.name}, "name"
    )
    if not ecf_doc_name:
        raise ValueError("No se generó el registro e-CF de reemplazo al someter la factura.")

    frappe.db.set_value(
        "ECF Document",
        ecf_doc_name,
        {
            "contingency_replacement": 1,
            "contingency_record": contingency.name,
            "contingency_receipt_number": str(receipt.receipt_number or "").strip(),
            "buyer_delivery_status": NO_BUYER_DELIVERY_STATUS,
        },
        update_modified=False,
    )
    receipt.replacement_sales_invoice = replacement_invoice.name
    receipt.replacement_ecf_document = ecf_doc_name
    if getattr(receipt, "name", None):
        frappe.db.set_value(
            "ECF Contingency Receipt",
            receipt.name,
            {
                "replacement_sales_invoice": replacement_invoice.name,
                "replacement_ecf_document": ecf_doc_name,
            },
            update_modified=False,
        )
    return {
        "receipt_number": str(receipt.receipt_number or "").strip(),
        "replacement_sales_invoice": replacement_invoice.name,
        "replacement_ecf_document": ecf_doc_name,
        "ecf_type": ecf_type,
        "modification_code": "4",
        "buyer_delivery_status": NO_BUYER_DELIVERY_STATUS,
    }


@frappe.whitelist()
def replace_contingency_receipts_bulk(contingency_name):
    contingency = frappe.get_doc("ECF Technical Contingency", contingency_name)
    contingency.check_permission("write")
    frappe.has_permission("Sales Invoice", "create", throw=True)

    if contingency.status != "Pendiente de regularización":
        frappe.throw(
            _("El reemplazo masivo solo está disponible cuando la contingencia está en estado Pendiente de regularización."),
            frappe.ValidationError,
        )

    now = now_datetime()
    replaced = []
    skipped = []
    failed = []
    receipts = contingency.receipts or []

    for index, receipt in enumerate(receipts, start=1):
        receipt_number = str(receipt.receipt_number or "").strip()
        if receipt.replacement_ecf_document or receipt.replacement_sales_invoice:
            skipped.append(
                {
                    "receipt_number": receipt_number,
                    "reason": "Ya tiene e-CF de reemplazo vinculado.",
                }
            )
            continue

        savepoint_name = f"dgii_cont_repl_{index}"
        try:
            frappe.db.savepoint(savepoint_name)
            receipt_type = str(receipt.receipt_type or "").strip().upper()
            ecf_type = PHYSICAL_RECEIPT_ECF_TYPES.get(receipt_type)
            validate_replacement_context(
                contingency_status=contingency.status,
                contingency_company=contingency.company,
                invoice_company=contingency.company,
                exit_date=contingency.ofv_exit_date,
                receipts=receipts,
                receipt_number=receipt_number,
                ecf_type=ecf_type,
                invoice_name=None,
                now=now,
            )
            result = _create_and_submit_replacement_invoice(contingency, receipt, ecf_type)
            replaced.append(result)
        except Exception as error:
            frappe.db.rollback(save_point=savepoint_name)
            failed.append(
                {
                    "receipt_number": receipt_number,
                    "error": str(error),
                }
            )

    return {
        "contingency": contingency.name,
        "replaced": replaced,
        "skipped": skipped,
        "failed": failed,
    }