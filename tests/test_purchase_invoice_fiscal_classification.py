import json
import unittest
from decimal import Decimal
from unittest.mock import patch

import frappe

from dgii_encf.dgii_fiscal_reports.purchase_invoice import (
    EXPENSE_TYPE_2,
    EXPENSE_TYPE_9,
    apply_purchase_invoice_606_amount_defaults,
    apply_purchase_invoice_606_defaults,
    get_purchase_invoice_606_amounts,
)


class PurchaseInvoiceFiscalClassificationTests(unittest.TestCase):
    def test_amount_defaults_support_frappe_document_attribute_assignment(self):
        class DocumentLike:
            def __init__(self, **values):
                self.__dict__.update(values)

            def get(self, fieldname, default=None):
                return getattr(self, fieldname, default)

        invoice = DocumentLike(
            docstatus=0,
            net_total="3166.70",
            items=[
                frappe._dict(item_code="STOCK-ITEM", is_stock_item=1, net_amount="3166.70"),
            ],
        )

        apply_purchase_invoice_606_amount_defaults(invoice)

        self.assertEqual(invoice.dgii_606_goods_amount, "3166.70")
        self.assertEqual(invoice.dgii_606_services_amount, "0.00")
        self.assertEqual(
            json.loads(invoice.dgii_606_amounts_auto),
            {"goods_amount": "3166.70", "services_amount": "0.00"},
        )

    def test_manual_amount_change_clears_auto_marker_on_frappe_document(self):
        class DocumentLike:
            def __init__(self, **values):
                self.__dict__.update(values)

            def get(self, fieldname, default=None):
                return getattr(self, fieldname, default)

        invoice = DocumentLike(
            docstatus=0,
            net_total="300.00",
            dgii_606_goods_amount="250.00",
            dgii_606_services_amount="50.00",
            dgii_606_amounts_auto=json.dumps({"goods_amount": "200.00", "services_amount": "100.00"}),
            items=[
                frappe._dict(item_code="STOCK-ITEM", is_stock_item=1, net_amount="200.00"),
                frappe._dict(item_code="SERVICE", is_stock_item=0, net_amount="100.00"),
            ],
        )

        apply_purchase_invoice_606_amount_defaults(invoice)

        self.assertEqual(invoice.dgii_606_goods_amount, "250.00")
        self.assertEqual(invoice.dgii_606_services_amount, "50.00")
        self.assertEqual(invoice.dgii_606_amounts_auto, "")

    def test_inventory_and_accessory_service_default_to_cost_of_sale(self):
        invoice = frappe._dict(
            items=[
                frappe._dict(item_code="STOCK-ITEM", is_stock_item=1),
                frappe._dict(item_code="INBOUND-TRANSPORT", is_stock_item=0),
            ]
        )

        apply_purchase_invoice_606_defaults(invoice)

        self.assertEqual(invoice.dgii_606_expense_type, EXPENSE_TYPE_9)
        self.assertEqual(invoice.dgii_606_expense_type_auto, EXPENSE_TYPE_9)

    def test_purchase_without_inventory_defaults_to_goods_and_services(self):
        invoice = frappe._dict(
            items=[frappe._dict(item_code="OFFICE-SERVICE", is_stock_item=0)]
        )

        apply_purchase_invoice_606_defaults(invoice)

        self.assertEqual(invoice.dgii_606_expense_type, EXPENSE_TYPE_2)

    def test_inventory_classification_uses_item_master_when_row_lacks_flag(self):
        invoice = frappe._dict(items=[frappe._dict(item_code="STOCK-ITEM")])

        with patch(
            "dgii_encf.dgii_fiscal_reports.purchase_invoice._get_item_is_stock_item",
            return_value=1,
        ) as get_value:
            apply_purchase_invoice_606_defaults(invoice)

        get_value.assert_called_once_with("STOCK-ITEM")
        self.assertEqual(invoice.dgii_606_expense_type, EXPENSE_TYPE_9)

    def test_automatic_classification_tracks_item_changes_without_overwriting_manual_choice(self):
        invoice = frappe._dict(
            dgii_606_expense_type=EXPENSE_TYPE_2,
            dgii_606_expense_type_auto=EXPENSE_TYPE_2,
            items=[frappe._dict(item_code="STOCK-ITEM", is_stock_item=1)],
        )

        apply_purchase_invoice_606_defaults(invoice)

        self.assertEqual(invoice.dgii_606_expense_type, EXPENSE_TYPE_9)
        self.assertEqual(invoice.dgii_606_expense_type_auto, EXPENSE_TYPE_9)

        invoice.dgii_606_expense_type = "4 - Gastos de activos fijos"
        invoice.items = [frappe._dict(item_code="SERVICE", is_stock_item=0)]
        apply_purchase_invoice_606_defaults(invoice)

        self.assertEqual(invoice.dgii_606_expense_type, "4 - Gastos de activos fijos")
        self.assertEqual(invoice.dgii_606_expense_type_auto, "")

    def test_empty_invoice_does_not_lock_in_the_non_inventory_default(self):
        invoice = frappe._dict(items=[])

        apply_purchase_invoice_606_defaults(invoice)

        self.assertFalse(invoice.get("dgii_606_expense_type"))

    def test_mixed_inventory_and_accessory_services_get_reconciled_606_split(self):
        invoice = frappe._dict(
            docstatus=0,
            net_total="299.99",
            items=[
                frappe._dict(item_code="STOCK-ITEM", is_stock_item=1, net_amount="200.00"),
                frappe._dict(item_code="INBOUND-TRANSPORT", is_stock_item=0, net_amount="100.00"),
            ],
        )

        apply_purchase_invoice_606_defaults(invoice)
        apply_purchase_invoice_606_amount_defaults(invoice)

        self.assertEqual(invoice.dgii_606_expense_type, EXPENSE_TYPE_9)
        self.assertEqual(invoice.dgii_606_goods_amount, "199.99")
        self.assertEqual(invoice.dgii_606_services_amount, "100.00")
        self.assertEqual(
            frappe._dict(get_purchase_invoice_606_amounts(invoice)),
            {"goods_amount": Decimal("199.99"), "services_amount": Decimal("100.00")},
        )

    def test_amount_defaults_track_line_changes_and_reconcile_global_discount(self):
        invoice = frappe._dict(
            docstatus=0,
            net_total="270.00",
            items=[
                frappe._dict(item_code="STOCK-ITEM", is_stock_item=1, net_amount="180.00"),
                frappe._dict(item_code="SERVICE", is_stock_item=0, net_amount="120.00"),
            ],
        )

        apply_purchase_invoice_606_amount_defaults(invoice)

        self.assertEqual(invoice.dgii_606_goods_amount, "162.00")
        self.assertEqual(invoice.dgii_606_services_amount, "108.00")

        invoice.net_total = "225.00"
        invoice["items"][0].net_amount = "150.00"
        invoice["items"][1].net_amount = "100.00"
        apply_purchase_invoice_606_amount_defaults(invoice)

        self.assertEqual(invoice.dgii_606_goods_amount, "135.00")
        self.assertEqual(invoice.dgii_606_services_amount, "90.00")
        self.assertEqual(
            Decimal(invoice.dgii_606_goods_amount) + Decimal(invoice.dgii_606_services_amount),
            Decimal(invoice.net_total),
        )

    def test_manual_amount_correction_is_preserved_and_auto_marker_cleared(self):
        invoice = frappe._dict(
            docstatus=0,
            net_total="300.00",
            items=[
                frappe._dict(item_code="STOCK-ITEM", is_stock_item=1, net_amount="200.00"),
                frappe._dict(item_code="SERVICE", is_stock_item=0, net_amount="100.00"),
            ],
        )
        apply_purchase_invoice_606_amount_defaults(invoice)
        invoice.dgii_606_goods_amount = "250.00"
        invoice.dgii_606_services_amount = "50.00"
        invoice.net_total = "360.00"
        invoice["items"][0].net_amount = "240.00"
        invoice["items"][1].net_amount = "120.00"

        apply_purchase_invoice_606_amount_defaults(invoice)

        self.assertEqual(invoice.dgii_606_goods_amount, "250.00")
        self.assertEqual(invoice.dgii_606_services_amount, "50.00")
        self.assertEqual(invoice.dgii_606_amounts_auto, "")

    def test_service_only_invoice_defaults_all_net_amount_to_services(self):
        invoice = frappe._dict(
            docstatus=0,
            net_total="45.67",
            items=[frappe._dict(item_code="SERVICE", is_stock_item=0, net_amount="45.67")],
        )

        apply_purchase_invoice_606_amount_defaults(invoice)

        self.assertEqual(invoice.dgii_606_goods_amount, "0.00")
        self.assertEqual(invoice.dgii_606_services_amount, "45.67")