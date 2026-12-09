import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import dgii_encf.dgii_fiscal_reports.payment_withholding as withholding


class Row(dict):
    __getattr__ = dict.get

    def set(self, fieldname, value):
        self[fieldname] = value

    def append(self, fieldname, value):
        self.setdefault(fieldname, []).append(Row(value))


class PaymentWithholdingTests(unittest.TestCase):
    def _invoice(self):
        return Row(
            name="PI-001",
            company="TEST-COMPANY",
            docstatus=1,
            is_return=0,
            grand_total="1180.00",
            outstanding_amount="1180.00",
            conversion_rate="1",
            dgii_ir17_retention_category="2 - Honorarios por servicios independientes",
            dgii_ir17_taxable_amount="1000.00",
            items=[Row(dgii_isr_withheld="150.00", dgii_itbis_withheld="60.00")],
            taxes=[],
        )

    def _payment(self, reference):
        doc = Row(
            name="new-payment-entry",
            company="TEST-COMPANY",
            payment_type="Pay",
            dgii_payment_method="Efectivo",
            target_exchange_rate="1",
            references=[reference],
            taxes=[],
        )
        return doc

    def test_partial_payment_suggests_only_its_share_and_posts_separate_liabilities(self):
        reference = Row(
            reference_doctype="Purchase Invoice",
            reference_name="PI-001",
            allocated_amount="590.00",
            dgii_withholding_manual=0,
        )
        doc = self._payment(reference)
        invoice = self._invoice()
        append = Mock()
        frappe_stub = SimpleNamespace(ValidationError=Exception, get_doc=Mock(return_value=invoice))

        with (
            patch.object(withholding, "frappe", frappe_stub),
            patch.object(withholding, "_", side_effect=lambda message: message),
            patch.object(withholding, "_validate_purchase_invoice_allocations"),
            patch.object(
                withholding,
                "_posted_invoice_withholdings",
                return_value={"taxable": withholding.Decimal("0"), "ISR": withholding.Decimal("0"), "ITBIS": withholding.Decimal("0")},
            ),
            patch.object(withholding, "_append_retention_tax_rows", append),
        ):
            withholding.prepare_payment_entry_withholdings(doc)

        self.assertEqual(reference.dgii_ir17_taxable_amount, withholding.Decimal("500.00"))
        self.assertEqual(reference.dgii_ir17_withheld_amount, withholding.Decimal("75.00"))
        self.assertEqual(reference.dgii_itbis_withheld_amount, withholding.Decimal("30.00"))
        append.assert_called_once_with(
            doc,
            {"ISR": withholding.Decimal("75.00"), "ITBIS": withholding.Decimal("30.00")},
        )

    def test_manual_partial_retention_cannot_exceed_invoice_remaining_cap(self):
        reference = Row(
            reference_doctype="Purchase Invoice",
            reference_name="PI-001",
            allocated_amount="590.00",
            dgii_withholding_manual=1,
            dgii_ir17_retention_category="2 - Honorarios por servicios independientes",
            dgii_ir17_taxable_amount="700.00",
            dgii_ir17_withheld_amount="100.00",
            dgii_itbis_withheld_amount="0.00",
        )
        doc = self._payment(reference)
        frappe_stub = SimpleNamespace(
            ValidationError=Exception,
            throw=Mock(side_effect=ValueError("withholding exceeds invoice cap")),
            get_doc=Mock(return_value=self._invoice()),
        )

        with (
            patch.object(withholding, "frappe", frappe_stub),
            patch.object(withholding, "_", side_effect=lambda message: message),
            patch.object(withholding, "_validate_purchase_invoice_allocations"),
            patch.object(
                withholding,
                "_posted_invoice_withholdings",
                return_value={"taxable": withholding.Decimal("500.00"), "ISR": withholding.Decimal("75.00"), "ITBIS": withholding.Decimal("30.00")},
            ),
        ):
            with self.assertRaisesRegex(ValueError, "exceeds invoice cap"):
                withholding.prepare_payment_entry_withholdings(doc)

    def test_itbis_only_payment_does_not_create_incomplete_isr_ir6_data(self):
        reference = Row(
            reference_doctype="Purchase Invoice",
            reference_name="PI-ITBIS-ONLY",
            allocated_amount="590.00",
            dgii_withholding_manual=0,
        )
        invoice = self._invoice()
        invoice["dgii_ir17_retention_category"] = ""
        invoice["dgii_ir17_taxable_amount"] = 0
        invoice["items"] = [Row(dgii_isr_withheld="0.00", dgii_itbis_withheld="60.00")]
        append = Mock()
        doc = self._payment(reference)
        frappe_stub = SimpleNamespace(ValidationError=Exception, get_doc=Mock(return_value=invoice))

        with (
            patch.object(withholding, "frappe", frappe_stub),
            patch.object(withholding, "_validate_purchase_invoice_allocations"),
            patch.object(
                withholding,
                "_posted_invoice_withholdings",
                return_value={"taxable": withholding.Decimal("0"), "ISR": withholding.Decimal("0"), "ITBIS": withholding.Decimal("0")},
            ),
            patch.object(withholding, "_append_retention_tax_rows", append),
        ):
            withholding.prepare_payment_entry_withholdings(doc)

        self.assertEqual(reference.dgii_ir17_taxable_amount, withholding.Decimal("0.00"))
        self.assertEqual(reference.dgii_ir17_withheld_amount, withholding.Decimal("0.00"))
        self.assertEqual(reference.dgii_itbis_withheld_amount, withholding.Decimal("30.00"))
        append.assert_called_once_with(doc, {"ITBIS": withholding.Decimal("30.00"), "ISR": withholding.Decimal("0.00")})

    def test_worker_distribution_without_invoice_uses_norma_rate_and_snapshot(self):
        doc = Row(
            payment_type="Pay",
            paid_amount="10000.00",
            party_type="Supplier",
            party="MASTER-001",
            company="TEST-COMPANY",
            posting_date="2026-07-14",
            target_exchange_rate="1",
            dgii_payment_method="Transferencia",
            dgii_construction_withholding=1,
            dgii_construction_payment_type="DISTRIBUTION - Fondo para distribuir entre trabajadores",
            dgii_construction_gross_amount="10000.00",
            references=[],
            taxes=[],
        )
        supplier = Row(supplier_name="Maestro de prueba", tax_id="00112345674")
        frappe_stub = SimpleNamespace(
            ValidationError=Exception,
            throw=Mock(side_effect=ValueError("construction validation failed")),
            db=SimpleNamespace(get_value=Mock(return_value=supplier)),
        )
        append = Mock()

        with (
            patch.object(withholding, "frappe", frappe_stub),
            patch.object(withholding, "_append_retention_tax_rows", append),
        ):
            withholding.prepare_payment_entry_withholdings(doc)

        self.assertEqual(doc.dgii_construction_beneficiary_name, "Maestro de prueba")
        self.assertEqual(doc.dgii_construction_beneficiary_id, "00112345674")
        self.assertEqual(doc.dgii_construction_isr_withheld, withholding.Decimal("200.00"))
        self.assertEqual(doc.dgii_construction_rate, withholding.Decimal("2.00"))
        append.assert_called_once_with(doc, {"CONSTRUCTION_ISR": withholding.Decimal("200.00")})

    def test_direct_master_labor_uses_two_percent_before_effective_date(self):
        doc = Row(
            payment_type="Pay",
            paid_amount="10000.00",
            party_type="Supplier",
            party="MASTER-001",
            company="TEST-COMPANY",
            posting_date="2026-06-30",
            target_exchange_rate="1",
            dgii_payment_method="Transferencia",
            dgii_construction_withholding=1,
            dgii_construction_payment_type="LABOR - Pago directo por mano de obra de maestro/ajustero",
            dgii_construction_gross_amount="10000.00",
            references=[],
            taxes=[],
        )
        frappe_stub = SimpleNamespace(
            ValidationError=Exception,
            throw=Mock(side_effect=ValueError("construction validation failed")),
            db=SimpleNamespace(get_value=Mock(return_value=Row(supplier_name="Maestro", tax_id="00112345674"))),
        )

        with (
            patch.object(withholding, "frappe", frappe_stub),
            patch.object(withholding, "_append_retention_tax_rows"),
        ):
            withholding.prepare_payment_entry_withholdings(doc)

        self.assertEqual(doc.dgii_construction_isr_withheld, withholding.Decimal("200.00"))
        self.assertEqual(doc.dgii_construction_rate, withholding.Decimal("2.00"))

    def test_direct_master_labor_uses_three_percent_after_law30_26(self):
        doc = Row(
            payment_type="Pay",
            paid_amount="10000.00",
            party_type="Supplier",
            party="MASTER-001",
            company="TEST-COMPANY",
            posting_date="2026-07-14",
            source_exchange_rate="1",
            dgii_payment_method="Transferencia",
            dgii_construction_withholding=1,
            dgii_construction_payment_type="LABOR - Pago directo por mano de obra de maestro/ajustero",
            dgii_construction_gross_amount="10000.00",
            references=[],
            taxes=[],
        )
        frappe_stub = SimpleNamespace(
            ValidationError=Exception,
            throw=Mock(side_effect=ValueError("construction validation failed")),
            db=SimpleNamespace(get_value=Mock(return_value=Row(supplier_name="Maestro", tax_id="00112345674"))),
        )

        with (
            patch.object(withholding, "frappe", frappe_stub),
            patch.object(withholding, "_append_retention_tax_rows"),
        ):
            withholding.prepare_payment_entry_withholdings(doc)

        self.assertEqual(doc.dgii_construction_isr_withheld, withholding.Decimal("300.00"))
        self.assertEqual(doc.dgii_construction_rate, withholding.Decimal("3.00"))

    def test_retention_tax_row_uses_native_withholding_category_account(self):
        doc = Row(
            company="TEST-COMPANY",
            source_exchange_rate="1",
            cost_center="Main - TC",
            taxes=[],
        )
        frappe_stub = SimpleNamespace(
            db=SimpleNamespace(
                get_value=Mock(return_value="DOP")
            )
        )

        with (
            patch.object(withholding, "frappe", frappe_stub),
            patch.object(
                withholding,
                "_native_retention_accounts_for_payment",
                return_value={"ISR": "ISR payable - TC"},
            ),
        ):
            withholding._append_retention_tax_rows(doc, {"ISR": withholding.Decimal("75.00")})

        self.assertEqual(len(doc.taxes), 1)
        self.assertEqual(doc.taxes[0].account_head, "ISR payable - TC")
        self.assertEqual(doc.taxes[0].add_deduct_tax, "Deduct")
        self.assertEqual(doc.taxes[0].base_tax_amount, withholding.Decimal("75.00"))
        self.assertEqual(doc.taxes[0].dgii_withholding_generated, 1)
        self.assertEqual(doc.taxes[0].dgii_withholding_type, "ISR")

    def test_retention_category_accounts_are_filtered_by_company_and_dgii_type(self):
        from dgii_encf.dgii_encf.doctype.ecf_sequence import tax_integration

        doc = Row(
            company="TEST-COMPANY",
            references=[Row(reference_doctype="Purchase Invoice", reference_name="PI-001")],
        )
        invoice = Row(name="PI-001")
        categories = [
            Row(
                name="ISR category",
                dgii_withholding_type="ISR",
                accounts=[
                    Row(company="TEST-COMPANY", account="ISR payable - TC"),
                    Row(company="OTHER-COMPANY", account="ISR payable - Other"),
                ],
            ),
            Row(
                name="ITBIS category",
                dgii_withholding_type="ITBIS",
                accounts=[Row(company="TEST-COMPANY", account="ITBIS payable - TC")],
            ),
        ]
        frappe_stub = SimpleNamespace(get_doc=Mock(return_value=invoice))

        with (
            patch.object(withholding, "frappe", frappe_stub),
            patch.object(tax_integration, "native_withholding_categories_for_invoice", return_value=categories),
        ):
            result = withholding._native_retention_accounts_for_payment(doc)

        self.assertEqual(result, {"ISR": "ISR payable - TC", "ITBIS": "ITBIS payable - TC"})

    def test_ambiguous_native_retention_accounts_are_rejected(self):
        from dgii_encf.dgii_encf.doctype.ecf_sequence import tax_integration

        doc = Row(
            company="TEST-COMPANY",
            references=[Row(reference_doctype="Purchase Invoice", reference_name="PI-001")],
        )
        categories = [
            Row(
                name="ISR category one",
                dgii_withholding_type="ISR",
                accounts=[Row(company="TEST-COMPANY", account="ISR payable one - TC")],
            ),
            Row(
                name="ISR category two",
                dgii_withholding_type="ISR",
                accounts=[Row(company="TEST-COMPANY", account="ISR payable two - TC")],
            ),
        ]
        frappe_stub = SimpleNamespace(
            get_doc=Mock(return_value=Row(name="PI-001")),
            ValidationError=Exception,
            throw=Mock(side_effect=ValueError("ambiguous native account")),
        )

        with (
            patch.object(withholding, "frappe", frappe_stub),
            patch.object(tax_integration, "native_withholding_categories_for_invoice", return_value=categories),
            patch.object(withholding, "_", side_effect=lambda message: message),
        ):
            with self.assertRaisesRegex(ValueError, "ambiguous native account"):
                withholding._native_retention_accounts_for_payment(doc)


if __name__ == "__main__":
    unittest.main()