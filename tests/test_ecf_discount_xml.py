import unittest

from lxml import etree

from dgii_encf.dgii_encf.doctype.ecf_document.xml_generation import build_ecf_xml


def credit_note_data(item):
    return {
        "ecf_type": "34",
        "encf": "E340000000001",
        "sequence_expiry_date": "2027-12-31",
        "posting_date": "2026-11-25",
        "due_date": "2026-12-25",
        "company": {
            "tax_id": "101010101",
            "company_name": "Empresa de Prueba",
            "address": "Avenida de Prueba 123",
        },
        "buyer": {"tax_id": "131313131", "name": "Cliente de Prueba"},
        "currency": "DOP",
        "grand_total": "218.30",
        "total_taxes_and_charges": "33.30",
        "taxes": [
            {
                "account_head": "ITBIS - Prueba",
                "description": "ITBIS",
                "tax_amount": "33.30",
                "included_in_print_rate": 0,
            }
        ],
        "outstanding_amount": "218.30",
        "items": [item],
        "reference": {
            "encf": "E310000000009",
            "date": "2026-10-25",
            "modification_code": "3",
            "reason": "Devolución parcial",
            "total": "500.00",
        },
    }


class ECFDiscountXMLTests(unittest.TestCase):
    def test_credit_note_xml_keeps_positive_fiscal_amounts_from_negative_erpnext_values(self):
        invoice = credit_note_data(
            {
                "item_name": "Artículo devuelto",
                "qty": "-1",
                "rate": "100.00",
                "amount": "-100.00",
                "net_amount": "-100.00",
                "discount_amount": "0.00",
                "distributed_discount_amount": "0.00",
                "dgii_tax_indicator": "1",
                "is_stock_item": 1,
            }
        )
        invoice.update(
            {
                "grand_total": "-118.00",
                "total_taxes_and_charges": "-18.00",
                "taxes": [
                    {
                        "account_head": "ITBIS - Prueba",
                        "description": "ITBIS",
                        "tax_amount": "-18.00",
                        "included_in_print_rate": 0,
                    }
                ],
                "outstanding_amount": "-118.00",
            }
        )

        root = etree.fromstring(build_ecf_xml(invoice, {"income_type": "01"}))

        self.assertEqual(root.findtext("./Encabezado/Totales/MontoTotal"), "118.00")
        self.assertEqual(root.findtext("./Encabezado/Totales/TotalITBIS"), "18.00")
        self.assertEqual(root.findtext("./DetallesItems/Item/CantidadItem"), "1.00")
        self.assertEqual(root.findtext("./DetallesItems/Item/MontoItem"), "100.00")

    def test_credit_note_distributes_unit_and_invoice_discounts_in_item_table(self):
        invoice = credit_note_data(
            {
                "item_name": "Artículo de prueba",
                "qty": "-2",
                "rate": "-95.00",
                "amount": "-190.00",
                "net_amount": "-185.00",
                "discount_amount": "-5.00",
                "distributed_discount_amount": "-5.00",
                "dgii_tax_indicator": "1",
                "is_stock_item": 1,
            }
        )

        root = etree.fromstring(build_ecf_xml(invoice, {"income_type": "01"}))
        item = root.find("./DetallesItems/Item")

        self.assertEqual(item.findtext("PrecioUnitarioItem"), "100.0000")
        self.assertEqual(item.findtext("DescuentoMonto"), "15.00")
        self.assertEqual(item.findtext("MontoItem"), "185.00")
        self.assertEqual(
            [
                (discount.findtext("TipoSubDescuento"), discount.findtext("MontoSubDescuento"))
                for discount in item.findall("./TablaSubDescuento/SubDescuento")
            ],
            [("$", "10.00"), ("$", "5.00")],
        )

    def test_credit_note_without_discount_omits_discount_fields(self):
        invoice = credit_note_data(
            {
                "item_name": "Artículo de prueba",
                "qty": "2",
                "rate": "100.00",
                "amount": "200.00",
                "net_amount": "200.00",
                "discount_amount": "0.00",
                "distributed_discount_amount": "0.00",
                "dgii_tax_indicator": "1",
                "is_stock_item": 1,
            }
        )
        invoice.update(
            {
                "grand_total": "236.00",
                "total_taxes_and_charges": "36.00",
                "taxes": [
                    {
                        "account_head": "ITBIS - Prueba",
                        "description": "ITBIS",
                        "tax_amount": "36.00",
                        "included_in_print_rate": 0,
                    }
                ],
                "outstanding_amount": "236.00",
            }
        )

        root = etree.fromstring(build_ecf_xml(invoice, {"income_type": "01"}))
        item = root.find("./DetallesItems/Item")

        self.assertIsNone(item.find("DescuentoMonto"))
        self.assertIsNone(item.find("TablaSubDescuento"))


if __name__ == "__main__":
    unittest.main()