app_name = "dgii_encf"
app_title = "Facturación Electrónica"
app_publisher = "DGII e-CF contributors"
app_description = "Gestión de comprobantes fiscales electrónicos de República Dominicana"
app_email = ""
app_license = "MIT"

required_apps = ["erpnext"]

add_to_apps_screen = [
    {
        "name": "dgii_encf",
        "logo": "/assets/dgii_encf/images/dgii-encf.svg",
        "title": "Facturación Electrónica",
        "route": "/desk/dgii_encf/ecf-settings/view/list",
        "sequence_id": 10,
    }
]

page_renderer = "dgii_encf.dgii_encf.inbound_api.InboundServiceRenderer"
auth_hooks = ["dgii_encf.dgii_encf.inbound_api.validate_inbound_auth_for_frappe"]
after_install = [
    "dgii_encf.dgii_encf.inbound_api.ensure_app_configuration",
    "dgii_encf.installation.remove_legacy_inbound_service_user",
    "dgii_encf.dgii_fiscal_reports.ir1_catalog.sync_ir1_catalog_lines",
    "dgii_encf.dgii_fiscal_reports.ir1_catalog.verify_ir1_catalog_lines",
    "dgii_encf.dgii_fiscal_reports.ir2_catalog.sync_ir2_catalog_lines",
    "dgii_encf.dgii_fiscal_reports.ir2_catalog.verify_ir2_catalog_lines",
]
after_migrate = [
    "dgii_encf.dgii_encf.inbound_api.ensure_app_configuration",
    "dgii_encf.installation.remove_legacy_inbound_service_user",
    "dgii_encf.installation.schedule_legacy_payment_classification_cleanup",
    "dgii_encf.installation.backfill_ecf_type_descriptions",
    "dgii_encf.installation.backfill_ecf_retry_escalations",
    "dgii_encf.dgii_fiscal_reports.ir1_catalog.sync_ir1_catalog_lines",
    "dgii_encf.dgii_fiscal_reports.ir1_catalog.verify_ir1_catalog_lines",
    "dgii_encf.dgii_fiscal_reports.ir2_catalog.sync_ir2_catalog_lines",
    "dgii_encf.dgii_fiscal_reports.ir2_catalog.verify_ir2_catalog_lines",
]
after_sync = "dgii_encf.installation.verify_app_installation"
before_uninstall = "dgii_encf.installation.capture_uninstall_cleanup_state"
after_uninstall = "dgii_encf.installation.cleanup_uninstalled_app_residuals"
jinja = {
    "methods": [
        "dgii_encf.dgii_encf.doctype.ecf_document.printing.ecf_print_html",
        "dgii_encf.dgii_encf.doctype.ecf_document.printing.ecf_invoice_print_html",
        "dgii_encf.dgii_encf.doctype.ecf_document.printing.ecf_note_print_html",
        "dgii_encf.dgii_encf.doctype.ecf_document.printing.ecf_deferred_submission_print_html",
        "dgii_encf.dgii_encf.doctype.ecf_document.printing.ecf_received_print_html",
        "dgii_encf.dgii_fiscal_reports.doctype.dgii_fiscal_report_ir17.dgii_fiscal_report_ir17.ir17_workpaper_print_html",
        "dgii_encf.dgii_fiscal_reports.doctype.dgii_ir1_workpaper.dgii_ir1_workpaper.ir1_workpaper_print_html",
    ],
}

app_include_js = [
    "/assets/dgii_encf/js/ecf_type_labels.js",
    "/assets/dgii_encf/js/ecf_sequence_list.js",
    "/assets/dgii_encf/js/dgii_taxpayer_lookup.js",
    "/assets/dgii_encf/js/auto_print_after_submit.js",
]

doctype_js = {
    "ECF Document": "public/js/ecf_document.js",
    "ECF Deferred Submission": "public/js/ecf_deferred_submission.js",
    "ECF Sequence": "public/js/ecf_sequence.js",
    "ECF Received Document": "public/js/ecf_received_document.js",
    "ECF Settings": "public/js/ecf_settings.js",
    "ECF Technical Contingency": "public/js/ecf_technical_contingency.js",
    "Item Tax Template": "public/js/item_tax_template.js",
    "Sales Invoice": "public/js/sales_invoice.js",
    "Purchase Invoice": "public/js/purchase_invoice.js",
    "Supplier": "public/js/supplier.js",
    "DGII Taxpayer Directory": "public/js/dgii_taxpayer_directory.js",
    "ECF Minor Expense": "public/js/ecf_minor_expense.js",
    "DGII Fiscal Report 606": "public/js/dgii_fiscal_report_606.js",
    "DGII Fiscal Report 607": "public/js/dgii_fiscal_report_607.js",
    "DGII Fiscal Report IR17": "public/js/dgii_fiscal_report_ir17.js",
    "DGII IR1 Account Mapping": "public/js/dgii_ir1_account_mapping.js",
    "DGII IR2 Account Mapping": "public/js/dgii_ir2_account_mapping.js",
    "DGII IR2 Workpaper": "public/js/dgii_ir2_workpaper.js",
    "DGII IR1 Workpaper": "public/js/dgii_ir1_workpaper.js",
    "Account": "public/js/account_ir2_mapping.js",
}

