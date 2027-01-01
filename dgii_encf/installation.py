import ast
import json
import re
from pathlib import Path

import frappe
from frappe.utils import now_datetime

from dgii_encf.dgii_encf.doctype.ecf_sequence.tax_integration import (
    DEFAULT_ITEM_TAX_TEMPLATES,
    indicator_for_rate,
)
from dgii_encf.dgii_encf.doctype.ecf_document.ecf_type_labels import (
    ECF_TYPE_LABELS,
)
from dgii_encf.uninstall_audit import create_uninstall_audit_archive


PRINT_FORMATS = (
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
)
REQUIRED_DOCTYPES = {
    "ECF Document",
    "ECF Minor Expense",
    "ECF Minor Expense Item",
    "ECF Received Document",
    "ECF Sequence",
    "ECF Physical Sequence",
    "ECF Settings",
    "DGII Electronic Issuer",
    "ECF Technical Contingency",
    "ECF Contingency Receipt",
    "ECF Deferred Submission",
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
    "DGII IR1 Account Mapping Catalog Line",
    "DGII IR1 Catalog Line",
    "DGII IR2 Account Mapping",
    "DGII IR2 Account Mapping Line",
    "DGII IR2 Catalog Line",
    "DGII IR2 Workpaper",
    "DGII IR2 Workpaper Line",
    "DGII IR2 Workpaper Account",
    "DGII IR2 Unmapped Account",
    "DGII IR1 Workpaper",
    "DGII IR1 Workpaper Line",
    "DGII IR1 Workpaper Account",
    "DGII IR1 Unmapped Account",
    "DGII Return Workbook Manual Field",
}
REQUIRED_DOCTYPE_FIELDS = {
    "ECF Sequence": {"description"},
    "DGII IR1 Workpaper": {"manual_inputs_confirmed"},
    "DGII IR2 Workpaper": {"manual_inputs_confirmed"},
    "DGII Return Workbook Manual Field": {
        "sheet_name",
        "cell_reference",
        "field_description",
        "value_type",
        "value",
    },
    "ECF Document": {
        "ecf_type_description",
        "status_check_escalated_at",
        "status_check_escalation_reason",
        "status_check_last_state",
        "status_check_same_state_count",
        "submission_retry_blocked_at",
        "submission_retry_blocked_reason",
    },
}
REQUIRED_DOCTYPE_META_FIELDS = {
    "ECF Settings": {"dgii_certificate_holder_identifier"},
    "DGII IR1 Workpaper": {"manual_fields"},
    "DGII IR2 Workpaper": {"manual_fields"},
}
REQUIRED_PAYMENT_CUSTOM_FIELDS = {
    "Mode of Payment-dgii_encf_payment_method",
    "Sales Invoice Payment-dgii_encf_payment_method",
    "Payment Entry-dgii_payment_method",
}
UNINSTALL_CUSTOM_FIELDS_FLAG = "dgii_encf_uninstall_fields"
UNINSTALL_AUDIT_ARCHIVE_FLAG = "dgii_encf_uninstall_audit_archive"
INBOUND_SERVICE_USER = "dgii-encf-service@example.com"
INBOUND_SERVICE_USER_FIRST_NAME = "DGII Incoming API"
NUMERIC_FIELD_TYPES = {"Check", "Currency", "Float", "Int", "Percent"}


def backfill_ecf_type_descriptions():
    """Populate the official type label on existing sequences and e-CF records."""
    updated_doctypes = []
    for doctype, fieldname in (
        ("ECF Sequence", "description"),
        ("ECF Document", "ecf_type_description"),
    ):
        if not frappe.db.has_column(doctype, fieldname):
            continue

        table_name = f"tab{doctype}"
        for ecf_type, description in ECF_TYPE_LABELS.items():
            frappe.db.sql(
                f"""
                UPDATE `{table_name}`
                SET `{fieldname}` = %s
                WHERE ecf_type = %s
                  AND COALESCE(`{fieldname}`, '') != %s
                """,
                (description, ecf_type, description),
            )
        updated_doctypes.append(doctype)

    return updated_doctypes


