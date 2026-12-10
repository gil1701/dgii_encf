import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import dgii_encf.dgii_fiscal_reports.payment_withholding as withholding
from dgii_encf.dgii_encf.doctype.ecf_sequence import tax_integration


class Row(dict):
    __getattr__ = dict.get

    def set(self, fieldname, value):
        self[fieldname] = value

    def append(self, fieldname, value):
        self.setdefault(fieldname, []).append(Row(value))


class PaymentWithholdingTests(unittest.TestCase):
    def setUp(self):
        payment_method_patch = patch.object(
            withholding, "get_dgii_payment_method_for_mode", return_value="Efectivo"
        )
        payment_method_patch.start()
        self.addCleanup(payment_method_patch.stop)

    def test_native_withholding_totals_use_erpnext_entry_values_and_category_mapping(self):
        invoice = Row(
            tax_withholding_entries=[
                Row(
                    tax_withholding_category="ISR category",
                    taxable_amount="1000.00",
                    tax_rate="15.00",
                    withholding_amount="150.00",
                    status="Settled",
                ),
                Row(
                    tax_withholding_category="ITBIS category",
                    taxable_amount="1000.00",
                    tax_rate="30.00",
                    withholding_amount="60.00",
                    status="Settled",
                ),
                Row(
                    tax_withholding_category="ISR category",
                    taxable_amount="500.00",
                    tax_rate="15.00",
                    withholding_amount="0.00",
                    status="Under Withheld",
                ),
            ],
            dgii_ir17_taxable_amount="9000.00",
            items=[Row(dgii_isr_withheld="999.00", dgii_itbis_withheld="999.00")],
        )
        categories = {
            "ISR category": Row(
                dgii_withholding_type="ISR",
                dgii_ir17_retention_category="2 - Honorarios por servicios independientes",
            ),
            "ITBIS category": Row(dgii_withholding_type="ITBIS"),
        }
        frappe_stub = SimpleNamespace(
            get_cached_doc=Mock(side_effect=lambda doctype, name: categories[name])
        )

        with patch.object(withholding, "frappe", frappe_stub):
            result = withholding.native_withholding_totals(invoice)

        self.assertEqual(result["ISR"], {
            "taxable": withholding.Decimal("1000.00"),
            "withheld": withholding.Decimal("150.00"),
            "rate": withholding.Decimal("0.15"),
            "category": "2 - Honorarios por servicios independientes",
        })
        self.assertEqual(result["ITBIS"]["withheld"], withholding.Decimal("60.00"))

    def test_native_tax_category_maps_itbis_deduction_without_a_duplicate_row_selector(self):
        invoice = Row(
            doctype="Purchase Invoice",
            supplier="Supplier-1",
            tax_withholding_entries=[],
            items=[],
            taxes=[
                Row(
                    account_head="ITBIS retenido - Company",
                    tax_amount_after_discount_amount="-18.00",
                    base_tax_amount_after_discount_amount="-18.00",
                    is_tax_withholding_account=1,
                    category="Total",
                    add_deduct_tax="Deduct",
                    dgii_withholding_type="ISR",
                )
            ],
        )
        frappe_stub = SimpleNamespace(ValidationError=Exception, throw=Mock(side_effect=ValueError))

        with (
            patch.object(withholding, "frappe", frappe_stub),
            patch.object(
                tax_integration,
                "native_withholding_account_types_for_invoice",
                return_value={"ITBIS retenido - Company": "ITBIS"},
            ),
        ):
            result = withholding.native_withholding_totals(invoice)

        self.assertEqual(result["ITBIS"]["taxable"], withholding.Decimal("18.00"))
        self.assertEqual(result["ITBIS"]["withheld"], withholding.Decimal("18.00"))

    def test_construction_payment_enables_native_tax_withholding_category(self):
        doc = Row(
            payment_type="Pay",
            paid_amount="10000.00",
            party_type="Supplier",
            party="MASTER-001",
            company="TEST-COMPANY",
            posting_date="2026-07-14",
            paid_from_account_currency="DOP",
            source_exchange_rate="1",
            mode_of_payment="Bank transfer",
            dgii_construction_withholding=1,
            dgii_construction_payment_type="LABOR - Pago directo por mano de obra de maestro/ajustero",
            dgii_construction_gross_amount="10000.00",
            references=[],
            taxes=[],
        )
        frappe_stub = SimpleNamespace(
            ValidationError=Exception,
            db=SimpleNamespace(
                get_value=Mock(
                    side_effect=[
                        Row(
                            supplier_name="Maestro de prueba",
                            tax_id="00112345674",
                            tax_withholding_category="Construcción ISR",
                        ),
                        "DOP",
                    ]
                )
            ),
            get_cached_doc=Mock(
                return_value=Row(
                    dgii_withholding_type="ISR",
                    dgii_ir17_retention_category="18 - Otras retenciones (Norma 07-2007, modificada por Ley 30-26)",
                )
            ),
            throw=Mock(side_effect=ValueError("construction validation failed")),
        )

        with (
            patch.object(withholding, "frappe", frappe_stub),
            patch.object(withholding, "_", side_effect=lambda message: message),
        ):
            withholding.prepare_payment_entry_withholdings(doc)

        self.assertEqual(doc.apply_tds, 1)
        self.assertEqual(doc.tax_withholding_category, "Construcción ISR")
        self.assertEqual(doc.dgii_construction_beneficiary_id, "00112345674")

    def test_construction_validation_copies_native_tax_withholding_entry_values(self):
        doc = Row(
            payment_type="Pay",
            references=[],
            dgii_construction_withholding=1,
            dgii_construction_payment_type="LABOR - Pago directo por mano de obra de maestro/ajustero",
            posting_date="2026-07-14",
            dgii_construction_gross_amount="10000.00",
            dgii_construction_isr_withheld="0.00",
            dgii_construction_rate="0.00",
            tax_withholding_entries=[
                Row(
                    tax_withholding_category="Construcción ISR",
                    taxable_amount="10000.00",
                    tax_rate="3.00",
                    withholding_amount="300.00",
                    status="Settled",
                )
            ],
        )
        frappe_stub = SimpleNamespace(
            ValidationError=Exception,
            get_cached_doc=Mock(
                return_value=Row(
                    dgii_withholding_type="ISR",
                    dgii_ir17_retention_category="18 - Otras retenciones (Norma 07-2007, modificada por Ley 30-26)",
                )
            ),
            throw=Mock(side_effect=ValueError("construction validation failed")),
        )

        with (
            patch.object(withholding, "frappe", frappe_stub),
            patch.object(withholding, "_", side_effect=lambda message: message),
        ):
            withholding.validate_construction_payment_entry(doc)

        self.assertEqual(doc.dgii_construction_isr_withheld, withholding.Decimal("300.00"))
        self.assertEqual(doc.dgii_construction_rate, withholding.Decimal("3.00"))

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
            tax_withholding_entries=[
                Row(
                    tax_withholding_category="ISR category",
                    taxable_amount="1000.00",
                    tax_rate="15.00",
                    withholding_amount="150.00",
                    status="Settled",
                ),
                Row(
                    tax_withholding_category="ITBIS category",
                    taxable_amount="1000.00",
                    tax_rate="30.00",
                    withholding_amount="60.00",
                    status="Settled",
                ),
            ],
            taxes=[],
        )

    def _payment(self, reference):
        doc = Row(
            name="new-payment-entry",
            company="TEST-COMPANY",
            payment_type="Pay",
            mode_of_payment="Cash",
            target_exchange_rate="1",
            references=[reference],
            taxes=[],
        )
        return doc

    def test_partial_payment_copies_native_retention_share_without_duplicate_tax_rows(self):
        reference = Row(
            reference_doctype="Purchase Invoice",
            reference_name="PI-001",
            allocated_amount="590.00",
            dgii_withholding_manual=0,
        )
        doc = self._payment(reference)
        invoice = self._invoice()
        categories = {
            "ISR category": Row(
                dgii_withholding_type="ISR",
                dgii_ir17_retention_category="2 - Honorarios por servicios independientes",
            ),
            "ITBIS category": Row(dgii_withholding_type="ITBIS"),
        }
        frappe_stub = SimpleNamespace(
            ValidationError=Exception,
            get_doc=Mock(return_value=invoice),
            get_cached_doc=Mock(side_effect=lambda doctype, name: categories[name]),
        )

        with (
            patch.object(withholding, "frappe", frappe_stub),
            patch.object(withholding, "_", side_effect=lambda message: message),
            patch.object(withholding, "_validate_purchase_invoice_allocations"),
            patch.object(
                withholding,
                "_posted_invoice_withholdings",
                return_value={"taxable": withholding.Decimal("0"), "ISR": withholding.Decimal("0"), "ITBIS": withholding.Decimal("0")},
            ),
        ):
            withholding.prepare_payment_entry_withholdings(doc)

        self.assertEqual(reference.dgii_ir17_taxable_amount, withholding.Decimal("500.00"))
        self.assertEqual(reference.dgii_ir17_withheld_amount, withholding.Decimal("75.00"))
        self.assertEqual(reference.dgii_itbis_withheld_amount, withholding.Decimal("30.00"))
        self.assertEqual(doc.taxes, [])

    def test_payment_combines_native_isr_entry_and_full_itbis_tax_row(self):
        reference = Row(
            reference_doctype="Purchase Invoice",
            reference_name="PI-001",
            allocated_amount="590.00",
            dgii_withholding_manual=0,
        )
        doc = self._payment(reference)
        invoice = self._invoice()
        invoice["doctype"] = "Purchase Invoice"
        invoice["tax_withholding_entries"] = [invoice["tax_withholding_entries"][0]]
        invoice["items"][0].dgii_itbis_withheld = "180.00"
        invoice["taxes"] = [
            Row(
                account_head="ITBIS Retenido por Pagar - TEST-COMPANY",
                description="ITBIS Retenido por Pagar",
                rate="100.00",
                tax_amount_after_discount_amount="-180.00",
                base_tax_amount_after_discount_amount="-180.00",
                category="Total",
                add_deduct_tax="Deduct",
                is_tax_withholding_account=0,
                dgii_withholding_type="",
            )
        ]
        frappe_stub = SimpleNamespace(
            ValidationError=Exception,
            get_doc=Mock(return_value=invoice),
            get_cached_doc=Mock(
                return_value=Row(
                    dgii_withholding_type="ISR",
                    dgii_ir17_retention_category="2 - Honorarios por servicios independientes",
                )
            ),
        )

        with (
            patch.object(withholding, "frappe", frappe_stub),
            patch.object(withholding, "_", side_effect=lambda message: message),
            patch.object(withholding, "_validate_purchase_invoice_allocations"),
            patch(
                "dgii_encf.dgii_encf.doctype.ecf_sequence.tax_integration.native_withholding_account_types_for_invoice",
                return_value={},
            ),
            patch.object(
                withholding,
                "_posted_invoice_withholdings",
                return_value={"taxable": withholding.Decimal("0"), "ISR": withholding.Decimal("0"), "ITBIS": withholding.Decimal("0")},
            ),
        ):
            withholding.prepare_payment_entry_withholdings(doc)

        self.assertEqual(reference.dgii_ir17_withheld_amount, withholding.Decimal("75.00"))
        self.assertEqual(reference.dgii_itbis_withheld_amount, withholding.Decimal("90.00"))
        self.assertEqual(doc.taxes, [])

    def test_legacy_manual_reference_values_are_replaced_by_native_erpnext_amounts(self):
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
            throw=Mock(side_effect=ValueError("manual values differ from native withholding")),
            get_doc=Mock(return_value=self._invoice()),
            get_cached_doc=Mock(
                side_effect=lambda doctype, name: {
                    "ISR category": Row(
                        dgii_withholding_type="ISR",
                        dgii_ir17_retention_category="2 - Honorarios por servicios independientes",
                    ),
                    "ITBIS category": Row(dgii_withholding_type="ITBIS"),
                }[name]
            ),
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
            withholding.prepare_payment_entry_withholdings(doc)

        self.assertEqual(reference.dgii_ir17_retention_category, "2 - Honorarios por servicios independientes")
        self.assertEqual(reference.dgii_ir17_taxable_amount, withholding.Decimal("500.00"))
        self.assertEqual(reference.dgii_ir17_withheld_amount, withholding.Decimal("75.00"))
        self.assertEqual(reference.dgii_itbis_withheld_amount, withholding.Decimal("30.00"))

    def test_legacy_invoice_retention_snapshots_do_not_block_native_payment_flow(self):
        reference = Row(
            reference_doctype="Purchase Invoice",
            reference_name="PI-LEGACY",
            allocated_amount="590.00",
            dgii_withholding_manual=0,
        )
        invoice = self._invoice()
        invoice["dgii_ir17_retention_category"] = ""
        invoice["dgii_ir17_taxable_amount"] = "1000.00"
        invoice["items"] = [Row(dgii_isr_withheld="150.00", dgii_itbis_withheld="60.00")]
        invoice["tax_withholding_entries"] = []
        invoice["taxes"] = []
        doc = self._payment(reference)
        frappe_stub = SimpleNamespace(
            ValidationError=Exception,
            get_doc=Mock(return_value=invoice),
            throw=Mock(side_effect=ValueError("legacy snapshots must not block payment")),
        )

        with (
            patch.object(withholding, "frappe", frappe_stub),
            patch.object(withholding, "_", side_effect=lambda message: message),
            patch.object(withholding, "_validate_purchase_invoice_allocations"),
            patch.object(
                withholding,
                "_posted_invoice_withholdings",
                return_value={"taxable": withholding.Decimal("0"), "ISR": withholding.Decimal("0"), "ITBIS": withholding.Decimal("0")},
            ),
        ):
            withholding.prepare_payment_entry_withholdings(doc)

        self.assertEqual(reference.dgii_ir17_taxable_amount, withholding.Decimal("0.00"))
        self.assertEqual(reference.dgii_ir17_withheld_amount, withholding.Decimal("0.00"))
        self.assertEqual(reference.dgii_itbis_withheld_amount, withholding.Decimal("0.00"))

    def test_itbis_only_payment_does_not_create_incomplete_isr_ir6_data(self):
        reference = Row(
            reference_doctype="Purchase Invoice",
            reference_name="PI-ITBIS-ONLY",
            allocated_amount="590.00",
            dgii_withholding_manual=0,
        )
        invoice = self._invoice()
        invoice["dgii_ir17_retention_category"] = ""
        invoice["items"] = [Row(dgii_isr_withheld="0.00", dgii_itbis_withheld="60.00")]
        invoice["dgii_ir17_taxable_amount"] = 0
        invoice["tax_withholding_entries"] = [
            Row(
                tax_withholding_category="ITBIS category",
                taxable_amount="1000.00",
                tax_rate="30.00",
                withholding_amount="60.00",
                status="Settled",
            )
        ]
        doc = self._payment(reference)
        frappe_stub = SimpleNamespace(
            ValidationError=Exception,
            get_doc=Mock(return_value=invoice),
            get_cached_doc=Mock(
                side_effect=lambda doctype, name: Row(dgii_withholding_type="ITBIS")
            ),
        )

        with (
            patch.object(withholding, "frappe", frappe_stub),
            patch.object(withholding, "_validate_purchase_invoice_allocations"),
            patch.object(
                withholding,
                "_posted_invoice_withholdings",
                return_value={"taxable": withholding.Decimal("0"), "ISR": withholding.Decimal("0"), "ITBIS": withholding.Decimal("0")},
            ),
        ):
            withholding.prepare_payment_entry_withholdings(doc)

        self.assertEqual(reference.dgii_ir17_taxable_amount, withholding.Decimal("0.00"))
        self.assertEqual(reference.dgii_ir17_withheld_amount, withholding.Decimal("0.00"))
        self.assertEqual(reference.dgii_itbis_withheld_amount, withholding.Decimal("30.00"))
        self.assertEqual(doc.taxes, [])

    def test_construction_rates_follow_effective_date_and_operation_type(self):
        direct_labor = "LABOR - Pago directo por mano de obra de maestro/ajustero"
        distribution = "DISTRIBUTION - Fondo para distribuir entre trabajadores"

        self.assertEqual(
            withholding._construction_rate(direct_labor, "2026-06-30"),
            withholding.Decimal("0.02"),
        )
        self.assertEqual(
            withholding._construction_rate(direct_labor, "2026-07-01"),
            withholding.Decimal("0.03"),
        )
        self.assertEqual(
            withholding._construction_rate(distribution, "2026-07-14"),
            withholding.Decimal("0.02"),
        )

    def test_retention_entry_with_different_construction_rate_is_not_accepted(self):
        doc = Row(
            payment_type="Pay",
            references=[],
            dgii_construction_withholding=1,
            dgii_construction_payment_type="LABOR - Pago directo por mano de obra de maestro/ajustero",
            posting_date="2026-07-14",
            dgii_construction_gross_amount="10000.00",
            tax_withholding_entries=[
                Row(
                    tax_withholding_category="Construcción ISR",
                    taxable_amount="10000.00",
                    tax_rate="2.00",
                    withholding_amount="200.00",
                    status="Settled",
                )
            ],
        )
        frappe_stub = SimpleNamespace(
            ValidationError=Exception,
            get_cached_doc=Mock(return_value=Row(dgii_withholding_type="ISR")),
            throw=Mock(side_effect=ValueError("construction validation failed")),
        )

        with (
            patch.object(withholding, "frappe", frappe_stub),
            patch.object(withholding, "_", side_effect=lambda message: message),
        ):
            with self.assertRaisesRegex(ValueError, "construction validation failed"):
                withholding.validate_construction_payment_entry(doc)

    def test_retention_flow_does_not_create_parallel_payment_tax_rows(self):
        self.assertFalse(hasattr(withholding, "_append_retention_tax_rows"))
        self.assertFalse(hasattr(withholding, "_native_retention_accounts_for_payment"))


if __name__ == "__main__":
    unittest.main()