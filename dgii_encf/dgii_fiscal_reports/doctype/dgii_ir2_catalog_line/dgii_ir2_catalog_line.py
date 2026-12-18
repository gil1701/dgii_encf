import frappe
from frappe import _
from frappe.model.document import Document


class DGIIIR2CatalogLine(Document):
	def validate(self):
		from dgii_encf.dgii_fiscal_reports.ir2_catalog import validate_ir2_catalog_line

		try:
			validate_ir2_catalog_line(self.form_version, self.annex_code, self.line_code, self.line_label)
		except ValueError as error:
			frappe.throw(_(str(error)))
