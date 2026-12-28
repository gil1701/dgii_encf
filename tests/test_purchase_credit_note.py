import unittest

from dgii_encf.dgii_encf.doctype.ecf_document.submission_policy import (
    is_purchase_invoice_auto_submission_ready,
)
from dgii_encf.dgii_encf.doctype.ecf_document.validation import (
    validate_purchase_invoice_generated_ecf_type,
)
from dgii_encf.dgii_encf.doctype.ecf_document.purchase_credit_note_utils import (
    prepare_purchase_credit_note_document,
    validate_purchase_credit_note_modification,
    validate_purchase_credit_note_source,
    validate_received_purchase_credit_note,
    validate_received_purchase_credit_note_totals,
)
from dgii_encf.dgii_encf.doctype.ecf_sequence.tax_integration import purchase_ecf_gross_totals


class PurchaseCreditNoteTypeTests(unittest.TestCase):

    def test_purchase_credit_note_is_eligible_for_the_native_submission_queue(self):
        self.assertTrue(
            is_purchase_invoice_auto_submission_ready("34", "No enviado", "private/signed.xml")
        )
        self.assertFalse(
            is_purchase_invoice_auto_submission_ready("34", "Aceptado", "private/signed.xml")
        )

    def test_purchase_return_can_generate_type_34_but_normal_purchase_cannot(self):
        self.assertEqual(
            validate_purchase_invoice_generated_ecf_type("34", True, is_return=True), "34"
        )
        with self.assertRaisesRegex(ValueError, "solo se puede generar desde una devolución"):
            validate_purchase_invoice_generated_ecf_type("34", False, is_return=False)
        for ecf_type in ("41", "47"):
            with self.subTest(ecf_type=ecf_type):
                with self.assertRaisesRegex(ValueError, "solo permite generar el e-CF 34"):
                    validate_purchase_invoice_generated_ecf_type(ecf_type, False, is_return=True)

    def test_own_type_34_requires_accepted_own_type_41_and_native_return_reference(self):
        original = {
            "name": "PINV-ORIGINAL",
            "docstatus": 1,
            "company": "Company A",
            "supplier": "Supplier A",
            "is_return": 0,
            "is_debit_note": 0,
            "dgii_generate_ecf_type": "41",
            "dgii_generated_encf": "E4100000000001",
        }
        original_ecf = {
            "purchase_invoice": "PINV-ORIGINAL",
            "company": "Company A",
            "ecf_type": "41",
            "encf": "E4100000000001",
            "dgii_status": "Aceptado",
        }
        credit_note = {
            "is_return": 1,
            "is_debit_note": 1,
            "return_against": "PINV-ORIGINAL",
            "company": "Company A",
            "supplier": "Supplier A",
        }

        validate_purchase_credit_note_source(credit_note, original, original_ecf)
        with self.assertRaisesRegex(ValueError, "debe estar aceptado"):
            validate_purchase_credit_note_source(
                credit_note, original, {**original_ecf, "dgii_status": "En proceso"}
            )
        with self.assertRaisesRegex(ValueError, "misma factura"):
            validate_purchase_credit_note_source(
                {**credit_note, "return_against": "PINV-OTHER"}, original, original_ecf
            )

    def test_prepared_own_note_uses_type_34_and_explicit_modification_reason(self):
        credit_note = {"is_return": 1, "is_debit_note": 1, "items": [{"item_code": "ITEM-1"}]}
        prepare_purchase_credit_note_document(
            credit_note,
            "PINV-ORIGINAL",
            "3 - Corrige los montos del NCF modificado",
            "Devolución parcial de artículos",
        )

        self.assertEqual(credit_note["dgii_generate_ecf_type"], "34")
        self.assertEqual(credit_note["dgii_generated_modification_code"].split(" - ", 1)[0], "3")
        self.assertEqual(credit_note["dgii_generated_modification_reason"], "Devolución parcial de artículos")
        self.assertIsNone(credit_note["dgii_ecf_type"])
        self.assertEqual(credit_note["is_debit_note"], 1)
        with self.assertRaisesRegex(ValueError, "es obligatoria"):
            validate_purchase_credit_note_modification("1 - Anula el NCF modificado (anulación total)", " ")

    def test_received_supplier_note_must_reference_the_linked_original_purchase_ecf(self):
        received = {
            "name": "ECF-RECEIVED-34",
            "document_kind": "e-CF recibido",
            "acknowledgement_status": "Recibido",
            "company": "Company A",
            "supplier": "",
            "rnc_emisor": "101010101",
            "ecf_type": "34",
            "dgii_ecf_status": "Aceptado",
            "dgii_ecf_status_checked_at": "2026-12-27 12:00:00",
        }
        metadata = {
            "modified_encf": "E310000000099",
            "modified_ecf_type": "31",
            "modification_code": "3",
            "modification_reason": "Devolucion parcial",
        }
        original_invoice = {
            "name": "PINV-ORIGINAL",
            "docstatus": 1,
            "company": "Company A",
            "supplier": "Supplier A",
            "is_return": 0,
            "is_debit_note": 0,
            "dgii_encf": "E310000000099",
            "dgii_ecf_type": "31",
            "dgii_received_document": "ECF-RECEIVED-31",
        }
        original_received = {
            "name": "ECF-RECEIVED-31",
            "document_kind": "e-CF recibido",
            "acknowledgement_status": "Recibido",
            "company": "Company A",
            "supplier": "",
            "rnc_emisor": "101010101",
            "encf": "E310000000099",
            "ecf_type": "31",
            "dgii_ecf_status": "Aceptado",
            "dgii_ecf_status_checked_at": "2026-12-27 12:00:00",
        }

        validate_received_purchase_credit_note(
            received, metadata, original_invoice, original_received
        )
        with self.assertRaisesRegex(ValueError, "no coincide"):
            validate_received_purchase_credit_note(
                received, {**metadata, "modified_encf": "E3100000000001"},
                original_invoice, original_received,
            )
        with self.assertRaisesRegex(ValueError, "aceptación"):
            validate_received_purchase_credit_note(
                {**received, "dgii_ecf_status": "En proceso"},
                metadata, original_invoice, original_received,
            )

    def test_supplier_return_must_reconcile_total_and_itbis_with_received_note(self):
        validate_received_purchase_credit_note_totals("-118.00", "-18.00", "118.00", "18.00")
        with self.assertRaisesRegex(ValueError, "total de la devolución"):
            validate_received_purchase_credit_note_totals("-100", "18", "118", "18")
        with self.assertRaisesRegex(ValueError, "ITBIS de la devolución"):
            validate_received_purchase_credit_note_totals("-118", "16", "118", "18")

    def test_purchase_return_restores_deducted_withholding_to_positive_ecf_total(self):
        tax_rows = [
            {
                "account_head": "ITBIS retenido",
                "description": "Retención ITBIS",
                "category": "Total",
                "add_deduct_tax": "Deduct",
                "is_tax_withholding_account": 1,
                "dgii_withholding_type": "ITBIS",
                "tax_amount_after_discount_amount": "-18.00",
                "base_tax_amount_after_discount_amount": "-18.00",
            }
        ]

        totals = purchase_ecf_gross_totals(
            "-100.00", "-100.00", tax_rows, conversion_rate=1, is_return=True
        )

        self.assertEqual(totals["grand_total"], 118)
        self.assertEqual(totals["base_grand_total"], 118)


if __name__ == "__main__":
    unittest.main()