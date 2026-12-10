import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from dgii_encf.dgii_fiscal_reports.fiscal_report_pdf import generate_review_pdf_606
from dgii_encf.dgii_fiscal_reports.fiscal_report_printing import render_fiscal_report_review_html


class FiscalReportPrintingTests(unittest.TestCase):
    def test_606_review_pdf_contains_the_serialized_fields_and_internal_source(self):
        report = {
            "name": "DFR-606-2026-00001",
            "company": "Empresa de prueba",
            "currency": "DOP",
            "fiscal_period": "202612",
            "report_environment": "eCF",
            "total_records": 1,
            "ignored_sources": 2,
            "ignored_unaccepted_ecf": 3,
            "rows": [
                {
                    "source_document": "ACC-PINV-2026-00001",
                    "supplier_tax_id": "101010101",
                    "identification_type": "1 - RNC",
                    "expense_type": "2 - Trabajos, suministros y servicios",
                    "ncf": "B0100000001",
                    "modified_ncf": "",
                    "issue_date": "2026-12-01",
                    "payment_date": "2026-12-10",
                    "services_amount": "1000.00",
                    "goods_amount": "200.00",
                    "itbis_amount": "216.00",
                    "itbis_withheld": "216.00",
                    "itbis_proportionality": "10.00",
                    "itbis_cost": "20.00",
                    "itbis_advance": "196.00",
                    "itbis_perceived": "0.00",
                    "isr_retention_type": "2 - Honorarios por servicios",
                    "isr_withheld": "180.00",
                    "isr_perceived": "0.00",
                    "isc_amount": "0.00",
                    "other_taxes": "5.00",
                    "legal_tip": "0.00",
                    "payment_method": "2 - Cheques/transferencias/depósito",
                }
            ],
        }
        company = {"company_name": "Empresa de prueba", "tax_id": "101010101"}

        rendered = render_fiscal_report_review_html(report, company, "606")

        self.assertIn("PAPEL DE REVISIÓN DEL FORMATO 606", rendered)
        self.assertIn("RNC/Cédula del vendedor", rendered)
        self.assertIn("Monto facturado (bienes + servicios)", rendered)
        self.assertIn("ITBIS por adelantar (calculado)", rendered)
        self.assertIn("ITBIS percibido (inactivo; TXT vacío)", rendered)
        self.assertIn("1,200.00", rendered)
        self.assertIn("ITBIS retenido", rendered)
        self.assertEqual(rendered.count("216.00"), 2)
        self.assertIn("Total monto facturado (bienes + servicios)", rendered)
        self.assertEqual(rendered.count("1,200.00"), 2)
        self.assertIn("196.00", rendered)
        self.assertIn("ACC-PINV-2026-00001", rendered)
        self.assertIn("A3 landscape", rendered)
        self.assertIn("no sustituye el archivo TXT", rendered)

    def test_607_review_pdf_includes_consumer_summary_and_audit_warning(self):
        report = {
            "name": "DFR-607-2026-00001",
            "company": "Empresa de prueba",
            "currency": "DOP",
            "fiscal_period": "202612",
            "report_environment": "TesteCF",
            "include_ecf_for_audit": 1,
            "total_records": 1,
            "ignored_sources": 0,
            "ignored_unaccepted_ecf": 1,
            "consumer_summary_count": 4,
            "consumer_summary_total": "10000.00",
            "consumer_summary_itbis": "1800.00",
            "consumer_summary_cash_amount": "2000.00",
            "consumer_summary_bank_amount": "3000.00",
            "consumer_summary_card_amount": "1000.00",
            "consumer_summary_credit_amount": "4000.00",
            "consumer_summary_gift_amount": "0.00",
            "consumer_summary_barter_amount": "0.00",
            "consumer_summary_other_payment_amount": "0.00",
            "consumer_summary_unclassified_amount": "0.00",
            "rows": [
                {
                    "source_document": "ACC-SINV-2026-00001",
                    "buyer_tax_id": "101010101",
                    "identification_type": "1 - RNC",
                    "ncf": "E310000000001",
                    "modified_ncf": "",
                    "income_type": "1 - Ingresos por operaciones (no financieros)",
                    "issue_date": "2026-12-02",
                    "retention_date": "2026-12-10",
                    "payment_date": "2026-12-10",
                    "amount": "1000.00",
                    "gross_total": "1180.00",
                    "itbis_amount": "180.00",
                    "itbis_withheld": "0.00",
                    "itbis_perceived": "0.00",
                    "isr_withheld": "0.00",
                    "isr_perceived": "0.00",
                    "isc_amount": "0.00",
                    "other_taxes": "0.00",
                    "legal_tip": "0.00",
                    "cash_amount": "1180.00",
                    "bank_amount": "0.00",
                    "card_amount": "0.00",
                    "credit_amount": "0.00",
                    "gift_amount": "0.00",
                    "barter_amount": "0.00",
                    "other_payment_amount": "0.00",
                }
            ],
        }
        company = {"company_name": "Empresa de prueba", "tax_id": "101010101"}

        rendered = render_fiscal_report_review_html(report, company, "607")

        self.assertIn("Resumen de consumo y formas de venta para completar en OFV", rendered)
        self.assertIn("Monto sin ITBIS", rendered)
        self.assertIn("10,000.00", rendered)
        self.assertIn("Cheque/transferencia/depósito", rendered)
        self.assertIn("ADVERTENCIA: este reporte incluye e-CF para auditoría interna", rendered)
        self.assertIn("No presente este detalle ni su TXT como Formato 607 ante DGII", rendered)
        self.assertIn("Total del comprobante (control interno; no TXT)", rendered)
        self.assertIn("ACC-SINV-2026-00001", rendered)

    def test_renderer_escapes_values_and_rejects_unknown_report_type(self):
        report = {
            "company": "Empresa",
            "currency": "DOP",
            "fiscal_period": "202612",
            "rows": [{"ncf": '<script>alert("x")</script>', "source_document": "INV-1"}],
        }
        company = {"company_name": "<img src=x>", "tax_id": "101010101"}

        rendered = render_fiscal_report_review_html(report, company, "606")

        self.assertIn("&lt;img src=x&gt;", rendered)
        self.assertIn("&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;", rendered)
        self.assertNotIn("<script>alert", rendered)
        with self.assertRaisesRegex(ValueError, "606 o 607"):
            render_fiscal_report_review_html(report, company, "608")

    def test_normal_607_review_does_not_claim_to_include_ecf_audit_rows(self):
        report = {
            "company": "Empresa",
            "currency": "DOP",
            "fiscal_period": "202612",
            "report_environment": "eCF",
            "include_ecf_for_audit": 0,
            "rows": [],
        }

        rendered = render_fiscal_report_review_html(report, {"company_name": "Empresa"}, "607")

        self.assertIn("Formato de revisión · sin envío automático", rendered)
        self.assertIn("El detalle no incorpora e-CF", rendered)
        self.assertNotIn("ADVERTENCIA: este reporte incluye e-CF", rendered)


