import frappe
from frappe import _
from frappe.utils import cint, flt

from erpnext.accounts.doctype.payment_entry.payment_entry import (
	get_payment_entry as get_erpnext_payment_entry,
)

from dgii_encf.dgii_encf.doctype.ecf_document.debit_note_utils import (
	prepare_debit_note_document,
	validate_debit_note_source,
)


def get_single_source_invoice(dunning):
	invoice_names = {
		_get(row, "sales_invoice")
		for row in _get(dunning, "overdue_payments") or []
		if _get(row, "sales_invoice")
	}
	if len(invoice_names) != 1:
		raise ValueError("El Dunning debe incluir una sola factura para generar la nota de débito e-CF 33.")
	return next(iter(invoice_names))


def replace_dunning_deduction_with_debit_note(payment_entry, dunning, debit_note):
	if _get(debit_note, "docstatus") != 1:
		frappe.throw(_("La nota de débito debe estar enviada antes de registrar su pago."))

	if _get(debit_note, "dgii_dunning") != _get(dunning, "name"):
		frappe.throw(_("La nota de débito no pertenece a este Dunning."))

	if _get(debit_note, "return_against") != get_single_source_invoice(dunning):
		frappe.throw(_("La nota de débito no referencia la factura incluida en el Dunning."))

	dunning_name = _get(dunning, "name")
	payment_entry.set(
		"deductions",
		[row for row in payment_entry.get("deductions") or [] if _get(row, "dunning") != dunning_name],
	)

	references = payment_entry.get("references") or []
	if not any(
		_get(row, "reference_doctype") == "Sales Invoice"
		and _get(row, "reference_name") == _get(debit_note, "name")
		for row in references
	):
		payment_entry.append(
			"references",
			{
				"reference_doctype": "Sales Invoice",
				"reference_name": _get(debit_note, "name"),
				"total_amount": _get(debit_note, "grand_total"),
				"outstanding_amount": _get(debit_note, "outstanding_amount"),
				"allocated_amount": _get(debit_note, "outstanding_amount"),
				"due_date": _get(debit_note, "due_date"),
			},
		)

	payment_entry.set_missing_ref_details()
	payment_entry.set_amounts()
	return payment_entry


class DunningDebitNoteMixin:
	def get_unpaid_base_dunning_amount(self, ignore_successors=False):
		debit_note_name = self.get("dgii_debit_note")
		if not debit_note_name:
			return super().get_unpaid_base_dunning_amount(ignore_successors=ignore_successors)

		debit_note = frappe.db.get_value(
			"Sales Invoice",
			debit_note_name,
			["docstatus", "outstanding_amount", "conversion_rate"],
			as_dict=True,
		)
		if not debit_note or debit_note.docstatus != 1:
			return super().get_unpaid_base_dunning_amount(ignore_successors=ignore_successors)

		unpaid_amount = flt(
			flt(debit_note.outstanding_amount) * flt(debit_note.conversion_rate),
			self.precision("base_dunning_amount"),
		)
		if unpaid_amount > 0 and not ignore_successors and self.get_settled_successor():
			return 0.0
		return unpaid_amount


def validate_dunning_type_debit_note_configuration(dunning_type, method=None):
	if not cint(dunning_type.get("dgii_create_debit_note")):
		return

	if not dunning_type.company:
		frappe.throw(_("Configura la empresa del tipo de Dunning antes de habilitar la nota de débito."))

	for fieldname, label in (
		("dgii_mora_debit_note_item", _("Artículo de mora")),
		("dgii_mora_debit_note_taxes_and_charges", _("Plantilla de impuestos de venta")),
		("income_account", _("Cuenta de ingreso")),
		("cost_center", _("Centro de costo")),
	):
		if not dunning_type.get(fieldname):
			frappe.throw(_("{0} es obligatorio para generar la nota de débito.").format(label))

	item = frappe.get_cached_doc("Item", dunning_type.get("dgii_mora_debit_note_item"))
	if item.disabled or item.is_stock_item:
		frappe.throw(_("El artículo de mora debe estar habilitado y no puede controlar inventario."))

	account = frappe.get_cached_doc("Account", dunning_type.get("income_account"))
	if account.company != dunning_type.company or account.root_type != "Income" or account.is_group:
		frappe.throw(_("La cuenta de ingreso de mora debe ser una cuenta de detalle de tipo Ingreso de la empresa."))

	cost_center = frappe.get_cached_doc("Cost Center", dunning_type.get("cost_center"))
	if cost_center.company != dunning_type.company or cost_center.is_group:
		frappe.throw(_("El centro de costo de mora debe ser de detalle y pertenecer a la empresa."))

	tax_template = frappe.get_cached_doc(
		"Sales Taxes and Charges Template", dunning_type.get("dgii_mora_debit_note_taxes_and_charges")
	)
	if tax_template.company != dunning_type.company or tax_template.get("disabled"):
		frappe.throw(_("La plantilla de impuestos debe estar habilitada y pertenecer a la empresa."))