def backfill_ecf_retry_escalations():
    """Stop legacy automatic retry queues that already exceeded the new limits."""
    required_fields = {
        "submission_retry_attempts",
        "submission_last_attempt_at",
        "next_submission_retry_at",
        "submission_retry_blocked_at",
        "submission_retry_blocked_reason",
        "status_check_attempts",
        "status_check_last_state",
        "status_check_same_state_count",
        "next_status_check_at",
        "status_check_escalated_at",
        "status_check_escalation_reason",
    }
    if not all(frappe.db.has_column("ECF Document", fieldname) for fieldname in required_fields):
        return False

    now = now_datetime()
    frappe.db.sql(
        """
        UPDATE `tabECF Document`
        SET next_submission_retry_at = NULL,
            submission_retry_blocked_at = COALESCE(submission_last_attempt_at, %s),
            submission_retry_blocked_reason = %s
        WHERE dgii_status = 'Fallo de red'
          AND COALESCE(submission_retry_attempts, 0) >= 10
          AND COALESCE(submission_retry_blocked_reason, '') = ''
        """,
        (
            now,
            "Límite de 10 reintentos automáticos alcanzado; requiere revisión manual antes de reintentar.",
        ),
    )
    frappe.db.sql(
        """
        UPDATE `tabECF Document`
        SET next_status_check_at = NULL,
            status_check_escalated_at = %s,
            status_check_escalation_reason = %s
        WHERE dgii_status IN ('Envío incierto', 'Enviado', 'En proceso', 'No encontrado')
          AND COALESCE(status_check_attempts, 0) >= 24
          AND status_check_escalated_at IS NULL
        """,
        (
            now,
            "Límite de 24 consultas automáticas alcanzado; verifica el estado en DGII manualmente.",
        ),
    )
    return True


def ensure_dgii_item_tax_templates():
    """Create company-scoped ERPNext Item Tax Templates without changing accounting defaults."""
    if not frappe.db.has_column("Item Tax Template", "dgii_tax_indicator"):
        return {"created": 0, "mapped": 0, "skipped_companies": []}

    mapped = _map_existing_item_tax_templates()
    created = 0
    skipped_companies = []
    companies = frappe.get_all(
        "Company", filters={"is_group": 0}, fields=["name"], order_by="name asc"
    )
    for company_row in companies:
        company = company_row.name
        tax_accounts = _find_company_itbis_accounts(company)
        if not tax_accounts:
            skipped_companies.append(company)
            frappe.logger("dgii_encf").warning(
                "No se crearon plantillas de ITBIS DGII para %s: no hay cuentas de ITBIS identificables.",
                company,
            )
            continue

        for definition in DEFAULT_ITEM_TAX_TEMPLATES:
            title = f"{definition['title']} - {company}"
            existing = frappe.db.get_value(
                "Item Tax Template",
                {"company": company, "title": title},
                "name",
            )
            if existing:
                continue
            template = frappe.get_doc(
                {
                    "doctype": "Item Tax Template",
                    "title": title,
                    "company": company,
                    "dgii_tax_indicator": definition["indicator"],
                    "taxes": [
                        {
                            "tax_type": account,
                            "tax_rate": definition["rate"],
                            "not_applicable": definition["not_applicable"],
                        }
                        for account in tax_accounts
                    ],
                }
            )
            template.insert(ignore_permissions=True)
            created += 1

    hide_legacy_item_tax_indicator()
    return {"created": created, "mapped": mapped, "skipped_companies": skipped_companies}


def hide_legacy_item_tax_indicator():
    """Keep old values for compatibility, but remove the obsolete field from the Item form."""
    fieldname = "Item-dgii_tax_indicator"
    if frappe.db.exists("Custom Field", fieldname):
        frappe.db.set_value(
            "Custom Field",
            fieldname,
            {"hidden": 1, "read_only": 1},
            update_modified=False,
        )


def remove_legacy_payment_entry_dgii_method_field():
    """Remove the redundant Payment Entry selector after reports use Mode of Payment mapping."""
    field_name = "Payment Entry-dgii_payment_method"
    if frappe.db.exists("Custom Field", field_name):
        frappe.delete_doc("Custom Field", field_name, ignore_permissions=True)


LEGACY_PAYMENT_CLASSIFICATION_FIELDS = (
    ("Mode of Payment", "posnext_dgii_payment_method", "dgii_encf_payment_method"),
    ("Sales Invoice Payment", "dgii_payment_method", "dgii_encf_payment_method"),
)


