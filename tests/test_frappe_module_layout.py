import ast
import csv
import json
from pathlib import Path
import unittest


class FrappeModuleLayoutTests(unittest.TestCase):
    def test_spanish_translations_cover_app_navigation_labels(self):
        app_package = Path(__file__).resolve().parents[1] / "dgii_encf"
        translations_path = app_package / "translations" / "es.csv"
        self.assertFalse((app_package / "dgii_encf" / "translations" / "es.csv").exists())
        with translations_path.open(encoding="utf-8", newline="") as translations_file:
            translations = {row[0]: row[1] for row in csv.reader(translations_file) if len(row) >= 2}

        self.assertEqual(
            {
                source: translations.get(source)
                for source in (
                    "dgii_encf",
                    "DGII",
                    "DGII e-CF",
                    "Emission",
                    "Reception",
                    "Configuration",
                    "ECF Document",
                    "ECF Sequence",
                    "ECF Settings",
                    "ECF Minor Expense",
                    "ECF Received Document",
                )
            },
            {
                "dgii_encf": "Facturación Electrónica",
                "DGII": "Facturación Electrónica",
                "DGII e-CF": "Facturación Electrónica",
                "Emission": "Emisión",
                "Reception": "Recepción",
                "Configuration": "Configuración",
                "ECF Document": "Comprobantes e-CF emitidos",
                "ECF Sequence": "Secuencias e-CF",
                "ECF Settings": "Configuración e-CF",
                "ECF Minor Expense": "Gastos menores",
                "ECF Received Document": "Comprobantes e-CF recibidos",
            },
        )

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
                "app_title",
                "fixtures",
                "doctype_js",
                "doctype_list_js",
                "add_to_apps_screen",
                "jinja",
                "after_install",
                "after_migrate",
            }
        }

        self.assertIn("erpnext", hook_values["required_apps"])
        app_entry = next(item for item in hook_values["add_to_apps_screen"] if item["name"] == "dgii_encf")
        self.assertEqual(hook_values["app_title"], "Facturación Electrónica")
        self.assertEqual(app_entry["title"], "Facturación Electrónica")
        self.assertEqual(app_entry["route"], "/desk/dgii_encf/ecf-settings/view/list")
        self.assertTrue((app_package / "public/images/dgii-encf.svg").is_file())
        self.assertEqual(hook_values["doctype_list_js"]["ECF Settings"], "public/js/ecf_settings_list.js")
        settings_list_script = (app_package / "public/js/ecf_settings_list.js").read_text(encoding="utf-8")
        self.assertIn('listview.page.set_title("Configuración e-CF")', settings_list_script)

        workspace_path = app_package / "dgii_encf" / "workspace" / "dgii" / "dgii.json"
        workspace = json.loads(workspace_path.read_text(encoding="utf-8"))
        self.assertEqual(workspace["doctype"], "Workspace")
        self.assertEqual(workspace["name"], "DGII")
        self.assertEqual(workspace["label"], "Facturación Electrónica")
        self.assertEqual(workspace["title"], "Facturación Electrónica")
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
        workspace_link_labels = {
            link["link_to"]: link["label"]
            for link in workspace["links"]
            if link["type"] == "Link" and link.get("link_type") == "DocType"
        }
        self.assertEqual(
            workspace_link_labels,
            {
                "ECF Document": "Comprobantes e-CF emitidos",
                "ECF Minor Expense": "Gastos menores",
                "ECF Sequence": "Secuencias e-CF",
                "ECF Received Document": "Comprobantes e-CF recibidos",
                "ECF Settings": "Configuración e-CF",
            },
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
        setup_hook = "dgii_encf.dgii_encf.inbound_api.ensure_app_configuration"
        self.assertEqual(hook_values["after_install"], setup_hook)
        self.assertEqual(hook_values["after_migrate"], setup_hook)
        inbound_api = (app_package / "dgii_encf" / "inbound_api.py").read_text(encoding="utf-8")
        self.assertIn("def ensure_app_configuration():", inbound_api)
        self.assertIn("ensure_ecf_print_formats()", inbound_api)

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

    def test_ecf_type_labels_are_shown_without_changing_the_stored_codes(self):
        app_package = Path(__file__).resolve().parents[1] / "dgii_encf"
        hooks_tree = ast.parse((app_package / "hooks.py").read_text(encoding="utf-8"))
        app_include_js = next(
            ast.literal_eval(node.value)
            for node in hooks_tree.body
            if isinstance(node, ast.Assign)
            and any(isinstance(target, ast.Name) and target.id == "app_include_js" for target in node.targets)
        )
        labels_script_path = app_package / "public/js/ecf_type_labels.js"
        self.assertEqual(app_include_js, "/assets/dgii_encf/js/ecf_type_labels.js")
        self.assertTrue(labels_script_path.is_file())

        expected_labels = {
            "31": "Factura de Crédito Fiscal Electrónica",
            "32": "Factura de Consumo Electrónica",
            "33": "Nota de Débito Electrónica",
            "34": "Nota de Crédito Electrónica",
            "41": "Comprobante Electrónico de Compras",
            "43": "Comprobante Electrónico para Gastos Menores",
            "44": "Comprobante Electrónico para Regímenes Especiales",
            "45": "Comprobante Electrónico Gubernamental",
            "46": "Comprobante Electrónico para Exportaciones",
            "47": "Comprobante Electrónico para Pagos al Exterior",
        }
        labels_script = labels_script_path.read_text(encoding="utf-8")
        for code, label in expected_labels.items():
            with self.subTest(code=code):
                self.assertIn(f'"{code}": "{label}"', labels_script)

        module_package = app_package / "dgii_encf"
        ecf_document = json.loads(
            (module_package / "doctype/ecf_document/ecf_document.json").read_text(encoding="utf-8")
        )
        ecf_sequence = json.loads(
            (module_package / "doctype/ecf_sequence/ecf_sequence.json").read_text(encoding="utf-8")
        )
        for doctype in (ecf_document, ecf_sequence):
            field = next(field for field in doctype["fields"] if field["fieldname"] == "ecf_type")
            self.assertEqual(field["options"].splitlines(), list(expected_labels))

        self.assertIn("this.textContent = `${code} - ${label}`", labels_script)
        self.assertNotIn("option.value =", labels_script)
        sales_script = (app_package / "public/js/sales_invoice.js").read_text(encoding="utf-8")
        self.assertIn("set_ecf_type_labels", sales_script)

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
        self.assertEqual(received_fields["total_itbis"]["fieldtype"], "Currency")
        self.assertTrue(received_fields["total_itbis"]["read_only"])
        self.assertIn("supplier_name", received_fields)
        self.assertIn("supplier_created_from_ecf", received_fields)

        custom_fields = json.loads((app_package / "fixtures" / "custom_field.json").read_text(encoding="utf-8"))
        custom_fields_by_name = {field["name"]: field for field in custom_fields}
        self.assertIn("Purchase Invoice-dgii_received_document", custom_fields_by_name)
        for fieldname in ("dgii_received_ecf_total", "dgii_received_ecf_itbis"):
            with self.subTest(fieldname=fieldname):
                field = custom_fields_by_name[f"Purchase Invoice-{fieldname}"]
                self.assertEqual(field["fieldtype"], "Currency")
                self.assertEqual(field["options"], "currency")
                self.assertEqual(field["read_only"], 1)
        self.assertEqual(custom_fields_by_name["Purchase Invoice-dgii_received_ecf_total"]["insert_after"], "dgii_received_document")
        self.assertEqual(custom_fields_by_name["Purchase Invoice-dgii_received_ecf_itbis"]["insert_after"], "dgii_received_ecf_total")
        self.assertIn(
            "Purchase Invoice-dgii_supplier_created_from_ecf",
            custom_fields_by_name,
        )
        hooks = (app_package / "hooks.py").read_text(encoding="utf-8")
        self.assertIn("link_received_purchase_invoice", hooks)

        received_script = (app_package / "public" / "js" / "ecf_received_document.js").read_text(encoding="utf-8")
        self.assertIn("prepare_purchase_invoice_from_received_ecf", received_script)
        purchase_script = (app_package / "public" / "js" / "purchase_invoice.js").read_text(encoding="utf-8")
        self.assertIn("dgii_supplier_created_from_ecf", purchase_script)

        purchase_controller = (
            module_package / "doctype" / "ecf_document" / "purchase_invoice.py"
        ).read_text(encoding="utf-8")
        self.assertIn("validate_received_ecf_totals", purchase_controller)
        self.assertIn('"dgii_received_ecf_total": received.total', purchase_controller)
        self.assertIn('"dgii_received_ecf_itbis": _received_ecf_itbis(received)', purchase_controller)

    def test_cancelling_purchase_invoice_releases_received_ecf_link(self):
        app_package = Path(__file__).resolve().parents[1] / "dgii_encf"
        hooks_tree = ast.parse((app_package / "hooks.py").read_text(encoding="utf-8"))
        doc_events = next(
            ast.literal_eval(node.value)
            for node in hooks_tree.body
            if isinstance(node, ast.Assign)
            and any(isinstance(target, ast.Name) and target.id == "doc_events" for target in node.targets)
        )
        purchase_invoice_hooks = doc_events["Purchase Invoice"]
        self.assertEqual(
            purchase_invoice_hooks["on_cancel"],
            "dgii_encf.dgii_encf.doctype.ecf_document.purchase_invoice.unlink_received_purchase_invoice",
        )

        purchase_controller = (
            app_package / "dgii_encf" / "doctype" / "ecf_document" / "purchase_invoice.py"
        ).read_text(encoding="utf-8")
        self.assertIn("def unlink_received_purchase_invoice(invoice, method=None):", purchase_controller)
        self.assertIn("def link_received_purchase_invoice(invoice, method=None):", purchase_controller)
        self.assertIn("invoice.docstatus", purchase_controller)
        self.assertIn(
            "received_ecf_link_belongs_to_invoice(verified_amended_from,received.get(\"purchase_invoice\"))",
            "".join(purchase_controller.split()),
        )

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

    def test_commercial_approval_retry_uses_the_same_signed_file_and_explicit_uncertainty_confirmation(self):
        app_package = Path(__file__).resolve().parents[1] / "dgii_encf"
        module_package = app_package / "dgii_encf"
        controller = (
            module_package / "doctype" / "ecf_received_document" / "ecf_received_document.py"
        ).read_text(encoding="utf-8")
        retry_policy = (
            module_package / "doctype" / "ecf_received_document" / "approval_retry.py"
        ).read_text(encoding="utf-8")
        received_script = (app_package / "public" / "js" / "ecf_received_document.js").read_text(
            encoding="utf-8"
        )

        self.assertIn("def send_commercial_approval_to_dgii(name, confirm_uncertain=False):", controller)
        self.assertIn("def send_commercial_approval_to_supplier(name, confirm_uncertain=False):", controller)
        self.assertIn("validate_commercial_approval_retry(fieldname, current, confirm_uncertain)", controller)
        self.assertIn("_private_file_content(document.commercial_approval_file)", controller)
        self.assertIn('"Envío rechazado por DGII"', retry_policy)
        self.assertIn('"Envío incierto"', retry_policy)
        self.assertIn('"Envío rechazado por DGII"', received_script)
        self.assertIn('"Envío incierto"', received_script)
        self.assertIn("confirm_uncertain: confirmUncertain ? 1 : 0", received_script)
        self.assertIn("podría duplicarse", received_script)

    def test_received_ecf_can_be_deleted_only_before_commercial_approval(self):
        app_package = Path(__file__).resolve().parents[1] / "dgii_encf"
        doctype_path = app_package / "dgii_encf" / "doctype" / "ecf_received_document" / "ecf_received_document.json"
        doctype = json.loads(doctype_path.read_text(encoding="utf-8"))
        permissions = {permission["role"]: permission for permission in doctype["permissions"]}
        self.assertEqual(permissions["Accounts Manager"]["delete"], 1)
        self.assertEqual(permissions["System Manager"]["delete"], 1)
        self.assertEqual(permissions["Accounts User"]["delete"], 0)

        controller = (
            app_package / "dgii_encf" / "doctype" / "ecf_received_document" / "ecf_received_document.py"
        ).read_text(encoding="utf-8")
        self.assertIn("def on_trash(self):", controller)
        self.assertIn("def delete_unapproved_received_ecf(name):", controller)
        self.assertIn("document.check_permission(\"delete\")", controller)
        self.assertIn("_unlink_draft_purchase_invoices(document)", controller)
        self.assertIn("int(invoice.docstatus or 0) != 0", controller)

        received_script = (app_package / "public" / "js" / "ecf_received_document.js").read_text(encoding="utf-8")
        self.assertIn("Eliminar e-CF sin aprobación comercial", received_script)
        self.assertIn("delete_unapproved_received_ecf", received_script)
        self.assertIn("no cancela ni invalida el e-CF ante la DGII", received_script)

    def test_received_ecf_printing_uses_the_dgii_verified_environment(self):
        app_package = Path(__file__).resolve().parents[1] / "dgii_encf"
        module_package = app_package / "dgii_encf"
        doctype_path = module_package / "doctype" / "ecf_received_document" / "ecf_received_document.json"
        doctype = json.loads(doctype_path.read_text(encoding="utf-8"))
        fields = {field["fieldname"]: field for field in doctype["fields"]}
        self.assertIn("dgii_ecf_status_environment", fields)
        self.assertIn("dgii_ecf_status_environment", doctype["field_order"])

        hooks = ast.parse((app_package / "hooks.py").read_text(encoding="utf-8"))
        hook_values = {
            target.id: ast.literal_eval(node.value)
            for node in hooks.body
            if isinstance(node, ast.Assign)
            for target in node.targets
            if isinstance(target, ast.Name) and target.id in {"fixtures", "jinja"}
        }
        self.assertIn(
            "dgii_encf.dgii_encf.doctype.ecf_document.printing.ecf_received_print_html",
            hook_values["jinja"]["methods"],
        )
        print_formats = json.loads(
            (app_package / "dgii_encf" / "fixtures" / "print_format.json").read_text(encoding="utf-8")
        )
        received_format = next(item for item in print_formats if item["name"] == "DGII e-CF recibido RI")
        self.assertEqual(received_format["doc_type"], "ECF Received Document")
        self.assertIn("ecf_received_print_html(doc.name)", received_format["html"])

        received_script = (app_package / "public" / "js" / "ecf_received_document.js").read_text(encoding="utf-8")
        self.assertIn('format: "DGII e-CF recibido RI"', received_script)
        self.assertIn("/printview?", received_script)

        received_controller = (
            module_package / "doctype" / "ecf_received_document" / "ecf_received_document.py"
        ).read_text(encoding="utf-8")
        self.assertIn('settings.environment', received_controller)
        self.assertIn('"dgii_ecf_status_environment": environment', received_controller)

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
        self.assertIn("ensure_app_configuration", hooks)
        inbound_api = app_package / "dgii_encf" / "inbound_api.py"
        self.assertTrue(inbound_api.is_file())
        inbound_api_source = inbound_api.read_text(encoding="utf-8")
        self.assertIn("self.build_response(response.get_data())", inbound_api_source)
        self.assertIn("ensure_inbound_service_user()", inbound_api_source)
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