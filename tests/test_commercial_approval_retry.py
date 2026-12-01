import unittest

from dgii_encf.dgii_encf.doctype.ecf_received_document.approval_retry import (
    validate_commercial_approval_retry,
)


class CommercialApprovalRetryTests(unittest.TestCase):
    def test_allows_retry_for_explicit_failures(self):
        failures = (
            ("dgii_approval_submission_status", "Error DGII"),
            ("dgii_approval_submission_status", "Envío rechazado por DGII"),
            ("supplier_approval_delivery_status", "Error"),
            ("supplier_approval_delivery_status", "No recibido"),
        )

        for fieldname, status in failures:
            with self.subTest(fieldname=fieldname, status=status):
                self.assertTrue(validate_commercial_approval_retry(fieldname, status))

    def test_requires_confirmation_to_retry_uncertain_transmissions(self):
        for fieldname in (
            "dgii_approval_submission_status",
            "supplier_approval_delivery_status",
        ):
            with self.subTest(fieldname=fieldname):
                with self.assertRaisesRegex(ValueError, "confirmación explícita"):
                    validate_commercial_approval_retry(fieldname, "Envío incierto")
                self.assertTrue(
                    validate_commercial_approval_retry(fieldname, "Envío incierto", True)
                )

    def test_blocks_successful_in_progress_and_unknown_states(self):
        blocked_states = (
            ("dgii_approval_submission_status", "Aceptado por DGII"),
            ("supplier_approval_delivery_status", "ARECF recibido"),
            ("supplier_approval_delivery_status", "Envío en curso"),
            ("supplier_approval_delivery_status", "Estado desconocido"),
        )

        for fieldname, status in blocked_states:
            with self.subTest(fieldname=fieldname, status=status):
                with self.assertRaises(ValueError):
                    validate_commercial_approval_retry(fieldname, status, True)

    def test_allows_first_transmission_states(self):
        for status in (None, "", "Pendiente", "No configurado"):
            with self.subTest(status=status):
                self.assertTrue(
                    validate_commercial_approval_retry(
                        "supplier_approval_delivery_status", status
                    )
                )


if __name__ == "__main__":
    unittest.main()