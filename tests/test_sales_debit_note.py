import unittest
from unittest.mock import Mock, patch

import frappe

import dgii_encf.dgii_encf.doctype.ecf_document.debit_note as debit_note_module
from dgii_encf.dgii_encf.doctype.ecf_document.debit_note import make_debit_note_from_sales_invoice
from dgii_encf.dgii_encf.doctype.ecf_document.debit_note_utils import (
    prepare_debit_note_document,
    validate_debit_note_source,
)


class DebitNoteSourceTests(unittest.TestCase):
    def setUp(self):
        self.source = {
            "name": "SINV-0001",
            "docstatus": 1,
            "company": "Empresa",
            "is_return": 0,
            "is_debit_note": 0,
            "dgii_encf": "E310000000001",
        }
        self.original_ecf = {
            "name": "E310000000001",
            "sales_invoice": "SINV-0001",
            "company": "Empresa",
            "ecf_type": "31",
            "encf": "E310000000001",
        }

    def test_accepts_submitted_invoice_with_linked_ecf(self):
        validate_debit_note_source(self.source, self.original_ecf)

    def test_rejects_draft_invoice(self):
        self.source["docstatus"] = 0

        with self.assertRaisesRegex(ValueError, "debe estar enviada"):
            validate_debit_note_source(self.source, self.original_ecf)

    def test_rejects_credit_or_debit_note_as_source(self):
        self.source["is_return"] = 1

        with self.assertRaisesRegex(ValueError, "factura original"):
            validate_debit_note_source(self.source, self.original_ecf)

    def test_rejects_missing_or_mismatched_original_ecf(self):
        with self.assertRaisesRegex(ValueError, "e-CF emitido"):
            validate_debit_note_source(self.source, None)

        self.original_ecf["encf"] = "E310000000002"
        with self.assertRaisesRegex(ValueError, "no coincide"):
            validate_debit_note_source(self.source, self.original_ecf)

    def test_rejects_ecf_from_another_company_or_invoice(self):
        self.original_ecf["company"] = "Otra empresa"
        with self.assertRaisesRegex(ValueError, "misma factura y empresa"):
            validate_debit_note_source(self.source, self.original_ecf)


class DebitNoteDraftTests(unittest.TestCase):
    def test_prepares_empty_debit_note_without_copying_source_lines_or_payments(self):
        debit_note = {
            "name": "SINV-0001",
            "docstatus": 1,
            "amended_from": "SINV-0001",
            "is_return": 1,
            "is_debit_note": 0,
            "return_against": None,
            "dgii_ecf_type": "31",
            "dgii_encf": "E310000000001",
            "update_stock": 1,
            "update_billed_amount_in_sales_order": 1,
            "update_billed_amount_in_delivery_note": 1,
            "paid_amount": 5900,
            "base_paid_amount": 5900,
            "total_advance": 100,
            "grand_total": 5900,
            "base_grand_total": 5900,
            "total_taxes_and_charges": 900,
            "taxes_and_charges": "Sales Taxes",
            "discount_amount": 25,
            "items": [
                {
                    "item_code": "ITEM-1",
                    "qty": 2,
                    "rate": 100,
                    "sales_order": "SO-0001",
                    "so_detail": "SO-ITEM-1",
                    "delivery_note": "DN-0001",
                    "dn_detail": "DN-ITEM-1",
                    "sales_invoice_item": "SINV-ITEM-1",
                    "serial_no": "SERIAL-1",
                }
            ],
            "taxes": [{"charge_type": "On Net Total", "account_head": "ITBIS - Empresa", "rate": 18}],
            "payments": [{"mode_of_payment": "Cash", "amount": 5900}],
            "advances": [{"reference_name": "PAY-0001", "allocated_amount": 100}],
        }

        prepare_debit_note_document(debit_note, "SINV-0001", "ECF-DOC-0001")

        self.assertEqual(debit_note["name"], None)
        self.assertEqual(debit_note["docstatus"], 0)
        self.assertEqual(debit_note["amended_from"], None)
        self.assertEqual(debit_note["is_return"], 0)
        self.assertEqual(debit_note["is_debit_note"], 1)
        self.assertEqual(debit_note["return_against"], "SINV-0001")
        self.assertEqual(debit_note["dgii_ecf_type"], "33")
        self.assertEqual(debit_note["dgii_encf"], None)
        self.assertEqual(debit_note["dgii_modified_ecf_document"], "ECF-DOC-0001")
        self.assertEqual(debit_note["dgii_modification_code"], "3 - Corrige los montos del NCF modificado")
        self.assertIsNone(debit_note["dgii_modification_reason"])
        self.assertEqual(debit_note["update_stock"], 0)
        self.assertEqual(debit_note["update_billed_amount_in_sales_order"], 0)
        self.assertEqual(debit_note["update_billed_amount_in_delivery_note"], 0)
        self.assertEqual(debit_note["paid_amount"], 0)
        self.assertEqual(debit_note["base_paid_amount"], 0)
        self.assertEqual(debit_note["total_advance"], 0)
        self.assertEqual(debit_note["items"], [])
        self.assertEqual(debit_note["taxes"], [])
        self.assertEqual(debit_note["grand_total"], 0)
        self.assertEqual(debit_note["base_grand_total"], 0)
        self.assertEqual(debit_note["total_taxes_and_charges"], 0)
        self.assertIsNone(debit_note["taxes_and_charges"])
        self.assertEqual(debit_note["discount_amount"], 0)
        self.assertEqual(debit_note["payments"], [])
        self.assertEqual(debit_note["advances"], [])


class DebitNoteEndpointTests(unittest.TestCase):
    def test_api_returns_blank_note_linked_to_source_and_original_ecf(self):
        source = Mock()
        source.name = "SINV-0001"
        source.company = "Empresa"
        source.get.side_effect = {
            "name": "SINV-0001",
            "company": "Empresa",
            "docstatus": 1,
            "is_return": 0,
            "is_debit_note": 0,
            "dgii_encf": "E310000000001",
        }.get
        original_ecf = frappe._dict(
            name="ECF-DOC-0001",
            sales_invoice="SINV-0001",
            company="Empresa",
            encf="E310000000001",
        )
        mapped_doc = {
            "items": [{"item_code": "ITEM-1", "qty": 2, "rate": 100}],
            "taxes": [{"account_head": "ITBIS - Empresa", "tax_amount": 18}],
            "grand_total": 218,
        }

        fake_frappe = Mock()
        fake_frappe.has_permission.return_value = True
        fake_frappe.get_doc.side_effect = [source, Mock()]
        fake_frappe.db.get_value.return_value = original_ecf
        fake_frappe.copy_doc.return_value = mapped_doc

        with patch.object(debit_note_module, "frappe", fake_frappe):
            result = make_debit_note_from_sales_invoice("SINV-0001")

        fake_frappe.copy_doc.assert_called_once_with(source, ignore_no_copy=True)
        self.assertIs(result, mapped_doc)
        self.assertEqual(result["items"], [])
        self.assertEqual(result["taxes"], [])
        self.assertEqual(result["grand_total"], 0)
        self.assertEqual(result["return_against"], "SINV-0001")
        self.assertEqual(result["dgii_modified_ecf_document"], "ECF-DOC-0001")


if __name__ == "__main__":
    unittest.main()