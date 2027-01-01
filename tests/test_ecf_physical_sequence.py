import unittest
from datetime import date
from types import SimpleNamespace
from unittest.mock import Mock, patch

from dgii_encf.dgii_encf.doctype.ecf_physical_sequence import ecf_physical_sequence
from dgii_encf.dgii_encf.doctype.ecf_sequence import generation


class ECFPhysicalSequenceTests(unittest.TestCase):
    def make_sequence(self, **overrides):
        values = {
            "company": "COMPANY-TEST",
            "receipt_type": "B01",
            "prefix": None,
            "first_number": "1",
            "last_number": "10",
            "next_number": "1",
            "expiration_date": date(2028, 12, 31),
            "disabled": 0,
        }
        values.update(overrides)
        return SimpleNamespace(**values)

    def test_validates_and_normalizes_sequence_range(self):
        doc = self.make_sequence()
        ecf_physical_sequence.ECFPhysicalSequence._validate_sequence(doc)
        self.assertEqual(doc.prefix, "B01")
        self.assertEqual(doc.first_number, "00000001")
        self.assertEqual(doc.last_number, "00000010")
        self.assertEqual(doc.next_number, "00000001")

    def test_rejects_invalid_receipt_type_and_inverted_range(self):
        bad_type = self.make_sequence(receipt_type="E31")
        with self.assertRaisesRegex(ValueError, "Serie B válido"):
            ecf_physical_sequence.ECFPhysicalSequence._validate_sequence(bad_type)

        inverted = self.make_sequence(first_number="20", last_number="10", next_number="20")
        with self.assertRaisesRegex(ValueError, "no puede ser mayor"):
            ecf_physical_sequence.ECFPhysicalSequence._validate_sequence(inverted)

    def test_reserves_consecutive_numbers_with_for_update(self):
        row = SimpleNamespace(
            name="ECF-PHYS-1",
            first_number="00000001",
            last_number="00000002",
            next_number="00000001",
            expiration_date=date(2028, 12, 31),
        )
        fake_db = SimpleNamespace(
            sql=Mock(return_value=[row]),
            set_value=Mock(side_effect=lambda dt, name, field, val, update_modified=False: setattr(row, field, val)),
        )
        with patch.object(ecf_physical_sequence, "frappe", SimpleNamespace(db=fake_db)):
            first = ecf_physical_sequence.reserve_next_physical_receipt_number(
                "COMPANY-TEST", "B01", issue_date=date(2027, 1, 1)
            )
            second = ecf_physical_sequence.reserve_next_physical_receipt_number(
                "COMPANY-TEST", "B01", issue_date=date(2027, 1, 1)
            )
            self.assertEqual(first, "B0100000001")
            self.assertEqual(second, "B0100000002")
            self.assertIn("FOR UPDATE", fake_db.sql.call_args[0][0])

            with self.assertRaisesRegex(ValueError, "vigentes y con números disponibles"):
                ecf_physical_sequence.reserve_next_physical_receipt_number(
                    "COMPANY-TEST", "B01", issue_date=date(2027, 1, 1)
                )

    def test_rejects_expired_sequence(self):
        row = SimpleNamespace(
            name="ECF-PHYS-EXP",
            first_number="00000001",
            last_number="00000010",
            next_number="00000001",
            expiration_date=date(2026, 12, 31),
        )
        fake_db = SimpleNamespace(sql=Mock(return_value=[row]), set_value=Mock())
        with patch.object(ecf_physical_sequence, "frappe", SimpleNamespace(db=fake_db)):
            with self.assertRaisesRegex(ValueError, "vigentes y con números disponibles"):
                ecf_physical_sequence.reserve_next_physical_receipt_number(
                    "COMPANY-TEST", "B01", issue_date=date(2027, 1, 1)
                )
        fake_db.set_value.assert_not_called()

    def test_sales_invoice_during_active_contingency_assigns_serie_b_and_skips_ecf(self):
        invoice = SimpleNamespace(
            name="SINV-001",
            company="COMPANY-TEST",
            dgii_ecf_type="31",
            dgii_contingency_replacement=0,
            posting_date=date(2027, 1, 12),
            grand_total=1180.0,
            dgii_encf=None,
            dgii_607_ncf=None,
        )
        invoice.get = lambda key, default=None: getattr(invoice, key, default)

        contingency = SimpleNamespace(
            name="ECF-CONT-2027-00001",
            append=Mock(),
            save=Mock(),
        )
        fake_frappe = SimpleNamespace(
            db=SimpleNamespace(
                get_value=Mock(return_value="ECF-CONT-2027-00001"),
                set_value=Mock(),
            ),
            get_doc=Mock(return_value=contingency),
            enqueue=Mock(),
            ValidationError=ValueError,
            throw=Mock(side_effect=lambda msg, exc=ValueError: (_ for _ in ()).throw(exc(msg))),
        )
        with (
            patch.object(generation, "frappe", fake_frappe),
            patch.object(generation, "_", side_effect=lambda text: text),
            patch.object(generation, "is_electronic_invoicing_enabled", return_value=True),
            patch(
                "dgii_encf.dgii_encf.doctype.ecf_physical_sequence.ecf_physical_sequence.reserve_next_physical_receipt_number",
                return_value="B0100000001",
            ) as mock_reserve,
            patch.object(generation, "_generate_and_sign_sales_invoice_ecf") as mock_generate,
        ):
            generation.generate_ecf_for_sales_invoice(invoice)

        mock_reserve.assert_called_once_with("COMPANY-TEST", "B01", issue_date=date(2027, 1, 12))
        self.assertEqual(invoice.dgii_encf, "B0100000001")
        self.assertEqual(invoice.dgii_607_ncf, "B0100000001")
        contingency.append.assert_called_once_with(
            "receipts",
            {
                "receipt_type": "B01",
                "receipt_number": "B0100000001",
                "issue_date": date(2027, 1, 12),
                "amount": 1180.0,
                "source_sales_invoice": "SINV-001",
            },
        )
        contingency.save.assert_called_once_with(ignore_permissions=True)
        mock_generate.assert_not_called()
        fake_frappe.enqueue.assert_not_called()


if __name__ == "__main__":
    unittest.main()
