from decimal import Decimal
import json
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import frappe

from dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report.dgii_fiscal_report import (
    DGIIFiscalReport,
    _get_period_itbis_withheld_amount,
    _get_purchase_invoice_rows,
    _get_sales_invoice_rows,
    _tax_totals,
    _identification,
    _save_report_attachment,
    _save_report_txt_file,
    generate_report_txt,
)
from dgii_encf.dgii_fiscal_reports.reporting import (
    ReportValidationError,
    build_606_txt,
    build_607_txt,
    build_minor_expense_606_row,
    build_payment_abroad_606_row,
    is_accepted_ecf,
    is_accepted_production_ecf,
    is_accepted_received_ecf,
    get_invoice_outstanding_amount,
    is_reportable_607_invoice,
    summarize_payment_entries,
)


class FiscalReportIdentityTests(unittest.TestCase):
    def test_autoname_uses_independent_series_for_each_format(self):
        for report_type in ("606", "607"):
            with self.subTest(report_type=report_type):
                report = frappe._dict(report_type=report_type)
                expected_name = f"DFR-{report_type}-2026-00001"
                with patch(
                    "dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report.dgii_fiscal_report.make_autoname",
                    return_value=expected_name,
                ) as make_autoname:
                    DGIIFiscalReport.autoname(report)

                self.assertEqual(report.name, expected_name)
                make_autoname.assert_called_once_with(f"DFR-{report_type}-.YYYY.-.#####")

    def test_saved_report_cannot_be_changed_to_the_other_format(self):
        report = frappe._dict(
            name="DFR-606-2026-00001",
            report_type="607",
            is_new=lambda: False,
            get_doc_before_save=lambda: frappe._dict(report_type="606"),
        )
        with (
            patch(
                "dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report.dgii_fiscal_report._",
                side_effect=lambda message: message,
            ),
            patch(
                "dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report.dgii_fiscal_report.frappe.throw",
                side_effect=ValueError("format is immutable"),
            ),
        ):
            with self.assertRaisesRegex(ValueError, "immutable"):
                DGIIFiscalReport._validate_report_type_is_immutable(report)

    def test_saved_report_keeps_its_existing_format(self):
        report = frappe._dict(
            name="DFR-607-2026-00001",
            report_type="607",
            is_new=lambda: False,
            get_doc_before_save=lambda: frappe._dict(report_type="607"),
        )
        DGIIFiscalReport._validate_report_type_is_immutable(report)


class FiscalReportDeletionTests(unittest.TestCase):
    def test_draft_report_without_generated_file_can_be_deleted(self):
        report = frappe._dict(generation_status="Borrador", report_file=None)

        DGIIFiscalReport.on_trash(report)

    def test_report_with_generated_file_cannot_be_deleted(self):
        report = frappe._dict(
            generation_status="TXT generado",
            report_file="/private/files/DGII_F_606_101010101_202501.TXT",
        )

        with (
            patch(
                "dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report.dgii_fiscal_report._",
                side_effect=lambda message: message,
            ),
            patch(
                "dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report.dgii_fiscal_report.frappe.throw",
                side_effect=ValueError("generated report cannot be deleted"),
            ) as throw,
        ):
            with self.assertRaisesRegex(ValueError, "generated report cannot be deleted"):
                DGIIFiscalReport.on_trash(report)

        throw.assert_called_once()

    def test_draft_report_with_file_cannot_be_deleted(self):
        report = frappe._dict(
            generation_status="Borrador",
            report_file="/private/files/DGII_F_606_101010101_202501.TXT",
        )

        with (
            patch(
                "dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report.dgii_fiscal_report._",
                side_effect=lambda message: message,
            ),
            patch(
                "dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report.dgii_fiscal_report.frappe.throw",
                side_effect=ValueError("report file must be retained"),
            ) as throw,
        ):
            with self.assertRaisesRegex(ValueError, "report file must be retained"):
                DGIIFiscalReport.on_trash(report)

        throw.assert_called_once()


