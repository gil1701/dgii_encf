import importlib
import unittest
from unittest.mock import Mock, patch

import frappe
import dgii_encf.dgii_encf.doctype.ecf_document.validation as validation_module
import dgii_encf.dgii_encf.doctype.ecf_sequence.generation as generation_module
from dgii_encf.dgii_encf.doctype.ecf_sequence.generation import apply_sales_invoice_ecf_type_defaults
from dgii_encf.dgii_encf.doctype.ecf_document.validation import validate_sales_invoice_note_fields


class SalesInvoiceNoteFieldTests(unittest.TestCase):
    def test_native_return_without_original_fiscal_number_clears_ecf_type(self):
        values = {
            "docstatus": 0,
            "dgii_ecf_type": "34",
            "is_return": 1,
            "is_debit_note": 0,
            "return_against": "SINV-ORIGINAL",
        }
        invoice = Mock()
        invoice.get.side_effect = values.get
        invoice.set.side_effect = values.__setitem__

        def get_value(doctype, *args, **kwargs):
            if doctype == "Sales Invoice":
                return frappe._dict(
                    dgii_encf=None,
                    dgii_607_ncf=None,
                )
            return None

        with patch.object(generation_module.frappe.db, "get_value", side_effect=get_value):
            apply_sales_invoice_ecf_type_defaults(invoice)

        self.assertIsNone(values["dgii_ecf_type"])

    def test_return_without_ecf_type_skips_submit_generation(self):
        invoice = frappe._dict(
            company="Empresa",
            dgii_ecf_type=None,
            dgii_deferred_submission=0,
        )

        with patch.object(
            generation_module,
            "is_electronic_invoicing_enabled",
            return_value=True,
        ), patch.object(generation_module, "_generate_and_sign_sales_invoice_ecf") as generate:
            result = generation_module.generate_ecf_for_sales_invoice(invoice)

        self.assertIsNone(result)
        generate.assert_not_called()

    def test_submit_handles_a_generation_path_that_returns_no_ecf_document(self):
        invoice = frappe._dict(company="Empresa", dgii_ecf_type="31")

        with patch.object(
            generation_module,
            "is_electronic_invoicing_enabled",
            return_value=True,
        ), patch.object(generation_module, "validate_sales_invoice_ecf"), patch.object(
            generation_module,
            "_generate_and_sign_sales_invoice_ecf",
            return_value=None,
        ):
            result = generation_module.generate_ecf_for_sales_invoice(invoice)

        self.assertIsNone(result)

    def test_missing_original_ecf_raises_validation_error_not_type_error(self):
        original = frappe._dict(
            name="SINV-ORIGINAL",
            docstatus=1,
            company="Empresa",
            customer="Cliente",
            is_return=0,
            is_debit_note=0,
            dgii_encf=None,
            dgii_607_ncf=None,
        )
        invoice = frappe._dict(
            company="Empresa",
            customer="Cliente",
            dgii_modification_code="1 - Anula el NCF modificado (anulación total)",
            dgii_modification_reason="Anulación de prueba",
            return_against="SINV-ORIGINAL",
        )

        def get_value(doctype, *args, **kwargs):
            return original if doctype == "Sales Invoice" else None

        with patch.object(generation_module.frappe.db, "get_value", side_effect=get_value):
            with self.assertRaisesRegex(
                generation_module.frappe.ValidationError,
                "e-CF asociado o un NCF tradicional válido",
            ):
                generation_module._validate_sales_invoice_note(invoice, "34")

    def test_traditional_ncf_defaults_credit_note_to_type_34(self):
        values = {
            "docstatus": 0,
            "dgii_ecf_type": "",
            "is_return": 1,
            "is_debit_note": 0,
            "return_against": "SINV-ORIGINAL",
        }
        invoice = Mock()
        invoice.get.side_effect = values.get
        invoice.set.side_effect = values.__setitem__
        original = frappe._dict(dgii_encf=None, dgii_607_ncf=" b0100000001 ")

        def get_value(doctype, *args, **kwargs):
            return original if doctype == "Sales Invoice" else None

        with patch.object(generation_module.frappe.db, "get_value", side_effect=get_value):
            apply_sales_invoice_ecf_type_defaults(invoice)

        self.assertEqual(values["dgii_ecf_type"], "34")
        self.assertEqual(values["dgii_607_modified_ncf"], "B0100000001")
        self.assertIsNone(values["dgii_modified_ecf_document"])

    def test_invalid_traditional_ncf_is_rejected(self):
        invoice = Mock()
        values = {
            "docstatus": 0,
            "dgii_ecf_type": "34",
            "is_return": 1,
            "is_debit_note": 0,
            "return_against": "SINV-ORIGINAL",
        }
        invoice.get.side_effect = values.get
        invoice.set.side_effect = values.__setitem__
        original = frappe._dict(dgii_encf=None, dgii_607_ncf="not-an-ncf")

        def get_value(doctype, *args, **kwargs):
            return original if doctype == "Sales Invoice" else None

        with patch.object(generation_module.frappe.db, "get_value", side_effect=get_value):
            with self.assertRaisesRegex(
                generation_module.frappe.ValidationError,
                "serie A o B",
            ):
                apply_sales_invoice_ecf_type_defaults(invoice)

        with self.assertRaisesRegex(ValueError, "tipo DGII reconocido"):
            generation_module.validate_traditional_ncf("B9900000001")

    def test_credit_note_validates_original_ncf_and_populates_607_reference(self):
        original = frappe._dict(
            name="SINV-ORIGINAL",
            docstatus=1,
            company="Empresa",
            customer="Cliente",
            is_return=0,
            is_debit_note=0,
            dgii_encf=None,
            dgii_607_ncf="B0100000001",
            posting_date="2026-11-25",
            grand_total=236,
        )
        invoice = frappe._dict(
            company="Empresa",
            customer="Cliente",
            dgii_modification_code="3 - Corrige los montos del NCF modificado",
            dgii_modification_reason="Ajuste de prueba",
            dgii_607_modified_ncf=None,
            return_against="SINV-ORIGINAL",
        )

        def get_value(doctype, *args, **kwargs):
            return original if doctype == "Sales Invoice" else None

        with patch.object(generation_module.frappe.db, "get_value", side_effect=get_value):
            generation_module._validate_sales_invoice_note(invoice, "34")

        self.assertEqual(invoice.dgii_607_modified_ncf, "B0100000001")
        self.assertEqual(invoice.dgii_modification_reason, "Ajuste de prueba")
        self.assertIsNone(invoice.dgii_modified_ecf_document)

    def test_accepted_ecf_source_is_linked_and_unaccepted_source_is_rejected(self):
        original = frappe._dict(
            name="SINV-ORIGINAL",
            docstatus=1,
            company="Empresa",
            customer="Cliente",
            is_return=0,
            is_debit_note=0,
            dgii_encf="E3100000000001",
            dgii_607_ncf=None,
        )
        ecf = frappe._dict(
            name="E3100000000001",
            company="Empresa",
            sales_invoice="SINV-ORIGINAL",
            ecf_type="31",
            encf="E3100000000001",
            dgii_status="Aceptado",
        )
        invoice = frappe._dict(
            company="Empresa",
            customer="Cliente",
            dgii_modification_code="1 - Anula el NCF modificado (anulación total)",
            dgii_modification_reason="Anulación de prueba",
            dgii_modified_ecf_document=None,
            return_against="SINV-ORIGINAL",
        )

        def get_value(doctype, *args, **kwargs):
            return original if doctype == "Sales Invoice" else ecf

        with patch.object(generation_module.frappe.db, "get_value", side_effect=get_value):
            generation_module._validate_sales_invoice_note(invoice, "34")

        self.assertEqual(invoice.dgii_modified_ecf_document, ecf.name)
        self.assertEqual(
            invoice.dgii_modification_code,
            "1 - Anula el NCF modificado (anulación total)",
        )

        ecf.dgii_status = "Enviado"
        with patch.object(generation_module.frappe.db, "get_value", side_effect=get_value):
            with self.assertRaisesRegex(
                generation_module.frappe.ValidationError,
                "debe estar aceptado",
            ):
                generation_module._validate_sales_invoice_note(invoice, "34")

    def test_traditional_ncf_reference_carries_original_invoice_date_and_total(self):
        original = frappe._dict(
            name="SINV-ORIGINAL",
            docstatus=1,
            company="Empresa",
            customer="Cliente",
            is_return=0,
            is_debit_note=0,
            dgii_encf=None,
            dgii_607_ncf="B0200000001",
            posting_date="2026-11-25",
            grand_total=236,
        )
        note = frappe._dict(
            dgii_ecf_type="34",
            dgii_607_modified_ncf="B0200000001",
            return_against="SINV-ORIGINAL",
        )

        def get_value(doctype, *args, **kwargs):
            return original if doctype == "Sales Invoice" else None

        with patch.object(generation_module.frappe.db, "get_value", side_effect=get_value):
            reference = generation_module._sales_invoice_note_reference(note)

        self.assertEqual(reference["modified_ecf_encf"], "B0200000001")
        self.assertEqual(reference["modified_ecf_issue_date"], "2026-11-25")
        self.assertEqual(reference["modified_ecf_total"], 236)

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