def consolidate_legacy_payment_classifications():
    """Copy classifications and hide POSNext fields that remain runtime compatibility dependencies."""
    copied = []
    hidden = []
    retained = []

    for doctype, legacy_field, canonical_field in LEGACY_PAYMENT_CLASSIFICATION_FIELDS:
        legacy_name = f"{doctype}-{legacy_field}"
        canonical_name = f"{doctype}-{canonical_field}"
        if not frappe.db.exists("Custom Field", legacy_name):
            continue

        legacy_custom_field = frappe.get_doc("Custom Field", legacy_name)
        if legacy_custom_field.module != "POS Next":
            retained.append({"name": legacy_name, "reason": "unexpected owner"})
            continue

        if (
            not frappe.db.exists("Custom Field", canonical_name)
            or not frappe.db.has_column(doctype, legacy_field)
            or not frappe.db.has_column(doctype, canonical_field)
        ):
            retained.append({"name": legacy_name, "reason": "canonical field unavailable"})
            continue

        copied_count = 0
        conflict_count = 0
        offset = 0
        while True:
            rows = frappe.get_all(
                doctype,
                filters={legacy_field: ["is", "set"]},
                fields=["name", canonical_field, legacy_field],
                limit_start=offset,
                limit_page_length=500,
            )
            if not rows:
                break

            for row in rows:
                legacy_value = str(row.get(legacy_field) or "").strip()
                if not legacy_value:
                    continue
                canonical_value = str(row.get(canonical_field) or "").strip()
                if not canonical_value:
                    frappe.db.set_value(
                        doctype,
                        row.name,
                        canonical_field,
                        row.get(legacy_field),
                        update_modified=False,
                    )
                    copied_count += 1
                elif canonical_value != legacy_value:
                    conflict_count += 1

            offset += len(rows)
            if len(rows) < 500:
                break

        frappe.db.set_value(
            "Custom Field",
            legacy_name,
            {
                "hidden": 1,
                "read_only": 1,
                "allow_on_submit": 0,
                "no_copy": 1,
            },
            update_modified=False,
        )
        hidden.append(legacy_name)

        if conflict_count:
            retained.append({"name": legacy_name, "conflict_count": conflict_count})

        if copied_count:
            copied.append({"name": legacy_name, "count": copied_count})

    if retained:
        frappe.logger("dgii_encf").warning(
            "Se conservaron valores de clasificación POSNext en campos ocultos por conflictos: %s",
            ", ".join(field["name"] for field in retained),
        )

    return {"copied": copied, "hidden": hidden, "retained": retained}


def sync_legacy_mode_of_payment_classification(doc, method=None):
    """Keep the hidden POSNext mapping in sync with dgii_encf's Spanish classification."""
    legacy_name = "Mode of Payment-posnext_dgii_payment_method"
    if not frappe.db.exists("Custom Field", legacy_name):
        return
    if frappe.get_doc("Custom Field", legacy_name).module != "POS Next":
        return
    if not frappe.db.has_column("Mode of Payment", "dgii_encf_payment_method") or not frappe.db.has_column(
        "Mode of Payment", "posnext_dgii_payment_method"
    ):
        return

    frappe.db.set_value(
        "Mode of Payment",
        doc.name,
        "posnext_dgii_payment_method",
        doc.get("dgii_encf_payment_method") or "",
        update_modified=False,
    )


def schedule_legacy_payment_classification_cleanup():
    """Hide POSNext compatibility fields after its later after_migrate hook has run."""
    if not any(
        frappe.db.exists("Custom Field", f"{doctype}-{legacy_field}")
        for doctype, legacy_field, _canonical_field in LEGACY_PAYMENT_CLASSIFICATION_FIELDS
    ):
        return False

    frappe.db.after_commit.add(consolidate_legacy_payment_classifications)
    return True


