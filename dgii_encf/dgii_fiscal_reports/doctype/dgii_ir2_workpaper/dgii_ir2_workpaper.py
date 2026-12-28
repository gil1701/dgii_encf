import frappe
from frappe import _
from frappe.model.document import Document

from dgii_encf.dgii_fiscal_reports.ir1_account_mapping import require_taxpayer_id_type
from dgii_encf.dgii_fiscal_reports.ir2_reporting import (
	build_ir2_workpaper,
	calculate_ir2_account_balances,
	calculate_ir2_cost_of_sales,
	calculate_ir2_cost_of_sales_difference,
	get_ir2_mapping_rows,
)
from dgii_encf.dgii_fiscal_reports.ir2_catalog import get_supported_ir2_versions
from dgii_encf.dgii_fiscal_reports.official_return_workbook import (
    build_ir2_workbook_updates,
    save_official_return_workbook,
    validate_official_return_manual_fields,
)


DERIVED_TABLES = ("line_rows", "account_rows", "unmapped_rows")
DERIVED_FIELDS = (
    "currency",
    "activity_profile",
    "form_version",
    "start_date",
    "end_date",
    "mapping_revision",
    "generated_at",
    "generation_status",
    "mapped_account_count",
    "unmapped_account_count",
    "annex_d_ledger_cost_of_sales",
    "annex_d_ledger_account_count",
)


class DGIIIR2Workpaper(Document):
    def validate(self):
        mapping, fiscal_year = self._get_sources()
        if not self.name or not frappe.db.exists(self.doctype, self.name):
            self.annex_d_ledger_cost_of_sales = None
            self.annex_d_ledger_account_count = 0
        self._set_annex_d_calculations()
        self._validate_snapshot_changes()
        if self.is_new() or self.flags.get("allow_ir2_recalculation"):
            self._set_header_snapshot(mapping, fiscal_year)
        previous = self.get_doc_before_save()
        if previous and _table_snapshot(self.get("manual_fields")) != _table_snapshot(previous.get("manual_fields")):
            self.manual_inputs_confirmed = 0
        self._validate_manual_fields(mapping)

    def _validate_manual_fields(self, mapping):
        manual_fields = self.get("manual_fields") or []
        if not manual_fields:
            return
        form_version = self.form_version or mapping.get("form_version")
        try:
            updates = build_ir2_workbook_updates(self) if self.generation_status == "Datos cargados" else {}
        except ValueError:
            updates = {}
        try:
            validate_official_return_manual_fields(form_version, manual_fields, updates)
        except ValueError as error:
            frappe.throw(_(str(error)))

    def _set_annex_d_calculations(self):
        if not self.annex_d_inputs_confirmed:
            self.annex_d_cost_of_sales = None
            self.annex_b1_cost_of_sales = None
            self.annex_d_reconciliation_difference = None
            return

        try:
            cost_of_sales = calculate_ir2_cost_of_sales(
                self.annex_d_opening_inventory,
                self.annex_d_local_purchases,
                self.annex_d_import_purchases,
                self.annex_d_itbis_to_cost,
                self.annex_d_ending_inventory,
            )
        except ValueError as error:
            frappe.throw(_(str(error)))

        if cost_of_sales is None:
            frappe.throw(_("Completa las casillas 34 a 38 antes de confirmar el cálculo del Anexo D."))

        self.annex_d_cost_of_sales = cost_of_sales
        self.annex_b1_cost_of_sales = cost_of_sales
        self.annex_d_reconciliation_difference = calculate_ir2_cost_of_sales_difference(
            cost_of_sales,
            self.annex_d_ledger_cost_of_sales,
        )
        if not self.annex_d_source_references:
            frappe.throw(_("Indica las referencias de soporte utilizadas para completar el Anexo D."))

    def _get_sources(self):
        if not self.company or not self.fiscal_year or not self.account_mapping:
            frappe.throw(_("Selecciona empresa, año fiscal y mapeo de cuentas IR-2."))

        company = frappe.get_doc("Company", self.company)
        company.check_permission("read")
        try:
            require_taxpayer_id_type(company.tax_id, "IR-2")
        except ValueError as error:
            frappe.throw(_(str(error)))
        mapping = frappe.get_doc("DGII IR2 Account Mapping", self.account_mapping)
        mapping.check_permission("read")
        if mapping.company != self.company:
            frappe.throw(_("El mapeo de cuentas debe pertenecer a la misma empresa del papel de trabajo."))

        fiscal_year = frappe.get_doc("Fiscal Year", self.fiscal_year)
        fiscal_year.check_permission("read")
        if not any(row.company == self.company for row in fiscal_year.get("companies") or []):
            frappe.throw(_("El año fiscal seleccionado no está asignado a la empresa."))
        if not fiscal_year.year_start_date or not fiscal_year.year_end_date:
            frappe.throw(_("Completa las fechas inicial y final del año fiscal en ERPNext."))
        return mapping, fiscal_year

    def _set_header_snapshot(self, mapping, fiscal_year):
        self.currency = frappe.db.get_value("Company", self.company, "default_currency")
        self.activity_profile = mapping.activity_profile
        self.form_version = mapping.form_version
        self.start_date = fiscal_year.year_start_date
        self.end_date = fiscal_year.year_end_date
        self.mapping_revision = str(mapping.modified or "")

    def _validate_snapshot_changes(self):
        previous = self.get_doc_before_save()
        if not previous:
            if any(self.get(fieldname) for fieldname in DERIVED_TABLES):
                frappe.throw(_("Los saldos de este papel de trabajo solo se cargan desde el libro mayor."))
            return

        identity_fields = ("company", "fiscal_year", "account_mapping", "finance_book")
        if any(self.get(fieldname) != previous.get(fieldname) for fieldname in identity_fields):
            if previous.generation_status == "Datos cargados":
                frappe.throw(_("Crea otro papel de trabajo para usar una empresa, año o mapeo diferente."))

        if self.flags.get("allow_ir2_recalculation"):
            return

        for fieldname in DERIVED_FIELDS:
            if self.get(fieldname) != previous.get(fieldname):
                frappe.throw(_("Los resultados derivados solo se modifican al recalcular desde GL Entry."))
        for fieldname in DERIVED_TABLES:
            if _table_snapshot(self.get(fieldname)) != _table_snapshot(previous.get(fieldname)):
                frappe.throw(_("Las tablas calculadas solo se modifican al recalcular desde GL Entry."))

    def load_ledger_balances(self):
        self.check_permission("write")
        mapping, fiscal_year = self._get_sources()
        self._set_header_snapshot(mapping, fiscal_year)

        account_rows = frappe.get_list(
            "Account",
            filters={"company": self.company, "is_group": 0},
            fields=[
                "name",
                "account_name",
                "root_type",
                "account_type",
                "dgii_ir2_account_mapping",
                "dgii_ir2_annex_code",
                "dgii_ir2_line_code",
                "dgii_ir2_line_label",
            ],
            order_by="name asc",
            limit_page_length=0,
        )
        account_root_types = {row.name: row.root_type for row in account_rows}
        cost_of_sales_accounts = {
            row.name
            for row in account_rows
            if row.root_type == "Expense" and row.account_type == "Cost of Goods Sold"
        }
        gl_entries = _get_grouped_ledger_entries(self)
        account_balances = calculate_ir2_account_balances(
            gl_entries,
            account_root_types,
            self.start_date,
            self.end_date,
        )
        try:
            mapping_rows = get_ir2_mapping_rows(
                mapping.get("accounts") or [],
                account_rows,
                mapping.name,
            )
            workpaper = build_ir2_workpaper(
                mapping_rows,
                account_balances,
                account_root_types,
                form_version=(mapping.form_version if mapping.form_version in get_supported_ir2_versions() else None),
                cost_of_sales_accounts=cost_of_sales_accounts,
            )
        except ValueError as error:
            frappe.throw(_(str(error)))
        account_names = {row.name: row.account_name for row in account_rows}

        for fieldname in DERIVED_TABLES:
            self.set(fieldname, [])
        for row in workpaper["line_rows"]:
            self.append("line_rows", row)
        for row in workpaper["account_rows"]:
            row["account_name"] = account_names.get(row["account"], "")
            self.append("account_rows", row)
        for row in workpaper["unmapped_rows"]:
            row["account_name"] = account_names.get(row["account"], "")
            self.append("unmapped_rows", row)

        self.mapping_revision = str(mapping.modified or "")
        self.generated_at = frappe.utils.now_datetime()
        self.mapped_account_count = workpaper["mapped_account_count"]
        self.unmapped_account_count = workpaper["unmapped_account_count"]
        self.annex_d_ledger_cost_of_sales = workpaper["annex_d_ledger_cost_of_sales"]
        self.annex_d_ledger_account_count = workpaper["annex_d_ledger_account_count"]
        self.generation_status = "Datos cargados"
        self.manual_inputs_confirmed = 0
        self.flags.allow_ir2_recalculation = True
        self.save()
        return {
            "line_count": len(workpaper["line_rows"]),
            "mapped_accounts": self.mapped_account_count,
            "unmapped_accounts": self.unmapped_account_count,
            "generated_at": self.generated_at,
        }


