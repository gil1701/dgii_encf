import sys
import unittest
from types import ModuleType, SimpleNamespace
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

    def test_unregistered_supplier_cannot_use_received_supplier_ecf(self):
        fake_frappe = _frappe_stub(
            SimpleNamespace(
                exists=Mock(return_value=False),
                get_value=Mock(side_effect=lambda doctype, *args, **kwargs: 1 if doctype == "Supplier" else None),
            )
        )
        invoice = self._invoice()

        with (
            patch.object(purchase_invoice, "frappe", fake_frappe),
            patch.object(purchase_invoice, "_", lambda message: message),
            patch.object(purchase_invoice, "is_electronic_invoicing_enabled", return_value=True),
            patch.object(purchase_invoice, "_associate_received_ecf", return_value=None),
        ):
            with self.assertRaisesRegex(ValueError, "no registrado en DGII.*e-CF recibido"):
                purchase_invoice.validate_purchase_invoice_ecf(invoice)

    def test_unregistered_supplier_cannot_generate_ecf47_from_purchase_invoice(self):
        fake_frappe = _frappe_stub(
            SimpleNamespace(
                exists=Mock(return_value=False),
                get_value=Mock(side_effect=lambda doctype, *args, **kwargs: 1 if doctype == "Supplier" else None),
            )
        )
        invoice = self._invoice(
            dgii_ecf_type=None,
            dgii_encf=None,
            dgii_generate_ecf_type="47",
        )

        with (
            patch.object(purchase_invoice, "frappe", fake_frappe),
            patch.object(purchase_invoice, "_", lambda message: message),
            patch.object(purchase_invoice, "is_electronic_invoicing_enabled", return_value=True),
            patch.object(purchase_invoice, "_associate_received_ecf", return_value=None),
        ):
            with self.assertRaisesRegex(ValueError, "solo permite generar el e-CF 41"):
                purchase_invoice.validate_purchase_invoice_ecf(invoice)

    def test_purchase_credit_note_source_total_restores_deducted_itbis_withholding(self):
        source = Document(
            {
                "name": "PINV-34-RET",
                "grand_total": -3250.0,
                "base_grand_total": -3250.0,
                "conversion_rate": 1,
                "dgii_generate_ecf_type": "34",
                "items": [
                    {"name": "item-1", "item_code": "PROD-18", "net_amount": -1000.0},
                ],
                "taxes": [
                    {
                        "name": "tax-add",
                        "charge_type": "On Net Total",
                        "account_head": "ITBIS - OPSO",
                        "add_deduct_tax": "Add",
                        "tax_amount": -300.0,
                        "tax_amount_after_discount_amount": -300.0,
                        "base_tax_amount": -300.0,
                        "base_tax_amount_after_discount_amount": -300.0,
                    },
                    {
                        "name": "tax-deduct",
                        "category": "Total",
                        "charge_type": "On Previous Row Amount",
                        "account_head": "230010 - ITBIS retenidos 100% - OPSO",
                        "add_deduct_tax": "Deduct",
                        "tax_amount": -300.0,
                        "tax_amount_after_discount_amount": -300.0,
                        "base_tax_amount": -300.0,
                        "base_tax_amount_after_discount_amount": -300.0,
                        "dgii_withholding_type": "ITBIS",
                    },
                ],
                "item_wise_tax_details": [],
            }
        )
        with patch(
            "dgii_encf.dgii_encf.doctype.ecf_sequence.tax_integration.native_withholding_account_types_for_invoice",
            return_value={},
        ):
            total = generation._source_total(source, "Purchase Invoice")

        self.assertEqual(str(total), "3550.00")

    def test_sales_invoice_export_country_prefers_shipping_then_billing_then_customer_address(self):
        countries = {
            "ADDR-SHIP": "United States",
            "ADDR-BILL": "Spain",
            "ADDR-CUST": "Canada",
        }
        fake_frappe = SimpleNamespace(
            get_cached_value=lambda doctype, name, field: (
                "ADDR-CUST"
                if doctype == "Customer" and field == "customer_primary_address"
                else countries.get(name, "")
            )
        )
        with patch.object(generation, "frappe", fake_frappe):
            self.assertEqual(
                generation._sales_invoice_export_country(
                    Document(shipping_address_name="ADDR-SHIP", customer_address="ADDR-BILL", customer="C1")
                ),
                "United States",
            )
            self.assertEqual(
                generation._sales_invoice_export_country(
                    Document(shipping_address_name="", customer_address="ADDR-BILL", customer="C1")
                ),
                "Spain",
            )
            self.assertEqual(
                generation._sales_invoice_export_country(
                    Document(shipping_address_name="", customer_address="", customer="C1")
                ),
                "Canada",
            )

    def test_purchase_e_cf_types_generate_xml_when_company_settings_exist(self):
        fake_ecf_document_module = ModuleType(
            "dgii_encf.dgii_encf.doctype.ecf_document.ecf_document"
        )
        fake_ecf_document_module.generate_ecf_xml_for_document = Mock()
        fake_frappe = _frappe_stub(SimpleNamespace(exists=Mock(return_value=True)))

        with (
            patch.object(generation, "frappe", fake_frappe),
            patch.dict(
                sys.modules,
                {fake_ecf_document_module.__name__: fake_ecf_document_module},
            ),
        ):
            for ecf_type in ("41", "47"):
                with self.subTest(ecf_type=ecf_type):
                    generation._generate_xml_if_configured(
                        SimpleNamespace(name=f"ECF-{ecf_type}"), ecf_type, "Company A"
                    )

        self.assertEqual(fake_ecf_document_module.generate_ecf_xml_for_document.call_count, 2)

    def test_purchase_invoice_submit_signs_and_enqueues_signed_e_cf_after_commit(self):
        for ecf_type in ("41", "47"):
            with self.subTest(ecf_type=ecf_type):
                invoice = SimpleNamespace(
                    name=f"PINV-{ecf_type}",
                    company="Company A",
                    get=lambda fieldname: ecf_type if fieldname == "dgii_generate_ecf_type" else None,
                )
                ecf_document = SimpleNamespace(
                    name=f"ECF-{ecf_type}",
                    generated_xml="private/generated.xml",
                    signed_xml=None,
                    ecf_type=ecf_type,
                    dgii_status="No enviado",
                    reload=Mock(),
                )
                sign_xml = Mock(
                    side_effect=lambda _name: setattr(ecf_document, "signed_xml", "private/signed.xml")
                )
                ecf_document_module = ModuleType(
                    "dgii_encf.dgii_encf.doctype.ecf_document.ecf_document"
                )
                ecf_document_module.generate_ecf_xml_for_document = Mock()
                ecf_document_module.sign_ecf_xml = sign_xml
                fake_frappe = SimpleNamespace(
                    session=SimpleNamespace(user="cashier@example.com"),
                    set_user=Mock(),
                    db=SimpleNamespace(get_value=Mock(return_value=ecf_document.name)),
                    get_doc=Mock(return_value=ecf_document),
                    enqueue=Mock(),
                )

                with (
                    patch.object(generation, "frappe", fake_frappe),
                    patch.object(generation, "is_electronic_invoicing_enabled", return_value=True),
                    patch.object(generation, "_generate_ecf_for_source") as generate,
                    patch.dict(sys.modules, {ecf_document_module.__name__: ecf_document_module}),
                ):
                    generation.generate_ecf_for_purchase_invoice(invoice)

                generate.assert_called_once()
                sign_xml.assert_called_once_with(ecf_document.name)
                fake_frappe.enqueue.assert_called_once_with(
                    "dgii_encf.dgii_encf.doctype.ecf_document.ecf_document.process_purchase_invoice_ecf_submission",
                    queue="long",
                    timeout=300,
                    enqueue_after_commit=True,
                    name=ecf_document.name,
                )
                fake_frappe.set_user.assert_any_call("Administrator")
                fake_frappe.set_user.assert_any_call("cashier@example.com")

    def test_purchase_invoice_with_received_ecf_does_not_start_outbound_issuance(self):
        invoice = SimpleNamespace(
            name="PINV-RECEIVED",
            company="Company A",
            get=lambda fieldname: None,
        )

        with (
            patch.object(generation, "is_electronic_invoicing_enabled", return_value=True),
            patch.object(generation, "_generate_ecf_for_source") as generate,
        ):
            generation.generate_ecf_for_purchase_invoice(invoice)

        generate.assert_not_called()

    def test_purchase_invoice_ecf_state_exposes_print_only_after_accepted_signed_match(self):
        cases = (
            ("Aceptado", "private/signed.xml", "No solicitada", True),
            ("En proceso", "private/signed.xml", "No solicitada", False),
            ("Aceptado", None, "No solicitada", False),
            ("Aceptado", "private/signed.xml", "Anulando", False),
        )
        for status, signed_xml, anecf_status, expected_printable in cases:
            with self.subTest(status=status, signed_xml=signed_xml, anecf_status=anecf_status):
                invoice = Document(
                    name="PINV-41",
                    docstatus=1,
                    dgii_generate_ecf_type="41",
                    dgii_generated_encf="E410000000041",
                )
                invoice.check_permission = Mock()
                record = Document(
                    name="ECF-41",
                    dgii_status=status,
                    dgii_environment="TesteCF",
                    anecf_status=anecf_status,
                    signed_xml=signed_xml,
                    track_id="TRACK-41",
                    ecf_type="41",
                    encf="E410000000041",
                    contingency_replacement=0,
                )
                fake_frappe = SimpleNamespace(
                    get_doc=Mock(return_value=invoice),
                    db=SimpleNamespace(get_value=Mock(return_value=record)),
                )

                with patch.object(purchase_invoice, "frappe", fake_frappe):
                    state = purchase_invoice.get_purchase_invoice_ecf_state("PINV-41")

                self.assertEqual(state.printable, expected_printable)
                self.assertNotIn("signed_xml", state)
                self.assertNotIn("encf", state)
                invoice.check_permission.assert_called_once_with("read")

    def test_purchase_invoice_ecf_print_endpoint_uses_verified_server_renderer(self):
        invoice = Document(
            name="PINV-41",
            docstatus=1,
            dgii_generate_ecf_type="41",
            dgii_generated_encf="E410000000041",
        )
        invoice.check_permission = Mock()
        document = Document(
            name="ECF-41",
            purchase_invoice="PINV-41",
            ecf_type="41",
            encf="E410000000041",
            signed_xml="private/signed.xml",
            dgii_status="Aceptado",
        )
        fake_frappe = SimpleNamespace(
            session=SimpleNamespace(user="accounts@example.com"),
            set_user=Mock(),
            get_doc=Mock(side_effect=[invoice, document]),
            db=SimpleNamespace(get_value=Mock(return_value="ECF-41")),
            ValidationError=ValueError,
            throw=lambda message, error_type=None: (_ for _ in ()).throw(
                (error_type or ValueError)(message)
            ),
        )
        printing_module = ModuleType("dgii_encf.dgii_encf.doctype.ecf_document.printing")
        printing_module.ecf_print_html = Mock(return_value="<main>RI validada</main>")

        with (
            patch.object(purchase_invoice, "frappe", fake_frappe),
            patch.dict(sys.modules, {printing_module.__name__: printing_module}),
        ):
            html = purchase_invoice.get_purchase_invoice_ecf_print_html("PINV-41")

        self.assertEqual(html, "<main>RI validada</main>")
        invoice.check_permission.assert_called_once_with("read")
        printing_module.ecf_print_html.assert_called_once_with("ECF-41")
        fake_frappe.set_user.assert_any_call("Administrator")
        fake_frappe.set_user.assert_any_call("accounts@example.com")

    def test_purchase_invoice_ecf_print_endpoint_rejects_nonaccepted_state(self):
        invoice = Document(
            name="PINV-41",
            docstatus=1,
            dgii_generate_ecf_type="41",
            dgii_generated_encf="E410000000041",
        )
        invoice.check_permission = Mock()
        document = Document(
            name="ECF-41",
            purchase_invoice="PINV-41",
            ecf_type="41",
            encf="E410000000041",
            signed_xml="private/signed.xml",
            dgii_status="En proceso",
        )
        fake_frappe = SimpleNamespace(
            session=SimpleNamespace(user="accounts@example.com"),
            set_user=Mock(),
            get_doc=Mock(side_effect=[invoice, document]),
            db=SimpleNamespace(get_value=Mock(return_value="ECF-41")),
            ValidationError=ValueError,
            throw=lambda message, error_type=None: (_ for _ in ()).throw(
                (error_type or ValueError)(message)
            ),
        )
        printing_module = ModuleType("dgii_encf.dgii_encf.doctype.ecf_document.printing")
        printing_module.ecf_print_html = Mock(return_value="<main>RI</main>")

        with (
            patch.object(purchase_invoice, "frappe", fake_frappe),
            patch.object(purchase_invoice, "_", lambda message: message),
            patch.dict(sys.modules, {printing_module.__name__: printing_module}),
        ):
            with self.assertRaisesRegex(ValueError, "después de la aceptación"):
                purchase_invoice.get_purchase_invoice_ecf_print_html("PINV-41")

        printing_module.ecf_print_html.assert_not_called()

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

    def test_totals_warning_does_not_report_difference_explained_by_withholdings(self):
        fake_frappe = SimpleNamespace(msgprint=Mock())
        invoice = self._invoice(
            currency="DOP",
            grand_total="8450.70",
            base_grand_total="8450.70",
            conversion_rate="1",
            taxes=[
                {
                    "account_head": "ITBIS - Company",
                    "description": "ITBIS 18%",
                    "tax_amount": "1789.56",
                    "add_deduct_tax": "Add",
                },
                {
                    "account_head": "ITBIS retenido - Company",
                    "description": "Retención de ITBIS",
                    "tax_amount": "1789.56",
                    "category": "Total",
                    "add_deduct_tax": "Deduct",
                    "is_tax_withholding_account": 1,
                    "dgii_withholding_type": "ITBIS",
                },
                {
                    "account_head": "ISR retenido - Company",
                    "description": "Withholding Tax - RST",
                    "tax_amount": "1491.30",
                    "category": "Total",
                    "add_deduct_tax": "Deduct",
                    "is_tax_withholding_account": 1,
                    "dgii_withholding_type": "ISR",
                },
            ],
        )
        received = Document(currency="DOP", total="11731.56")

        with (
            patch.object(purchase_invoice, "frappe", fake_frappe),
            patch.object(purchase_invoice, "_", lambda text: text),
            patch.object(purchase_invoice, "native_withholding_account_types_for_invoice", return_value={}),
        ):
            purchase_invoice._warn_received_ecf_totals(invoice, received, "1789.56", "1789.56")

        fake_frappe.msgprint.assert_not_called()

    def test_submit_does_not_warn_for_withholding_template_with_retention_word_in_itbis_charge(self):
        received = Document(
            currency="DOP",
            total="11731.56",
            total_itbis="1789.56",
            document_xml=None,
        )
        invoice = self._invoice(
            currency="DOP",
            grand_total="8450.70",
            base_grand_total="8450.70",
            conversion_rate="1",
            dgii_received_document="ECF-RECEIVED-001",
            taxes=[
                {
                    "account_head": "ITBIS - OPSO",
                    "description": "Retención 100% ITBIS a Proveedor Acogido a RST (Servicios Profesionales)",
                    "tax_amount": "1789.56",
                    "add_deduct_tax": "Add",
                },
                {
                    "account_head": "230010 - ITBIS retenidos 100% - OPSO",
                    "description": "ITBIS retenidos 100%",
                    "tax_amount": "1789.56",
                    "add_deduct_tax": "Deduct",
                    "category": "Total",
                },
                {
                    "account_head": "2310 - Retención de impuestos en origen a pagar - OPSO",
                    "description": "2310 - Retención de impuestos en origen a pagar - OPSO",
                    "tax_amount": "1491.30",
                    "add_deduct_tax": "Deduct",
                    "category": "Total",
                    "is_tax_withholding_account": 1,
                },
            ],
        )
        database = SimpleNamespace(
            get_value=Mock(
                side_effect=lambda doctype, *args, **kwargs: (
                    received if doctype == "ECF Received Document" else None
                )
            )
        )
        fake_frappe = _frappe_stub(database)
        fake_frappe.msgprint = Mock()
        account_types = {
            "230010 - ITBIS retenidos 100% - OPSO": "ITBIS",
            "2310 - Retención de impuestos en origen a pagar - OPSO": "ISR",
        }

        with (
            patch.object(purchase_invoice, "frappe", fake_frappe),
            patch.object(purchase_invoice, "is_electronic_invoicing_enabled", return_value=True),
            patch.object(purchase_invoice, "validate_purchase_invoice_ecf"),
            patch.object(purchase_invoice, "native_withholding_account_types_for_invoice", return_value=account_types),
            patch.object(purchase_invoice, "_", lambda text: text),
        ):
            purchase_invoice.validate_purchase_invoice_ecf_before_submit(invoice)

        fake_frappe.msgprint.assert_not_called()

    def test_unclassified_withholding_keeps_warning_and_does_not_block(self):
        fake_frappe = SimpleNamespace(msgprint=Mock())
        invoice = self._invoice(
            currency="DOP",
            grand_total="100.00",
            taxes=[
                {
                    "account_head": "Other payable - Company",
                    "description": "Tax withholding",
                    "tax_amount": "15.00",
                    "category": "Total",
                    "add_deduct_tax": "Deduct",
                    "is_tax_withholding_account": 1,
                },
            ],
        )
        received = Document(currency="DOP", total="115.00")

        with (
            patch.object(purchase_invoice, "frappe", fake_frappe),
            patch.object(purchase_invoice, "_", lambda text: text),
            patch.object(purchase_invoice, "native_withholding_account_types_for_invoice", return_value={}),
        ):
            purchase_invoice._warn_received_ecf_totals(invoice, received, None, None)

        message = fake_frappe.msgprint.call_args.args[0]
        self.assertIn("factura 100.00", message)
        self.assertIn("clasificación DGII", message)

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
            if doctype == "Supplier":
                return 1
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
            if doctype == "Supplier":
                return 1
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
            if doctype == "Supplier":
                return 1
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