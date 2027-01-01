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
                    "ECF Technical Contingency",
                    "ECF Deferred Submission",
                    "DGII Electronic Issuer",
                    "ECF Minor Expense Item",
                    "dgii_fiscal_reports",
                    "DGII Fiscal Reports",
                    "DGII Fiscal Report",
                    "DGII Fiscal Report Line",
                    "DGII Fiscal Report 606",
                    "DGII Fiscal Report 606 Line",
                    "DGII Fiscal Report 607",
                    "DGII Fiscal Report 607 Line",
                    "DGII Fiscal Report IR17",
                    "DGII Fiscal Report IR17 Invoice",
                    "DGII Fiscal Report IR17 Payment",
                    "DGII IR1 Account Mapping",
                    "DGII IR1 Account Mapping Line",
                    "DGII IR1 Workpaper",
                    "DGII IR1 Workpaper Line",
                    "DGII IR1 Workpaper Account",
                    "DGII IR1 Unmapped Account",
                    "DGII IR2 Account Mapping",
                    "DGII IR2 Account Mapping Line",
                    "DGII IR2 Catalog Line",
                    "DGII IR2 Workpaper",
                    "DGII IR2 Workpaper Line",
                    "DGII IR2 Workpaper Account",
                    "DGII IR2 Unmapped Account",
                    "DGII e-CF RI",
                    "DGII e-CF RI - Sales Invoice",
                    "DGII e-CF RI - Purchase Invoice",
                    "DGII e-CF RI - Sales Credit Note",
                    "DGII e-CF RI - Sales Debit Note",
                    "DGII e-CF RI - Purchase Credit Note",
                    "DGII e-CF RI - Purchase Debit Note",
                    "DGII e-CF recibido RI",
                    "DGII e-CF envío diferido temporal",
                    "DGII IR-17 Papel de Trabajo",
                    "TrackId",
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
                "ECF Technical Contingency": "Contingencias técnicas e-CF",
                "ECF Deferred Submission": "Documentos temporales de envío diferido",
                "DGII Electronic Issuer": "Emisor electrónico DGII",
                "ECF Minor Expense Item": "Detalle de gasto menor",
                "dgii_fiscal_reports": "Reportes Fiscales",
                "DGII Fiscal Reports": "Reportes Fiscales",
                "DGII Fiscal Report": "Reporte Fiscal DGII",
                "DGII Fiscal Report Line": "Detalle de reporte fiscal",
                "DGII Fiscal Report 606": "Reporte fiscal 606",
                "DGII Fiscal Report 606 Line": "Detalle del reporte fiscal 606",
                "DGII Fiscal Report 607": "Reporte fiscal 607",
                "DGII Fiscal Report 607 Line": "Detalle del reporte fiscal 607",
                "DGII Fiscal Report IR17": "Papel de trabajo IR-17",
                "DGII Fiscal Report IR17 Invoice": "Factura con retención IR-17",
                "DGII Fiscal Report IR17 Payment": "Pago aplicado IR-17",
                "DGII IR1 Account Mapping": "Mapeo de cuentas IR-1",
                "DGII IR1 Account Mapping Line": "Cuenta y partida IR-1",
                "DGII IR1 Workpaper": "Papel de trabajo anual IR-1",
                "DGII IR1 Workpaper Line": "Casilla del papel de trabajo IR-1",
                "DGII IR1 Workpaper Account": "Cuenta incluida en papel IR-1",
                "DGII IR1 Unmapped Account": "Cuenta sin mapear IR-1",
                "DGII IR2 Account Mapping": "Mapeo de cuentas IR-2",
                "DGII IR2 Account Mapping Line": "Cuenta y partida IR-2",
                "DGII IR2 Catalog Line": "Catálogo de partidas IR-2",
                "DGII IR2 Workpaper": "Papel de trabajo anual IR-2",
                "DGII IR2 Workpaper Line": "Total de partida IR-2",
                "DGII IR2 Workpaper Account": "Cuenta incluida en papel IR-2",
                "DGII IR2 Unmapped Account": "Cuenta sin mapear IR-2",
                "DGII e-CF RI": "Representación impresa e-CF de DGII",
                "DGII e-CF RI - Sales Invoice": "RI e-CF desde factura de venta",
                "DGII e-CF RI - Purchase Invoice": "RI e-CF desde factura de compra",
                "DGII e-CF RI - Sales Credit Note": "RI e-CF - Nota de crédito de venta",
                "DGII e-CF RI - Sales Debit Note": "RI e-CF - Nota de débito de venta",
                "DGII e-CF RI - Purchase Credit Note": "RI e-CF - Nota de crédito de compra",
                "DGII e-CF RI - Purchase Debit Note": "RI e-CF - Nota de débito de compra",
                "DGII e-CF recibido RI": "Representación impresa del e-CF recibido",
                "DGII e-CF envío diferido temporal": "Representación impresa temporal de e-CF con envío diferido",
                "DGII IR-17 Papel de Trabajo": "Papel de trabajo DGII IR-17",
                "TrackId": "Identificador de seguimiento (TrackId)",
            },
        )

        doctype_paths = [
            *app_package.glob("dgii_encf/doctype/**/*.json"),
            *app_package.glob("dgii_fiscal_reports/doctype/**/*.json"),
        ]
        doctype_names = {json.loads(path.read_text(encoding="utf-8"))["name"] for path in doctype_paths}
        print_format_path = app_package / "fixtures" / "print_format.json"
        print_format_names = {row["name"] for row in json.loads(print_format_path.read_text(encoding="utf-8"))}
        untranslated_names = {
            name for name in doctype_names | print_format_names if not translations.get(name)
        }
        self.assertEqual(untranslated_names, set())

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
                "app_include_js",
                "doctype_js",
                "doctype_list_js",
                "add_to_apps_screen",
                "jinja",
                "after_install",
                "after_migrate",
                "after_sync",
                "doc_events",
                "extend_doctype_class",
                "override_whitelisted_methods",
                "scheduler_events",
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
            {
                "ECF Document",
                "ECF Received Document",
                "ECF Sequence",
                "ECF Settings",
                "ECF Minor Expense",
                "ECF Technical Contingency",
                "ECF Deferred Submission",
                "DGII Taxpayer Directory",
            },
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
                "ECF Technical Contingency": "Contingencias técnicas e-CF",
                "ECF Deferred Submission": "Documentos temporales de envío diferido",
                "DGII Taxpayer Directory": "Directorio RNC DGII",
            },
        )
        installed_doctypes = {
            json.loads(doctype.read_text(encoding="utf-8"))["name"]
            for doctype in (app_package / "dgii_encf" / "doctype").glob("*/*.json")
        }
        self.assertLessEqual(workspace_links, installed_doctypes)
        self.assertIn("DGII Taxpayer Directory", hook_values["doctype_js"])
        self.assertIn("DGII IR1 Workpaper", hook_values["doctype_js"])
        self.assertIn(
            "/assets/dgii_encf/js/dgii_taxpayer_lookup.js",
            hook_values["app_include_js"],
        )
        taxpayer_directory = json.loads(
            (
                app_package
                / "dgii_encf"
                / "doctype"
                / "dgii_taxpayer_directory"
                / "dgii_taxpayer_directory.json"
            ).read_text(encoding="utf-8")
        )
        self.assertEqual(taxpayer_directory["issingle"], 1)
        self.assertEqual(taxpayer_directory["module"], "dgii_encf")
        taxpayer_directory_fields = {
            field["fieldname"]: field for field in taxpayer_directory["fields"]
        }
        self.assertEqual(taxpayer_directory_fields["automatic_updates"]["fieldtype"], "Check")
        self.assertEqual(taxpayer_directory_fields["automatic_updates"]["default"], "0")
        self.assertTrue(taxpayer_directory_fields["last_automatic_attempt_at"]["read_only"])
        self.assertIn("Subir padrón grande", taxpayer_directory_fields["source_file"]["description"])
        self.assertEqual(
            {permission["role"] for permission in taxpayer_directory["permissions"]},
            {"Accounts Manager", "System Manager"},
        )
        taxpayer_directory_script = (app_package / "public/js/dgii_taxpayer_directory.js").read_text(
            encoding="utf-8"
        )
        self.assertIn(
            "https://dgii.gov.do/app/WebApps/ConsultasWeb2/ConsultasWeb/consultas/rnc.aspx",
            taxpayer_directory_script,
        )
        self.assertIn('__("Descargar y actualizar padrón")', taxpayer_directory_script)
        self.assertIn('__("Subir padrón grande (hasta 200 MiB)")', taxpayer_directory_script)
        self.assertIn('__("Importar archivo adjunto")', taxpayer_directory_script)
        self.assertIn("upload_large_directory_chunk", taxpayer_directory_script)
        self.assertIn("finish_large_directory_upload", taxpayer_directory_script)
        self.assertIn(
            "dgii_encf.dgii_encf.doctype.dgii_taxpayer_directory.dgii_taxpayer_directory.enqueue_directory_download",
            taxpayer_directory_script,
        )
        self.assertIn(
            "dgii_encf.dgii_encf.doctype.dgii_taxpayer_directory.dgii_taxpayer_directory.enqueue_directory_import",
            taxpayer_directory_script,
        )
        taxpayer_directory_controller = (
            app_package
            / "dgii_encf"
            / "doctype"
            / "dgii_taxpayer_directory"
            / "dgii_taxpayer_directory.py"
        ).read_text(encoding="utf-8")
        self.assertIn('frappe.enqueue(', taxpayer_directory_controller)
        self.assertIn('enqueue_after_commit=True', taxpayer_directory_controller)
        self.assertIn('"is_private"', taxpayer_directory_controller)
        taxpayer_directory_source = (app_package / "dgii_encf/taxpayer_directory.py").read_text(encoding="utf-8")
        self.assertIn(
            "https://dgii.gov.do/app/WebApps/Consultas/RNC/RNC_CONTRIBUYENTES.zip",
            taxpayer_directory_source,
        )
        self.assertIn("allow_redirects=False", taxpayer_directory_source)
        self.assertIn("MAX_DIRECTORY_DOWNLOAD_SIZE", taxpayer_directory_source)
        directory_upload_source = (app_package / "dgii_encf/directory_upload.py").read_text(encoding="utf-8")
        self.assertIn("MAX_DIRECTORY_UPLOAD_SIZE = 200 * 1024 * 1024", directory_upload_source)
        taxpayer_lookup_script = (app_package / "public/js/dgii_taxpayer_lookup.js").read_text(
            encoding="utf-8"
        )
        self.assertIn('register_dgii_taxpayer_lookup("Customer", "customer_name")', taxpayer_lookup_script)
        self.assertIn('register_dgii_taxpayer_lookup("Supplier", "supplier_name")', taxpayer_lookup_script)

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
        self.assertIn(
            "dgii_encf.dgii_encf.doctype.ecf_document.printing.ecf_invoice_print_html",
            hook_values["jinja"]["methods"],
        )
        self.assertIn(
            "dgii_encf.dgii_encf.doctype.ecf_document.printing.ecf_note_print_html",
            hook_values["jinja"]["methods"],
        )
        self.assertIn(
            "dgii_encf.dgii_encf.doctype.ecf_document.printing.ecf_deferred_submission_print_html",
            hook_values["jinja"]["methods"],
        )
        self.assertIn(
            "dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report_ir17.dgii_fiscal_report_ir17.ir17_workpaper_print_html",
            hook_values["jinja"]["methods"],
        )
        printing_path = app_package / "dgii_encf" / "doctype" / "ecf_document" / "printing.py"
        self.assertTrue(printing_path.is_file())
        printing = printing_path.read_text(encoding="utf-8")
        self.assertIn("def ensure_ecf_print_formats():", printing)
        self.assertIn('"html": "{{ ecf_print_html(doc.name) }}"', printing)
        self.assertIn("class=\"qr-block\"", printing)
        self.assertIn("data:image/png;base64,", printing)
        self.assertIn(".ri-page-frame {{ width: 100%; height: 240mm;", printing)
        self.assertIn(
            ".qr-block {{ position: relative; top: 2mm; width: auto; margin: 0 0 0 -{QR_QUIET_ZONE_MM}mm;",
            printing,
        )
        print_format_path = app_package / "fixtures" / "print_format.json"
        print_formats = json.loads(print_format_path.read_text(encoding="utf-8"))
        print_format_fixture = next(item for item in hook_values["fixtures"] if item["dt"] == "Print Format")
        self.assertEqual(
            {item["name"] for item in print_formats},
            set(print_format_fixture["filters"][0][2]),
        )
        self.assertFalse((app_package / "dgii_encf" / "fixtures" / "print_format.json").exists())
        ri_format = next(item for item in print_formats if item["name"] == "DGII e-CF RI")
        self.assertEqual(ri_format["doc_type"], "ECF Document")
        self.assertEqual(ri_format["print_format_type"], "Jinja")
        self.assertIn("ecf_print_html(doc.name)", ri_format["html"])
        for format_name, doctype in (
            ("DGII e-CF RI - Sales Invoice", "Sales Invoice"),
            ("DGII e-CF RI - Purchase Invoice", "Purchase Invoice"),
        ):
            with self.subTest(native_invoice_print_format=format_name):
                invoice_format = next(item for item in print_formats if item["name"] == format_name)
                self.assertEqual(invoice_format["doc_type"], doctype)
                self.assertIn("ecf_invoice_print_html(", invoice_format["html"])
        for format_name, doctype, ecf_type in (
            ("DGII e-CF RI - Sales Credit Note", "Sales Invoice", "34"),
            ("DGII e-CF RI - Sales Debit Note", "Sales Invoice", "33"),
            ("DGII e-CF RI - Purchase Credit Note", "Purchase Invoice", "34"),
            ("DGII e-CF RI - Purchase Debit Note", "Purchase Invoice", "33"),
        ):
            with self.subTest(native_note_print_format=format_name):
                note_format = next(item for item in print_formats if item["name"] == format_name)
                self.assertEqual(note_format["doc_type"], doctype)
                self.assertIn(f"ecf_note_print_html('{doctype}', doc.name, '{ecf_type}')", note_format["html"])
        received_ri_format = next(item for item in print_formats if item["name"] == "DGII e-CF recibido RI")
        self.assertEqual(received_ri_format["doc_type"], "ECF Received Document")
        self.assertIn("ecf_received_print_html(doc.name)", received_ri_format["html"])
        deferred_format = next(
            item for item in print_formats if item["name"] == "DGII e-CF envío diferido temporal"
        )
        self.assertEqual(deferred_format["doc_type"], "ECF Deferred Submission")
        self.assertIn("ecf_deferred_submission_print_html(doc.name)", deferred_format["html"])
        ir17_format = next(item for item in print_formats if item["name"] == "DGII IR-17 Papel de Trabajo")
        self.assertEqual(ir17_format["doc_type"], "DGII Fiscal Report IR17")
        self.assertIn("ir17_workpaper_print_html(doc.name)", ir17_format["html"])
        ir1_format = next(item for item in print_formats if item["name"] == "DGII IR-1 Papel de Trabajo")
        self.assertEqual(ir1_format["doc_type"], "DGII IR1 Workpaper")
        self.assertIn("ir1_workpaper_print_html(doc.name)", ir1_format["html"])

        ir17_doctypes = app_package / "dgii_fiscal_reports" / "doctype"
        self.assertEqual(
            {
                json.loads((ir17_doctypes / folder / f"{folder}.json").read_text(encoding="utf-8"))["name"]
                for folder in (
                    "dgii_fiscal_report_ir17",
                    "dgii_fiscal_report_ir17_invoice",
                    "dgii_fiscal_report_ir17_payment",
                )
            },
            {
                "DGII Fiscal Report IR17",
                "DGII Fiscal Report IR17 Invoice",
                "DGII Fiscal Report IR17 Payment",
            },
        )
        ir17_sidebar = json.loads(
            (app_package / "dgii_fiscal_reports/sidebar/reportes_fiscales/reportes_fiscales.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertIn(
            "DGII Fiscal Report IR17",
            {item.get("link_to") for item in ir17_sidebar["items"]},
        )
        self.assertTrue((app_package / "public/js/dgii_fiscal_report_ir17.js").is_file())

        module_package = app_package / "dgii_encf"
        installed_doctypes = {
            json.loads(path.read_text(encoding="utf-8"))["name"]
            for path in (module_package / "doctype").glob("*/*.json")
        }
        self.assertEqual(
            installed_doctypes,
            {
                "ECF Document",
                "ECF Minor Expense",
                "ECF Minor Expense Item",
                "ECF Received Document",
                "ECF Contingency Receipt",
                "ECF Technical Contingency",
                "ECF Deferred Submission",
                "ECF Sequence",
                "ECF Physical Sequence",
                "ECF Settings",
                "DGII Electronic Issuer",
                "DGII Taxpayer Directory",
            },
        )
        settings = json.loads(
            (module_package / "doctype/ecf_settings/ecf_settings.json").read_text(encoding="utf-8")
        )
        enabled_field = next(field for field in settings["fields"] if field["fieldname"] == "electronic_invoicing_enabled")
        self.assertEqual((enabled_field["fieldtype"], enabled_field["default"]), ("Check", "1"))
        self.assertFalse(enabled_field.get("read_only", 0))
        settings_fieldnames = {field["fieldname"] for field in settings["fields"]}
        self.assertTrue(
            {
                "dgii_cash_payment_account",
                "dgii_check_payment_account",
                "dgii_transfer_payment_account",
                "dgii_card_payment_account",
                "dgii_itbis_withholding_account",
                "dgii_isr_withholding_account",
                "dgii_construction_withholding_account",
            }.isdisjoint(settings_fieldnames)
        )
        self.assertIn("dgii_status_api_key", settings_fieldnames)
        self.assertIn("deferred_submission_public_base_url", settings_fieldnames)
        self.assertEqual(
            next(field for field in settings["fields"] if field["fieldname"] == "dgii_status_api_key")["fieldtype"],
            "Password",
        )

        self.assertEqual(
            set(hook_values["doc_events"]),
            {
                "Dunning Type",
                "Dunning",
                "Account",
                "Item",
                "Sales Invoice",
                "Purchase Invoice",
                "Payment Entry",
                "Mode of Payment",
                "ECF Document",
                "ECF Minor Expense",
            },
        )
        self.assertEqual(
            hook_values["doc_events"]["Account"]["validate"],
            "dgii_encf.dgii_fiscal_reports.account_mapping.validate_account_ir2_mapping",
        )
        self.assertEqual(
            hook_values["doc_events"]["Dunning Type"]["validate"],
            "dgii_encf.dgii_encf.dunning_integration.validate_dunning_type_debit_note_configuration",
        )
        self.assertEqual(
            hook_values["doc_events"]["Dunning"],
            {
                "validate": "dgii_encf.dgii_encf.dunning_integration.validate_dunning_debit_note_status",
                "on_submit": "dgii_encf.dgii_encf.dunning_integration.create_dunning_debit_note",
                "before_cancel": "dgii_encf.dgii_encf.dunning_integration.prevent_cancelling_dunning_with_submitted_debit_note",
            },
        )
        self.assertEqual(
            hook_values["extend_doctype_class"]["Dunning"],
            ["dgii_encf.dgii_encf.dunning_integration.DunningDebitNoteMixin"],
        )
        self.assertEqual(
            hook_values["override_whitelisted_methods"][
                "erpnext.accounts.doctype.payment_entry.payment_entry.get_payment_entry"
            ],
            "dgii_encf.dgii_encf.dunning_integration.get_payment_entry",
        )
        self.assertEqual(
            hook_values["override_whitelisted_methods"]["frappe.utils.print_format.download_pdf"],
            "dgii_encf.dgii_encf.pdf_download.download_pdf",
        )
        self.assertEqual(
            hook_values["doc_events"]["Item"]["before_validate"],
            "dgii_encf.dgii_encf.doctype.ecf_sequence.tax_integration.ensure_default_item_tax_templates_for_item",
        )
        self.assertEqual(
            hook_values["doc_events"]["Sales Invoice"]["before_validate"],
            [
                "dgii_encf.dgii_encf.doctype.ecf_sequence.generation.apply_sales_invoice_ecf_type_defaults",
                "dgii_encf.dgii_encf.doctype.ecf_document.credit_note_utils.normalize_credit_note_item_quantities",
                "dgii_encf.dgii_encf.doctype.ecf_sequence.generation.apply_sales_invoice_ecf_44_exemption",
                "dgii_encf.dgii_encf.doctype.ecf_sequence.tax_integration.apply_sales_invoice_item_tax_defaults",
                "dgii_encf.dgii_fiscal_reports.payment_entries.prepare_sales_invoice_payment_classifications",
            ],
        )
        self.assertIn("on_submit", hook_values["doc_events"]["Sales Invoice"])
        self.assertEqual(
            hook_values["doc_events"]["Sales Invoice"]["on_update_after_submit"],
            "dgii_encf.dgii_encf.dunning_integration.update_linked_dunning_after_debit_note",
        )
        self.assertIn("on_submit", hook_values["doc_events"]["Purchase Invoice"])
        self.assertIn("on_submit", hook_values["doc_events"]["ECF Minor Expense"])
        self.assertEqual(
            hook_values["doc_events"]["ECF Document"]["before_validate"],
            "dgii_encf.dgii_encf.api.v1.prepare_ecf_note_document",
        )
        self.assertEqual(
            hook_values["doc_events"]["Payment Entry"]["validate"],
            [
                "dgii_encf.dgii_fiscal_reports.payment_entries.validate_payment_entry_dgii_method",
                "dgii_encf.dgii_fiscal_reports.payment_entries.validate_payment_entry_ir17_references",
                "dgii_encf.dgii_fiscal_reports.payment_entries.validate_payment_entry_607_withholdings",
                "dgii_encf.dgii_fiscal_reports.payment_withholding.validate_construction_payment_entry",
            ],
        )
        self.assertEqual(
            hook_values["doc_events"]["Payment Entry"]["on_submit"],
            "dgii_encf.dgii_encf.dunning_integration.update_linked_dunnings_after_payment",
        )
        self.assertEqual(
            hook_values["doc_events"]["Payment Entry"]["on_cancel"],
            "dgii_encf.dgii_encf.dunning_integration.update_linked_dunnings_after_payment",
        )
        self.assertEqual(
            hook_values["doc_events"]["Mode of Payment"]["on_update"],
            "dgii_encf.installation.sync_legacy_mode_of_payment_classification",
        )
        self.assertIn(
            "dgii_encf.dgii_encf.doctype.ecf_document.ecf_document.poll_pending_sales_invoice_ecf_statuses",
            hook_values["scheduler_events"]["cron"]["*/1 * * * *"],
        )
        self.assertIn(
            "dgii_encf.dgii_encf.doctype.ecf_document.ecf_document.process_pending_ecf_submission_retries",
            hook_values["scheduler_events"]["cron"]["*/1 * * * *"],
        )
        self.assertIn(
            "dgii_encf.dgii_encf.doctype.dgii_taxpayer_directory.dgii_taxpayer_directory.schedule_automatic_directory_update",
            hook_values["scheduler_events"]["hourly"],
        )
        self.assertIn(
            "dgii_encf.dgii_encf.doctype.dgii_taxpayer_directory.dgii_taxpayer_directory.cleanup_expired_large_directory_uploads",
            hook_values["scheduler_events"]["hourly"],
        )

        setup_hook = "dgii_encf.dgii_encf.inbound_api.ensure_app_configuration"
        legacy_user_cleanup = "dgii_encf.installation.remove_legacy_inbound_service_user"
        ir1_catalog_sync = "dgii_encf.dgii_fiscal_reports.ir1_catalog.sync_ir1_catalog_lines"
        ir1_catalog_verify = "dgii_encf.dgii_fiscal_reports.ir1_catalog.verify_ir1_catalog_lines"
        ir2_catalog_sync = "dgii_encf.dgii_fiscal_reports.ir2_catalog.sync_ir2_catalog_lines"
        ir2_catalog_verify = "dgii_encf.dgii_fiscal_reports.ir2_catalog.verify_ir2_catalog_lines"
        self.assertEqual(
            hook_values["after_install"],
            [
                setup_hook,
                legacy_user_cleanup,
                ir1_catalog_sync,
                ir1_catalog_verify,
                ir2_catalog_sync,
                ir2_catalog_verify,
            ],
        )
        self.assertEqual(
            hook_values["after_migrate"],
            [
                setup_hook,
                legacy_user_cleanup,
                "dgii_encf.installation.schedule_legacy_payment_classification_cleanup",
                "dgii_encf.installation.backfill_ecf_type_descriptions",
                "dgii_encf.installation.backfill_ecf_retry_escalations",
                ir1_catalog_sync,
                ir1_catalog_verify,
                ir2_catalog_sync,
                ir2_catalog_verify,
            ],
        )
        self.assertEqual(hook_values["after_sync"], "dgii_encf.installation.verify_app_installation")
        inbound_api = (app_package / "dgii_encf" / "inbound_api.py").read_text(encoding="utf-8")
        self.assertIn("def ensure_app_configuration():", inbound_api)
        self.assertIn("ensure_ecf_print_formats()", inbound_api)
        self.assertIn('if not getattr(frappe.flags, "in_install", False):', inbound_api)
        self.assertIn("verify_app_installation()", inbound_api)
        self.assertNotIn("ensure_withholding_accounts_for_all_settings", inbound_api)

        print_script = (app_package / "public" / "js" / "ecf_document.js").read_text(encoding="utf-8")
        self.assertIn('__("Representación impresa")', print_script)
        self.assertIn('format: "DGII e-CF RI"', print_script)
        self.assertIn('"Aceptado condicional"', print_script)

        manifest = (app_package.parent / "MANIFEST.in").read_text(encoding="utf-8")
        setup = (app_package.parent / "setup.py").read_text(encoding="utf-8")
        self.assertIn("include README.md", manifest)
        self.assertIn("include GUIA_PRUEBAS_ECF_PASO_A_PASO.md", manifest)
        self.assertIn("include GUIA_IMPLEMENTACION_FLOW.md", manifest)
        self.assertIn("include ANALISIS_INTEGRACION_ERPNEXT.md", manifest)
        self.assertIn("include scripts/deploy_pos_next_integration.sh", manifest)
        self.assertIn("recursive-include dgii_encf *.py", manifest)
        self.assertIn("recursive-include dgii_encf *.json", manifest)
        sources = (app_package.parent / "dgii_encf.egg-info" / "SOURCES.txt").read_text(encoding="utf-8")
        self.assertIn("dgii_encf/installation.py", sources)
        self.assertIn("dgii_encf/dgii_fiscal_reports/ir17_printing.py", sources)
        self.assertIn("tests/test_ir17_workpaper_print.py", sources)
        self.assertIn("tests/test_installation_verification.py", sources)
        for extension in ("py", "json", "js", "css", "csv", "html", "md", "txt", "xml", "xsd", "svg"):
            with self.subTest(extension=extension):
                self.assertIn(f"*.{extension}", manifest)
        self.assertIn("include_package_data=True", setup)
        self.assertIn('"qrcode>=7.4,<9"', setup)
        self.assertEqual({fixture["dt"] for fixture in hook_values["fixtures"]}, {"Custom Field", "Print Format"})

        readme = (app_package.parent / "README.md").read_text(encoding="utf-8")
        self.assertIn("Qué se replica al instalar `dgii_encf` en otro sitio", readme)
        self.assertIn("GUIA_IR2_PAPEL_TRABAJO.md", readme)
        self.assertIn("experiencia propia de POSNext", readme)
        self.assertIn("apps/dgii_encf/scripts/deploy_pos_next_integration.sh", readme)
        self.assertIn("bench --site <sitio> migrate", readme)
        self.assertIn("ajuste de redondeo coherente de ERPNext", readme)
        self.assertIn("Actualizar padrón automáticamente", readme)
        self.assertIn("HTTP 403", readme)
        self.assertIn("ANALISIS_INTEGRACION_ERPNEXT.md", readme)

    def test_pos_next_customizations_have_a_coordinated_install_and_verification_flow(self):
        project_root = Path(__file__).resolve().parents[1]
        deployment_script = project_root / "scripts/deploy_pos_next_integration.sh"
        self.assertTrue(deployment_script.is_file())
        script = deployment_script.read_text(encoding="utf-8")
        for expected in (
            "install-app dgii_encf",
            "install-app pos_next",
            "backup --with-files",
            "--app dgii_encf",
            "--app pos_next",
            "node_major < 24",
            "YARN_COMMAND",
            "node_modules/.bin/vitest",
            "module_path.is_relative_to",
            "execute dgii_encf.installation.verify_app_installation",
            "is_pos_ecf_enabled",
            "pos_next.test_pos_ecf_toggle",
            "dgiiEcf.spec.js",
            "dgiiEcfReceipt.spec.js",
        ):
            with self.subTest(expected=expected):
                self.assertIn(expected, script)
        self.assertNotIn("bench restart", script)
        self.assertLess(script.index("node_major < 24"), script.index("install-app dgii_encf"))
        self.assertLess(script.index("backup --with-files"), script.index("install-app dgii_encf"))

    def test_dgii_fiscal_reports_are_installed_as_an_extendable_submodule(self):
        app_package = Path(__file__).resolve().parents[1] / "dgii_encf"
        module_path = app_package / "dgii_fiscal_reports"
        self.assertIn("dgii_fiscal_reports", (app_package / "modules.txt").read_text(encoding="utf-8"))

        report_doctype = json.loads(
            (module_path / "doctype/dgii_fiscal_report/dgii_fiscal_report.json").read_text(encoding="utf-8")
        )
        line_doctype = json.loads(
            (module_path / "doctype/dgii_fiscal_report_line/dgii_fiscal_report_line.json").read_text(encoding="utf-8")
        )
        self.assertEqual(report_doctype["name"], "DGII Fiscal Report")
        self.assertEqual(report_doctype["module"], "dgii_fiscal_reports")
        self.assertEqual(report_doctype["autoname"], "DFR-.YYYY.-.#####")
        report_type_field = next(field for field in report_doctype["fields"] if field["fieldname"] == "report_type")
        self.assertEqual(report_type_field["hidden"], 1)
        self.assertEqual(report_type_field["read_only"], 1)
        report_permissions = {permission["role"]: permission for permission in report_doctype["permissions"]}
        self.assertEqual(
            {role: permission["delete"] for role, permission in report_permissions.items()},
            {"Accounts User": 0, "Accounts Manager": 1, "System Manager": 1},
        )
        self.assertEqual(line_doctype["name"], "DGII Fiscal Report Line")
        self.assertEqual(line_doctype["istable"], 1)
        line_fields = {field["fieldname"]: field for field in line_doctype["fields"]}
        self.assertEqual(line_fields["supplier_tax_id"]["label"], "RNC/Cédula del vendedor")
        self.assertFalse(line_fields["source_doctype"].get("in_list_view", 0))
        self.assertFalse(line_fields["source_document"].get("in_list_view", 0))
        self.assertEqual(line_fields["source_amount"]["label"], "Monto facturado sin impuestos")
        self.assertEqual(line_fields["gross_total"]["label"], "Total del comprobante")
        self.assertNotIn("depends_on", line_fields["gross_total"])
        for fieldname in (
            "supplier_tax_id",
            "buyer_tax_id",
            "income_type",
            "expense_type",
            "issue_date",
            "payment_date",
            "source_amount",
            "services_amount",
            "goods_amount",
            "amount",
        ):
            self.assertFalse(line_fields[fieldname].get("in_list_view", 0), fieldname)
        report_fields = {field["fieldname"]: field for field in report_doctype["fields"]}
        self.assertTrue(report_fields["report_type"]["hidden"])
        self.assertTrue(report_fields["report_type"]["read_only"])
        self.assertEqual(report_fields["report_environment"]["options"].splitlines(), ["TesteCF", "CerteCF", "eCF"])
        self.assertEqual(report_fields["report_environment"]["default"], "eCF")
        self.assertIn("No presentar este archivo", report_fields["include_ecf_for_audit"]["description"])

        hooks_tree = ast.parse((app_package / "hooks.py").read_text(encoding="utf-8"))
        hooks = {
            node.targets[0].id: ast.literal_eval(node.value)
            for node in hooks_tree.body
            if isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id in {"doctype_js", "doctype_list_js", "doc_events", "fixtures"}
        }
        self.assertEqual(
            hooks["doctype_js"]["DGII Fiscal Report 606"], "public/js/dgii_fiscal_report_606.js"
        )
        self.assertEqual(
            hooks["doctype_js"]["DGII Fiscal Report 607"], "public/js/dgii_fiscal_report_607.js"
        )
        self.assertEqual(
            hooks["doctype_list_js"]["DGII Fiscal Report 606"], "public/js/dgii_fiscal_report_606_list.js"
        )
        self.assertEqual(
            hooks["doctype_list_js"]["DGII Fiscal Report 607"], "public/js/dgii_fiscal_report_607_list.js"
        )
        self.assertEqual(
            hooks["doc_events"]["Purchase Invoice"]["before_validate"],
            "dgii_encf.dgii_fiscal_reports.purchase_invoice.apply_purchase_invoice_606_defaults",
        )
        self.assertEqual(
            hooks["doc_events"]["Purchase Invoice"]["validate"][1],
            "dgii_encf.dgii_fiscal_reports.purchase_invoice.apply_purchase_invoice_606_amount_defaults",
        )
        custom_field_names = next(fixture["filters"][0][2] for fixture in hooks["fixtures"] if fixture["dt"] == "Custom Field")
        legacy_607_payment_fields = {
            "Sales Invoice-dgii_607_payment_section",
            "Sales Invoice-dgii_607_cash_amount",
            "Sales Invoice-dgii_607_bank_amount",
            "Sales Invoice-dgii_607_card_amount",
            "Sales Invoice-dgii_607_credit_amount",
            "Sales Invoice-dgii_607_gift_amount",
            "Sales Invoice-dgii_607_barter_amount",
            "Sales Invoice-dgii_607_other_payment_amount",
        }
        self.assertTrue(legacy_607_payment_fields.isdisjoint(custom_field_names))
        for field in (
            "Sales Invoice-dgii_607_ncf",
            "Sales Invoice-dgii_607_modified_ncf",
            "Sales Invoice-dgii_607_income_type",
            "Purchase Invoice-dgii_606_expense_type_auto",
            "Purchase Invoice-dgii_606_amounts_auto",
            "Purchase Invoice-dgii_606_report_overrides",
            "Sales Invoice-dgii_607_report_overrides",
            "Tax Withholding Category-dgii_withholding_type",
            "Tax Withholding Category-dgii_606_isr_retention_type",
            "Tax Withholding Category-dgii_ir17_retention_category",
        ):
            self.assertIn(field, custom_field_names)
        self.assertIn("Payment Entry-dgii_payment_method", custom_field_names)
        legacy_fiscal_custom_fields = {
            "Purchase Invoice Item-dgii_withholding_indicator",
            "Purchase Invoice Item-dgii_itbis_withheld",
            "Purchase Invoice Item-dgii_isr_withheld",
            "Purchase Invoice-dgii_606_payment_date",
            "Purchase Invoice-dgii_606_payment_method",
            "Purchase Invoice-dgii_ir17_retention_category",
            "Purchase Invoice-dgii_ir17_taxable_amount",
            "Payment Entry Reference-dgii_withholding_manual",
        }
        self.assertTrue(legacy_fiscal_custom_fields.isdisjoint(custom_field_names))
        self.assertIn("Payment Entry Reference-dgii_ir17_retention_category", custom_field_names)
        self.assertIn("Payment Entry Reference-dgii_ir17_taxable_amount", custom_field_names)
        self.assertIn("Payment Entry Reference-dgii_itbis_withheld_amount", custom_field_names)
        for field in (
            "Payment Entry Reference-dgii_ir17_actual_taxable_amount",
            "Payment Entry Reference-dgii_ir17_actual_withheld_amount",
            "Payment Entry Reference-dgii_itbis_actual_withheld_amount",
            "Payment Entry Reference-dgii_actual_withholdings_confirmed",
        ):
            self.assertIn(field, custom_field_names)
        self.assertIn("Mode of Payment-dgii_encf_payment_method", custom_field_names)
        self.assertIn("Sales Invoice Payment-dgii_encf_payment_method", custom_field_names)
        self.assertIn("Payment Entry-dgii_payment_method", custom_field_names)
        self.assertNotIn("Mode of Payment-posnext_dgii_payment_method", custom_field_names)
        self.assertNotIn("Sales Invoice Payment-dgii_payment_method", custom_field_names)
        migration = app_package / "patches/remove_legacy_fiscal_custom_fields.py"
        self.assertTrue(migration.is_file())
        self.assertIn("remove_legacy_fiscal_custom_fields", (app_package / "patches.txt").read_text())
        payment_distribution_patch = app_package / "patches/remove_legacy_607_payment_distribution_fields.py"
        self.assertTrue(payment_distribution_patch.is_file())
        self.assertIn(
            "remove_legacy_607_payment_distribution_fields",
            (app_package / "patches.txt").read_text(),
        )
        payment_entry_logic = (module_path / "payment_entries.py").read_text(encoding="utf-8")
        self.assertIn('MODE_OF_PAYMENT_DGII_FIELD = "dgii_encf_payment_method"', payment_entry_logic)
        self.assertNotIn("LEGACY_MODE_OF_PAYMENT_DGII_FIELD", payment_entry_logic)
        self.assertNotIn("LEGACY_SALES_INVOICE_PAYMENT_DGII_FIELD", payment_entry_logic)
        patches = (app_package / "patches.txt").read_text(encoding="utf-8")
        self.assertIn("remove_legacy_payment_entry_dgii_method_field", patches)
        patch_module = app_package / "patches/remove_legacy_payment_entry_dgii_method_field.py"
        self.assertIn("def execute()", patch_module.read_text(encoding="utf-8"))
        classification_patch = app_package / "patches/consolidate_legacy_payment_classifications.py"
        self.assertTrue(classification_patch.is_file())
        self.assertIn("consolidate_legacy_payment_classifications", patches)

        report_logic = (module_path / "reporting.py").read_text(encoding="utf-8")
        report_controller = (module_path / "doctype/dgii_fiscal_report/dgii_fiscal_report.py").read_text(
            encoding="utf-8"
        )
        fiscal_tests = (app_package.parent / "tests/test_fiscal_reports.py").read_text(encoding="utf-8")
        deployment_script = (app_package.parent / "scripts/deploy_pos_next_integration.sh").read_text(
            encoding="utf-8"
        )
        self.assertIn("require_valid_rounding_adjustment", report_logic)
        self.assertIn("def _get_valid_base_rounding_adjustment", report_controller)
        self.assertIn("test_606_paid_invoice_with_valid_rounding_adjustment_passes_txt_validation", fiscal_tests)
        self.assertIn('frappe.init(site=sys.argv[1], sites_path="sites")', deployment_script)
        self.assertIn('loader.discover("apps/dgii_encf/tests")', deployment_script)
        self.assertIn("suite.addTests(loader.loadTestsFromName(module))", deployment_script)

        workspace = json.loads(
            (module_path / "workspace/fiscal_reports/fiscal_reports.json").read_text(encoding="utf-8")
        )
        self.assertEqual(workspace["label"], "Reportes Fiscales")
        workspace_content = json.loads(workspace["content"])
        self.assertEqual(
            [block["data"]["card_name"] for block in workspace_content],
            ["Envío de Datos", "Mapeo de cuentas"],
        )
        self.assertEqual(workspace["links"][0]["type"], "Card Break")
        self.assertEqual(workspace["links"][0]["label"], "Envío de Datos")
        self.assertEqual(workspace["links"][0]["link_count"], 0)
        self.assertEqual(workspace["shortcuts"], [])

        sidebar = json.loads(
            (module_path / "sidebar/reportes_fiscales/reportes_fiscales.json").read_text(encoding="utf-8")
        )
        self.assertEqual(sidebar["doctype"], "Sidebar")
        self.assertEqual(sidebar["name"], "Reportes Fiscales")
        self.assertEqual(sidebar["module"], "dgii_fiscal_reports")
        self.assertEqual(sidebar["app"], "dgii_encf")
        sidebar_items = sidebar["items"]
        workspace_entry = next(item for item in sidebar_items if item.get("link_type") == "Workspace")
        self.assertEqual(workspace_entry["link_to"], "DGII Fiscal Reports")
        self.assertEqual(workspace_entry["label"], "Reportes Fiscales")
        data_section_index = next(
            index
            for index, item in enumerate(sidebar_items)
            if item.get("type") == "Section Break" and item.get("label") == "Envío de Datos"
        )
        fiscal_links = sidebar_items[data_section_index + 1 :]
        self.assertEqual(
            [item["label"] for item in fiscal_links],
            [
                "Formato 606",
                "Formato 607",
                "Papel de trabajo IR-17",
                "IR-2 anual",
                "Mapeo de cuentas IR-2",
                "Papel de trabajo IR-2 anual",
            ],
        )
        self.assertNotIn("Reportes 606 y 607", [item["label"] for item in sidebar_items])
        for item, report_type in zip(fiscal_links[:2], ("606", "607")):
            self.assertEqual(item["link_type"], "DocType")
            self.assertEqual(item["link_to"], f"DGII Fiscal Report {report_type}")
            self.assertEqual(item["child"], 1)
            self.assertNotIn("filters", item)
        self.assertEqual(fiscal_links[2]["link_to"], "DGII Fiscal Report IR17")
        self.assertEqual(fiscal_links[2]["link_type"], "DocType")
        sidebar_links = {item.get("link_to") for item in sidebar_items}
        self.assertIn("DGII IR1 Account Mapping", sidebar_links)
        self.assertIn("DGII IR1 Workpaper", sidebar_links)
        self.assertEqual(fiscal_links[4]["link_to"], "DGII IR2 Account Mapping")
        self.assertEqual(fiscal_links[5]["link_to"], "DGII IR2 Workpaper")

        ir17_reporting = (module_path / "ir17_reporting.py").read_text(encoding="utf-8")
        self.assertIn("def build_ir17_workpaper", ir17_reporting)
        self.assertIn("def normalize_ir6_payment_form", ir17_reporting)
        ir17_controller = (
            module_path / "doctype/dgii_fiscal_report_ir17/dgii_fiscal_report_ir17.py"
        ).read_text(encoding="utf-8")
        self.assertIn("def load_period_sources", ir17_controller)
        self.assertIn("def generate_pdf", ir17_controller)
        self.assertIn("def _validate_declaration_type", ir17_controller)
        self.assertIn("is_private=1", ir17_controller)
        self.assertIn('"payment_type": "Pay"', ir17_controller)
        self.assertIn('"docstatus": 1', ir17_controller)
        self.assertIn("unclassified_payment_count", ir17_controller)
        ir17_doctypes = module_path / "doctype"
        ir17_schema = json.loads(
            (ir17_doctypes / "dgii_fiscal_report_ir17/dgii_fiscal_report_ir17.json").read_text(
                encoding="utf-8"
            )
        )
        declaration_type = next(
            field for field in ir17_schema["fields"] if field["fieldname"] == "declaration_type"
        )
        self.assertEqual(declaration_type["options"].splitlines()[1:], ["Normal", "Rectificativa", "Informativa"])
        ir17_printing = module_path / "ir17_printing.py"
        self.assertTrue(ir17_printing.is_file())
        self.assertIn("def render_ir17_workpaper_html", ir17_printing.read_text(encoding="utf-8"))
        ir1_reporting = (module_path / "ir1_reporting.py").read_text(encoding="utf-8")
        self.assertIn("def build_ir1_workpaper", ir1_reporting)
        self.assertIn("IR1_TOTAL_FORMULAS", ir1_reporting)
        ir1_controller = (
            module_path / "doctype/dgii_ir1_workpaper/dgii_ir1_workpaper.py"
        ).read_text(encoding="utf-8")
        self.assertIn("def load_ir1_workpaper", ir1_controller)
        self.assertIn("def ir1_workpaper_print_html", ir1_controller)
        ir1_workpaper_doctype = json.loads(
            (module_path / "doctype/dgii_ir1_workpaper/dgii_ir1_workpaper.json").read_text(encoding="utf-8")
        )
        self.assertIn("irb_line_rows", {field["fieldname"] for field in ir1_workpaper_doctype["fields"]})
        self.assertIn("ira_line_rows", {field["fieldname"] for field in ir1_workpaper_doctype["fields"]})

        report_module = (module_path / "doctype/dgii_fiscal_report/dgii_fiscal_report.py").read_text(encoding="utf-8")
        self.assertIn("def load_report_documents", report_module)
        self.assertIn("def generate_report_txt", report_module)
        self.assertIn("_validate_audit_ecf_rows", report_module)
        self.assertIn("is_accepted_ecf", report_module)
        self.assertIn("def _invoice_base_amount", report_module)
        self.assertIn("report_file.is_private = 1", report_module)
        report_606_script = (app_package / "public/js/dgii_fiscal_report_606.js").read_text(encoding="utf-8")
        report_607_script = (app_package / "public/js/dgii_fiscal_report_607.js").read_text(encoding="utf-8")
        report_606_list = (app_package / "public/js/dgii_fiscal_report_606_list.js").read_text(encoding="utf-8")
        report_607_list = (app_package / "public/js/dgii_fiscal_report_607_list.js").read_text(encoding="utf-8")
        self.assertIn('frappe.ui.form.on("DGII Fiscal Report 606"', report_606_script)
        self.assertIn("load_report_documents_606", report_606_script)
        self.assertIn("generate_report_txt_606", report_606_script)
        self.assertNotIn("report_type", report_606_script)
        self.assertIn('frappe.ui.form.on("DGII Fiscal Report 607"', report_607_script)
        self.assertIn("load_report_documents_607", report_607_script)
        self.assertIn("generate_report_txt_607", report_607_script)
        self.assertIn("repair_pos_payment_classifications", report_607_script)
        self.assertIn("No debe presentarse a DGII", report_607_script)
        self.assertNotIn("report_type", report_607_script)
        self.assertIn('frappe.new_doc("DGII Fiscal Report 606")', report_606_list)
        self.assertIn('frappe.new_doc("DGII Fiscal Report 607")', report_607_list)
        self.assertNotIn("filters", report_606_list + report_607_list)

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
        app_include_js_paths = app_include_js if isinstance(app_include_js, list) else [app_include_js]
        self.assertIn("/assets/dgii_encf/js/ecf_type_labels.js", app_include_js_paths)
        self.assertTrue(labels_script_path.is_file())
        self.assertIn("/assets/dgii_encf/js/dgii_taxpayer_lookup.js", app_include_js_paths)
        self.assertTrue((app_package / "public/js/dgii_taxpayer_lookup.js").is_file())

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
        module_names = [
            line.strip()
            for line in (app_package / "modules.txt").read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        self.assertEqual(module_names, ["dgii_encf", "dgii_fiscal_reports"])

        for module_name in module_names:
            module_package = app_package / module_name.lower().replace(" ", "_")
            self.assertTrue((module_package / "__init__.py").is_file())
            doctype_definitions = list((module_package / "doctype").glob("*/*.json"))
            self.assertTrue(doctype_definitions)
            for doctype_path in doctype_definitions:
                with self.subTest(module=module_name, doctype=doctype_path.stem):
                    self.assertEqual(json.loads(doctype_path.read_text(encoding="utf-8"))["module"], module_name)

    def test_every_doctype_has_a_python_controller_module(self):
        app_package = Path(__file__).resolve().parents[1] / "dgii_encf"
        module_names = [
            line.strip()
            for line in (app_package / "modules.txt").read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

        for module_name in module_names:
            doctype_root = app_package / module_name.lower().replace(" ", "_") / "doctype"
            for doctype_directory in doctype_root.iterdir():
                if not doctype_directory.is_dir():
                    continue
                for definition in doctype_directory.glob("*.json"):
                    with self.subTest(module=module_name, doctype=definition.stem):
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
        self.assertIn('_get_sales_invoice_note_source(return_against)', generation)
        self.assertIn('{"sales_invoice": source_name}', generation)

    def test_sales_invoice_credit_note_defaults_to_ecf_type_34(self):
        app_package = Path(__file__).resolve().parents[1] / "dgii_encf"
        hooks = (app_package / "hooks.py").read_text(encoding="utf-8")
        sales_script = (app_package / "public/js/sales_invoice.js").read_text(encoding="utf-8")
        generation = (
            app_package / "dgii_encf/doctype/ecf_sequence/generation.py"
        ).read_text(encoding="utf-8")
        translations = (app_package / "translations/es.csv").read_text(encoding="utf-8")

        self.assertIn("apply_sales_invoice_ecf_type_defaults", hooks)
        self.assertIn("normalize_credit_note_item_quantities", hooks)
        self.assertIn('invoice.set("dgii_ecf_type", ecf_type)', generation)
        self.assertIn('const ecfType = ecfName || sourceNcf ? "34" : ""', sales_script)
        self.assertIn('get_value("Sales Invoice", sourceName, "dgii_607_ncf")', sales_script)
        self.assertNotIn('frm.set_value("dgii_ecf_type", "34")', sales_script)
        self.assertIn("set_default_credit_note_ecf_type(frm)", sales_script)
        self.assertNotIn("credit_note.make_credit_note_from_sales_invoice", sales_script)
        self.assertNotIn('"Return / Credit Note","Devolución / Nota de Crédito (E34)"', translations)
        self.assertIn("set_ecf_credit_note_action_label(frm)", sales_script)
        self.assertIn('const e34_label = `${base_label} (E34)`', sales_script)
        self.assertIn("(frm.doc.dgii_encf || frm.doc.dgii_607_ncf)", sales_script)
        self.assertIn("ensure_draft_note_tables_editable(frm)", sales_script)

    def test_traditional_ncf_is_reference_for_ecf_34_without_ecf_document_link(self):
        app_package = Path(__file__).resolve().parents[1] / "dgii_encf"
        custom_fields = json.loads(
            (app_package / "fixtures" / "custom_field.json").read_text(encoding="utf-8")
        )
        fields_by_name = {field["name"]: field for field in custom_fields}

        ecf_link = fields_by_name["Sales Invoice-dgii_modified_ecf_document"]
        modified_ncf = fields_by_name["Sales Invoice-dgii_607_modified_ncf"]
        self.assertIn("doc.dgii_607_modified_ncf", ecf_link["depends_on"])
        self.assertIn("doc.dgii_ecf_type == '34'", modified_ncf["depends_on"])
        self.assertIn("mandatory_depends_on", modified_ncf)

    def test_credit_and_debit_note_drafts_keep_items_and_taxes_editable(self):
        app_package = Path(__file__).resolve().parents[1] / "dgii_encf"
        sales_script = (app_package / "public/js/sales_invoice.js").read_text(encoding="utf-8")

        self.assertIn("ensure_draft_note_tables_editable(frm)", sales_script)
        self.assertIn('!cint(frm.doc.is_return) && !cint(frm.doc.is_debit_note)', sales_script)
        self.assertIn('frm.doc.docstatus !== 0', sales_script)
        self.assertIn('["items", "taxes"]', sales_script)
        self.assertIn('frm.set_df_property(fieldname, "read_only", 0)', sales_script)
        self.assertIn('frm.set_df_property(fieldname, "cannot_delete_rows", 0)', sales_script)
        self.assertIn('const field = frm.fields_dict[fieldname];', sales_script)
        self.assertIn('field.df.cannot_delete_rows = 0;', sales_script)
        self.assertIn('const grid = field?.grid;', sales_script)
        self.assertIn('grid.df.cannot_delete_rows = 0;', sales_script)
        self.assertIn('grid.refresh();', sales_script)

    def test_sales_invoice_due_date_is_restored_for_pos_and_standard_forms(self):
        app_package = Path(__file__).resolve().parents[1] / "dgii_encf"
        sales_script = (app_package / "public/js/sales_invoice.js").read_text(encoding="utf-8")

        self.assertIn("ensure_sales_invoice_due_date_visible(frm)", sales_script)
        self.assertEqual(sales_script.count("ensure_sales_invoice_due_date_visible(frm);"), 3)
        self.assertIn('frm.set_df_property("due_date", "hidden", 0)', sales_script)
        self.assertIn('frm.refresh_field("due_date")', sales_script)
        self.assertNotIn('frm.set_value("due_date"', sales_script)

    def test_purchase_invoice_due_date_is_restored_without_changing_its_value(self):
        app_package = Path(__file__).resolve().parents[1] / "dgii_encf"
        purchase_script = (app_package / "public/js/purchase_invoice.js").read_text(encoding="utf-8")

        self.assertIn("ensure_purchase_invoice_due_date_visible(frm)", purchase_script)
        self.assertEqual(purchase_script.count("ensure_purchase_invoice_due_date_visible(frm);"), 3)
        self.assertIn('frm.set_df_property("due_date", "hidden", 0)', purchase_script)
        self.assertIn('frm.refresh_field("due_date")', purchase_script)
        self.assertNotIn('frm.set_value("due_date"', purchase_script)

    def test_sales_invoice_native_return_and_date_fields_precede_dgii_fields(self):
        app_package = Path(__file__).resolve().parents[1] / "dgii_encf"
        custom_fields = json.loads(
            (app_package / "fixtures" / "custom_field.json").read_text(encoding="utf-8")
        )
        fields_by_name = {field["name"]: field for field in custom_fields}

        self.assertEqual(
            fields_by_name["Sales Invoice-dgii_ecf_type"]["insert_after"],
            "return_against",
        )
        self.assertNotIn("Sales Invoice-is_return", fields_by_name)
        self.assertNotIn("Sales Invoice-posting_date", fields_by_name)

    def test_credit_note_keeps_native_update_outstanding_control_visible(self):
        app_package = Path(__file__).resolve().parents[1] / "dgii_encf"
        sales_script = (app_package / "public/js/sales_invoice.js").read_text(encoding="utf-8")
        custom_fields = json.loads(
            (app_package / "fixtures" / "custom_field.json").read_text(encoding="utf-8")
        )

        self.assertIn("ensure_native_return_outstanding_control_visible(frm)", sales_script)
        self.assertIn(
            "const show = Boolean(cint(frm.doc.is_return) && frm.doc.return_against);",
            sales_script,
        )
        self.assertIn(
            'frm.set_df_property("update_outstanding_for_self", "hidden", !show)', sales_script
        )
        self.assertIn('frm.refresh_field("update_outstanding_for_self")', sales_script)
        self.assertNotIn('frm.set_value("update_outstanding_for_self"', sales_script)
        self.assertNotIn(
            "Sales Invoice-update_outstanding_for_self",
            {field["name"] for field in custom_fields},
        )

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
        for fieldname in (
            "dgii_received_ecf_total",
            "dgii_received_ecf_itbis",
            "dgii_supplier_created_from_ecf",
        ):
            self.assertNotIn(f"Purchase Invoice-{fieldname}", custom_fields_by_name)
        self.assertEqual(custom_fields_by_name["Purchase Invoice-dgii_606_data_section"]["insert_after"], "dgii_received_document")
        hooks = (app_package / "hooks.py").read_text(encoding="utf-8")
        self.assertIn("link_received_purchase_invoice", hooks)
        self.assertIn(
            '"on_cancel": "dgii_encf.dgii_encf.doctype.ecf_document.sales_invoice_cancellation.create_ecf_cancellation_followup"',
            hooks,
        )
        sales_invoice_script = (app_package / "public" / "js" / "sales_invoice.js").read_text(encoding="utf-8")
        self.assertIn("[1, 2].includes(frm.doc.docstatus)", sales_invoice_script)

        received_script = (app_package / "public" / "js" / "ecf_received_document.js").read_text(encoding="utf-8")
        self.assertIn("prepare_purchase_invoice_from_received_ecf", received_script)
        purchase_script = (app_package / "public" / "js" / "purchase_invoice.js").read_text(encoding="utf-8")
        self.assertIn('get_value("ECF Received Document", receivedDocument, "supplier_created_from_ecf")', purchase_script)
        self.assertNotIn("dgii_supplier_created_from_ecf", purchase_script)

        purchase_controller = (
            module_package / "doctype" / "ecf_document" / "purchase_invoice.py"
        ).read_text(encoding="utf-8")
        self.assertIn("validate_received_ecf_totals", purchase_controller)
        self.assertIn('"bill_no": received.encf', purchase_controller)
        self.assertIn('"bill_date": _purchase_bill_date(received.issue_date)', purchase_controller)
        self.assertIn("def _get_linked_received_ecf_totals(invoice):", purchase_controller)
        self.assertIn('"ECF Received Document",\n        received_name,\n        ["total", "total_itbis", "currency"]', purchase_controller)
        self.assertNotIn('"dgii_received_ecf_total":', purchase_controller)
        self.assertNotIn('"dgii_received_ecf_itbis":', purchase_controller)

        patches = (app_package / "patches.txt").read_text(encoding="utf-8")
        self.assertIn("remove_legacy_purchase_invoice_received_ecf_fields", patches)
        migration = (app_package / "patches" / "remove_legacy_purchase_invoice_received_ecf_fields.py").read_text(encoding="utf-8")
        self.assertIn("def execute()", migration)

    def test_purchase_invoice_queries_received_ecf_and_offers_print_after_acceptance(self):
        app_package = Path(__file__).resolve().parents[1] / "dgii_encf"
        module_package = app_package / "dgii_encf"
        purchase_script = (app_package / "public" / "js" / "purchase_invoice.js").read_text(encoding="utf-8")
        received_printing = (
            module_package / "doctype" / "ecf_document" / "printing.py"
        ).read_text(encoding="utf-8")

        self.assertIn("after_save(frm)", purchase_script)
        self.assertIn("query_received_ecf_status", purchase_script)
        self.assertIn('"Aceptado", "Aceptado condicional"', purchase_script)
        self.assertIn('format: "DGII e-CF recibido RI"', purchase_script)
        self.assertIn("dgii_ecf_status_checked_at", purchase_script)
        self.assertIn("No se pudo consultar el estado del e-CF del proveedor. La factura quedó guardada", purchase_script)
        self.assertIn('document.dgii_ecf_status not in {"Aceptado", "Aceptado condicional"}', received_printing)

    def test_purchase_invoice_ecf_options_follow_supplier_registration_status(self):
        app_package = Path(__file__).resolve().parents[1] / "dgii_encf"
        purchase_script = (app_package / "public" / "js" / "purchase_invoice.js").read_text(encoding="utf-8")
        purchase_controller = (
            app_package / "dgii_encf" / "doctype" / "ecf_document" / "purchase_invoice.py"
        ).read_text(encoding="utf-8")
        validation = (
            app_package / "dgii_encf" / "doctype" / "ecf_document" / "validation.py"
        ).read_text(encoding="utf-8")
        received_script = (app_package / "public" / "js" / "ecf_received_document.js").read_text(
            encoding="utf-8"
        )
        custom_fields = (app_package / "fixtures" / "custom_field.json").read_text(encoding="utf-8")

        self.assertIn('get_value("Supplier", supplier, "dgii_not_registered")', purchase_script)
        self.assertIn('PURCHASE_INVOICE_SUPPLIER_ECF_TYPES.filter((value) => value !== "34")', purchase_script)
        self.assertIn('const generatedTypeOptions = isReturn', purchase_script)
        self.assertNotIn('set_df_property("dgii_generate_ecf_type", "options", "")', purchase_script)
        self.assertIn('set_purchase_invoice_supplier_ecf_options(frm, false)', purchase_script)
        self.assertIn('!generatedTypeOptions.includes(generatedType)', purchase_script)
        self.assertIn("get_purchase_invoice_credit_note_context", purchase_script)
        self.assertIn("dgii_generated_modification_reason", purchase_script)
        self.assertIn("Preparar devolución de compra", received_script)
        self.assertIn("make_purchase_return_from_received_ecf", received_script)
        self.assertIn('"name": "Purchase Invoice-dgii_generated_modification_code"', custom_fields)
        self.assertIn('"name": "Purchase Invoice-dgii_generated_modification_reason"', custom_fields)
        self.assertIn("_validate_purchase_invoice_supplier_ecf_type_selection(invoice)", purchase_controller)
        self.assertIn("validate_purchase_invoice_generated_ecf_type", validation)
        self.assertIn("received_document", validation)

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

    def test_electronic_invoicing_toggle_keeps_erpnext_flow_and_preserves_issued_history(self):
        app_package = Path(__file__).resolve().parents[1] / "dgii_encf"
        module_package = app_package / "dgii_encf"
        settings = json.loads(
            (module_package / "doctype" / "ecf_settings" / "ecf_settings.json").read_text(encoding="utf-8")
        )
        settings_fields = {field["fieldname"]: field for field in settings["fields"]}
        toggle_field = settings_fields["electronic_invoicing_enabled"]
        self.assertEqual(toggle_field["fieldtype"], "Check")
        self.assertEqual(toggle_field["default"], "1")
        self.assertFalse(toggle_field.get("read_only", 0))

        settings_controller = (
            module_package / "doctype" / "ecf_settings" / "ecf_settings.py"
        ).read_text(encoding="utf-8")
        self.assertIn("def set_electronic_invoicing_status(settings_name, enabled):", settings_controller)
        self.assertIn("def _validate_electronic_invoicing_toggle(self):", settings_controller)
        self.assertIn("lock_electronic_invoicing_enabled(self.company)", settings_controller)
        feature_control = (module_package / "doctype" / "ecf_settings" / "feature_control.py").read_text(
            encoding="utf-8"
        )
        self.assertIn('"dgii_status": "Envío en curso"', feature_control)
        settings_script = (app_package / "public" / "js" / "ecf_settings.js").read_text(encoding="utf-8")
        self.assertIn("electronic_invoicing_enabled(frm)", settings_script)
        self.assertIn("frm.reload_doc()", settings_script)
        self.assertNotIn("Pausar facturación electrónica", settings_script)
        self.assertNotIn("Activar facturación electrónica", settings_script)
        self.assertIn("set_electronic_invoicing_status", settings_script)

        hooks_tree = ast.parse((app_package / "hooks.py").read_text(encoding="utf-8"))
        doc_events = next(
            ast.literal_eval(node.value)
            for node in hooks_tree.body
            if isinstance(node, ast.Assign)
            and any(isinstance(target, ast.Name) and target.id == "doc_events" for target in node.targets)
        )
        self.assertEqual(
            doc_events["Sales Invoice"]["on_trash"],
            "dgii_encf.dgii_encf.doctype.ecf_document.source_deletion.prevent_deleting_ecf_source",
        )
        self.assertEqual(
            doc_events["Purchase Invoice"]["on_trash"],
            "dgii_encf.dgii_encf.doctype.ecf_document.source_deletion.prevent_deleting_ecf_source",
        )
        source_deletion = (
            module_package / "doctype" / "ecf_document" / "source_deletion.py"
        ).read_text(encoding="utf-8")
        self.assertIn('frappe.db.exists("ECF Document", {source_field: doc.name})', source_deletion)
        self.assertIn('doc.get("dgii_received_document")', source_deletion)
        self.assertNotIn('if doc.doctype in {"Sales Invoice", "Purchase Invoice"}', source_deletion)
        ecf_document_controller = (
            module_package / "doctype" / "ecf_document" / "ecf_document.py"
        ).read_text(encoding="utf-8")
        self.assertIn("def on_trash(self):", ecf_document_controller)
        self.assertIn("lock_electronic_invoicing_enabled(document.company)", ecf_document_controller)

        sequence_controller = (
            module_package / "doctype" / "ecf_sequence" / "ecf_sequence.py"
        ).read_text(encoding="utf-8")
        self.assertIn("def on_trash(self):", sequence_controller)
        self.assertIn("lock_electronic_invoicing_enabled(source.company)", (
            module_package / "doctype" / "ecf_sequence" / "generation.py"
        ).read_text(encoding="utf-8"))

    def test_electronic_invoicing_toggle_cleans_up_without_promise_finally(self):
        app_package = Path(__file__).resolve().parents[1] / "dgii_encf"
        settings_script = (app_package / "public" / "js" / "ecf_settings.js").read_text(encoding="utf-8")

        self.assertNotIn(".finally(", settings_script)
        self.assertGreaterEqual(settings_script.count("frm._dgii_toggle_update_pending = false;"), 2)
        self.assertIn("return frm.set_value(\"electronic_invoicing_enabled\", previous)", settings_script)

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
            (app_package / "fixtures" / "print_format.json").read_text(encoding="utf-8")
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

        self.assertIn("Simular e-CF 31 de proveedor", settings_script)
        self.assertIn("simulate_test_ecf31", settings_controller)
        self.assertIn('if issuer_settings.environment != "TesteCF"', simulator)
        self.assertIn('if dgii_status not in {"Aceptado", "Aceptado condicional"}', simulator)
        self.assertIn("deliver_signed_ecf_to_local_receiver", simulator)
        self.assertIn('os.environ.get("DGII_TEST_RECEIVER_URL", "").strip()', simulator)
        self.assertIn('os.environ.get("DGII_TEST_RECEIVER_SITE", "").strip()', simulator)

    def test_app_does_not_bundle_docker_configuration_files(self):
        project_root = Path(__file__).resolve().parents[1]
        for filename in (".dockerignore", ".env.isolated.example", "Dockerfile", "compose.isolated.yaml"):
            with self.subTest(filename=filename):
                self.assertFalse((project_root / filename).exists())

    def test_inbound_services_use_frappe_renderer_and_auth_hook(self):
        app_package = Path(__file__).resolve().parents[1] / "dgii_encf"
        hooks = (app_package / "hooks.py").read_text(encoding="utf-8")
        self.assertIn("InboundServiceRenderer", hooks)
        self.assertIn("validate_inbound_auth_for_frappe", hooks)
        self.assertIn("ensure_app_configuration", hooks)
        inbound_api = app_package / "dgii_encf" / "inbound_api.py"
        self.assertTrue(inbound_api.is_file())
        inbound_api_source = inbound_api.read_text(encoding="utf-8")
        self.assertIn("self.build_response(", inbound_api_source)
        self.assertIn("response.get_data()", inbound_api_source)
        self.assertIn("http_status_code=response.status_code", inbound_api_source)
        self.assertIn("headers=self.headers", inbound_api_source)
        self.assertNotIn("ensure_inbound_service_user", inbound_api_source)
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

    def test_ecf_document_payload_becomes_immutable_after_generation(self):
        app_package = Path(__file__).resolve().parents[1] / "dgii_encf"
        module_package = app_package / "dgii_encf" / "doctype" / "ecf_document"
        controller = (module_package / "ecf_document.py").read_text(encoding="utf-8")
        form_script = (app_package / "public" / "js" / "ecf_document.js").read_text(
            encoding="utf-8"
        )
        doctype = json.loads((module_package / "ecf_document.json").read_text(encoding="utf-8"))
        fields = {field["fieldname"]: field for field in doctype["fields"]}
        controller_tree = ast.parse(controller)
        server_payload_fields = next(
            ast.literal_eval(node.value)
            for node in controller_tree.body
            if isinstance(node, ast.Assign)
            and any(
                isinstance(target, ast.Name)
                and target.id == "ECF_FISCAL_PAYLOAD_FIELDS"
                for target in node.targets
            )
        )
        client_payload_fields = {
            line.strip().rstrip(",").strip('"')
            for line in form_script.split("const IMMUTABLE_ECF_PAYLOAD_FIELDS = [", 1)[1]
            .split("];", 1)[0]
            .splitlines()
            if line.strip()
        }

        self.assertIn("self._validate_fiscal_payload_immutability(previous)", controller)
        self.assertIn('"generated_xml"', controller)
        self.assertIn('"anecf_signed_xml"', controller)
        self.assertIn("function lock_ecf_payload_fields(frm)", form_script)
        self.assertIn('frm.set_df_property(fieldname, "read_only", 1)', form_script)
        self.assertEqual(set(server_payload_fields), client_payload_fields)
        self.assertEqual(fields["signed_xml"]["read_only"], 1)
        for fieldname in (
            "company",
            "sales_invoice",
            "ecf_type",
            "encf",
            "issue_date",
            "grand_total",
            "generated_xml",
        ):
            with self.subTest(fieldname=fieldname):
                self.assertIn(f'"{fieldname}"', form_script)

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
        self.assertIn("is_signed_ecf_without_track", form_script)
        self.assertIn("elif document.signed_xml:", controller)
        self.assertIn("No encontrado", fields["dgii_status"]["options"])

    def test_outbound_ecf_submission_is_guarded_and_has_three_bulk_actions(self):
        app_package = Path(__file__).resolve().parents[1] / "dgii_encf"
        module_package = app_package / "dgii_encf"
        controller = (module_package / "doctype" / "ecf_document" / "ecf_document.py").read_text(
            encoding="utf-8"
        )
        ast.parse(controller)
        invoice_script = (app_package / "public/js/sales_invoice.js").read_text(encoding="utf-8")
        list_script = (app_package / "public/js/ecf_document_list.js").read_text(encoding="utf-8")
        doctype = json.loads(
            (module_package / "doctype" / "ecf_document" / "ecf_document.json").read_text(encoding="utf-8")
        )
        fields = {field["fieldname"]: field for field in doctype["fields"]}

        self.assertNotIn("Validar e-CF, firmar y enviar", invoice_script)
        self.assertNotIn("validate_sign_send_sales_invoice", controller)
        self.assertIn("_claim_ecf_submission", controller)
        self.assertIn("self.dgii_status = previous.dgii_status", controller)
        self.assertIn("is_definite_connection_failure", controller)
        self.assertIn("enqueue_bulk_ecf_action", controller)
        self.assertIn("frappe.enqueue", controller)
        self.assertIn("Fallo de red", fields["dgii_status"]["options"])
        self.assertIn("Envío en curso", fields["dgii_status"]["options"])
        for action in ("sign_and_send", "send_signed", "sign_only"):
            with self.subTest(action=action):
                self.assertIn(action, list_script)

    def test_sales_invoice_submission_signs_and_queues_ecf_and_offers_print_and_network_retry(self):
        app_package = Path(__file__).resolve().parents[1] / "dgii_encf"
        module_package = app_package / "dgii_encf"
        generation = (module_package / "doctype" / "ecf_sequence" / "generation.py").read_text(
            encoding="utf-8"
        )
        invoice_ecf = (module_package / "doctype" / "ecf_document" / "sales_invoice.py").read_text(
            encoding="utf-8"
        )
        controller = (module_package / "doctype" / "ecf_document" / "ecf_document.py").read_text(
            encoding="utf-8"
        )
        hooks = (app_package / "hooks.py").read_text(encoding="utf-8")
        invoice_script = (app_package / "public" / "js" / "sales_invoice.js").read_text(encoding="utf-8")
        print_formats = json.loads(
            (app_package / "fixtures" / "print_format.json").read_text(encoding="utf-8")
        )
        ecf_print_format = next(item for item in print_formats if item["name"] == "DGII e-CF RI")

        self.assertIn('"before_submit": "dgii_encf.dgii_encf.api.v1.prepare_sales_invoice_before_submit"', hooks)
        self.assertIn('"dgii_encf.dgii_encf.api.v1.reconcile_pos_sales_invoice_after_submit"', hooks)
        self.assertIn('"dgii_encf.dgii_encf.doctype.ecf_sequence.generation.generate_ecf_for_sales_invoice"', hooks)
        self.assertIn("apply_sales_invoice_ecf_44_exemption", hooks)
        self.assertIn("apply_sales_invoice_item_tax_defaults", hooks)
        self.assertIn("apply_sales_invoice_ecf_44_exemption", generation)
        self.assertIn("sign_ecf_xml(ecf_document_name)", generation)
        self.assertIn("enqueue_after_commit=True", generation)
        self.assertNotIn("\n            after_commit=True,", generation)
        self.assertIn("process_sales_invoice_ecf_submission", generation)
        self.assertIn("is_sales_invoice_auto_submission_ready", generation)
        self.assertIn("_validate_sales_invoice_note(invoice, ecf_type)", generation)
        self.assertIn('"modification_code": source.get("dgii_modification_code")', generation)
        self.assertIn('"modification_reason": source.get("dgii_modification_reason")', generation)
        self.assertIn('"modified_ecf_document": modified.name', generation)
        self.assertIn('query_status=lambda: query_dgii_status(name)', controller)
        self.assertIn("poll_dgii_status_until_terminal", controller)
        self.assertIn("poll_pending_sales_invoice_ecf_statuses", controller)
        self.assertIn("process_pending_ecf_submission_retries", controller)
        self.assertIn("query_reception_availability", controller)
        self.assertIn("submission_retry_backoff_minutes", controller)
        self.assertIn("submission_recovery_checkpoint", controller)
        self.assertIn("validate_submission_payload_hash", controller)
        self.assertIn("process_pending_status_checks", controller)
        self.assertIn('"track_id": ["is", "set"]', controller)
        self.assertIn("status_check_backoff_minutes", controller)
        self.assertIn('"status_check_attempts": 0', controller)
        self.assertIn('"next_status_check_at": next_check', controller)
        ecf_document = json.loads(
            (module_package / "doctype" / "ecf_document" / "ecf_document.json").read_text(
                encoding="utf-8"
            )
        )
        ecf_document_fields = {field["fieldname"]: field for field in ecf_document["fields"]}
        self.assertEqual(ecf_document_fields["status_check_attempts"]["fieldtype"], "Int")
        self.assertEqual(ecf_document_fields["next_status_check_at"]["fieldtype"], "Datetime")
        self.assertEqual(ecf_document_fields["submission_retry_attempts"]["fieldtype"], "Int")
        self.assertEqual(ecf_document_fields["next_submission_retry_at"]["fieldtype"], "Datetime")
        self.assertEqual(ecf_document_fields["submission_idempotency_key"]["hidden"], 1)
        self.assertEqual(ecf_document_fields["submission_payload_hash"]["hidden"], 1)
        self.assertIn('"*/1 * * * *"', hooks)
        self.assertIn("poll_pending_sales_invoice_ecf_statuses", hooks)
        self.assertIn("is_manual_invoice_retry_allowed(document.dgii_status)", invoice_ecf)
        self.assertIn('document.dgii_status in {"Aceptado", "Aceptado condicional"}', invoice_ecf)
        self.assertIn('document.pop("signed_xml", None)', invoice_ecf)
        self.assertIn("enqueue_after_commit=True", invoice_ecf)
        self.assertNotIn("\n        after_commit=True,", invoice_ecf)
        self.assertIn("get_sales_invoice_ecf_print_html", invoice_script)
        self.assertIn("retry_sales_invoice_ecf", invoice_script)
        self.assertIn("pendingStatuses", invoice_script)
        self.assertIn("Date.now() - startedAt < 1800000", invoice_script)
        self.assertIn("setTimeout(pollStatus, 10000)", invoice_script)
        self.assertIn("populate_modified_ecf_from_return_against", invoice_script)
        self.assertIn("dgii_modification_code", invoice_script)
        self.assertEqual(ecf_print_format["doc_type"], "ECF Document")
        self.assertIn("ecf_print_html(doc.name)", ecf_print_format["html"])

    def test_purchase_invoice_submission_and_source_print_use_guarded_ecf_flow(self):
        app_package = Path(__file__).resolve().parents[1] / "dgii_encf"
        module_package = app_package / "dgii_encf"
        generation = (module_package / "doctype" / "ecf_sequence" / "generation.py").read_text(
            encoding="utf-8"
        )
        purchase_controller = (
            module_package / "doctype" / "ecf_document" / "purchase_invoice.py"
        ).read_text(encoding="utf-8")
        purchase_script = (app_package / "public" / "js" / "purchase_invoice.js").read_text(
            encoding="utf-8"
        )
        sales_script = (app_package / "public" / "js" / "sales_invoice.js").read_text(
            encoding="utf-8"
        )
        hooks = (app_package / "hooks.py").read_text(encoding="utf-8")

        ast.parse(generation)
        ast.parse(purchase_controller)
        self.assertIn('"on_submit": "dgii_encf.dgii_encf.doctype.ecf_sequence.generation.generate_ecf_for_purchase_invoice"', hooks)
        self.assertIn('allowed_types={"34", "41", "47"}', generation)
        self.assertIn("is_purchase_invoice_auto_submission_ready", generation)
        self.assertIn("process_purchase_invoice_ecf_submission", generation)
        self.assertIn('"purchase_invoice": invoice.name', purchase_controller)
        self.assertIn('document.dgii_status in {"Aceptado", "Aceptado condicional"}', purchase_controller)
        self.assertIn("get_purchase_invoice_ecf_state", purchase_script)
        self.assertIn("get_purchase_invoice_ecf_print_html", purchase_script)
        self.assertIn("open_purchase_invoice_ecf_print", purchase_script)
        self.assertIn('__("Estado DGII: {0}"', purchase_script)
        self.assertIn('__("Estado DGII: {0}"', sales_script)

        custom_fields = json.loads(
            (app_package / "fixtures" / "custom_field.json").read_text(encoding="utf-8")
        )
        fields_by_name = {field["name"]: field for field in custom_fields}
        tax_code_options = [
            option
            for option in fields_by_name["Sales Taxes and Charges-dgii_additional_tax_code"]["options"].splitlines()
            if option
        ]
        self.assertEqual(len(tax_code_options), 39)
        self.assertEqual(
            [option[:3] for option in tax_code_options],
            [f"{code:03d}" for code in range(1, 40)],
        )
        self.assertTrue(all(" - " in option for option in tax_code_options))
        self.assertTrue(tax_code_options[0].startswith("001 - Propina legal (10%)"))
        self.assertTrue(tax_code_options[3].startswith("004 - ISC: servicios de telecomunicaciones (10%)"))
        self.assertTrue(tax_code_options[5].startswith("006 - ISC específico: cerveza"))
        self.assertTrue(tax_code_options[-1].startswith("039 - ISC ad valorem: demás cigarrillos"))
        self.assertEqual(
            fields_by_name["Purchase Taxes and Charges-dgii_additional_tax_code"]["options"],
            fields_by_name["Sales Taxes and Charges-dgii_additional_tax_code"]["options"],
        )
        for fieldname in (
            "Sales Taxes and Charges-dgii_withholding_type",
            "Purchase Taxes and Charges-dgii_withholding_type",
        ):
            withholding_field = fields_by_name[fieldname]
            self.assertEqual(withholding_field["options"], "\nITBIS\nISR")
            self.assertEqual(withholding_field["depends_on"], "eval:doc.is_tax_withholding_account")
        for fieldname in (
            "dgii_modified_ecf_document",
            "dgii_modification_code",
            "dgii_modification_reason",
        ):
            with self.subTest(fieldname=fieldname):
                self.assertIn(f"Sales Invoice-{fieldname}", fields_by_name)
                self.assertIn(f"Sales Invoice-{fieldname}", hooks)
                expected_depends_on = "eval:['33', '34'].includes(doc.dgii_ecf_type)"
                if fieldname == "dgii_modified_ecf_document":
                    expected_depends_on = (
                        "eval:['33', '34'].includes(doc.dgii_ecf_type) && "
                        "!(doc.dgii_ecf_type == '34' && doc.dgii_607_modified_ncf)"
                    )
                self.assertEqual(
                    fields_by_name[f"Sales Invoice-{fieldname}"]["depends_on"],
                    expected_depends_on,
                )

        for fieldname in (
            "Sales Taxes and Charges-dgii_additional_tax_code",
            "Purchase Taxes and Charges-dgii_additional_tax_code",
            "Sales Taxes and Charges-dgii_withholding_type",
            "Purchase Taxes and Charges-dgii_withholding_type",
            "Sales Invoice Item-dgii_reference_quantity",
            "Sales Invoice Item-dgii_reference_unit",
            "Sales Invoice Item-dgii_subquantity",
            "Sales Invoice Item-dgii_subquantity_unit",
            "Sales Invoice Item-dgii_alcohol_degrees",
            "Sales Invoice Item-dgii_reference_unit_price",
            "Purchase Invoice Item-dgii_reference_quantity",
            "Purchase Invoice Item-dgii_reference_unit",
            "Purchase Invoice Item-dgii_subquantity",
            "Purchase Invoice Item-dgii_subquantity_unit",
            "Purchase Invoice Item-dgii_alcohol_degrees",
            "Purchase Invoice Item-dgii_reference_unit_price",
        ):
            with self.subTest(fieldname=fieldname):
                self.assertIn(fieldname, fields_by_name)
                self.assertIn(fieldname, hooks)

    def test_dgii_recipient_directory_and_delivery_are_official_and_fail_closed(self):
        app_package = Path(__file__).resolve().parents[1] / "dgii_encf"
        module_package = app_package / "dgii_encf"
        issuer_doctype = json.loads(
            (module_package / "doctype" / "dgii_electronic_issuer" / "dgii_electronic_issuer.json").read_text(
                encoding="utf-8"
            )
        )
        ecf_document = json.loads(
            (module_package / "doctype" / "ecf_document" / "ecf_document.json").read_text(
                encoding="utf-8"
            )
        )
        directory = (module_package / "doctype" / "ecf_document" / "recipient_directory.py").read_text(
            encoding="utf-8"
        )
        client = (module_package / "doctype" / "ecf_document" / "dgii_client.py").read_text(
            encoding="utf-8"
        )
        delivery = (module_package / "doctype" / "ecf_document" / "recipient_delivery.py").read_text(
            encoding="utf-8"
        )
        printing = (module_package / "doctype" / "ecf_document" / "printing.py").read_text(
            encoding="utf-8"
        )
        invoice_controller = (module_package / "doctype" / "ecf_document" / "sales_invoice.py").read_text(
            encoding="utf-8"
        )
        invoice_script = (app_package / "public" / "js" / "sales_invoice.js").read_text(
            encoding="utf-8"
        )
        issuer_fields = {field["fieldname"]: field for field in issuer_doctype["fields"]}
        ecf_fields = {field["fieldname"]: field for field in ecf_document["fields"]}

        self.assertEqual(issuer_doctype["autoname"], "field:directory_key")
        self.assertEqual(issuer_doctype["module"], "dgii_encf")
        for fieldname in (
            "environment",
            "rnc",
            "legal_name",
            "reception_url",
            "commercial_approval_url",
            "authentication_url",
            "directory_checked_at",
        ):
            self.assertIn(fieldname, issuer_fields)
            self.assertTrue(issuer_fields[fieldname]["read_only"])

        self.assertIn('"TesteCF": "https://ecf.dgii.gov.do/testecf/consultadirectorio"', directory)
        self.assertIn('"eCF": "https://ecf.dgii.gov.do/eCF/ConsultaDirectorio"', directory)
        self.assertNotIn('"CerteCF":', directory)
        self.assertIn("/api/Consultas/ObtenerDirectorioPorRnc", directory)
        self.assertIn('params={"RNC": rnc}', client)
        self.assertIn("response.status_code == 204", client)
        self.assertIn("normalize_directory_entry(payload, rnc)", client)
        self.assertIn('"recipient_directory_status"', delivery)
        self.assertIn('"buyer_delivery_status"', delivery)
        self.assertIn('"Envío incierto"', delivery)
        self.assertIn("enqueue_after_commit=True", delivery)
        self.assertIn("on_delivery_start=mark_recipient_request_started", delivery)
        self.assertIn("recipient_acknowledgement_file", ecf_fields)
        self.assertEqual(ecf_fields["recipient_directory_entry"]["options"], "DGII Electronic Issuer")
        self.assertNotIn("recipient_directory_status", printing)
        self.assertNotIn("recipient_directory_status", invoice_controller)
        self.assertIn("accepted_printable", invoice_controller)
        self.assertIn("is_contingency_ri_allowed", invoice_controller)
        self.assertIn("is_deferred_submission_ri_allowed", invoice_controller)
        self.assertIn("retry_sales_invoice_recipient_delivery", invoice_script)
        self.assertIn("invoice.check_permission(\"write\")", invoice_controller)
        self.assertIn("Encontrado", ecf_fields["recipient_directory_status"]["options"])
        self.assertIn("Pendiente", ecf_fields["buyer_delivery_status"]["options"])

    def test_technical_contingency_replacements_are_audited_and_not_delivered_to_buyers(self):
        app_package = Path(__file__).resolve().parents[1] / "dgii_encf"
        module_package = app_package / "dgii_encf"
        contingency = json.loads(
            (module_package / "doctype/ecf_technical_contingency/ecf_technical_contingency.json").read_text(
                encoding="utf-8"
            )
        )
        contingency_receipt = json.loads(
            (module_package / "doctype/ecf_contingency_receipt/ecf_contingency_receipt.json").read_text(
                encoding="utf-8"
            )
        )
        ecf_document = json.loads(
            (module_package / "doctype/ecf_document/ecf_document.json").read_text(encoding="utf-8")
        )
        custom_fields = json.loads((app_package / "fixtures/custom_field.json").read_text(encoding="utf-8"))
        fields_by_name = {field["name"]: field for field in custom_fields}
        generation = (module_package / "doctype/ecf_sequence/generation.py").read_text(encoding="utf-8")
        delivery = (module_package / "doctype/ecf_document/recipient_delivery.py").read_text(encoding="utf-8")
        sales_invoice = (module_package / "doctype/ecf_document/sales_invoice.py").read_text(encoding="utf-8")
        printing = (module_package / "doctype/ecf_document/printing.py").read_text(encoding="utf-8")

        self.assertEqual(contingency["name"], "ECF Technical Contingency")
        self.assertEqual(contingency_receipt["name"], "ECF Contingency Receipt")
        self.assertEqual(contingency_receipt["istable"], 1)
        contingency_fields = {field["fieldname"] for field in contingency["fields"]}
        self.assertTrue(
            {
                "ofv_entry_date",
                "ofv_entry_reference",
                "ofv_exit_date",
                "ofv_exit_reference",
                "contingency_deadline",
                "replacement_deadline",
                "receipts",
            }.issubset(contingency_fields)
        )
        for fieldname in (
            "Sales Invoice-dgii_contingency_replacement",
            "Sales Invoice-dgii_contingency_record",
            "Sales Invoice-dgii_contingency_receipt_number",
        ):
            self.assertIn(fieldname, fields_by_name)
        ecf_fields = {field["fieldname"]: field for field in ecf_document["fields"]}
        self.assertIn("No requerida: reemplazo de contingencia", ecf_fields["buyer_delivery_status"]["options"])
        self.assertIn("_record_contingency_replacement", generation)
        self.assertIn("validate_replacement_context", generation)
        self.assertIn("is_contingency_replacement", delivery)
        self.assertIn("El e-CF de reemplazo por contingencia se envía únicamente a DGII", delivery)
        self.assertIn("is_contingency_replacement", sales_invoice)
        self.assertIn("is_contingency_replacement", printing)

    def test_confirmed_network_failure_retry_uses_the_controlled_recovery_queue(self):
        app_package = Path(__file__).resolve().parents[1] / "dgii_encf"
        module_package = app_package / "dgii_encf"
        ecf_document = (module_package / "doctype" / "ecf_document" / "ecf_document.py").read_text(
            encoding="utf-8"
        )
        invoice_controller = (module_package / "doctype" / "ecf_document" / "sales_invoice.py").read_text(
            encoding="utf-8"
        )
        form_script = (app_package / "public" / "js" / "ecf_document.js").read_text(encoding="utf-8")

        self.assertIn('if document.dgii_status == "Fallo de red" and not recovery_retry:', ecf_document)
        self.assertIn('"next_submission_retry_at": ["<=", now]', ecf_document)
        self.assertIn("query_reception_availability", ecf_document)
        self.assertIn("process_pending_ecf_submission_retries", invoice_controller)
        self.assertIn('frm.doc.dgii_status === "Fallo de red" && frm.doc.dgii_environment === "eCF"', form_script)
        self.assertIn('if (frm.doc.signed_xml && frm.doc.dgii_status === "No enviado")', form_script)
        self.assertIn('"buyer_delivery_status"', ecf_document)
        self.assertIn('current.buyer_delivery_status not in {None, "", "No evaluado"}', ecf_document)
        self.assertIn("Hay una solicitud ANECF pendiente o incierta", ecf_document)

    def test_authorized_deferred_submission_is_configured_end_to_end(self):
        app_package = Path(__file__).resolve().parents[1] / "dgii_encf"
        module_package = app_package / "dgii_encf"
        settings_schema = json.loads(
            (module_package / "doctype" / "ecf_settings" / "ecf_settings.json").read_text(
                encoding="utf-8"
            )
        )
        document_schema = json.loads(
            (module_package / "doctype" / "ecf_document" / "ecf_document.json").read_text(
                encoding="utf-8"
            )
        )
        custom_fields = json.loads((app_package / "fixtures" / "custom_field.json").read_text(encoding="utf-8"))
        hooks = (app_package / "hooks.py").read_text(encoding="utf-8")
        generation = (module_package / "doctype" / "ecf_sequence" / "generation.py").read_text(
            encoding="utf-8"
        )
        invoice_script = (app_package / "public" / "js" / "sales_invoice.js").read_text(
            encoding="utf-8"
        )
        printing = (module_package / "doctype" / "ecf_document" / "printing.py").read_text(
            encoding="utf-8"
        )
        settings_fields = {field["fieldname"]: field for field in settings_schema["fields"]}
        document_fields = {field["fieldname"]: field for field in document_schema["fields"]}
        invoice_fields = {field["fieldname"] for field in custom_fields if field["dt"] == "Sales Invoice"}

        self.assertEqual(settings_fields["dgii_deferred_submission_authorized"]["fieldtype"], "Check")
        self.assertEqual(settings_fields["dgii_deferred_submission_deadline_hours"]["options"], "24\n96")
        self.assertIn("dgii_deferred_submission", invoice_fields)
        self.assertIn("deferred_submission_deadline_at", document_fields)
        self.assertIn("deferred_submission_deadline_status", document_fields)
        self.assertIn("deferred_submission=deferred_submission", generation)
        self.assertIn('"dgii_deferred_submission"', invoice_script)
        self.assertIn("update_deferred_submission_deadlines", hooks)
        self.assertIn("deferred_submission_deadline_hours", printing)

    def test_production_signing_requires_explicit_dgii_certificate_confirmation(self):
        app_package = Path(__file__).resolve().parents[1] / "dgii_encf"
        module_package = app_package / "dgii_encf"
        settings_schema = json.loads(
            (module_package / "doctype" / "ecf_settings" / "ecf_settings.json").read_text(
                encoding="utf-8"
            )
        )
        settings_controller = (module_package / "doctype" / "ecf_settings" / "ecf_settings.py").read_text(
            encoding="utf-8"
        )
        settings_script = (app_package / "public" / "js" / "ecf_settings.js").read_text(encoding="utf-8")
        ecf_document = (module_package / "doctype" / "ecf_document" / "ecf_document.py").read_text(
            encoding="utf-8"
        )
        settings_fields = {field["fieldname"]: field for field in settings_schema["fields"]}

        confirmation = settings_fields["dgii_certificate_authorization_confirmed"]
        fingerprint = settings_fields["dgii_certificate_authorization_fingerprint"]
        self.assertEqual(confirmation["fieldtype"], "Check")
        self.assertEqual(confirmation["depends_on"], "eval:doc.environment == 'eCF'")
        self.assertIn("no puede consultar el registro de representantes", confirmation["description"])
        self.assertIn("invalida si cambia la empresa, su RNC o el certificado", confirmation["description"])
        self.assertTrue(fingerprint["hidden"])
        self.assertTrue(fingerprint["read_only"])
        self.assertIn('self.environment == "eCF"', settings_controller)
        self.assertIn("_validate_production_certificate_authorization(previous)", settings_controller)
        self.assertIn("production_certificate_authorization_fingerprint(self)", settings_controller)
        self.assertIn('frm.set_value("dgii_certificate_authorization_confirmed", 0)', settings_script)
        self.assertIn("certificate_file(frm)", settings_script)
        self.assertIn("_assert_production_certificate_authorization(settings)", ecf_document)
        self.assertIn("production_certificate_authorization_fingerprint(settings)", ecf_document)

    def test_unused_sequence_anecf_is_registered_and_blocks_reserved_range(self):
        app_package = Path(__file__).resolve().parents[1] / "dgii_encf"
        module_package = app_package / "dgii_encf"
        hooks = (app_package / "hooks.py").read_text(encoding="utf-8")
        sequence_schema = json.loads(
            (module_package / "doctype" / "ecf_sequence" / "ecf_sequence.json").read_text(
                encoding="utf-8"
            )
        )
        sequence_controller = (module_package / "doctype" / "ecf_sequence" / "ecf_sequence.py").read_text(
            encoding="utf-8"
        )
        sequence_generation = (module_package / "doctype" / "ecf_sequence" / "generation.py").read_text(
            encoding="utf-8"
        )
        ecf_document = (module_package / "doctype" / "ecf_document" / "ecf_document.py").read_text(
            encoding="utf-8"
        )
        form_script = (app_package / "public" / "js" / "ecf_sequence.js").read_text(encoding="utf-8")
        fields = {field["fieldname"]: field for field in sequence_schema["fields"]}

        self.assertIn('"ECF Sequence": "public/js/ecf_sequence.js"', hooks)
        self.assertTrue(fields["anecf_status"]["read_only"])
        self.assertTrue(fields["anecf_signed_xml"]["hidden"])
        self.assertIn('SELECT name FROM `tabECF Sequence` WHERE name = %s FOR UPDATE', ecf_document)
        self.assertIn('"disabled": 1', ecf_document)
        self.assertIn('"anecf_status": "Anulando"', ecf_document)
        self.assertIn('"next_number", "last_number", "disabled", "anecf_status"', ecf_document)
        self.assertIn("cancel_unused_ecf_sequence", form_script)
        self.assertIn("disabled = 0", sequence_generation)
        self.assertIn("No se puede cambiar una secuencia con una solicitud ANECF", sequence_controller)

    def test_minor_expense_posts_and_cancels_linked_journal_entry(self):
        app_package = Path(__file__).resolve().parents[1] / "dgii_encf"
        module_package = app_package / "dgii_encf"
        hooks = (app_package / "hooks.py").read_text(encoding="utf-8")
        accounting = (module_package / "doctype" / "ecf_minor_expense" / "accounting.py").read_text(
            encoding="utf-8"
        )
        parent = json.loads(
            (module_package / "doctype" / "ecf_minor_expense" / "ecf_minor_expense.json").read_text(
                encoding="utf-8"
            )
        )
        item = json.loads(
            (module_package / "doctype" / "ecf_minor_expense_item" / "ecf_minor_expense_item.json").read_text(
                encoding="utf-8"
            )
        )
        form_script = (app_package / "public" / "js" / "ecf_minor_expense.js").read_text(
            encoding="utf-8"
        )
        parent_fields = {field["fieldname"]: field for field in parent["fields"]}
        item_fields = {field["fieldname"]: field for field in item["fields"]}

        self.assertIn('"before_submit": "dgii_encf.dgii_encf.doctype.ecf_minor_expense.accounting.validate_minor_expense_accounting"', hooks)
        self.assertIn('"on_cancel": "dgii_encf.dgii_encf.doctype.ecf_minor_expense.accounting.cancel_minor_expense_journal_entry"', hooks)
        self.assertIn("post_minor_expense_journal_entry", hooks)
        self.assertIn("generate_ecf_for_minor_expense", hooks)
        self.assertLess(hooks.index("post_minor_expense_journal_entry"), hooks.index("generate_ecf_for_minor_expense"))
        self.assertIn("journal_entry.submit()", accounting)
        self.assertIn("journal_entry.cancel()", accounting)
        self.assertIn("payment_account", parent_fields)
        self.assertEqual(parent_fields["journal_entry"]["options"], "Journal Entry")
        self.assertEqual(item_fields["expense_account"]["options"], "Account")
        self.assertEqual(item_fields["cost_center"]["options"], "Cost Center")
        self.assertIn("root_type: \"Expense\"", form_script)


if __name__ == "__main__":
    unittest.main()