class FiscalReportPDFGenerationTests(unittest.TestCase):
    def test_regeneration_deletes_previous_attachment_and_links_new_pdf(self):
        report = Mock()
        report.doctype = "DGII Fiscal Report 606"
        report.name = "DFR-606-2026-00001"
        report.company = "Empresa de prueba"
        report.fiscal_period = "202612"
        report.report_environment = "eCF"
        previous_url = "/private/files/DGII_F_606_101010101_202612_REVISION.pdf"
        report.get.side_effect = lambda fieldname: previous_url if fieldname == "review_pdf" else None
        new_file = SimpleNamespace(file_url=previous_url)
        frappe_stub = SimpleNamespace(
            db=SimpleNamespace(get_value=Mock(side_effect=["FILE-OLD-PDF", "FILE-OLD-PDF"])),
            get_doc=Mock(return_value=report),
            get_cached_doc=Mock(return_value={"company_name": "Empresa de prueba"}),
            delete_doc=Mock(),
        )

        with (
            patch(
                "dgii_encf.dgii_fiscal_reports.fiscal_report_pdf.frappe",
                frappe_stub,
            ),
            patch(
                "dgii_encf.dgii_fiscal_reports.fiscal_report_pdf._get_company_tax_id",
                return_value="101010101",
            ),
            patch(
                "dgii_encf.dgii_fiscal_reports.fiscal_report_pdf.render_fiscal_report_review_html",
                return_value="<html>review</html>",
            ),
            patch("frappe.utils.pdf.get_pdf", return_value=b"%PDF-new"),
            patch(
                "dgii_encf.dgii_fiscal_reports.fiscal_report_pdf._save_report_attachment",
                return_value=new_file,
            ) as save_attachment,
        ):
            result = generate_review_pdf_606(report.name)

        filename = "DGII_F_606_101010101_202612_REVISION.pdf"
        frappe_stub.delete_doc.assert_called_once_with(
            "File", "FILE-OLD-PDF", ignore_permissions=True
        )
        save_attachment.assert_called_once_with(report, filename, b"%PDF-new", "review_pdf")
        report.save.assert_called_once_with()
        self.assertEqual(result, {"file_url": previous_url, "file_name": filename})


if __name__ == "__main__":
    unittest.main()