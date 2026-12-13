import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import dgii_encf.dgii_fiscal_reports.payment_repair as repair_module


class AttrDict(dict):
    __getattr__ = dict.get


class PaymentClassificationRepairTests(unittest.TestCase):
    def setUp(self):
        self.report = SimpleNamespace(
            doctype="DGII Fiscal Report 607",
            company="TEST-COMPANY",
            fiscal_period="202612",
            check_permission=Mock(),
        )
        self.invoice = AttrDict(
            name="POS-SINV-001",
            posting_date="2026-12-03",
            dgii_ecf_type="32",
            dgii_607_ncf="",
        )
        self.payment = AttrDict(
            name="PAY-ROW-001",
            parent="POS-SINV-001",
            mode_of_payment="Cash",
            amount="50.00",
            dgii_encf_payment_method="",
        )
        self.comment_docs = []

        def get_doc(doctype_or_doc, name=None):
            if isinstance(doctype_or_doc, str):
                return self.report
            self.comment_docs.append(doctype_or_doc)
            comment = Mock()
            return comment

        def get_all(doctype, **kwargs):
            if doctype == "Sales Invoice":
                return [self.invoice]
            if doctype == "Sales Invoice Payment":
                return [self.payment]
            if doctype == "Mode of Payment":
                return [AttrDict(name="Cash", dgii_encf_payment_method="Efectivo")]
            self.fail(f"Unexpected query for {doctype}")

        def get_value(doctype, name, fieldname, **kwargs):
            if doctype == "Sales Invoice":
                return AttrDict(
                    company="TEST-COMPANY",
                    docstatus=1,
                    is_pos=1,
                    posting_date="2026-12-03",
                    dgii_ecf_type="32",
                    dgii_607_ncf="",
                )
            if doctype == "Sales Invoice Payment":
                return AttrDict(
                    parent=self.payment.parent,
                    mode_of_payment=self.payment.mode_of_payment,
                    amount=self.payment.amount,
                    dgii_encf_payment_method=self.payment.dgii_encf_payment_method,
                )
            if doctype == "Mode of Payment":
                return "Efectivo"
            self.fail(f"Unexpected value lookup for {doctype}")

        self.fake_frappe = SimpleNamespace(
            get_doc=Mock(side_effect=get_doc),
            get_all=Mock(side_effect=get_all),
            get_meta=Mock(return_value=SimpleNamespace(has_field=lambda fieldname: True)),
            get_roles=Mock(return_value=["Accounts Manager"]),
            throw=Mock(side_effect=lambda message, exc=None, **kwargs: (_ for _ in ()).throw(exc(message))),
            PermissionError=PermissionError,
            ValidationError=ValueError,
            db=SimpleNamespace(get_value=Mock(side_effect=get_value), set_value=Mock()),
        )
        self.frappe_patch = patch.object(repair_module, "frappe", self.fake_frappe)
        self.frappe_patch.start()
        self.addCleanup(self.frappe_patch.stop)
        self.translation_patch = patch.object(repair_module, "_", side_effect=lambda message: message)
        self.translation_patch.start()
        self.addCleanup(self.translation_patch.stop)

    def test_preview_is_company_period_scoped_and_does_not_write(self):
        result = repair_module.repair_pos_payment_classifications("DFR-TEST", apply_changes="0")

        self.assertEqual(result["candidate_count"], 1)
        self.assertEqual(result["details"][0]["method"], "Efectivo")
        self.assertFalse(result["applied"])
        self.fake_frappe.db.set_value.assert_not_called()
        self.assertEqual(self.comment_docs, [])
        invoice_query = self.fake_frappe.get_all.call_args_list[0]
        self.assertEqual(invoice_query.args[0], "Sales Invoice")
        self.assertEqual(invoice_query.kwargs["filters"]["company"], "TEST-COMPANY")
        self.assertEqual(invoice_query.kwargs["filters"]["docstatus"], 1)
        self.assertEqual(invoice_query.kwargs["filters"]["is_pos"], 1)
        self.assertEqual(
            invoice_query.kwargs["filters"]["posting_date"],
            ["between", ["2026-12-01", "2026-12-31"]],
        )

    def test_apply_sets_only_empty_child_classification_and_creates_audit_comment(self):
        result = repair_module.repair_pos_payment_classifications(
            "DFR-TEST", apply_changes="1", candidate_rows=["PAY-ROW-001"]
        )

        self.assertTrue(result["applied"])
        self.assertEqual(result["updated"], 1)
        self.assertEqual(result["updated_invoices"], 1)
        self.fake_frappe.db.set_value.assert_called_once_with(
            "Sales Invoice Payment",
            "PAY-ROW-001",
            "dgii_encf_payment_method",
            "Efectivo",
            update_modified=False,
        )
        self.assertEqual(len(self.comment_docs), 1)
        comment = self.comment_docs[0]
        self.assertEqual(comment["reference_doctype"], "Sales Invoice")
        self.assertEqual(comment["reference_name"], "POS-SINV-001")
        self.assertIn("PAY-ROW-001", comment["content"])
        self.assertIn("Efectivo", comment["content"])
        self.assertTrue(result["reload_report_required"])

    def test_apply_updates_only_the_rows_selected_from_the_preview(self):
        other_payment = AttrDict(
            name="PAY-ROW-002",
            parent="POS-SINV-001",
            mode_of_payment="Cash",
            amount="25.00",
            dgii_encf_payment_method="",
        )
        original_get_all = self.fake_frappe.get_all.side_effect

        def get_all(doctype, **kwargs):
            if doctype == "Sales Invoice Payment":
                return [self.payment, other_payment]
            return original_get_all(doctype, **kwargs)

        self.fake_frappe.get_all.side_effect = get_all

        result = repair_module.repair_pos_payment_classifications(
            "DFR-TEST", apply_changes=1, candidate_rows=["PAY-ROW-001"]
        )

        self.assertEqual(result["candidate_count"], 1)
        self.assertEqual(result["updated"], 1)
        self.fake_frappe.db.set_value.assert_called_once_with(
            "Sales Invoice Payment",
            "PAY-ROW-001",
            "dgii_encf_payment_method",
            "Efectivo",
            update_modified=False,
        )

    def test_apply_never_overwrites_a_classification_added_after_preview(self):
        self.fake_frappe.db.get_value.side_effect = [
            AttrDict(
                company="TEST-COMPANY",
                docstatus=1,
                is_pos=1,
                posting_date="2026-12-03",
                dgii_ecf_type="32",
                dgii_607_ncf="",
            ),
            AttrDict(
                parent=self.payment.parent,
                mode_of_payment=self.payment.mode_of_payment,
                amount=self.payment.amount,
                dgii_encf_payment_method="Tarjeta de crédito",
            ),
        ]

        result = repair_module.repair_pos_payment_classifications(
            "DFR-TEST", apply_changes=1, candidate_rows=["PAY-ROW-001"]
        )

        self.assertEqual(result["updated"], 0)
        self.assertEqual(result["unchanged_during_apply"], 1)
        self.fake_frappe.db.set_value.assert_not_called()
        self.assertEqual(self.comment_docs, [])

    def test_payment_without_explicit_valid_mode_mapping_is_not_repaired(self):
        self.payment["mode_of_payment"] = "Unmapped Mode"

        result = repair_module.repair_pos_payment_classifications("DFR-TEST", apply_changes=0)

        self.assertEqual(result["candidate_count"], 0)
        self.assertEqual(result["missing_mapping"], 1)
        self.fake_frappe.db.set_value.assert_not_called()
        self.assertEqual(self.comment_docs, [])

    def test_existing_legacy_snapshot_is_not_used_by_classification_repair(self):
        self.payment["dgii_payment_method"] = "Tarjeta de crédito"

        result = repair_module.repair_pos_payment_classifications("DFR-TEST", apply_changes=0)

        self.assertEqual(result["candidate_count"], 1)
        self.assertEqual(result["already_classified"], 0)
        self.assertEqual(result["details"][0]["method"], "Efectivo")
        self.fake_frappe.db.set_value.assert_not_called()

    def test_apply_does_not_use_a_mode_mapping_that_changed_after_preview_query(self):
        self.fake_frappe.db.get_value.side_effect = [
            AttrDict(
                company="TEST-COMPANY",
                docstatus=1,
                is_pos=1,
                posting_date="2026-12-03",
                dgii_ecf_type="32",
                dgii_607_ncf="",
            ),
            AttrDict(
                parent=self.payment.parent,
                mode_of_payment=self.payment.mode_of_payment,
                amount=self.payment.amount,
                dgii_encf_payment_method="",
            ),
        ]
        original_get_all = self.fake_frappe.get_all.side_effect
        mode_mapping_queries = 0

        def get_all(doctype, **kwargs):
            nonlocal mode_mapping_queries
            if doctype == "Mode of Payment":
                mode_mapping_queries += 1
                method = "Efectivo" if mode_mapping_queries == 1 else "Tarjeta de crédito"
                return [AttrDict(name="Cash", dgii_encf_payment_method=method)]
            return original_get_all(doctype, **kwargs)

        self.fake_frappe.get_all.side_effect = get_all

        result = repair_module.repair_pos_payment_classifications(
            "DFR-TEST", apply_changes=1, candidate_rows=["PAY-ROW-001"]
        )

        self.assertEqual(result["updated"], 0)
        self.assertEqual(result["unchanged_during_apply"], 1)
        self.fake_frappe.db.set_value.assert_not_called()
        self.assertEqual(self.comment_docs, [])

    def test_apply_requires_the_rows_selected_from_a_preview(self):
        with self.assertRaisesRegex(ValueError, "requiere seleccionar filas"):
            repair_module.repair_pos_payment_classifications("DFR-TEST", apply_changes=1)

        self.fake_frappe.db.set_value.assert_not_called()

    def test_opens_only_the_dedicated_607_doctype(self):
        repair_module.repair_pos_payment_classifications("DFR-TEST")

        self.fake_frappe.get_doc.assert_called_once_with("DGII Fiscal Report 607", "DFR-TEST")
        self.fake_frappe.db.set_value.assert_not_called()

    def test_rejects_users_without_manager_role(self):
        self.fake_frappe.get_roles.return_value = ["Accounts User"]

        with self.assertRaisesRegex(PermissionError, "Gerente de cuentas"):
            repair_module.repair_pos_payment_classifications("DFR-TEST")

        self.fake_frappe.get_all.assert_not_called()


if __name__ == "__main__":
    unittest.main()