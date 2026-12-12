import unittest
from types import SimpleNamespace
from unittest.mock import patch

from dgii_encf.dgii_encf.doctype.ecf_document import source_deletion
from dgii_encf.dgii_encf.doctype.ecf_sequence import generation


class SourceDocument:
    def __init__(self, doctype, name, **values):
        self.doctype = doctype
        self.name = name
        self.values = values

    def get(self, fieldname):
        return self.values.get(fieldname)


class ElectronicInvoicingToggleIsolationTests(unittest.TestCase):
    def setUp(self):
        self.frappe_stub = SimpleNamespace(
            db=SimpleNamespace(exists=None, get_value=None, get_all=None),
            _=lambda message: message,
            ValidationError=ValueError,
            throw=lambda message, error: (_ for _ in ()).throw(error(message)),
        )

    def test_paused_sales_invoice_uses_standard_submit_without_creating_ecf(self):
        invoice = SimpleNamespace(company="Company A")
        with (
            patch.object(generation, "is_electronic_invoicing_enabled", return_value=False),
            patch.object(generation, "_generate_ecf_for_source") as generate,
            patch.object(generation, "validate_sales_invoice_ecf_type") as validate,
        ):
            generation.validate_sales_invoice_ecf(invoice)
            generation.generate_ecf_for_sales_invoice(invoice)

        validate.assert_not_called()
        generate.assert_not_called()

    def test_paused_purchase_invoice_and_minor_expense_do_not_reserve_sequences(self):
        with (
            patch.object(generation, "is_electronic_invoicing_enabled", return_value=False),
            patch.object(generation, "_generate_ecf_for_source") as generate,
        ):
            generation.generate_ecf_for_purchase_invoice(SimpleNamespace(company="Company A"))
            generation.generate_ecf_for_minor_expense(SimpleNamespace(company="Company A"))

        generate.assert_not_called()

    def test_paused_company_does_not_apply_ecf_44_tax_exemption(self):
        invoice = SimpleNamespace(company="Company A")
        with (
            patch.object(generation, "is_electronic_invoicing_enabled", return_value=False),
            patch.object(generation, "exempt_sales_invoice_for_ecf_44") as exempt,
        ):
            generation.apply_sales_invoice_ecf_44_exemption(invoice)

        exempt.assert_not_called()

    def test_standard_invoice_without_ecf_link_keeps_erpnext_delete_behavior(self):
        invoice = SourceDocument("Sales Invoice", "SINV-DRAFT-001")
        self.frappe_stub.db.exists = lambda *args, **kwargs: False
        with patch.object(source_deletion, "frappe", self.frappe_stub):
            self.assertIsNone(source_deletion.prevent_deleting_ecf_source(invoice))

    def test_invoice_with_existing_ecf_record_remains_protected(self):
        invoice = SourceDocument("Sales Invoice", "SINV-ECF-001")
        self.frappe_stub.db.exists = lambda *args, **kwargs: True
        self.frappe_stub.throw = lambda message, error: (_ for _ in ()).throw(ValueError("linked e-CF"))
        with (
            patch.object(source_deletion, "frappe", self.frappe_stub),
            patch.object(source_deletion, "_", lambda message: message),
        ):
            with self.assertRaisesRegex(ValueError, "linked e-CF"):
                source_deletion.prevent_deleting_ecf_source(invoice)

    def test_credit_note_draft_can_be_deleted_when_its_encf_is_the_original_reference(self):
        credit_note = SourceDocument(
            "Sales Invoice",
            "SINV-CREDIT-DRAFT-001",
            docstatus=0,
            company="Company A",
            is_return=1,
            is_debit_note=0,
            return_against="SINV-ORIGINAL-001",
            dgii_ecf_type="34",
            dgii_encf="E310000000001",
        )
        self._configure_original_ecf()

        with (
            patch.object(source_deletion, "frappe", self.frappe_stub),
            patch.object(source_deletion, "_", lambda message: message),
        ):
            self.assertIsNone(source_deletion.prevent_deleting_ecf_source(credit_note))

    def test_debit_note_draft_can_be_deleted_when_its_encf_is_the_original_reference(self):
        debit_note = SourceDocument(
            "Sales Invoice",
            "SINV-DEBIT-DRAFT-001",
            docstatus=0,
            company="Company A",
            is_return=0,
            is_debit_note=1,
            return_against="SINV-ORIGINAL-001",
            dgii_ecf_type="33",
            dgii_encf="E310000000001",
        )
        self._configure_original_ecf()

        with (
            patch.object(source_deletion, "frappe", self.frappe_stub),
            patch.object(source_deletion, "_", lambda message: message),
        ):
            self.assertIsNone(source_deletion.prevent_deleting_ecf_source(debit_note))

    def test_note_with_different_encf_remains_protected(self):
        credit_note = SourceDocument(
            "Sales Invoice",
            "SINV-CREDIT-DRAFT-002",
            docstatus=0,
            company="Company A",
            is_return=1,
            is_debit_note=0,
            return_against="SINV-ORIGINAL-001",
            dgii_ecf_type="34",
            dgii_encf="E340000000001",
        )
        self._configure_original_ecf()
        self._expect_deletion_blocked(credit_note)

    def test_note_with_different_company_remains_protected(self):
        credit_note = SourceDocument(
            "Sales Invoice",
            "SINV-CREDIT-DRAFT-003",
            docstatus=0,
            company="Company B",
            is_return=1,
            is_debit_note=0,
            return_against="SINV-ORIGINAL-001",
            dgii_ecf_type="34",
            dgii_encf="E310000000001",
        )
        self._configure_original_ecf()
        self._expect_deletion_blocked(credit_note)

    def test_note_without_unique_original_ecf_record_remains_protected(self):
        credit_note = SourceDocument(
            "Sales Invoice",
            "SINV-CREDIT-DRAFT-004",
            docstatus=0,
            company="Company A",
            is_return=1,
            is_debit_note=0,
            return_against="SINV-ORIGINAL-001",
            dgii_ecf_type="34",
            dgii_encf="E310000000001",
        )
        self._configure_original_ecf(ecf_records=[])
        self._expect_deletion_blocked(credit_note)

        self._configure_original_ecf(
            ecf_records=[
                {"name": "ECF-ORIGINAL-001", "company": "Company A", "encf": "E310000000001"},
                {"name": "ECF-ORIGINAL-002", "company": "Company A", "encf": "E310000000001"},
            ]
        )
        self._expect_deletion_blocked(credit_note)

    def test_note_linked_to_its_own_ecf_record_remains_protected(self):
        credit_note = SourceDocument(
            "Sales Invoice",
            "SINV-CREDIT-DRAFT-005",
            docstatus=0,
            company="Company A",
            is_return=1,
            is_debit_note=0,
            return_against="SINV-ORIGINAL-001",
            dgii_ecf_type="34",
            dgii_encf="E340000000001",
        )
        self._configure_original_ecf()
        self.frappe_stub.db.exists = lambda doctype, filters: filters.get("sales_invoice") == credit_note.name
        self._expect_deletion_blocked(credit_note)

    def test_only_draft_credit_or_debit_notes_can_use_the_original_reference_exception(self):
        invalid_notes = [
            SourceDocument(
                "Sales Invoice",
                "SINV-CREDIT-SUBMITTED-001",
                docstatus=1,
                company="Company A",
                is_return=1,
                is_debit_note=0,
                return_against="SINV-ORIGINAL-001",
                dgii_ecf_type="34",
                dgii_encf="E310000000001",
            ),
            SourceDocument(
                "Sales Invoice",
                "SINV-REGULAR-001",
                docstatus=0,
                company="Company A",
                is_return=0,
                is_debit_note=0,
                dgii_ecf_type="31",
                dgii_encf="E310000000001",
            ),
            SourceDocument(
                "Sales Invoice",
                "SINV-WRONG-TYPE-001",
                docstatus=0,
                company="Company A",
                is_return=1,
                is_debit_note=0,
                return_against="SINV-ORIGINAL-001",
                dgii_ecf_type="33",
                dgii_encf="E310000000001",
            ),
            SourceDocument(
                "Sales Invoice",
                "SINV-WRONG-ORIGINAL-001",
                docstatus=0,
                company="Company A",
                is_return=1,
                is_debit_note=0,
                return_against="SINV-OTHER-001",
                dgii_ecf_type="34",
                dgii_encf="E310000000001",
            ),
        ]

        for invoice in invalid_notes:
            with self.subTest(invoice=invoice.name):
                self._configure_original_ecf()
                self._expect_deletion_blocked(invoice)

    def test_generated_encf_reference_remains_protected_even_when_original_encf_matches(self):
        credit_note = SourceDocument(
            "Sales Invoice",
            "SINV-CREDIT-DRAFT-006",
            docstatus=0,
            company="Company A",
            is_return=1,
            is_debit_note=0,
            return_against="SINV-ORIGINAL-001",
            dgii_ecf_type="34",
            dgii_encf="E310000000001",
            dgii_generated_encf="E340000000001",
        )
        self._configure_original_ecf()
        self._expect_deletion_blocked(credit_note)

    def test_purchase_invoice_with_received_ecf_reference_remains_protected(self):
        invoice = SourceDocument(
            "Purchase Invoice", "PINV-ECF-001", dgii_received_document="RECEIVED-ECF-001"
        )
        self.frappe_stub.db.exists = lambda *args, **kwargs: False
        self.frappe_stub.throw = lambda message, error: (_ for _ in ()).throw(ValueError("linked received e-CF"))
        with (
            patch.object(source_deletion, "frappe", self.frappe_stub),
            patch.object(source_deletion, "_", lambda message: message),
        ):
            with self.assertRaisesRegex(ValueError, "linked received e-CF"):
                source_deletion.prevent_deleting_ecf_source(invoice)

    def _configure_original_ecf(self, ecf_records=None):
        self.frappe_stub.db.exists = lambda *args, **kwargs: False
        self.frappe_stub.db.get_value = lambda doctype, name, fields, as_dict=False: (
            {
                "company": "Company A",
                "dgii_encf": "E310000000001",
                "docstatus": 1,
            }
            if name == "SINV-ORIGINAL-001"
            else None
        )
        self.frappe_stub.db.get_all = lambda doctype, filters, fields, **kwargs: (
            (
                ecf_records
                if ecf_records is not None
                else [{"name": "ECF-ORIGINAL-001", "company": "Company A", "encf": "E310000000001"}]
            )
            if filters.get("sales_invoice") == "SINV-ORIGINAL-001"
            else []
        )

    def _expect_deletion_blocked(self, invoice):
        self.frappe_stub.throw = lambda message, error: (_ for _ in ()).throw(ValueError("linked e-CF"))
        with (
            patch.object(source_deletion, "frappe", self.frappe_stub),
            patch.object(source_deletion, "_", lambda message: message),
        ):
            with self.assertRaisesRegex(ValueError, "linked e-CF"):
                source_deletion.prevent_deleting_ecf_source(invoice)


if __name__ == "__main__":
    unittest.main()