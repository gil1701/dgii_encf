import unittest
from types import ModuleType, SimpleNamespace
from unittest.mock import patch

from dgii_encf.dgii_encf.doctype.ecf_minor_expense.accounting import (
    build_journal_entry_payload,
    cancel_minor_expense_journal_entry,
    post_minor_expense_journal_entry,
)


class MinorExpenseAccountingTests(unittest.TestCase):
    def test_builds_balanced_journal_entry_with_line_level_expense_accounts(self):
        expense = SimpleNamespace(
            company="Mi Empresa",
            posting_date="2026-12-02",
            name="ECFM-2026-00001",
            dgii_encf="E430000000001",
            payment_account="Caja - ME",
            get=lambda fieldname: {
                "items": [
                    SimpleNamespace(
                        expense_account="Transporte - ME",
                        cost_center="Administración - ME",
                        amount=125.50,
                    ),
                    SimpleNamespace(
                        expense_account="Alimentos - ME",
                        cost_center="Administración - ME",
                        amount=74.50,
                    ),
                ]
            }.get(fieldname),
        )

        payload = build_journal_entry_payload(expense)

        self.assertEqual(payload["doctype"], "Journal Entry")
        self.assertEqual(payload["company"], "Mi Empresa")
        self.assertEqual(payload["posting_date"], "2026-12-02")
        self.assertEqual(payload["user_remark"], "Gasto menor ECFM-2026-00001 - E430000000001")
        debits = [row["debit_in_account_currency"] for row in payload["accounts"][:-1]]
        credit = payload["accounts"][-1]["credit_in_account_currency"]
        self.assertEqual(debits, [125.5, 74.5])
        self.assertEqual(sum(debits), credit)
        self.assertEqual(payload["accounts"][-1]["account"], "Caja - ME")

    def test_rejects_missing_account_or_cost_center(self):
        expense = SimpleNamespace(
            company="Mi Empresa",
            posting_date="2026-12-02",
            name="ECFM-2026-00001",
            dgii_encf="",
            payment_account="Caja - ME",
            get=lambda fieldname: {
                "items": [
                    SimpleNamespace(expense_account="Transporte - ME", cost_center="", amount=10)
                ]
            }.get(fieldname),
        )

        with self.assertRaisesRegex(ValueError, "centro de costo"):
            build_journal_entry_payload(expense)

    def test_rejects_non_positive_amounts(self):
        expense = SimpleNamespace(
            company="Mi Empresa",
            posting_date="2026-12-02",
            name="ECFM-2026-00001",
            dgii_encf="",
            payment_account="Caja - ME",
            get=lambda fieldname: {
                "items": [
                    SimpleNamespace(expense_account="Transporte - ME", cost_center="Administración - ME", amount=0)
                ]
            }.get(fieldname),
        )

        with self.assertRaisesRegex(ValueError, "mayor que cero"):
            build_journal_entry_payload(expense)

    def test_submit_callback_creates_submits_and_links_journal_entry(self):
        class FakeExpense:
            name = "ECFM-2026-00001"
            company = "Mi Empresa"
            posting_date = "2026-12-02"
            dgii_encf = "E430000000001"
            payment_account = "Caja - ME"
            items = [
                SimpleNamespace(
                    expense_account="Transporte - ME",
                    cost_center="Administración - ME",
                    amount=10,
                )
            ]
            journal_entry = None

            def get(self, fieldname):
                return getattr(self, fieldname, None)

            def db_set(self, fieldname, value, update_modified=False):
                setattr(self, fieldname, value)

        class FakeJournalEntry:
            name = "ACC-JV-2026-00001"
            docstatus = 0
            flags = SimpleNamespace(ignore_permissions=False)
            inserted = False
            submitted = False

            def insert(self, ignore_permissions=False):
                self.inserted = True
                self.insert_ignored_permissions = ignore_permissions

            def submit(self):
                self.docstatus = 1
                self.submitted = True

        expense = FakeExpense()
        journal_entry = FakeJournalEntry()
        frappe_module = ModuleType("frappe")
        frappe_module.db = SimpleNamespace(
            sql=lambda *args: None,
            exists=lambda doctype, name: False,
        )
        frappe_module.get_doc = lambda payload: journal_entry
        frappe_module._ = lambda message: message
        frappe_module.ValidationError = RuntimeError

        with patch.dict("sys.modules", {"frappe": frappe_module}):
            result = post_minor_expense_journal_entry(expense)

        self.assertTrue(journal_entry.inserted)
        self.assertFalse(journal_entry.insert_ignored_permissions)
        self.assertFalse(journal_entry.flags.ignore_permissions)
        self.assertTrue(journal_entry.submitted)
        self.assertEqual(expense.journal_entry, journal_entry.name)
        self.assertEqual(result, journal_entry.name)

    def test_submit_permission_denial_does_not_submit_or_link_journal_entry(self):
        class FakeExpense:
            name = "ECFM-2026-00001"
            company = "Mi Empresa"
            posting_date = "2026-12-02"
            dgii_encf = "E430000000001"
            payment_account = "Caja - ME"
            items = [
                SimpleNamespace(
                    expense_account="Transporte - ME",
                    cost_center="Administración - ME",
                    amount=10,
                )
            ]
            journal_entry = None

            def get(self, fieldname):
                return getattr(self, fieldname, None)

            def db_set(self, fieldname, value, update_modified=False):
                setattr(self, fieldname, value)

        class FakeJournalEntry:
            name = "ACC-JV-2026-00001"
            docstatus = 0
            flags = SimpleNamespace(ignore_permissions=False)
            submitted = False

            def insert(self, ignore_permissions=False):
                if ignore_permissions:
                    raise AssertionError("Journal Entry insert permissions were bypassed")
                raise PermissionError("Not permitted to create Journal Entry")

            def submit(self):
                self.submitted = True

        expense = FakeExpense()
        journal_entry = FakeJournalEntry()
        frappe_module = ModuleType("frappe")
        frappe_module.db = SimpleNamespace(
            sql=lambda *args: None,
            exists=lambda doctype, name: False,
        )
        frappe_module.get_doc = lambda payload: journal_entry
        frappe_module._ = lambda message: message
        frappe_module.ValidationError = RuntimeError

        with patch.dict("sys.modules", {"frappe": frappe_module}):
            with self.assertRaisesRegex(PermissionError, "Not permitted"):
                post_minor_expense_journal_entry(expense)

        self.assertFalse(journal_entry.submitted)
        self.assertIsNone(expense.journal_entry)

    def test_cancel_permission_denial_is_not_bypassed(self):
        journal_entry = SimpleNamespace(
            docstatus=1,
            flags=SimpleNamespace(ignore_permissions=False),
        )

        def cancel():
            if journal_entry.flags.ignore_permissions:
                raise AssertionError("Journal Entry cancel permissions were bypassed")
            raise PermissionError("Not permitted to cancel Journal Entry")

        journal_entry.cancel = cancel
        frappe_module = ModuleType("frappe")
        frappe_module.db = SimpleNamespace(exists=lambda doctype, name: True)
        frappe_module.get_doc = lambda doctype, name: journal_entry
        expense = SimpleNamespace(get=lambda fieldname: "ACC-JV-2026-00001")

        with patch.dict("sys.modules", {"frappe": frappe_module}):
            with self.assertRaisesRegex(PermissionError, "Not permitted"):
                cancel_minor_expense_journal_entry(expense)

        self.assertFalse(journal_entry.flags.ignore_permissions)

    def test_cancel_callback_cancels_the_linked_journal_entry(self):
        journal_entry = SimpleNamespace(
            docstatus=1,
            flags=SimpleNamespace(ignore_permissions=False),
            cancelled=False,
        )
        journal_entry.cancel = lambda: setattr(journal_entry, "cancelled", True)
        frappe_module = ModuleType("frappe")
        frappe_module.db = SimpleNamespace(exists=lambda doctype, name: True)
        frappe_module.get_doc = lambda doctype, name: journal_entry
        expense = SimpleNamespace(get=lambda fieldname: "ACC-JV-2026-00001")

        with patch.dict("sys.modules", {"frappe": frappe_module}):
            cancel_minor_expense_journal_entry(expense)

        self.assertTrue(journal_entry.cancelled)
        self.assertFalse(journal_entry.flags.ignore_permissions)


if __name__ == "__main__":
    unittest.main()