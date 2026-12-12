import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from dgii_encf.dgii_encf.doctype.ecf_document import purchase_invoice
from dgii_encf.dgii_encf.doctype.ecf_sequence import generation


class Document(dict):
    __getattr__ = dict.__getitem__
    __setattr__ = dict.__setitem__


def _frappe_stub(db):
    def throw(message, error_type=None):
        raise (error_type or ValueError)(message)

    return SimpleNamespace(db=db, ValidationError=ValueError, throw=throw)


class PurchaseInvoiceAmendmentTests(unittest.TestCase):
    def _invoice(self, **values):
        return Document(
            {
                "name": "PINV-AMENDED",
                "amended_from": "PINV-ORIGINAL",
                "company": "Company A",
                "supplier": "Supplier A",
                "dgii_ecf_type": "31",
                "dgii_encf": "E310000000001",
                **values,
            }
        )

    def test_amended_invoice_can_keep_same_supplier_encf_without_received_link(self):
        source = Document(
            name="PINV-ORIGINAL",
            docstatus=2,
            company="Company A",
            supplier="Supplier A",
            dgii_ecf_type="31",
            dgii_encf="E310000000001",
        )
        exists_filters = []

        def exists(doctype, filters):
            exists_filters.append(filters)
            excluded = filters.get("name", [None, []])[1]
            return source.name not in excluded

        fake_frappe = _frappe_stub(
            SimpleNamespace(
                exists=exists,
                get_value=Mock(return_value=source),
            )
        )
        with (
            patch.object(purchase_invoice, "frappe", fake_frappe),
            patch.object(purchase_invoice, "_", lambda message: message),
            patch.object(purchase_invoice, "is_electronic_invoicing_enabled", return_value=True),
            patch.object(purchase_invoice, "_associate_received_ecf", return_value=None),
        ):
            purchase_invoice.validate_purchase_invoice_ecf(self._invoice())

        self.assertEqual(
            exists_filters[0]["name"],
            ["not in", ["PINV-AMENDED", "PINV-ORIGINAL"]],
        )

    def test_purchase_invoice_validation_reads_totals_from_linked_received_ecf(self):
        invoice = self._invoice(currency="DOP", grand_total="118.00", dgii_received_document="ECF-RECEIVED-001")
        received = Document(total="118.00", total_itbis="18.00", document_xml=None, currency="DOP")
        database = SimpleNamespace(
            get_value=Mock(
                side_effect=lambda doctype, *args, **kwargs: (
                    received if doctype == "ECF Received Document" else None
                )
            )
        )
        fake_frappe = _frappe_stub(database)
        total_validation = Mock()

        with (
            patch.object(purchase_invoice, "frappe", fake_frappe),
            patch.object(purchase_invoice, "is_electronic_invoicing_enabled", return_value=True),
            patch.object(purchase_invoice, "validate_purchase_invoice_ecf"),
            patch.object(purchase_invoice, "_", lambda message: message),
            patch.object(purchase_invoice, "calculate_purchase_invoice_itbis", return_value="18.00"),
            patch.object(purchase_invoice, "validate_received_ecf_totals", total_validation),
        ):
            purchase_invoice.validate_purchase_invoice_ecf_before_submit(invoice)

        database.get_value.assert_any_call(
            "ECF Received Document",
            "ECF-RECEIVED-001",
            ["total", "total_itbis", "currency"],
            as_dict=True,
        )
        database.get_value.assert_any_call("Supplier", "Supplier A", "dgii_not_registered")
        total_validation.assert_called_once_with("118.00", "18.00", "118.00", "18.00")

    def test_purchase_invoice_validation_rejects_missing_linked_received_ecf(self):
        invoice = self._invoice(dgii_received_document="ECF-MISSING")
        fake_frappe = _frappe_stub(SimpleNamespace(get_value=Mock(return_value=None)))

        with (
            patch.object(purchase_invoice, "frappe", fake_frappe),
            patch.object(purchase_invoice, "is_electronic_invoicing_enabled", return_value=True),
            patch.object(purchase_invoice, "validate_purchase_invoice_ecf"),
            patch.object(purchase_invoice, "_", lambda message: message),
        ):
            with self.assertRaisesRegex(ValueError, "No se encontró el e-CF recibido"):
                purchase_invoice.validate_purchase_invoice_ecf_before_submit(invoice)

    def test_totals_warning_is_informative_and_explains_withholding(self):
        fake_frappe = SimpleNamespace(msgprint=Mock())
        invoice = self._invoice(currency="DOP", grand_total="90.00")
        received = Document(currency="DOP", total="118.00")
        with patch.object(purchase_invoice, "frappe", fake_frappe), patch.object(purchase_invoice, "_", lambda text: text):
            purchase_invoice._warn_received_ecf_totals(invoice, received, "18.00", "18.00")
        message = fake_frappe.msgprint.call_args.args[0]
        self.assertIn("90.00", message)
        self.assertIn("118.00", message)
        self.assertIn("retencion", message.lower())

    def test_totals_warning_does_not_compare_different_currencies(self):
        fake_frappe = SimpleNamespace(msgprint=Mock())
        invoice = self._invoice(currency="USD", grand_total="10.00")
        received = Document(currency="DOP", total="600.00")
        with patch.object(purchase_invoice, "frappe", fake_frappe), patch.object(purchase_invoice, "_", lambda text: text):
            purchase_invoice._warn_received_ecf_totals(invoice, received, "1.80", "108.00")
        message = fake_frappe.msgprint.call_args.args[0]
        self.assertIn("moneda", message.lower())
        self.assertNotIn("600.00", message)

    def test_submit_with_different_totals_warns_without_blocking(self):
        invoice = self._invoice(currency="DOP", grand_total="90", taxes=[], dgii_received_document="ECF-RECEIVED-001")
        received = Document(total="118", total_itbis="18", currency="DOP", document_xml=None)
        fake_frappe = _frappe_stub(SimpleNamespace(get_value=Mock(return_value=received)))
        fake_frappe.msgprint = Mock()
        with (
            patch.object(purchase_invoice, "frappe", fake_frappe),
            patch.object(purchase_invoice, "is_electronic_invoicing_enabled", return_value=True),
            patch.object(purchase_invoice, "validate_purchase_invoice_ecf"),
            patch.object(purchase_invoice, "_", lambda text: text),
        ):
            purchase_invoice.validate_purchase_invoice_ecf_before_submit(invoice)
        self.assertIn("90.00", fake_frappe.msgprint.call_args.args[0])

    def test_amended_invoice_excludes_matching_cancelled_ancestor_chain(self):
        ancestor_chain = {
            "ACC-PINV-2026-00001-1": Document(
                name="ACC-PINV-2026-00001-1",
                amended_from="ACC-PINV-2026-00001",
                docstatus=2,
                company="Company A",
                supplier="Supplier A",
                dgii_ecf_type="31",
                dgii_encf="E310000017008",
            ),
            "ACC-PINV-2026-00001": Document(
                name="ACC-PINV-2026-00001",
                amended_from=None,
                docstatus=2,
                company="Company A",
                supplier="Supplier A",
                dgii_ecf_type="31",
                dgii_encf="E310000017008",
            ),
        }
        duplicate_names = list(ancestor_chain)
        exists_filters = []

        def get_value(doctype, name, fields=None, **kwargs):
            if doctype == "Purchase Invoice":
                return ancestor_chain.get(name)
            return None

        def exists(doctype, filters):
            exists_filters.append(filters)
            excluded = filters["name"][1]
            return any(name not in excluded for name in duplicate_names)

        fake_frappe = _frappe_stub(SimpleNamespace(exists=exists, get_value=get_value))
        invoice = self._invoice(
            name="ACC-PINV-2026-00001-1-1",
            amended_from="ACC-PINV-2026-00001-1",
            dgii_ecf_type="31",
            dgii_encf="E310000017008",
        )
        with (
            patch.object(purchase_invoice, "frappe", fake_frappe),
            patch.object(purchase_invoice, "_", lambda message: message),
            patch.object(purchase_invoice, "is_electronic_invoicing_enabled", return_value=True),
            patch.object(purchase_invoice, "_associate_received_ecf", return_value=None),
        ):
            purchase_invoice.validate_purchase_invoice_ecf(invoice)

        self.assertEqual(
            exists_filters[0]["name"],
            [
                "not in",
                [
                    "ACC-PINV-2026-00001-1-1",
                    "ACC-PINV-2026-00001-1",
                    "ACC-PINV-2026-00001",
                ],
            ],
        )

    def test_amended_invoice_still_rejects_encf_used_by_unrelated_invoice(self):
        source = Document(
            name="PINV-ORIGINAL",
            docstatus=2,
            company="Company A",
            supplier="Supplier A",
            dgii_ecf_type="31",
            dgii_encf="E310000000001",
        )
        fake_frappe = _frappe_stub(
            SimpleNamespace(
                exists=Mock(return_value=True),
                get_value=Mock(return_value=source),
            )
        )
        with (
            patch.object(purchase_invoice, "frappe", fake_frappe),
            patch.object(purchase_invoice, "_", lambda message: message),
            patch.object(purchase_invoice, "is_electronic_invoicing_enabled", return_value=True),
            patch.object(purchase_invoice, "_associate_received_ecf", return_value=None),
        ):
            with self.assertRaisesRegex(ValueError, "registrado para el mismo proveedor"):
                purchase_invoice.validate_purchase_invoice_ecf(self._invoice())

    def test_amendment_does_not_exclude_source_before_it_is_cancelled(self):
        source = Document(
            name="PINV-ORIGINAL",
            docstatus=1,
            company="Company A",
            supplier="Supplier A",
            dgii_ecf_type="31",
            dgii_encf="E310000000001",
        )
        exists_filters = []

        def exists(doctype, filters):
            exists_filters.append(filters)
            return True

        fake_frappe = _frappe_stub(
            SimpleNamespace(
                exists=exists,
                get_value=Mock(return_value=source),
            )
        )
        invoice = self._invoice()
        with (
            patch.object(purchase_invoice, "frappe", fake_frappe),
            patch.object(purchase_invoice, "_", lambda message: message),
            patch.object(purchase_invoice, "is_electronic_invoicing_enabled", return_value=True),
            patch.object(purchase_invoice, "_associate_received_ecf", return_value=None),
        ):
            with self.assertRaisesRegex(ValueError, "registrado para el mismo proveedor"):
                purchase_invoice.validate_purchase_invoice_ecf(invoice)

        self.assertEqual(exists_filters[0]["name"], ["not in", ["PINV-AMENDED"]])

    def test_cancelled_type_41_invoice_can_be_amended_after_dgii_acceptance(self):
        source = Document(
            name="PINV-ORIGINAL",
            docstatus=2,
            company="Company A",
            supplier="Supplier A",
            dgii_ecf_type=None,
            dgii_encf=None,
        )

        def get_value(doctype, filters, fields=None, **kwargs):
            if doctype == "Purchase Invoice":
                return source
            if doctype == "ECF Document":
                return Document(ecf_type="41", dgii_status="Aceptado")
            return None

        fake_frappe = _frappe_stub(SimpleNamespace(get_value=get_value, exists=Mock(return_value=False)))
        invoice = self._invoice(
            dgii_ecf_type=None,
            dgii_encf=None,
            dgii_generate_ecf_type="41",
        )
        with (
            patch.object(purchase_invoice, "frappe", fake_frappe),
            patch.object(purchase_invoice, "_", lambda message: message),
            patch.object(purchase_invoice, "is_electronic_invoicing_enabled", return_value=True),
            patch.object(purchase_invoice, "_associate_received_ecf", return_value=None),
        ):
            purchase_invoice.validate_purchase_invoice_ecf(invoice)

    def test_cancelled_type_41_invoice_can_be_amended_after_commercial_approval(self):
        source = Document(
            name="PINV-ORIGINAL",
            docstatus=2,
            company="Company A",
            supplier="Supplier A",
            dgii_ecf_type=None,
            dgii_encf=None,
        )

        def get_value(doctype, filters, fields=None, **kwargs):
            if doctype == "Purchase Invoice":
                return source
            if doctype == "ECF Document":
                return Document(
                    ecf_type="41",
                    dgii_status="En proceso",
                    commercial_status="Aceptado",
                )
            return None

        fake_frappe = _frappe_stub(SimpleNamespace(get_value=get_value, exists=Mock(return_value=False)))
        invoice = self._invoice(
            dgii_ecf_type=None,
            dgii_encf=None,
            dgii_generate_ecf_type="41",
        )
        with (
            patch.object(purchase_invoice, "frappe", fake_frappe),
            patch.object(purchase_invoice, "_", lambda message: message),
            patch.object(purchase_invoice, "is_electronic_invoicing_enabled", return_value=True),
            patch.object(purchase_invoice, "_associate_received_ecf", return_value=None),
        ):
            purchase_invoice.validate_purchase_invoice_ecf(invoice)

    def test_type_41_amendment_is_allowed_before_dgii_acceptance(self):
        source = Document(
            name="PINV-ORIGINAL",
            docstatus=2,
            company="Company A",
            supplier="Supplier A",
            dgii_ecf_type=None,
            dgii_encf=None,
        )

        def get_value(doctype, filters, fields=None, **kwargs):
            if doctype == "Purchase Invoice":
                return source
            if doctype == "ECF Document":
                return Document(ecf_type="41", dgii_status="En proceso")
            return None

        fake_frappe = _frappe_stub(SimpleNamespace(get_value=get_value, exists=Mock(return_value=False)))
        invoice = self._invoice(
            dgii_ecf_type=None,
            dgii_encf=None,
            dgii_generate_ecf_type="41",
        )
        with (
            patch.object(purchase_invoice, "frappe", fake_frappe),
            patch.object(purchase_invoice, "_", lambda message: message),
            patch.object(purchase_invoice, "is_electronic_invoicing_enabled", return_value=True),
            patch.object(purchase_invoice, "_associate_received_ecf", return_value=None),
        ):
            purchase_invoice.validate_purchase_invoice_ecf(invoice)

    def test_amended_purchase_ecf_reuses_reserved_number_without_reserving_another(self):
        source = self._invoice(
            name="PINV-AMENDED",
            amended_from="PINV-ORIGINAL",
            dgii_generate_ecf_type="41",
            dgii_generated_encf=None,
            supplier_name="Proveedor informal",
            grand_total=100,
            currency="DOP",
        )
        source.doctype = "Purchase Invoice"
        amended_ecf = Document(
            name="ECF-ORIGINAL",
            ecf_type="41",
            encf="E410000000001",
            signed_xml=None,
            submission_xml=None,
            dgii_status="No enviado",
            track_id=None,
            sequence_usage_status="No informado",
        )

        def get_value(doctype, filters, fields=None, **kwargs):
            if doctype == "Supplier":
                return 1
            if doctype == "ECF Document" and filters == {"purchase_invoice": "PINV-AMENDED"}:
                return None
            if doctype == "ECF Document" and filters == {"purchase_invoice": "PINV-ORIGINAL"}:
                return amended_ecf
            return None

        fake_frappe = _frappe_stub(SimpleNamespace(sql=Mock(), get_value=get_value))
        reassigned = Document(name="ECF-ORIGINAL", encf="E410000000001")
        with (
            patch.object(generation, "frappe", fake_frappe),
            patch.object(generation, "_", lambda message: message),
            patch.object(generation, "lock_electronic_invoicing_enabled", return_value=True),
            patch.object(generation, "_source_buyer", return_value=("101010101", "Proveedor informal")),
            patch.object(generation, "_reassign_amended_ecf", return_value=reassigned) as reassign,
            patch.object(generation, "_generate_xml_if_configured") as generate_xml,
            patch.object(generation, "_reserve_sequence_number") as reserve,
        ):
            generation._generate_ecf_for_source(
                source,
                source_doctype="Purchase Invoice",
                type_field="dgii_generate_ecf_type",
                encf_field="dgii_generated_encf",
                source_field="purchase_invoice",
                allowed_types={"41", "47"},
            )

        reassign.assert_called_once()
        generate_xml.assert_called_once_with(reassigned, "41", "Company A")
        reserve.assert_not_called()

    def test_approved_amended_purchase_ecf_gets_a_new_number(self):
        source = self._invoice(
            name="PINV-AMENDED",
            amended_from="PINV-ORIGINAL",
            dgii_generate_ecf_type="41",
            dgii_generated_encf=None,
            supplier_name="Proveedor informal",
            grand_total=100,
            currency="DOP",
        )
        source.doctype = "Purchase Invoice"
        source.db_set = Mock()
        amended_ecf = Document(
            name="ECF-ORIGINAL",
            ecf_type="41",
            encf="E410000000001",
            signed_xml="signed.xml",
            submission_xml="submission.xml",
            dgii_status="Aceptado",
            track_id="TRACK-ORIGINAL",
            sequence_usage_status="Usado",
            commercial_status="Aceptado",
            commercial_approval_file="approval.xml",
        )

        def get_value(doctype, filters, fields=None, **kwargs):
            if doctype == "Supplier":
                return 1
            if doctype == "ECF Document" and filters == {"purchase_invoice": "PINV-AMENDED"}:
                return None
            if doctype == "ECF Document" and filters == {"purchase_invoice": "PINV-ORIGINAL"}:
                return amended_ecf
            return None

        fake_frappe = _frappe_stub(SimpleNamespace(sql=Mock(), get_value=get_value))
        created_ecf = SimpleNamespace(insert=Mock())
        fake_frappe.get_doc = Mock(return_value=created_ecf)
        sequence = Document(name="SEQ-41", next_number=2, expiry_date=None)
        with (
            patch.object(generation, "frappe", fake_frappe),
            patch.object(generation, "_", lambda message: message),
            patch.object(generation, "lock_electronic_invoicing_enabled", return_value=True),
            patch.object(generation, "_source_buyer", return_value=("101010101", "Proveedor informal")),
            patch.object(generation, "_source_total", return_value=100),
            patch.object(generation, "_reserve_sequence_number", return_value=sequence) as reserve,
            patch.object(generation, "generate_encf", return_value="E410000000002"),
            patch.object(generation, "today", return_value="2026-12-09"),
            patch.object(generation, "_reassign_amended_ecf") as reassign,
            patch.object(generation, "_generate_xml_if_configured") as generate_xml,
        ):
            generation._generate_ecf_for_source(
                source,
                source_doctype="Purchase Invoice",
                type_field="dgii_generate_ecf_type",
                encf_field="dgii_generated_encf",
                source_field="purchase_invoice",
                allowed_types={"41", "47"},
            )

        reserve.assert_called_once_with("Company A", "41")
        reassign.assert_not_called()
        created_values = fake_frappe.get_doc.call_args.args[0]
        self.assertEqual(created_values["encf"], "E410000000002")
        self.assertEqual(created_values["purchase_invoice"], "PINV-AMENDED")
        source.db_set.assert_called_once_with("dgii_generated_encf", "E410000000002", update_modified=False)
        generate_xml.assert_called_once_with(created_ecf, "41", "Company A")


if __name__ == "__main__":
    unittest.main()