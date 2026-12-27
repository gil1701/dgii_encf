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


def _validation_error(message, *args):
    raise ValueError(message)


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

    def test_606_isr_type_comes_from_tax_withholding_category_configuration(self):
        invoice = Row(
            tax_withholding_entries=[
                Row(
                    status="Settled",
                    tax_withholding_category="ISR professional services",
                )
            ]
        )
        category = Row(
            dgii_withholding_type="ISR",
            dgii_606_isr_retention_type="2 - Honorarios por servicios",
        )
        frappe_stub = SimpleNamespace(get_cached_doc=Mock(return_value=category))

        with patch.object(withholding, "frappe", frappe_stub):
            retention_type = withholding.get_invoice_606_isr_retention_type(invoice)

        self.assertEqual(retention_type, "2 - Honorarios por servicios")

    def test_606_direct_honoraria_equivalence_reuses_ir6_category(self):
        invoice = Row(
            tax_withholding_entries=[
                Row(status="Settled", tax_withholding_category="ISR professional services")
            ]
        )
        category = Row(
            dgii_withholding_type="ISR",
            dgii_ir17_retention_category="2 - Honorarios por servicios independientes",
            dgii_606_isr_retention_type="",
        )
        frappe_stub = SimpleNamespace(get_cached_doc=Mock(return_value=category))

        with patch.object(withholding, "frappe", frappe_stub):
            retention_type = withholding.get_invoice_606_isr_retention_type(invoice)

        self.assertEqual(retention_type, "2 - Honorarios por servicios")

    def test_606_direct_bovine_equivalence_reuses_ir6_category(self):
        invoice = Row(
            tax_withholding_entries=[
                Row(status="Settled", tax_withholding_category="Bovine ISR")
            ]
        )
        category = Row(
            dgii_withholding_type="ISR",
            dgii_ir17_retention_category="21 - Compra de ganado bovino a proveedores informales",
            dgii_606_isr_retention_type="",
        )
        frappe_stub = SimpleNamespace(get_cached_doc=Mock(return_value=category))

        with patch.object(withholding, "frappe", frappe_stub):
            retention_type = withholding.get_invoice_606_isr_retention_type(invoice)

        self.assertEqual(retention_type, "9 - Retenciones subsector de ganadería de carne bovina")

    def test_606_rejects_conflicting_explicit_code_for_direct_ir6_equivalence(self):
        invoice = Row(
            tax_withholding_entries=[
                Row(status="Settled", tax_withholding_category="ISR professional services")
            ]
        )
        category = Row(
            dgii_withholding_type="ISR",
            dgii_ir17_retention_category="2 - Honorarios por servicios independientes",
            dgii_606_isr_retention_type="3 - Otras rentas",
        )
        frappe_stub = SimpleNamespace(
            get_cached_doc=Mock(return_value=category),
            ValidationError=Exception,
            throw=Mock(side_effect=ValueError("classification mismatch")),
        )

        with (
            patch.object(withholding, "frappe", frappe_stub),
            patch.object(withholding, "_", side_effect=lambda message: message),
        ):
            with self.assertRaisesRegex(ValueError, "classification mismatch"):
                withholding.get_invoice_606_isr_retention_type(invoice)

    def test_606_accepts_bovine_subsector_type_nine_from_tax_withholding_category(self):
        invoice = Row(
            tax_withholding_entries=[
                Row(status="Settled", tax_withholding_category="Bovine ISR")
            ]
        )
        category = Row(
            dgii_withholding_type="ISR",
            dgii_606_isr_retention_type="9 - Retenciones subsector de ganadería de carne bovina",
        )
        frappe_stub = SimpleNamespace(
            get_cached_doc=Mock(return_value=category),
            ValidationError=Exception,
            throw=Mock(side_effect=ValueError("invalid 606 type")),
        )

        with patch.object(withholding, "frappe", frappe_stub):
            retention_type = withholding.get_invoice_606_isr_retention_type(invoice)

        self.assertEqual(retention_type, "9 - Retenciones subsector de ganadería de carne bovina")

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
            currency="DOP",
            company_currency="DOP",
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
            paid_to_account_currency="DOP",
            target_exchange_rate="1",
            references=[reference],
            taxes=[],
        )
        return doc

    def test_native_one_percent_rate_is_a_percentage(self):
        invoice = self._invoice()
        invoice["tax_withholding_entries"] = [Row(
            tax_withholding_category="ISR category", taxable_amount="1000",
            tax_rate="1", withholding_amount="10", status="Settled",
        )]
        category = Row(dgii_withholding_type="ISR", dgii_ir17_retention_category="21 - Compra de ganado bovino")
        with patch.object(withholding, "frappe", SimpleNamespace(get_cached_doc=Mock(return_value=category))):
            result = withholding.native_withholding_totals(invoice)
        self.assertEqual(result["ISR"]["rate"], withholding.Decimal("0.01"))

    def test_native_rates_below_one_percent_and_at_one_hundred_percent(self):
        category = Row(dgii_withholding_type="ITBIS")
        stub = SimpleNamespace(get_cached_doc=Mock(return_value=category))
        for tax_rate, withheld, expected in (("0.5", "5", "0.005"), ("100", "1000", "1")):
            with self.subTest(tax_rate=tax_rate):
                invoice = Row(tax_withholding_entries=[Row(
                    tax_withholding_category="ITBIS", taxable_amount="1000",
                    withholding_amount=withheld, tax_rate=tax_rate,
                )])
                with patch.object(withholding, "frappe", stub):
                    result = withholding.native_withholding_totals(invoice)
                self.assertEqual(result["ITBIS"]["rate"], withholding.Decimal(expected))

    def test_purchase_payment_accepts_confirmed_actual_withholdings_and_rejects_unconfirmed(self):
        reference = Row(
            reference_doctype="Purchase Invoice",
            reference_name="PI-001",
            allocated_amount="590.00",
            dgii_ir17_actual_taxable_amount="500.00",
            dgii_ir17_actual_withheld_amount="75.00",
            dgii_itbis_actual_withheld_amount="30.00",
            dgii_actual_withholdings_confirmed=1,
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
            throw=Mock(side_effect=_validation_error),
        )

        with (
            patch.object(withholding, "frappe", frappe_stub),
            patch.object(withholding, "_", side_effect=lambda text: text),
            patch.object(withholding, "_validate_purchase_invoice_allocations"),
            patch.object(
                withholding,
                "_posted_invoice_withholdings",
                return_value={"taxable": withholding.Decimal(0), "ISR": withholding.Decimal(0), "ITBIS": withholding.Decimal(0)},
            ),
            patch.object(
                withholding,
                "_posted_actual_invoice_withholdings",
                return_value={"taxable": withholding.Decimal(0), "ISR": withholding.Decimal(0), "ITBIS": withholding.Decimal(0)},
                create=True,
            ),
        ):
            withholding.prepare_payment_entry_withholdings(doc)
            self.assertEqual(reference.dgii_ir17_actual_taxable_amount, "500.00")
            self.assertEqual(reference.dgii_ir17_actual_withheld_amount, "75.00")
            self.assertEqual(reference.dgii_itbis_actual_withheld_amount, "30.00")

            reference["dgii_actual_withholdings_confirmed"] = 0
            with self.assertRaisesRegex(ValueError, "[Cc]onfirma.*soporte"):
                withholding.prepare_payment_entry_withholdings(doc)

    def test_receive_payment_snapshots_sales_invoice_withholdings_without_accounting_deductions(self):
        reference = Row(
            reference_doctype="Sales Invoice",
            reference_name="SINV-001",
            allocated_amount="500.00",
            dgii_607_itbis_withheld_amount="0.00",
            dgii_607_isr_withheld_amount="0.00",
        )
        doc = Row(
            name="PE-RECEIVE-001",
            company="TEST-COMPANY",
            payment_type="Receive",
            paid_from_account_currency="DOP",
            paid_amount="500.00",
            references=[reference],
            taxes=[],
        )
        invoice = Row(
            name="SINV-001",
            company="TEST-COMPANY",
            docstatus=1,
            is_return=0,
            currency="DOP",
            company_currency="DOP",
            grand_total="1000.00",
            base_grand_total="1000.00",
            outstanding_amount="1000.00",
            conversion_rate="1",
        )
        native = {
            "ITBIS": {"taxable": withholding.Decimal("180.00"), "withheld": withholding.Decimal("180.00")},
            "ISR": {"taxable": withholding.Decimal("1000.00"), "withheld": withholding.Decimal("150.00")},
        }
        frappe_stub = SimpleNamespace(
            ValidationError=Exception,
            get_doc=Mock(return_value=invoice),
            db=SimpleNamespace(get_value=Mock(return_value="DOP")),
            throw=Mock(side_effect=_validation_error),
        )

        with (
            patch.object(withholding, "frappe", frappe_stub),
            patch.object(withholding, "native_withholding_totals", return_value=native),
            patch.object(
                withholding,
                "_posted_sales_invoice_withholdings",
                return_value={"allocated": withholding.Decimal("0.00"), "ITBIS": withholding.Decimal("0.00"), "ISR": withholding.Decimal("0.00")},
                create=True,
            ),
        ):
            withholding.prepare_payment_entry_withholdings(doc)

        self.assertEqual(reference.dgii_607_itbis_withheld_amount, withholding.Decimal("90.00"))
        self.assertEqual(reference.dgii_607_isr_withheld_amount, withholding.Decimal("75.00"))
        self.assertEqual(doc.taxes, [])
        self.assertEqual(doc.paid_amount, "500.00")

    def test_receive_final_partial_payment_uses_remaining_invoice_withholding(self):
        reference = Row(
            reference_doctype="Sales Invoice",
            reference_name="SINV-001",
            allocated_amount="500.00",
        )
        doc = Row(
            name="PE-RECEIVE-002",
            company="TEST-COMPANY",
            payment_type="Receive",
            paid_from_account_currency="DOP",
            references=[reference],
            taxes=[],
        )
        invoice = Row(
            name="SINV-001",
            company="TEST-COMPANY",
            docstatus=1,
            is_return=0,
            currency="DOP",
            company_currency="DOP",
            grand_total="1000.00",
            base_grand_total="1000.00",
            outstanding_amount="500.00",
            conversion_rate="1",
        )
        frappe_stub = SimpleNamespace(
            ValidationError=Exception,
            get_doc=Mock(return_value=invoice),
            db=SimpleNamespace(get_value=Mock(return_value="DOP")),
            throw=Mock(side_effect=_validation_error),
        )
        native = {
            "ITBIS": {"taxable": withholding.Decimal("180.00"), "withheld": withholding.Decimal("180.00")},
            "ISR": {"taxable": withholding.Decimal("1000.00"), "withheld": withholding.Decimal("150.00")},
        }
        previous = {
            "allocated": withholding.Decimal("500.00"),
            "ITBIS": withholding.Decimal("90.00"),
            "ISR": withholding.Decimal("75.00"),
        }

        with (
            patch.object(withholding, "frappe", frappe_stub),
            patch.object(withholding, "native_withholding_totals", return_value=native),
            patch.object(withholding, "_posted_sales_invoice_withholdings", return_value=previous),
        ):
            withholding.prepare_payment_entry_withholdings(doc)

        self.assertEqual(reference.dgii_607_itbis_withheld_amount, withholding.Decimal("90.00"))
        self.assertEqual(reference.dgii_607_isr_withheld_amount, withholding.Decimal("75.00"))

    def test_actual_installment_withholding_cannot_exceed_remaining_invoice_balance(self):
        reference = Row(
            dgii_actual_withholdings_confirmed=1,
            dgii_ir17_actual_taxable_amount="500.00",
            dgii_ir17_actual_withheld_amount="75.00",
            dgii_itbis_actual_withheld_amount="30.00",
        )
        configured = {
            "category": "2 - Honorarios por servicios independientes",
            "rate": withholding.Decimal("0.15"),
            "taxable": withholding.Decimal("1000.00"),
            "ISR": withholding.Decimal("150.00"),
            "ITBIS": withholding.Decimal("60.00"),
        }
        previously_reported = {
            "taxable": withholding.Decimal("800.00"),
            "ISR": withholding.Decimal("100.00"),
            "ITBIS": withholding.Decimal("45.00"),
        }
        frappe_stub = SimpleNamespace(ValidationError=Exception, throw=Mock(side_effect=_validation_error))

        with (
            patch.object(withholding, "frappe", frappe_stub),
            patch.object(withholding, "_", side_effect=lambda text: text),
        ):
            with self.assertRaisesRegex(ValueError, "ISR real de esta cuota excede el saldo configurado"):
                withholding._validate_actual_purchase_withholdings(
                    reference, configured, previously_reported, "PI-001", withholding.Decimal("590.00")
                )

    def test_one_percent_native_retention_is_prorated_on_payment(self):
        reference = Row(reference_doctype="Purchase Invoice", reference_name="PI-001", allocated_amount="590")
        invoice = self._invoice()
        invoice["tax_withholding_entries"] = [Row(
            tax_withholding_category="ISR category", taxable_amount="1000", tax_rate="1",
            withholding_amount="10", status="Settled",
        )]
        category = Row(dgii_withholding_type="ISR", dgii_ir17_retention_category="21 - Compra de ganado bovino")
        stub = SimpleNamespace(ValidationError=Exception, get_doc=Mock(return_value=invoice),
                               get_cached_doc=Mock(return_value=category))
        previous = {"taxable": withholding.Decimal(0), "ISR": withholding.Decimal(0), "ITBIS": withholding.Decimal(0)}
        with (patch.object(withholding, "frappe", stub),
              patch.object(withholding, "_validate_purchase_invoice_allocations"),
              patch.object(withholding, "_posted_invoice_withholdings", return_value=previous)):
            withholding.prepare_payment_entry_withholdings(self._payment(reference))
        self.assertEqual(reference.dgii_ir17_rate, withholding.Decimal("1.00"))
        self.assertEqual(reference.dgii_ir17_taxable_amount, withholding.Decimal("500.00"))
        self.assertEqual(reference.dgii_ir17_withheld_amount, withholding.Decimal("5.00"))

    def test_account_currency_is_loaded_before_erpnext_populates_payment_fields(self):
        invoice = Row(currency="USD", party_account_currency="USD", grand_total="118", conversion_rate="60")
        payment = Row(company="C", paid_to="Payables")
        stub = SimpleNamespace(db=SimpleNamespace(get_value=Mock(side_effect=["DOP", "DOP"])))
        with patch.object(withholding, "frappe", stub):
            total = withholding._invoice_total_in_party_currency(invoice, payment)
        self.assertEqual(total, withholding.Decimal("7080"))
        self.assertEqual(stub.db.get_value.call_args_list[0].args, ("Account", "Payables", "account_currency"))

    def test_allocation_validation_rejects_different_outstanding_currency(self):
        reference = Row(reference_doctype="Purchase Invoice", reference_name="PI-001", allocated_amount="59")
        invoice = self._invoice()
        invoice.update(currency="USD", party_account_currency="DOP", outstanding_amount="7080")
        payment = self._payment(reference)
        payment["paid_to_account_currency"] = "USD"
        stub = SimpleNamespace(ValidationError=Exception, get_doc=Mock(return_value=invoice), throw=Mock(side_effect=_validation_error))
        state = {"company": "TEST-COMPANY", "docstatus": 1, "is_return": 0, "outstanding_amount": "7080"}
        with (patch.object(withholding, "frappe", stub), patch.object(withholding, "_", side_effect=lambda text: text),
              patch("dgii_encf.dgii_fiscal_reports.payment_entries._", side_effect=lambda text: text),
              patch.object(withholding, "lock_purchase_invoice_state", return_value=state)):
            with self.assertRaisesRegex(ValueError, "moneda.*PI-001"):
                withholding._validate_purchase_invoice_allocations(payment, [reference])

    def test_partial_and_final_allocations_use_validated_outstanding_currency(self):
        for party_currency, allocation, outstanding, prior_amount, expected in (
            ("DOP", "3540", "7080", "0", "7.50"),
            ("DOP", "3540", "3540", "7.50", "7.50"),
            ("USD", "59", "118", "0", "7.50"),
            ("USD", "59", "59", "7.50", "7.50"),
        ):
            with self.subTest(party_currency=party_currency, outstanding=outstanding):
                reference = Row(reference_doctype="Purchase Invoice", reference_name="PI-001", allocated_amount=allocation)
                payment = self._payment(reference)
                payment["paid_to_account_currency"] = party_currency
                invoice = self._invoice()
                invoice.update(currency="USD", party_account_currency=party_currency, company_currency="DOP",
                               conversion_rate="60", grand_total="118", base_grand_total="7080", outstanding_amount=outstanding)
                invoice.tax_withholding_entries[0].update(taxable_amount="6000", withholding_amount="900")
                invoice.tax_withholding_entries[1].update(taxable_amount="6000", withholding_amount="360")
                categories = {"ISR category": Row(dgii_withholding_type="ISR", dgii_ir17_retention_category="2 - Honorarios por servicios independientes"),
                              "ITBIS category": Row(dgii_withholding_type="ITBIS")}
                stub = SimpleNamespace(ValidationError=Exception, get_doc=Mock(return_value=invoice),
                                       get_cached_doc=Mock(side_effect=lambda doctype, name: categories[name]))
                state = {"company": "TEST-COMPANY", "docstatus": 1, "is_return": 0, "outstanding_amount": outstanding}
                previous = {"taxable": withholding.Decimal("50") if prior_amount != "0" else withholding.Decimal(0),
                            "ISR": withholding.Decimal(prior_amount),
                            "ITBIS": withholding.Decimal("3") if prior_amount != "0" else withholding.Decimal(0)}
                with (patch.object(withholding, "frappe", stub),
                      patch.object(withholding, "lock_purchase_invoice_state", return_value=state),
                      patch.object(withholding, "_posted_invoice_withholdings", return_value=previous)):
                    withholding.prepare_payment_entry_withholdings(payment)
                self.assertEqual(reference.dgii_ir17_withheld_amount, withholding.Decimal(expected))

    def test_missing_or_unsupported_currencies_are_rejected(self):
        invoice = Row(currency="USD", grand_total="118", conversion_rate="60", company_currency="DOP")
        stub = SimpleNamespace(ValidationError=Exception, throw=Mock(side_effect=_validation_error),
                               db=SimpleNamespace(get_value=Mock(return_value=None)))
        with (patch.object(withholding, "frappe", stub), patch.object(withholding, "_", side_effect=lambda text: text)):
            for inv, payment in (
                (invoice, Row()),
                (Row(grand_total="118", conversion_rate="60", company_currency="DOP"), Row(paid_to_account_currency="DOP")),
                (Row(currency="USD", grand_total="118", party_account_currency="USD"), Row(paid_to="Payables")),
                (Row(grand_total="118"), Row()),
            ):
                with self.subTest(invoice=inv, payment=payment):
                    with self.assertRaisesRegex(ValueError, "moneda"):
                        withholding._invoice_total_in_party_currency(inv, payment)
            with self.assertRaisesRegex(ValueError, "moneda"):
                withholding._invoice_total_in_party_currency(invoice, Row(paid_to_account_currency="EUR"))
            invoice["conversion_rate"] = 0
            with self.assertRaisesRegex(ValueError, "moneda"):
                withholding._invoice_total_in_party_currency(invoice, Row(paid_to_account_currency="DOP"))

    def test_missing_invoice_rate_requires_known_identical_company_currency(self):
        native = {
            "ISR": {"taxable": withholding.Decimal("100"), "withheld": withholding.Decimal("15"), "rate": withholding.Decimal("0.15"), "category": "2"},
            "ITBIS": {"taxable": withholding.Decimal("0"), "withheld": withholding.Decimal("0")},
        }
        stub = SimpleNamespace(ValidationError=Exception, throw=Mock(side_effect=_validation_error),
                               db=SimpleNamespace(get_value=Mock(return_value="DOP")))
        with (patch.object(withholding, "frappe", stub), patch.object(withholding, "_", side_effect=lambda text: text),
              patch.object(withholding, "native_withholding_totals", return_value=native)):
            for currency, company_currency, rate in (("USD", "DOP", None), (None, "DOP", None), ("DOP", None, None), ("DOP", "DOP", "-1")):
                with self.subTest(currency=currency, company_currency=company_currency, rate=rate):
                    with self.assertRaisesRegex(ValueError, "tasa de conversión"):
                        withholding._invoice_retention_configuration(Row(currency=currency, company_currency=company_currency, conversion_rate=rate))
            result = withholding._invoice_retention_configuration(Row(currency="DOP", company_currency="DOP"))
            self.assertEqual(result["ISR"], withholding.Decimal("15"))
            result = withholding._invoice_retention_configuration(Row(currency="DOP", company="C"))
            self.assertEqual(result["ISR"], withholding.Decimal("15"))
            stub.db.get_value.assert_called_once_with("Company", "C", "default_currency")

    def test_partial_payment_rejects_missing_party_currency_instead_of_prorating(self):
        reference = Row(reference_doctype="Purchase Invoice", reference_name="PI-001", allocated_amount="3540")
        invoice = self._invoice()
        invoice.update(currency="USD", company_currency="DOP", conversion_rate="60", grand_total="118", outstanding_amount="7080")
        invoice.tax_withholding_entries[0].update(taxable_amount="6000", withholding_amount="900")
        invoice.tax_withholding_entries[1].update(taxable_amount="6000", withholding_amount="360")
        payment = self._payment(reference)
        payment["paid_to_account_currency"] = None
        categories = {
            "ISR category": Row(dgii_withholding_type="ISR", dgii_ir17_retention_category="2 - Honorarios por servicios independientes"),
            "ITBIS category": Row(dgii_withholding_type="ITBIS"),
        }
        stub = SimpleNamespace(ValidationError=Exception, get_doc=Mock(return_value=invoice),
                               get_cached_doc=Mock(side_effect=lambda doctype, name: categories[name]),
                               throw=Mock(side_effect=_validation_error))
        previous = {kind: withholding.Decimal(0) for kind in ("taxable", "ISR", "ITBIS")}
        with (patch.object(withholding, "frappe", stub), patch.object(withholding, "_", side_effect=lambda text: text),
              patch.object(withholding, "_validate_purchase_invoice_allocations"),
              patch.object(withholding, "_posted_invoice_withholdings", return_value=previous)):
            with self.assertRaisesRegex(ValueError, "moneda.*PI-001"):
                withholding.prepare_payment_entry_withholdings(payment)
        self.assertNotIn("dgii_ir17_withheld_amount", reference)

    def test_base_invoice_with_base_party_and_foreign_bank_uses_invoice_total(self):
        invoice = Row(currency="DOP", party_account_currency="DOP", grand_total="7080", conversion_rate="1")
        payment = Row(paid_to_account_currency="DOP", paid_from_account_currency="USD")
        with patch.object(withholding, "frappe", SimpleNamespace()):
            self.assertEqual(withholding._invoice_total_in_party_currency(invoice, payment), withholding.Decimal("7080"))

    def test_invoice_without_native_withholding_does_not_require_currency_conversion(self):
        reference = Row(reference_doctype="Purchase Invoice", reference_name="PI-001", allocated_amount="100")
        invoice = self._invoice()
        invoice.update(currency="USD", company_currency="DOP", tax_withholding_entries=[])
        doc = self._payment(reference)
        doc["paid_to_account_currency"] = "EUR"
        stub = SimpleNamespace(ValidationError=Exception, get_doc=Mock(return_value=invoice),
                               throw=Mock(side_effect=ValueError("unexpected conversion")))
        previous = {"taxable": withholding.Decimal(0), "ISR": withholding.Decimal(0), "ITBIS": withholding.Decimal(0)}
        with (patch.object(withholding, "frappe", stub),
              patch.object(withholding, "_validate_purchase_invoice_allocations"),
              patch.object(withholding, "_posted_invoice_withholdings", return_value=previous)):
            withholding.prepare_payment_entry_withholdings(doc)
        self.assertEqual(reference.dgii_ir17_withheld_amount, withholding.Decimal("0.00"))
        stub.throw.assert_not_called()

    def test_foreign_invoice_with_base_party_account_prorates_partial_and_final_payments(self):
        for allocation, outstanding, previous, expected in (
            ("3540", "7080", ("0", "0", "0"), ("50.00", "7.50", "3.00")),
            ("3540", "3540", ("50", "7.50", "3"), ("50.00", "7.50", "3.00")),
            ("4720", "4720", ("33.33", "5.00", "2.00"), ("66.67", "10.00", "4.00")),
            ("7080", "7080", ("0", "0", "0"), ("100.00", "15.00", "6.00")),
        ):
            with self.subTest(allocation=allocation, outstanding=outstanding):
                reference = Row(reference_doctype="Purchase Invoice", reference_name="PI-001", allocated_amount=allocation)
                doc = self._payment(reference)
                doc["paid_to_account_currency"] = "DOP"
                invoice = self._invoice()
                invoice.update(currency="USD", party_account_currency="DOP", company_currency="DOP", conversion_rate="60",
                               grand_total="118", base_grand_total="7080", outstanding_amount=outstanding)
                invoice.tax_withholding_entries[0].update(taxable_amount="6000", withholding_amount="900")
                invoice.tax_withholding_entries[1].update(taxable_amount="6000", withholding_amount="360")
                categories = {
                    "ISR category": Row(dgii_withholding_type="ISR", dgii_ir17_retention_category="2 - Honorarios por servicios independientes"),
                    "ITBIS category": Row(dgii_withholding_type="ITBIS"),
                }
                frappe_stub = SimpleNamespace(ValidationError=Exception, get_doc=Mock(return_value=invoice),
                                               get_cached_doc=Mock(side_effect=lambda doctype, name: categories[name]))
                prior = dict(zip(("taxable", "ISR", "ITBIS"), map(withholding.Decimal, previous)))
                with (patch.object(withholding, "frappe", frappe_stub),
                      patch.object(withholding, "_validate_purchase_invoice_allocations"),
                      patch.object(withholding, "_posted_invoice_withholdings", return_value=prior)):
                    withholding.prepare_payment_entry_withholdings(doc)
                self.assertEqual((reference.dgii_ir17_taxable_amount, reference.dgii_ir17_withheld_amount,
                                  reference.dgii_itbis_withheld_amount), tuple(map(withholding.Decimal, expected)))

    def test_foreign_invoice_and_party_account_ignore_base_bank_account_for_proration(self):
        reference = Row(reference_doctype="Purchase Invoice", reference_name="PI-001", allocated_amount="59")
        doc = self._payment(reference)
        doc.update(paid_from_account_currency="DOP", paid_to_account_currency="USD")
        invoice = self._invoice()
        invoice.update(currency="USD", party_account_currency="USD", company_currency="DOP", conversion_rate="60",
                       grand_total="118", outstanding_amount="118")
        invoice.tax_withholding_entries[0].update(taxable_amount="6000", withholding_amount="900")
        invoice.tax_withholding_entries[1].update(taxable_amount="6000", withholding_amount="360")
        categories = {
            "ISR category": Row(dgii_withholding_type="ISR", dgii_ir17_retention_category="2 - Honorarios por servicios independientes"),
            "ITBIS category": Row(dgii_withholding_type="ITBIS"),
        }
        frappe_stub = SimpleNamespace(ValidationError=Exception, get_doc=Mock(return_value=invoice),
                                       get_cached_doc=Mock(side_effect=lambda doctype, name: categories[name]))
        with (patch.object(withholding, "frappe", frappe_stub),
              patch.object(withholding, "_validate_purchase_invoice_allocations"),
              patch.object(withholding, "_posted_invoice_withholdings", return_value={"taxable": withholding.Decimal(0), "ISR": withholding.Decimal(0), "ITBIS": withholding.Decimal(0)})):
            withholding.prepare_payment_entry_withholdings(doc)
        self.assertEqual(reference.dgii_ir17_taxable_amount, withholding.Decimal("50.00"))
        self.assertEqual(reference.dgii_ir17_withheld_amount, withholding.Decimal("7.50"))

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