doctype_list_js = {
    "ECF Document": "public/js/ecf_document_list.js",
    "ECF Settings": "public/js/ecf_settings_list.js",
    "DGII Fiscal Report 606": "public/js/dgii_fiscal_report_606_list.js",
    "DGII Fiscal Report 607": "public/js/dgii_fiscal_report_607_list.js",
}

doc_events = {
	"Dunning Type": {
		"validate": "dgii_encf.dgii_encf.dunning_integration.validate_dunning_type_debit_note_configuration",
	},
	"Dunning": {
		"validate": "dgii_encf.dgii_encf.dunning_integration.validate_dunning_debit_note_status",
		"on_submit": "dgii_encf.dgii_encf.dunning_integration.create_dunning_debit_note",
		"before_cancel": "dgii_encf.dgii_encf.dunning_integration.prevent_cancelling_dunning_with_submitted_debit_note",
	},
	"Account": {
        "validate": "dgii_encf.dgii_fiscal_reports.account_mapping.validate_account_ir2_mapping",
        "on_update": "dgii_encf.dgii_fiscal_reports.account_mapping.sync_account_ir1_mapping",
    },
    "Item": {
        "before_validate": "dgii_encf.dgii_encf.doctype.ecf_sequence.tax_integration.ensure_default_item_tax_templates_for_item",
    },
    "Sales Invoice": {
        "before_validate": [
            "dgii_encf.dgii_encf.doctype.ecf_sequence.generation.apply_sales_invoice_ecf_type_defaults",
            "dgii_encf.dgii_encf.doctype.ecf_document.credit_note_utils.normalize_credit_note_item_quantities",
            "dgii_encf.dgii_encf.doctype.ecf_sequence.generation.apply_sales_invoice_ecf_44_exemption",
            "dgii_encf.dgii_encf.doctype.ecf_sequence.tax_integration.apply_sales_invoice_item_tax_defaults",
            "dgii_encf.dgii_fiscal_reports.payment_entries.prepare_sales_invoice_payment_classifications",
        ],
        "validate": "dgii_encf.dgii_encf.doctype.ecf_sequence.generation.validate_sales_invoice_ecf",
        "before_submit": "dgii_encf.dgii_encf.api.v1.prepare_sales_invoice_before_submit",
        "on_update_after_submit": "dgii_encf.dgii_encf.dunning_integration.update_linked_dunning_after_debit_note",
        "on_submit": [
            "dgii_encf.dgii_encf.api.v1.reconcile_pos_sales_invoice_after_submit",
            "dgii_encf.dgii_encf.doctype.ecf_sequence.generation.generate_ecf_for_sales_invoice",
        ],
        "before_cancel": "dgii_encf.dgii_encf.doctype.ecf_document.sales_invoice_cancellation.prevent_unsafe_ecf_cancellation",
        "on_cancel": "dgii_encf.dgii_encf.doctype.ecf_document.sales_invoice_cancellation.create_ecf_cancellation_followup",
        "on_trash": "dgii_encf.dgii_encf.doctype.ecf_document.source_deletion.prevent_deleting_ecf_source",
    },
    "ECF Document": {
        "before_validate": "dgii_encf.dgii_encf.api.v1.prepare_ecf_note_document",
    },
    "Purchase Invoice": {
        "before_validate": "dgii_encf.dgii_fiscal_reports.purchase_invoice.apply_purchase_invoice_606_defaults",
        "validate": [
            "dgii_encf.dgii_encf.doctype.ecf_document.purchase_invoice.validate_purchase_invoice_ecf",
            "dgii_encf.dgii_fiscal_reports.purchase_invoice.apply_purchase_invoice_606_amount_defaults",
        ],
        "before_submit": "dgii_encf.dgii_encf.doctype.ecf_document.purchase_invoice.validate_purchase_invoice_ecf_before_submit",
        "on_update": "dgii_encf.dgii_encf.doctype.ecf_document.purchase_invoice.link_received_purchase_invoice",
        "on_cancel": "dgii_encf.dgii_encf.doctype.ecf_document.purchase_invoice.unlink_received_purchase_invoice",
        "on_submit": "dgii_encf.dgii_encf.doctype.ecf_sequence.generation.generate_ecf_for_purchase_invoice",
        "on_trash": "dgii_encf.dgii_encf.doctype.ecf_document.source_deletion.prevent_deleting_ecf_source",
    },
    "Payment Entry": {
        "before_validate": "dgii_encf.dgii_fiscal_reports.payment_withholding.prepare_payment_entry_withholdings",
        "validate": [
            "dgii_encf.dgii_fiscal_reports.payment_entries.validate_payment_entry_dgii_method",
            "dgii_encf.dgii_fiscal_reports.payment_entries.validate_payment_entry_ir17_references",
            "dgii_encf.dgii_fiscal_reports.payment_entries.validate_payment_entry_607_withholdings",
            "dgii_encf.dgii_fiscal_reports.payment_withholding.validate_construction_payment_entry",
        ],
        "on_submit": "dgii_encf.dgii_encf.dunning_integration.update_linked_dunnings_after_payment",
        "on_cancel": "dgii_encf.dgii_encf.dunning_integration.update_linked_dunnings_after_payment",
    },
    "Mode of Payment": {
        "on_update": "dgii_encf.installation.sync_legacy_mode_of_payment_classification",
    },
    "ECF Minor Expense": {
        "before_submit": "dgii_encf.dgii_encf.doctype.ecf_minor_expense.accounting.validate_minor_expense_accounting",
        "on_submit": [
            "dgii_encf.dgii_encf.doctype.ecf_minor_expense.accounting.post_minor_expense_journal_entry",
            "dgii_encf.dgii_encf.doctype.ecf_sequence.generation.generate_ecf_for_minor_expense",
        ],
        "on_cancel": "dgii_encf.dgii_encf.doctype.ecf_minor_expense.accounting.cancel_minor_expense_journal_entry",
        "on_trash": "dgii_encf.dgii_encf.doctype.ecf_document.source_deletion.prevent_deleting_ecf_source",
	},
}

