import json
from pathlib import Path
import unittest


APP = Path(__file__).resolve().parents[1] / "dgii_encf"
REPORTS = APP / "dgii_fiscal_reports"


class FiscalReportSeparationTests(unittest.TestCase):
    def test_formats_have_independent_parent_and_detail_doctypes(self):
        expected = {
            "606": (
                "DGII Fiscal Report 606",
                "DGII Fiscal Report 606 Line",
                ["Purchase Invoice", "ECF Minor Expense"],
            ),
            "607": ("DGII Fiscal Report 607", "DGII Fiscal Report 607 Line", ["Sales Invoice"]),
        }

        for report_type, (parent_name, line_name, source) in expected.items():
            with self.subTest(report_type=report_type):
                slug = report_type.lower()
                parent_path = REPORTS / "doctype" / f"dgii_fiscal_report_{slug}" / f"dgii_fiscal_report_{slug}.json"
                line_slug = f"dgii_fiscal_report_{slug}_line"
                line_path = REPORTS / "doctype" / line_slug / f"{line_slug}.json"
                parent = json.loads(parent_path.read_text(encoding="utf-8"))
                line = json.loads(line_path.read_text(encoding="utf-8"))
                fields = {field["fieldname"]: field for field in parent["fields"]}

                self.assertEqual(parent["name"], parent_name)
                self.assertEqual(parent["autoname"], f"DFR-{report_type}-.YYYY.-.#####")
                self.assertNotIn("report_type", fields)
                self.assertEqual(fields["rows"]["options"], line_name)
                self.assertEqual(fields["review_pdf"]["fieldtype"], "Attach")
                self.assertTrue(fields["review_pdf"]["read_only"])
                self.assertEqual(line["name"], line_name)
                self.assertEqual(line["istable"], 1)
                line_fields = {field["fieldname"]: field for field in line["fields"]}
                self.assertEqual(line_fields["source_doctype"]["options"].splitlines(), source)

    def test_sidebar_routes_directly_to_each_doctype_without_filters(self):
        sidebar = json.loads(
            (REPORTS / "sidebar/reportes_fiscales/reportes_fiscales.json").read_text(encoding="utf-8")
        )
        links = {item["label"]: item for item in sidebar["items"] if item["label"] in {"Formato 606", "Formato 607"}}

        self.assertEqual(set(links), {"Formato 606", "Formato 607"})
        for label, report_type in (("Formato 606", "606"), ("Formato 607", "607")):
            item = links[label]
            self.assertEqual(item["link_type"], "DocType")
            self.assertEqual(item["link_to"], f"DGII Fiscal Report {report_type}")
            self.assertNotIn("filters", item)

    def test_report_handlers_are_bound_to_their_format(self):
        handlers = {
            "606": REPORTS / "doctype/dgii_fiscal_report_606/dgii_fiscal_report_606.py",
            "607": REPORTS / "doctype/dgii_fiscal_report_607/dgii_fiscal_report_607.py",
        }
        for report_type, path in handlers.items():
            with self.subTest(report_type=report_type):
                source = path.read_text(encoding="utf-8")
                expected_source = "_get_purchase_invoice_rows" if report_type == "606" else "_get_sales_invoice_rows"
                unexpected_source = "_get_sales_invoice_rows" if report_type == "606" else "_get_purchase_invoice_rows"
                self.assertIn(expected_source, source)
                self.assertNotIn(unexpected_source, source)
                self.assertIn(f"build_{report_type}_txt", source)

        pdf_module = (REPORTS / "fiscal_report_pdf.py").read_text(encoding="utf-8")
        self.assertIn("generate_review_pdf_606", pdf_module)
        self.assertIn("generate_review_pdf_607", pdf_module)

    def test_review_pdf_buttons_are_wired_to_private_report_endpoints(self):
        for report_type in ("606", "607"):
            with self.subTest(report_type=report_type):
                script = (APP / f"public/js/dgii_fiscal_report_{report_type}.js").read_text(encoding="utf-8")
                self.assertIn(f"Generar PDF de revisión {report_type}", script)
                self.assertIn(f"generate_review_pdf_{report_type}", script)
                pdf_button = script.split(f'add_custom_button(__("Generar PDF de revisión {report_type}")', 1)[1]
                self.assertNotIn('__("Acciones")', pdf_button)
                self.assertIn("Date.now()", pdf_button)

        printing = (REPORTS / "fiscal_report_printing.py").read_text(encoding="utf-8")
        self.assertIn("_606_IDENTIFICATION_FIELDS", printing)
        self.assertIn("_607_IDENTIFICATION_FIELDS", printing)
        self.assertIn("_render_607_consumer_summary", printing)
        self.assertIn("No presente este detalle ni su TXT como Formato 607 ante DGII", printing)


if __name__ == "__main__":
    unittest.main()