class FiscalReportTextTests(unittest.TestCase):
    def test_606_tax_code_003_is_classified_as_isc(self):
        totals = _tax_totals(
            {
                "conversion_rate": "1",
                "taxes": [
                    {
                        "description": "Servicios de seguros en general",
                        "tax_amount": "16.00",
                        "dgii_additional_tax_code": "003 - Impuesto Selectivo al Consumo",
                    }
                ],
            }
        )

        self.assertEqual(totals["isc"], Decimal("16.00"))
        self.assertEqual(totals["other"], Decimal("0.00"))

    def test_606_tax_totals_keep_itbis_charge_when_description_says_retention(self):
        totals = _tax_totals(
            {
                "conversion_rate": "1",
                "taxes": [
                    {
                        "account_head": "ITBIS - OPSO",
                        "description": "Retención 100% ITBIS a Proveedor RST",
                        "tax_amount": "1789.56",
                        "add_deduct_tax": "Add",
                    },
                    {
                        "account_head": "230010 - ITBIS retenidos 100% - OPSO",
                        "description": "ITBIS retenidos 100%",
                        "tax_amount": "1789.56",
                        "add_deduct_tax": "Deduct",
                    },
                    {
                        "account_head": "Withholding payable - OPSO",
                        "description": "Withholding tax",
                        "tax_amount": "1491.30",
                        "add_deduct_tax": "Deduct",
                        "is_tax_withholding_account": 1,
                        "dgii_withholding_type": "ISR",
                    },
                ],
            }
        )

        self.assertEqual(totals["itbis"], Decimal("1789.56"))
        self.assertEqual(totals["itbis_withheld"], Decimal("1789.56"))
        self.assertEqual(totals["isr_withheld"], Decimal("1491.30"))

    def test_isr_606_category_select_is_separate_from_ir6_category(self):
        fixture_path = Path(__file__).parents[1] / "dgii_encf" / "fixtures" / "custom_field.json"
        fields = {
            field["name"]: field
            for field in json.loads(fixture_path.read_text(encoding="utf-8"))
            if field.get("dt") == "Tax Withholding Category"
        }

        field = fields["Tax Withholding Category-dgii_606_isr_retention_type"]
        self.assertEqual(field["fieldtype"], "Select")
        self.assertIn("1 - Alquileres", field["options"])
        self.assertIn("8 - Juegos telefónicos", field["options"])
        self.assertIn("9 - Retenciones subsector de ganadería de carne bovina", field["options"])
        self.assertIn("dgii_withholding_type == 'ISR'", field["depends_on"])
        self.assertIn("equivalencias directas", field["description"])

        invoice_field = next(
            field for field in json.loads(fixture_path.read_text(encoding="utf-8"))
            if field.get("dt") == "Purchase Invoice" and field.get("fieldname") == "dgii_606_isr_retention_type"
        )
        self.assertIn("9 - Retenciones subsector de ganadería de carne bovina", invoice_field["options"])

        line_path = (
            Path(__file__).parents[1]
            / "dgii_encf"
            / "dgii_fiscal_reports"
            / "doctype"
            / "dgii_fiscal_report_606_line"
            / "dgii_fiscal_report_606_line.json"
        )
        line_fields = json.loads(line_path.read_text(encoding="utf-8"))["fields"]
        retention_field = next(field for field in line_fields if field["fieldname"] == "isr_retention_type")
        self.assertIn("9 - Retenciones subsector de ganadería de carne bovina", retention_field["options"])

        legacy_line_path = (
            Path(__file__).parents[1]
            / "dgii_encf"
            / "dgii_fiscal_reports"
            / "doctype"
            / "dgii_fiscal_report_line"
            / "dgii_fiscal_report_line.json"
        )
        legacy_fields = json.loads(legacy_line_path.read_text(encoding="utf-8"))["fields"]
        legacy_retention_field = next(
            field for field in legacy_fields if field["fieldname"] == "isr_retention_type"
        )
        self.assertIn("9 - Retenciones subsector de ganadería de carne bovina", legacy_retention_field["options"])

    def test_606_does_not_estimate_itbis_withholding_for_partial_payment(self):
        amount = _get_period_itbis_withheld_amount([{"amount": "59.00", "itbis_withheld_amount": "0.00"}])

        self.assertEqual(amount, Decimal("0.00"))

    def test_606_sums_only_recorded_itbis_withholding_in_the_period(self):
        amount = _get_period_itbis_withheld_amount(
            [
                {"amount": "59.00", "itbis_withheld_amount": "0.00"},
                {"amount": "30.00", "itbis_withheld_amount": "4.50"},
                {"amount": "29.00", "itbis_withheld_amount": "4.50"},
            ]
        )

        self.assertEqual(amount, Decimal("9.00"))

    def test_606_validation_returns_all_row_errors_with_specific_remedies(self):
        row = self._valid_606_row()
        row.update(
            source_document="PUR-TEST-001",
            source_amount="100.00",
            supplier_tax_id="1234567",
            expense_type="",
            goods_amount="90.00",
            payment_method="",
        )

        with self.assertRaises(ReportValidationError) as raised:
            build_606_txt("101010101", "202501", [row])

        diagnostics = raised.exception.diagnostics
        self.assertGreaterEqual(len(diagnostics), 4)
        self.assertTrue(all(error["row"] == 1 for error in diagnostics))
        self.assertTrue(all(error["ncf"] == "B0100000001" for error in diagnostics))
        self.assertTrue(all(error["source_document"] == "PUR-TEST-001" for error in diagnostics))
        self.assertEqual(
            {error["category"] for error in diagnostics},
            {"Identificación fiscal", "Clasificación fiscal", "Forma o distribución de pago", "Importes e impuestos"},
        )
        self.assertTrue(all(error["suggestion"] for error in diagnostics))
        self.assertIn("Posible solución", str(raised.exception))

    def test_607_validation_reports_multiple_issues_and_duplicate_rows(self):
        invalid_row = self._valid_607_row()
        invalid_row.update(
            source_document="SINV-TEST-001",
            buyer_tax_id="",
            identification_type="2 - Cédula",
            income_type="",
            issue_date="2025-02-01",
            cash_amount="117.00",
        )
        duplicate_row = self._valid_607_row()
        duplicate_row["source_document"] = "SINV-TEST-002"

        with self.assertRaises(ReportValidationError) as raised:
            build_607_txt("101010101", "202501", [invalid_row, duplicate_row])

        diagnostics = raised.exception.diagnostics
        self.assertTrue(any(error["row"] == 1 and error["category"] == "Identificación fiscal" for error in diagnostics))
        self.assertTrue(any(error["row"] == 1 and error["category"] == "Clasificación fiscal" for error in diagnostics))
        self.assertTrue(any(error["row"] == 1 and error["category"] == "Fechas" for error in diagnostics))
        duplicate_errors = [error for error in diagnostics if "duplicado" in error["message"]]
        self.assertEqual({error["row"] for error in duplicate_errors}, {1, 2})
        self.assertIn("Posible solución", str(raised.exception))

    def test_generate_txt_returns_structured_global_error_for_empty_report(self):
        report = Mock()
        report.report_type = "606"
        report.company = "Test Company"
        report.fiscal_period = "202501"
        report.get.return_value = []

        with patch(
            "dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report.dgii_fiscal_report.frappe.get_doc",
            return_value=report,
        ):
            response = generate_report_txt("DFR-TEST")

        self.assertEqual(response["report_type"], "606")
        self.assertIsNone(response["validation_errors"][0]["row"])
        self.assertIn("No hay registros", response["validation_errors"][0]["message"])
        self.assertTrue(response["validation_errors"][0]["suggestion"])

    def test_generate_606_txt_uses_dgii_filename_pattern(self):
        report = self._report_for_txt_generation("606", self._valid_606_row())
        saved_file = Mock(file_url="/private/files/DGII_F_606_00112226261_202612.TXT")
        saved_file.name = None
        frappe_mock = Mock()
        frappe_mock.get_doc.return_value = report
        frappe_mock.new_doc.return_value = saved_file
        frappe_mock.db.get_all.return_value = []
        frappe_mock.db.get_value.side_effect = lambda doctype, *args, **kwargs: (
            "00112226261" if doctype == "Company" else None
        )

        with (
            patch(
                "dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report.dgii_fiscal_report.frappe",
                frappe_mock,
            ),
        ):
            response = generate_report_txt("DFR-TEST")

        self.assertIn("file_url", response, response)
        self.assertEqual(response["file_url"], "/private/files/DGII_F_606_00112226261_202612.TXT")
        self.assertEqual(saved_file.file_name, "DGII_F_606_00112226261_202612.TXT")

    def test_new_report_txt_file_keeps_canonical_name_instead_of_hash_suffix(self):
        filename = "DGII_F_606_00112226261_202612.TXT"
        canonical_url = f"/private/files/{filename}"
        report = Mock()
        report.name = "DFR-TEST"
        report_file = Mock()
        report_file.name = None
        report_file.flags = Mock()
        frappe_mock = Mock()
        frappe_mock.new_doc.return_value = report_file
        frappe_mock.db.get_all.return_value = []
        frappe_mock.db.get_value.return_value = None

        with (
            patch(
                "dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report.dgii_fiscal_report.frappe",
                frappe_mock,
            ),
        ):
            saved_file = _save_report_txt_file(report, filename, b"606|00112226261|202612|1\r\n")

        self.assertIs(saved_file, report_file)
        self.assertEqual(report_file.file_name, filename)
        self.assertEqual(report_file.file_url, canonical_url)
        self.assertEqual(report_file.is_private, 1)
        self.assertTrue(report_file.content_hash)
        report_file.write_file.assert_called_once()
        report_file.insert.assert_called_once_with(ignore_permissions=True)

    def test_review_pdf_attachment_is_private_and_linked_to_the_report(self):
        report = Mock()
        report.doctype = "DGII Fiscal Report 606"
        report.name = "DFR-606-2026-00001"
        report_file = Mock()
        report_file.name = None
        report_file.flags = Mock()
        frappe_mock = Mock()
        frappe_mock.new_doc.return_value = report_file
        frappe_mock.db.get_all.return_value = []
        frappe_mock.db.get_value.return_value = None

        with patch(
            "dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report.dgii_fiscal_report.frappe",
            frappe_mock,
        ):
            saved_file = _save_report_attachment(
                report,
                "DGII_F_606_101010101_202612_REVISION.pdf",
                b"%PDF-test",
                "review_pdf",
            )

        self.assertIs(saved_file, report_file)
        self.assertEqual(report_file.attached_to_doctype, "DGII Fiscal Report 606")
        self.assertEqual(report_file.attached_to_name, "DFR-606-2026-00001")
        self.assertEqual(report_file.file_url, "/private/files/DGII_F_606_101010101_202612_REVISION.pdf")
        self.assertEqual(report_file.is_private, 1)
        self.assertEqual(report_file.content_type, "application/pdf")
        report_file.insert.assert_called_once_with(ignore_permissions=True)

    def test_regenerating_606_reuses_the_report_file_without_hash_suffix(self):
        filename = "DGII_F_606_00112226261_202612.TXT"
        canonical_url = f"/private/files/{filename}"
        existing_url = "/private/files/DGII_F_606_00112226261_202612a810e1.TXT"
        report = self._report_for_txt_generation("606", self._valid_606_row())
        report.report_file = existing_url
        existing_file = Mock(
            name="FILE-EXISTING",
            file_name="DGII_F_606_00112226261_202612a810e1.TXT",
            file_url=existing_url,
            is_private=1,
        )
        existing_file.get_content.return_value = b"previous content"
        frappe_mock = Mock()
        frappe_mock.db.get_all.return_value = []
        frappe_mock.get_doc.side_effect = lambda doctype, name: (
            report if doctype == "DGII Fiscal Report" else existing_file
        )
        frappe_mock.db.get_value.side_effect = lambda doctype, filters, fieldname: (
            "00112226261"
            if doctype == "Company"
            else "FILE-EXISTING"
            if filters.get("file_url") == existing_url
            else None
        )

        with (
            patch(
                "dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report.dgii_fiscal_report.frappe",
                frappe_mock,
            ),
        ):
            response = generate_report_txt("DFR-TEST")

        self.assertEqual(response["file_url"], canonical_url)
        self.assertEqual(existing_file.file_name, filename)
        self.assertEqual(existing_file.file_url, canonical_url)
        self.assertEqual(existing_file.flags.original_content, b"previous content")
        existing_file.write_file.assert_called_once()
        existing_file.save.assert_called_once_with(ignore_permissions=True)

    def test_generate_607_audit_txt_uses_dgii_filename_pattern_and_keeps_audit_suffix(self):
        report = self._report_for_txt_generation("607", self._valid_607_row(), include_ecf_for_audit=True)
        report.report_environment = "TesteCF"
        saved_file = Mock(file_url="/private/files/DGII_F_607_00112226261_202612_AUDITORIA_TesteCF.TXT")
        saved_file.name = None
        frappe_mock = Mock()
        frappe_mock.get_doc.return_value = report
        frappe_mock.new_doc.return_value = saved_file
        frappe_mock.db.get_all.return_value = []
        frappe_mock.db.get_value.side_effect = lambda doctype, *args, **kwargs: (
            "00112226261" if doctype == "Company" else None
        )

        with (
            patch(
                "dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report.dgii_fiscal_report.frappe",
                frappe_mock,
            ),
            patch(
                "dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report.dgii_fiscal_report._validate_audit_ecf_rows"
            ),
        ):
            response = generate_report_txt("DFR-TEST")

        self.assertIn("file_url", response, response)
        self.assertEqual(
            response["file_url"],
            "/private/files/DGII_F_607_00112226261_202612_AUDITORIA_TesteCF.TXT",
        )

    def test_regenerating_607_audit_txt_reuses_file_without_hash_suffix(self):
        filename = "DGII_F_607_00112226261_202612_AUDITORIA_TesteCF.TXT"
        canonical_url = f"/private/files/{filename}"
        existing_url = "/private/files/DGII_F_607_00112226261_202612_AUDITORIA_TesteCFa810e1.TXT"
        report = self._report_for_txt_generation("607", self._valid_607_row(), include_ecf_for_audit=True)
        report.report_environment = "TesteCF"
        report.report_file = existing_url
        existing_file = Mock(
            name="FILE-EXISTING",
            file_name="DGII_F_607_00112226261_202612_AUDITORIA_TesteCFa810e1.TXT",
            file_url=existing_url,
            is_private=1,
        )
        existing_file.get_content.return_value = b"previous content"
        frappe_mock = Mock()
        frappe_mock.db.get_all.return_value = []
        frappe_mock.get_doc.side_effect = lambda doctype, name: (
            report if doctype == "DGII Fiscal Report" else existing_file
        )
        frappe_mock.db.get_value.side_effect = lambda doctype, filters, fieldname: (
            "00112226261"
            if doctype == "Company"
            else "FILE-EXISTING"
            if filters.get("file_url") == existing_url
            else None
        )

        with (
            patch(
                "dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report.dgii_fiscal_report.frappe",
                frappe_mock,
            ),
            patch(
                "dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report.dgii_fiscal_report._validate_audit_ecf_rows"
            ),
        ):
            response = generate_report_txt("DFR-TEST")

        self.assertEqual(response["file_url"], canonical_url)
        self.assertEqual(existing_file.file_name, filename)
        self.assertEqual(existing_file.file_url, canonical_url)
        self.assertEqual(existing_file.flags.original_content, b"previous content")
        existing_file.write_file.assert_called_once()
        existing_file.save.assert_called_once_with(ignore_permissions=True)

    def _report_for_txt_generation(self, report_type, row, include_ecf_for_audit=False):
        row["issue_date"] = "2026-12-15"
        report = Mock()
        report.report_type = report_type
        report.company = "Test Company"
        report.fiscal_period = "202612"
        report.report_environment = "TesteCF"
        report.name = "DFR-TEST"
        report.report_file = None
        report.get.side_effect = lambda fieldname: (
            [Mock(as_dict=Mock(return_value=row))]
            if fieldname == "rows"
            else include_ecf_for_audit if fieldname == "include_ecf_for_audit" else None
        )
        return report

    def test_error_dialog_escapes_server_values_before_rendering(self):
        asset = Path(__file__).parents[1] / "dgii_encf" / "public" / "js" / "dgii_fiscal_report.js"
        script = asset.read_text(encoding="utf-8")
        self.assertIn("result.validation_errors", script)
        self.assertIn("error.category", script)
        self.assertIn("error.suggestion", script)
        self.assertIn("frappe.utils.escape_html", script)
    def test_identification_type_uses_report_select_option_labels(self):
        self.assertEqual(_identification("101010101"), ("1 - RNC", "101010101"))
        self.assertEqual(_identification("001-0101010-1"), ("2 - Cédula", "00101010101"))
        self.assertEqual(_identification("P123456"), ("3 - Pasaporte / ID tributaria", "P123456"))
        self.assertEqual(_identification(""), ("", ""))

        row = self._valid_606_row()
        row["supplier_tax_id"] = "00101010101"
        row["identification_type"] = _identification(row["supplier_tax_id"])[0]
        fields = build_606_txt("101010101", "202501", [row]).splitlines()[1].split("|")
        self.assertEqual(fields[0:2], ["00101010101", "2"])

    def test_606_writes_pipe_delimited_header_and_all_detail_columns(self):
        row = {
            "supplier_tax_id": "101-01010-1",
            "identification_type": "1",
            "expense_type": "2 - Trabajos, suministros y servicios",
            "ncf": "B0100000001",
            "issue_date": "2025-01-15",
            "services_amount": "100.50",
            "goods_amount": "200.00",
            "itbis_amount": "54.09",
            "itbis_withheld": "0",
            "itbis_proportionality": "0",
            "itbis_cost": "0",
            "itbis_perceived": "0",
            "isr_withheld": "0",
            "isr_perceived": "0",
            "isc_amount": "0",
            "other_taxes": "0",
            "legal_tip": "0",
            "payment_method": "4",
        }

        output = build_606_txt("999999999", "202501", [row])
        lines = output.splitlines()

        self.assertEqual(lines[0], "606|999999999|202501|1")
        fields = lines[1].split("|")
        self.assertEqual(len(fields), 23)
        self.assertEqual(fields[15], "")
        self.assertEqual(fields[18], "")
        self.assertEqual(
            fields,
            [
                "101010101", "1", "02", "B0100000001", "", "20250115", "",
                "100.50", "200.00", "300.50", "54.09", "0.00", "0.00", "0.00",
                "54.09", "", "", "0.00", "", "0.00", "0.00", "0.00", "04",
            ],
        )
        self.assertTrue(output.endswith("\r\n"))

    def test_606_rejects_missing_expense_classification_and_retention_payment_date(self):
        row = self._valid_606_row()
        row["expense_type"] = ""
        with self.assertRaisesRegex(ValueError, "clasificación"):
            build_606_txt("101010101", "202501", [row])

        row = self._valid_606_row()
        row["itbis_withheld"] = "18.00"
        with self.assertRaisesRegex(ValueError, "fecha de pago"):
            build_606_txt("101010101", "202501", [row])

    def test_606_serializes_classification_retention_and_payment_codes_as_two_digits(self):
        row = self._valid_606_row()
        row.update(
            expense_type="9 - Compras y gastos que formarán parte del costo de venta",
            isr_retention_type="2 - Honorarios por servicios",
            isr_withheld="10.00",
            payment_date="2025-01-20",
            payment_method="4 - Compra a crédito",
        )

        fields = build_606_txt("101010101", "202501", [row]).splitlines()[1].split("|")

        self.assertEqual(len(fields), 23)
        self.assertEqual((fields[2], fields[16], fields[22]), ("09", "02", "04"))

    def test_606_serializes_bovine_subsector_withholding_as_type_nine(self):
        row = self._valid_606_row()
        row.update(
            isr_retention_type="9 - Retenciones subsector de ganadería de carne bovina",
            isr_withheld="10.00",
            payment_date="2025-01-20",
        )

        fields = build_606_txt("101010101", "202501", [row]).splitlines()[1].split("|")

        self.assertEqual(fields[16], "09")

    def test_606_accepts_prior_invoice_date_only_for_current_period_withholding(self):
        row = self._valid_606_row()
        row.update(issue_date="2024-12-15", payment_date="2025-01-20", itbis_withheld="18.00")

        fields = build_606_txt("101010101", "202501", [row]).splitlines()[1].split("|")
        self.assertEqual(fields[5:7], ["20241215", "20250120"])

        row["itbis_withheld"] = "0.00"
        with self.assertRaisesRegex(ValueError, "período AAAAMM"):
            build_606_txt("101010101", "202501", [row])

    def test_606_rejects_nonzero_perceived_tax_fields(self):
        for field in ("itbis_perceived", "isr_perceived"):
            with self.subTest(field=field):
                row = self._valid_606_row()
                row[field] = "0.01"
                with self.assertRaisesRegex(ValueError, "campos de impuestos percibidos"):
                    build_606_txt("101010101", "202501", [row])

    def test_607_writes_23_columns_and_reconciles_payment_split(self):
        row = {
            "buyer_tax_id": "101010101",
            "identification_type": "1",
            "ncf": "B0100000001",
            "income_type": "1 - Ingresos por operaciones (no financieros)",
            "issue_date": "2025-01-15",
            "amount": "100.00",
            "itbis_amount": "18.00",
            "itbis_withheld": "0",
            "itbis_perceived": "0",
            "isr_withheld": "0",
            "isr_perceived": "0",
            "isc_amount": "0",
            "other_taxes": "0",
            "legal_tip": "0",
            "cash_amount": "118.00",
            "bank_amount": "0",
            "card_amount": "0",
            "credit_amount": "0",
            "gift_amount": "0",
            "barter_amount": "0",
            "other_payment_amount": "0",
            "gross_total": "118.00",
        }

        output = build_607_txt("999999999", "202501", [row])
        lines = output.splitlines()

        self.assertEqual(lines[0], "607|999999999|202501|1")
        fields = lines[1].split("|")
        self.assertEqual(len(fields), 23)
        self.assertEqual(fields[:9], ["101010101", "1", "B0100000001", "", "1", "20250115", "", "100.00", "18.00"])
        self.assertEqual(fields[9:16], ["0.00", "", "0.00", "", "0.00", "0.00", "0.00"])
        self.assertEqual(fields[16:], ["118.00", "0.00", "0.00", "0.00", "0.00", "0.00", "0.00"])

        row["cash_amount"] = "117.99"
        with self.assertRaisesRegex(ValueError, "deben sumar"):
            build_607_txt("101010101", "202501", [row])

    def test_607_rejects_nonzero_perceived_tax_fields(self):
        for field in ("itbis_perceived", "isr_perceived"):
            with self.subTest(field=field):
                row = self._valid_607_row()
                row[field] = "0.01"
                with self.assertRaisesRegex(ValueError, "campos de impuestos percibidos"):
                    build_607_txt("101010101", "202501", [row])

    def test_607_reports_retention_separately_from_payment_distribution(self):
        row = self._valid_607_row()
        row.update(itbis_withheld="18.00", retention_date="2025-01-20")
        fields = build_607_txt("101010101", "202501", [row]).splitlines()[1].split("|")
        self.assertEqual(fields[9], "18.00")
        self.assertEqual(fields[16], "118.00")

    def test_607_accepts_prior_invoice_date_only_for_current_period_withholding(self):
        row = self._valid_607_row()
        row.update(issue_date="2024-12-15", retention_date="2025-01-20", itbis_withheld="18.00")

        fields = build_607_txt("101010101", "202501", [row]).splitlines()[1].split("|")
        self.assertEqual(fields[5:7], ["20241215", "20250120"])

        row["itbis_withheld"] = "0.00"
        row["retention_date"] = ""
        with self.assertRaisesRegex(ReportValidationError, "período AAAAMM"):
            build_607_txt("101010101", "202501", [row])

    def test_607_excludes_electronic_invoices_and_requires_manual_ncf(self):
        self.assertFalse(is_reportable_607_invoice({"dgii_ecf_type": "31", "dgii_607_ncf": "B0100000001"}))
        self.assertFalse(is_reportable_607_invoice({"dgii_607_ncf": "E310000000001"}))
        self.assertFalse(is_reportable_607_invoice({"dgii_607_ncf": ""}))
        self.assertTrue(is_reportable_607_invoice({"dgii_607_ncf": "B0100000001"}))

    def test_selected_environment_controls_ecf_acceptance(self):
        test_document = {"dgii_status": "Aceptado", "dgii_environment": "TesteCF"}
        self.assertTrue(is_accepted_ecf(test_document, "TesteCF"))
        self.assertFalse(is_accepted_ecf(test_document, "eCF"))
        self.assertFalse(is_accepted_ecf({**test_document, "dgii_status": "En proceso"}, "TesteCF"))

        received = {
            "dgii_ecf_status": "Aceptado condicional",
            "dgii_ecf_status_checked_at": "2025-01-20 12:00:00",
            "dgii_ecf_status_environment": "TesteCF",
        }
        self.assertTrue(is_accepted_received_ecf(received, "TesteCF"))
        self.assertFalse(is_accepted_received_ecf(received, "eCF"))

    def test_607_includes_only_accepted_ecf_in_selected_internal_audit(self):
        invoice = {
            "dgii_ecf_type": "31",
            "ecf_document": {
                "encf": "E310000000001",
                "dgii_status": "Aceptado",
                "dgii_environment": "TesteCF",
            },
        }
        self.assertFalse(is_reportable_607_invoice(invoice))
        self.assertTrue(is_reportable_607_invoice(invoice, include_ecf_for_audit=True, report_environment="TesteCF"))
        self.assertFalse(is_reportable_607_invoice(invoice, include_ecf_for_audit=True, report_environment="eCF"))
        invoice["ecf_document"]["dgii_status"] = "Rechazado"
        self.assertFalse(is_reportable_607_invoice(invoice, include_ecf_for_audit=True, report_environment="TesteCF"))

    def test_small_accepted_ecf32_is_in_ofv_summary_not_607_audit_detail(self):
        rows, _, _, summary_count, summary_total, summary_itbis, _ = self._load_sales_invoice_summary(
            "249999.99", ncf="E320000000001", ecf_type="32"
        )

        self.assertEqual(rows, [])
        self.assertEqual(summary_count, 1)
        self.assertEqual(summary_total, Decimal("211864.40"))
        self.assertEqual(summary_itbis, Decimal("38135.59"))

    def test_ecf32_at_250000_remains_in_607_audit_detail(self):
        rows, _, _, summary_count, summary_total, summary_itbis, _ = self._load_sales_invoice_summary(
            "250000.00", ncf="E320000000001", ecf_type="32"
        )

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["ncf"], "E320000000001")
        self.assertEqual(summary_count, 0)
        self.assertEqual(summary_total, Decimal("0.00"))
        self.assertEqual(summary_itbis, Decimal("0.00"))

    def test_b02_over_threshold_is_in_detail_and_summary_without_itbis_in_total(self):
        rows, _, _, summary_count, summary_total, summary_itbis, payment_totals = self._load_sales_invoice_summary(
            "270000.00",
            ncf="B0200000001",
            payment_entries=[{"payment_method": "Efectivo", "amount": "100.00"}],
        )

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["ncf"], "B0200000001")
        self.assertEqual(summary_count, 1)
        self.assertEqual(summary_total, Decimal("228813.56"))
        self.assertEqual(summary_itbis, Decimal("41186.44"))
        self.assertEqual(payment_totals["cash_amount"], Decimal("100.00"))
        self.assertEqual(payment_totals["credit_amount"], Decimal("269900.00"))
        self.assertEqual(rows[0]["cash_amount"], "100.00")

    def test_small_b02_is_in_summary_without_itbis_and_not_in_detail(self):
        rows, _, _, summary_count, summary_total, summary_itbis, _ = self._load_sales_invoice_summary(
            "249999.99", ncf="B0200000001"
        )

        self.assertEqual(rows, [])
        self.assertEqual(summary_count, 1)
        self.assertEqual(summary_total, Decimal("211864.40"))
        self.assertEqual(summary_itbis, Decimal("38135.59"))

    def test_b02_consumer_summary_aggregates_dgii_payment_categories(self):
        result = self._load_sales_invoice_summary(
            "249999.99",
            ncf="B0200000001",
            payment_entries=[
                {"payment_method": "Efectivo", "amount": "100.00"},
                {"payment_method": "Transferencia", "amount": "50.00"},
                {"payment_method": "Tarjeta de crédito", "amount": "25.00"},
                {"payment_method": "Bono o certificado de regalo", "amount": "10.00"},
                {"payment_method": "Permuta", "amount": "5.00"},
                {"payment_method": "Otra forma", "amount": "2.00"},
            ],
        )

        rows, _, _, summary_count, _, _, payment_totals = result
        self.assertEqual(rows, [])
        self.assertEqual(summary_count, 1)
        self.assertEqual(payment_totals["cash_amount"], Decimal("100.00"))
        self.assertEqual(payment_totals["bank_amount"], Decimal("50.00"))
        self.assertEqual(payment_totals["card_amount"], Decimal("25.00"))
        self.assertEqual(payment_totals["credit_amount"], Decimal("249807.99"))
        self.assertEqual(payment_totals["gift_amount"], Decimal("10.00"))
        self.assertEqual(payment_totals["barter_amount"], Decimal("5.00"))
        self.assertEqual(payment_totals["other_payment_amount"], Decimal("2.00"))
        self.assertEqual(payment_totals["unclassified_amount"], Decimal("0.00"))
        self.assertEqual(
            sum(
                payment_totals[field]
                for field in (
                    "cash_amount",
                    "bank_amount",
                    "card_amount",
                    "credit_amount",
                    "gift_amount",
                    "barter_amount",
                    "other_payment_amount",
                )
            ),
            Decimal("249999.99"),
        )

    def test_b02_summary_flags_unclassified_payments(self):
        result = self._load_sales_invoice_summary(
            "118.00",
            ncf="B0200000001",
            payment_entries=[{"payment_method": "Método no clasificado", "amount": "50.00"}],
        )

        payment_totals = result[6]
        self.assertEqual(payment_totals["credit_amount"], Decimal("68.00"))
        self.assertEqual(payment_totals["unclassified_amount"], Decimal("50.00"))

    def test_small_ecf32_audit_summary_aggregates_payment_categories(self):
        result = self._load_sales_invoice_summary(
            "249999.99",
            ncf="E320000000001",
            ecf_type="32",
            payment_entries=[
                {"payment_method": "Tarjeta de débito", "amount": "300.00"},
                {"payment_method": "Cheque", "amount": "200.00"},
            ],
        )

        rows, _, _, summary_count, _, _, payment_totals = result
        self.assertEqual(rows, [])
        self.assertEqual(summary_count, 1)
        self.assertEqual(payment_totals["card_amount"], Decimal("300.00"))
        self.assertEqual(payment_totals["bank_amount"], Decimal("200.00"))
        self.assertEqual(payment_totals["credit_amount"], Decimal("249499.99"))

    def test_607_load_defaults_income_type_and_maps_posted_payment_entries(self):
        rows, *_ = self._load_sales_invoice_summary(
            "118.00",
            ncf="B0100000001",
            income_type="",
            invoice_fields={
                "dgii_607_retention_date": "2025-01-18",
                "conversion_rate": "2",
                "taxes": [
                    frappe._dict(
                        account_head="ITBIS - TEST",
                        description="ITBIS",
                        base_tax_amount_after_discount_amount="18.00",
                    ),
                    frappe._dict(
                        account_head="ITBIS Retenido - TEST",
                        description="ITBIS retenido",
                        is_tax_withholding_account=1,
                        base_tax_amount_after_discount_amount="-18.00",
                    ),
                ],
            },
            payment_entries=[
                {"payment_method": "Efectivo", "amount": "50.00", "posting_date": "2025-01-19"},
                {"payment_method": "Transferencia", "amount": "68.00", "posting_date": "2025-01-20"},
            ],
            retention_entries=[
                {
                    "itbis_withheld_amount": "18.00",
                    "isr_withheld_amount": "0.00",
                    "posting_date": "2025-01-20",
                }
            ],
        )

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["income_type"], "1 - Ingresos por operaciones (no financieros)")
        self.assertEqual(rows[0]["retention_date"], "2025-01-20")
        self.assertEqual(rows[0]["cash_amount"], "50.00")
        self.assertEqual(rows[0]["bank_amount"], "68.00")
        self.assertEqual(rows[0]["credit_amount"], "0.00")

    def test_607_retention_date_uses_latest_customer_receipt_for_partial_payments(self):
        rows, *_ = self._load_sales_invoice_summary(
            "118.00",
            ncf="B0100000001",
            invoice_fields={
                "dgii_607_retention_date": "2025-01-16",
                "taxes": [
                    frappe._dict(
                        account_head="ITBIS - TEST",
                        description="ITBIS",
                        base_tax_amount_after_discount_amount="18.00",
                    ),
                    frappe._dict(
                        account_head="ITBIS Retenido - TEST",
                        description="ITBIS retenido",
                        is_tax_withholding_account=1,
                        base_tax_amount_after_discount_amount="-18.00",
                    ),
                    frappe._dict(
                        account_head="ISR Retenido - TEST",
                        description="ISR retenido",
                        is_tax_withholding_account=1,
                        base_tax_amount_after_discount_amount="-15.00",
                    ),
                ],
            },
            payment_entries=[
                {"payment_method": "Efectivo", "amount": "50.00", "posting_date": "2025-01-20"},
                {"payment_method": "Transferencia", "amount": "68.00", "posting_date": "2025-01-25"},
            ],
            retention_entries=[
                {
                    "itbis_withheld_amount": "9.00",
                    "isr_withheld_amount": "2.00",
                    "posting_date": "2025-01-20",
                },
                {
                    "itbis_withheld_amount": "9.00",
                    "isr_withheld_amount": "3.00",
                    "posting_date": "2025-01-25",
                },
            ],
        )

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["itbis_withheld"], "18.00")
        self.assertEqual(rows[0]["isr_withheld"], "5.00")
        self.assertEqual(rows[0]["payment_date"], "2025-01-25")
        self.assertEqual(rows[0]["retention_date"], "2025-01-25")
        fields = build_607_txt("101010101", "202501", rows).splitlines()[1].split("|")
        self.assertEqual(fields[6], "20250125")

    def test_607_does_not_report_invoice_tax_as_retention_without_recorded_customer_withholding(self):
        rows, *_ = self._load_sales_invoice_summary(
            "118.00",
            ncf="B0100000001",
            invoice_fields={
                "dgii_607_retention_date": "2025-01-20",
                "taxes": [
                    frappe._dict(
                        account_head="ITBIS - TEST",
                        description="ITBIS",
                        base_tax_amount_after_discount_amount="18.00",
                    ),
                    frappe._dict(
                        account_head="ITBIS Retenido - TEST",
                        description="ITBIS retenido",
                        is_tax_withholding_account=1,
                        base_tax_amount_after_discount_amount="-18.00",
                    ),
                ],
            },
        )

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["itbis_withheld"], "0.00")
        self.assertEqual(rows[0]["isr_withheld"], "0.00")
        self.assertFalse(rows[0]["retention_date"])
        self.assertIn("B0100000001", build_607_txt("101010101", "202501", rows))

    def test_607_reincludes_prior_invoice_only_for_retention_recorded_in_report_period(self):
        rows, *_ = self._load_sales_invoice_summary(
            "118.00",
            ncf="B0100000001",
            invoice_fields={"posting_date": "2024-12-15"},
            payment_entries=[
                {"payment_method": "Transferencia", "amount": "59.00", "posting_date": "2025-01-25"}
            ],
            retention_entries=[
                {
                    "itbis_withheld_amount": "9.00",
                    "isr_withheld_amount": "0.00",
                    "posting_date": "2025-01-25",
                }
            ],
        )

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["issue_date"], "2024-12-15")
        self.assertEqual(rows[0]["itbis_withheld"], "9.00")
        self.assertEqual(rows[0]["retention_date"], "2025-01-25")
        fields = build_607_txt("101010101", "202501", rows).splitlines()[1].split("|")
        self.assertEqual(fields[5:7], ["20241215", "20250125"])

    def test_607_does_not_reinclude_prior_invoice_for_payment_without_retention(self):
        rows, *_ = self._load_sales_invoice_summary(
            "118.00",
            ncf="B0100000001",
            invoice_fields={"posting_date": "2024-12-15"},
            payment_entries=[
                {"payment_method": "Transferencia", "amount": "118.00", "posting_date": "2025-01-25"}
            ],
        )

        self.assertEqual(rows, [])

    def test_607_credit_note_amounts_are_positive_while_source_invoice_is_negative(self):
        rows, *_ = self._load_sales_invoice_summary(
            "-118.00",
            ncf="E340000000001",
            ecf_type="34",
            invoice_fields={
                "is_return": 1,
                "dgii_607_modified_ncf": "E310000000001",
                "base_rounded_total": "-118.00",
                "rounded_total": "-118.00",
                "outstanding_amount": "-118.00",
            },
        )

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["gross_total"], "118.00")
        self.assertEqual(rows[0]["amount"], "100.00")
        self.assertEqual(rows[0]["itbis_amount"], "18.00")
        self.assertEqual(rows[0]["credit_amount"], "118.00")

        txt_line = build_607_txt("101010101", "202501", rows, include_ecf_for_audit=True).splitlines()[1]
        self.assertNotIn("-", txt_line)

    def test_606_load_maps_payment_entries_and_payment_date(self):
        invoice_ref = frappe._dict(name="PI-TEST-0001", bill_date="2024-12-15", posting_date="2024-12-15")
        invoice = frappe._dict(
            name="PI-TEST-0001",
            supplier="SUPPLIER-TEST",
            tax_id="000000000",
            bill_no="B0100000001",
            bill_date="2024-12-15",
            posting_date="2024-12-15",
            is_return=0,
            base_net_total="0.00",
            net_total="50.00",
            base_grand_total="0.00",
            grand_total="59.00",
            base_outstanding_amount="0.00",
            conversion_rate=2,
            taxes=[
                frappe._dict(
                    account_head="ITBIS - TEST",
                    description="ITBIS",
                    base_tax_amount_after_discount_amount="18.00",
                ),
                frappe._dict(
                    account_head="ITBIS Retenido por Pagar - TEST",
                    description="ITBIS Retenido por Pagar",
                    tax_amount_after_discount_amount="-9.00",
                    base_tax_amount_after_discount_amount="-18.00",
                    category="Total",
                    add_deduct_tax="Deduct",
                ),
            ],
            items=[frappe._dict(dgii_isr_withheld="5.00")],
            dgii_606_expense_type="2 - Trabajos, suministros y servicios",
            dgii_606_services_amount="20.00",
            dgii_606_goods_amount="30.00",
            dgii_606_itbis_proportionality="0.50",
            dgii_606_itbis_cost="1.00",
            dgii_606_isr_retention_type="2 - Honorarios por servicios",
        )

        def fake_get_all(doctype, **kwargs):
            if doctype == "Purchase Invoice":
                filters = kwargs.get("filters", {})
                if "name" in filters:
                    return [invoice_ref]
                bill_date_filter = filters.get("bill_date")
                if bill_date_filter == ["is", "not set"]:
                    return []
                if bill_date_filter and bill_date_filter[0] == "between":
                    return (
                        [invoice_ref]
                        if bill_date_filter[1][0] <= invoice_ref.bill_date <= bill_date_filter[1][1]
                        else []
                    )
                return []
            if doctype == "Payment Entry":
                return []
            if doctype == "ECF Document":
                return []
            raise AssertionError(f"Consulta inesperada: {doctype}")

        with (
            patch.object(frappe, "get_all", side_effect=fake_get_all),
            patch.object(frappe, "get_doc", return_value=invoice),
            patch(
                "dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report.dgii_fiscal_report.get_invoice_payment_entries",
                return_value={
                    "PI-TEST-0001": [
                        {"payment_method": "Cheque", "amount": "60.00", "posting_date": "2025-01-20"},
                        {"payment_method": "Cheque", "amount": "48.00", "posting_date": "2025-01-25"},
                        {"payment_method": "Cheque", "amount": "10.00", "posting_date": "2025-01-28"},
                    ]
                },
            ),
            patch(
                "dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report.dgii_fiscal_report.get_purchase_invoice_payment_entries_for_period",
                return_value={
                    "PI-TEST-0001": [
                        {
                            "payment_method": "Cheque",
                            "amount": "60.00",
                            "posting_date": "2025-01-20",
                            "itbis_withheld_amount": "9.00",
                            "isr_withheld_amount": "2.00",
                        },
                        {
                            "payment_method": "Cheque",
                            "amount": "48.00",
                            "posting_date": "2025-01-25",
                            "itbis_withheld_amount": "9.00",
                            "isr_withheld_amount": "3.00",
                        },
                        {
                            "payment_method": "Cheque",
                            "amount": "10.00",
                            "posting_date": "2025-01-28",
                            "itbis_withheld_amount": "0.00",
                            "isr_withheld_amount": "0.00",
                        },
                    ]
                },
            ),
            patch(
                "dgii_encf.dgii_fiscal_reports.payment_withholding.get_invoice_606_isr_retention_type",
                return_value="3 - Otras rentas",
            ),
        ):
            rows, ignored, unaccepted = _get_purchase_invoice_rows(
                "TEST-COMPANY", "2025-01-01", "2025-01-31", "TesteCF"
            )

        self.assertEqual((ignored, unaccepted), (0, 0))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["source_document"], "PI-TEST-0001")
        self.assertEqual(rows[0]["source_amount"], "100.00")
        self.assertEqual(rows[0]["gross_total"], "136.00")
        self.assertEqual(rows[0]["itbis_withheld"], "18.00")
        self.assertEqual(rows[0]["issue_date"], "2024-12-15")
        self.assertEqual(rows[0]["expense_type"], "2 - Trabajos, suministros y servicios")
        self.assertEqual(rows[0]["services_amount"], "40.00")
        self.assertEqual(rows[0]["goods_amount"], "60.00")
        self.assertEqual(rows[0]["payment_date"], "2025-01-25")
        self.assertEqual(rows[0]["payment_method"], "2 - Cheques/transferencias/depósito")
        self.assertEqual(rows[0]["itbis_proportionality"], "1.00")
        self.assertEqual(rows[0]["itbis_cost"], "2.00")
        self.assertEqual(rows[0]["isr_withheld"], "5.00")
        self.assertEqual(rows[0]["isr_retention_type"], "3 - Otras rentas")
        txt_fields = build_606_txt("101010101", "202501", rows).splitlines()[1].split("|")
        self.assertEqual(len(txt_fields), 23)
        self.assertEqual(txt_fields[5:10], ["20241215", "20250125", "40.00", "60.00", "100.00"])

    def test_606_gross_total_adds_back_invoice_withholdings_without_changing_payment_basis(self):
        invoice_ref = frappe._dict(name="PI-WITHHOLDING-0001", bill_date="2026-12-27", posting_date="2026-12-27")
        invoice = frappe._dict(
            name="PI-WITHHOLDING-0001",
            supplier="SUPPLIER-TEST",
            tax_id="101010101",
            bill_no="B0100000001",
            bill_date="2026-12-27",
            posting_date="2026-12-27",
            is_return=0,
            base_net_total="9942.00",
            net_total="9942.00",
            base_grand_total="8450.70",
            grand_total="8450.70",
            base_rounded_total="8450.70",
            rounded_total="8450.70",
            base_outstanding_amount="0.00",
            conversion_rate=1,
            taxes=[
                frappe._dict(
                    account_head="ITBIS - TEST",
                    description="ITBIS",
                    base_tax_amount_after_discount_amount="1789.56",
                    add_deduct_tax="Add",
                ),
                frappe._dict(
                    account_head="ITBIS Retenido por Pagar - TEST",
                    description="Retención ITBIS",
                    base_tax_amount_after_discount_amount="1789.56",
                    add_deduct_tax="Deduct",
                ),
                frappe._dict(
                    account_head="ISR Retenido por Pagar - TEST",
                    description="Retención ISR",
                    base_tax_amount_after_discount_amount="1491.30",
                    add_deduct_tax="Deduct",
                    is_tax_withholding_account=1,
                ),
            ],
            dgii_606_expense_type="2 - Trabajos, suministros y servicios",
            dgii_606_services_amount="9942.00",
            dgii_606_goods_amount="0.00",
        )

        def fake_get_all(doctype, **kwargs):
            if doctype == "Purchase Invoice":
                filters = kwargs.get("filters", {})
                if "name" in filters:
                    return [invoice_ref]
                bill_date_filter = filters.get("bill_date")
                if bill_date_filter == ["is", "not set"]:
                    return []
                if bill_date_filter and bill_date_filter[0] == "between":
                    return [invoice_ref]
                return []
            if doctype in {"Payment Entry", "ECF Document"}:
                return []
            raise AssertionError(f"Consulta inesperada: {doctype}")

        with (
            patch.object(frappe, "get_all", side_effect=fake_get_all),
            patch.object(frappe, "get_doc", return_value=invoice),
            patch(
                "dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report.dgii_fiscal_report.get_invoice_payment_entries",
                return_value={
                    "PI-WITHHOLDING-0001": [
                        {"payment_method": "Cheque", "amount": "8450.70", "posting_date": "2026-12-27"}
                    ]
                },
            ),
            patch(
                "dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report.dgii_fiscal_report.get_purchase_invoice_payment_entries_for_period",
                return_value={
                    "PI-WITHHOLDING-0001": [
                        {
                            "payment_method": "Cheque",
                            "amount": "8450.70",
                            "posting_date": "2026-12-27",
                            "itbis_withheld_amount": "1789.56",
                            "isr_withheld_amount": "1491.30",
                        }
                    ]
                },
            ),
            patch(
                "dgii_encf.dgii_fiscal_reports.payment_withholding.get_invoice_606_isr_retention_type",
                return_value="2 - Honorarios por servicios",
            ),
        ):
            rows, ignored, unaccepted = _get_purchase_invoice_rows(
                "TEST-COMPANY", "2026-12-01", "2026-12-31", "TesteCF"
            )

        self.assertEqual((ignored, unaccepted), (0, 0))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["source_amount"], "9942.00")
        self.assertEqual(rows[0]["gross_total"], "11731.56")
        self.assertEqual(rows[0]["payment_method"], "2 - Cheques/transferencias/depósito")
        self.assertEqual(rows[0]["itbis_amount"], "1789.56")
        self.assertEqual(rows[0]["itbis_withheld"], "1789.56")
        self.assertEqual(rows[0]["isr_withheld"], "1491.30")

    def test_606_does_not_reinclude_prior_invoice_for_payment_without_recorded_withholding(self):
        invoice_ref = frappe._dict(name="PI-OLD-0001", bill_date="2024-12-15", posting_date="2024-12-15")
        invoice = frappe._dict(
            name="PI-OLD-0001",
            supplier="SUPPLIER-TEST",
            tax_id="101010101",
            bill_no="B0100000001",
            bill_date="2024-12-15",
            posting_date="2024-12-15",
            is_return=0,
        )

        def fake_get_all(doctype, **kwargs):
            if doctype == "Purchase Invoice":
                return [invoice_ref] if "name" in kwargs.get("filters", {}) else []
            if doctype == "ECF Document":
                return []
            raise AssertionError(f"Consulta inesperada: {doctype}")

        with (
            patch.object(frappe, "get_all", side_effect=fake_get_all),
            patch.object(frappe, "get_doc", return_value=invoice),
            patch(
                "dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report.dgii_fiscal_report.get_invoice_payment_entries",
                return_value={"PI-OLD-0001": [{"amount": "118.00", "posting_date": "2025-01-20"}]},
            ),
            patch(
                "dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report.dgii_fiscal_report.get_purchase_invoice_payment_entries_for_period",
                return_value={
                    "PI-OLD-0001": [
                        {
                            "amount": "118.00",
                            "posting_date": "2025-01-20",
                            "itbis_withheld_amount": "0.00",
                            "isr_withheld_amount": "0.00",
                        }
                    ]
                },
            ),
        ):
            rows, ignored, unaccepted = _get_purchase_invoice_rows(
                "TEST-COMPANY", "2025-01-01", "2025-01-31", "TesteCF"
            )

        self.assertEqual((rows, ignored, unaccepted), ([], 0, 0))

    def test_607_load_shows_linked_invoice_and_payment_date_without_changing_txt(self):
        rows, *_ = self._load_sales_invoice_summary(
            "118.00",
            "B0100000001",
            payment_entries=[
                {"payment_method": "Efectivo", "amount": "118.00", "posting_date": "2025-01-20"}
            ],
        )

        row = rows[0]
        self.assertEqual(row["source_document"], "SINV-TEST-0001")
        self.assertEqual(row["issue_date"], "2025-01-15")
        self.assertEqual(row["payment_date"], "2025-01-20")
        self.assertEqual(row["amount"], "100.00")
        self.assertEqual(row["gross_total"], "118.00")
        txt_fields = build_607_txt("101010101", "202501", rows).splitlines()[1].split("|")
        self.assertEqual(len(txt_fields), 23)
        self.assertEqual(txt_fields[5], "20250115")
        self.assertNotIn("20250120", txt_fields)

    def test_607_load_uses_transaction_amounts_if_base_amount_fields_are_zero(self):
        rows, *_ = self._load_sales_invoice_summary(
            "118.00",
            "B0100000001",
            invoice_fields={
                "base_grand_total": "0.00",
                "grand_total": "118.00",
                "base_net_total": "0.00",
                "net_total": "100.00",
                "conversion_rate": "2.00",
            },
        )

        self.assertEqual(rows[0]["gross_total"], "236.00")
        self.assertEqual(rows[0]["amount"], "200.00")

    def test_606_paid_invoice_with_valid_rounding_adjustment_passes_txt_validation(self):
        row, txt, payment_entries, frappe_stub = self._prepare_received_606_txt(
            gross_total="3857.42",
            rounded_total="3857.00",
            rounding_adjustment="-0.42",
            payment_amount="3857.00",
            outstanding="0.00",
            payment_method="Efectivo",
        )

        self.assertEqual(row["payment_method"], "1 - Efectivo")
        self.assertEqual(txt.splitlines()[1].split("|")[-1], "01")
        payment_entries.assert_called_once()
        frappe_stub.new_doc.assert_not_called()

    def test_606_foreign_currency_rounding_reconciles_using_base_currency_amounts(self):
        row, txt, _, _ = self._prepare_received_606_txt(
            gross_total="64.29",
            rounded_total="64.00",
            rounding_adjustment="-0.29",
            payment_amount="3840.00",
            outstanding="0.00",
            payment_method="Efectivo",
            conversion_rate="60.00",
            base_gross_total="3857.40",
            base_rounded_total="3840.00",
            base_rounding_adjustment="-17.40",
        )

        self.assertEqual(row["payment_method"], "1 - Efectivo")
        self.assertEqual(txt.splitlines()[1].split("|")[-1], "01")

    def test_606_paid_invoice_without_rounding_keeps_payment_classification(self):
        row, txt, _, _ = self._prepare_received_606_txt(
            gross_total="100.00",
            rounded_total="100.00",
            rounding_adjustment="0.00",
            payment_amount="100.00",
            outstanding="0.00",
            payment_method="Efectivo",
        )

        self.assertEqual(row["payment_method"], "1 - Efectivo")
        self.assertEqual(txt.splitlines()[1].split("|")[-1], "01")

    def test_606_partial_payment_keeps_paid_method_and_credit_classification(self):
        row, txt, _, _ = self._prepare_received_606_txt(
            gross_total="100.42",
            rounded_total="100.00",
            rounding_adjustment="-0.42",
            payment_amount="40.00",
            outstanding="60.00",
            payment_method="Transferencia",
        )

        self.assertEqual(row["payment_method"], "7 - Mixto")
        self.assertEqual(txt.splitlines()[1].split("|")[-1], "07")

    def test_606_rejects_payment_difference_without_coherent_rounding_fields(self):
        with self.assertRaises(ReportValidationError) as raised:
            self._prepare_received_606_txt(
                gross_total="100.42",
                rounded_total="100.00",
                rounding_adjustment="-0.30",
                payment_amount="100.00",
                outstanding="0.00",
                payment_method="Efectivo",
            )

        self.assertTrue(
            any(error["category"] == "Forma o distribución de pago" for error in raised.exception.diagnostics)
        )

    def test_606_rejects_coherent_adjustment_larger_than_half_currency_unit(self):
        with self.assertRaises(ReportValidationError) as raised:
            self._prepare_received_606_txt(
                gross_total="100.51",
                rounded_total="100.00",
                rounding_adjustment="-0.51",
                payment_amount="100.00",
                outstanding="0.00",
                payment_method="Efectivo",
            )

        self.assertTrue(
            any(error["category"] == "Forma o distribución de pago" for error in raised.exception.diagnostics)
        )

    def test_606_rejects_missing_or_unsupported_payment_classification(self):
        for payment_method in ("", "Bono o certificado de regalo"):
            with self.subTest(payment_method=payment_method), self.assertRaises(ReportValidationError) as raised:
                self._prepare_received_606_txt(
                    gross_total="3857.42",
                    rounded_total="3857.00",
                    rounding_adjustment="-0.42",
                    payment_amount="3857.00",
                    outstanding="0.00",
                    payment_method=payment_method,
                )

            self.assertTrue(
                any(error["category"] == "Forma o distribución de pago" for error in raised.exception.diagnostics)
            )

    def _prepare_received_606_txt(
        self,
        *,
        gross_total,
        rounded_total,
        rounding_adjustment,
        payment_amount,
        outstanding,
        payment_method,
        conversion_rate="1.00",
        base_gross_total=None,
        base_rounded_total=None,
        base_rounding_adjustment=None,
    ):
        invoice_name = "PI-TEST-ROUNDED-PAID"
        invoice_ref = frappe._dict(name=invoice_name, bill_date="2025-01-15", posting_date="2025-01-15")
        base_gross_total = base_gross_total if base_gross_total is not None else gross_total
        base_rounded_total = base_rounded_total if base_rounded_total is not None else rounded_total
        base_rounding_adjustment = (
            base_rounding_adjustment if base_rounding_adjustment is not None else rounding_adjustment
        )
        invoice = frappe._dict(
            name=invoice_name,
            supplier="SUPPLIER-TEST",
            tax_id="123456789",
            bill_no="E310000009692",
            dgii_received_document="RECEIVED-TEST-001",
            bill_date="2025-01-15",
            posting_date="2025-01-15",
            is_return=0,
            base_net_total=base_gross_total,
            net_total=gross_total,
            base_grand_total=base_gross_total,
            grand_total=gross_total,
            base_rounded_total=base_rounded_total,
            rounded_total=rounded_total,
            base_rounding_adjustment=base_rounding_adjustment,
            rounding_adjustment=rounding_adjustment,
            base_outstanding_amount=outstanding,
            outstanding_amount=outstanding,
            conversion_rate=conversion_rate,
            taxes=[],
            items=[],
            dgii_606_expense_type="2 - Trabajos, suministros y servicios",
            dgii_606_services_amount=gross_total,
            dgii_606_goods_amount="0.00",
        )
        payment_rows = (
            [{"payment_method": payment_method, "amount": payment_amount, "posting_date": "2025-01-20"}]
            if Decimal(payment_amount)
            else []
        )
        payment_entries = Mock(return_value={invoice_name: payment_rows})
        received_status = frappe._dict(
            dgii_ecf_status="Aceptado",
            dgii_ecf_status_checked_at="2025-01-21 12:00:00",
            dgii_ecf_status_environment="TesteCF",
        )

        def fake_get_all(doctype, **kwargs):
            if doctype == "Purchase Invoice":
                return [] if kwargs.get("filters", {}).get("bill_date") == ["is", "not set"] else [invoice_ref]
            if doctype == "Payment Entry":
                return []
            if doctype == "ECF Document":
                return []
            raise AssertionError(f"Consulta inesperada: {doctype}")

        frappe_stub = Mock()
        frappe_stub.get_all.side_effect = fake_get_all
        frappe_stub.get_doc.return_value = invoice
        frappe_stub.db.get_value.return_value = received_status

        with (
            patch(
                "dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report.dgii_fiscal_report.frappe",
                frappe_stub,
            ),
            patch(
                "dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report.dgii_fiscal_report.get_invoice_payment_entries",
                payment_entries,
            ),
        ):
            rows, ignored, unaccepted = _get_purchase_invoice_rows(
                "TEST-COMPANY", "2025-01-01", "2025-01-31", "TesteCF"
            )
            self.assertEqual((ignored, unaccepted), (0, 0))
            self.assertEqual(len(rows), 1)
            try:
                txt = build_606_txt("101010101", "202501", rows)
            finally:
                frappe_stub.new_doc.assert_not_called()

        return rows[0], txt, payment_entries, frappe_stub

    def test_606_load_classifies_rounded_unpaid_invoice_as_credit(self):
        invoice_ref = frappe._dict(name="PI-TEST-ROUNDING", bill_date="2025-01-15", posting_date="2025-01-15")
        invoice = frappe._dict(
            name="PI-TEST-ROUNDING",
            supplier="SUPPLIER-TEST",
            tax_id="123456789",
            bill_no="B0100000002",
            bill_date="2025-01-15",
            posting_date="2025-01-15",
            is_return=0,
            base_net_total="100.00",
            base_grand_total="118.30",
            grand_total="118.30",
            base_rounded_total="118.00",
            rounded_total="118.00",
            base_rounding_adjustment="-0.30",
            rounding_adjustment="-0.30",
            base_outstanding_amount="118.00",
            outstanding_amount="118.00",
            conversion_rate=1,
            taxes=[
                frappe._dict(
                    account_head="ITBIS - TEST",
                    description="ITBIS",
                    base_tax_amount_after_discount_amount="18.30",
                )
            ],
            items=[],
            dgii_606_expense_type="2 - Trabajos, suministros y servicios",
            dgii_606_services_amount="100.00",
            dgii_606_goods_amount="0.00",
        )

        def fake_get_all(doctype, **kwargs):
            if doctype == "Purchase Invoice":
                return [] if kwargs.get("filters", {}).get("bill_date") == ["is", "not set"] else [invoice_ref]
            if doctype == "Payment Entry":
                return []
            if doctype == "ECF Document":
                return []
            raise AssertionError(f"Consulta inesperada: {doctype}")

        with (
            patch.object(frappe, "get_all", side_effect=fake_get_all),
            patch.object(frappe, "get_doc", return_value=invoice),
            patch(
                "dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report.dgii_fiscal_report.get_invoice_payment_entries",
                return_value={},
            ),
        ):
            rows, ignored, unaccepted = _get_purchase_invoice_rows(
                "TEST-COMPANY", "2025-01-01", "2025-01-31", "TesteCF"
            )

        self.assertEqual((ignored, unaccepted), (0, 0))
        self.assertEqual(rows[0]["payment_method"], "4 - Compra a crédito")

    def test_606_load_classifies_unpaid_invoice_without_rounded_total_as_credit(self):
        row, txt, payment_entries, frappe_stub = self._prepare_received_606_txt(
            gross_total="100.00",
            rounded_total="0.00",
            rounding_adjustment="0.00",
            payment_amount="0.00",
            outstanding="100.00",
            payment_method="",
        )

        self.assertEqual(row["payment_method"], "4 - Compra a crédito")
        self.assertEqual(txt.splitlines()[1].split("|")[-1], "04")
        payment_entries.assert_called_once()
        frappe_stub.new_doc.assert_not_called()

    def test_606_load_suggests_mixed_invoice_split_from_lines_when_fields_are_empty(self):
        invoice_ref = frappe._dict(name="PI-TEST-MIXED", bill_date="2025-01-15", posting_date="2025-01-15")
        invoice = frappe._dict(
            name="PI-TEST-MIXED",
            supplier="SUPPLIER-TEST",
            tax_id="123456789",
            bill_no="B0100000003",
            bill_date="2025-01-15",
            posting_date="2025-01-15",
            is_return=0,
            base_net_total="299.99",
            net_total="299.99",
            base_grand_total="353.99",
            base_outstanding_amount="353.99",
            conversion_rate=1,
            taxes=[],
            items=[
                frappe._dict(item_code="STOCK-ITEM", is_stock_item=1, net_amount="200.00"),
                frappe._dict(item_code="INBOUND-TRANSPORT", is_stock_item=0, net_amount="100.00"),
            ],
            dgii_606_expense_type="",
            dgii_606_goods_amount=0,
            dgii_606_services_amount=0,
        )

        def fake_get_all(doctype, **kwargs):
            if doctype == "Purchase Invoice":
                return [] if kwargs.get("filters", {}).get("bill_date") == ["is", "not set"] else [invoice_ref]
            if doctype == "Payment Entry":
                return []
            if doctype == "ECF Document":
                return []
            raise AssertionError(f"Consulta inesperada: {doctype}")

        with (
            patch.object(frappe, "get_all", side_effect=fake_get_all),
            patch.object(frappe, "get_doc", return_value=invoice),
            patch(
                "dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report.dgii_fiscal_report.get_invoice_payment_entries",
                return_value={},
            ),
        ):
            rows, ignored, unaccepted = _get_purchase_invoice_rows(
                "TEST-COMPANY", "2025-01-01", "2025-01-31", "TesteCF"
            )

        self.assertEqual((ignored, unaccepted), (0, 0))
        self.assertEqual(rows[0]["expense_type"], "9 - Compras y gastos que formarán parte del costo de venta")
        self.assertEqual(rows[0]["goods_amount"], "199.99")
        self.assertEqual(rows[0]["services_amount"], "100.00")

    def test_payment_entry_summary_maps_real_methods_and_credit_balance(self):
        summary = summarize_payment_entries(
            [
                {"payment_method": "Cheque", "amount": "25.00", "posting_date": "2025-01-15"},
                {"payment_method": "Transferencia", "amount": "50.00", "posting_date": "2025-01-20"},
            ],
            "118.00",
            outstanding_total="43.00",
        )

        self.assertEqual(summary["bank_amount"], Decimal("75.00"))
        self.assertEqual(summary["credit_amount"], Decimal("43.00"))
        self.assertEqual(summary["payment_method"], "7 - Mixto")
        self.assertEqual(summary["payment_date"], "2025-01-20")

    def test_negative_outstanding_balance_does_not_reduce_paid_invoice_payments(self):
        summary = summarize_payment_entries(
            [{"payment_method": "Efectivo", "amount": "6549.00"}],
            "6549.00",
            outstanding_total="-666.00",
        )

        self.assertEqual(summary["cash_amount"], Decimal("6549.00"))
        self.assertEqual(summary["credit_amount"], Decimal("0.00"))
        self.assertEqual(summary["payment_method"], "1 - Efectivo")

        credit_note = summarize_payment_entries([], "-1593.00", outstanding_total="-1593.00")
        self.assertEqual(credit_note["credit_amount"], Decimal("-1593.00"))

    def test_unpaid_sales_invoice_uses_transaction_outstanding_when_base_is_zero(self):
        rows, *_ = self._load_sales_invoice_summary(
            "118.00",
            ncf="E310000000025",
            ecf_type="31",
            invoice_fields={
                "base_outstanding_amount": "0.00",
                "outstanding_amount": "118.00",
            },
        )

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["credit_amount"], "118.00")
        self.assertEqual(rows[0]["cash_amount"], "0.00")
        self.assertEqual(rows[0]["bank_amount"], "0.00")
        self.assertEqual(rows[0]["card_amount"], "0.00")

    def test_unpaid_invoice_uses_credit_method_but_zero_balance_is_not_credit(self):
        unpaid = summarize_payment_entries([], "118.00", outstanding_total="118.00")
        self.assertEqual(unpaid["credit_amount"], Decimal("118.00"))
        self.assertEqual(unpaid["payment_method"], "4 - Compra a crédito")

        paid_without_classified_payment = summarize_payment_entries([], "118.00", outstanding_total="0.00")
        self.assertEqual(paid_without_classified_payment["credit_amount"], Decimal("0.00"))
        self.assertEqual(paid_without_classified_payment["payment_method"], "")

    def test_unpaid_invoice_with_erpnext_rounding_is_credit_and_reconciles(self):
        summary = summarize_payment_entries(
            [],
            "21257.70",
            outstanding_total="21258.00",
            rounded_total="21258.00",
        )

        self.assertEqual(summary["credit_amount"], Decimal("21257.70"))
        self.assertEqual(summary["payment_method"], "4 - Compra a crédito")

    def test_unpaid_invoice_with_unexplained_balance_difference_stays_unclassified(self):
        summary = summarize_payment_entries(
            [],
            "100.00",
            outstanding_total="99.00",
            rounded_total="99.00",
        )

        self.assertEqual(summary["payment_method"], "")

    def test_outstanding_transaction_balance_is_converted_to_base_currency_for_606(self):
        outstanding = get_invoice_outstanding_amount(
            frappe._dict(
                base_outstanding_amount="0.00",
                outstanding_amount="118.00",
                conversion_rate="2",
            )
        )
        summary = summarize_payment_entries([], "236.00", outstanding_total=outstanding)

        self.assertEqual(outstanding, Decimal("236.00"))
        self.assertEqual(summary["credit_amount"], Decimal("236.00"))
        self.assertEqual(summary["payment_method"], "4 - Compra a crédito")

    def test_payment_entry_summary_keeps_unclassified_paid_amount_out_of_credit(self):
        summary = summarize_payment_entries(
            [{"payment_method": "Método no configurado", "amount": "50.00"}],
            "118.00",
            outstanding_total="68.00",
        )

        self.assertEqual(summary["payment_method"], "")
        self.assertEqual(summary["unclassified_amount"], Decimal("50.00"))
        self.assertEqual(summary["credit_amount"], Decimal("68.00"))
        self.assertEqual(summary["cash_amount"], Decimal("0.00"))

    def test_unpaid_invoice_is_reported_as_credit_not_omitted(self):
        summary = summarize_payment_entries([], "118.00", outstanding_total="118.00")

        self.assertEqual(summary["payment_method"], "4 - Compra a crédito")
        self.assertEqual(summary["credit_amount"], Decimal("118.00"))

    def test_gift_payment_is_kept_for_607_without_mislabeling_606(self):
        summary = summarize_payment_entries(
            [{"payment_method": "Bono o certificado de regalo", "amount": "118.00"}],
            "118.00",
            outstanding_total="0.00",
        )

        self.assertEqual(summary["gift_amount"], Decimal("118.00"))
        self.assertEqual(summary["payment_method"], "")
        self.assertEqual(summary["unsupported_606_amount"], Decimal("118.00"))

    def test_invoice_fiscal_capture_fields_are_in_custom_field_fixture(self):
        fixture_path = Path(__file__).parents[1] / "dgii_encf" / "fixtures" / "custom_field.json"
        with fixture_path.open(encoding="utf-8") as fixture_file:
            custom_fields = json.load(fixture_file)

        fields = {field["fieldname"]: field for field in custom_fields}
        self.assertEqual(
            fields["dgii_607_income_type"]["default"],
            "01 - Ingresos por operaciones (no financieros)",
        )
        self.assertEqual(fields["dgii_607_retention_date"]["hidden"], 1)
        self.assertEqual(fields["dgii_607_retention_date"]["read_only"], 1)
        for fieldname in (
            "dgii_607_retention_date",
            "dgii_606_expense_type",
            "dgii_606_expense_type_auto",
            "dgii_606_amounts_auto",
            "dgii_606_services_amount",
            "dgii_606_goods_amount",
            "dgii_606_itbis_proportionality",
            "dgii_606_itbis_cost",
            "dgii_606_isr_retention_type",
            "dgii_606_report_overrides",
            "dgii_607_report_overrides",
        ):
            self.assertIn(fieldname, fields)
        legacy_607_payment_fields = {
            "dgii_607_payment_section",
            "dgii_607_cash_amount",
            "dgii_607_bank_amount",
            "dgii_607_card_amount",
            "dgii_607_credit_amount",
            "dgii_607_gift_amount",
            "dgii_607_barter_amount",
            "dgii_607_other_payment_amount",
        }
        self.assertTrue(legacy_607_payment_fields.isdisjoint(fields))
        payment_entry_snapshot = fields["dgii_payment_method"]
        self.assertEqual(payment_entry_snapshot["dt"], "Payment Entry")
        self.assertEqual(payment_entry_snapshot["label"], "Clasificación DGII del pago")
        self.assertEqual(payment_entry_snapshot["hidden"], 1)
        legacy_field_names = {
            "Purchase Invoice Item-dgii_withholding_indicator",
            "Purchase Invoice Item-dgii_itbis_withheld",
            "Purchase Invoice Item-dgii_isr_withheld",
            "Purchase Invoice-dgii_606_payment_date",
            "Purchase Invoice-dgii_606_payment_method",
            "Purchase Invoice-dgii_ir17_retention_category",
            "Purchase Invoice-dgii_ir17_taxable_amount",
            "Payment Entry Reference-dgii_withholding_manual",
        }
        self.assertTrue(legacy_field_names.isdisjoint({field["name"] for field in custom_fields}))
        sales_withholding_fields = {
            "dgii_607_itbis_withheld_amount",
            "dgii_607_isr_withheld_amount",
        }
        self.assertTrue(sales_withholding_fields.issubset(fields))
        for fieldname in sales_withholding_fields:
            self.assertEqual(fields[fieldname]["dt"], "Payment Entry Reference")
            self.assertEqual(fields[fieldname]["fieldtype"], "Currency")
            self.assertEqual(fields[fieldname]["non_negative"], 1)
            self.assertEqual(fields[fieldname]["read_only"], 1)
            self.assertIn("Snapshot automático", fields[fieldname]["description"])
            self.assertIn("payment_type == 'Receive'", fields[fieldname]["depends_on"])
        purchase_actual_fields = {
            "dgii_ir17_actual_taxable_amount",
            "dgii_ir17_actual_withheld_amount",
            "dgii_itbis_actual_withheld_amount",
        }
        self.assertTrue(purchase_actual_fields.issubset(fields))
        for fieldname in purchase_actual_fields:
            field = fields[fieldname]
            self.assertEqual(field["dt"], "Payment Entry Reference")
            self.assertEqual(field["fieldtype"], "Currency")
            self.assertNotEqual(field.get("read_only", 0), 1)
            self.assertEqual(field["non_negative"], 1)
            self.assertEqual(field["allow_on_submit"], 0)
            self.assertIn("payment_type == 'Pay'", field["depends_on"])
        confirmation = fields["dgii_actual_withholdings_confirmed"]
        self.assertEqual(confirmation["fieldtype"], "Check")
        self.assertEqual(confirmation["default"], 0)
        self.assertIn("soporte", confirmation["description"])
        for fieldname in (
            "dgii_ir17_taxable_amount",
            "dgii_ir17_withheld_amount",
            "dgii_itbis_withheld_amount",
        ):
            self.assertEqual(fields[fieldname]["read_only"], 1)
            self.assertEqual(fields[fieldname]["hidden"], 1)
        hooks = (Path(__file__).parents[1] / "dgii_encf" / "hooks.py").read_text(encoding="utf-8")
        self.assertIn("validate_payment_entry_607_withholdings", hooks)
        legacy_item_fields = {
            "dgii_withholding_indicator",
            "dgii_itbis_withheld",
            "dgii_isr_withheld",
        }
        purchase_item_fields = [
            field for field in custom_fields if field["dt"] == "Purchase Invoice Item"
        ]
        reference_quantity = next(
            field for field in purchase_item_fields if field["fieldname"] == "dgii_reference_quantity"
        )
        self.assertEqual(reference_quantity["insert_after"], "amount")
        self.assertTrue(
            legacy_item_fields.isdisjoint(
                {field.get("insert_after") for field in purchase_item_fields}
            )
        )

        line_path = (
            Path(__file__).parents[1]
            / "dgii_encf"
            / "dgii_fiscal_reports"
            / "doctype"
            / "dgii_fiscal_report_line"
            / "dgii_fiscal_report_line.json"
        )
        with line_path.open(encoding="utf-8") as line_file:
            line_fields = {field["fieldname"] for field in json.load(line_file)["fields"]}
        self.assertNotIn("company_tax_id", line_fields)
        self.assertNotIn("seller_tax_id", line_fields)

    def test_ofv_summary_itbis_field_is_read_only_company_currency(self):
        doctype_path = (
            Path(__file__).parents[1]
            / "dgii_encf"
            / "dgii_fiscal_reports"
            / "doctype"
            / "dgii_fiscal_report"
            / "dgii_fiscal_report.json"
        )
        with doctype_path.open(encoding="utf-8") as doctype_file:
            doctype = json.load(doctype_file)

        itbis_field = next(field for field in doctype["fields"] if field["fieldname"] == "consumer_summary_itbis")
        self.assertEqual(itbis_field["fieldtype"], "Currency")
        self.assertEqual(itbis_field["options"], "currency")
        self.assertTrue(itbis_field["read_only"])
        self.assertIn("consumer_summary_itbis", doctype["field_order"])

        expected_fields = {
            "consumer_summary_cash_amount",
            "consumer_summary_bank_amount",
            "consumer_summary_card_amount",
            "consumer_summary_credit_amount",
            "consumer_summary_gift_amount",
            "consumer_summary_barter_amount",
            "consumer_summary_other_payment_amount",
            "consumer_summary_unclassified_amount",
        }
        summary_fields = {field["fieldname"]: field for field in doctype["fields"]}
        self.assertTrue(expected_fields.issubset(summary_fields))
        for fieldname in expected_fields:
            field = summary_fields[fieldname]
            self.assertEqual(field["fieldtype"], "Currency")
            self.assertEqual(field["options"], "currency")
            self.assertTrue(field["read_only"])
            self.assertIn(fieldname, doctype["field_order"])

    @staticmethod
    def _load_sales_invoice_summary(
        gross_total,
        ncf,
        ecf_type=None,
        income_type="1",
        invoice_fields=None,
        payment_entries=None,
        retention_entries=None,
        start_date="2025-01-01",
        end_date="2025-01-31",
        period="202501",
    ):
        invoice_name = "SINV-TEST-0001"
        invoice_ref = frappe._dict(name=invoice_name)
        gross_total = Decimal(gross_total)
        net_total = (gross_total / Decimal("1.18")).quantize(Decimal("0.01"))
        itbis = gross_total - net_total
        ecf_documents = []
        if ecf_type:
            ecf_documents.append(
                frappe._dict(
                    sales_invoice=invoice_name,
                    ecf_type=ecf_type,
                    encf=ncf,
                    dgii_status="Aceptado",
                    dgii_environment="TesteCF",
                )
            )
        invoice = frappe._dict(
            name=invoice_name,
            dgii_ecf_type=ecf_type,
            dgii_607_ncf=ncf if not ecf_type else "",
            dgii_607_income_type=income_type,
            is_return=0,
            is_debit_note=0,
            base_grand_total=str(gross_total),
            base_net_total=str(net_total),
            base_outstanding_amount=gross_total
            - sum((Decimal(str(payment.get("amount", "0"))) for payment in payment_entries or []), Decimal("0.00")),
            tax_id="101010101",
            posting_date="2025-01-15",
            taxes=[
                frappe._dict(
                    account_head="ITBIS - TEST",
                    description="ITBIS",
                    base_tax_amount_after_discount_amount=str(itbis),
                )
            ],
        )
        invoice.update(invoice_fields or {})

        def fake_get_all(doctype, **kwargs):
            if doctype == "Sales Invoice":
                filters = kwargs.get("filters", {})
                if "posting_date" in filters:
                    operator, value = filters["posting_date"]
                    matches = (
                        value[0] <= invoice.posting_date <= value[1]
                        if operator == "between"
                        else invoice.posting_date <= value
                    )
                    if not matches:
                        return []
                if "name" in filters:
                    names_filter = filters["name"]
                    if isinstance(names_filter, list) and names_filter[0] == "in":
                        return (
                            [frappe._dict(name=invoice_name, conversion_rate=invoice.get("conversion_rate", 1))]
                            if invoice_name in names_filter[1]
                            else []
                        )
                if "posting_date" in filters or not filters:
                    return [frappe._dict(name=invoice_name, conversion_rate=invoice.get("conversion_rate", 1))]
                raise AssertionError(f"Consulta de Sales Invoice inesperada: {filters}")
            if doctype == "ECF Document":
                return ecf_documents
            raise AssertionError(f"Consulta inesperada: {doctype}")

        payment_entry_loader = Mock(return_value={invoice_name: payment_entries or []})
        expected_invoice_rates = (
            {invoice_name: invoice.get("conversion_rate") or 1}
            if start_date <= str(invoice.get("posting_date")) <= end_date or retention_entries
            else {}
        )
        with (
            patch.object(frappe, "get_all", side_effect=fake_get_all),
            patch.object(frappe, "get_doc", return_value=invoice),
            patch(
                "dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report.dgii_fiscal_report.get_invoice_payment_entries",
                payment_entry_loader,
            ),
            patch(
                "dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report.dgii_fiscal_report.get_sales_invoice_withholding_entries_for_period",
                return_value={invoice_name: retention_entries} if retention_entries else {},
            ),
        ):
            result = _get_sales_invoice_rows(
                "TEST-COMPANY",
                start_date,
                end_date,
                period,
                "TesteCF",
                include_ecf_for_audit=bool(ecf_type),
            )
            payment_entry_loader.assert_called_once_with(
                "TEST-COMPANY",
                "Sales Invoice",
                expected_invoice_rates,
                payment_date_to=end_date,
            )
            return result

    def test_607_audit_txt_accepts_13_character_ecf_only_when_explicitly_enabled(self):
        row = self._valid_607_row()
        row.update(ncf="E310000000001", income_type="1", cash_amount="0.00", credit_amount="118.00")
        with self.assertRaisesRegex(ValueError, "e-CF"):
            build_607_txt("101010101", "202501", [row])

        fields = build_607_txt("101010101", "202501", [row], include_ecf_for_audit=True).splitlines()[1].split("|")
        self.assertEqual(fields[2], "E310000000001")

    def test_607_consumer_threshold_is_not_exported_and_large_consumer_needs_id(self):
        row = self._valid_607_row()
        row.update(ncf="B0200000001", gross_total="249999.99", cash_amount="249999.99")
        with self.assertRaisesRegex(ValueError, "resumen de la Oficina Virtual"):
            build_607_txt("101010101", "202501", [row])

        row.update(
            buyer_tax_id="P123456",
            identification_type="3 - Pasaporte / ID tributaria",
            gross_total="250000.00",
            cash_amount="250000.00",
            amount="211864.41",
            itbis_amount="38135.59",
        )
        output = build_607_txt("101010101", "202501", [row])
        self.assertEqual(output.splitlines()[1].split("|")[:7], ["P123456", "3", "B0200000001", "", "1", "20250115", ""])

    def test_606_requires_goods_and_services_to_reconcile_to_purchase_total(self):
        row = self._valid_606_row()
        row["source_amount"] = "200.00"
        with self.assertRaisesRegex(ValueError, "deben sumar"):
            build_606_txt("101010101", "202501", [row])

    def test_606_calculates_advance_itbis_without_deducting_proportionality(self):
        row = self._valid_606_row()
        row.update(itbis_amount="18.00", itbis_proportionality="3.00", itbis_cost="2.50")
        fields = build_606_txt("101010101", "202501", [row]).splitlines()[1].split("|")
        self.assertEqual(fields[12:15], ["3.00", "2.50", "15.50"])

    def test_606_accepts_legacy_19_character_ncf(self):
        row = self._valid_606_row()
        row["ncf"] = "B01" + "0" * 16
        row["issue_date"] = "2018-04-15"
        fields = build_606_txt("101010101", "201804", [row]).splitlines()[1].split("|")
        self.assertEqual(fields[3], row["ncf"])

    def test_autogenerated_ecf_43_and_47_are_mapped_to_606_correctly(self):
        expense = build_minor_expense_606_row(
            {"name": "EXP-0001", "posting_date": "2025-01-15", "grand_total": "75.00"},
            "101010101",
            "E430000000001",
        )
        expense.update(expense_type="2 - Trabajos, suministros y servicios", goods_amount="75.00", payment_method="4")
        expense_fields = build_606_txt("101010101", "202501", [expense]).splitlines()[1].split("|")
        self.assertEqual(expense_fields[:5], ["101010101", "1", "02", "E430000000001", ""])
        self.assertEqual(expense_fields[8:10], ["75.00", "75.00"])

        payment = build_payment_abroad_606_row(
            {
                "name": "PI-0001",
                "posting_date": "2025-01-15",
                "bill_date": "2025-01-15",
                "base_net_total": "100.00",
            },
            "101010101",
            "E470000000001",
        )
        payment.update(expense_type="2", payment_method="4")
        payment_fields = build_606_txt("101010101", "202501", [payment]).splitlines()[1].split("|")
        self.assertEqual(payment_fields[:5], ["101010101", "1", "02", "E470000000001", ""])
        self.assertEqual(payment_fields[7:10], ["100.00", "0.00", "100.00"])
        self.assertEqual(payment_fields[17], "0.00")

    def test_only_production_accepted_ecfs_are_added_to_reports(self):
        self.assertTrue(is_accepted_production_ecf({"dgii_status": "Aceptado", "dgii_environment": "eCF"}))
        self.assertTrue(is_accepted_production_ecf({"dgii_status": "Aceptado condicional", "dgii_environment": "eCF"}))
        self.assertFalse(is_accepted_production_ecf({"dgii_status": "Aceptado", "dgii_environment": "TesteCF"}))
        self.assertFalse(is_accepted_production_ecf({"dgii_status": "En proceso", "dgii_environment": "eCF"}))

        received = {
            "dgii_ecf_status": "Aceptado",
            "dgii_ecf_status_checked_at": "2025-01-20 12:00:00",
            "dgii_ecf_status_environment": "eCF",
        }
        self.assertTrue(is_accepted_received_ecf(received))
        received["dgii_ecf_status_environment"] = "TesteCF"
        self.assertFalse(is_accepted_received_ecf(received))

    def test_607_uses_period_specific_consumption_thresholds_and_legacy_id_type(self):
        row = self._valid_607_row()
        row.update(
            buyer_tax_id="P123456",
            identification_type="3 - Pasaporte / ID tributaria",
            ncf="B0200000001",
            issue_date="2018-04-15",
            gross_total="118.00",
            cash_amount="118.00",
        )
        legacy = build_607_txt("101010101", "201804", [row]).splitlines()[1].split("|")
        self.assertEqual(legacy[:7], ["P123456", "3", "B0200000001", "", "1", "20180415", ""])

        row = self._valid_607_row()
        legacy_ncf = "B01" + "0" * 16
        row.update(
            ncf=legacy_ncf,
            issue_date="2018-04-15",
            itbis_withheld="18.00",
            retention_date="2018-04-30",
        )
        line = build_607_txt("101010101", "201804", [row]).splitlines()[1].split("|")
        self.assertEqual(line[2], legacy_ncf)

        row = self._valid_607_row()
        row.update(ncf="B0200000001", issue_date="2018-05-15", gross_total="49999.99", cash_amount="49999.99")
        with self.assertRaisesRegex(ValueError, "resumen"):
            build_607_txt("101010101", "201805", [row])

    def test_607_rejects_identification_type_three_without_passport(self):
        row = self._valid_607_row()
        row.update(buyer_tax_id="", identification_type="3 - Pasaporte / ID tributaria")
        with self.assertRaisesRegex(ValueError, "requiere pasaporte"):
            build_607_txt("101010101", "202501", [row])

    def test_607_rejects_current_b02_without_identification(self):
        row = self._valid_607_row()
        row.update(
            buyer_tax_id="",
            identification_type="",
            ncf="B0200000001",
            amount="211864.41",
            itbis_amount="38135.59",
            gross_total="250000.00",
            cash_amount="250000.00",
        )

        with self.assertRaisesRegex(ValueError, "Tipo de identificación"):
            build_607_txt("101010101", "202501", [row])

    def test_607_legacy_b02_allows_type_three_without_identification(self):
        row = self._valid_607_row()
        row.update(
            buyer_tax_id="",
            identification_type="3 - Pasaporte / ID tributaria",
            ncf="B0200000001",
            issue_date="2018-04-15",
        )

        fields = build_607_txt("101010101", "201804", [row]).splitlines()[1].split("|")

        self.assertEqual(fields[:5], ["", "3", "B0200000001", "", "1"])

    def test_identification_type_field_is_not_required_for_b02_without_id(self):
        doctype_path = (
            Path(__file__).parents[1]
            / "dgii_encf"
            / "dgii_fiscal_reports"
            / "doctype"
            / "dgii_fiscal_report_line"
            / "dgii_fiscal_report_line.json"
        )
        with doctype_path.open(encoding="utf-8") as doctype_file:
            doctype = json.load(doctype_file)

        identification_field = next(
            field for field in doctype["fields"] if field["fieldname"] == "identification_type"
        )
        self.assertFalse(identification_field.get("reqd"))

    @staticmethod
    def _valid_606_row():
        return {
            "supplier_tax_id": "101010101",
            "identification_type": "1",
            "expense_type": "2 - Trabajos, suministros y servicios",
            "ncf": "B0100000001",
            "issue_date": "2025-01-15",
            "services_amount": "0",
            "goods_amount": "100",
            "itbis_amount": "18",
            "itbis_withheld": "0",
            "itbis_proportionality": "0",
            "itbis_cost": "0",
            "itbis_perceived": "0",
            "isr_withheld": "0",
            "isr_perceived": "0",
            "isc_amount": "0",
            "other_taxes": "0",
            "legal_tip": "0",
            "payment_method": "4",
        }

    @staticmethod
    def _valid_607_row():
        return {
            "buyer_tax_id": "101010101",
            "identification_type": "1 - RNC",
            "ncf": "B0100000001",
            "income_type": "1 - Ingresos por operaciones (no financieros)",
            "issue_date": "2025-01-15",
            "amount": "100.00",
            "itbis_amount": "18.00",
            "itbis_withheld": "0",
            "itbis_perceived": "0",
            "isr_withheld": "0",
            "isr_perceived": "0",
            "isc_amount": "0",
            "other_taxes": "0",
            "legal_tip": "0",
            "cash_amount": "118.00",
            "bank_amount": "0",
            "card_amount": "0",
            "credit_amount": "0",
            "gift_amount": "0",
            "barter_amount": "0",
            "other_payment_amount": "0",
            "gross_total": "118.00",
        }


if __name__ == "__main__":
    unittest.main()