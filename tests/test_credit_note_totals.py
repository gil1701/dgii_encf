import unittest

from dgii_encf.dgii_encf.doctype.ecf_document.xml_generation import validate_credit_note_total


class CreditNoteTotalTests(unittest.TestCase):
    def test_prior_notes_and_current_note_may_equal_modified_total(self):
        validate_credit_note_total("50.00", "100.00", ["25.00", "25.00"])

    def test_prior_notes_and_current_note_may_not_exceed_modified_total(self):
        with self.assertRaisesRegex(ValueError, "suma de las Notas de Crédito"):
            validate_credit_note_total("50.01", "100.00", ["25.00", "25.00"])


if __name__ == "__main__":
    unittest.main()