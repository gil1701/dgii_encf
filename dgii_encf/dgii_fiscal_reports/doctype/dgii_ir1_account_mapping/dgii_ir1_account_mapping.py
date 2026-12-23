import frappe
from frappe import _
from frappe.model.document import Document

from dgii_encf.dgii_fiscal_reports.ir1_account_mapping import (
	require_taxpayer_id_type,
	validate_ir1_account_mapping_rows,
)


class DGIIIR1AccountMapping(Document):
	def validate(self):
		if not self.company:
			frappe.throw(_("Selecciona la empresa del mapeo de cuentas IR-1."))

		company = frappe.get_doc("Company", self.company)
		company.check_permission("read")
		try:
			require_taxpayer_id_type(company.tax_id, "IR-1")
		except ValueError as error:
			frappe.throw(_(str(error)))
		self.taxpayer_id_type = "Cédula (11 dígitos) — IR-1"

		self.form_version = str(self.form_version or "").strip()
		if not self.form_version:
			frappe.throw(_("Indica la versión o ejercicio del formulario IR-1 confirmado para este mapeo."))

		previous = self.get_doc_before_save()
		if previous and previous.form_version and previous.form_version != self.form_version:
			frappe.throw(_("Crea un mapeo nuevo para usar otra versión o ejercicio del IR-1."))
		self._validate_unique_version()
		self._validate_accounts()

	def _validate_accounts(self):
		account_details = {}
		for row in self.get("accounts") or []:
			if not row.account:
				continue
			accounts = frappe.get_list(
				"Account",
				filters={"name": row.account, "company": self.company},
				fields=["company", "root_type", "is_group"],
				limit_page_length=1,
			)
			account_details[row.account] = accounts[0] if accounts else None

		try:
			validate_ir1_account_mapping_rows(
				[row.as_dict() for row in self.get("accounts") or []],
				account_details,
				self.company,
			)
		except ValueError as error:
			frappe.throw(_(str(error)))

	def _validate_unique_version(self):
		filters = {"company": self.company, "form_version": self.form_version}
		existing = frappe.db.get_value(self.doctype, filters, "name")
		if existing and existing != self.name:
			frappe.throw(
				_("Ya existe un mapeo de cuentas IR-1 para la empresa y versión seleccionadas: {0}.").format(
					existing
				)
			)