import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from dgii_encf.dgii_encf import dunning_integration


class FakeDocument(dict):
	__getattr__ = dict.__getitem__

	def __init__(self, **values):
		super().__init__(**values)
		self.set_missing_ref_details = Mock()
		self.set_amounts = Mock()

	def set(self, fieldname, value):
		self[fieldname] = value

	def append(self, fieldname, value):
		self.setdefault(fieldname, []).append(value)

	def precision(self, fieldname):
		return 2


class DunningIntegrationTests(unittest.TestCase):
	def test_dunning_creation_clears_the_mapped_source_invoice_from_note_link(self):
		dunning = FakeDocument(
			dgii_debit_note="SINV-1",
			overdue_payments=[{"sales_invoice": "SINV-1"}],
		)

		dunning_integration.clear_source_invoice_from_dunning_debit_note_link(dunning)

		self.assertIsNone(dunning.dgii_debit_note)

	def test_requires_one_unique_sales_invoice_for_the_dunning(self):
		dunning = SimpleNamespace(
			overdue_payments=[
				SimpleNamespace(sales_invoice="SINV-1"),
				SimpleNamespace(sales_invoice="SINV-1"),
			]
		)

		self.assertEqual(dunning_integration.get_single_source_invoice(dunning), "SINV-1")

		dunning.overdue_payments.append(SimpleNamespace(sales_invoice="SINV-2"))
		with self.assertRaisesRegex(ValueError, "una sola factura"):
			dunning_integration.get_single_source_invoice(dunning)

	def test_payment_entry_replaces_native_dunning_deduction_with_invoice_reference(self):
		payment_entry = FakeDocument(
			references=[
				{
					"reference_doctype": "Sales Invoice",
					"reference_name": "SINV-1",
					"outstanding_amount": 100,
					"allocated_amount": 100,
				}
			],
			deductions=[
				{"dunning": "DUN-1", "amount": -10, "account": "Interest - ACME"},
				{"amount": -2, "account": "Rounding - ACME"},
			],
		)
		dunning = SimpleNamespace(
			name="DUN-1",
			overdue_payments=[SimpleNamespace(sales_invoice="SINV-1")],
		)
		debit_note = SimpleNamespace(
			name="SINV-2",
			docstatus=1,
			dgii_dunning="DUN-1",
			return_against="SINV-1",
			grand_total=10,
			outstanding_amount=6,
			due_date="2026-12-24",
		)

		dunning_integration.replace_dunning_deduction_with_debit_note(
			payment_entry, dunning, debit_note
		)

		self.assertEqual(
			payment_entry.references,
			[
				{
					"reference_doctype": "Sales Invoice",
					"reference_name": "SINV-1",
					"outstanding_amount": 100,
					"allocated_amount": 100,
				},
				{
					"reference_doctype": "Sales Invoice",
					"reference_name": "SINV-2",
					"total_amount": 10,
					"outstanding_amount": 6,
					"allocated_amount": 6,
					"due_date": "2026-12-24",
				},
			],
		)
		self.assertEqual(payment_entry.deductions, [{"amount": -2, "account": "Rounding - ACME"}])
		payment_entry.set_missing_ref_details.assert_called_once_with()
		payment_entry.set_amounts.assert_called_once_with()

	def test_payment_entry_reference_is_idempotent_and_supports_partial_outstanding(self):
		payment_entry = FakeDocument(
			references=[
				{
					"reference_doctype": "Sales Invoice",
					"reference_name": "SINV-2",
					"allocated_amount": 4,
				}
			],
			deductions=[{"dunning": "DUN-1", "amount": -10}],
		)

		dunning_integration.replace_dunning_deduction_with_debit_note(
			payment_entry,
			SimpleNamespace(
				name="DUN-1",
				overdue_payments=[SimpleNamespace(sales_invoice="SINV-1")],
			),
			SimpleNamespace(
				name="SINV-2",
				docstatus=1,
				dgii_dunning="DUN-1",
				return_against="SINV-1",
				grand_total=10,
				outstanding_amount=6,
				due_date="2026-12-24",
			),
		)

		self.assertEqual(len(payment_entry.references), 1)
		self.assertEqual(payment_entry.references[0]["allocated_amount"], 4)
		self.assertEqual(payment_entry.deductions, [])

	def test_dunning_unpaid_charge_tracks_debit_note_outstanding_after_partial_payment(self):
		class BaseDunning:
			def get_unpaid_base_dunning_amount(self, ignore_successors=False):
				return 10

		class ExtendedDunning(dunning_integration.DunningDebitNoteMixin, BaseDunning):
			name = "DUN-1"
			dgii_debit_note = "SINV-2"

			def get(self, fieldname):
				return getattr(self, fieldname, None)

			def precision(self, fieldname):
				return 2

			def get_settled_successor(self):
				return None

		fake_frappe = SimpleNamespace(
			db=SimpleNamespace(
				get_value=Mock(
					return_value=SimpleNamespace(docstatus=1, outstanding_amount=3.063, conversion_rate=2)
				)
			),
		)
		with (
			patch.object(dunning_integration, "frappe", fake_frappe),
			patch.object(
				dunning_integration,
				"flt",
				side_effect=lambda value, precision=None: round(value, precision)
				if precision is not None
				else float(value),
			),
		):
			self.assertEqual(ExtendedDunning().get_unpaid_base_dunning_amount(), 6.13)

			fake_frappe.db.get_value.return_value = SimpleNamespace(
				docstatus=1, outstanding_amount=0, conversion_rate=2
			)
			self.assertEqual(ExtendedDunning().get_unpaid_base_dunning_amount(), 0)

	def test_dunning_without_linked_note_keeps_native_outstanding_calculation(self):
		class BaseDunning:
			def get_unpaid_base_dunning_amount(self, ignore_successors=False):
				return 10

		class ExtendedDunning(dunning_integration.DunningDebitNoteMixin, BaseDunning):
			dgii_debit_note = None

			def get(self, fieldname):
				return getattr(self, fieldname, None)

		self.assertEqual(ExtendedDunning().get_unpaid_base_dunning_amount(), 10)

	def test_note_payment_recalculates_native_dunning_status(self):
		dunning = SimpleNamespace(
			docstatus=1,
			name="DUN-1",
			get=lambda fieldname: "SINV-2" if fieldname == "dgii_debit_note" else None,
			get_unpaid_overdue_payments=Mock(return_value=[]),
		)
		invoice = SimpleNamespace(
			name="SINV-2",
			get=lambda fieldname: "DUN-1" if fieldname == "dgii_dunning" else None,
		)
		fake_frappe = SimpleNamespace(get_doc=Mock(return_value=dunning))

		with (
			patch.object(dunning_integration, "frappe", fake_frappe),
			patch(
				"erpnext.accounts.doctype.dunning.dunning.set_dunning_status"
			) as set_dunning_status,
		):
			dunning_integration.update_linked_dunning_after_debit_note(invoice)

		fake_frappe.get_doc.assert_called_once_with("Dunning", "DUN-1")
		set_dunning_status.assert_called_once_with(dunning, False, respect_manual_resolution=False)

	def test_payment_entry_updates_dunning_status_from_linked_note(self):
		dunning = SimpleNamespace(
			docstatus=1,
			get_unpaid_overdue_payments=Mock(return_value=[("SINV-1", 0)]),
		)
		payment_entry = FakeDocument(
			payment_type="Receive",
			party_type="Customer",
			references=[
				{"reference_doctype": "Sales Invoice", "reference_name": "SINV-1"},
				{"reference_doctype": "Sales Invoice", "reference_name": "SINV-2"},
			],
		)
		fake_frappe = SimpleNamespace(
			db=SimpleNamespace(
				has_column=Mock(return_value=True),
				get_value=Mock(side_effect=[None, "DUN-1"]),
			),
			get_doc=Mock(return_value=dunning),
		)

		with (
			patch.object(dunning_integration, "frappe", fake_frappe),
			patch(
				"erpnext.accounts.doctype.dunning.dunning.set_dunning_status"
			) as set_dunning_status,
		):
			dunning_integration.update_linked_dunnings_after_payment(payment_entry)

		self.assertEqual(fake_frappe.get_doc.call_args.args, ("Dunning", "DUN-1"))
		set_dunning_status.assert_called_once_with(dunning, True, respect_manual_resolution=False)


if __name__ == "__main__":
	unittest.main()