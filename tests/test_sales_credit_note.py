import unittest
from unittest.mock import Mock, patch

import frappe

import dgii_encf.dgii_encf.doctype.ecf_document.credit_note as credit_note_module
from dgii_encf.dgii_encf.doctype.ecf_document.credit_note import make_credit_note_from_sales_invoice
from dgii_encf.dgii_encf.doctype.ecf_document.credit_note_utils import (
    normalize_credit_note_item_quantities,
    prepare_credit_note_document,
    validate_credit_note_source,
)


class CreditNoteSourceTests(unittest.TestCase):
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
            "name": "ECF-DOC-0001",
            "sales_invoice": "SINV-0001",
            "company": "Empresa",
            "encf": "E310000000001",
        }

    def test_accepts_submitted_invoice_with_matching_ecf(self):
        validate_credit_note_source(self.source, self.original_ecf)

    def test_rejects_source_without_matching_ecf(self):
        with self.assertRaisesRegex(ValueError, "e-CF emitido"):
            validate_credit_note_source(self.source, None)

        self.original_ecf["sales_invoice"] = "SINV-OTHER"
        with self.assertRaisesRegex(ValueError, "misma factura y empresa"):
            validate_credit_note_source(self.source, self.original_ecf)

    def test_rejects_a_source_that_is_not_a_submitted_regular_invoice(self):
        self.source["docstatus"] = 0
        with self.assertRaisesRegex(ValueError, "debe estar enviada"):
            validate_credit_note_source(self.source, self.original_ecf)

        self.source["docstatus"] = 1
        self.source["is_return"] = 1
        with self.assertRaisesRegex(ValueError, "factura original"):
            validate_credit_note_source(self.source, self.original_ecf)


class CreditNoteDraftTests(unittest.TestCase):
    def test_prepares_empty_credit_note_without_copying_source_lines(self):
        credit_note = {
            "name": "SINV-0001",
            "docstatus": 1,
            "is_return": 0,
            "is_debit_note": 0,
            "return_against": None,
            "dgii_ecf_type": "31",
            "dgii_encf": "E310000000001",
            "dgii_607_ncf": "B0100000001",
            "items": [{"item_code": "ITEM-1", "qty": 2, "rate": 500}],
            "taxes": [{"account_head": "ITBIS - Empresa", "tax_amount": -180}],
            "grand_total": -1180,
            "base_grand_total": -1180,
            "taxes_and_charges": "Sales Taxes",
            "payments": [{"mode_of_payment": "Cash", "amount": 1180}],
        }

        prepare_credit_note_document(credit_note, "SINV-0001", "ECF-DOC-0001")

        self.assertEqual(credit_note["name"], None)
        self.assertEqual(credit_note["docstatus"], 0)
        self.assertEqual(credit_note["is_return"], 1)
        self.assertEqual(credit_note["is_debit_note"], 0)
        self.assertEqual(credit_note["return_against"], "SINV-0001")
        self.assertEqual(credit_note["dgii_ecf_type"], "34")
        self.assertIsNone(credit_note["dgii_encf"])
        self.assertIsNone(credit_note["dgii_607_ncf"])
        self.assertEqual(credit_note["dgii_modified_ecf_document"], "ECF-DOC-0001")
        self.assertEqual(credit_note["dgii_modification_code"], "3 - Corrige los montos del NCF modificado")
        self.assertEqual(credit_note["items"], [])
        self.assertEqual(credit_note["taxes"], [])
        self.assertEqual(credit_note["grand_total"], 0)
        self.assertEqual(credit_note["base_grand_total"], 0)
        self.assertIsNone(credit_note["taxes_and_charges"])
        self.assertEqual(credit_note["payments"], [])

    def test_normalizes_positive_quantities_only_on_credit_returns(self):
        credit_note = {"is_return": 1, "is_debit_note": 0, "items": [{"qty": 1}, {"qty": -2}]}
        normalize_credit_note_item_quantities(credit_note)
        self.assertEqual([row["qty"] for row in credit_note["items"]], [-1, -2])

        debit_note = {"is_return": 0, "is_debit_note": 1, "items": [{"qty": 2}]}
        normalize_credit_note_item_quantities(debit_note)
        self.assertEqual(debit_note["items"][0]["qty"], 2)

    def test_prepares_credit_note_without_item_rows_for_manual_entry(self):
        credit_note = {"items": [], "taxes": []}
        prepare_credit_note_document(credit_note, "SINV-0001", "ECF-DOC-0001")
        self.assertEqual(credit_note["items"], [])
        self.assertEqual(credit_note["taxes"], [])


class CreditNoteEndpointTests(unittest.TestCase):
    def test_api_uses_erpnext_native_return_mapping(self):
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
            "items": [{"item_code": "ITEM-1", "qty": -1, "rate": 100}],
            "taxes": [{"account_head": "ITBIS - Empresa", "tax_amount": -18}],
        }

        fake_frappe = Mock()
        fake_frappe.has_permission.return_value = True
        fake_frappe.get_doc.side_effect = [source, Mock()]
        fake_frappe.db.get_value.return_value = original_ecf

        with (
            patch.object(credit_note_module, "frappe", fake_frappe),
            patch(
                "erpnext.accounts.doctype.sales_invoice.sales_invoice.make_sales_return",
                return_value=mapped_doc,
            ) as make_sales_return,
        ):
            result = make_credit_note_from_sales_invoice("SINV-0001")

        make_sales_return.assert_called_once_with("SINV-0001", None)
        self.assertIs(result, mapped_doc)
        self.assertEqual(result["items"], [])
        self.assertEqual(result["taxes"], [])
        self.assertEqual(result["dgii_ecf_type"], "34")


if __name__ == "__main__":
    unittest.main()