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
after_install = "dgii_encf.dgii_encf.inbound_api.ensure_app_configuration"
after_migrate = "dgii_encf.dgii_encf.inbound_api.ensure_app_configuration"
jinja = {
    "methods": [
        "dgii_encf.dgii_encf.doctype.ecf_document.printing.ecf_print_html",
        "dgii_encf.dgii_encf.doctype.ecf_document.printing.ecf_received_print_html",
    ],
}

app_include_js = "/assets/dgii_encf/js/ecf_type_labels.js"

doctype_js = {
    "ECF Document": "public/js/ecf_document.js",
    "ECF Received Document": "public/js/ecf_received_document.js",
    "ECF Settings": "public/js/ecf_settings.js",
    "Sales Invoice": "public/js/sales_invoice.js",
    "Purchase Invoice": "public/js/purchase_invoice.js",
}

doctype_list_js = {
    "ECF Document": "public/js/ecf_document_list.js",
    "ECF Settings": "public/js/ecf_settings_list.js",
}

doc_events = {
    "Sales Invoice": {
        "validate": "dgii_encf.dgii_encf.doctype.ecf_sequence.generation.validate_sales_invoice_ecf",
        "on_submit": "dgii_encf.dgii_encf.doctype.ecf_sequence.generation.generate_ecf_for_sales_invoice",
    },
    "Purchase Invoice": {
        "validate": "dgii_encf.dgii_encf.doctype.ecf_document.purchase_invoice.validate_purchase_invoice_ecf",
        "before_submit": "dgii_encf.dgii_encf.doctype.ecf_document.purchase_invoice.validate_purchase_invoice_ecf_before_submit",
        "on_update": "dgii_encf.dgii_encf.doctype.ecf_document.purchase_invoice.link_received_purchase_invoice",
        "on_cancel": "dgii_encf.dgii_encf.doctype.ecf_document.purchase_invoice.unlink_received_purchase_invoice",
        "on_submit": "dgii_encf.dgii_encf.doctype.ecf_sequence.generation.generate_ecf_for_purchase_invoice",
    },
    "ECF Minor Expense": {
        "on_submit": "dgii_encf.dgii_encf.doctype.ecf_sequence.generation.generate_ecf_for_minor_expense",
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
                    "Sales Invoice-dgii_ecf_type",
                    "Sales Invoice-dgii_encf",
                    "Purchase Invoice-dgii_ecf_type",
                    "Purchase Invoice-dgii_encf",
                    "Purchase Invoice-dgii_received_document",
                    "Purchase Invoice-dgii_received_ecf_total",
                    "Purchase Invoice-dgii_received_ecf_itbis",
                    "Purchase Invoice-dgii_supplier_created_from_ecf",
                    "Purchase Invoice-dgii_generate_ecf_type",
                    "Purchase Invoice-dgii_generated_encf",
                    "Supplier-dgii_not_registered",
                    "Supplier-dgii_commercial_approval_url",
                    "Supplier-dgii_commercial_approval_token",
                    "Purchase Invoice Item-dgii_withholding_indicator",
                    "Purchase Invoice Item-dgii_itbis_withheld",
                    "Purchase Invoice Item-dgii_isr_withheld",
                    "Item-dgii_tax_indicator",
                ],
            ]
        ],
    },
    {
        "dt": "Print Format",
        "filters": [["name", "in", ["DGII e-CF RI", "DGII e-CF recibido RI"]]],
    },
]