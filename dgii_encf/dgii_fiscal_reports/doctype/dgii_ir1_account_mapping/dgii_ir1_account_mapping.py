import frappe
from frappe import _
from frappe.model.document import Document

from dgii_encf.dgii_fiscal_reports.ir1_account_mapping import (
	require_taxpayer_id_type,
	validate_ir1_line_catalog_rows,
	validate_ir1_account_mapping_rows,
)
from dgii_encf.dgii_fiscal_reports.ir1_catalog import (
	get_ir1_catalog_line_record_name,
	get_supported_ir1_versions,
	validate_ir1_catalog_line,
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

		previous = self.get_doc_before_save()
		self.catalog_version = str(self.catalog_version or "").strip()
		if self.catalog_version:
			if self.catalog_version not in get_supported_ir1_versions():
				frappe.throw(_("La versión seleccionada no tiene un catálogo DGII instalado."))
			previous_version = (
				getattr(previous, "catalog_version", None) or getattr(previous, "form_version", None)
				if previous
				else None
			)
			if previous_version and previous_version != self.catalog_version:
				frappe.throw(_("Crea un mapeo nuevo para usar otra versión oficial del IR-1."))
			self.form_version = self.catalog_version
			self._prepare_catalog_lines()
		else:
			self.form_version = str(self.form_version or "").strip()
			if not self.form_version:
				frappe.throw(_("Selecciona la versión del formulario IR-1 para cargar sus partidas oficiales."))
			if previous and previous.form_version and previous.form_version != self.form_version:
				frappe.throw(_("Crea un mapeo nuevo para usar otra versión o ejercicio del IR-1."))
			self._validate_line_catalog()
		self._validate_unique_version()
		self._validate_accounts()

	def _validate_line_catalog(self):
		try:
			validate_ir1_line_catalog_rows(self.get("line_catalog") or [])
		except ValueError as error:
			frappe.throw(_(str(error)))

	def _prepare_catalog_lines(self):
		for row in self.get("accounts") or []:
			annex_code = str(row.annex_code or "").strip().upper()
			line_code = str(row.line_code or "").strip()
			line_label = str(row.line_label or "").strip()
			line_catalog = str(row.line_catalog or "").strip()

			if line_catalog:
				catalog_line = frappe.db.get_value(
					"DGII IR1 Catalog Line",
					line_catalog,
					["form_version", "annex_code", "line_code", "line_label"],
					as_dict=True,
				)
				if not catalog_line:
					frappe.throw(_("La partida seleccionada no existe en el catálogo oficial."))
				if catalog_line.form_version != self.catalog_version or catalog_line.annex_code != annex_code:
					frappe.throw(_("La partida seleccionada no coincide con la versión o el anexo de esta fila."))
				line_code = catalog_line.line_code
				line_label = catalog_line.line_label

			try:
				official_line = validate_ir1_catalog_line(
					self.catalog_version, annex_code, line_code, line_label or None
				)
			except ValueError as error:
				frappe.throw(_(str(error)))

			line_catalog_name = get_ir1_catalog_line_record_name(
				self.catalog_version, annex_code, official_line["code"]
			)
			if not line_catalog_name:
				frappe.throw(_("El catálogo IR-1 no está sincronizado; ejecuta migrate antes de crear el mapeo."))
			row.line_catalog = line_catalog_name
			row.line_code = official_line["code"]
			row.line_label = official_line["label"]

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
				catalog_version=self.catalog_version if self.catalog_version in get_supported_ir1_versions() else None,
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