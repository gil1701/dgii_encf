import ast
import json
from pathlib import Path
import unittest


class FrappeModuleLayoutTests(unittest.TestCase):
    def test_installation_hooks_include_all_custom_fields_and_form_assets(self):
        app_package = Path(__file__).resolve().parents[1] / "dgii_encf"
        hooks_path = app_package / "hooks.py"
        hooks_tree = ast.parse(hooks_path.read_text(encoding="utf-8"))
        hook_values = {
            target.id: ast.literal_eval(node.value)
            for node in hooks_tree.body
            if isinstance(node, ast.Assign)
            for target in node.targets
            if isinstance(target, ast.Name) and target.id in {
                "required_apps",
                "fixtures",
                "doctype_js",
                "doctype_list_js",
                "add_to_apps_screen",
                "jinja",
            }
        }

        self.assertIn("erpnext", hook_values["required_apps"])
        app_entry = next(item for item in hook_values["add_to_apps_screen"] if item["name"] == "dgii_encf")
        self.assertEqual(app_entry["title"], "DGII")
        self.assertEqual(app_entry["route"], "/desk/dgii_encf/ecf-settings/view/list")
        self.assertTrue((app_package / "public/images/dgii-encf.svg").is_file())

        workspace_path = app_package / "dgii_encf" / "workspace" / "dgii" / "dgii.json"
        workspace = json.loads(workspace_path.read_text(encoding="utf-8"))
        self.assertEqual(workspace["doctype"], "Workspace")
        self.assertEqual(workspace["name"], "DGII")
        self.assertEqual(workspace["module"], "dgii_encf")
        self.assertEqual(workspace["public"], 1)
        self.assertEqual(workspace["standard"], 1)
        workspace_blocks = json.loads(workspace["content"])
        self.assertEqual(
            {block["data"]["card_name"] for block in workspace_blocks if block["type"] == "card"},
            {"Emisión", "Recepción", "Configuración"},
        )
        workspace_links = {
            link["link_to"]
            for link in workspace["links"]
            if link["type"] == "Link" and link.get("link_type") == "DocType"
        }
        self.assertEqual(
            workspace_links,
            {"ECF Document", "ECF Received Document", "ECF Sequence", "ECF Settings", "ECF Minor Expense"},
        )
        installed_doctypes = {
            json.loads(doctype.read_text(encoding="utf-8"))["name"]
            for doctype in (app_package / "dgii_encf" / "doctype").glob("*/*.json")
        }
        self.assertLessEqual(workspace_links, installed_doctypes)

        ecf_document = json.loads(
            (app_package / "dgii_encf" / "doctype" / "ecf_document" / "ecf_document.json").read_text(
                encoding="utf-8"
            )
        )
        environment_field = next(field for field in ecf_document["fields"] if field["fieldname"] == "dgii_environment")
        self.assertEqual(environment_field["read_only"], 1)
        self.assertIn("dgii_environment", ecf_document["field_order"])

        custom_fields = json.loads(
            (app_package / "fixtures" / "custom_field.json").read_text(encoding="utf-8")
        )
        fixture = next(item for item in hook_values["fixtures"] if item["dt"] == "Custom Field")
        exported_names = fixture["filters"][0][2]
        self.assertEqual({field["name"] for field in custom_fields}, set(exported_names))

        for doctype, script in hook_values["doctype_js"].items():
            with self.subTest(doctype=doctype):
                self.assertTrue((app_package / script).is_file())
        for doctype, script in hook_values["doctype_list_js"].items():
            with self.subTest(doctype_list=doctype):
                self.assertTrue((app_package / script).is_file())

        self.assertIn(
            "dgii_encf.dgii_encf.doctype.ecf_document.printing.ecf_print_html",
            hook_values["jinja"]["methods"],
        )
        print_format_path = app_package / "dgii_encf" / "fixtures" / "print_format.json"
        print_formats = json.loads(print_format_path.read_text(encoding="utf-8"))
        ri_format = next(item for item in print_formats if item["name"] == "DGII e-CF RI")
        self.assertEqual(ri_format["doc_type"], "ECF Document")
        self.assertEqual(ri_format["print_format_type"], "Jinja")
        self.assertIn("ecf_print_html(doc.name)", ri_format["html"])

        print_script = (app_package / "public" / "js" / "ecf_document.js").read_text(encoding="utf-8")
        self.assertIn('__("Representación impresa")', print_script)
        self.assertIn('format: "DGII e-CF RI"', print_script)
        self.assertIn('"Aceptado condicional"', print_script)

        manifest = (app_package.parent / "MANIFEST.in").read_text(encoding="utf-8")
        setup = (app_package.parent / "setup.py").read_text(encoding="utf-8")
        for extension in ("json", "js", "xml", "xsd", "svg"):
            with self.subTest(extension=extension):
                self.assertIn(f"*.{extension}", manifest)
        self.assertIn("include_package_data=True", setup)
        self.assertIn('"qrcode>=7.4,<9"', setup)

    def test_declared_module_matches_doctype_package(self):
        app_package = Path(__file__).resolve().parents[1] / "dgii_encf"
        module_name = (app_package / "modules.txt").read_text(encoding="utf-8").strip()
        module_package_name = module_name.lower().replace(" ", "_")
        module_package = app_package / module_package_name
        doctype_path = module_package / "doctype" / "ecf_document" / "ecf_document.json"

        self.assertTrue((module_package / "__init__.py").is_file())
        self.assertTrue(doctype_path.is_file())
        self.assertEqual(json.loads(doctype_path.read_text(encoding="utf-8"))["module"], module_name)

    def test_every_doctype_has_a_python_controller_module(self):
        app_package = Path(__file__).resolve().parents[1] / "dgii_encf"
        module_name = (app_package / "modules.txt").read_text(encoding="utf-8").strip()
        doctype_root = app_package / module_name.lower().replace(" ", "_") / "doctype"

        for doctype_directory in doctype_root.iterdir():
            if not doctype_directory.is_dir():
                continue
            for definition in doctype_directory.glob("*.json"):
                with self.subTest(doctype=definition.stem):
                    self.assertTrue(definition.with_suffix(".py").is_file())
                    self.assertEqual(json.loads(definition.read_text(encoding="utf-8"))["module"], module_name)

    def test_invoice_navigation_and_ecf_list_scripts_are_registered(self):
        app_package = Path(__file__).resolve().parents[1] / "dgii_encf"
        hooks = (app_package / "hooks.py").read_text(encoding="utf-8")
        scripts = (
            "public/js/sales_invoice.js",
            "public/js/purchase_invoice.js",
            "public/js/ecf_received_document.js",
            "public/js/ecf_document_list.js",
        )

        for script in scripts:
            with self.subTest(script=script):
                self.assertIn(script, hooks)
                self.assertTrue((app_package / script).is_file())

    def test_sales_invoice_can_create_an_editable_debit_note_from_create_menu(self):
        app_package = Path(__file__).resolve().parents[1] / "dgii_encf"
        sales_script = (app_package / "public/js/sales_invoice.js").read_text(encoding="utf-8")
        debit_note_api = (
            app_package / "dgii_encf/doctype/ecf_document/debit_note.py"
        ).read_text(encoding="utf-8")
        debit_note_utils = (
            app_package / "dgii_encf/doctype/ecf_document/debit_note_utils.py"
        ).read_text(encoding="utf-8")
        generation = (
            app_package / "dgii_encf/doctype/ecf_sequence/generation.py"
        ).read_text(encoding="utf-8")

        self.assertIn('__("Create")', sales_script)
        self.assertIn("frappe.model.open_mapped_doc", sales_script)
        self.assertIn("make_debit_note_from_sales_invoice", sales_script)
        self.assertIn("frappe.copy_doc(source, ignore_no_copy=True)", debit_note_api)
        self.assertIn('"dgii_ecf_type": "33"', debit_note_utils)
        self.assertIn('"return_against": None', debit_note_utils)
        self.assertIn('"sales_invoice": source.return_against', generation)

    def test_received_ecf_can_be_linked_to_a_supplier_purchase_invoice(self):
        app_package = Path(__file__).resolve().parents[1] / "dgii_encf"
        module_package = app_package / "dgii_encf"
        received_doctype = module_package / "doctype" / "ecf_received_document" / "ecf_received_document.json"
        received_fields = {
            field["fieldname"]: field
            for field in json.loads(received_doctype.read_text(encoding="utf-8"))["fields"]
        }
        self.assertEqual(received_fields["supplier"]["options"], "Supplier")
        self.assertEqual(received_fields["purchase_invoice"]["options"], "Purchase Invoice")
        self.assertIn("supplier_name", received_fields)
        self.assertIn("supplier_created_from_ecf", received_fields)

        custom_fields = json.loads((app_package / "fixtures" / "custom_field.json").read_text(encoding="utf-8"))
        self.assertIn("Purchase Invoice-dgii_received_document", {field["name"] for field in custom_fields})
        self.assertIn(
            "Purchase Invoice-dgii_supplier_created_from_ecf",
            {field["name"] for field in custom_fields},
        )
        hooks = (app_package / "hooks.py").read_text(encoding="utf-8")
        self.assertIn("link_received_purchase_invoice", hooks)

        received_script = (app_package / "public" / "js" / "ecf_received_document.js").read_text(encoding="utf-8")
        self.assertIn("prepare_purchase_invoice_from_received_ecf", received_script)
        purchase_script = (app_package / "public" / "js" / "purchase_invoice.js").read_text(encoding="utf-8")
        self.assertIn("dgii_supplier_created_from_ecf", purchase_script)

    def test_received_ecf_exposes_commercial_approval_workflow(self):
        app_package = Path(__file__).resolve().parents[1] / "dgii_encf"
        doctype_path = app_package / "dgii_encf" / "doctype" / "ecf_received_document" / "ecf_received_document.json"
        doctype = json.loads(doctype_path.read_text(encoding="utf-8"))
        fields = {field["fieldname"]: field for field in doctype["fields"]}

        for fieldname in (
            "dgii_ecf_status",
            "commercial_approval_file",
            "dgii_approval_submission_status",
            "supplier_approval_delivery_status",
            "supplier_approval_ack_file",
        ):
            with self.subTest(fieldname=fieldname):
                self.assertIn(fieldname, fields)
                self.assertIn(fieldname, doctype["field_order"])

        self.assertIn("Aceptado condicional", fields["dgii_ecf_status"]["options"])
        self.assertIn("No encontrado", fields["dgii_ecf_status"]["options"])
        self.assertEqual(fields["dgii_ecf_status"]["read_only"], 1)
        self.assertIn("dgii_ecf_status_response", fields)
        self.assertIn("dgii_ecf_status_checked_at", fields)
        self.assertIn("dgii_test_track_id", fields)
        self.assertEqual(fields["dgii_test_track_id"]["read_only"], 1)
        self.assertIn("Envío incierto", fields["dgii_approval_submission_status"]["options"])
        self.assertEqual(fields["commercial_approval_file"]["read_only"], 1)

        received_script = (app_package / "public" / "js" / "ecf_received_document.js").read_text(encoding="utf-8")
        self.assertIn("record_commercial_approval", received_script)
        self.assertIn("frm.is_dirty() ? frm.save() : Promise.resolve()", received_script)
        self.assertNotIn("frm.save().then(() => frappe.call", received_script)
        self.assertIn('title: __("No se pudo generar el ACECF")', received_script)
        self.assertIn("send_commercial_approval_to_dgii", received_script)
        self.assertIn("send_commercial_approval_to_supplier", received_script)
        self.assertIn("query_received_ecf_status", received_script)

        supplier_fields = json.loads((app_package / "fixtures" / "custom_field.json").read_text(encoding="utf-8"))
        self.assertIn("Supplier-dgii_commercial_approval_url", {field["name"] for field in supplier_fields})
        self.assertIn("Supplier-dgii_commercial_approval_token", {field["name"] for field in supplier_fields})

    def test_testecf_random_invoice_simulator_is_wired_and_uses_local_receiver(self):
        app_package = Path(__file__).resolve().parents[1] / "dgii_encf"
        settings_script = (app_package / "public/js/ecf_settings.js").read_text(encoding="utf-8")
        settings_controller = (
            app_package / "dgii_encf/doctype/ecf_settings/ecf_settings.py"
        ).read_text(encoding="utf-8")
        simulator = (app_package / "dgii_encf/test_ecf_simulator.py").read_text(encoding="utf-8")
        compose = (Path(__file__).resolve().parents[1] / "compose.isolated.yaml").read_text(encoding="utf-8")

        self.assertIn("Simular e-CF 31 de proveedor", settings_script)
        self.assertIn("simulate_test_ecf31", settings_controller)
        self.assertIn('if issuer_settings.environment != "TesteCF"', simulator)
        self.assertIn('if dgii_status not in {"Aceptado", "Aceptado condicional"}', simulator)
        self.assertIn("deliver_signed_ecf_to_local_receiver", simulator)
        self.assertIn("DGII_TEST_RECEIVER_URL: http://frontend:8080", compose)
        self.assertIn("DGII_TEST_RECEIVER_SITE: dgii.local", compose)

    def test_isolated_compose_does_not_shadow_image_built_assets(self):
        compose = (Path(__file__).resolve().parents[1] / "compose.isolated.yaml").read_text(encoding="utf-8")

        self.assertNotIn("assets:/home/frappe/frappe-bench/assets", compose)
        self.assertNotIn("  assets:\n    name: dgii_encf_isolated_assets", compose)

    def test_inbound_services_use_frappe_renderer_and_auth_hook(self):
        app_package = Path(__file__).resolve().parents[1] / "dgii_encf"
        hooks = (app_package / "hooks.py").read_text(encoding="utf-8")
        self.assertIn("InboundServiceRenderer", hooks)
        self.assertIn("validate_inbound_auth_for_frappe", hooks)
        self.assertIn("ensure_inbound_service_user", hooks)
        inbound_api = app_package / "dgii_encf" / "inbound_api.py"
        self.assertTrue(inbound_api.is_file())
        self.assertIn("self.build_response(response.get_data())", inbound_api.read_text(encoding="utf-8"))
        self.assertTrue((app_package / "dgii_encf" / "inbound_services.py").is_file())

    def test_ecf_list_filter_covers_all_doctype_types(self):
        app_package = Path(__file__).resolve().parents[1] / "dgii_encf"
        doctype_path = (
            app_package
            / "dgii_encf"
            / "doctype"
            / "ecf_document"
            / "ecf_document.json"
        )
        doctype = json.loads(doctype_path.read_text(encoding="utf-8"))
        field = next(field for field in doctype["fields"] if field["fieldname"] == "ecf_type")
        supported_types = set(field["options"].splitlines())
        list_script = (app_package / "public/js/ecf_document_list.js").read_text(encoding="utf-8")

        for ecf_type in supported_types:
            with self.subTest(ecf_type=ecf_type):
                self.assertIn(f'"{ecf_type}"', list_script)

    def test_low_value_consumer_invoice_uses_rfce_and_can_query_without_track_id(self):
        app_package = Path(__file__).resolve().parents[1] / "dgii_encf"
        controller = (
            app_package / "dgii_encf/doctype/ecf_document/ecf_document.py"
        ).read_text(encoding="utf-8")
        generation = (
            app_package / "dgii_encf/doctype/ecf_document/xml_generation.py"
        ).read_text(encoding="utf-8")
        form_script = (app_package / "public/js/ecf_document.js").read_text(encoding="utf-8")
        doctype = json.loads(
            (app_package / "dgii_encf/doctype/ecf_document/ecf_document.json").read_text(encoding="utf-8")
        )
        fields = {field["fieldname"]: field for field in doctype["fields"]}

        self.assertIn("is_rfce_required", generation)
        self.assertIn("_build_signed_rfce_content", controller)
        self.assertIn("client.query_ecf_status(", controller)
        self.assertIn('document.db_set("dgii_status", "Envío incierto"', controller)
        self.assertIn("is_rfce_without_track", form_script)
        self.assertIn("No encontrado", fields["dgii_status"]["options"])


if __name__ == "__main__":
    unittest.main()