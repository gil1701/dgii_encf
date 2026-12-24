import unittest
from unittest.mock import patch

import frappe
from frappe.handler import execute_cmd
from frappe.tests.utils import FrappeTestCase

from dgii_encf.dgii_encf.dunning_integration import create_dunning_debit_note
from erpnext.accounts.doctype.sales_invoice.sales_invoice import create_dunning


def _is_dunning_integration_site():
	site = getattr(frappe.local, "site", None)
	return bool(site and site.startswith("dunning-mora-integration-"))


@unittest.skipUnless(_is_dunning_integration_site(), "requires the isolated synthetic Dunning site")
class DunningDebitNoteSiteFlowTests(FrappeTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")

	def setUp(self):
		self.company = "Mora Integration Test"
		self.suffix = frappe.generate_hash(length=6).upper()
		self.income_account = "Service - MIT"
		self.cost_center = "Main - MIT"
		self.cash_account = "Cash - MIT"
		self._make_item_and_tax_template()
		self._make_mode_of_payment()
		self._make_dunning_type()
		self.invoice = self._make_overdue_invoice()
		self._make_synthetic_source_ecf()

	def test_dunning_note_and_native_payment_settle_both_invoices_partially_then_fully(self):
		dunning = create_dunning(self.invoice.name, ignore_permissions=True)
		self.assertEqual(dunning.dunning_type, self.dunning_type.name)
		self.assertGreater(dunning.dunning_amount, 0)
		self.assertEqual(dunning.get("dgii_debit_note"), self.invoice.name)
		dunning.insert(ignore_permissions=True)
		self.assertFalse(dunning.get("dgii_debit_note"))
		self.assertFalse(frappe.db.get_value("Sales Invoice", {"dgii_dunning": dunning.name}, "name"))
		dunning.submit()
		dunning.reload()

		self.assertEqual(dunning.status, "Unresolved")
		debit_note = frappe.get_doc("Sales Invoice", dunning.dgii_debit_note)
		self.assertEqual(debit_note.docstatus, 1)
		self.assertEqual(debit_note.return_against, self.invoice.name)
		self.assertEqual(debit_note.dgii_dunning, dunning.name)
		self.assertEqual(debit_note.dgii_ecf_type, "33")
		self.assertEqual(debit_note.dgii_modified_ecf_document, self.source_ecf.name)
		self.assertAlmostEqual(debit_note.grand_total, dunning.dunning_amount, places=2)
		self.assertEqual(frappe.db.count("ECF Document", {"sales_invoice": debit_note.name}), 0)

		self.assertEqual(create_dunning_debit_note(dunning), debit_note.name)
		self.assertEqual(
			frappe.db.count("Sales Invoice", {"dgii_dunning": dunning.name}),
			1,
		)
		native_payment_entry_method = "erpnext.accounts.doctype.payment_entry.payment_entry.get_payment_entry"
		self.assertEqual(
			frappe.override_whitelisted_method(native_payment_entry_method),
			"dgii_encf.dgii_encf.dunning_integration.get_payment_entry",
		)

		partial_payment = self._get_dunning_payment_entry(dunning.name, 10)
		partial_payment.mode_of_payment = self.mode_of_payment.name
		self.assertEqual(
			{row.reference_name for row in partial_payment.references},
			{self.invoice.name, debit_note.name},
		)
		self.assertFalse(any(row.dunning == dunning.name for row in partial_payment.deductions))
		for reference in partial_payment.references:
			reference.allocated_amount = 5
		partial_payment.paid_amount = 10
		partial_payment.received_amount = 10
		partial_payment.insert(ignore_permissions=True)
		partial_payment.submit()

		self.invoice.reload()
		debit_note.reload()
		dunning.reload()
		self.assertAlmostEqual(self.invoice.outstanding_amount, 95, places=2)
		self.assertAlmostEqual(debit_note.outstanding_amount, 5, places=2)
		self.assertEqual(dunning.status, "Unresolved")
		self.assertAlmostEqual(dunning.get_unpaid_base_dunning_amount(), 5, places=2)

		final_payment = self._get_dunning_payment_entry(dunning.name, 100)
		final_payment.mode_of_payment = self.mode_of_payment.name
		self.assertEqual(
			{row.reference_name for row in final_payment.references},
			{self.invoice.name, debit_note.name},
		)
		self.assertFalse(any(row.dunning == dunning.name for row in final_payment.deductions))
		final_payment.insert(ignore_permissions=True)
		final_payment.submit()

		self.invoice.reload()
		debit_note.reload()
		dunning.reload()
		self.assertAlmostEqual(self.invoice.outstanding_amount, 0, places=2)
		self.assertAlmostEqual(debit_note.outstanding_amount, 0, places=2)
		self.assertEqual(dunning.status, "Resolved")
		self.assertAlmostEqual(dunning.get_unpaid_base_dunning_amount(), 0, places=2)

		final_payment.cancel()
		self.invoice.reload()
		debit_note.reload()
		dunning.reload()
		self.assertAlmostEqual(self.invoice.outstanding_amount, 95, places=2)
		self.assertAlmostEqual(debit_note.outstanding_amount, 5, places=2)
		self.assertEqual(dunning.status, "Unresolved")

	def _get_dunning_payment_entry(self, dunning_name, amount):
		with patch.dict(
			frappe.form_dict,
			{
				"dt": "Dunning",
				"dn": dunning_name,
				"party_amount": amount,
				"bank_account": self.cash_account,
			},
			clear=True,
		):
			return execute_cmd(
				"erpnext.accounts.doctype.payment_entry.payment_entry.get_payment_entry"
			)

	def _make_item_and_tax_template(self):
		item_group = frappe.db.get_value("Item Group", {"is_group": 0}, "name")
		self.item = frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": f"MORA-TEST-{self.suffix}",
				"item_name": f"Mora sintética {self.suffix}",
				"item_group": item_group,
				"stock_uom": "Nos",
				"is_stock_item": 0,
				"is_sales_item": 1,
			}
		)
		self.item.insert(ignore_permissions=True)

		self.tax_template = frappe.new_doc("Sales Taxes and Charges Template")
		self.tax_template.title = f"Impuestos de prueba sin cargo {self.suffix}"
		self.tax_template.company = self.company
		self.tax_template.append(
			"taxes",
			{
				"charge_type": "On Net Total",
				"account_head": "ITBIS - MIT",
				"description": "Fila sintética de tasa cero",
				"rate": 0,
			},
		)
		self.tax_template.insert(ignore_permissions=True)

	def _make_mode_of_payment(self):
		self.mode_of_payment = frappe.new_doc("Mode of Payment")
		self.mode_of_payment.mode_of_payment = f"Mora efectivo {self.suffix}"
		self.mode_of_payment.type = "Cash"
		self.mode_of_payment.dgii_encf_payment_method = "Efectivo"
		self.mode_of_payment.append(
			"accounts",
			{"company": self.company, "default_account": self.cash_account},
		)
		self.mode_of_payment.insert(ignore_permissions=True)

	def _make_dunning_type(self):
		for name in frappe.get_all(
			"Dunning Type", filters={"company": self.company, "is_default": 1}, pluck="name"
		):
			frappe.db.set_value("Dunning Type", name, "is_default", 0)

		self.dunning_type = frappe.new_doc("Dunning Type")
		self.dunning_type.dunning_type = f"Mora sintética {self.suffix}"
		self.dunning_type.company = self.company
		self.dunning_type.is_default = 1
		self.dunning_type.dunning_fee = 10
		self.dunning_type.rate_of_interest = 0
		self.dunning_type.income_account = self.income_account
		self.dunning_type.cost_center = self.cost_center
		self.dunning_type.dgii_create_debit_note = 1
		self.dunning_type.dgii_mora_debit_note_item = self.item.name
		self.dunning_type.dgii_mora_debit_note_taxes_and_charges = self.tax_template.name
		self.dunning_type.insert(ignore_permissions=True)

	def _make_overdue_invoice(self):
		customer_group = frappe.db.get_value("Customer Group", {"is_group": 0}, "name")
		territory = frappe.db.get_value("Territory", {"is_group": 0}, "name")
		customer = frappe.get_doc(
			{
				"doctype": "Customer",
				"customer_name": f"Cliente de mora {self.suffix}",
				"customer_type": "Individual",
				"customer_group": customer_group,
				"territory": territory,
			}
		)
		customer.insert(ignore_permissions=True)

		invoice = frappe.new_doc("Sales Invoice")
		invoice.company = self.company
		invoice.customer = customer.name
		today = frappe.utils.nowdate()
		invoice.posting_date = today
		invoice.due_date = today
		invoice.debit_to = "Debtors - MIT"
		invoice.currency = "DOP"
		invoice.conversion_rate = 1
		invoice.append(
			"items",
			{
				"item_code": self.item.name,
				"qty": 1,
				"rate": 100,
				"income_account": self.income_account,
				"cost_center": self.cost_center,
			},
		)
		invoice.set_missing_values()
		invoice.posting_date = today
		invoice.due_date = today
		if not invoice.get("payment_schedule"):
			invoice.append(
				"payment_schedule",
				{"due_date": today, "invoice_portion": 100, "payment_amount": 100},
			)
		invoice.calculate_taxes_and_totals()
		invoice.insert(ignore_permissions=True)
		invoice.submit()

		past_due_date = frappe.utils.add_days(today, -1)
		frappe.db.set_value("Sales Invoice", invoice.name, "due_date", past_due_date)
		for schedule in invoice.get("payment_schedule") or []:
			frappe.db.set_value("Payment Schedule", schedule.name, "due_date", past_due_date)
		invoice.reload()
		return invoice

	def _make_synthetic_source_ecf(self):
		self.source_ecf = frappe.new_doc("ECF Document")
		self.source_ecf.company = self.company
		self.source_ecf.currency = "DOP"
		self.source_ecf.issue_date = self.invoice.posting_date
		self.source_ecf.ecf_type = "31"
		self.source_ecf.encf = "E310000000001"
		self.source_ecf.sales_invoice = self.invoice.name
		self.source_ecf.grand_total = self.invoice.grand_total
		with patch(
			"dgii_encf.dgii_encf.doctype.ecf_document.ecf_document.ensure_electronic_invoicing_enabled"
		):
			self.source_ecf.insert(ignore_permissions=True)
		self.invoice.db_set("dgii_encf", self.source_ecf.encf, update_modified=False)


if __name__ == "__main__":
	import unittest

	unittest.main()