def validate_dunning_debit_note_status(dunning, method=None):
	clear_source_invoice_from_dunning_debit_note_link(dunning)
	if dunning.docstatus != 1 or dunning.status != "Resolved" or not dunning.get("dgii_debit_note"):
		return

	if dunning.get_unpaid_overdue_payments() or dunning.get_unpaid_base_dunning_amount() > 0:
		frappe.throw(_("No puedes resolver el Dunning mientras la factura original o la nota de débito tenga saldo."))


def clear_source_invoice_from_dunning_debit_note_link(dunning, method=None):
	source_invoice_names = {
		_get(row, "sales_invoice")
		for row in dunning.get("overdue_payments") or []
		if _get(row, "sales_invoice")
	}
	if dunning.get("dgii_debit_note") in source_invoice_names:
		dunning.set("dgii_debit_note", None)


def update_linked_dunning_after_debit_note(doc, method=None):
	dunning_name = doc.get("dgii_dunning")
	if not dunning_name:
		return

	dunning = frappe.get_doc("Dunning", dunning_name)
	if dunning.docstatus != 1 or dunning.get("dgii_debit_note") != doc.name:
		return

	from erpnext.accounts.doctype.dunning.dunning import set_dunning_status

	set_dunning_status(
		dunning,
		bool(dunning.get_unpaid_overdue_payments()),
		respect_manual_resolution=False,
	)


def update_linked_dunnings_after_payment(payment_entry, method=None):
	if payment_entry.payment_type != "Receive" or payment_entry.party_type != "Customer":
		return
	if not frappe.db.has_column("Sales Invoice", "dgii_dunning"):
		return

	invoice_names = {
		_get(row, "reference_name")
		for row in payment_entry.get("references") or []
		if _get(row, "reference_doctype") == "Sales Invoice"
	}
	dunning_names = {
		frappe.db.get_value("Sales Invoice", invoice_name, "dgii_dunning")
		for invoice_name in invoice_names
	}
	for dunning_name in dunning_names - {None, ""}:
		dunning = frappe.get_doc("Dunning", dunning_name)
		if dunning.docstatus != 1:
			continue

		from erpnext.accounts.doctype.dunning.dunning import set_dunning_status

		set_dunning_status(
			dunning,
			bool(dunning.get_unpaid_overdue_payments()),
			respect_manual_resolution=False,
		)


def prevent_cancelling_dunning_with_submitted_debit_note(dunning, method=None):
	debit_note_name = dunning.get("dgii_debit_note")
	if not debit_note_name:
		return

	if frappe.db.get_value("Sales Invoice", debit_note_name, "docstatus") == 1:
		frappe.throw(_("Cancela primero la nota de débito mediante el flujo contable y e-CF estándar."))