LEGACY_FISCAL_CUSTOM_FIELDS = (
    ("Purchase Invoice Item", "dgii_withholding_indicator", "!=", "", "amount"),
    ("Purchase Invoice Item", "dgii_itbis_withheld", "!=", 0, "amount"),
    ("Purchase Invoice Item", "dgii_isr_withheld", "!=", 0, "amount"),
    ("Purchase Invoice", "dgii_606_payment_date", "is", "set", "dgii_606_goods_amount"),
    ("Purchase Invoice", "dgii_606_payment_method", "!=", "", "dgii_606_goods_amount"),
    (
        "Purchase Invoice",
        "dgii_ir17_retention_category",
        "!=",
        "",
        "dgii_606_isr_retention_type",
    ),
    (
        "Purchase Invoice",
        "dgii_ir17_taxable_amount",
        "!=",
        0,
        "dgii_606_isr_retention_type",
    ),
    (
        "Payment Entry Reference",
        "dgii_withholding_manual",
        "!=",
        0,
        "dgii_ir17_withheld_amount",
    ),
    ("Sales Invoice", "dgii_607_payment_section", "is", "set", "dgii_607_retention_date"),
    ("Sales Invoice", "dgii_607_cash_amount", "!=", 0, "dgii_607_retention_date"),
    ("Sales Invoice", "dgii_607_bank_amount", "!=", 0, "dgii_607_retention_date"),
    ("Sales Invoice", "dgii_607_card_amount", "!=", 0, "dgii_607_retention_date"),
    ("Sales Invoice", "dgii_607_credit_amount", "!=", 0, "dgii_607_retention_date"),
    ("Sales Invoice", "dgii_607_gift_amount", "!=", 0, "dgii_607_retention_date"),
    ("Sales Invoice", "dgii_607_barter_amount", "!=", 0, "dgii_607_retention_date"),
    ("Sales Invoice", "dgii_607_other_payment_amount", "!=", 0, "dgii_607_retention_date"),
)


def remove_legacy_fiscal_custom_fields():
    """Delete unused fiscal fields only when empty; preserve populated history read-only."""
    removed = []
    retained = []

    report_overrides_field = "Sales Invoice-dgii_607_report_overrides"
    if frappe.db.exists("Custom Field", report_overrides_field):
        frappe.db.set_value(
            "Custom Field",
            report_overrides_field,
            "insert_after",
            "dgii_607_retention_date",
            update_modified=False,
        )

    for doctype, fieldname, operator, value, safe_anchor in LEGACY_FISCAL_CUSTOM_FIELDS:
        custom_field = f"{doctype}-{fieldname}"
        if not frappe.db.exists("Custom Field", custom_field):
            continue

        if frappe.db.has_column(doctype, fieldname):
            nonempty_count = int(
                frappe.db.count(doctype, {fieldname: [operator, value]}) or 0
            )
        else:
            nonempty_count = 0

        if nonempty_count:
            frappe.db.set_value(
                "Custom Field",
                custom_field,
                {
                    "hidden": 1,
                    "read_only": 1,
                    "allow_on_submit": 0,
                    "no_copy": 1,
                    "insert_after": safe_anchor,
                },
                update_modified=False,
            )
            retained.append({"name": custom_field, "nonempty_count": nonempty_count})
        else:
            frappe.delete_doc("Custom Field", custom_field, ignore_permissions=True)
            removed.append(custom_field)

    if retained:
        frappe.logger("dgii_encf").warning(
            "Se conservaron campos fiscales legados con datos históricos, ocultos y de solo lectura: %s",
            ", ".join(f"{field['name']} ({field['nonempty_count']})" for field in retained),
        )

    return {"removed": removed, "retained": retained}


def normalize_retained_legacy_fiscal_field_anchors():
    """Keep any data-bearing legacy fields hidden and anchored to valid fields."""
    normalized = []

    for doctype, fieldname, _operator, _value, safe_anchor in LEGACY_FISCAL_CUSTOM_FIELDS:
        custom_field = f"{doctype}-{fieldname}"
        if not frappe.db.exists("Custom Field", custom_field):
            continue

        frappe.db.set_value(
            "Custom Field",
            custom_field,
            {
                "hidden": 1,
                "read_only": 1,
                "allow_on_submit": 0,
                "no_copy": 1,
                "insert_after": safe_anchor,
            },
            update_modified=False,
        )
        normalized.append(custom_field)

    return normalized