extend_doctype_class = {
    "Dunning": ["dgii_encf.dgii_encf.dunning_integration.DunningDebitNoteMixin"],
}

override_whitelisted_methods = {
    "erpnext.accounts.doctype.payment_entry.payment_entry.get_payment_entry": (
        "dgii_encf.dgii_encf.dunning_integration.get_payment_entry"
    ),
    "frappe.utils.print_format.download_pdf": "dgii_encf.dgii_encf.pdf_download.download_pdf",
}

scheduler_events = {
    "hourly": [
        "dgii_encf.dgii_encf.doctype.dgii_taxpayer_directory.dgii_taxpayer_directory.schedule_automatic_directory_update",
        "dgii_encf.dgii_encf.doctype.dgii_taxpayer_directory.dgii_taxpayer_directory.cleanup_expired_large_directory_uploads",
    ],
    "cron": {
        "*/1 * * * *": [
            "dgii_encf.dgii_encf.doctype.ecf_document.ecf_document.poll_pending_sales_invoice_ecf_statuses",
            "dgii_encf.dgii_encf.doctype.ecf_document.ecf_document.process_pending_ecf_submission_retries",
            "dgii_encf.dgii_encf.doctype.ecf_document.ecf_document.update_deferred_submission_deadlines",
        ],
    },
}

