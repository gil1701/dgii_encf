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
            db=SimpleNamespace(exists=None),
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


if __name__ == "__main__":
    unittest.main()