def remove_legacy_purchase_invoice_received_ecf_fields():
    """Remove duplicated e-CF snapshots only after legacy invoices retain a valid link."""
    fieldnames = (
        "dgii_received_ecf_total",
        "dgii_received_ecf_itbis",
        "dgii_supplier_created_from_ecf",
    )
    fields = [
        fieldname
        for fieldname in fieldnames
        if frappe.db.exists("Custom Field", f"Purchase Invoice-{fieldname}")
        and frappe.db.has_column("Purchase Invoice", fieldname)
    ]
    if not fields:
        return {"removed": [], "retained": []}

    link_field = "dgii_received_document"
    if not frappe.db.has_column("Purchase Invoice", link_field):
        _retain_legacy_purchase_invoice_ecf_fields(fields)
        return {"removed": [], "retained": fields}

    if frappe.db.exists("Custom Field", "Purchase Invoice-dgii_606_data_section"):
        frappe.db.set_value(
            "Custom Field",
            "Purchase Invoice-dgii_606_data_section",
            "insert_after",
            link_field,
            update_modified=False,
        )

    invoice_fields = ["name", "company", "supplier", "bill_no", link_field]
    if frappe.db.has_column("Purchase Invoice", "dgii_encf"):
        invoice_fields.append("dgii_encf")
    selected_fields = ", ".join(f"`{fieldname}`" for fieldname in invoice_fields)
    legacy_conditions = " OR ".join(
        f"IFNULL(`{fieldname}`, 0) != 0" for fieldname in fields
    )
    legacy_values = ", ".join(
        f"IFNULL(`{fieldname}`, 0) AS `{fieldname}`" for fieldname in fields
    )
    invoices = frappe.db.sql(
        f"SELECT {selected_fields}, {legacy_values} "
        f"FROM `tabPurchase Invoice` WHERE {legacy_conditions}",
        as_dict=True,
    )

    unresolved = []
    for invoice in invoices:
        supplier_rnc = re.sub(
            r"\D", "", str(frappe.db.get_value("Supplier", invoice.supplier, "tax_id") or "")
        )
        encf = str(invoice.get("dgii_encf") or invoice.get("bill_no") or "").strip()
        received_name = invoice.get(link_field)
        if received_name:
            received = frappe.db.get_value(
                "ECF Received Document",
                received_name,
                ["name", "company", "rnc_emisor", "encf", "purchase_invoice"],
                as_dict=True,
            )
        elif supplier_rnc and encf:
            received = frappe.db.get_value(
                "ECF Received Document",
                {
                    "source_key": f"ECF-{supplier_rnc}-{encf}",
                    "company": invoice.company,
                },
                ["name", "company", "rnc_emisor", "encf", "purchase_invoice"],
                as_dict=True,
            )
        else:
            received = None

        if received and _legacy_received_ecf_matches_invoice(received, invoice, supplier_rnc, encf):
            if not received.get("purchase_invoice"):
                frappe.db.set_value(
                    "ECF Received Document",
                    received.name,
                    "purchase_invoice",
                    invoice.name,
                    update_modified=False,
                )
            if not invoice.get(link_field):
                frappe.db.set_value(
                    "Purchase Invoice",
                    invoice.name,
                    link_field,
                    received.name,
                    update_modified=False,
                )

        if not received or not _legacy_received_ecf_matches_invoice(
            received, invoice, supplier_rnc, encf
        ):
            unresolved.append(invoice.name)

    if unresolved:
        _retain_legacy_purchase_invoice_ecf_fields(fields)
        frappe.logger("dgii_encf").warning(
            "Se conservaron los campos históricos de e-CF en Purchase Invoice; "
            "no fue posible vincular de forma inequívoca los documentos: %s",
            ", ".join(unresolved),
        )
        return {"removed": [], "retained": fields, "unresolved": unresolved}

    for fieldname in fields:
        frappe.delete_doc(
            "Custom Field", f"Purchase Invoice-{fieldname}", ignore_permissions=True
        )
    return {"removed": fields, "retained": []}


def _legacy_received_ecf_matches_invoice(received, invoice, supplier_rnc, encf):
    return bool(
        received
        and received.get("name")
        and received.get("company") == invoice.company
        and re.sub(r"\D", "", str(received.get("rnc_emisor") or "")) == supplier_rnc
        and str(received.get("encf") or "").strip() == encf
        and (
            not received.get("purchase_invoice")
            or str(received.get("purchase_invoice")).strip() == str(invoice.name).strip()
        )
    )


def _retain_legacy_purchase_invoice_ecf_fields(fieldnames):
    for fieldname in fieldnames:
        frappe.db.set_value(
            "Custom Field",
            f"Purchase Invoice-{fieldname}",
            {"hidden": 1, "read_only": 1},
            update_modified=False,
        )


def _find_company_itbis_accounts(company):
    accounts = frappe.get_all(
        "Account",
        filters={"company": company, "is_group": 0},
        fields=["name", "account_name"],
    )
    candidates = sorted({
        row.name
        for row in accounts
        if _is_itbis_tax_account(f"{row.name} {row.get('account_name') or ''}")
    })
    return candidates


def _is_itbis_tax_account(value):
    label = str(value or "").casefold()
    if "itbis" not in label:
        return False
    return not any(marker in label for marker in ("reten", "retenc", "withhold"))


