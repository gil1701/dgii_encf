import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate, nowdate

from dgii_encf.dgii_encf.doctype.ecf_document.technical_contingency_policy import (
    PHYSICAL_RECEIPT_TYPES,
    validate_physical_receipt_number,
)


def _normalize_digits(value, label):
    text = str(value or "").strip()
    if not text or not text.isdigit():
        raise ValueError(f"{label} debe contener solo dígitos.")
    return text


def format_physical_ncf(receipt_type, number, width=8):
    receipt_type = str(receipt_type or "").strip().upper()
    digits = str(number or "").strip()
    if not digits.isdigit():
        raise ValueError("El número de secuencia Serie B debe contener solo dígitos.")
    padded = digits.zfill(max(width, len(digits)))
    candidate = f"{receipt_type}{padded}"
    return validate_physical_receipt_number(receipt_type, candidate)


class ECFPhysicalSequence(Document):
    def validate(self):
        try:
            self._validate_sequence()
        except ValueError as error:
            frappe.throw(_(str(error)), frappe.ValidationError)

    def _validate_sequence(self):
        receipt_type = str(self.receipt_type or "").strip().upper()
        if receipt_type not in PHYSICAL_RECEIPT_TYPES:
            raise ValueError("Selecciona un tipo de comprobante Serie B válido (B01–B17).")
        self.receipt_type = receipt_type
        self.prefix = receipt_type

        first_text = _normalize_digits(self.first_number, "El número inicial")
        last_text = _normalize_digits(self.last_number, "El número final")
        next_text = _normalize_digits(self.next_number or first_text, "El próximo número")

        width = max(len(first_text), len(last_text), 8)
        first_num = int(first_text)
        last_num = int(last_text)
        next_num = int(next_text)

        if first_num <= 0 or last_num <= 0:
            raise ValueError("Los números de la secuencia Serie B deben ser mayores que cero.")
        if first_num > last_num:
            raise ValueError("El número inicial no puede ser mayor que el número final.")
        if next_num < first_num or next_num > last_num + 1:
            raise ValueError("El próximo número debe estar dentro del rango autorizado.")
        if not self.expiration_date:
            raise ValueError("Registra la fecha de vencimiento de la secuencia Serie B.")

        self.first_number = first_text.zfill(width)
        self.last_number = last_text.zfill(width)
        self.next_number = next_text.zfill(width)
        # Validate formatting of boundary NCFs
        format_physical_ncf(receipt_type, self.first_number, width=width)
        format_physical_ncf(receipt_type, self.last_number, width=width)


def reserve_next_physical_receipt_number(company, receipt_type, issue_date=None):
    company = str(company or "").strip()
    receipt_type = str(receipt_type or "").strip().upper()
    if not company:
        raise ValueError("La empresa es obligatoria para asignar un comprobante Serie B.")
    if receipt_type not in PHYSICAL_RECEIPT_TYPES:
        raise ValueError(f"Tipo de comprobante Serie B no válido: {receipt_type}.")

    effective_date = getdate(issue_date or nowdate())
    rows = frappe.db.sql(
        """
        SELECT name, first_number, last_number, next_number, expiration_date
        FROM `tabECF Physical Sequence`
        WHERE company = %s
          AND receipt_type = %s
          AND disabled = 0
        ORDER BY expiration_date ASC, creation ASC
        FOR UPDATE
        """,
        (company, receipt_type),
        as_dict=True,
    )
    if not rows:
        raise ValueError(
            f"No hay una secuencia Serie B activa para {receipt_type} en la empresa {company}."
        )

    for row in rows:
        exp_date = getdate(row.expiration_date) if row.expiration_date else None
        if not exp_date or exp_date < effective_date:
            continue
        first_text = str(row.first_number or "").strip()
        last_text = str(row.last_number or "").strip()
        next_text = str(row.next_number or first_text).strip()
        width = max(len(first_text), len(last_text), len(next_text), 8)
        next_num = int(next_text)
        last_num = int(last_text)
        if next_num > last_num:
            continue

        ncf = format_physical_ncf(receipt_type, str(next_num), width=width)
        new_next = str(next_num + 1).zfill(width)
        frappe.db.set_value(
            "ECF Physical Sequence",
            row.name,
            "next_number",
            new_next,
            update_modified=False,
        )
        return ncf

    raise ValueError(
        f"No hay secuencias Serie B vigentes y con números disponibles para {receipt_type} en {company}."
    )
