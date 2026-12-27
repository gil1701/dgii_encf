import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import dgii_encf.dgii_fiscal_reports.payment_entries as pe_module
import dgii_encf.dgii_fiscal_reports.payment_withholding as withholding_module
from dgii_encf.dgii_fiscal_reports.reporting import summarize_payment_entries


class AttrDict(dict):
    __getattr__ = dict.get


def _validation_error(message, *args):
    raise ValueError(message)


class PaymentEntryFiscalReportingTests(unittest.TestCase):
    def test_mode_payment_mapping_ignores_legacy_posnext_field(self):
        get_all = Mock(
            return_value=[
                AttrDict(
                    name="Cash",
                    dgii_encf_payment_method="",
                    posnext_dgii_payment_method="Efectivo",
                )
            ]
        )
        frappe_stub = SimpleNamespace(
            get_all=get_all,
            get_meta=Mock(return_value=SimpleNamespace(has_field=lambda fieldname: True)),
        )

        result = pe_module.get_dgii_payment_methods_for_modes(["Cash"], frappe_stub)

        self.assertEqual(result, {"Cash": ""})
        self.assertEqual(
            get_all.call_args.kwargs["fields"],
            ["name", "dgii_encf_payment_method"],
        )

    def test_reporting_rejects_reference_rates_incompatible_with_native_currencies(self):
        for doctype, payment_type, currency_field in (
            ("Purchase Invoice", "Pay", "paid_to_account_currency"),
            ("Sales Invoice", "Receive", "paid_from_account_currency"),
        ):
            for invoice_currency, party_currency, invoice_rate, reference_rate in (
                ("USD", "DOP", "60", "60"),
                ("USD", "USD", "60", "1"),
                ("USD", "USD", "60", "60.000001"),
                ("DOP", "USD", "1", "1"),
                ("USD", "EUR", "60", "60"),
            ):
                with self.subTest(doctype=doctype, invoice=invoice_currency, party=party_currency):
                    reference = AttrDict(parent="PE-1", reference_name="INV-1", allocated_amount="59", exchange_rate=reference_rate)
                    entry = AttrDict(name="PE-1", payment_type=payment_type, posting_date="2026-01-01", mode_of_payment="Bank", **{currency_field: party_currency})
                    invoice = AttrDict(name="INV-1", currency=invoice_currency, party_account_currency=party_currency, conversion_rate=invoice_rate)
                    responses = ([[]] if doctype == "Sales Invoice" else []) + [[reference], [entry], [AttrDict(name="Bank", dgii_encf_payment_method="Transferencia")], [invoice]]
                    stub = SimpleNamespace(get_all=Mock(side_effect=responses), db=SimpleNamespace(get_value=Mock(return_value="DOP")), get_meta=Mock(return_value=SimpleNamespace(has_field=lambda fieldname: True)), ValidationError=Exception, throw=Mock(side_effect=_validation_error))
                    with (patch.object(pe_module, "frappe", stub), patch.object(pe_module, "_", side_effect=lambda text: text)):
                        with self.assertRaisesRegex(ValueError, "PE-1.*INV-1"):
                            pe_module.get_invoice_payment_entries("C", doctype, {"INV-1": invoice_rate})

    def test_purchase_period_validates_actual_currency_and_historical_rate(self):
        for party_currency, allocation, rate, invoice_rate, valid in (
            ("DOP", "3540", "1", "60", True),
            ("USD", "59", "60", "60", True),
            ("USD", "59", "1", "60", False),
            ("USD", "59", "60", None, False),
            (None, "59", "60", "60", False),
        ):
            with self.subTest(party_currency=party_currency, rate=rate, invoice_rate=invoice_rate):
                payments = [AttrDict(name="PE-1", payment_type="Pay", paid_to_account_currency=party_currency,
                                     posting_date="2026-01-01", mode_of_payment="Bank")]
                references = [AttrDict(parent="PE-1", reference_name="PI-1", allocated_amount=allocation, exchange_rate=rate)]
                invoices = [AttrDict(name="PI-1", currency="USD", party_account_currency=party_currency, conversion_rate=invoice_rate)]
                stub = SimpleNamespace(
                    get_all=Mock(side_effect=[payments, [AttrDict(name="Bank", dgii_encf_payment_method="Transferencia")], references, invoices]),
                    db=SimpleNamespace(get_value=Mock(return_value="DOP")),
                    get_meta=Mock(return_value=SimpleNamespace(has_field=lambda fieldname: True)),
                    ValidationError=Exception, throw=Mock(side_effect=_validation_error),
                )
                with patch.object(pe_module, "_", side_effect=lambda text: text):
                    if valid:
                        result = pe_module.get_purchase_invoice_payment_entries_for_period("C", "2026-01-01", "2026-01-31", stub)
                        self.assertEqual(pe_module.Decimal(result["PI-1"][0]["amount"]), pe_module.Decimal("3540"))
                    else:
                        with self.assertRaisesRegex(ValueError, "PE-1.*PI-1"):
                            pe_module.get_purchase_invoice_payment_entries_for_period("C", "2026-01-01", "2026-01-31", stub)

    def test_outstanding_currency_validation_requires_matching_currency_or_same_account(self):
        stub = SimpleNamespace(ValidationError=Exception, throw=Mock(side_effect=_validation_error),
                               db=SimpleNamespace(get_value=Mock(return_value="DOP")))
        with patch.object(pe_module, "_", side_effect=lambda text: text):
            pe_module.validate_purchase_outstanding_currency(AttrDict(paid_to="A"), AttrDict(credit_to="A"), "PI-1", stub)
            pe_module.validate_purchase_outstanding_currency(AttrDict(paid_to="A"), AttrDict(credit_to="B"), "PI-1", stub)
            for payment, invoice in (
                (AttrDict(paid_to_account_currency="USD"), AttrDict(party_account_currency="DOP")),
                (AttrDict(paid_to="A", paid_to_account_currency="USD"), AttrDict(credit_to="A", party_account_currency="DOP")),
                (AttrDict(paid_to="A", paid_to_account_currency="USD"), AttrDict(credit_to="A")),
                (AttrDict(), AttrDict(party_account_currency="DOP")),
                (AttrDict(paid_to_account_currency="DOP"), AttrDict()),
            ):
                with self.assertRaisesRegex(ValueError, "moneda.*PI-1"):
                    pe_module.validate_purchase_outstanding_currency(payment, invoice, "PI-1", stub)

    def test_invoice_allocations_are_filtered_by_posted_parent_and_direction(self):
        references = [
            SimpleNamespace(parent="PE-001", reference_name="SINV-001", allocated_amount="40.00", exchange_rate="2.5"),
        ]
        entries = [
            SimpleNamespace(
                name="PE-001",
                payment_type="Receive",
                posting_date="2025-01-20",
                mode_of_payment="Bank transfer",
                paid_from_account_currency="USD",
            )
        ]
        mode_of_payment = [
            AttrDict(name="Bank transfer", dgii_encf_payment_method="Transferencia")
        ]
        get_all = Mock(side_effect=[[], references, entries, mode_of_payment, [AttrDict(name="SINV-001", currency="USD", party_account_currency="USD", conversion_rate="2.5")]])
        frappe_stub = SimpleNamespace(
            get_all=get_all,
            db=SimpleNamespace(get_value=Mock(return_value="DOP")),
            get_meta=Mock(return_value=SimpleNamespace(has_field=lambda fieldname: True)),
        )
        with patch.object(pe_module, "frappe", frappe_stub):
            result = pe_module.get_invoice_payment_entries(
                "TEST-COMPANY", "Sales Invoice", {"SINV-001": "2.5"}, payment_date_to="2025-01-31"
            )

        self.assertEqual(result["SINV-001"][0]["payment_method"], "Transferencia")
        self.assertEqual(result["SINV-001"][0]["amount"], "100.000")
        self.assertEqual(result["SINV-001"][0]["posting_date"], "2025-01-20")
        self.assertEqual(get_all.call_args_list[2].kwargs["filters"]["payment_type"], "Receive")
        self.assertEqual(get_all.call_args_list[2].kwargs["filters"]["docstatus"], 1)
        self.assertEqual(get_all.call_args_list[2].kwargs["filters"]["posting_date"], ["<=", "2025-01-31"])
        self.assertEqual(get_all.call_args_list[3].args[0], "Mode of Payment")

    def test_sales_withholdings_use_explicit_posted_receive_reference_amounts(self):
        payments = [AttrDict(name="PE-RECEIVE-1", posting_date="2025-02-20")]
        references = [
            AttrDict(
                parent="PE-RECEIVE-1",
                reference_name="SINV-OLD",
                dgii_607_itbis_withheld_amount="2.50",
                dgii_607_isr_withheld_amount="4.00",
            ),
            AttrDict(
                parent="PE-RECEIVE-1",
                reference_name="SINV-NO-WITHHOLDING",
                dgii_607_itbis_withheld_amount="0.00",
                dgii_607_isr_withheld_amount="0.00",
            ),
        ]
        invoices = [AttrDict(name="SINV-OLD", conversion_rate="1.5")]
        get_all = Mock(side_effect=[payments, references, invoices])
        frappe_stub = SimpleNamespace(
            get_all=get_all,
            get_meta=Mock(return_value=SimpleNamespace(has_field=lambda fieldname: True)),
            throw=Mock(side_effect=ValueError),
            ValidationError=ValueError,
        )

        with patch.object(pe_module, "frappe", frappe_stub):
            result = pe_module.get_sales_invoice_withholding_entries_for_period(
                "TEST-COMPANY", "2025-02-01", "2025-02-28"
            )

        self.assertEqual(
            result,
            {
                "SINV-OLD": [
                    {
                        "payment_entry": "PE-RECEIVE-1",
                        "posting_date": "2025-02-20",
                        "itbis_withheld_amount": "3.750",
                        "isr_withheld_amount": "6.000",
                    }
                ]
            },
        )
        payment_filters = get_all.call_args_list[0].kwargs["filters"]
        self.assertEqual(payment_filters["payment_type"], "Receive")
        self.assertEqual(payment_filters["posting_date"], ["between", ["2025-02-01", "2025-02-28"]])
        self.assertEqual(get_all.call_args_list[1].kwargs["filters"]["reference_doctype"], "Sales Invoice")

    def test_sales_withholding_reference_rejects_negative_or_non_sales_values(self):
        for payment_type, reference_doctype, values in (
            ("Receive", "Sales Invoice", {"dgii_607_itbis_withheld_amount": "-1.00"}),
            ("Pay", "Sales Invoice", {"dgii_607_isr_withheld_amount": "1.00"}),
            ("Receive", "Purchase Invoice", {"dgii_607_itbis_withheld_amount": "1.00"}),
        ):
            with self.subTest(payment_type=payment_type, reference_doctype=reference_doctype):
                doc = AttrDict(
                    payment_type=payment_type,
                    references=[AttrDict(reference_doctype=reference_doctype, **values)],
                )
                with (
                    patch.object(pe_module, "_", side_effect=lambda text: text),
                    patch.object(pe_module.frappe, "throw", side_effect=ValueError("invalid sales withholding")),
                ):
                    with self.assertRaisesRegex(ValueError, "invalid sales withholding"):
                        pe_module.validate_payment_entry_607_withholdings(doc)

    def test_sales_withholding_reference_accepts_nonnegative_receive_amounts(self):
        doc = AttrDict(
            payment_type="Receive",
            references=[
                AttrDict(
                    reference_doctype="Sales Invoice",
                    dgii_607_itbis_withheld_amount="10.00",
                    dgii_607_isr_withheld_amount="0.00",
                )
            ],
        )

        pe_module.validate_payment_entry_607_withholdings(doc)

    def test_posted_pos_invoice_payment_uses_base_amount_and_is_grouped_once(self):
        pos_invoice = AttrDict(name="POS-SINV-001", posting_date="2025-01-20")
        payment = AttrDict(
            parent="POS-SINV-001",
            amount="100.00",
            base_amount="100.00",
            dgii_encf_payment_method="Efectivo",
            idx=1,
        )
        get_all = Mock(side_effect=[[pos_invoice], [payment], []])
        frappe_stub = SimpleNamespace(
            get_all=get_all,
            get_meta=Mock(return_value=SimpleNamespace(has_field=lambda fieldname: True)),
        )

        with patch.object(pe_module, "frappe", frappe_stub):
            result = pe_module.get_invoice_payment_entries(
                "TEST-COMPANY", "Sales Invoice", {"POS-SINV-001": "1"}
            )

        self.assertEqual(
            result,
            {
                "POS-SINV-001": [
                    {"payment_method": "Efectivo", "amount": "100.00", "posting_date": "2025-01-20"}
                ]
            },
        )
        invoice_filters = get_all.call_args_list[0].kwargs["filters"]
        self.assertEqual(invoice_filters["company"], "TEST-COMPANY")
        self.assertEqual(invoice_filters["docstatus"], 1)
        self.assertEqual(invoice_filters["is_pos"], 1)
        self.assertEqual(get_all.call_args_list[1].kwargs["filters"]["parentfield"], "payments")

    def test_posted_pos_payment_ignores_legacy_snapshot_field(self):
        pos_invoice = AttrDict(name="POS-SINV-LEGACY", posting_date="2025-01-20")
        payment = AttrDict(
            parent="POS-SINV-LEGACY",
            amount="40.00",
            base_amount="40.00",
            dgii_encf_payment_method="",
            dgii_payment_method="Efectivo",
            idx=1,
        )
        get_all = Mock(side_effect=[[pos_invoice], [payment], []])
        frappe_stub = SimpleNamespace(
            get_all=get_all,
            get_meta=Mock(
                return_value=SimpleNamespace(
                    has_field=lambda fieldname: fieldname == "dgii_encf_payment_method"
                )
            ),
        )

        with patch.object(pe_module, "frappe", frappe_stub):
            result = pe_module.get_invoice_payment_entries(
                "TEST-COMPANY", "Sales Invoice", {"POS-SINV-LEGACY": "1"}
            )

        self.assertEqual(result["POS-SINV-LEGACY"][0]["payment_method"], "")
        self.assertEqual(
            get_all.call_args_list[1].kwargs["fields"],
            ["parent", "amount", "base_amount", "idx", "dgii_encf_payment_method"],
        )

    def test_pos_initial_and_later_payment_entry_rows_reconcile_without_duplication(self):
        pos_invoice = AttrDict(name="POS-SINV-002", posting_date="2025-01-20")
        initial_payments = [
            AttrDict(
                parent="POS-SINV-002",
                amount="80.00",
                base_amount="100.00",
                dgii_encf_payment_method="Efectivo",
                idx=1,
            ),
            AttrDict(
                parent="POS-SINV-002",
                amount="25.00",
                base_amount=None,
                dgii_encf_payment_method="Tarjeta de crédito",
                idx=2,
            ),
        ]
        references = [
            AttrDict(parent="PE-002", reference_name="POS-SINV-002", allocated_amount="10.00", exchange_rate="2")
        ]
        entries = [
            AttrDict(
                name="PE-002",
                payment_type="Receive",
                posting_date="2025-01-21",
                mode_of_payment="Bank transfer",
                paid_from_account_currency="USD",
            )
        ]
        mode_of_payment = [
            AttrDict(name="Bank transfer", dgii_encf_payment_method="Transferencia")
        ]
        get_all = Mock(side_effect=[[pos_invoice], initial_payments, references, entries, mode_of_payment, [AttrDict(name="POS-SINV-002", currency="USD", party_account_currency="USD", conversion_rate="2")]])
        frappe_stub = SimpleNamespace(
            get_all=get_all,
            db=SimpleNamespace(get_value=Mock(return_value="DOP")),
            get_meta=Mock(return_value=SimpleNamespace(has_field=lambda fieldname: True)),
        )

        with patch.object(pe_module, "frappe", frappe_stub):
            result = pe_module.get_invoice_payment_entries(
                "TEST-COMPANY", "Sales Invoice", {"POS-SINV-002": "2"}
            )

        payments = result["POS-SINV-002"]
        self.assertEqual(len(payments), 3)
        summary = summarize_payment_entries(payments, "200.00", outstanding_total="30.00")
        self.assertEqual(summary["cash_amount"], 100)
        self.assertEqual(summary["card_amount"], 50)
        self.assertEqual(summary["bank_amount"], 20)
        self.assertEqual(summary["credit_amount"], 30)
        self.assertEqual(summary["unclassified_amount"], 0)

    def test_missing_pos_classification_is_unclassified_not_inferred(self):
        pos_invoice = AttrDict(name="POS-SINV-003", posting_date="2025-01-20")
        payment = AttrDict(parent="POS-SINV-003", amount="40.00", base_amount="40.00", idx=1)
        get_all = Mock(side_effect=[[pos_invoice], [payment], []])
        frappe_stub = SimpleNamespace(
            get_all=get_all,
            get_meta=Mock(return_value=SimpleNamespace(has_field=lambda fieldname: False)),
        )

        with patch.object(pe_module, "frappe", frappe_stub):
            result = pe_module.get_invoice_payment_entries(
                "TEST-COMPANY", "Sales Invoice", {"POS-SINV-003": "1"}
            )

        summary = summarize_payment_entries(result["POS-SINV-003"], "100.00", outstanding_total="60.00")
        self.assertEqual(summary["unclassified_amount"], 40)
        self.assertEqual(summary["cash_amount"], 0)
        self.assertEqual(summary["credit_amount"], 60)
        self.assertEqual(summary["payment_method"], "")
        queried_fields = get_all.call_args_list[1].kwargs["fields"]
        self.assertNotIn("dgii_encf_payment_method", queried_fields)

    def test_pos_invoice_without_payment_rows_does_not_invent_a_method(self):
        pos_invoice = AttrDict(name="POS-SINV-004", posting_date="2025-01-20")
        get_all = Mock(side_effect=[[pos_invoice], [], []])
        frappe_stub = SimpleNamespace(
            get_all=get_all,
            get_meta=Mock(return_value=SimpleNamespace(has_field=lambda fieldname: True)),
        )

        with patch.object(pe_module, "frappe", frappe_stub):
            result = pe_module.get_invoice_payment_entries(
                "TEST-COMPANY", "Sales Invoice", {"POS-SINV-004": "1"}
            )

        self.assertEqual(result, {})
        summary = summarize_payment_entries([], "100.00", outstanding_total="100.00")
        self.assertEqual(summary["cash_amount"], 0)
        self.assertEqual(summary["credit_amount"], 100)

    def test_unposted_or_non_pos_sales_invoices_are_not_read_as_pos_payments(self):
        get_all = Mock(side_effect=[[], []])
        frappe_stub = SimpleNamespace(
            get_all=get_all,
            get_meta=Mock(return_value=SimpleNamespace(has_field=lambda fieldname: True)),
        )

        with patch.object(pe_module, "frappe", frappe_stub):
            result = pe_module.get_invoice_payment_entries(
                "TEST-COMPANY", "Sales Invoice", {"SINV-DRAFT-OR-CANCELLED": "1"}
            )

        self.assertEqual(result, {})
        self.assertEqual(get_all.call_count, 2)
        self.assertEqual(get_all.call_args_list[0].kwargs["filters"]["docstatus"], 1)
        self.assertEqual(get_all.call_args_list[0].kwargs["filters"]["is_pos"], 1)
        self.assertEqual(get_all.call_args_list[1].kwargs["filters"]["docstatus"], 1)

    def test_purchase_invoice_reader_does_not_query_sales_invoice_payment_rows(self):
        get_all = Mock(return_value=[])
        frappe_stub = SimpleNamespace(get_all=get_all)

        with patch.object(pe_module, "frappe", frappe_stub):
            result = pe_module.get_invoice_payment_entries(
                "TEST-COMPANY", "Purchase Invoice", {"PI-001": "1"}
            )

        self.assertEqual(result, {})
        get_all.assert_called_once()
        self.assertEqual(get_all.call_args.kwargs["filters"]["reference_doctype"], "Purchase Invoice")
        self.assertEqual(get_all.call_args.args[0], "Payment Entry Reference")

    def test_mode_of_payment_without_dgii_mapping_is_not_inferred(self):
        frappe_stub = SimpleNamespace(
            get_meta=Mock(return_value=SimpleNamespace(has_field=lambda fieldname: False)),
            get_all=Mock(),
        )

        result = pe_module.get_dgii_payment_method_for_mode("Cash", frappe_stub)

        self.assertEqual(result, "")
        frappe_stub.get_all.assert_not_called()

    def test_mode_of_payment_uses_only_app_mapping(self):
        get_meta = Mock(return_value=SimpleNamespace(has_field=lambda fieldname: True))
        get_all = Mock(
            return_value=[
                AttrDict(
                    name="Cash",
                    dgii_encf_payment_method="Transferencia",
                    posnext_dgii_payment_method="Efectivo",
                )
            ]
        )
        frappe_stub = SimpleNamespace(get_meta=get_meta, get_all=get_all)

        result = pe_module.get_dgii_payment_method_for_mode("Cash", frappe_stub)

        self.assertEqual(result, "Transferencia")
        self.assertEqual(
            get_all.call_args.kwargs["fields"],
            ["name", "dgii_encf_payment_method"],
        )

        get_all.return_value = [
            AttrDict(name="Cash", dgii_encf_payment_method="", posnext_dgii_payment_method="Efectivo")
        ]
        self.assertEqual(pe_module.get_dgii_payment_method_for_mode("Cash", frappe_stub), "")

    def test_draft_pos_invoice_snapshots_the_configured_mode_classification(self):
        payment = AttrDict(mode_of_payment="Cash", dgii_encf_payment_method="")
        invoice = AttrDict(docstatus=0, is_pos=1, payments=[payment])
        frappe_stub = SimpleNamespace(
            get_meta=Mock(
                return_value=SimpleNamespace(
                    has_field=lambda fieldname: fieldname == "dgii_encf_payment_method"
                )
            ),
            get_all=Mock(
                return_value=[AttrDict(name="Cash", dgii_encf_payment_method="Efectivo")]
            ),
        )

        with patch.object(pe_module, "frappe", frappe_stub):
            pe_module.prepare_sales_invoice_payment_classifications(invoice)

        self.assertEqual(payment.dgii_encf_payment_method, "Efectivo")

    def test_draft_pos_invoice_preserves_an_existing_payment_snapshot(self):
        payment = AttrDict(mode_of_payment="Cash", dgii_encf_payment_method="Tarjeta de crédito")
        invoice = AttrDict(docstatus=0, is_pos=1, payments=[payment])
        frappe_stub = SimpleNamespace(
            get_meta=Mock(
                return_value=SimpleNamespace(
                    has_field=lambda fieldname: fieldname == "dgii_encf_payment_method"
                )
            ),
            get_all=Mock(
                return_value=[AttrDict(name="Cash", dgii_encf_payment_method="Efectivo")]
            ),
        )

        with patch.object(pe_module, "frappe", frappe_stub):
            pe_module.prepare_sales_invoice_payment_classifications(invoice)

        self.assertEqual(payment.dgii_encf_payment_method, "Tarjeta de crédito")

    def test_draft_pos_invoice_sets_snapshot_on_frappe_child_rows(self):
        class ChildRow:
            def __init__(self):
                self.mode_of_payment = "Cash"
                self.dgii_encf_payment_method = ""

            def get(self, fieldname, default=None):
                return getattr(self, fieldname, default)

            def set(self, fieldname, value):
                setattr(self, fieldname, value)

        payment = ChildRow()
        invoice = AttrDict(docstatus=0, is_pos=1, payments=[payment])
        frappe_stub = SimpleNamespace(
            get_meta=Mock(
                return_value=SimpleNamespace(
                    has_field=lambda fieldname: fieldname == "dgii_encf_payment_method"
                )
            ),
            get_all=Mock(return_value=[AttrDict(name="Cash", dgii_encf_payment_method="Efectivo")]),
        )

        with patch.object(pe_module, "frappe", frappe_stub):
            pe_module.prepare_sales_invoice_payment_classifications(invoice)

        self.assertEqual(payment.dgii_encf_payment_method, "Efectivo")

    def test_draft_pos_invoice_does_not_use_an_existing_legacy_snapshot(self):
        payment = AttrDict(
            mode_of_payment="Cash",
            dgii_encf_payment_method="",
            dgii_payment_method="Tarjeta de crédito",
        )
        invoice = AttrDict(docstatus=0, is_pos=1, payments=[payment])
        frappe_stub = SimpleNamespace(
            get_meta=Mock(return_value=SimpleNamespace(has_field=lambda fieldname: True)),
            get_all=Mock(
                return_value=[AttrDict(name="Cash", dgii_encf_payment_method="Efectivo")]
            ),
        )

        with patch.object(pe_module, "frappe", frappe_stub):
            pe_module.prepare_sales_invoice_payment_classifications(invoice)

        self.assertEqual(payment.dgii_encf_payment_method, "Efectivo")

    def test_purchase_payment_reporting_uses_mode_of_payment_dgii_mapping(self):
        payments = [
            AttrDict(name="PE-PI-001", posting_date="2026-12-05", mode_of_payment="Bank transfer", paid_to_account_currency="DOP")
        ]
        mode_mapping = [
            AttrDict(name="Bank transfer", dgii_encf_payment_method="Transferencia")
        ]
        references = [
            AttrDict(parent="PE-PI-001", reference_name="PI-001", allocated_amount="100.00", exchange_rate="1")
        ]
        invoices = [AttrDict(name="PI-001", currency="DOP", party_account_currency="DOP", conversion_rate="1")]
        get_all = Mock(side_effect=[payments, mode_mapping, references, invoices])
        frappe_stub = SimpleNamespace(
            get_all=get_all,
            db=SimpleNamespace(get_value=Mock(return_value="DOP")),
            get_meta=Mock(return_value=SimpleNamespace(has_field=lambda fieldname: True)),
        )

        result = pe_module.get_purchase_invoice_payment_entries_for_period(
            "TEST-COMPANY", "2026-12-01", "2026-12-31", frappe_module=frappe_stub
        )

        self.assertEqual(result["PI-001"][0]["payment_method"], "Transferencia")
        self.assertEqual(get_all.call_args_list[1].args[0], "Mode of Payment")

    def test_purchase_reporting_converts_allocation_at_reference_rate_not_invoice_rate(self):
        payments = [AttrDict(name="PE-1", posting_date="2026-12-05", mode_of_payment="Bank", paid_to_account_currency="DOP")]
        references = [AttrDict(parent="PE-1", reference_name="PI-1", allocated_amount="3540",
                               exchange_rate="1", dgii_actual_withholdings_confirmed=1,
                               dgii_ir17_actual_taxable_amount="50",
                               dgii_ir17_actual_withheld_amount="7.50", dgii_itbis_actual_withheld_amount="3")]
        invoices = [AttrDict(name="PI-1", currency="USD", party_account_currency="DOP", conversion_rate="60")]
        stub = SimpleNamespace(get_all=Mock(side_effect=[payments, [AttrDict(name="Bank", dgii_encf_payment_method="Transferencia")], references, invoices]),
                               db=SimpleNamespace(get_value=Mock(return_value="DOP")),
                               get_meta=Mock(return_value=SimpleNamespace(has_field=lambda fieldname: True)))
        result = pe_module.get_purchase_invoice_payment_entries_for_period("C", "2026-12-01", "2026-12-31", stub)["PI-1"][0]
        self.assertEqual(pe_module.Decimal(result["amount"]), pe_module.Decimal("3540"))
        self.assertEqual(pe_module.Decimal(result["taxable_amount"]), pe_module.Decimal("3000"))
        self.assertEqual(pe_module.Decimal(result["isr_withheld_amount"]), pe_module.Decimal("450"))
        self.assertEqual(pe_module.Decimal(result["itbis_withheld_amount"]), pe_module.Decimal("180"))
        self.assertIn("exchange_rate", stub.get_all.call_args_list[2].kwargs["fields"])

    def test_purchase_reporting_uses_only_confirmed_actual_withholdings_per_payment(self):
        payments = [
            AttrDict(name="PE-1", posting_date="2026-12-05", mode_of_payment="Bank", paid_to_account_currency="DOP"),
            AttrDict(name="PE-2", posting_date="2026-12-18", mode_of_payment="Bank", paid_to_account_currency="DOP"),
        ]
        references = [
            AttrDict(
                parent="PE-1",
                reference_name="PI-1",
                allocated_amount="3540.00",
                exchange_rate="1",
                dgii_actual_withholdings_confirmed=1,
                dgii_ir17_actual_taxable_amount="100.00",
                dgii_ir17_actual_withheld_amount="15.00",
                dgii_itbis_actual_withheld_amount="6.00",
                dgii_ir17_retention_category="2 - Honorarios por servicios independientes",
                dgii_ir17_rate="15.00",
            ),
            AttrDict(
                parent="PE-2",
                reference_name="PI-1",
                allocated_amount="3540.00",
                exchange_rate="1",
                dgii_actual_withholdings_confirmed=0,
                dgii_ir17_actual_taxable_amount="100.00",
                dgii_ir17_actual_withheld_amount="15.00",
                dgii_itbis_actual_withheld_amount="6.00",
            ),
        ]
        invoices = [AttrDict(name="PI-1", currency="USD", party_account_currency="DOP", conversion_rate="60")]
        stub = SimpleNamespace(
            get_all=Mock(
                side_effect=[
                    payments,
                    [AttrDict(name="Bank", dgii_encf_payment_method="Transferencia")],
                    references,
                    invoices,
                ]
            ),
            db=SimpleNamespace(get_value=Mock(return_value="DOP")),
            get_meta=Mock(return_value=SimpleNamespace(has_field=lambda fieldname: True)),
        )

        result = pe_module.get_purchase_invoice_payment_entries_for_period(
            "C", "2026-12-01", "2026-12-31", stub
        )["PI-1"]

        self.assertEqual(len(result), 2)
        self.assertEqual(pe_module.Decimal(result[0]["taxable_amount"]), pe_module.Decimal("6000.00"))
        self.assertEqual(pe_module.Decimal(result[0]["isr_withheld_amount"]), pe_module.Decimal("900.00"))
        self.assertEqual(pe_module.Decimal(result[0]["itbis_withheld_amount"]), pe_module.Decimal("360.00"))
        self.assertEqual(pe_module.Decimal(result[1]["isr_withheld_amount"]), pe_module.Decimal("0.00"))
        self.assertEqual(pe_module.Decimal(result[1]["itbis_withheld_amount"]), pe_module.Decimal("0.00"))

    def test_purchase_reporting_uses_invoice_snapshots_when_no_actual_override_is_confirmed(self):
        payments = [AttrDict(name="PE-1", posting_date="2026-12-05", mode_of_payment="Bank", paid_to_account_currency="DOP")]
        references = [
            AttrDict(
                parent="PE-1",
                reference_name="PI-1",
                allocated_amount="8450.70",
                exchange_rate="1",
                dgii_actual_withholdings_confirmed=0,
                dgii_ir17_actual_taxable_amount="0.00",
                dgii_ir17_actual_withheld_amount="0.00",
                dgii_itbis_actual_withheld_amount="0.00",
                dgii_ir17_retention_category="2 - Honorarios por servicios independientes",
                dgii_ir17_taxable_amount="9942.00",
                dgii_ir17_withheld_amount="1491.30",
                dgii_itbis_withheld_amount="1789.56",
                dgii_ir17_rate="15.00",
            )
        ]
        invoices = [AttrDict(name="PI-1", currency="DOP", party_account_currency="DOP", conversion_rate="1")]
        stub = SimpleNamespace(
            get_all=Mock(side_effect=[
                payments,
                [AttrDict(name="Bank", dgii_encf_payment_method="Transferencia")],
                references,
                invoices,
            ]),
            db=SimpleNamespace(get_value=Mock(return_value="DOP")),
            get_meta=Mock(return_value=SimpleNamespace(has_field=lambda fieldname: True)),
        )

        result = pe_module.get_purchase_invoice_payment_entries_for_period(
            "C", "2026-12-01", "2026-12-31", stub
        )["PI-1"][0]

        self.assertEqual(pe_module.Decimal(result["taxable_amount"]), pe_module.Decimal("9942.00"))
        self.assertEqual(pe_module.Decimal(result["isr_withheld_amount"]), pe_module.Decimal("1491.30"))
        self.assertEqual(pe_module.Decimal(result["itbis_withheld_amount"]), pe_module.Decimal("1789.56"))

    def test_invoice_payment_reporting_uses_reference_exchange_rate_in_both_directions(self):
        for doctype, payment_type in (("Purchase Invoice", "Pay"), ("Sales Invoice", "Receive")):
            for allocation, reference_rate, expected in (("3540", "1", "3540"), ("59", "60", "3540")):
                with self.subTest(doctype=doctype, rate=reference_rate):
                    references = [AttrDict(parent="PE-1", reference_name="INV-1", allocated_amount=allocation, exchange_rate=reference_rate)]
                    party_currency = "DOP" if reference_rate == "1" else "USD"
                    entries = [AttrDict(name="PE-1", payment_type=payment_type, posting_date="2026-12-05", mode_of_payment="Bank", paid_from_account_currency=party_currency, paid_to_account_currency=party_currency)]
                    invoices = [AttrDict(name="INV-1", currency="USD", party_account_currency=party_currency, conversion_rate="60")]
                    responses = ([[]] if doctype == "Sales Invoice" else []) + [references, entries, [AttrDict(name="Bank", dgii_encf_payment_method="Transferencia")], invoices]
                    stub = SimpleNamespace(get_all=Mock(side_effect=responses), db=SimpleNamespace(get_value=Mock(return_value="DOP")), get_meta=Mock(return_value=SimpleNamespace(has_field=lambda fieldname: True)))
                    with patch.object(pe_module, "frappe", stub):
                        result = pe_module.get_invoice_payment_entries("C", doctype, {"INV-1": "60"})
                    self.assertEqual(pe_module.Decimal(result["INV-1"][0]["amount"]), pe_module.Decimal(expected))

    def test_missing_reference_exchange_rate_never_assumes_invoice_currency(self):
        for doctype, payment_type in (("Purchase Invoice", "Pay"), ("Sales Invoice", "Receive")):
            for rate in (None, "0", "-1"):
                for invoice_rate in (None, "1", "60"):
                    with self.subTest(doctype=doctype, rate=rate, invoice_rate=invoice_rate):
                        references = [AttrDict(parent="PE-1", reference_name="PI-1", allocated_amount="59", exchange_rate=rate)]
                        entries = [AttrDict(name="PE-1", payment_type=payment_type, posting_date="2026-12-05", mode_of_payment="Bank")]
                        responses = ([[]] if doctype == "Sales Invoice" else []) + [references, entries, [AttrDict(name="Bank", dgii_encf_payment_method="Transferencia")], []]
                        stub = SimpleNamespace(get_all=Mock(side_effect=responses),
                                               db=SimpleNamespace(get_value=Mock(return_value="DOP")),
                                               get_meta=Mock(return_value=SimpleNamespace(has_field=lambda fieldname: True)),
                                               ValidationError=Exception, throw=Mock(side_effect=_validation_error))
                        with (patch.object(pe_module, "frappe", stub), patch.object(pe_module, "_", side_effect=lambda text: text)):
                            with self.assertRaisesRegex(ValueError, "PE-1.*PI-1.*tasa"):
                                pe_module.get_invoice_payment_entries("C", doctype, {"PI-1": invoice_rate})

    def test_zero_allocation_needs_no_exchange_rate(self):
        reference = AttrDict(allocated_amount="0", exchange_rate=None)
        self.assertEqual(pe_module._allocation_in_company_currency(reference), pe_module.Decimal("0"))

    def test_purchase_period_requires_reference_rate_even_with_invoice_rate(self):
        payments = [AttrDict(name="PE-1", posting_date="2026-12-05", mode_of_payment="Bank")]
        references = [AttrDict(parent="PE-1", reference_name="PI-1", allocated_amount="3540", exchange_rate=None)]
        stub = SimpleNamespace(get_all=Mock(side_effect=[payments, [AttrDict(name="Bank", dgii_encf_payment_method="Transferencia")], references, [AttrDict(name="PI-1", conversion_rate="60")]]),
                               db=SimpleNamespace(get_value=Mock(return_value="DOP")),
                               get_meta=Mock(return_value=SimpleNamespace(has_field=lambda fieldname: True)), ValidationError=Exception,
                               throw=Mock(side_effect=_validation_error))
        with patch.object(pe_module, "_", side_effect=lambda text: text):
            with self.assertRaisesRegex(ValueError, "PE-1.*PI-1.*tasa"):
                pe_module.get_purchase_invoice_payment_entries_for_period("C", "2026-12-01", "2026-12-31", stub)

    def test_purchase_period_zero_withholding_does_not_need_invoice_rate(self):
        payments = [AttrDict(name="PE-1", posting_date="2026-12-05", mode_of_payment="Bank", paid_to_account_currency="DOP")]
        references = [AttrDict(parent="PE-1", reference_name="PI-1", allocated_amount="3540", exchange_rate="1")]
        stub = SimpleNamespace(get_all=Mock(side_effect=[payments, [AttrDict(name="Bank", dgii_encf_payment_method="Transferencia")], references, [AttrDict(name="PI-1", currency="USD", party_account_currency="DOP", conversion_rate=None)]]),
                               db=SimpleNamespace(get_value=Mock(return_value="DOP")),
                               get_meta=Mock(return_value=SimpleNamespace(has_field=lambda fieldname: True)))
        result = pe_module.get_purchase_invoice_payment_entries_for_period("C", "2026-12-01", "2026-12-31", stub)["PI-1"][0]
        self.assertEqual(pe_module.Decimal(result["amount"]), pe_module.Decimal("3540"))
        self.assertEqual(pe_module.Decimal(result["isr_withheld_amount"]), pe_module.Decimal("0"))

    def test_missing_invoice_rate_does_not_silently_convert_reported_withholding(self):
        payments = [AttrDict(name="PE-1", posting_date="2026-12-05", mode_of_payment="Bank")]
        references = [AttrDict(parent="PE-1", reference_name="PI-1", allocated_amount="3540", exchange_rate="1",
                               dgii_actual_withholdings_confirmed=1, dgii_ir17_actual_withheld_amount="15")]
        for rate in (None, "0", "-1"):
            with self.subTest(rate=rate):
                stub = SimpleNamespace(get_all=Mock(side_effect=[payments, [AttrDict(name="Bank", dgii_encf_payment_method="Transferencia")], references, [AttrDict(name="PI-1", conversion_rate=rate)]]),
                                       db=SimpleNamespace(get_value=Mock(return_value="DOP")),
                                       get_meta=Mock(return_value=SimpleNamespace(has_field=lambda fieldname: True)), ValidationError=Exception,
                                       throw=Mock(side_effect=_validation_error))
                with patch.object(pe_module, "_", side_effect=lambda text: text):
                    with self.assertRaisesRegex(ValueError, "PI-1.*tasa"):
                        pe_module.get_purchase_invoice_payment_entries_for_period("C", "2026-12-01", "2026-12-31", stub)

    def test_payment_entry_validation_uses_mode_of_payment_mapping(self):
        doc = AttrDict(
            company="TEST-COMPANY",
            payment_type="Receive",
            mode_of_payment="Bank transfer",
            paid_to="Bank - TEST",
            references=[AttrDict(reference_doctype="Sales Invoice", reference_name="SINV-001")],
        )
        mode_mapping = [
            AttrDict(name="Bank transfer", dgii_encf_payment_method="Transferencia")
        ]
        get_all = Mock(return_value=mode_mapping)
        frappe_stub = SimpleNamespace(
            ValidationError=Exception,
            get_meta=Mock(return_value=SimpleNamespace(has_field=lambda fieldname: True)),
            get_all=get_all,
            throw=Mock(side_effect=ValueError("unexpected validation")),
            db=SimpleNamespace(get_value=Mock(return_value=None)),
        )

        with (
            patch.object(pe_module, "frappe", frappe_stub),
            patch.object(pe_module, "_", side_effect=lambda message: message),
            patch.object(pe_module, "_reference_is_ecf", return_value=True),
        ):
            pe_module.validate_payment_entry_dgii_method(doc)

        self.assertEqual(get_all.call_args.args[0], "Mode of Payment")
        frappe_stub.throw.assert_not_called()

    def test_purchase_invoice_over_50000_cannot_be_paid_in_cash_even_in_installments(self):
        doc = AttrDict(
            company="TEST-COMPANY",
            payment_type="Pay",
            mode_of_payment="Cash",
            base_paid_amount="1000.00",
            references=[AttrDict(reference_doctype="Purchase Invoice", reference_name="PI-LARGE")],
        )
        frappe_stub = SimpleNamespace(
            ValidationError=Exception,
            db=SimpleNamespace(get_value=Mock(return_value="DOP")),
            get_doc=Mock(return_value=AttrDict(base_grand_total="50000.01")),
            throw=Mock(side_effect=ValueError("cash payment rejected")),
        )

        with (
            patch.object(pe_module, "frappe", frappe_stub),
            patch.object(pe_module, "_", side_effect=lambda message: message),
            patch.object(pe_module, "get_dgii_payment_method_for_mode", return_value="Efectivo"),
        ):
            with self.assertRaisesRegex(ValueError, "cash payment rejected"):
                pe_module.validate_payment_entry_dgii_method(doc)

        frappe_stub.get_doc.assert_called_once_with("Purchase Invoice", "PI-LARGE")

    def test_purchase_invoice_and_payment_at_50000_allow_cash(self):
        doc = AttrDict(
            company="TEST-COMPANY",
            payment_type="Pay",
            mode_of_payment="Cash",
            base_paid_amount="50000.00",
            references=[AttrDict(reference_doctype="Purchase Invoice", reference_name="PI-BOUNDARY")],
        )
        frappe_stub = SimpleNamespace(
            ValidationError=Exception,
            db=SimpleNamespace(get_value=Mock(return_value="DOP")),
            get_doc=Mock(return_value=AttrDict(base_grand_total="50000.00")),
            throw=Mock(side_effect=ValueError("unexpected validation")),
        )

        with (
            patch.object(pe_module, "frappe", frappe_stub),
            patch.object(pe_module, "get_dgii_payment_method_for_mode", return_value="Efectivo"),
        ):
            pe_module.validate_purchase_invoice_cash_payment(doc)

        frappe_stub.throw.assert_not_called()

    def test_high_value_purchase_invoice_accepts_bank_intermediary_payment(self):
        doc = AttrDict(
            company="TEST-COMPANY",
            payment_type="Pay",
            mode_of_payment="Bank transfer",
            base_paid_amount="60000.00",
            references=[AttrDict(reference_doctype="Purchase Invoice", reference_name="PI-LARGE")],
        )
        frappe_stub = SimpleNamespace(
            ValidationError=Exception,
            db=SimpleNamespace(get_value=Mock(return_value="DOP")),
            get_doc=Mock(return_value=AttrDict(base_grand_total="60000.00")),
            throw=Mock(side_effect=ValueError("unexpected validation")),
        )

        with (
            patch.object(pe_module, "frappe", frappe_stub),
            patch.object(pe_module, "get_dgii_payment_method_for_mode", return_value="Transferencia"),
        ):
            pe_module.validate_purchase_invoice_cash_payment(doc)

        frappe_stub.throw.assert_not_called()

    def test_cash_payment_over_50000_across_small_purchase_invoices_is_rejected(self):
        doc = AttrDict(
            company="TEST-COMPANY",
            payment_type="Pay",
            mode_of_payment="Cash",
            base_paid_amount="50000.01",
            references=[AttrDict(reference_doctype="Purchase Invoice", reference_name="PI-SMALL")],
        )
        frappe_stub = SimpleNamespace(
            ValidationError=Exception,
            db=SimpleNamespace(get_value=Mock(return_value="DOP")),
            get_doc=Mock(return_value=AttrDict(base_grand_total="20000.00")),
            throw=Mock(side_effect=ValueError("cash disbursement over limit")),
        )

        with (
            patch.object(pe_module, "frappe", frappe_stub),
            patch.object(pe_module, "_", side_effect=lambda message: message),
            patch.object(pe_module, "get_dgii_payment_method_for_mode", return_value="Efectivo"),
        ):
            with self.assertRaisesRegex(ValueError, "cash disbursement over limit"):
                pe_module.validate_purchase_invoice_cash_payment(doc)

    def test_high_value_purchase_invoice_requires_explicit_payment_classification(self):
        doc = AttrDict(
            company="TEST-COMPANY",
            payment_type="Pay",
            mode_of_payment="Unmapped",
            base_paid_amount="100.00",
            references=[AttrDict(reference_doctype="Purchase Invoice", reference_name="PI-LARGE")],
        )
        frappe_stub = SimpleNamespace(
            ValidationError=Exception,
            db=SimpleNamespace(get_value=Mock(return_value="DOP")),
            get_doc=Mock(return_value=AttrDict(base_grand_total="50000.01")),
            throw=Mock(side_effect=ValueError("payment classification required")),
        )

        with (
            patch.object(pe_module, "frappe", frappe_stub),
            patch.object(pe_module, "_", side_effect=lambda message: message),
            patch.object(pe_module, "get_dgii_payment_method_for_mode", return_value=""),
        ):
            with self.assertRaisesRegex(ValueError, "payment classification required"):
                pe_module.validate_purchase_invoice_cash_payment(doc)

    def test_nonfinancial_method_is_not_accepted_for_high_value_purchase_invoice(self):
        doc = AttrDict(
            company="TEST-COMPANY",
            payment_type="Pay",
            mode_of_payment="Barter",
            base_paid_amount="100.00",
            references=[AttrDict(reference_doctype="Purchase Invoice", reference_name="PI-LARGE")],
        )
        frappe_stub = SimpleNamespace(
            ValidationError=Exception,
            db=SimpleNamespace(get_value=Mock(return_value="DOP")),
            get_doc=Mock(return_value=AttrDict(base_grand_total="50000.01")),
            throw=Mock(side_effect=ValueError("financial intermediary required")),
        )

        with (
            patch.object(pe_module, "frappe", frappe_stub),
            patch.object(pe_module, "_", side_effect=lambda message: message),
            patch.object(pe_module, "get_dgii_payment_method_for_mode", return_value="Permuta"),
        ):
            with self.assertRaisesRegex(ValueError, "financial intermediary required"):
                pe_module.validate_purchase_invoice_cash_payment(doc)

    def test_cash_received_for_sales_invoice_is_not_subject_to_purchase_payment_rule(self):
        doc = AttrDict(
            payment_type="Receive",
            mode_of_payment="Cash",
            references=[AttrDict(reference_doctype="Sales Invoice", reference_name="SINV-LARGE")],
        )

        with patch.object(pe_module, "frappe", Mock()) as frappe_stub:
            pe_module.validate_purchase_invoice_cash_payment(doc)

        frappe_stub.assert_not_called()

    def test_company_with_non_dop_base_currency_is_not_blocked_by_dop_threshold(self):
        doc = AttrDict(
            company="FOREIGN-COMPANY",
            payment_type="Pay",
            mode_of_payment="Cash",
            references=[AttrDict(reference_doctype="Purchase Invoice", reference_name="PI-FOREIGN")],
        )
        frappe_stub = SimpleNamespace(
            db=SimpleNamespace(get_value=Mock(return_value="USD")),
            get_doc=Mock(),
            throw=Mock(side_effect=ValueError("unexpected validation")),
        )

        with patch.object(pe_module, "frappe", frappe_stub):
            pe_module.validate_purchase_invoice_cash_payment(doc)

        frappe_stub.get_doc.assert_not_called()
        frappe_stub.throw.assert_not_called()

    def test_payment_reporting_module_imports_cleanly(self):
        self.assertTrue(callable(pe_module.get_invoice_payment_entries))

    def test_ecf_payment_entry_requires_explicit_payment_method(self):
        doc = AttrDict(
            company="TEST-COMPANY",
            payment_type="Receive",
            references=[AttrDict(reference_doctype="Sales Invoice", reference_name="SINV-001")],
        )
        frappe_stub = SimpleNamespace(ValidationError=Exception, throw=Mock(side_effect=ValueError("payment method required")))

        with (
            patch.object(pe_module, "frappe", frappe_stub),
            patch.object(pe_module, "_", side_effect=lambda message: message),
            patch.object(pe_module, "_reference_is_ecf", return_value=True),
        ):
            with self.assertRaisesRegex(ValueError, "payment method required"):
                pe_module.validate_payment_entry_dgii_method(doc)

    def test_payment_entry_without_ecf_reference_keeps_standard_flow(self):
        doc = AttrDict(
            company="TEST-COMPANY",
            payment_type="Receive",
            references=[AttrDict(reference_doctype="Sales Invoice", reference_name="SINV-001")],
        )
        frappe_stub = SimpleNamespace(
            ValidationError=Exception,
            throw=Mock(),
            db=SimpleNamespace(
                get_value=Mock(return_value=AttrDict(dgii_ecf_type="", dgii_607_ncf="B0100000001"))
            ),
        )

        with (
            patch.object(pe_module, "frappe", frappe_stub),
            patch.object(pe_module, "_reference_is_ecf", return_value=False),
        ):
            pe_module.validate_payment_entry_dgii_method(doc)

        frappe_stub.throw.assert_not_called()

    def test_b02_payment_entry_requires_explicit_dgii_method(self):
        doc = AttrDict(
            company="TEST-COMPANY",
            payment_type="Receive",
            references=[AttrDict(reference_doctype="Sales Invoice", reference_name="SINV-B02")],
        )
        frappe_stub = SimpleNamespace(
            ValidationError=Exception,
            throw=Mock(side_effect=ValueError("payment method required")),
            db=SimpleNamespace(
                get_value=Mock(return_value=AttrDict(dgii_ecf_type="", dgii_607_ncf="B0200000001"))
            ),
        )

        with (
            patch.object(pe_module, "frappe", frappe_stub),
            patch.object(pe_module, "_", side_effect=lambda message: message),
            patch.object(pe_module, "_reference_is_ecf", return_value=False),
        ):
            with self.assertRaisesRegex(ValueError, "payment method required"):
                pe_module.validate_payment_entry_dgii_method(doc)

    def test_payment_entry_cannot_allocate_more_than_purchase_invoice_balance(self):
        doc = AttrDict(
            company="TEST-COMPANY",
            payment_type="Pay",
            references=[
                AttrDict(
                    reference_doctype="Purchase Invoice",
                    reference_name="PI-001",
                    allocated_amount="100.01",
                )
            ],
        )
        frappe_stub = SimpleNamespace(
            ValidationError=Exception,
            throw=Mock(side_effect=ValueError("allocated amount exceeds invoice balance")),
            db=SimpleNamespace(get_value=Mock(return_value="100.00")),
        )

        with (
            patch.object(pe_module, "frappe", frappe_stub),
            patch.object(pe_module, "_", side_effect=lambda message: message),
        ):
            with self.assertRaisesRegex(ValueError, "exceeds invoice balance"):
                pe_module.validate_payment_entry_ir17_references(doc)

    def test_ir17_validation_uses_native_withholding_category_not_legacy_invoice_snapshot(self):
        reference = AttrDict(
            reference_doctype="Purchase Invoice",
            reference_name="PI-001",
            allocated_amount="1000.00",
            dgii_ir17_retention_category="2 - Honorarios por servicios independientes",
            dgii_actual_withholdings_confirmed=1,
            dgii_ir17_actual_taxable_amount="1000.00",
            dgii_ir17_actual_withheld_amount="150.00",
            dgii_ir17_rate="15.00",
        )
        doc = AttrDict(
            company="TEST-COMPANY",
            payment_type="Pay",
            mode_of_payment="Cash",
            paid_to_account_currency="DOP",
            references=[reference],
        )
        frappe_stub = SimpleNamespace(
            ValidationError=Exception,
            db=SimpleNamespace(get_value=Mock(return_value="")),
            get_doc=Mock(return_value=AttrDict(dgii_ir17_retention_category="")),
            throw=Mock(side_effect=ValueError("unexpected validation")),
        )

        with (
            patch.object(pe_module, "frappe", frappe_stub),
            patch.object(pe_module, "_", side_effect=lambda message: message),
            patch.object(pe_module, "lock_purchase_invoice_state", return_value={"outstanding_amount": "1000.00", "party_account_currency": "DOP"}),
            patch.object(pe_module, "get_dgii_payment_method_for_mode", return_value="Efectivo"),
            patch.object(
                withholding_module,
                "native_withholding_totals",
                return_value={
                    "ISR": {
                        "category": "2 - Honorarios por servicios independientes",
                    }
                },
            ),
        ):
            pe_module.validate_payment_entry_ir17_references(doc)

        frappe_stub.throw.assert_not_called()

    def test_construction_payment_without_purchase_reference_is_not_a_606_invoice_payment(self):
        payment = AttrDict(name="PE-CONSTRUCTION", posting_date="2026-07-14", dgii_construction_withholding=1)
        get_all = Mock(side_effect=[[payment], []])
        frappe_stub = SimpleNamespace(
            get_all=get_all,
            get_meta=Mock(return_value=SimpleNamespace(has_field=lambda fieldname: True)),
        )

        with patch.object(pe_module, "frappe", frappe_stub):
            result = pe_module.get_purchase_invoice_payment_entries_for_period(
                "TEST-COMPANY", "2026-07-01", "2026-07-31", frappe_module=frappe_stub
            )

        self.assertEqual(result, {})
        self.assertEqual(get_all.call_args_list[1].kwargs["filters"]["reference_doctype"], "Purchase Invoice")

    def test_payment_entry_account_must_match_native_mode_of_payment_account(self):
        doc = AttrDict(
            company="TEST-COMPANY",
            payment_type="Receive",
            paid_to="Cash - TEST",
            mode_of_payment="Bank transfer",
            references=[AttrDict(reference_doctype="Sales Invoice", reference_name="SINV-001")],
        )
        get_value = Mock(return_value="Bank - TEST")
        frappe_stub = SimpleNamespace(
            ValidationError=Exception,
            throw=Mock(side_effect=ValueError("account mismatch")),
            db=SimpleNamespace(get_value=get_value),
        )

        with (
            patch.object(pe_module, "frappe", frappe_stub),
            patch.object(pe_module, "_", side_effect=lambda message: message),
            patch.object(pe_module, "_reference_is_ecf", return_value=True),
            patch.object(pe_module, "get_dgii_payment_method_for_mode", return_value="Transferencia"),
        ):
            with self.assertRaisesRegex(ValueError, "account mismatch"):
                pe_module.validate_payment_entry_dgii_method(doc)

    def test_missing_native_mode_of_payment_account_is_optional(self):
        doc = AttrDict(
            company="TEST-COMPANY",
            payment_type="Receive",
            paid_to="Cash - TEST",
            mode_of_payment="Cash",
            references=[AttrDict(reference_doctype="Sales Invoice", reference_name="SINV-001")],
        )
        frappe_stub = SimpleNamespace(
            db=SimpleNamespace(get_value=Mock(return_value=None)),
            throw=Mock(side_effect=ValueError("unexpected validation")),
        )

        with (
            patch.object(pe_module, "frappe", frappe_stub),
            patch.object(pe_module, "_", side_effect=lambda message: message),
            patch.object(pe_module, "_reference_is_ecf", return_value=True),
            patch.object(pe_module, "get_dgii_payment_method_for_mode", return_value="Efectivo"),
        ):
            pe_module.validate_payment_entry_dgii_method(doc)

        frappe_stub.throw.assert_not_called()

    def test_native_mode_of_payment_account_may_match_payment_entry(self):
        doc = AttrDict(
            company="TEST-COMPANY",
            payment_type="Receive",
            paid_to="Cash - TEST",
            mode_of_payment="Cash",
            references=[AttrDict(reference_doctype="Sales Invoice", reference_name="SINV-001")],
        )
        frappe_stub = SimpleNamespace(
            db=SimpleNamespace(get_value=Mock(return_value="Cash - TEST")),
            throw=Mock(side_effect=ValueError("unexpected validation")),
        )

        with (
            patch.object(pe_module, "frappe", frappe_stub),
            patch.object(pe_module, "_", side_effect=lambda message: message),
            patch.object(pe_module, "_reference_is_ecf", return_value=True),
            patch.object(pe_module, "get_dgii_payment_method_for_mode", return_value="Efectivo"),
        ):
            pe_module.validate_payment_entry_dgii_method(doc)

        frappe_stub.throw.assert_not_called()


if __name__ == "__main__":
    unittest.main()