def _map_existing_item_tax_templates():
    templates = frappe.get_all(
        "Item Tax Template",
        filters={"disabled": 0},
        fields=["name", "dgii_tax_indicator"],
    )
    mapped = 0
    for row in templates:
        if row.get("dgii_tax_indicator"):
            continue
        template = frappe.get_cached_doc("Item Tax Template", row.name)
        indicators = set()
        for tax in template.get("taxes") or []:
            account = str(tax.get("tax_type") or "")
            account_name = frappe.db.get_value("Account", account, "account_name") or ""
            if not _is_itbis_tax_account(f"{account} {account_name}"):
                continue
            indicator = indicator_for_rate(tax.get("tax_rate"), tax.get("not_applicable"))
            if indicator:
                indicators.add(indicator)
        if len(indicators) == 1:
            frappe.db.set_value(
                "Item Tax Template",
                row.name,
                "dgii_tax_indicator",
                next(iter(indicators)),
                update_modified=False,
            )
            mapped += 1
    return mapped


def verify_app_installation():
    """Fail clearly if an install/migrate did not sync this app's DocTypes and fixtures."""
    app_path = Path(frappe.get_app_path("dgii_encf"))
    doctype_names = set()
    for doctype_path in app_path.glob("*/doctype/*/*.json"):
        with doctype_path.open(encoding="utf-8") as doctype_file:
            doctype = json.load(doctype_file)
        if doctype.get("doctype") == "DocType" and doctype.get("name"):
            doctype_names.add(doctype["name"])
    missing_definitions = sorted(REQUIRED_DOCTYPES - doctype_names)

    hooks_path = app_path / "hooks.py"
    with hooks_path.open(encoding="utf-8") as hooks_file:
        hooks_tree = ast.parse(hooks_file.read(), filename=str(hooks_path))
    fixtures_assignment = next(
        node
        for node in hooks_tree.body
        if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == "fixtures" for target in node.targets)
    )
    fixtures = ast.literal_eval(fixtures_assignment.value)
    custom_field_fixture = next(fixture for fixture in fixtures if fixture.get("dt") == "Custom Field")
    name_filter = next(
        (
            condition
            for condition in custom_field_fixture.get("filters", [])
            if len(condition) == 3 and condition[0] == "name" and condition[1] == "in"
        ),
        None,
    )
    if not name_filter:
        frappe.throw("No se pudo determinar qué Custom Fields instala dgii_encf desde hooks.py.")
    custom_field_names = set(name_filter[2])
    required_custom_field_names = custom_field_names | REQUIRED_PAYMENT_CUSTOM_FIELDS

    custom_fields_path = app_path / "fixtures" / "custom_field.json"
    with custom_fields_path.open(encoding="utf-8") as custom_fields_file:
        custom_fields = json.load(custom_fields_file)
    available_custom_field_names = {field.get("name") for field in custom_fields if field.get("name")}
    missing_custom_field_definitions = sorted(required_custom_field_names - available_custom_field_names)

    missing_doctypes = sorted(
        name for name in REQUIRED_DOCTYPES | doctype_names if not frappe.db.exists("DocType", name)
    )
    missing_doctype_fields = sorted(
        f"{doctype}.{fieldname}"
        for doctype, fieldnames in REQUIRED_DOCTYPE_FIELDS.items()
        if frappe.db.exists("DocType", doctype)
        for fieldname in fieldnames
        if not frappe.db.has_column(doctype, fieldname)
    )
    missing_doctype_meta_fields = sorted(
        f"{doctype}.{fieldname}"
        for doctype, fieldnames in REQUIRED_DOCTYPE_META_FIELDS.items()
        if frappe.db.exists("DocType", doctype)
        for fieldname in fieldnames
        if not frappe.get_meta(doctype).has_field(fieldname)
    )
    missing_custom_fields = sorted(
        name for name in required_custom_field_names if not frappe.db.exists("Custom Field", name)
    )
    missing_print_formats = sorted(
        name for name in PRINT_FORMATS if not frappe.db.exists("Print Format", name)
    )
    missing_python_modules = _missing_app_hook_modules(app_path, hooks_tree)
    missing_patch_modules = _missing_patch_modules(app_path)
    missing = []
    if missing_definitions:
        missing.append("Definiciones DocType no distribuidas: " + ", ".join(missing_definitions))
    if missing_custom_field_definitions:
        missing.append(
            "Definiciones Custom Field no distribuidas: " + ", ".join(missing_custom_field_definitions)
        )
    if missing_doctypes:
        missing.append("DocTypes: " + ", ".join(missing_doctypes))
    if missing_doctype_fields:
        missing.append("Campos de DocType: " + ", ".join(missing_doctype_fields))
    if missing_doctype_meta_fields:
        missing.append("Campos de metadatos DocType: " + ", ".join(missing_doctype_meta_fields))
    if missing_custom_fields:
        missing.append("Custom Fields: " + ", ".join(missing_custom_fields))
    if missing_print_formats:
        missing.append("Print Formats: " + ", ".join(missing_print_formats))
    if missing_python_modules:
        missing.append("Módulos Python de hooks no distribuidos: " + ", ".join(missing_python_modules))
    if missing_patch_modules:
        missing.append("Módulos de patches no distribuidos: " + ", ".join(missing_patch_modules))
    if missing:
        frappe.throw(
            "La instalación de dgii_encf quedó incompleta. Elementos faltantes: "
            + "; ".join(missing),
            title="Verificación de instalación",
        )

    return {
        "verified": True,
        "doctypes": len(doctype_names),
        "custom_fields": len(custom_field_names),
        "print_formats": len(PRINT_FORMATS),
    }


