import importlib
import unittest
from unittest.mock import Mock

import dgii_encf.dgii_encf.doctype.ecf_document.validation as validation_module
import dgii_encf.dgii_encf.doctype.ecf_sequence.generation as generation_module
from dgii_encf.dgii_encf.doctype.ecf_sequence.generation import apply_sales_invoice_ecf_type_defaults
from dgii_encf.dgii_encf.doctype.ecf_document.validation import validate_sales_invoice_note_fields


class SalesInvoiceNoteFieldTests(unittest.TestCase):
    def test_server_hook_sets_credit_note_type_34(self):
        invoice = Mock()
        invoice.get.side_effect = lambda fieldname: {
            "dgii_ecf_type": "31",
            "is_return": 1,
            "is_debit_note": 0,
        }.get(fieldname)

        apply_sales_invoice_ecf_type_defaults(invoice)

        invoice.set.assert_called_once_with("dgii_ecf_type", "34")

    def test_hook_import_survives_validation_module_without_default_helper(self):
        helper_name = "default_sales_invoice_ecf_type"
        original_helper = getattr(validation_module, helper_name, None)
        if original_helper is not None:
            delattr(validation_module, helper_name)

        try:
            reloaded_generation = importlib.reload(generation_module)
            self.assertTrue(callable(reloaded_generation.apply_sales_invoice_ecf_type_defaults))
        finally:
            if original_helper is not None:
                setattr(validation_module, helper_name, original_helper)
            importlib.reload(generation_module)

    def test_regular_invoice_and_debit_note_keep_their_ecf_type(self):
        cases = (("31", 0, 0), ("33", 0, 1))
        for invoice_type, is_return, is_debit_note in cases:
            invoice = Mock()
            values = {
                "dgii_ecf_type": invoice_type,
                "is_return": is_return,
                "is_debit_note": is_debit_note,
                "docstatus": 0,
            }
            invoice.get.side_effect = values.get

            apply_sales_invoice_ecf_type_defaults(invoice)

            invoice.set.assert_not_called()

    def test_accepts_credit_and_debit_note_codes_and_normalizes_the_reason(self):
        self.assertEqual(
            validate_sales_invoice_note_fields(
                "33", "3 - Corrige los montos del NCF modificado", "  Ajuste de débito  "
            ),
            ("3", "Ajuste de débito"),
        )
        self.assertEqual(
            validate_sales_invoice_note_fields("34", "1 - Anula el NCF modificado", "Anulación"),
            ("1", "Anulación"),
        )

    def test_requires_modification_code_and_reason_for_both_note_types(self):
        for ecf_type in ("33", "34"):
            with self.subTest(ecf_type=ecf_type):
                with self.assertRaisesRegex(ValueError, "código de modificación"):
                    validate_sales_invoice_note_fields(ecf_type, "", "Motivo")
                with self.assertRaisesRegex(ValueError, "razón de modificación"):
                    validate_sales_invoice_note_fields(ecf_type, "3", "  ")

    def test_debit_note_only_allows_code_three(self):
        for code in ("1", "2", "4"):
            with self.subTest(code=code):
                with self.assertRaisesRegex(ValueError, "e-CF 33 solo admite"):
                    validate_sales_invoice_note_fields("33", code, "Ajuste")

    def test_credit_note_only_allows_codes_one_through_three(self):
        with self.assertRaisesRegex(ValueError, "e-CF 34 requiere"):
            validate_sales_invoice_note_fields("34", "4", "Ajuste")

    def test_rejects_reasons_longer_than_ninety_characters(self):
        with self.assertRaisesRegex(ValueError, "90 caracteres"):
            validate_sales_invoice_note_fields("34", "3", "x" * 91)

    def test_regular_sales_invoices_are_not_changed(self):
        self.assertIsNone(validate_sales_invoice_note_fields("31", None, None))


if __name__ == "__main__":
    unittest.main()