import frappe
from frappe import _
from frappe.model.document import Document

from dgii_encf.dgii_encf.doctype.ecf_document.validation import (
    normalize_sequence_number,
    validate_ecf_type,
)


class ECFSequence(Document):
    def on_trash(self):
        frappe.throw(
            _("Las secuencias e-CF se conservan para evitar reutilizar números fiscales y no se pueden eliminar."),
            frappe.ValidationError,
        )

    def validate(self):
        try:
            self.ecf_type = validate_ecf_type(self.ecf_type)
        except ValueError as error:
            frappe.throw(_(str(error)), frappe.ValidationError)

        try:
            first_number = normalize_sequence_number(self.first_number)
            last_number = normalize_sequence_number(self.last_number)
        except ValueError as error:
            frappe.throw(
                _(str(error)),
                frappe.ValidationError,
            )
        if int(first_number) > int(last_number):
            frappe.throw(
                _("El final del rango autorizado no puede ser menor que el inicio."),
                frappe.ValidationError,
            )
        self.first_number = first_number
        self.last_number = last_number

        if self.is_new():
            self.next_number = first_number
        elif self.name:
            if self.next_number is not None:
                try:
                    self.next_number = normalize_sequence_number(self.next_number)
                except ValueError as error:
                    frappe.throw(_(str(error)), frappe.ValidationError)

            previous = frappe.db.get_value(
                "ECF Sequence",
                self.name,
                [
                    "company",
                    "ecf_type",
                    "first_number",
                    "last_number",
                    "next_number",
                    "anecf_status",
                ],
                as_dict=True,
            )
            if previous:
                if previous.anecf_status not in {None, "", "No solicitada"}:
                    self.disabled = 1
                    if any(
                        getattr(self, fieldname) != previous.get(fieldname)
                        for fieldname in ("company", "ecf_type", "first_number", "last_number")
                    ):
                        frappe.throw(
                            _("No se puede cambiar una secuencia con una solicitud ANECF pendiente o registrada."),
                            frappe.ValidationError,
                        )
                if self.next_number != previous.next_number:
                    frappe.throw(
                        _("El siguiente número se controla automáticamente y no se puede modificar manualmente."),
                        frappe.ValidationError,
                    )
                range_changed = any(
                    getattr(self, fieldname) != previous.get(fieldname)
                    for fieldname in ("company", "ecf_type", "first_number", "last_number")
                )
                range_used = previous.next_number is None or previous.next_number != previous.first_number
                if range_changed and range_used:
                    frappe.throw(
                        _("No se puede cambiar una secuencia después de haber reservado un e-NCF."),
                        frappe.ValidationError,
                    )
                if range_changed:
                    self.next_number = first_number

        if self.next_number is not None and not int(first_number) <= int(self.next_number) <= int(last_number):
            frappe.throw(_("El siguiente número está fuera del rango autorizado."), frappe.ValidationError)

        overlapping_sequence = frappe.db.sql(
            """
            SELECT name
            FROM `tabECF Sequence`
            WHERE company = %s
              AND ecf_type = %s
              AND name != %s
              AND first_number <= %s
              AND last_number >= %s
            LIMIT 1
            """,
            (self.company, self.ecf_type, self.name or "", last_number, first_number),
        )
        if overlapping_sequence:
            frappe.throw(
                _("Este rango se solapa con otra secuencia configurada para la misma empresa y tipo de e-CF."),
                frappe.ValidationError,
            )