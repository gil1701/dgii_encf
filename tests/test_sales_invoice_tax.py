import unittest

from dgii_encf.dgii_encf.doctype.ecf_sequence.sales_invoice_tax import (
    exempt_sales_invoice_for_ecf_44,
)


class SalesInvoiceTaxTests(unittest.TestCase):
    def test_type_44_removes_itbis_rows_and_item_rates(self):
        invoice = {
            "dgii_ecf_type": "44",
            "taxes": [
                {"account_head": "ITBIS - IE", "description": "ITBIS", "rate": 18},
                {"account_head": "Flete - IE", "description": "Transporte", "rate": 5},
            ],
            "items": [
                {
                    "item_tax_template": "Dominican Republic Tax - IE",
                    "item_tax_rate": '{"ITBIS - IE": 18.0, "ISC - IE": 10.0}',
                }
            ],
        }

        changed = exempt_sales_invoice_for_ecf_44(invoice)

        self.assertTrue(changed)
        self.assertEqual(
            invoice["taxes"],
            [{"account_head": "Flete - IE", "description": "Transporte", "rate": 5}],
        )
        self.assertEqual(invoice["items"][0]["item_tax_template"], "")
        self.assertEqual(invoice["items"][0]["item_tax_rate"], '{"ISC - IE": 10.0}')

    def test_type_44_removes_itbis_by_description_when_account_name_is_generic(self):
        invoice = {
            "dgii_ecf_type": "44",
            "taxes": [{"account_head": "Impuestos - IE", "description": "ITBIS 18%"}],
            "items": [],
        }

        exempt_sales_invoice_for_ecf_44(invoice)

        self.assertEqual(invoice["taxes"], [])

    def test_other_ecf_types_are_not_changed(self):
        invoice = {
            "dgii_ecf_type": "31",
            "taxes": [{"account_head": "ITBIS - IE", "description": "ITBIS", "rate": 18}],
            "items": [{"item_tax_template": "Dominican Republic Tax - IE", "item_tax_rate": "{}"}],
        }

        changed = exempt_sales_invoice_for_ecf_44(invoice)

        self.assertFalse(changed)
        self.assertEqual(len(invoice["taxes"]), 1)
        self.assertEqual(invoice["items"][0]["item_tax_template"], "Dominican Republic Tax - IE")

    def test_type_44_exemption_is_idempotent(self):
        invoice = {
            "dgii_ecf_type": "44",
            "taxes": [],
            "items": [{"item_tax_template": "", "item_tax_rate": "{}"}],
        }

        self.assertFalse(exempt_sales_invoice_for_ecf_44(invoice))
        self.assertFalse(exempt_sales_invoice_for_ecf_44(invoice))

    def test_type_44_clears_an_unreadable_item_tax_map(self):
        invoice = {
            "dgii_ecf_type": "44",
            "taxes": [],
            "items": [{"item_tax_template": "", "item_tax_rate": "invalid"}],
        }

        self.assertTrue(exempt_sales_invoice_for_ecf_44(invoice))
        self.assertEqual(invoice["items"][0]["item_tax_rate"], "{}")


if __name__ == "__main__":
    unittest.main()