def _missing_app_hook_modules(app_path, hooks_tree):
    hook_names = {
        "doc_events",
        "scheduler_events",
        "jinja",
        "after_install",
        "after_migrate",
        "after_sync",
        "before_uninstall",
        "after_uninstall",
    }
    hook_values = {
        target.id: ast.literal_eval(node.value)
        for node in hooks_tree.body
        if isinstance(node, ast.Assign)
        and isinstance(node.value, (ast.Dict, ast.List, ast.Tuple, ast.Constant))
        for target in node.targets
        if isinstance(target, ast.Name) and target.id in hook_names
    }
    module_names = set()
    stack = [hook_values.get(name) for name in hook_names]
    while stack:
        value = stack.pop()
        if isinstance(value, dict):
            stack.extend(value.values())
        elif isinstance(value, (list, tuple)):
            stack.extend(value)
        elif isinstance(value, str) and value.startswith("dgii_encf.") and "." in value:
            module_names.add(value.rsplit(".", 1)[0])

    missing = []
    for module_name in sorted(module_names):
        relative_name = module_name.removeprefix("dgii_encf.")
        module_path = app_path.joinpath(*relative_name.split("."))
        if not module_path.with_suffix(".py").is_file() and not (module_path / "__init__.py").is_file():
            missing.append(module_name)
    return missing


def _missing_patch_modules(app_path):
    patches_path = app_path / "patches.txt"
    if not patches_path.is_file():
        return ["patches.txt"]

    missing = []
    for line in patches_path.read_text(encoding="utf-8").splitlines():
        module_name = line.split("#", 1)[0].strip()
        if not module_name.startswith("dgii_encf.patches."):
            continue
        relative_name = module_name.removeprefix("dgii_encf.")
        module_path = app_path.joinpath(*relative_name.split("."))
        if not module_path.with_suffix(".py").is_file() and not (module_path / "__init__.py").is_file():
            missing.append(module_name)
    return missing


def capture_uninstall_cleanup_state():
    """Archive fiscal history and remember app-owned fields before uninstall."""
    try:
        archive_path = create_uninstall_audit_archive()
    except Exception:
        frappe.logger("dgii_encf.installation").exception(
            "No se pudo crear o verificar el archivo privado de auditoría; se cancela la desinstalación."
        )
        frappe.throw(
            "No se pudo crear o verificar el archivo privado de auditoría de dgii_encf. "
            "La desinstalación fue cancelada para proteger el historial fiscal."
        )

    frappe.flags[UNINSTALL_AUDIT_ARCHIVE_FLAG] = archive_path
    frappe.logger("dgii_encf.installation").info(
        "Archivo privado de auditoría preparado antes de la desinstalación: %s", archive_path
    )
    fields = frappe.get_all(
        "Custom Field",
        filters={"module": "dgii_encf"},
        fields=["dt", "fieldname", "fieldtype", "default"],
    )
    frappe.flags[UNINSTALL_CUSTOM_FIELDS_FLAG] = [dict(field) for field in fields]


