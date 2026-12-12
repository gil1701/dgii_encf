import frappe
from frappe import _


def create_ecf_cancellation_followup(invoice, method=None):
    """Create a native ToDo after local cancellation when a fiscal e-CF exists."""
    try:
        document = frappe.db.get_value(
            "ECF Document",
            {"sales_invoice": invoice.name},
            [
                "name",
                "encf",
                "dgii_status",
                "track_id",
                "anecf_status",
                "buyer_delivery_status",
            ],
            as_dict=True,
        )
        if not document or document.anecf_status == "Anulación confirmada":
            return None

        marker = f"[DGII e-CF follow-up: {invoice.name}:{document.name}]"
        description = _cancellation_followup_description(marker, document)
        existing = frappe.db.get_value(
            "ToDo",
            {
                "reference_type": "Sales Invoice",
                "reference_name": invoice.name,
                "description": ["like", f"{marker}%"],
            },
            "name",
        )
        if existing:
            return existing

        todo = frappe.get_doc(
            {
                "doctype": "ToDo",
                "description": description,
                "reference_type": "Sales Invoice",
                "reference_name": invoice.name,
                "status": "Open",
                "priority": "High",
                "allocated_to": invoice.owner
                if invoice.owner and frappe.db.exists("User", invoice.owner)
                else None,
            }
        )
        todo.insert(ignore_permissions=True)
        return todo.name
    except Exception:
        frappe.logger("dgii_encf").exception(
            "No se pudo crear el seguimiento DGII para la factura cancelada %s.", invoice.name
        )
        return None


def _cancellation_followup_description(marker, document):
    status = str(document.dgii_status or "").strip()
    anecf_status = str(document.anecf_status or "").strip()
    if status in {"Aceptado", "Aceptado condicional"}:
        guidance = _(
            "El e-CF ya fue aceptado por DGII. No uses ANECF; revisa la cancelación contable "
            "y prepara la nota de crédito e-CF 34 correspondiente, referenciando el comprobante aceptado."
        )
    elif (
        status in {"No enviado", "Fallo de red"}
        and not document.track_id
        and document.buyer_delivery_status in {None, "", "No evaluado"}
        and anecf_status in {None, "", "No solicitada", "Error local", "Error de autenticación", "Rechazada"}
    ):
        guidance = _(
            "Confirma que el e-NCF nunca se transmitió a DGII ni al comprador. Si sigue sin enviar, "
            "usa la acción explícita ANECF en ECF Document; no reutilices la secuencia."
        )
    else:
        guidance = _(
            "Verifica primero el estado del comprobante con DGII y el receptor. No envíes ANECF ni "
            "reemitas el e-NCF mientras el resultado sea incierto; después aplica el procedimiento fiscal correspondiente."
        )
    return f"{marker}\n{guidance}"