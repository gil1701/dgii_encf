import unittest

from dgii_encf.dgii_fiscal_reports.ir17_printing import render_ir17_workpaper_html
from dgii_encf.dgii_fiscal_reports.ir17_reporting import (
    build_ir17_form_casillas,
    build_ir17_workpaper,
    calculate_ir17_liquidation,
    get_ir17_form_version,
    normalize_ir6_payment_form,
)


class IR17WorkpaperTests(unittest.TestCase):
    def test_invoices_and_payments_are_kept_in_separate_totals(self):
        result = build_ir17_workpaper(
            [
                {
                    "source_document": "PUR-001",
                    "supplier_name": "Proveedor de prueba",
                    "supplier_tax_id": "000000000",
                    "ncf": "B0100000001",
                    "issue_date": "2026-07-10",
                    "retention_category": "2 - Honorarios por servicios independientes",
                    "source_amount": "1000.00",
                    "gross_total": "1180.00",
                    "isr_withheld": "150.00",
                    "taxable_amount": "1000.00",
                    "include_invoice": True,
                }
            ],
            [
                {
                    "source_document": "PUR-001",
                    "payment_entry": "PAY-001",
                    "posting_date": "2026-07-15",
                    "retention_category": "2 - Honorarios por servicios independientes",
                    "payment_method": "Transferencia",
                    "payment_amount": "600.00",
                    "taxable_amount": "400.00",
                    "withheld_amount": "60.00",
                },
                {
                    "source_document": "PUR-001",
                    "payment_entry": "PAY-002",
                    "posting_date": "2026-07-20",
                    "retention_category": "2 - Honorarios por servicios independientes",
                    "payment_method": "Efectivo",
                    "payment_amount": "580.00",
                    "taxable_amount": "266.67",
                    "withheld_amount": "40.00",
                },
            ],
        )

        self.assertEqual(len(result["invoices"]), 1)
        self.assertEqual(len(result["payment_rows"]), 2)
        self.assertEqual(result["total_isr_withheld"], "150.00")
        self.assertEqual(result["total_payment_allocated"], "1180.00")
        self.assertEqual(result["invoice_totals_by_retention_category"]["2"]["isr_withheld"], "150.00")
        self.assertEqual(result["payment_totals_by_ir6_form"], {
            "CHEQUES/TRANSFERENCIAS/DEPÓSITO": "600.00",
            "EFECTIVO": "580.00",
        })
        self.assertEqual(result["ir17_other_retention_total"], "100.00")

    def test_construction_payment_without_invoice_is_classified_as_other_retention(self):
        result = build_ir17_workpaper(
            [],
            [
                {
                    "source_document": "",
                    "payment_entry": "PAY-CONSTRUCTION-001",
                    "posting_date": "2026-07-14",
                    "retention_category": "18 - Otras retenciones (Norma 07-2007)",
                    "payment_method": "Transferencia",
                    "payment_amount": "10000.00",
                    "taxable_amount": "10000.00",
                    "withheld_amount": "200.00",
                    "supplier_name": "Maestro Ejemplo",
                    "supplier_tax_id": "00112345674",
                    "construction_payment": 1,
                    "construction_project": "Obra de prueba",
                    "retention_rate": "0.02",
                }
            ],
        )

        self.assertEqual(len(result["payment_rows"]), 1)
        self.assertEqual(result["payment_rows"][0]["retention_category_code"], "18")
        self.assertEqual(result["ir17_other_retention_total"], "200.00")
        self.assertEqual(result["payment_rows"][0]["supplier_tax_id"], "00112345674")

    def test_construction_worker_distribution_uses_its_explicit_snapshot_rate(self):
        result = build_ir17_workpaper(
            [],
            [
                {
                    "source_document": "",
                    "payment_entry": "PAY-DISTRIBUTION-001",
                    "posting_date": "2026-07-14",
                    "retention_category": "18 - Otras retenciones (Norma 07-2007)",
                    "payment_method": "Efectivo",
                    "payment_amount": "10000.00",
                    "taxable_amount": "10000.00",
                    "withheld_amount": "200.00",
                    "supplier_name": "Maestro Ejemplo",
                    "supplier_tax_id": "00112345674",
                    "construction_payment": 1,
                    "retention_rate": "0.02",
                }
            ],
        )

        self.assertEqual(len(result["payment_rows"]), 1)
        self.assertEqual(result["payment_rows"][0]["rate"], "2.00")
        self.assertEqual(result["ir17_other_retention_total"], "200.00")

    def test_saved_construction_detail_round_trips_its_rate_without_invoice(self):
        result = build_ir17_workpaper(
            [],
            [
                {
                    "source_document": "",
                    "payment_entry": "PAY-DISTRIBUTION-002",
                    "retention_category": "18 - Otras retenciones (Norma 07-2007)",
                    "payment_method": "Efectivo",
                    "payment_amount": "10000.00",
                    "taxable_amount": "10000.00",
                    "withheld_amount": "200.00",
                    "rate": "2.00",
                    "construction_payment": 1,
                }
            ],
        )

        self.assertEqual(result["payment_rows"][0]["rate"], "2.00")
        self.assertEqual(result["ir17_other_retention_total"], "200.00")

    def test_case_18_reconciles_both_construction_rates_with_ir6_and_liquidation(self):
        payments = [
            {
                "payment_entry": "PAY-2",
                "retention_category": "18 - Otras retenciones (Norma 07-2007)",
                "payment_method": "Efectivo",
                "payment_amount": "10000.00",
                "taxable_amount": "10000.00",
                "withheld_amount": "200.00",
                "retention_rate": "0.02",
                "construction_payment": 1,
            },
            {
                "payment_entry": "PAY-3",
                "retention_category": "18 - Otras retenciones (Norma 07-2007)",
                "payment_method": "Transferencia",
                "payment_amount": "20000.00",
                "taxable_amount": "20000.00",
                "withheld_amount": "600.00",
                "retention_rate": "0.03",
                "construction_payment": 1,
            },
            {
                "payment_entry": "PAY-4",
                "retention_category": "18 - Otras retenciones (Norma 07-2007)",
                "payment_method": "Efectivo",
                "payment_amount": "10000.00",
                "taxable_amount": "10000.00",
                "withheld_amount": "400.00",
                "retention_rate": "0.04",
                "construction_payment": 1,
            },
        ]
        result = build_ir17_workpaper([], payments)
        case_18 = result["ir17_casillas"][17]

        self.assertEqual([row["rate"] for row in result["payment_rows"]], ["2.00", "3.00"])
        self.assertEqual(result["rate_mismatch_payment_count"], 1)
        self.assertEqual(result["ir17_retention_totals_by_category"]["18"], "800.00")
        self.assertEqual(result["ir17_other_retention_total"], "800.00")
        self.assertEqual(case_18["taxable_amount"], "30000.00")
        self.assertEqual(case_18["withheld_amount"], "800.00")
        saved_rows = [{key: value for key, value in row.items() if key != "retention_rate"}
                      for row in result["payment_rows"]]
        self.assertEqual(build_ir17_form_casillas(saved_rows)[17], case_18)
        liquidation = calculate_ir17_liquidation(
            case_18["withheld_amount"], "20.00", "30.00", "50.00", "0", "0", "0", "0"
        )
        self.assertEqual(liquidation["total_tax"], "850.00")
        self.assertEqual(liquidation["total_to_pay"], "800.00")

        rendered = render_ir17_workpaper_html({
            "currency": "DOP",
            "payment_rows": saved_rows,
            "r9c_withholding_total": "20.00",
            "ir9_tax": "30.00",
            "authorized_credits": "50.00",
        }, {"company_name": "Company Test"})
        self.assertIn("RD$ 30,000.00", rendered)
        self.assertIn("RD$ 800.00", rendered)
        self.assertIn("RD$ 850.00", rendered)

    def test_case_18_rejects_unsupported_and_inconsistent_rates(self):
        def payment(withheld, **fields):
            return {
                "retention_category_code": "18",
                "ir6_payment_form": "EFECTIVO",
                "taxable_amount": "10000.00",
                "withheld_amount": withheld,
                **fields,
            }

        cases = build_ir17_form_casillas([
            payment("200.00"),
            payment("600.00", taxable_amount="20000.00", rate="3.00"),
            payment("400.00", rate="4.00"),
            payment("200.00", rate="4.00"),
            payment("200.00", retention_rate="0.025"),
            payment("250.00"),
            payment("200.00", rate="NaN"),
            payment("200.00", retention_rate="invalid"),
            payment("200.00", retention_rate="0.02", rate="3.00"),
            payment("300.00", rate="2.00"),
            payment("200.03", rate="2.00"),
            payment("199.98", rate="2.00"),
            payment("200.00", rate="2.00", ir6_payment_form="OTRA FORMA"),
        ])

        self.assertEqual(cases[17]["taxable_amount"], "40000.00")
        self.assertEqual(cases[17]["withheld_amount"], "999.98")

        for rate, withheld in (("2.00", "200.00"), ("3.00", "300.00")):
            with self.subTest(rate=rate):
                case_18 = build_ir17_form_casillas([payment(withheld, rate=rate)])[17]
                self.assertEqual(case_18["taxable_amount"], "10000.00")
                self.assertEqual(case_18["withheld_amount"], withheld)

    def test_unclassified_invoice_and_payment_are_omitted_and_counted(self):
        result = build_ir17_workpaper(
            [
                {
                    "source_document": "PUR-001",
                    "retention_category": "",
                    "taxable_amount": "100.00",
                    "isr_withheld": "100.00",
                    "include_invoice": True,
                },
                {
                    "source_document": "PUR-002",
                    "retention_category": "2 - Honorarios por servicios independientes",
                    "taxable_amount": "500.00",
                    "isr_withheld": "75.00",
                    "include_invoice": True,
                },
            ],
            [
                {
                    "source_document": "PUR-002",
                    "payment_entry": "PAY-001",
                    "retention_category": "",
                    "payment_method": "",
                    "payment_amount": "500.00",
                    "taxable_amount": "500.00",
                    "withheld_amount": "75.00",
                }
            ],
        )

        self.assertEqual([row["source_document"] for row in result["invoices"]], ["PUR-002"])
        self.assertEqual(result["payment_rows"], [])
        self.assertEqual(result["unclassified_invoice_count"], 1)
        self.assertEqual(result["unclassified_payment_count"], 1)
        self.assertEqual(result["total_payment_allocated"], "0.00")

    def test_nonpositive_or_unsupported_retention_is_not_reported(self):
        result = build_ir17_workpaper(
            [
                {"source_document": "PUR-001", "retention_category": "2 - Honorarios", "taxable_amount": "100", "isr_withheld": "0"},
                {"source_document": "PUR-002", "retention_category": "25 - Desconocido", "taxable_amount": "100", "isr_withheld": "25"},
                {"source_document": "PUR-003", "retention_category": "3 - Premios", "taxable_amount": "100", "isr_withheld": "-10"},
            ],
            [],
        )

        self.assertEqual(result["invoices"], [])
        self.assertEqual(result["total_isr_withheld"], "0.00")
        self.assertEqual(result["unclassified_invoice_count"], 1)

    def test_payment_retention_is_reported_when_invoice_has_no_invoice_level_withholding(self):
        result = build_ir17_workpaper(
            [{
                "source_document": "PUR-001",
                "retention_category": "2 - Honorarios por servicios independientes",
                "taxable_amount": "100.00",
                "isr_withheld": "0.00",
            }],
            [
                {
                    "source_document": "PUR-001",
                    "payment_entry": "PAY-001",
                    "retention_category": "2 - Honorarios por servicios independientes",
                    "payment_method": "Efectivo",
                    "payment_amount": "100.00",
                    "taxable_amount": "100.00",
                    "withheld_amount": "15.00",
                }
            ],
        )

        self.assertEqual(result["invoices"], [])
        self.assertEqual(len(result["payment_rows"]), 1)
        self.assertEqual(result["total_payment_allocated"], "100.00")
        self.assertEqual(result["ir17_other_retention_total"], "15.00")
        case_2 = next(row for row in result["ir17_casillas"] if row["code"] == "2")
        self.assertEqual(case_2["taxable_amount"], "100.00")
        self.assertEqual(case_2["withheld_amount"], "15.00")

    def test_form_version_marks_july_2026_change_without_mapping_codes_to_casillas(self):
        self.assertEqual(get_ir17_form_version("202606"), "Verificar versión IR-17 aplicable en OFV")
        self.assertEqual(get_ir17_form_version("202607"), "IR-17-2026 (vigente desde julio de 2026)")

    def test_ir6_row_uses_explicit_category_and_payment_retention_amounts(self):
        result = build_ir17_workpaper(
            [
                {
                    "source_document": "PUR-001",
                    "retention_category": "1 - Alquileres",
                    "taxable_amount": "1000.00",
                    "isr_withheld": "150.00",
                    "include_invoice": True,
                }
            ],
            [
                {
                    "source_document": "PUR-001",
                    "payment_entry": "PAY-001",
                    "retention_category": "1 - Alquileres",
                    "payment_method": "Efectivo",
                    "payment_amount": "1150.00",
                    "taxable_amount": "1000.00",
                    "withheld_amount": "150.00",
                }
            ],
        )

        self.assertEqual(len(result["payment_rows"]), 1)
        self.assertEqual(result["payment_rows"][0]["ir6_payment_form"], "EFECTIVO")
        self.assertEqual(result["payment_rows"][0]["retention_category_code"], "1")
        self.assertEqual(result["payment_rows"][0]["rate"], "15.00")
        self.assertEqual(result["ir17_other_retention_total"], "150.00")

    def test_ir17_form_casillas_aggregate_only_classified_supported_ir6_payments(self):
        casillas = build_ir17_form_casillas(
            [
                {
                    "retention_category": "1 - Alquileres",
                    "ir6_payment_form": "EFECTIVO",
                    "taxable_amount": "1000.00",
                    "withheld_amount": "150.00",
                },
                {
                    "retention_category": "1 - Alquileres",
                    "ir6_payment_form": "CHEQUES/TRANSFERENCIAS/DEPÓSITO",
                    "taxable_amount": "500.00",
                    "withheld_amount": "75.00",
                },
                {
                    "retention_category": "2 - Honorarios por servicios independientes",
                    "ir6_payment_form": "EFECTIVO",
                    "taxable_amount": "200.00",
                    "withheld_amount": "30.00",
                },
                {
                    "retention_category": "24 - Remesas al exterior mayores a RD$1,000 millones",
                    "ir6_payment_form": "EFECTIVO",
                    "taxable_amount": "1000.00",
                    "withheld_amount": "299.00",
                },
                {
                    "retention_category": "1 - Alquileres",
                    "ir6_payment_form": "OTRA FORMA",
                    "taxable_amount": "1000.00",
                    "withheld_amount": "150.00",
                },
            ]
        )

        self.assertEqual(len(casillas), 24)
        by_code = {row["code"]: row for row in casillas}
        self.assertEqual(by_code["1"]["label"], "ALQUILERES")
        self.assertEqual(by_code["1"]["taxable_amount"], "1500.00")
        self.assertEqual(by_code["1"]["rate"], "15.00")
        self.assertEqual(by_code["1"]["withheld_amount"], "225.00")
        self.assertEqual(by_code["2"]["withheld_amount"], "30.00")
        self.assertEqual(by_code["24"]["rate"], "30.00")
        self.assertEqual(by_code["24"]["withheld_amount"], "0.00")

    def test_ir6_rows_reject_unclassified_unsupported_or_rate_mismatched_payments(self):
        result = build_ir17_workpaper(
            [
                {
                    "source_document": "PUR-001",
                    "retention_category": "1 - Alquileres",
                    "taxable_amount": "1000.00",
                    "isr_withheld": "150.00",
                    "include_invoice": True,
                }
            ],
            [
                {
                    "source_document": "PUR-001",
                    "payment_entry": "PAY-001",
                    "retention_category": "",
                    "payment_method": "Efectivo",
                    "payment_amount": "1150.00",
                    "taxable_amount": "1000.00",
                    "withheld_amount": "150.00",
                },
                {
                    "source_document": "PUR-001",
                    "payment_entry": "PAY-002",
                    "retention_category": "1 - Alquileres",
                    "payment_method": "Otra forma",
                    "payment_amount": "1150.00",
                    "taxable_amount": "1000.00",
                    "withheld_amount": "150.00",
                },
                {
                    "source_document": "PUR-001",
                    "payment_entry": "PAY-003",
                    "retention_category": "1 - Alquileres",
                    "payment_method": "Efectivo",
                    "payment_amount": "1150.00",
                    "taxable_amount": "1000.00",
                    "withheld_amount": "140.00",
                },
            ],
        )

        self.assertEqual(result["payment_rows"], [])
        self.assertEqual(result["unclassified_payment_count"], 1)
        self.assertEqual(result["unsupported_payment_form_count"], 1)
        self.assertEqual(result["rate_mismatch_payment_count"], 1)
        self.assertEqual(result["ir17_other_retention_total"], "0.00")

    def test_invoice_retention_must_match_category_rate(self):
        result = build_ir17_workpaper(
            [
                {
                    "source_document": "PUR-001",
                    "retention_category": "1 - Alquileres",
                    "taxable_amount": "1000.00",
                    "isr_withheld": "140.00",
                    "include_invoice": True,
                }
            ],
            [],
        )

        self.assertEqual(result["invoices"], [])
        self.assertEqual(result["rate_mismatch_invoice_count"], 1)

    def test_ir6_payment_forms_match_the_official_workbook_lists(self):
        self.assertEqual(normalize_ir6_payment_form("Transferencia"), "CHEQUES/TRANSFERENCIAS/DEPÓSITO")
        self.assertEqual(normalize_ir6_payment_form("Tarjeta de crédito"), "TARJETA CRÉDITO/DÉBITO")
        self.assertEqual(normalize_ir6_payment_form("Permuta"), "PERMUTA")
        self.assertEqual(normalize_ir6_payment_form("Otra forma"), "")
        self.assertEqual(
            normalize_ir6_payment_form("CHEQUES/TRANSFERENCIAS/DEPÓSITO"),
            "CHEQUES/TRANSFERENCIAS/DEPÓSITO",
        )

    def test_ir17_main_return_totals_include_ir6_r9c_ir9_and_liquidation_inputs(self):
        result = calculate_ir17_liquidation(
            ir6_total="150.00",
            r9c_total="20.00",
            ir9_tax="30.00",
            authorized_credits="50.00",
            payments_on_account="20.00",
            prior_balance="10.00",
            surcharges="4.00",
            interest="1.00",
        )

        self.assertEqual(result["total_tax"], "200.00")
        self.assertEqual(result["difference_to_pay"], "120.00")
        self.assertEqual(result["new_credit_balance"], "0.00")
        self.assertEqual(result["total_to_pay"], "125.00")

        credit_result = calculate_ir17_liquidation(
            ir6_total="100.00",
            r9c_total="0.00",
            ir9_tax="0.00",
            authorized_credits="60.00",
            payments_on_account="30.00",
            prior_balance="20.00",
            surcharges="0.00",
            interest="0.00",
        )
        self.assertEqual(credit_result["difference_to_pay"], "0.00")
        self.assertEqual(credit_result["new_credit_balance"], "10.00")


if __name__ == "__main__":
    unittest.main()