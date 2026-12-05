import frappe


LEGACY_REPORT_DOCTYPE = "DGII Fiscal Report"
TARGETS = {
    "606": {
        "doctype": "DGII Fiscal Report 606",
        "line_doctype": "DGII Fiscal Report 606 Line",
        "parent_fields": (
            "company", "currency", "fiscal_period", "report_environment", "generation_status",
            "total_records", "ignored_sources", "ignored_unaccepted_ecf",
        ),
    },
    "607": {
        "doctype": "DGII Fiscal Report 607",
        "line_doctype": "DGII Fiscal Report 607 Line",
        "parent_fields": (
            "company", "currency", "fiscal_period", "report_environment", "include_ecf_for_audit",
            "generation_status", "total_records", "ignored_sources", "ignored_unaccepted_ecf",
            "consumer_summary_count", "consumer_summary_total", "consumer_summary_itbis",
            "consumer_summary_cash_amount", "consumer_summary_bank_amount", "consumer_summary_card_amount",
            "consumer_summary_credit_amount", "consumer_summary_gift_amount", "consumer_summary_barter_amount",
            "consumer_summary_other_payment_amount", "consumer_summary_unclassified_amount",
        ),
    },
}


def migrate_legacy_fiscal_reports():
    """Copy old combined reports into their dedicated format, retaining legacy records unchanged."""
    if not frappe.db.exists("DocType", LEGACY_REPORT_DOCTYPE):
        return {"migrated": 0, "already_present": 0, "unsupported": 0}

    migrated = 0
    already_present = 0
    unsupported = 0
    legacy_reports = frappe.get_all(
        LEGACY_REPORT_DOCTYPE,
        fields=["name", "report_type", "company", "fiscal_period"],
        order_by="creation asc, name asc",
    )
    for reference in legacy_reports:
        target = TARGETS.get(str(reference.report_type or ""))
        if not target:
            unsupported += 1
            continue
        if frappe.db.exists(
            target["doctype"],
            {"company": reference.company, "fiscal_period": reference.fiscal_period},
        ):
            already_present += 1
            continue

        legacy = frappe.get_doc(LEGACY_REPORT_DOCTYPE, reference.name)
        target_meta = frappe.get_meta(target["doctype"])
        target_parent_fields = {field.fieldname for field in target_meta.fields}
        values = {
            fieldname: legacy.get(fieldname)
            for fieldname in target["parent_fields"]
            if fieldname in target_parent_fields and legacy.get(fieldname) not in (None, "")
        }
        values.update({"doctype": target["doctype"], "generation_status": "Borrador", "total_records": len(legacy.get("rows") or [])})
        migrated_report = frappe.get_doc(values)
        line_meta = frappe.get_meta(target["line_doctype"])
        line_fields = {field.fieldname for field in line_meta.fields}
        for old_row in legacy.get("rows") or []:
            row_values = old_row.as_dict()
            migrated_report.append(
                "rows",
                {
                    key: value
                    for key, value in row_values.items()
                    if key in line_fields and value is not None
                },
            )
        migrated_report.flags.ignore_permissions = True
        migrated_report.flags.ignore_validate = True
        migrated_report.insert(ignore_permissions=True)
        migrated += 1

    return {"migrated": migrated, "already_present": already_present, "unsupported": unsupported}