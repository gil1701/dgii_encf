import frappe
from frappe import _
from frappe.model.document import Document

from dgii_encf.dgii_fiscal_reports.ir1_account_mapping import require_taxpayer_id_type
from dgii_encf.dgii_fiscal_reports.ir2_catalog import (
	get_ir2_catalog,
	get_ir2_catalog_line_record_name,
	get_supported_ir2_versions,
	validate_ir2_catalog_line,
)
from dgii_encf.dgii_fiscal_reports.ir2_reporting import build_ir2_workpaper


class DGIIIR2AccountMapping(Document):
    def validate(self):
        if not self.company:
            frappe.throw(_("Selecciona la empresa del mapeo de cuentas."))
        company = frappe.get_doc("Company", self.company)
        company.check_permission("read")
        try:
            require_taxpayer_id_type(company.tax_id, "IR-2")
        except ValueError as error:
            frappe.throw(_(str(error)))
        catalog_version = str(self.catalog_version or "").strip()
        catalog_activity_profile = str(self.catalog_activity_profile or "").strip()
        previous = self.get_doc_before_save()
        if catalog_version:
            if catalog_version not in get_supported_ir2_versions():
                frappe.throw(_("La versión seleccionada no tiene un catálogo DGII instalado."))
            if previous and previous.form_version and previous.form_version != catalog_version:
                frappe.throw(_("Crea un mapeo nuevo para usar otra versión oficial del IR-2."))
            self.form_version = catalog_version
            self.activity_profile = catalog_activity_profile
        else:
            self.form_version = str(self.form_version or "").strip()
            self.activity_profile = str(self.activity_profile or "").strip()

        if not self.form_version:
            frappe.throw(_("Indica la versión vigente del formulario IR-2 usada para este mapeo."))
        if not self.activity_profile:
            frappe.throw(_("Indica el sector o perfil de anexos confirmado para la empresa."))

        self._validate_unique_version()
        if catalog_version:
            if catalog_activity_profile not in get_ir2_catalog()["activity_profiles"]:
                frappe.throw(_("Selecciona una actividad incluida en el formulario oficial IR-2."))
            self._prepare_catalog_lines(catalog_version)
        account_root_types = {}
        for row in self.get("accounts") or []:
            account_rows = frappe.get_list(
                "Account",
                filters={
                    "name": row.account,
                    "company": self.company,
                    "is_group": 0,
                },
                fields=["company", "root_type", "account_type", "is_group"],
                limit_page_length=1,
            )
            if not account_rows:
                frappe.throw(_("La cuenta {0} no pertenece a la empresa seleccionada.").format(row.account or ""))
            account = account_rows[0]
            if account.is_group:
                frappe.throw(_("Mapea únicamente cuentas contables de detalle, no cuentas agrupadoras."))
            if row.annex_code.startswith("B") and account.account_type == "Cost of Goods Sold":
                frappe.throw(
                    _("Las cuentas Cost of Goods Sold se concilian con el Anexo D, no con una partida ordinaria del Anexo B.")
                )
            account_root_types[row.account] = account.root_type

        try:
            build_ir2_workpaper(
                [row.as_dict() for row in self.get("accounts") or []],
                {},
                account_root_types,
                form_version=catalog_version or None,
            )
        except ValueError as error:
            frappe.throw(_(str(error)))

    def _prepare_catalog_lines(self, catalog_version):
        for row in self.get("accounts") or []:
            line_code = str(row.line_code or "").strip()
            if row.line_catalog:
                catalog_line = frappe.db.get_value(
                    "DGII IR2 Catalog Line",
                    row.line_catalog,
                    ["form_version", "annex_code", "line_code", "line_label"],
                    as_dict=True,
                )
                if not catalog_line:
                    frappe.throw(_("La partida seleccionada no existe en el catálogo oficial."))
                if catalog_line.form_version != catalog_version or catalog_line.annex_code != row.annex_code:
                    frappe.throw(_("La partida seleccionada no coincide con la versión o el anexo de esta fila."))
                line_code = catalog_line.line_code

            try:
                official_line = validate_ir2_catalog_line(catalog_version, row.annex_code, line_code)
            except ValueError as error:
                frappe.throw(_(str(error)))

            catalog_line_name = get_ir2_catalog_line_record_name(catalog_version, row.annex_code, line_code)
            if not catalog_line_name:
                frappe.throw(_("El catálogo IR-2 no está sincronizado; ejecuta migrate antes de crear el mapeo."))
            row.line_catalog = catalog_line_name
            row.line_code = official_line["code"]
            row.line_label = official_line["label"]

    def _validate_unique_version(self):
        filters = {"company": self.company, "form_version": self.form_version}
        existing = frappe.db.get_value(self.doctype, filters, "name")
        if existing and existing != self.name:
            frappe.throw(
                _("Ya existe un mapeo de cuentas IR-2 para la empresa y versión seleccionadas: {0}.").format(
                    existing
                )
            )