fixtures = [
    {
        "dt": "Custom Field",
        "filters": [
            [
                "name",
                "in",
                [
                    "Dunning Type-dgii_mora_debit_note_section",
                    "Dunning Type-dgii_create_debit_note",
                    "Dunning Type-dgii_mora_debit_note_item",
                    "Dunning Type-dgii_mora_debit_note_taxes_and_charges",
                    "Dunning-dgii_debit_note",
                    "Sales Invoice-dgii_ecf_type",
                    "Sales Invoice-dgii_encf",
                    "Sales Invoice-dgii_contingency_replacement",
                    "Sales Invoice-dgii_contingency_record",
                    "Sales Invoice-dgii_contingency_receipt_number",
                    "Sales Invoice-dgii_deferred_submission",
                    "Sales Invoice-dgii_modified_ecf_document",
                    "Sales Invoice-dgii_modification_code",
                    "Sales Invoice-dgii_modification_reason",
                    "Sales Invoice-dgii_dunning",
                    "Purchase Invoice-dgii_ecf_type",
                    "Purchase Invoice-dgii_encf",
                    "Purchase Invoice-dgii_received_document",
                    "Purchase Invoice-dgii_generate_ecf_type",
                    "Purchase Invoice-dgii_generated_encf",
                    "Purchase Invoice-dgii_generated_modification_code",
                    "Purchase Invoice-dgii_generated_modification_reason",
                    "Supplier-dgii_not_registered",
                    "Supplier-dgii_commercial_approval_url",
                    "Supplier-dgii_commercial_approval_token",
                    "Sales Taxes and Charges-dgii_additional_tax_code",
                    "Sales Taxes and Charges-dgii_withholding_type",
                    "Purchase Taxes and Charges-dgii_additional_tax_code",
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
                    "Item Tax Template-dgii_tax_indicator",
                    "Sales Invoice-dgii_607_ncf",
                    "Sales Invoice-dgii_607_modified_ncf",
                    "Sales Invoice-dgii_607_income_type",
                    "Sales Invoice-dgii_607_retention_date",
                    "Purchase Invoice-dgii_606_data_section",
                    "Purchase Invoice-dgii_606_expense_type",
                    "Purchase Invoice-dgii_606_expense_type_auto",
                    "Purchase Invoice-dgii_606_amounts_auto",
                    "Purchase Invoice-dgii_606_services_amount",
                    "Purchase Invoice-dgii_606_goods_amount",
                    "Purchase Invoice-dgii_606_itbis_proportionality",
                    "Purchase Invoice-dgii_606_itbis_cost",
                    "Purchase Invoice-dgii_606_isr_retention_type",
                    "Purchase Invoice-dgii_606_report_overrides",
                    "Sales Invoice-dgii_607_report_overrides",
                    "Tax Withholding Category-dgii_withholding_type",
                    "Tax Withholding Category-dgii_606_isr_retention_type",
                    "Tax Withholding Category-dgii_ir17_retention_category",
                    "Payment Entry Reference-dgii_ir17_retention_category",
                    "Payment Entry Reference-dgii_ir17_taxable_amount",
                    "Payment Entry Reference-dgii_ir17_withheld_amount",
                    "Payment Entry Reference-dgii_ir17_rate",
                    "Payment Entry Reference-dgii_itbis_withheld_amount",
                    "Payment Entry Reference-dgii_607_itbis_withheld_amount",
                    "Payment Entry Reference-dgii_607_isr_withheld_amount",
                    "Payment Entry Reference-dgii_ir17_actual_taxable_amount",
                    "Payment Entry Reference-dgii_ir17_actual_withheld_amount",
                    "Payment Entry Reference-dgii_itbis_actual_withheld_amount",
                    "Payment Entry Reference-dgii_actual_withholdings_confirmed",
                    "Mode of Payment-dgii_encf_payment_method",
                    "Sales Invoice Payment-dgii_encf_payment_method",
                    "Payment Entry-dgii_payment_method",
                    "Payment Entry-dgii_construction_withholding",
                    "Payment Entry-dgii_construction_beneficiary_name",
                    "Payment Entry-dgii_construction_beneficiary_id",
                    "Payment Entry-dgii_construction_payment_type",
                    "Payment Entry-dgii_construction_gross_amount",
                    "Payment Entry-dgii_construction_isr_withheld",
                    "Payment Entry-dgii_construction_rate",
                    "Payment Entry-dgii_construction_project",
                    "Advance Taxes and Charges-dgii_withholding_generated",
                    "Advance Taxes and Charges-dgii_withholding_type",
                    "Account-dgii_ir2_section",
                    "Account-dgii_ir2_account_mapping",
                    "Account-dgii_ir2_catalog_line",
                    "Account-dgii_ir2_annex_code",
                    "Account-dgii_ir2_line_code",
                    "Account-dgii_ir2_line_label",
                    "Account-dgii_ir1_section",
                    "Account-dgii_ir1_account_mapping",
                    "Account-dgii_ir1_annex_code",
                    "Account-dgii_ir1_catalog_line",
                    "Account-dgii_ir1_line_code",
                    "Account-dgii_ir1_line_label",
                ],
            ]
        ],
    },
    {
        "dt": "Print Format",
        "filters": [
            [
                "name",
                "in",
                [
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
                    "DGII IR-1 Papel de Trabajo",
                    "DGII e-CF Secuencia autorizada",
                ],
            ]
        ],
    },
]