def cleanup_uninstalled_app_residuals():
    """Remove empty app-owned columns and its dedicated service user after uninstall."""
    if "dgii_encf" in frappe.get_installed_apps():
        return {"skipped": "dry_run"}

    fields = frappe.flags.get(UNINSTALL_CUSTOM_FIELDS_FLAG, [])
    result = _cleanup_uninstalled_custom_field_columns(fields)
    result["service_user"] = remove_legacy_inbound_service_user()
    archive_path = frappe.flags.get(UNINSTALL_AUDIT_ARCHIVE_FLAG)
    if archive_path:
        result["audit_archive"] = archive_path
        frappe.logger("dgii_encf.installation").info(
            "Archivo de auditoría conservado para consulta: %s", archive_path
        )
    frappe.db.commit()
    frappe.flags.pop(UNINSTALL_CUSTOM_FIELDS_FLAG, None)
    frappe.flags.pop(UNINSTALL_AUDIT_ARCHIVE_FLAG, None)
    return result


def _cleanup_uninstalled_custom_field_columns(fields):
    result = {"dropped_columns": [], "retained_columns": [], "failed_columns": []}
    logger = frappe.logger("dgii_encf.installation")
    seen = set()

    for field in fields:
        doctype = field.get("dt")
        fieldname = field.get("fieldname")
        key = (doctype, fieldname)
        if key in seen:
            continue
        seen.add(key)

        if not doctype or not fieldname or not fieldname.startswith("dgii_"):
            continue
        if not frappe.db.exists("DocType", doctype) or not frappe.db.table_exists(doctype):
            continue
        if not frappe.db.has_column(doctype, fieldname):
            continue
        if frappe.db.exists("Custom Field", f"{doctype}-{fieldname}"):
            result["retained_columns"].append(f"{doctype}.{fieldname}")
            continue

        frappe.clear_cache(doctype=doctype)
        if frappe.get_meta(doctype).has_field(fieldname):
            result["retained_columns"].append(f"{doctype}.{fieldname}")
            continue

        try:
            if _custom_field_has_data(doctype, fieldname, field.get("fieldtype")):
                result["retained_columns"].append(f"{doctype}.{fieldname}")
                logger.warning(
                    "Se conservó la columna %s.%s porque contiene datos; no se eliminaron valores fiscales históricos.",
                    doctype,
                    fieldname,
                )
                continue
            frappe.db.drop_columns(doctype, [fieldname])
            result["dropped_columns"].append(f"{doctype}.{fieldname}")
        except Exception:
            result["failed_columns"].append(f"{doctype}.{fieldname}")
            logger.exception(
                "No se pudo limpiar la columna residual %s.%s después de desinstalar dgii_encf.",
                doctype,
                fieldname,
            )

    return result


def _custom_field_has_data(doctype, fieldname, fieldtype=None):
    table = frappe.qb.DocType(doctype)
    column = getattr(table, fieldname)
    condition = column.isnotnull()
    if fieldtype in NUMERIC_FIELD_TYPES:
        condition &= column != 0
    else:
        condition &= column != ""
    return bool(frappe.qb.from_(table).select(table.name).where(condition).limit(1).run())


def remove_legacy_inbound_service_user():
    """Remove only the unchanged, role-free inbound API user from older versions."""
    if not frappe.db.exists("User", INBOUND_SERVICE_USER):
        return "absent"

    user = frappe.get_doc("User", INBOUND_SERVICE_USER)
    roles = [getattr(role, "role", None) for role in getattr(user, "roles", [])]
    if (
        user.first_name != INBOUND_SERVICE_USER_FIRST_NAME
        or user.user_type != "Website User"
        or any(roles)
    ):
        frappe.logger("dgii_encf.installation").warning(
            "Se conservó el usuario %s porque ya no coincide con la identidad técnica sin roles de dgii_encf.",
            INBOUND_SERVICE_USER,
        )
        return "retained"

    try:
        frappe.delete_doc("User", INBOUND_SERVICE_USER, ignore_permissions=True)
        frappe.clear_cache(user=INBOUND_SERVICE_USER)
        return "deleted"
    except Exception:
        try:
            frappe.db.set_value(
                "User",
                INBOUND_SERVICE_USER,
                "enabled",
                0,
                update_modified=False,
            )
            frappe.logger("dgii_encf.installation").warning(
                "No se pudo eliminar el usuario técnico %s; quedó deshabilitado.",
                INBOUND_SERVICE_USER,
            )
            return "disabled"
        except Exception:
            frappe.logger("dgii_encf.installation").exception(
                "No se pudo eliminar ni deshabilitar el usuario técnico %s.",
                INBOUND_SERVICE_USER,
            )
            return "failed"