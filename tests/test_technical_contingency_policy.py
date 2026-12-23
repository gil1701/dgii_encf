import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace

from dgii_encf.dgii_encf.doctype.ecf_document.technical_contingency_policy import (
    MAX_CONTINGENCY_DAYS,
    REPLACEMENT_DEADLINE_DAYS,
    contingency_term_status,
    contingency_replacement_reference,
    deadline_after_days,
    is_contingency_replacement,
    replacement_deadline_status,
    validate_replacement_context,
    validate_physical_receipt_number,
)


class TechnicalContingencyPolicyTests(unittest.TestCase):
    def setUp(self):
        self.started_at = datetime(2026, 12, 1, 10, 30)

    def test_deadlines_use_calendar_days(self):
        self.assertEqual(MAX_CONTINGENCY_DAYS, 15)
        self.assertEqual(REPLACEMENT_DEADLINE_DAYS, 30)
        self.assertEqual(
            deadline_after_days(self.started_at, MAX_CONTINGENCY_DAYS),
            self.started_at + timedelta(days=15),
        )
        self.assertEqual(
            deadline_after_days(self.started_at.isoformat(sep=" "), REPLACEMENT_DEADLINE_DAYS),
            self.started_at + timedelta(days=30),
        )

    def test_check_values_are_parsed_without_treating_zero_as_true(self):
        self.assertTrue(is_contingency_replacement(1))
        self.assertTrue(is_contingency_replacement("1"))
        self.assertFalse(is_contingency_replacement(0))
        self.assertFalse(is_contingency_replacement("0"))
        self.assertFalse(is_contingency_replacement(None))

    def test_contingency_deadline_distinguishes_within_and_over_limit(self):
        deadline = self.started_at + timedelta(days=15)
        self.assertEqual(contingency_term_status(self.started_at, deadline, deadline), "Dentro de 15 días")
        self.assertEqual(
            contingency_term_status(self.started_at, deadline + timedelta(seconds=1), deadline),
            "Excedió 15 días",
        )
        self.assertEqual(
            contingency_term_status(self.started_at, None, deadline + timedelta(seconds=1)),
            "Plazo de 15 días vencido",
        )

    def test_replacement_deadline_includes_the_thirtieth_day(self):
        deadline = self.started_at + timedelta(days=30)
        self.assertEqual(replacement_deadline_status(self.started_at, deadline), "Dentro de 30 días")
        self.assertEqual(
            replacement_deadline_status(self.started_at, deadline + timedelta(seconds=1)),
            "Plazo de 30 días excedido",
        )

    def test_date_only_ofv_exit_date_keeps_the_thirtieth_calendar_day(self):
        self.assertEqual(
            replacement_deadline_status(
                "2026-12-01",
                datetime(2026, 12, 31, 23, 59, 59),
            ),
            "Dentro de 30 días",
        )
        self.assertEqual(
            replacement_deadline_status(
                "2026-12-01",
                datetime(2027, 1, 1, 0, 0),
            ),
            "Plazo de 30 días excedido",
        )

    def test_replacement_requires_declared_exit_matching_company_and_notified_receipt(self):
        receipt = SimpleNamespace(
            receipt_type="B01",
            receipt_number="B0100000001",
            issue_date=self.started_at,
            dgii_notification_date=self.started_at,
            dgii_notification_reference="OFV-NOT-1",
            replacement_sales_invoice=None,
        )
        common = {
            "contingency_company": "ACME",
            "invoice_company": "ACME",
            "exit_date": self.started_at + timedelta(days=5),
            "receipts": [receipt],
            "receipt_number": "B0100000001",
            "ecf_type": "31",
            "invoice_name": "SINV-1",
            "now": self.started_at + timedelta(days=5),
        }

        self.assertIs(
            validate_replacement_context(contingency_status="Pendiente de regularización", **common),
            receipt,
        )
        for overrides, message in (
            ({"contingency_status": "En contingencia"}, "después de declarar la salida"),
            ({"invoice_company": "OTHER"}, "misma empresa"),
            ({"receipt_number": "B0100000002"}, "comprobante físico registrado"),
            ({"exit_date": None}, "fecha de salida"),
        ):
            values = {"contingency_status": "Pendiente de regularización", **common, **overrides}
            with self.subTest(message=message):
                with self.assertRaisesRegex(ValueError, message):
                    validate_replacement_context(**values)

    def test_replacement_requires_notification_and_prevents_duplicate_invoice_link(self):
        receipt = SimpleNamespace(
            receipt_type="B01",
            receipt_number="B0100000001",
            issue_date=self.started_at,
            dgii_notification_date=None,
            dgii_notification_reference="",
            replacement_sales_invoice="SINV-OLD",
        )
        values = {
            "contingency_status": "Pendiente de regularización",
            "contingency_company": "ACME",
            "invoice_company": "ACME",
            "exit_date": self.started_at + timedelta(days=5),
            "receipts": [receipt],
            "receipt_number": "B0100000001",
            "ecf_type": "31",
            "invoice_name": "SINV-NEW",
            "now": self.started_at + timedelta(days=6),
        }
        with self.assertRaisesRegex(ValueError, "Notifica el comprobante físico"):
            validate_replacement_context(**values)

        receipt.dgii_notification_date = self.started_at
        receipt.dgii_notification_reference = "OFV-NOT-1"
        with self.assertRaisesRegex(ValueError, "ya tiene asociada otra factura"):
            validate_replacement_context(**values)

    def test_replacement_is_blocked_after_the_thirtieth_day(self):
        receipt = SimpleNamespace(
            receipt_type="B01",
            receipt_number="B0100000001",
            issue_date=self.started_at,
            dgii_notification_date=self.started_at,
            dgii_notification_reference="OFV-NOT-1",
            replacement_sales_invoice=None,
        )
        with self.assertRaisesRegex(ValueError, "30 días"):
            validate_replacement_context(
                contingency_status="Pendiente de regularización",
                contingency_company="ACME",
                invoice_company="ACME",
                exit_date=self.started_at,
                receipts=[receipt],
                receipt_number="B0100000001",
                ecf_type="31",
                invoice_name="SINV-1",
                now=self.started_at + timedelta(days=30, seconds=1),
            )

    def test_contingency_reference_contains_full_physical_ncf_date_and_code_4(self):
        receipt = SimpleNamespace(
            receipt_type="B01",
            receipt_number="B0100000001",
            issue_date=self.started_at,
        )
        self.assertEqual(
            contingency_replacement_reference([receipt], "B0100000001", "31"),
            {
                "encf": "B0100000001",
                "date": self.started_at,
                "modification_code": "4",
            },
        )

    def test_physical_ncf_must_match_its_selected_type_length_and_ecf_type(self):
        self.assertEqual(validate_physical_receipt_number("B01", "B0100000001", "31"), "B0100000001")
        for receipt_type, receipt_number, ecf_type in (
            ("B01", "B0200000001", "31"),
            ("B18", "B1800000001", "31"),
            ("B01", "B010000001", "31"),
            ("B01", "B0100000001", "32"),
        ):
            with self.subTest(receipt_type=receipt_type, receipt_number=receipt_number, ecf_type=ecf_type):
                with self.assertRaises(ValueError):
                    validate_physical_receipt_number(receipt_type, receipt_number, ecf_type)

    def test_physical_receipt_and_ecf_type_equivalences_follow_the_supported_types(self):
        for receipt_type, ecf_type in (
            ("B01", "31"),
            ("B02", "32"),
            ("B03", "33"),
            ("B04", "34"),
            ("B14", "44"),
            ("B15", "45"),
            ("B16", "46"),
        ):
            receipt_number = f"{receipt_type}00000001"
            with self.subTest(receipt_type=receipt_type, ecf_type=ecf_type):
                self.assertEqual(
                    validate_physical_receipt_number(receipt_type, receipt_number, ecf_type),
                    receipt_number,
                )


if __name__ == "__main__":
    unittest.main()