from decimal import Decimal, InvalidOperation

import frappe
from frappe import _


def prevent_unsafe_ecf_cancellation(invoice, method=None):
    source = frappe.db.sql(
        """SELECT name, company, docstatus
           FROM `tabSales Invoice` WHERE name = %s FOR UPDATE""",
        (invoice.name,),
        as_dict=True,
    )
    if not source or source[0].company != invoice.company or int(source[0].docstatus or 0) != 1:
        frappe.db.rollback()
        frappe.throw(
            _("No se pudo confirmar que la factura fuente siga enviada; no se puede continuar con la cancelación."),
            frappe.ValidationError,
        )

    documents = frappe.db.sql(
        """SELECT name, company, dgii_status, anecf_status, track_id,
                  buyer_delivery_status, grand_total, currency
           FROM `tabECF Document` WHERE sales_invoice = %s FOR UPDATE""",
        (invoice.name,),
        as_dict=True,
    )
    for document in documents:
        status = str(document.dgii_status or "").strip()
        anecf_status = str(document.anecf_status or "").strip()
        if document.company != invoice.company:
            frappe.throw(
                _("El e-CF asociado pertenece a otra empresa; verifica el historial fiscal antes de cancelar."),
                frappe.ValidationError,
            )

        if (
            anecf_status == "Anulación confirmada"
            and status in {"No enviado", "Fallo de red"}
            and not document.track_id
            and document.buyer_delivery_status in {None, "", "No evaluado"}
        ):
            continue

        if anecf_status not in {"", "No solicitada", "Error local", "Error de autenticación", "Rechazada"}:
            frappe.throw(
                _("El estado ANECF es incierto o contradictorio; verifica el historial fiscal antes de cancelar."),
                frappe.ValidationError,
            )

        if status in {"Aceptado", "Aceptado condicional"}:
            if _has_accepted_total_cancellation(invoice, document):
                continue
            frappe.throw(
                _(
                    "El e-CF fue aceptado por DGII. Conserva la factura contabilizada y revisa con contabilidad "
                    "el procedimiento fiscal pertinente, incluida la nota de crédito e-CF 34 cuando corresponda. "
                    "No uses ANECF para un comprobante aceptado; una nota parcial o pendiente no autoriza esta cancelación."
                ),
                frappe.ValidationError,
            )

        if status == "Rechazado":
            continue

        if (
            status in {"No enviado", "Fallo de red"}
            and not document.track_id
            and document.buyer_delivery_status in {None, "", "No evaluado", "Pendiente"}
        ):
            continue

        frappe.throw(
            _(
                "El estado fiscal o de entrega es incierto o está en curso; verifica con DGII y el comprador "
                "antes de cancelar. No envíes ANECF ni reenvíes el e-NCF mientras exista incertidumbre."
            ),
            frappe.ValidationError,
        )


def _has_accepted_total_cancellation(invoice, document):
    try:
        total = Decimal(str(document.grand_total))
        if not total.is_finite() or total <= 0:
            return False
    except (InvalidOperation, TypeError, ValueError):
        return False

    notes = frappe.db.get_all(
        "ECF Document",
        filters={
            "modified_ecf_document": document.name,
            "company": invoice.company,
            "ecf_type": "34",
            "modification_code": "1 - Anula el NCF modificado (anulación total)",
            "dgii_status": ["in", ["Aceptado", "Aceptado condicional"]],
            "docstatus": ["!=", 2],
        },
        fields=["sales_invoice", "anecf_status", "grand_total", "currency"],
    )
    for note in notes:
        if note.anecf_status not in {None, "", "No solicitada", "Error local", "Error de autenticación", "Rechazada"}:
            continue
        try:
            note_total = Decimal(str(note.grand_total))
            if (
                not note_total.is_finite()
                or note_total != total
                or not document.currency
                or note.currency != document.currency
            ):
                continue
        except (InvalidOperation, TypeError, ValueError):
            continue
        if note.sales_invoice and frappe.db.exists(
            "Sales Invoice",
            {
                "name": note.sales_invoice,
                "company": invoice.company,
                "docstatus": 1,
                "is_return": 1,
                "is_debit_note": 0,
                "return_against": invoice.name,
            },
        ):
            return True
    return False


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
            "El e-CF fue aceptado por DGII y la factura original ya está cancelada. No uses ANECF; "
            "solicita una revisión fiscal y contable manual del historial y de cualquier nota vinculada. "
            "La factura cancelada no puede usarse como origen normal de una nota de crédito."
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