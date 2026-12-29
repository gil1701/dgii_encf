import json
import unittest
from unittest.mock import Mock, patch

import frappe

from dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report.dgii_fiscal_report import (
    _report_data,
    _get_purchase_invoice_rows,
    _get_sales_invoice_rows,
    apply_report_source_overrides,
    persist_report_source_overrides,
)


class FiscalReportSourceOverrideTests(unittest.TestCase):
    def test_606_report_edit_is_saved_to_purchase_invoice_and_survives_reload(self):
        previous = frappe._dict(
            report_type="606",
            rows=[
                frappe._dict(
                    source_doctype="Purchase Invoice",
                    source_document="PI-TEST-1",
                    expense_type="2 - Trabajos, suministros y servicios",
                    goods_amount="30.00",
                    services_amount="20.00",
                    issue_date="2025-01-15",
                )
            ],
        )
        report = frappe._dict(
            name="DFR-TEST-606",
            company="TEST-COMPANY",
            report_type="606",
            rows=[
                frappe._dict(
                    source_doctype="Purchase Invoice",
                    source_document="PI-TEST-1",
                    expense_type="9 - Compras y gastos que formarán parte del costo de venta",
                    goods_amount="60.00",
                    services_amount="40.00",
                    issue_date="2025-01-15",
                )
            ],
        )
        source = frappe._dict(
            name="PI-TEST-1",
            company="TEST-COMPANY",
            docstatus=1,
            conversion_rate=2,
            dgii_606_report_overrides=json.dumps({"606": {"issue_date": "2025-01-15"}}),
        )
        source.check_permission = Mock()

        with (
            patch(
                "dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report.dgii_fiscal_report.frappe.get_doc",
                return_value=source,
            ),
            patch(
                "dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report.dgii_fiscal_report._set_source_report_values"
            ) as set_value,
        ):
            persist_report_source_overrides(report, previous)

        source.check_permission.assert_called_once_with("write")
        updates = set_value.call_args.args[2]
        saved = json.loads(updates["dgii_606_report_overrides"])
        self.assertEqual(saved["606"]["expense_type"], report.rows[0].expense_type)
        self.assertEqual(saved["606"]["goods_amount"], "60.00")
        self.assertEqual(saved["606"]["services_amount"], "40.00")
        self.assertEqual(saved["606"]["issue_date"], "2025-01-15")
        self.assertEqual(updates["dgii_606_expense_type"], report.rows[0].expense_type)
        self.assertEqual(updates["dgii_606_goods_amount"], "30.00")
        self.assertEqual(updates["dgii_606_services_amount"], "20.00")

        reloaded_row = frappe._dict(
            source_doctype="Purchase Invoice",
            expense_type="2 - Trabajos, suministros y servicios",
            goods_amount="30.00",
            services_amount="20.00",
        )
        source.dgii_606_report_overrides = updates["dgii_606_report_overrides"]
        apply_report_source_overrides(reloaded_row, source, "606")
        self.assertEqual(reloaded_row.expense_type, report.rows[0].expense_type)
        self.assertEqual(reloaded_row.goods_amount, "60.00")
        self.assertEqual(reloaded_row.services_amount, "40.00")

    def test_606_does_not_report_configured_invoice_withholding_before_payment(self):
        purchase = frappe._dict(
            name="PI-UNPAID-RETENTION",
            supplier="SUPPLIER-TEST",
            tax_id="123456789",
            bill_no="B0100000003",
            bill_date="2025-01-15",
            posting_date="2025-01-15",
            is_return=0,
            base_net_total="100.00",
            base_grand_total="118.00",
            outstanding_amount="118.00",
            rounded_total="118.00",
            conversion_rate=1,
            taxes=[],
            items=[frappe._dict(dgii_isr_withheld="15.00", dgii_itbis_withheld="18.00")],
            dgii_606_expense_type="2 - Trabajos, suministros y servicios",
            dgii_606_services_amount="100.00",
            dgii_606_goods_amount="0.00",
            dgii_606_isr_retention_type="2 - Honorarios por servicios",
            dgii_606_report_overrides=json.dumps(
                {
                    "606": {
                        "itbis_withheld": "18.00",
                        "isr_withheld": "15.00",
                        "isr_retention_type": "2 - Honorarios por servicios",
                        "payment_date": "2025-01-20",
                    }
                }
            ),
        )

        def fake_get_all(doctype, **kwargs):
            if doctype == "Purchase Invoice":
                if kwargs.get("filters", {}).get("bill_date") == ["is", "not set"]:
                    return []
                return [frappe._dict(name=purchase.name, bill_date=purchase.bill_date, posting_date=purchase.posting_date)]
            if doctype == "Payment Entry":
                return []
            if doctype == "ECF Document":
                return []
            raise AssertionError(f"Consulta inesperada: {doctype}")

        with (
            patch.object(frappe, "get_all", side_effect=fake_get_all),
            patch.object(frappe, "get_doc", return_value=purchase),
            patch(
                "dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report.dgii_fiscal_report.get_purchase_invoice_payment_entries_for_period",
                return_value={},
            ),
            patch(
                "dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report.dgii_fiscal_report.get_invoice_payment_entries",
                return_value={},
            ),
        ):
            rows, *_ = _get_purchase_invoice_rows(
                "TEST-COMPANY", "2025-01-01", "2025-01-31", "TesteCF"
            )

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["itbis_withheld"], "0.00")
        self.assertEqual(rows[0]["isr_withheld"], "0.00")
        self.assertFalse(rows[0]["payment_date"])
        self.assertFalse(rows[0]["isr_retention_type"])

    def test_606_includes_original_invoice_and_payment_period_retention_after_payment(self):
        purchase = frappe._dict(
            name="PI-PAID-IN-FEBRUARY",
            supplier="SUPPLIER-TEST",
            supplier_name="Proveedor de prueba",
            tax_id="123456789",
            bill_no="B0100000004",
            bill_date="2025-01-15",
            posting_date="2025-01-15",
            is_return=0,
            base_net_total="1000.00",
            base_grand_total="1180.00",
            grand_total="1180.00",
            outstanding_amount="0.00",
            rounded_total="1180.00",
            base_rounded_total="1180.00",
            rounding_adjustment="0.00",
            base_rounding_adjustment="0.00",
            conversion_rate=1,
            currency="DOP",
            taxes=[],
            items=[],
            dgii_606_expense_type="2 - Trabajos, suministros y servicios",
            dgii_606_services_amount="1000.00",
            dgii_606_goods_amount="0.00",
            dgii_606_report_overrides="",
        )

        def fake_get_all(doctype, **kwargs):
            if doctype == "Purchase Invoice":
                filters = kwargs.get("filters", {})
                if filters.get("name") == ["in", [purchase.name]]:
                    return [frappe._dict(name=purchase.name, bill_date=purchase.bill_date, posting_date=purchase.posting_date)]
                return []
            if doctype == "Payment Entry":
                return []
            if doctype == "ECF Document":
                return []
            raise AssertionError(f"Consulta inesperada: {doctype}")

        paid = {
            purchase.name: [
                {
                    "payment_method": "Efectivo",
                    "amount": "1180.00",
                    "posting_date": "2025-02-05",
                    "itbis_withheld_amount": "30.00",
                    "isr_withheld_amount": "75.00",
                }
            ]
        }
        with (
            patch.object(frappe, "get_all", side_effect=fake_get_all),
            patch.object(frappe, "get_doc", return_value=purchase),
            patch(
                "dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report.dgii_fiscal_report.get_purchase_invoice_payment_entries_for_period",
                return_value=paid,
            ),
            patch(
                "dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report.dgii_fiscal_report.get_invoice_payment_entries",
                return_value={purchase.name: [{"payment_method": "Efectivo", "amount": "1180.00", "posting_date": "2025-02-05"}]},
            ),
        ):
            rows, *_ = _get_purchase_invoice_rows(
                "TEST-COMPANY", "2025-02-01", "2025-02-28", "TesteCF"
            )

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["issue_date"], "2025-01-15")
        self.assertEqual(rows[0]["payment_date"], "2025-02-05")
        self.assertEqual(rows[0]["payment_amount"], "1180.00")
        self.assertEqual(rows[0]["itbis_withheld"], "30.00")
        self.assertEqual(rows[0]["isr_withheld"], "75.00")

    def test_607_report_edit_persists_income_type_and_payment_distribution(self):
        previous = frappe._dict(
            report_type="607",
            rows=[
                frappe._dict(
                    source_doctype="Sales Invoice",
                    source_document="SI-TEST-1",
                    income_type="1 - Ingresos por operaciones (no financieros)",
                    cash_amount="0.00",
                    credit_amount="118.00",
                )
            ],
        )
        report = frappe._dict(
            company="TEST-COMPANY",
            report_type="607",
            rows=[
                frappe._dict(
                    source_doctype="Sales Invoice",
                    source_document="SI-TEST-1",
                    income_type="2 - Ingresos financieros",
                    cash_amount="50.00",
                    credit_amount="68.00",
                )
            ],
        )
        source = frappe._dict(
            name="SI-TEST-1",
            company="TEST-COMPANY",
            docstatus=1,
            conversion_rate=2,
            dgii_607_report_overrides="{}",
        )
        source.check_permission = Mock()

        with (
            patch(
                "dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report.dgii_fiscal_report.frappe.get_doc",
                return_value=source,
            ),
            patch(
                "dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report.dgii_fiscal_report._set_source_report_values"
            ) as set_value,
        ):
            persist_report_source_overrides(report, previous)

        updates = set_value.call_args.args[2]
        saved = json.loads(updates["dgii_607_report_overrides"])
        self.assertEqual(saved["607"]["cash_amount"], "50.00")
        self.assertEqual(saved["607"]["credit_amount"], "68.00")
        self.assertEqual(set(updates), {"dgii_607_report_overrides"})

        reloaded_row = frappe._dict(source_doctype="Sales Invoice", cash_amount="0.00", credit_amount="118.00")
        source.dgii_607_report_overrides = updates["dgii_607_report_overrides"]
        apply_report_source_overrides(reloaded_row, source, "607")
        self.assertEqual(reloaded_row.cash_amount, "50.00")
        self.assertEqual(reloaded_row.credit_amount, "68.00")

    def test_source_rows_reapply_saved_overrides_when_loading_606_and_607(self):
        purchase = frappe._dict(
            name="PI-TEST-LOAD",
            supplier="SUPPLIER-TEST",
            tax_id="123456789",
            bill_no="B0100000001",
            bill_date="2025-01-15",
            posting_date="2025-01-15",
            is_return=0,
            base_net_total="100.00",
            base_grand_total="118.00",
            outstanding_amount="118.00",
            rounded_total="118.00",
            conversion_rate=1,
            taxes=[],
            items=[],
            dgii_606_expense_type="2 - Trabajos, suministros y servicios",
            dgii_606_services_amount="100.00",
            dgii_606_goods_amount="0.00",
            dgii_606_report_overrides=json.dumps(
                {"606": {"expense_type": "9 - Compras y gastos que formarán parte del costo de venta"}}
            ),
        )
        sales = frappe._dict(
            name="SI-TEST-LOAD",
            customer="CUSTOMER-TEST",
            tax_id="123456789",
            dgii_607_ncf="B0100000002",
            dgii_607_income_type="01 - Ingresos por operaciones (no financieros)",
            posting_date="2025-01-15",
            is_return=0,
            base_net_total="100.00",
            base_grand_total="118.00",
            outstanding_amount="118.00",
            rounded_total="118.00",
            conversion_rate=1,
            taxes=[],
            dgii_ecf_type="",
            dgii_607_report_overrides=json.dumps(
                {
                    "607": {
                        "income_type": "2 - Ingresos financieros",
                        "amount": "0.00",
                        "cash_amount": "50.00",
                        "credit_amount": "68.00",
                    }
                }
            ),
        )

        def fake_get_all(doctype, **kwargs):
            if doctype == "Purchase Invoice":
                if kwargs.get("filters", {}).get("bill_date") == ["is", "not set"]:
                    return []
                return [frappe._dict(name=purchase.name, bill_date=purchase.bill_date, posting_date=purchase.posting_date)]
            if doctype == "Sales Invoice":
                return [frappe._dict(name=sales.name, conversion_rate=1)]
            if doctype == "Payment Entry":
                return []
            if doctype == "ECF Document":
                return []
            raise AssertionError(f"Consulta inesperada: {doctype}")

        def fake_get_doc(doctype, name):
            return purchase if doctype == "Purchase Invoice" else sales

        with (
            patch.object(frappe, "get_all", side_effect=fake_get_all),
            patch.object(frappe, "get_doc", side_effect=fake_get_doc),
            patch.object(
                frappe,
                "get_meta",
                return_value=frappe._dict(has_field=lambda fieldname: True),
            ),
            patch(
                "dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report.dgii_fiscal_report.get_invoice_payment_entries",
                return_value={},
            ),
        ):
            purchase_rows, *_ = _get_purchase_invoice_rows(
                "TEST-COMPANY", "2025-01-01", "2025-01-31", "TesteCF"
            )
            sales_rows, *_ = _get_sales_invoice_rows(
                "TEST-COMPANY", "2025-01-01", "2025-01-31", "202501", "TesteCF"
            )

        self.assertEqual(purchase_rows[0]["expense_type"], "9 - Compras y gastos que formarán parte del costo de venta")
        self.assertEqual(sales_rows[0]["income_type"], "2 - Ingresos financieros")
        self.assertEqual(sales_rows[0]["amount"], "100.00")
        self.assertEqual(sales_rows[0]["cash_amount"], "50.00")
        self.assertEqual(sales_rows[0]["credit_amount"], "68.00")

    def test_no_override_is_written_when_report_row_did_not_change(self):
        row = frappe._dict(source_doctype="Purchase Invoice", source_document="PI-TEST-1", expense_type="2")
        report = frappe._dict(report_type="606", company="TEST-COMPANY", rows=[row])
        previous = frappe._dict(report_type="606", rows=[frappe._dict(row)])

        with (
            patch(
                "dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report.dgii_fiscal_report.frappe.get_doc"
            ) as get_doc,
            patch(
                "dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report.dgii_fiscal_report._set_source_report_values"
            ) as set_value,
        ):
            persist_report_source_overrides(report, previous)

        get_doc.assert_not_called()
        set_value.assert_not_called()

    def test_report_row_edits_invalidate_an_existing_generated_file(self):
        previous = frappe._dict(
            company="TEST-COMPANY",
            rows=[frappe._dict(source_doctype="Purchase Invoice", source_document="PI-TEST-1", expense_type="2")],
        )
        changed = frappe._dict(
            company="TEST-COMPANY",
            rows=[frappe._dict(source_doctype="Purchase Invoice", source_document="PI-TEST-1", expense_type="9")],
        )

        with patch(
            "dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report.dgii_fiscal_report._get_company_tax_id",
            return_value="123456789",
        ):
            self.assertNotEqual(_report_data(previous), _report_data(changed))


if __name__ == "__main__":
    unittest.main()