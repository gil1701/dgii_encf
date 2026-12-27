import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from dgii_encf.dgii_fiscal_reports import payment_withholding
from dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report_ir17 import (
    dgii_fiscal_report_ir17 as ir17_controller,
)


class Row(dict):
    __getattr__ = dict.get

    def as_dict(self):
        return dict(self)


class IR17TaxWithholdingSourceTests(unittest.TestCase):
    def _category(self, doctype, name):
        if name == "ISR honorarios":
            return Row(
                dgii_withholding_type="ISR",
                dgii_ir17_retention_category="2 - Honorarios por servicios independientes",
            )
        return Row(
            dgii_withholding_type="ISR",
            dgii_ir17_retention_category="18 - Otras retenciones (Norma 07-2007, modificada por Ley 30-26)",
        )

    def test_invoice_source_reads_ir6_category_and_amounts_from_native_entry(self):
        invoice = Row(
            name="PI-IR6-001",
            supplier="Supplier-1",
            supplier_name="Proveedor de prueba",
            tax_id="101010101",
            bill_no="B0100000001",
            bill_date="2026-07-14",
            posting_date="2026-07-15",
            conversion_rate="1",
            base_net_total="1000.00",
            net_total="1000.00",
            base_grand_total="1180.00",
            grand_total="1180.00",
            dgii_ir17_retention_category="18 - Otras retenciones (Norma 07-2007)",
            dgii_ir17_taxable_amount="9999.00",
            tax_withholding_entries=[
                Row(
                    tax_withholding_category="ISR honorarios",
                    taxable_amount="1000.00",
                    tax_rate="15.00",
                    withholding_amount="150.00",
                    status="Settled",
                )
            ],
        )
        frappe_stub = SimpleNamespace(get_cached_doc=self._category)

        with patch.object(payment_withholding, "frappe", frappe_stub):
            source = ir17_controller._invoice_source(invoice, include_invoice=True)

        self.assertEqual(source["retention_category"], "2 - Honorarios por servicios independientes")
        self.assertEqual(source["taxable_amount"], payment_withholding.Decimal("1000.00"))
        self.assertEqual(source["isr_withheld"], payment_withholding.Decimal("150.00"))
        self.assertEqual(source["retention_rate"], payment_withholding.Decimal("0.15"))

    def test_construction_workpaper_source_reads_native_payment_entry_rows(self):
        payment_entry = Row(
            name="PAY-CONSTRUCTION-001",
            posting_date="2026-07-14",
            mode_of_payment="Bank transfer",
            dgii_construction_withholding=1,
            dgii_construction_payment_type="LABOR - Pago directo por mano de obra de maestro/ajustero",
            dgii_construction_beneficiary_name="Maestro de prueba",
            dgii_construction_beneficiary_id="00112345674",
            dgii_construction_project="Obra de prueba",
        )
        native_entry = Row(
            parent=payment_entry.name,
            tax_withholding_category="Construcción ISR",
            taxable_amount="10000.00",
            tax_rate="3.00",
            withholding_amount="300.00",
            status="Settled",
        )

        def get_all(doctype, **kwargs):
            if doctype == "Payment Entry":
                return [payment_entry]
            if doctype == "Mode of Payment":
                return [Row(name="Bank transfer", dgii_encf_payment_method="Transferencia")]
            if doctype == "Payment Entry Reference":
                return []
            if doctype == "Tax Withholding Entry":
                return [native_entry]
            raise AssertionError(f"Unexpected DocType: {doctype}")

        frappe_stub = SimpleNamespace(
            get_all=Mock(side_effect=get_all),
            get_meta=Mock(return_value=SimpleNamespace(has_field=lambda fieldname: True)),
        )
        withholding_frappe_stub = SimpleNamespace(get_cached_doc=self._category)

        with (
            patch.object(ir17_controller, "frappe", frappe_stub),
            patch.object(payment_withholding, "frappe", withholding_frappe_stub),
        ):
            sources, invoice_names = ir17_controller._get_payment_sources(
                "TEST-COMPANY", "2026-07-01", "2026-07-31"
            )

        self.assertEqual(invoice_names, set())
        self.assertEqual(len(sources), 1)
        self.assertEqual(sources[0]["retention_category"], "18 - Otras retenciones (Norma 07-2007, modificada por Ley 30-26)")
        self.assertEqual(sources[0]["payment_amount"], payment_withholding.Decimal("10000.00"))
        self.assertEqual(sources[0]["taxable_amount"], payment_withholding.Decimal("10000.00"))
        self.assertEqual(sources[0]["withheld_amount"], payment_withholding.Decimal("300.00"))
        self.assertEqual(sources[0]["retention_rate"], payment_withholding.Decimal("0.03"))
        queried_doctypes = [call.args[0] for call in frappe_stub.get_all.call_args_list]
        self.assertIn("Tax Withholding Entry", queried_doctypes)

    def test_purchase_payment_source_uses_confirmed_actual_values_only(self):
        payment_entry = Row(
            name="PE-PURCHASE-001",
            posting_date="2026-07-14",
            mode_of_payment="Bank transfer",
            dgii_construction_withholding=0,
        )
        references = [
            Row(
                parent=payment_entry.name,
                reference_name="PI-001",
                allocated_amount="590.00",
                dgii_actual_withholdings_confirmed=1,
                dgii_ir17_retention_category="2 - Honorarios por servicios independientes",
                dgii_ir17_actual_taxable_amount="500.00",
                dgii_ir17_actual_withheld_amount="75.00",
                dgii_ir17_rate="15.00",
            ),
            Row(
                parent=payment_entry.name,
                reference_name="PI-LEGACY",
                allocated_amount="590.00",
                dgii_actual_withholdings_confirmed=0,
                dgii_ir17_retention_category="2 - Honorarios por servicios independientes",
                dgii_ir17_actual_taxable_amount="500.00",
                dgii_ir17_actual_withheld_amount="75.00",
                dgii_ir17_rate="15.00",
            ),
        ]

        def get_all(doctype, **kwargs):
            if doctype == "Payment Entry":
                return [payment_entry]
            if doctype == "Mode of Payment":
                return [Row(name="Bank transfer", dgii_encf_payment_method="Transferencia")]
            if doctype == "Payment Entry Reference":
                return references
            if doctype == "Tax Withholding Entry":
                return []
            raise AssertionError(f"Unexpected DocType: {doctype}")

        frappe_stub = SimpleNamespace(
            get_all=Mock(side_effect=get_all),
            get_meta=Mock(return_value=SimpleNamespace(has_field=lambda fieldname: True)),
        )

        with patch.object(ir17_controller, "frappe", frappe_stub):
            sources, invoice_names = ir17_controller._get_payment_sources(
                "TEST-COMPANY", "2026-07-01", "2026-07-31"
            )

        self.assertEqual(invoice_names, {"PI-001"})
        self.assertEqual(len(sources), 1)
        self.assertEqual(sources[0]["source_document"], "PI-001")
        self.assertEqual(sources[0]["taxable_amount"], "500.00")
        self.assertEqual(sources[0]["withheld_amount"], "75.00")

    def test_purchase_payment_source_uses_invoice_configured_snapshot_and_ir6_category(self):
        payment_entry = Row(
            name="PE-PURCHASE-SNAPSHOT",
            posting_date="2026-07-14",
            mode_of_payment="Bank transfer",
            dgii_construction_withholding=0,
        )
        reference = Row(
            parent=payment_entry.name,
            reference_name="PI-CONFIGURED",
            allocated_amount="8450.70",
            dgii_actual_withholdings_confirmed=0,
            dgii_ir17_actual_taxable_amount="0.00",
            dgii_ir17_actual_withheld_amount="0.00",
            dgii_ir17_retention_category="2 - Honorarios por servicios independientes",
            dgii_ir17_taxable_amount="9942.00",
            dgii_ir17_withheld_amount="1491.30",
            dgii_ir17_rate="15.00",
        )

        def get_all(doctype, **kwargs):
            if doctype == "Payment Entry":
                return [payment_entry]
            if doctype == "Mode of Payment":
                return [Row(name="Bank transfer", dgii_encf_payment_method="Transferencia")]
            if doctype == "Payment Entry Reference":
                return [reference]
            if doctype == "Tax Withholding Entry":
                return []
            raise AssertionError(f"Unexpected DocType: {doctype}")

        frappe_stub = SimpleNamespace(
            get_all=Mock(side_effect=get_all),
            get_meta=Mock(return_value=SimpleNamespace(has_field=lambda fieldname: True)),
        )

        with patch.object(ir17_controller, "frappe", frappe_stub):
            sources, invoice_names = ir17_controller._get_payment_sources(
                "TEST-COMPANY", "2026-07-01", "2026-07-31"
            )

        self.assertEqual(invoice_names, {"PI-CONFIGURED"})
        self.assertEqual(len(sources), 1)
        self.assertEqual(sources[0]["retention_category"], "2 - Honorarios por servicios independientes")
        self.assertEqual(sources[0]["taxable_amount"], "9942.00")
        self.assertEqual(sources[0]["withheld_amount"], "1491.30")


if __name__ == "__main__":
    unittest.main()