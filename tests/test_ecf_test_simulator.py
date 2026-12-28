import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from lxml import etree

from dgii_encf.dgii_encf.doctype.ecf_document.schema_validation import validate_ecf_xml
from dgii_encf.dgii_encf.doctype.ecf_document.signing import sign_xml
from dgii_encf.dgii_encf.test_ecf_simulator import (
    SIMULATION_INVOICE_PROFILES,
    TEST_ECF_SEQUENCE_EXPIRY_DATE,
    TEST_ECF_SEQUENCE_MAX,
    TEST_ISSUER_RNC,
    build_random_ecf31,
    find_received_ecf_document,
    load_site_simulation_items,
    poll_dgii_acceptance,
    select_simulation_items,
)
from tests.test_ecf_generation import make_test_certificate


class FakeDGIIClient:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.queries = []

    def query_status(self, track_id):
        self.queries.append(track_id)
        return next(self.responses)


class FakeReceivedDocumentDB:
    def __init__(self, records):
        self.records = iter(records)
        self.lookups = []

    def get_value(self, doctype, name, fields, as_dict=False):
        self.lookups.append((doctype, name, fields, as_dict))
        return next(self.records)


class ECFSandboxSimulatorTests(unittest.TestCase):
    def setUp(self):
        self.issuer = {
            "tax_id": TEST_ISSUER_RNC,
            "company_name": "Emisor de Prueba",
            "address": "Avenida de Prueba 1",
        }
        self.buyer = {"tax_id": "131313131", "company_name": "Receptor de Prueba"}
        self.site_items = [
            {
                "name": "SERVICIO-CONSULTORIA",
                "item_name": "Consultoría de prueba",
                "description": "Servicio disponible en el catálogo del sitio.",
                "is_stock_item": 0,
                "dgii_tax_indicator": "1",
            },
            {
                "name": "BIEN-EQUIPO",
                "item_name": "Equipo de prueba",
                "description": "Bien disponible en el catálogo del sitio.",
                "is_stock_item": 1,
                "dgii_tax_indicator": "1",
            },
            {
                "name": "BIEN-EXENTO",
                "item_name": "Bien exento de prueba",
                "description": "Segundo bien disponible en el catálogo del sitio.",
                "is_stock_item": 1,
                "dgii_tax_indicator": "4",
            },
        ]

    def _build_invoice(self, profile="goods_and_services", items=None, buyer=None):
        selected_items = items or select_simulation_items(self.site_items, profile)
        return build_random_ecf31(
            self.issuer,
            buyer or self.buyer,
            invoice_profile=profile,
            items=selected_items,
        )

    def test_generates_random_type_31_xml_that_validates_against_dgii_schema(self):
        xml, invoice = self._build_invoice()
        p12, password = make_test_certificate()
        signed_xml = sign_xml(xml, p12, password)
        metadata = validate_ecf_xml(
            signed_xml,
            "31",
            invoice["encf"],
            expected_rnc_emisor=TEST_ISSUER_RNC,
            expected_rnc_comprador=self.buyer["tax_id"],
            expected_total=invoice["grand_total"],
        )

        self.assertEqual(metadata["encf"], invoice["encf"])
        self.assertRegex(invoice["encf"], r"^E31\d{10}$")
        sequence = int(invoice["encf"][3:])
        self.assertGreaterEqual(sequence, 1)
        self.assertLessEqual(sequence, TEST_ECF_SEQUENCE_MAX)
        self.assertEqual(invoice["sequence_expiry_date"], TEST_ECF_SEQUENCE_EXPIRY_DATE)
        self.assertEqual(
            etree.fromstring(xml).findtext("./Encabezado/IdDoc/FechaVencimientoSecuencia"),
            "31-12-2028",
        )
        self.assertGreater(float(invoice["grand_total"]), 0)
        self.assertEqual({bool(item["is_stock_item"]) for item in invoice["items"]}, {False, True})
        self.assertTrue(all(item["item_code"] in {row["name"] for row in self.site_items} for item in invoice["items"]))
        self.assertFalse(any(item["item_code"].startswith("TEST-") for item in invoice["items"]))
        self.assertEqual(etree.fromstring(xml).findtext("./Encabezado/Emisor/RNCEmisor"), TEST_ISSUER_RNC)

    def test_supports_services_goods_and_mixed_invoice_profiles(self):
        expected_stock_values = {
            "services_only": {False},
            "goods_and_services": {False, True},
            "goods_only": {True},
        }

        self.assertEqual(
            set(SIMULATION_INVOICE_PROFILES),
            set(expected_stock_values),
        )
        for profile, expected_values in expected_stock_values.items():
            with self.subTest(profile=profile):
                xml, invoice = self._build_invoice(profile)
                stock_values = {bool(item["is_stock_item"]) for item in invoice["items"]}
                self.assertEqual(stock_values, expected_values)
                self.assertTrue(all(item["item_code"] in {row["name"] for row in self.site_items} for item in invoice["items"]))
                validate_ecf_xml(
                    sign_xml(xml, *make_test_certificate()),
                    "31",
                    invoice["encf"],
                    expected_rnc_emisor=TEST_ISSUER_RNC,
                    expected_rnc_comprador=self.buyer["tax_id"],
                    expected_total=invoice["grand_total"],
                )

    def test_services_profile_contains_synthetic_withholdings_for_retention_testing(self):
        xml, invoice = self._build_invoice("services_only")
        root = etree.fromstring(xml)

        self.assertGreater(sum(float(item["itbis_withheld"]) for item in invoice["items"]), 0)
        self.assertGreater(sum(float(item["isr_withheld"]) for item in invoice["items"]), 0)
        self.assertGreater(float(root.findtext("./Encabezado/Totales/TotalITBISRetenido")), 0)
        self.assertGreater(float(root.findtext("./Encabezado/Totales/TotalISRRetencion")), 0)
        self.assertEqual(len(root.findall("./DetallesItems/Item/Retencion")), len(invoice["items"]))

    def test_requires_existing_items_and_rejects_profile_mismatch(self):
        with self.assertRaisesRegex(ValueError, "artículos existentes"):
            build_random_ecf31(self.issuer, self.buyer, invoice_profile="goods_only", items=[])

        with self.assertRaisesRegex(ValueError, "bienes y servicios"):
            build_random_ecf31(
                self.issuer,
                self.buyer,
                invoice_profile="goods_and_services",
                items=[self.site_items[0]],
            )

        with self.assertRaisesRegex(ValueError, "composición"):
            select_simulation_items(self.site_items, "unsupported")

    def test_rejects_profiles_without_matching_site_items(self):
        with self.assertRaisesRegex(ValueError, "bienes disponibles"):
            select_simulation_items(self.site_items[:1], "goods_only")

        with self.assertRaisesRegex(ValueError, "servicios disponibles"):
            select_simulation_items(self.site_items[1:], "services_only")

    def test_loads_sellable_site_items_and_company_specific_tax_templates(self):
        catalog = [
            {"name": "SERVICIO-CONSULTORIA", "item_name": "Consultoría", "is_stock_item": 0},
            {"name": "BIEN-EQUIPO", "item_name": "Equipo", "is_stock_item": 1},
        ]
        item_docs = {
            "SERVICIO-CONSULTORIA": {
                "dgii_tax_indicator": None,
                "taxes": [
                    {
                        "item_tax_template": "ITBIS 18 Empresa de prueba",
                        "valid_from": "2026-01-01",
                    },
                    {
                        "item_tax_template": "Exento otra empresa",
                        "valid_from": "2026-01-01",
                    },
                ],
            },
            "BIEN-EQUIPO": {
                "dgii_tax_indicator": None,
                "taxes": [
                    {
                        "item_tax_template": "ITBIS 18 Empresa de prueba",
                        "valid_from": "2026-01-01",
                    }
                ],
            },
        }
        templates = {
            "ITBIS 18 Empresa de prueba": {
                "name": "ITBIS 18 Empresa de prueba",
                "company": "Empresa de prueba",
                "disabled": 0,
                "taxes": [{"tax_type": "ITBIS - OPSO", "tax_rate": 18}],
            },
            "Exento otra empresa": {
                "name": "Exento otra empresa",
                "company": "Otra empresa",
                "disabled": 0,
                "taxes": [{"tax_type": "ITBIS - OPSO", "tax_rate": 0}],
            },
        }

        def get_cached_doc(doctype, name):
            return item_docs[name] if doctype == "Item" else templates[name]

        fake_frappe = SimpleNamespace(
            get_list=Mock(return_value=catalog),
            get_cached_doc=Mock(side_effect=get_cached_doc),
            utils=SimpleNamespace(getdate=lambda: "2026-12-26"),
        )
        def resolve_tax_template(context, item):
            self.assertEqual(context["company"], "Empresa de prueba")
            return "ITBIS 18 Empresa de prueba"

        with patch("erpnext.stock.get_item_details.get_item_tax_template", side_effect=resolve_tax_template):
            with patch.dict("sys.modules", {"frappe": fake_frappe}):
                selected = load_site_simulation_items("Empresa de prueba", "goods_and_services")

        fake_frappe.get_list.assert_called_once_with(
            "Item",
            filters={"disabled": 0, "is_sales_item": 1},
            fields=["name", "item_name", "description", "is_stock_item"],
            order_by="name asc",
            limit_page_length=0,
        )
        self.assertEqual({item["item_code"] for item in selected}, {"SERVICIO-CONSULTORIA", "BIEN-EQUIPO"})
        self.assertTrue(all(item["dgii_tax_indicator"] == "1" for item in selected))

    def test_simulated_invoice_uses_item_tax_template_rates(self):
        for tax_rate, tax_indicator in ((0, "3"), (16, "2")):
            with self.subTest(tax_rate=tax_rate):
                template_name = f"DGII ITBIS {tax_rate}% - Empresa de prueba"
                item = {
                    "name": f"PROD-{tax_rate}",
                    "item_name": f"Producto {tax_rate}%",
                    "description": "Bien configurado para la prueba fiscal.",
                    "is_stock_item": 1,
                }
                item_doc = {
                    "dgii_tax_indicator": None,
                    "taxes": [{"item_tax_template": template_name, "valid_from": None}],
                }
                template = {
                    "name": template_name,
                    "company": "Empresa de prueba",
                    "disabled": 0,
                    "taxes": [
                        {"tax_type": "ITBIS - OPSO", "tax_rate": tax_rate, "not_applicable": 0}
                    ],
                }

                def get_cached_doc(doctype, name):
                    return item_doc if doctype == "Item" else template

                fake_frappe = SimpleNamespace(
                    get_list=Mock(return_value=[item]),
                    get_cached_doc=Mock(side_effect=get_cached_doc),
                    utils=SimpleNamespace(getdate=lambda: "2026-12-27"),
                )
                with patch(
                    "erpnext.stock.get_item_details.get_item_tax_template",
                    return_value=template_name,
                ) as resolve_tax_template:
                    with patch.dict("sys.modules", {"frappe": fake_frappe}):
                        selected = load_site_simulation_items("Empresa de prueba", "goods_only")

                self.assertEqual(selected[0]["dgii_tax_indicator"], tax_indicator)
                self.assertEqual(
                    resolve_tax_template.call_args.args[0]["company"], "Empresa de prueba"
                )
                self.assertEqual(
                    resolve_tax_template.call_args.args[0]["base_net_rate"],
                    float(selected[0]["simulation_rate"]),
                )
                xml, invoice = build_random_ecf31(
                    self.issuer,
                    self.buyer,
                    invoice_profile="goods_only",
                    items=selected,
                )
                signed_xml = sign_xml(xml, *make_test_certificate())
                validate_ecf_xml(
                    signed_xml,
                    "31",
                    invoice["encf"],
                    expected_rnc_emisor=TEST_ISSUER_RNC,
                    expected_rnc_comprador=self.buyer["tax_id"],
                    expected_total=invoice["grand_total"],
                )
                root = etree.fromstring(signed_xml)
                self.assertEqual(
                    root.findtext("./DetallesItems/Item/IndicadorFacturacion"),
                    tax_indicator,
                )
                expected_itbis = (
                    float(root.findtext("./DetallesItems/Item/MontoItem")) * tax_rate / 100
                )
                actual_itbis = float(root.findtext("./Encabezado/Totales/TotalITBIS") or 0)
                self.assertAlmostEqual(actual_itbis, expected_itbis, places=2)
                self.assertAlmostEqual(
                    float(invoice["total_taxes_and_charges"]), expected_itbis, places=2
                )

    def test_simulation_rejects_item_without_applicable_tax_configuration(self):
        item = {
            "name": "PROD-SIN-IMPUESTO",
            "item_name": "Producto sin configuración",
            "is_stock_item": 1,
        }
        fake_frappe = SimpleNamespace(
            get_list=Mock(return_value=[item]),
            get_cached_doc=Mock(return_value={"dgii_tax_indicator": None, "taxes": []}),
            utils=SimpleNamespace(getdate=lambda: "2026-12-27"),
        )

        with patch(
            "erpnext.stock.get_item_details.get_item_tax_template",
            return_value=None,
        ):
            with patch.dict("sys.modules", {"frappe": fake_frappe}):
                with self.assertRaisesRegex(ValueError, "no tiene una plantilla de impuestos"):
                    load_site_simulation_items("Empresa de prueba", "goods_only")

    def test_rejects_wrong_test_emitter_and_invalid_buyer_rnc(self):
        wrong_issuer = dict(self.issuer, tax_id="101010101")
        wrong_buyer = dict(self.buyer, tax_id="123")

        with self.assertRaisesRegex(ValueError, "RNC emisor de prueba"):
            build_random_ecf31(
                wrong_issuer,
                self.buyer,
                invoice_profile="goods_and_services",
                items=select_simulation_items(self.site_items, "goods_and_services"),
            )
        with self.assertRaisesRegex(ValueError, "empresa receptora"):
            build_random_ecf31(
                self.issuer,
                wrong_buyer,
                invoice_profile="goods_and_services",
                items=select_simulation_items(self.site_items, "goods_and_services"),
            )

    def test_allows_same_test_rnc_for_simulated_supplier_and_receiver(self):
        same_rnc_buyer = {
            "tax_id": TEST_ISSUER_RNC,
            "company_name": "Receptor de Prueba",
        }
        xml, invoice = self._build_invoice(buyer=same_rnc_buyer)
        p12, password = make_test_certificate()
        signed_xml = sign_xml(xml, p12, password)

        metadata = validate_ecf_xml(
            signed_xml,
            "31",
            invoice["encf"],
            expected_rnc_emisor=TEST_ISSUER_RNC,
            expected_rnc_comprador=TEST_ISSUER_RNC,
            expected_total=invoice["grand_total"],
        )
        root = etree.fromstring(signed_xml)

        self.assertEqual(metadata["encf"], invoice["encf"])
        self.assertEqual(root.findtext("./Encabezado/Emisor/RNCEmisor"), TEST_ISSUER_RNC)
        self.assertEqual(root.findtext("./Encabezado/Comprador/RNCComprador"), TEST_ISSUER_RNC)

    def test_only_accepted_dgii_status_allows_the_simulator_to_continue(self):
        client = FakeDGIIClient([{"estado": "En proceso"}, {"estado": "Aceptado"}])
        sleeps = []

        status, response = poll_dgii_acceptance(client, "track-1", sleeps.append)

        self.assertEqual(status, "Aceptado")
        self.assertEqual(response["estado"], "Aceptado")
        self.assertEqual(client.queries, ["track-1", "track-1"])
        self.assertEqual(sleeps, [3])

    def test_rejected_invoice_is_terminal_and_is_not_repolled(self):
        client = FakeDGIIClient([{"estado": "Rechazado"}])

        status, response = poll_dgii_acceptance(client, "track-2", lambda _: self.fail("No debe esperar"))

        self.assertEqual(status, "Rechazado")
        self.assertEqual(response["estado"], "Rechazado")
        self.assertEqual(client.queries, ["track-2"])

    def test_received_document_lookup_uses_deterministic_source_key_and_retries(self):
        db = FakeReceivedDocumentDB(
            [
                None,
                {
                    "document_kind": "e-CF recibido",
                    "encf": "E310000013591",
                    "rnc_emisor": TEST_ISSUER_RNC,
                    "rnc_comprador": TEST_ISSUER_RNC,
                },
            ]
        )
        sleeps = []

        document_name = find_received_ecf_document(
            db,
            TEST_ISSUER_RNC,
            "E310000013591",
            TEST_ISSUER_RNC,
            sleeps.append,
        )

        self.assertEqual(document_name, "ECF-00112226261-E310000013591")
        self.assertEqual(db.lookups[0][1], "ECF-00112226261-E310000013591")
        self.assertEqual(sleeps, [0.2])

    def test_received_document_lookup_rejects_mismatched_buyer_rnc(self):
        db = FakeReceivedDocumentDB(
            [
                {
                    "document_kind": "e-CF recibido",
                    "encf": "E310000013591",
                    "rnc_emisor": TEST_ISSUER_RNC,
                    "rnc_comprador": "101010101",
                }
            ]
        )

        with self.assertRaisesRegex(ValueError, "no corresponde al e-CF recibido esperado"):
            find_received_ecf_document(
                db,
                TEST_ISSUER_RNC,
                "E310000013591",
                TEST_ISSUER_RNC,
                lambda _: None,
            )


if __name__ == "__main__":
    unittest.main()