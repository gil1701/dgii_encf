import ast
import json
from pathlib import Path

import frappe

from dgii_encf.dgii_encf.doctype.ecf_sequence.tax_integration import (
    DEFAULT_ITEM_TAX_TEMPLATES,
    indicator_for_rate,
)


PRINT_FORMATS = (
    "DGII e-CF RI",
    "DGII e-CF recibido RI",
    "DGII e-CF envío diferido temporal",
    "DGII IR-17 Papel de Trabajo",
)
RETENTION_ACCOUNT_FIELDS = (
    "dgii_itbis_withholding_account",
    "dgii_isr_withholding_account",
    "dgii_construction_withholding_account",
)
REQUIRED_DOCTYPES = {
    "ECF Document",
    "ECF Minor Expense",
    "ECF Minor Expense Item",
    "ECF Received Document",
    "ECF Sequence",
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
}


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

    custom_fields_path = app_path / "fixtures" / "custom_field.json"
    with custom_fields_path.open(encoding="utf-8") as custom_fields_file:
        custom_fields = json.load(custom_fields_file)
    available_custom_field_names = {field.get("name") for field in custom_fields if field.get("name")}
    missing_custom_field_definitions = sorted(custom_field_names - available_custom_field_names)

    missing_doctypes = sorted(
        name for name in REQUIRED_DOCTYPES | doctype_names if not frappe.db.exists("DocType", name)
    )
    missing_custom_fields = sorted(
        name for name in custom_field_names if not frappe.db.exists("Custom Field", name)
    )
    missing_print_formats = sorted(
        name for name in PRINT_FORMATS if not frappe.db.exists("Print Format", name)
    )
    missing_retention_accounts = []
    retention_settings = frappe.get_all("ECF Settings", fields=["name", "company", *RETENTION_ACCOUNT_FIELDS])
    for settings in retention_settings:
        for fieldname in RETENTION_ACCOUNT_FIELDS:
            account_name = settings.get(fieldname)
            account = frappe.db.get_value(
                "Account", account_name, ["company", "is_group", "root_type", "account_currency"], as_dict=True
            ) if account_name else None
            company_currency = frappe.db.get_value("Company", settings.company, "default_currency")
            if (
                not account
                or account.company != settings.company
                or account.is_group
                or account.root_type != "Liability"
                or account.account_currency != company_currency
            ):
                missing_retention_accounts.append(f"{settings.company}:{fieldname}")

    missing = []
    if missing_definitions:
        missing.append("Definiciones DocType no distribuidas: " + ", ".join(missing_definitions))
    if missing_custom_field_definitions:
        missing.append(
            "Definiciones Custom Field no distribuidas: " + ", ".join(missing_custom_field_definitions)
        )
    if missing_doctypes:
        missing.append("DocTypes: " + ", ".join(missing_doctypes))
    if missing_custom_fields:
        missing.append("Custom Fields: " + ", ".join(missing_custom_fields))
    if missing_print_formats:
        missing.append("Print Formats: " + ", ".join(missing_print_formats))
    if missing_retention_accounts:
        missing.append("Cuentas pasivas de retención: " + ", ".join(missing_retention_accounts))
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
        "retention_accounts": sum(
            bool(settings.get(fieldname))
            for settings in retention_settings
            for fieldname in RETENTION_ACCOUNT_FIELDS
        ),
    }