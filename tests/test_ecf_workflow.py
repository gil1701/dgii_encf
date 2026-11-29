import unittest

from dgii_encf.dgii_encf.doctype.ecf_document.validation_workflow import run_validate_sign_send


class ECFValidationWorkflowTests(unittest.TestCase):
    def test_generates_signs_persists_and_sends_in_order(self):
        actions = []

        result = run_validate_sign_send(
            has_generated_xml=False,
            has_signed_xml=False,
            generate_xml=lambda: actions.append("generate"),
            sign_xml=lambda: actions.append("sign"),
            persist=lambda: actions.append("persist"),
            send=lambda: actions.append("send") or {"status": "Enviado"},
        )

        self.assertEqual(actions, ["generate", "sign", "persist", "send"])
        self.assertEqual(result, {"status": "Enviado"})

    def test_reuses_generated_and_signed_xml_without_signing_twice(self):
        actions = []

        run_validate_sign_send(
            has_generated_xml=True,
            has_signed_xml=True,
            generate_xml=lambda: actions.append("generate"),
            sign_xml=lambda: actions.append("sign"),
            persist=lambda: actions.append("persist"),
            send=lambda: actions.append("send"),
        )

        self.assertEqual(actions, ["persist", "send"])

    def test_does_not_persist_or_send_if_signing_fails(self):
        actions = []

        def fail_signing():
            actions.append("sign")
            raise ValueError("XML inválido")

        with self.assertRaisesRegex(ValueError, "XML inválido"):
            run_validate_sign_send(
                has_generated_xml=True,
                has_signed_xml=False,
                generate_xml=lambda: actions.append("generate"),
                sign_xml=fail_signing,
                persist=lambda: actions.append("persist"),
                send=lambda: actions.append("send"),
            )

        self.assertEqual(actions, ["sign"])


if __name__ == "__main__":
    unittest.main()