@frappe.whitelist()
def load_ir2_workpaper(name):
    report = frappe.get_doc("DGII IR2 Workpaper", name)
    return report.load_ledger_balances()


@frappe.whitelist()
def generate_ir2_official_form(name):
    report = frappe.get_doc("DGII IR2 Workpaper", name)
    try:
        return save_official_return_workbook(report, build_ir2_workbook_updates)
    except ValueError as error:
        frappe.throw(_(str(error)))


def _get_grouped_ledger_entries(report):
    from frappe.query_builder import DocType
    from frappe.query_builder.functions import Sum

    gl_entry = DocType("GL Entry")
    account = DocType("Account")
    query = (
        frappe.qb.from_(gl_entry)
        .inner_join(account)
        .on(gl_entry.account == account.name)
        .select(
            gl_entry.account,
            account.root_type,
            gl_entry.posting_date,
            gl_entry.voucher_type,
            Sum(gl_entry.debit).as_("debit"),
            Sum(gl_entry.credit).as_("credit"),
        )
        .where(gl_entry.company == report.company)
        .where(account.company == report.company)
        .where(account.is_group == 0)
        .where(gl_entry.posting_date <= report.end_date)
        .where(gl_entry.is_cancelled == 0)
        .where(gl_entry.docstatus == 1)
        .groupby(
            gl_entry.account,
            account.root_type,
            gl_entry.posting_date,
            gl_entry.voucher_type,
        )
    )
    if report.finance_book:
        query = query.where(gl_entry.finance_book == report.finance_book)
    else:
        query = query.where((gl_entry.finance_book == "") | gl_entry.finance_book.isnull())
    return query.run(as_dict=True)


def _table_snapshot(rows):
    result = []
    for row in rows or []:
        as_dict = getattr(row, "as_dict", None)
        value = as_dict() if callable(as_dict) else dict(row)
        result.append(
            tuple(
                sorted(
                    (key, str(item))
                    for key, item in value.items()
                    if key not in {"name", "parent", "parenttype", "parentfield", "idx", "doctype"}
                )
            )
        )
    return result