def create_dunning_debit_note(dunning, method=None):
	if dunning.docstatus != 1 or not dunning.dunning_type:
		return

	dunning_type = frappe.get_cached_doc("Dunning Type", dunning.dunning_type)
	if not cint(dunning_type.get("dgii_create_debit_note")) or flt(dunning.base_dunning_amount) <= 0:
		return

	validate_dunning_type_debit_note_configuration(dunning_type)
	try:
		source_name = get_single_source_invoice(dunning)
	except ValueError as error:
		frappe.throw(_(str(error)), frappe.ValidationError)

	existing_name = dunning.get("dgii_debit_note")
	if existing_name == source_name:
		dunning.db_set("dgii_debit_note", None, update_modified=False)
		dunning.set("dgii_debit_note", None)
		existing_name = None
	existing_name = existing_name or frappe.db.get_value(
		"Sales Invoice", {"dgii_dunning": dunning.name}, "name"
	)
	if existing_name:
		existing = frappe.get_doc("Sales Invoice", existing_name)
		if existing.docstatus == 1 and existing.get("dgii_dunning") == dunning.name:
			return existing.name
		frappe.throw(_("Ya existe una nota de débito vinculada al Dunning; revísala antes de reintentar."))

	source = frappe.get_doc("Sales Invoice", source_name)
	source.check_permission("read")
	if source.customer != dunning.customer or source.company != dunning.company or source.currency != dunning.currency:
		frappe.throw(_("La factura del Dunning debe coincidir con cliente, empresa y moneda."))

	original_ecf = frappe.db.get_value(
		"ECF Document",
		{"sales_invoice": source.name},
		["name", "sales_invoice", "company", "ecf_type", "encf"],
		as_dict=True,
	)
	try:
		validate_debit_note_source(source, original_ecf)
	except ValueError as error:
		frappe.throw(_(str(error)), frappe.ValidationError)

	if not frappe.has_permission("Sales Invoice", "create"):
		frappe.throw(_("No tienes permiso para crear notas de débito."), frappe.PermissionError)

	debit_note = frappe.new_doc("Sales Invoice")
	prepare_debit_note_document(debit_note, source.name, original_ecf.name)
	debit_note.company = dunning.company
	debit_note.customer = dunning.customer
	debit_note.currency = dunning.currency
	debit_note.conversion_rate = dunning.conversion_rate
	debit_note.posting_date = dunning.posting_date
	debit_note.due_date = dunning.posting_date
	debit_note.taxes_and_charges = dunning_type.get("dgii_mora_debit_note_taxes_and_charges")
	debit_note.dgii_dunning = dunning.name
	debit_note.append(
		"items",
		{
			"item_code": dunning_type.get("dgii_mora_debit_note_item"),
			"qty": 1,
			"rate": dunning.dunning_amount,
			"income_account": dunning_type.income_account,
			"cost_center": dunning_type.cost_center,
		},
	)
	debit_note.set_missing_values()
	debit_note.items[0].rate = dunning.dunning_amount
	debit_note.items[0].income_account = dunning_type.income_account
	debit_note.items[0].cost_center = dunning_type.cost_center
	debit_note.calculate_taxes_and_totals()

	precision = dunning.precision("dunning_amount")
	if flt(debit_note.grand_total, precision) != flt(dunning.dunning_amount, precision):
		frappe.throw(
			_("El total de la nota debe coincidir con el cargo de Dunning. Configura una plantilla de impuestos inclusiva o sin impuestos.")
		)

	debit_note.insert()
	debit_note.check_permission("submit")
	dunning.db_set("dgii_debit_note", debit_note.name, update_modified=False)
	debit_note.submit()
	return debit_note.name


@frappe.whitelist()
def get_payment_entry(
	dt,
	dn,
	party_amount=None,
	bank_account=None,
	bank_amount=None,
	party_type=None,
	payment_type=None,
	reference_date=None,
	created_from_payment_request=False,
):
	payment_entry = get_erpnext_payment_entry(
		dt,
		dn,
		party_amount=party_amount,
		bank_account=bank_account,
		bank_amount=bank_amount,
		party_type=party_type,
		payment_type=payment_type,
		reference_date=reference_date,
		created_from_payment_request=created_from_payment_request,
	)
	if dt != "Dunning":
		return payment_entry

	dunning = frappe.get_doc("Dunning", dn)
	if not dunning.get("dgii_debit_note"):
		return payment_entry

	debit_note = frappe.get_doc("Sales Invoice", dunning.get("dgii_debit_note"))
	debit_note.check_permission("read")
	return replace_dunning_deduction_with_debit_note(payment_entry, dunning, debit_note)


def _get(document, fieldname):
	if isinstance(document, dict):
		return document.get(fieldname)
	return getattr(document, fieldname, None)