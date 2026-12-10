import re
import unittest

from dgii_encf.dgii_fiscal_reports.ir17_printing import render_ir17_workpaper_html


class PrintRow(dict):
    def as_dict(self):
        return dict(self)


class PrintReport(dict):
    def __getattr__(self, key):
        return self.get(key)


class IR17WorkpaperPrintTests(unittest.TestCase):
    def test_ir6_annex_uses_fixed_widths_and_wraps_long_values(self):
        report = PrintReport(
            company="Company Test",
            currency="DOP",
            fiscal_period="202612",
            ecf_environment="eCF",
            invoice_rows=[],
            payment_rows=[
                PrintRow(
                    source_document="ACC-PINV-2026-00001-5",
                    payment_entry="ACC-PAY-2026-00002",
                    supplier_name="Beneficiario con una denominacion comercial extensa",
                    supplier_tax_id="00112226261",
                    beneficiary_address="Avenida principal numero 123, sector centro, Santo Domingo",
                    ncf="E310000017008",
                    posting_date="2026-12-09",
                    retention_category="2 - Honorarios por servicios independientes",
                    ir6_payment_form="TRANSFERENCIA BANCARIA",
                    construction_payment_type="",
                    construction_project="Proyecto de construccion de prueba",
                    payment_amount="11839.00",
                    taxable_amount="13928.00",
                    rate="15.00",
                    withheld_amount="2089.20",
                )
            ],
        )

        rendered = render_ir17_workpaper_html(report, {"company_name": "Company Test"})

        annex = rendered.split('<table class="annex">', 1)[1].split("</table>", 1)[0]
        widths = re.findall(r"<col style='width:([0-9.]+)%'>", annex)
        self.assertEqual(len(widths), 14)
        self.assertAlmostEqual(sum(float(width) for width in widths), 100.0)
        self.assertIn("overflow-wrap: anywhere", rendered)
        self.assertIn("Monto pago (RD$)", annex)
        self.assertIn("11,839.00", annex)
        self.assertNotIn("RD$ 11,839.00", annex)
        self.assertIn("Beneficiario con una denominacion comercial extensa", annex)

    def test_pdf_html_escapes_source_data_and_marks_test_environment(self):
        report = PrintReport(
            name="DFR-IR17-2026-00001",
            company="Company Test",
            currency="DOP",
            fiscal_period="202607",
            ecf_environment="TesteCF",
            form_version="IR-17-2026 (vigente desde julio de 2026)",
            r9c_withholding_total="25.00",
            r9c_annex_file="/private/files/R9C.pdf",
            ir9_tax="27.00",
            authorized_credits="10.00",
            payments_on_account="5.00",
            prior_balance="2.00",
            surcharges="3.00",
            interest="4.00",
            unclassified_invoice_count=0,
            unclassified_payment_count=0,
            unsupported_payment_form_count=0,
            rate_mismatch_invoice_count=0,
            rate_mismatch_payment_count=0,
            unaccepted_ecf_count=1,
            invoice_rows=[
                PrintRow(
                    source_document="PUR-001",
                    supplier_name='<img src=x onerror="alert(1)">',
                    supplier_tax_id="000000000",
                    ncf="B0100000001",
                    issue_date="2026-07-10",
                    retention_type="2 - Honorarios por servicios",
                    source_amount="1000.00",
                    gross_total="1180.00",
                    retention_category="2 - Honorarios por servicios independientes",
                    taxable_amount="1000.00",
                    isr_withheld="150.00",
                )
            ],
            payment_rows=[
                PrintRow(
                    source_document="PUR-001",
                    payment_entry="PAY-001",
                    supplier_name='<img src=x onerror="alert(1)">',
                    supplier_tax_id="000000000",
                    ncf="B0100000001",
                    posting_date="2026-07-15",
                    retention_category="2 - Honorarios por servicios independientes",
                    ir6_payment_form="EFECTIVO",
                    payment_amount="1180.00",
                    taxable_amount="1000.00",
                    withheld_amount="150.00",
                )
            ],
        )
        company = {
            "company_name": "Company Test",
            "tax_id": "000000000",
            "phone_no": "809-555-0100",
            "email": "fiscal@example.test",
        }

        rendered = render_ir17_workpaper_html(report, company)

        self.assertIn("FORMULARIO IR-17", rendered)
        self.assertIn("class='case-number'>1</td>", rendered)
        self.assertIn("class=\"case-number\">25</td>", rendered)
        self.assertEqual(rendered.count("class='case-number'"), 24)
        self.assertIn("ANEXO IR-6", rendered)
        self.assertIn("APÉNDICE INTERNO · FACTURAS FUENTE", rendered)
        self.assertIn("Anexo R9C", rendered)
        self.assertIn("Los e-CF de TesteCF/CerteCF son datos de prueba", rendered)
        self.assertIn("Total factura", rendered)
        self.assertIn("RD$ 1,180.00", rendered)
        self.assertIn("RD$ 1,000.00", rendered)
        self.assertIn("RD$ 150.00", rendered)
        self.assertIn("RD$ 25.00", rendered)
        self.assertIn("15.00%", rendered)
        self.assertIn("No indicado; confirmar en OFV", rendered)
        self.assertIn("&lt;img src=x onerror=&quot;alert(1)&quot;&gt;", rendered)
        self.assertNotIn('<img src=x onerror="alert(1)">', rendered)

    def test_pdf_casillas_and_liquidation_use_payment_retention_data(self):
        report = PrintReport(
            company="Company Test",
            currency="DOP",
            fiscal_period="202612",
            ecf_environment="eCF",
            form_version="IR-17-2026",
            invoice_rows=[],
            payment_rows=[
                PrintRow(
                    source_document="PUR-002",
                    payment_entry="PAY-002",
                    supplier_name="Proveedor",
                    supplier_tax_id="000000000",
                    ncf="B0100000002",
                    posting_date="2026-12-10",
                    retention_category="1 - Alquileres",
                    ir6_payment_form="EFECTIVO",
                    payment_amount="1150.00",
                    taxable_amount="1000.00",
                    withheld_amount="150.00",
                )
            ],
            r9c_withholding_total="20.00",
            ir9_tax="27.00",
            authorized_credits="10.00",
            payments_on_account="5.00",
            prior_balance="2.00",
            surcharges="3.00",
            interest="4.00",
        )

        rendered = render_ir17_workpaper_html(report, {"company_name": "Company Test"})

        self.assertIn("RD$ 1,000.00", rendered)
        self.assertIn("RD$ 150.00", rendered)
        self.assertIn("RD$ 197.00", rendered)
        self.assertIn("RD$ 180.00", rendered)
        self.assertIn("RD$ 4.00", rendered)


if __name__ == "__main__":
    unittest.main()