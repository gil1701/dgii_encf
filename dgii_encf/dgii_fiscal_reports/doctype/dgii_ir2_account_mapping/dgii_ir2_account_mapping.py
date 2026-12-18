import frappe
from frappe import _
from frappe.model.document import Document

from dgii_encf.dgii_fiscal_reports.ir2_reporting import build_ir2_workpaper


class DGIIR2AccountMapping(Document):
    def validate(self):
        if not self.company:
            frappe.throw(_("Selecciona la empresa del mapeo de cuentas."))
        frappe.get_doc("Company", self.company).check_permission("read")
        self.form_version = str(self.form_version or "").strip()
        self.activity_profile = str(self.activity_profile or "").strip()
        if not self.form_version:
            frappe.throw(_("Indica la versión vigente del formulario IR-2 usada para este mapeo."))
        if not self.activity_profile:
            frappe.throw(_("Indica el sector o perfil de anexos confirmado para la empresa."))

        self._validate_unique_version()
        account_root_types = {}
        for row in self.get("accounts") or []:
            account_rows = frappe.get_list(
                "Account",
                filters={
                    "name": row.account,
                    "company": self.company,
                    "is_group": 0,
                },
                fields=["company", "root_type", "is_group"],
                limit_page_length=1,
            )
            if not account_rows:
                frappe.throw(_("La cuenta {0} no pertenece a la empresa seleccionada.").format(row.account or ""))
            account = account_rows[0]
            if account.is_group:
                frappe.throw(_("Mapea únicamente cuentas contables de detalle, no cuentas agrupadoras."))
            account_root_types[row.account] = account.root_type

        try:
            build_ir2_workpaper(
                [row.as_dict() for row in self.get("accounts") or []],
                {},
                account_root_types,
            )
        except ValueError as error:
            frappe.throw(_(str(error)))

    def _validate_unique_version(self):
        filters = {"company": self.company, "form_version": self.form_version}
        existing = frappe.db.get_value(self.doctype, filters, "name")
        if existing and existing != self.name:
            frappe.throw(
                _("Ya existe un mapeo de cuentas IR-2 para la empresa y versión seleccionadas: {0}.").format(
                    existing
                )
            )