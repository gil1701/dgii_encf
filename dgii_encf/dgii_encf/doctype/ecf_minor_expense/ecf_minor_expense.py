import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt


class ECFMinorExpense(Document):
    def validate(self):
        if self.currency != "DOP":
            frappe.throw(_("Los gastos menores e-CF 43 solo admiten DOP en esta versión."), frappe.ValidationError)
        if not self.items:
            frappe.throw(_("Agrega al menos una línea de gasto menor."), frappe.ValidationError)

        total = 0
        for row in self.items:
            if not row.expense_type:
                frappe.throw(_("Cada línea requiere un tipo o concepto de gasto."), frappe.ValidationError)
            if flt(row.amount) <= 0:
                frappe.throw(_("El monto de cada gasto debe ser mayor que cero."), frappe.ValidationError)
            total += flt(row.amount)
        self.grand_total = total