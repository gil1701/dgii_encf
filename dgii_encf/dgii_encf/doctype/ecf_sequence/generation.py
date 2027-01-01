from decimal import Decimal

import frappe
from frappe import _
from frappe.utils import now, now_datetime, today

from dgii_encf.dgii_encf.doctype.ecf_document.validation import (
    amended_purchase_ecf_requires_new_number,
    can_reuse_amended_ecf,
    generate_encf,
    validate_ecf41_supplier_registration,
    validate_ecf_type,
    validate_sales_invoice_note_fields,
    validate_sales_invoice_ecf_type,
    validate_traditional_ncf,
)
from dgii_encf.dgii_encf.doctype.ecf_document.ecf_type_labels import (
    get_ecf_type_description,
)
from dgii_encf.dgii_encf.doctype.ecf_document.submission_policy import (
    deferred_submission_deadline,
    deferred_submission_deadline_status,
    is_minor_expense_auto_submission_ready,
    is_purchase_invoice_auto_submission_ready,
    is_sales_invoice_auto_submission_ready,
    validate_deferred_submission,
)
from dgii_encf.dgii_encf.doctype.ecf_document.xml_generation import is_rfce_required
from dgii_encf.dgii_encf.doctype.ecf_document.technical_contingency_policy import (
    is_contingency_replacement,
    validate_replacement_context,
)
from dgii_encf.dgii_encf.doctype.ecf_settings.feature_control import (
    is_electronic_invoicing_enabled,
    lock_electronic_invoicing_enabled,
)
from dgii_encf.dgii_encf.doctype.ecf_sequence.sales_invoice_tax import (
    exempt_sales_invoice_for_ecf_44,
)


def _deferred_submission_requested(document):
    getter = getattr(document, "get", None)
    value = getter("dgii_deferred_submission") if callable(getter) else getattr(
        document, "dgii_deferred_submission", None
    )
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def default_sales_invoice_ecf_type(ecf_type, is_return, is_debit_note):
    """Use the credit-note e-CF type for Sales Invoice returns."""
    is_credit_note = str(is_return or "").strip().lower() in {"1", "true", "yes", "on"}
    is_debit_note = str(is_debit_note or "").strip().lower() in {"1", "true", "yes", "on"}
    if is_credit_note and not is_debit_note:
        return "34"
    return ecf_type


def apply_sales_invoice_ecf_type_defaults(invoice, method=None):
    if invoice.get("docstatus") not in (None, 0, "0"):
        return

    is_credit_note = str(invoice.get("is_return") or "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    } and str(invoice.get("is_debit_note") or "").strip().lower() not in {
        "1",
        "true",
        "yes",
        "on",
    }
    return_against = invoice.get("return_against")
    if is_credit_note and return_against:
        invoice.set("dgii_contingency_replacement", 0)
        invoice.set("dgii_contingency_record", None)
        invoice.set("dgii_contingency_receipt_number", None)
        invoice.set("dgii_deferred_submission", 0)
        source, linked_ecf = _get_sales_invoice_note_source(return_against)
        if not source:
            frappe.throw(
                _("No se encontró la factura original de la devolución."),
                frappe.ValidationError,
            )
        if linked_ecf:
            invoice.set("dgii_ecf_type", "34")
            invoice.set("dgii_modified_ecf_document", linked_ecf.name)
            invoice.set("dgii_607_modified_ncf", None)
            return
        if source.dgii_encf:
            frappe.throw(
                _("La factura original tiene un e-NCF, pero no se encontró su ECF Document asociado."),
                frappe.ValidationError,
            )
        if source.dgii_607_ncf:
            try:
                modified_ncf = validate_traditional_ncf(source.dgii_607_ncf)
            except ValueError as error:
                frappe.throw(_(str(error)), frappe.ValidationError)
            invoice.set("dgii_ecf_type", "34")
            invoice.set("dgii_modified_ecf_document", None)
            invoice.set("dgii_607_modified_ncf", modified_ncf)
            return

        invoice.set("dgii_ecf_type", None)
        invoice.set("dgii_modified_ecf_document", None)
        invoice.set("dgii_607_modified_ncf", None)
        invoice.set("dgii_modification_code", None)
        invoice.set("dgii_modification_reason", None)
        return

    ecf_type = default_sales_invoice_ecf_type(
        invoice.get("dgii_ecf_type"),
        invoice.get("is_return"),
        invoice.get("is_debit_note"),
    )
    if ecf_type != invoice.get("dgii_ecf_type"):
        invoice.set("dgii_ecf_type", ecf_type)


def validate_sales_invoice_ecf(invoice, method=None):
    deferred_submission = _deferred_submission_requested(invoice)
    if not is_electronic_invoicing_enabled(invoice.company):
        if deferred_submission:
            frappe.throw(
                _("No se puede usar el envío diferido mientras la facturación electrónica esté pausada."),
                frappe.ValidationError,
            )
        if is_contingency_replacement(getattr(invoice, "dgii_contingency_replacement", 0)):
            frappe.throw(
                _("Activa la facturación electrónica para emitir el e-CF de reemplazo de contingencia."),
                frappe.ValidationError,
            )
        return

    try:
        ecf_type = validate_sales_invoice_ecf_type(
            invoice.get("dgii_ecf_type"),
            invoice.get("is_return"),
            invoice.get("is_debit_note"),
        )
    except ValueError as error:
        frappe.throw(_(str(error)), frappe.ValidationError)

    if deferred_submission:
        _validate_deferred_submission_request(invoice, ecf_type)

    try:
        if is_contingency_replacement(invoice.get("dgii_contingency_replacement")):
            if not ecf_type:
                frappe.throw(
                    _("Selecciona el tipo de e-CF para emitir el reemplazo del comprobante físico."),
                    frappe.ValidationError,
                )
            if invoice.get("amended_from"):
                frappe.throw(
                    _("Un reemplazo de contingencia no puede ser una factura rectificativa."),
                    frappe.ValidationError,
                )
            _validate_contingency_replacement(invoice)
        elif invoice.get("dgii_contingency_record") or invoice.get("dgii_contingency_receipt_number"):
            frappe.throw(
                _("Marca la factura como reemplazo de contingencia para utilizar sus referencias."),
                frappe.ValidationError,
            )
        elif ecf_type in {"33", "34"}:
            _validate_sales_invoice_note(invoice, ecf_type)
    except frappe.ValidationError:
        if deferred_submission:
            return
        raise


def _validate_deferred_submission_request(invoice, ecf_type=None):
    if not ecf_type:
        try:
            ecf_type = validate_sales_invoice_ecf_type(
                invoice.get("dgii_ecf_type"),
                invoice.get("is_return"),
                invoice.get("is_debit_note"),
            )
        except ValueError as error:
            frappe.throw(_(str(error)), frappe.ValidationError)
    if is_contingency_replacement(invoice.get("dgii_contingency_replacement")):
        frappe.throw(
            _("Un reemplazo de comprobante físico por contingencia no puede emitirse en modalidad diferida."),
            frappe.ValidationError,
        )
    settings = frappe.get_cached_doc("ECF Settings", invoice.company)
    try:
        validate_deferred_submission(
            True,
            ecf_type,
            settings.environment,
            settings.dgii_deferred_submission_authorized,
        )
        from dgii_encf.dgii_encf.doctype.ecf_document.deferred_submission_policy import (
            validate_consultation_base_url,
        )

        validate_consultation_base_url(settings.deferred_submission_public_base_url)
        if is_rfce_required(
            ecf_type,
            invoice.get("currency"),
            invoice.get("grand_total"),
            invoice.get("dgii_contingency_replacement"),
        ):
            frappe.throw(
                _(
                    "El e-CF 32 menor a RD$250,000 se transmite como RFCE, cuyo formato no admite el indicador de envío diferido."
                ),
                frappe.ValidationError,
            )
    except ValueError as error:
        frappe.throw(_(str(error)), frappe.ValidationError)


def _validate_and_generate_deferred_sales_invoice_ecf(invoice, method=None):
    validate_sales_invoice_ecf(invoice, method)
    result = _generate_and_sign_sales_invoice_ecf(invoice)
    if not result:
        frappe.throw(
            _("No se creó el documento e-CF para la factura diferida."),
            frappe.ValidationError,
        )
    return result


def _validate_contingency_replacement(invoice):
    contingency_name = invoice.get("dgii_contingency_record")
    if not contingency_name:
        frappe.throw(
            _("Selecciona el registro de contingencia técnica."),
            frappe.ValidationError,
        )
    contingency = frappe.get_doc("ECF Technical Contingency", contingency_name)
    try:
        validate_replacement_context(
            contingency_status=contingency.status,
            contingency_company=contingency.company,
            invoice_company=invoice.company,
            exit_date=contingency.ofv_exit_date,
            receipts=contingency.receipts,
            receipt_number=invoice.get("dgii_contingency_receipt_number"),
            ecf_type=invoice.get("dgii_ecf_type"),
            invoice_name=invoice.name,
            now=now_datetime(),
        )
    except ValueError as error:
        frappe.throw(_(str(error)), frappe.ValidationError)


def apply_sales_invoice_ecf_44_exemption(invoice, method=None):
    if not is_electronic_invoicing_enabled(invoice.company):
        return False
    return exempt_sales_invoice_for_ecf_44(invoice)


def _validate_sales_invoice_note(invoice, ecf_type):
    try:
        modification_code, reason = validate_sales_invoice_note_fields(
            ecf_type,
            invoice.get("dgii_modification_code"),
            invoice.get("dgii_modification_reason"),
        )
    except ValueError as error:
        frappe.throw(_(str(error)), frappe.ValidationError)
    invoice.dgii_modification_code = {
        "1": "1 - Anula el NCF modificado (anulación total)",
        "2": "2 - Corrige el texto del comprobante fiscal modificado",
        "3": "3 - Corrige los montos del NCF modificado",
    }[modification_code]

    return_against = invoice.get("return_against")
    if not return_against:
        frappe.throw(
            _("La nota e-CF debe estar relacionada con su factura original."),
            frappe.ValidationError,
        )

    original_invoice, modified = _get_sales_invoice_note_source(return_against)
    if not original_invoice:
        frappe.throw(
            _("No se encontró la factura original de la nota e-CF."),
            frappe.ValidationError,
        )

    if (
        original_invoice.docstatus != 1
        or original_invoice.company != invoice.company
        or original_invoice.customer != invoice.customer
        or int(original_invoice.is_return or 0)
        or int(original_invoice.is_debit_note or 0)
    ):
        frappe.throw(
            _("La factura original debe estar enviada y pertenecer al mismo cliente y empresa."),
            frappe.ValidationError,
        )

    if modified:
        modified_name = invoice.get("dgii_modified_ecf_document")
        if modified_name and modified_name != modified.name:
            frappe.throw(
                _("El e-CF modificado debe corresponder a la factura original indicada."),
                frappe.ValidationError,
            )
        if modified.company != invoice.company or modified.sales_invoice != return_against or not modified.encf:
            frappe.throw(
                _("El e-CF modificado debe pertenecer a la factura original y a la misma empresa."),
                frappe.ValidationError,
            )
        if ecf_type == "34" and modified.dgii_status not in {"Aceptado", "Aceptado condicional"}:
            frappe.throw(
                _("El e-CF original debe estar aceptado o aceptado condicionalmente por DGII antes de emitir la nota de crédito."),
                frappe.ValidationError,
            )
        if original_invoice.dgii_encf and original_invoice.dgii_encf != modified.encf:
            frappe.throw(
                _("El e-NCF de la factura no coincide con su ECF Document asociado."),
                frappe.ValidationError,
            )
        invoice.dgii_modified_ecf_document = modified.name
        invoice.dgii_607_modified_ncf = None
        invoice.dgii_modification_reason = reason
        return

    if original_invoice.dgii_encf:
        frappe.throw(
            _("La factura original tiene un e-NCF, pero no se encontró su ECF Document asociado."),
            frappe.ValidationError,
        )

    if ecf_type != "34" or not original_invoice.dgii_607_ncf:
        frappe.throw(
            _("La factura original debe tener un e-CF asociado o un NCF tradicional válido antes de emitir la nota."),
            frappe.ValidationError,
        )
    try:
        modified_ncf = validate_traditional_ncf(original_invoice.dgii_607_ncf)
    except ValueError as error:
        frappe.throw(_(str(error)), frappe.ValidationError)

    modified_name = invoice.get("dgii_modified_ecf_document")
    if modified_name:
        frappe.throw(
            _("No enlaces un ECF Document cuando la factura original tiene un NCF tradicional."),
            frappe.ValidationError,
        )
    supplied_ncf = invoice.get("dgii_607_modified_ncf")
    if supplied_ncf:
        try:
            if validate_traditional_ncf(supplied_ncf) != modified_ncf:
                frappe.throw(
                    _("El NCF modificado debe coincidir con el NCF de la factura original."),
                    frappe.ValidationError,
                )
        except ValueError as error:
            frappe.throw(_(str(error)), frappe.ValidationError)
    invoice.dgii_607_modified_ncf = modified_ncf
    invoice.dgii_modification_reason = reason


def _get_sales_invoice_note_source(source_name):
    source = frappe.db.get_value(
        "Sales Invoice",
        source_name,
        [
            "name",
            "docstatus",
            "company",
            "customer",
            "is_return",
            "is_debit_note",
            "dgii_encf",
            "dgii_607_ncf",
            "posting_date",
            "grand_total",
        ],
        as_dict=True,
    )
    if not source:
        return None, None
    linked_ecf = frappe.db.get_value(
        "ECF Document",
        {"sales_invoice": source_name},
        ["name", "company", "sales_invoice", "ecf_type", "encf", "issue_date", "grand_total", "dgii_status"],
        as_dict=True,
    )
    return source, linked_ecf


def _physical_receipt_type_for_ecf(ecf_type):
    from dgii_encf.dgii_encf.doctype.ecf_document.technical_contingency_policy import PHYSICAL_RECEIPT_ECF_TYPES

    ecf_type_str = str(ecf_type or "").strip()
    for receipt_type, mapped_ecf_type in PHYSICAL_RECEIPT_ECF_TYPES.items():
        if mapped_ecf_type == ecf_type_str:
            return receipt_type
    return None


def _issue_physical_receipt_during_contingency(invoice, contingency_name):
    from dgii_encf.dgii_encf.doctype.ecf_physical_sequence.ecf_physical_sequence import (
        reserve_next_physical_receipt_number,
    )

    ecf_type = str(invoice.get("dgii_ecf_type") or "").strip()
    receipt_type = _physical_receipt_type_for_ecf(ecf_type)
    if not receipt_type:
        frappe.throw(
            _("El tipo de e-CF {0} no tiene equivalencia Serie B para emitir durante contingencia.").format(
                ecf_type or ""
            ),
            frappe.ValidationError,
        )

    try:
        ncf = reserve_next_physical_receipt_number(
            invoice.company,
            receipt_type,
            issue_date=invoice.get("posting_date"),
        )
    except ValueError as error:
        frappe.throw(_(str(error)), frappe.ValidationError)

    invoice.dgii_encf = ncf
    invoice.dgii_607_ncf = ncf
    frappe.db.set_value(
        "Sales Invoice",
        invoice.name,
        {"dgii_encf": ncf, "dgii_607_ncf": ncf},
        update_modified=False,
    )

    contingency = frappe.get_doc("ECF Technical Contingency", contingency_name)
    contingency.append(
        "receipts",
        {
            "receipt_type": receipt_type,
            "receipt_number": ncf,
            "issue_date": invoice.get("posting_date"),
            "amount": abs(float(invoice.get("grand_total") or 0)),
            "source_sales_invoice": invoice.name,
        },
    )
    contingency.save(ignore_permissions=True)
    return ncf


def generate_ecf_for_sales_invoice(invoice, method=None):
    if not is_electronic_invoicing_enabled(invoice.company):
        return
    deferred_submission = _deferred_submission_requested(invoice)
    if not invoice.get("dgii_ecf_type") and not deferred_submission:
        return
    if not is_contingency_replacement(invoice.get("dgii_contingency_replacement")) and invoice.get("dgii_ecf_type"):
        active_contingency = frappe.db.get_value(
            "ECF Technical Contingency",
            {"company": invoice.company, "status": "En contingencia"},
            "name",
        )
        if active_contingency:
            _issue_physical_receipt_during_contingency(invoice, active_contingency)
            return
    if deferred_submission:
        _validate_deferred_submission_request(invoice)
        from dgii_encf.dgii_encf.doctype.ecf_document.deferred_submission import (
            AUTOMATIC_GENERATION_FAILURE_REASON,
            create_deferred_temporary_document,
        )
        from dgii_encf.dgii_encf.doctype.ecf_document.deferred_submission_policy import (
            run_generation_with_fallback,
        )

        savepoint_name = "dgii_deferred_ecf_generation"

        def create_temporary_document(error):
            invoice.dgii_encf = None
            frappe.log_error(
                title="No se pudo generar el e-CF diferido",
                message=f"Factura: {invoice.name}\n{frappe.get_traceback()}",
            )
            create_deferred_temporary_document(invoice, AUTOMATIC_GENERATION_FAILURE_REASON)
            return None

        result = run_generation_with_fallback(
            lambda: frappe.db.savepoint(savepoint_name),
            lambda: frappe.db.rollback(save_point=savepoint_name),
            lambda: _validate_and_generate_deferred_sales_invoice_ecf(invoice, method),
            create_temporary_document,
        )
        if result is None:
            return
        ecf_document_name, ecf_document = result
        temporary_document_name = frappe.db.get_value(
            "ECF Deferred Submission", {"sales_invoice": invoice.name}, "name"
        )
        if temporary_document_name and ecf_document_name:
            frappe.db.set_value(
                "ECF Deferred Submission",
                temporary_document_name,
                "ecf_document",
                ecf_document_name,
                update_modified=False,
            )
    else:
        validate_sales_invoice_ecf(invoice, method)
        generation_result = _generate_and_sign_sales_invoice_ecf(invoice)
        if not generation_result:
            return
        ecf_document_name, ecf_document = generation_result

    if not ecf_document_name:
        return

    if is_sales_invoice_auto_submission_ready(
        ecf_document.ecf_type,
        ecf_document.dgii_status,
        ecf_document.signed_xml,
        deferred_submission=deferred_submission,
    ):
        frappe.enqueue(
            "dgii_encf.dgii_encf.doctype.ecf_document.ecf_document.process_sales_invoice_ecf_submission",
            queue="long",
            timeout=300,
            enqueue_after_commit=True,
            name=ecf_document_name,
        )


def _generate_and_sign_sales_invoice_ecf(invoice):
    original_user = frappe.session.user
    frappe.set_user("Administrator")
    try:
        _generate_ecf_for_source(
            invoice,
            source_doctype="Sales Invoice",
            type_field="dgii_ecf_type",
            encf_field="dgii_encf",
            source_field="sales_invoice",
            allowed_types={"31", "32", "33", "34", "44", "45", "46"},
        )
        ecf_document_name = frappe.db.get_value("ECF Document", {"sales_invoice": invoice.name}, "name")
        if not ecf_document_name:
            return

        from dgii_encf.dgii_encf.doctype.ecf_document.ecf_document import (
            generate_ecf_xml_for_document,
            sign_ecf_xml,
        )

        ecf_document = frappe.get_doc("ECF Document", ecf_document_name)
        if not ecf_document.generated_xml:
            generate_ecf_xml_for_document(ecf_document_name)
        ecf_document.reload()
        if not ecf_document.signed_xml:
            sign_ecf_xml(ecf_document_name)
        ecf_document.reload()
    finally:
        frappe.set_user(original_user)
    return ecf_document_name, ecf_document


def generate_ecf_for_purchase_invoice(invoice, method=None):
    if not is_electronic_invoicing_enabled(invoice.company):
        return
    ecf_type = str(invoice.get("dgii_generate_ecf_type") or "")
    if not ecf_type:
        return

    original_user = frappe.session.user
    frappe.set_user("Administrator")
    try:
        _generate_ecf_for_source(
            invoice,
            source_doctype="Purchase Invoice",
            type_field="dgii_generate_ecf_type",
            encf_field="dgii_generated_encf",
            source_field="purchase_invoice",
            allowed_types={"34", "41", "47"},
        )
        ecf_document_name = frappe.db.get_value(
            "ECF Document", {"purchase_invoice": invoice.name}, "name"
        )
        if not ecf_document_name:
            return

        from dgii_encf.dgii_encf.doctype.ecf_document.ecf_document import (
            generate_ecf_xml_for_document,
            sign_ecf_xml,
        )

        ecf_document = frappe.get_doc("ECF Document", ecf_document_name)
        if not ecf_document.generated_xml:
            generate_ecf_xml_for_document(ecf_document_name)
        ecf_document.reload()
        if not ecf_document.signed_xml:
            sign_ecf_xml(ecf_document_name)
        ecf_document.reload()

        if is_purchase_invoice_auto_submission_ready(
            ecf_document.ecf_type,
            ecf_document.dgii_status,
            ecf_document.signed_xml,
        ):
            frappe.enqueue(
                "dgii_encf.dgii_encf.doctype.ecf_document.ecf_document.process_purchase_invoice_ecf_submission",
                queue="long",
                timeout=300,
                enqueue_after_commit=True,
                name=ecf_document_name,
            )
    finally:
        frappe.set_user(original_user)


def generate_ecf_for_minor_expense(expense, method=None):
    if not is_electronic_invoicing_enabled(expense.company):
        return
    ecf_type = str(expense.get("dgii_ecf_type") or "")
    if not ecf_type:
        return

    original_user = frappe.session.user
    frappe.set_user("Administrator")
    try:
        _generate_ecf_for_source(
            expense,
            source_doctype="ECF Minor Expense",
            type_field="dgii_ecf_type",
            encf_field="dgii_encf",
            source_field="minor_expense",
            allowed_types={"43"},
        )
        ecf_document_name = frappe.db.get_value(
            "ECF Document", {"minor_expense": expense.name}, "name"
        )
        if not ecf_document_name:
            return

        from dgii_encf.dgii_encf.doctype.ecf_document.ecf_document import (
            generate_ecf_xml_for_document,
            sign_ecf_xml,
        )

        ecf_document = frappe.get_doc("ECF Document", ecf_document_name)
        if not ecf_document.generated_xml:
            generate_ecf_xml_for_document(ecf_document_name)
        ecf_document.reload()
        if not ecf_document.signed_xml:
            sign_ecf_xml(ecf_document_name)
        ecf_document.reload()

        if is_minor_expense_auto_submission_ready(
            ecf_document.ecf_type,
            ecf_document.dgii_status,
            ecf_document.signed_xml,
        ):
            frappe.enqueue(
                "dgii_encf.dgii_encf.doctype.ecf_document.ecf_document.process_minor_expense_ecf_submission",
                queue="long",
                timeout=300,
                enqueue_after_commit=True,
                name=ecf_document_name,
            )
    finally:
        frappe.set_user(original_user)


def _generate_ecf_for_source(source, source_doctype, type_field, encf_field, source_field, allowed_types):
    """Reserve an authorized e-NCF and create its draft record on source submit."""
    if not lock_electronic_invoicing_enabled(source.company):
        return

    ecf_type = source.get(type_field)
    if not ecf_type:
        return

    try:
        ecf_type = validate_ecf_type(ecf_type)
    except ValueError as error:
        frappe.throw(_(str(error)), frappe.ValidationError)
    if ecf_type not in allowed_types:
        frappe.throw(
            _("El tipo de e-CF {0} no puede emitirse desde {1}.").format(ecf_type, source_doctype),
            frappe.ValidationError,
        )

    buyer_rnc, buyer_name = _source_buyer(source, source_doctype)
    if ecf_type == "41":
        supplier_not_registered = frappe.db.get_value("Supplier", source.supplier, "dgii_not_registered")
        try:
            validate_ecf41_supplier_registration(supplier_not_registered)
        except ValueError as error:
            frappe.throw(_(str(error)), frappe.ValidationError)
        if not buyer_rnc or not buyer_name:
            frappe.throw(
                _("El e-CF 41 requiere la cédula/RNC (9 u 11 dígitos) y el nombre del proveedor informal."),
                frappe.ValidationError,
            )

    frappe.db.sql(f"SELECT name FROM `tab{source_doctype}` WHERE name = %s FOR UPDATE", (source.name,))
    existing = frappe.db.get_value(
        "ECF Document",
        {source_field: source.name},
        ["ecf_type", "encf", "contingency_replacement", "deferred_submission"],
        as_dict=True,
    )
    if existing:
        if existing.ecf_type != ecf_type:
            frappe.throw(_("El documento ya tiene un e-CF de otro tipo asociado."), frappe.ValidationError)
        source_is_replacement = is_contingency_replacement(
            source.get("dgii_contingency_replacement") if source_doctype == "Sales Invoice" else 0
        )
        if is_contingency_replacement(existing.contingency_replacement) != source_is_replacement:
            frappe.throw(
                _("La clasificación de reemplazo de contingencia no coincide con el e-CF ya asociado."),
                frappe.ValidationError,
            )
        source_deferred_submission = _deferred_submission_requested(source)
        if source_doctype == "Sales Invoice" and bool(existing.deferred_submission) != source_deferred_submission:
            frappe.throw(
                _("La modalidad de envío diferido no coincide con el e-CF ya asociado."),
                frappe.ValidationError,
            )
        source.db_set(encf_field, existing.encf, update_modified=False)
        return

    amended_from = source.get("amended_from")
    if amended_from:
        frappe.db.sql(f"SELECT name FROM `tab{source_doctype}` WHERE name = %s FOR UPDATE", (amended_from,))
        amended_ecf = frappe.db.get_value(
            "ECF Document",
            {source_field: amended_from},
            [
                "name",
                "ecf_type",
                "encf",
                "signed_xml",
                "submission_xml",
                "dgii_status",
                "track_id",
                "sequence_usage_status",
                "commercial_status",
                "commercial_approval_file",
                "commercial_approval_received_at",
            ],
            as_dict=True,
        )
        if amended_purchase_ecf_requires_new_number(amended_ecf, ecf_type):
            reuse_reserved_number = False
        else:
            try:
                reuse_reserved_number = can_reuse_amended_ecf(amended_ecf, ecf_type)
            except ValueError as error:
                frappe.throw(_(str(error)), frappe.ValidationError)
        if reuse_reserved_number:
            ecf_document = _reassign_amended_ecf(
                amended_ecf,
                source,
                source_field,
                encf_field,
                buyer_rnc,
                buyer_name,
                ecf_type,
            )
            _generate_xml_if_configured(ecf_document, ecf_type, source.company)
            return

    try:
        grand_total = _source_total(source, source_doctype)
    except ValueError as error:
        frappe.throw(_(str(error)), frappe.ValidationError)
    if ecf_type == "34":
        grand_total = abs(grand_total)
    sequence = _reserve_sequence_number(source.company, ecf_type)
    encf = generate_encf(ecf_type, sequence.next_number)
    if ecf_type in {"46", "47"}:
        buyer_rnc = ""
    deferred_submission = source_doctype == "Sales Invoice" and _deferred_submission_requested(source)

    document_values = {
        "doctype": "ECF Document",
        "company": source.company,
        source_field: source.name,
        "ecf_type": ecf_type,
        "ecf_type_description": get_ecf_type_description(ecf_type),
        "encf": encf,
        "ecf_sequence": sequence.name,
        "sequence_expiry_date": sequence.expiry_date,
        "issue_date": source.get("posting_date") or source.get("transaction_date") or today(),
        "buyer_rnc": buyer_rnc,
        "buyer_name": buyer_name,
        "currency": source.get("currency") or "DOP",
        "grand_total": grand_total,
    }
    if source_doctype == "Sales Invoice":
        is_replacement = is_contingency_replacement(
            source.get("dgii_contingency_replacement")
        )
        document_values.update({
            "recipient_directory_status": "No consultado",
            "buyer_delivery_status": (
                "No requerida: reemplazo de contingencia" if is_replacement else "Pendiente"
            ),
            "contingency_replacement": int(is_replacement),
            "contingency_record": source.get("dgii_contingency_record") if is_replacement else None,
            "contingency_receipt_number": (
                str(source.get("dgii_contingency_receipt_number") or "").strip() if is_replacement else None
            ),
            "deferred_submission": int(deferred_submission),
        })
        if deferred_submission:
            settings = frappe.get_cached_doc("ECF Settings", source.company)
            try:
                deadline = deferred_submission_deadline(
                    source.get("posting_date") or source.get("transaction_date") or today(),
                    source.get("posting_time") or now_datetime().time(),
                    settings.dgii_deferred_submission_deadline_hours,
                )
            except ValueError as error:
                frappe.throw(_(str(error)), frappe.ValidationError)
            document_values.update(
                {
                    "deferred_submission": 1,
                    "deferred_submission_deadline_hours": int(
                        settings.dgii_deferred_submission_deadline_hours or 24
                    ),
                    "deferred_submission_deadline_at": deadline,
                    "deferred_submission_deadline_status": deferred_submission_deadline_status(
                        deadline, now_datetime()
                    ),
                }
            )
    if source_doctype == "Sales Invoice" and ecf_type == "46":
        export_country = _sales_invoice_export_country(source)
        if export_country:
            document_values["buyer_country"] = export_country
            document_values["export_destination_country"] = export_country
    if (
        source_doctype == "Sales Invoice"
        and ecf_type in {"33", "34"}
        and not is_contingency_replacement(source.get("dgii_contingency_replacement"))
    ):
        document_values.update(_sales_invoice_note_reference(source))
        document_values.update(
            {
                "modification_code": source.get("dgii_modification_code"),
                "modification_reason": source.get("dgii_modification_reason"),
            }
        )
    elif source_doctype == "Purchase Invoice" and ecf_type == "34":
        document_values.update(_purchase_invoice_note_reference(source))
        document_values.update(
            {
                "modification_code": source.get("dgii_generated_modification_code"),
                "modification_reason": source.get("dgii_generated_modification_reason"),
            }
        )
    ecf_document = frappe.get_doc(document_values)
    ecf_document.insert(ignore_permissions=True)
    source.db_set(encf_field, encf, update_modified=False)
    if source_doctype == "Sales Invoice" and is_contingency_replacement(
        source.get("dgii_contingency_replacement")
    ):
        _record_contingency_replacement(source, ecf_document)
    _generate_xml_if_configured(ecf_document, ecf_type, source.company)


def _record_contingency_replacement(invoice, ecf_document):
    contingency = frappe.get_doc("ECF Technical Contingency", invoice.dgii_contingency_record)
    receipt_number = str(invoice.dgii_contingency_receipt_number or "").strip()
    receipt = next(
        (
            row
            for row in contingency.receipts
            if str(row.receipt_number or "").strip() == receipt_number
        ),
        None,
    )
    if not receipt:
        frappe.throw(
            _("No se encontró el comprobante físico al que corresponde el e-CF de reemplazo."),
            frappe.ValidationError,
        )
    if receipt.replacement_sales_invoice and receipt.replacement_sales_invoice != invoice.name:
        frappe.throw(
            _("El comprobante físico ya tiene asociada otra factura e-CF de reemplazo."),
            frappe.ValidationError,
        )
    receipt.replacement_sales_invoice = invoice.name
    receipt.replacement_ecf_document = ecf_document.name
    contingency.save(ignore_permissions=True)


def _reassign_amended_ecf(
    amended_ecf,
    source,
    source_field,
    encf_field,
    buyer_rnc,
    buyer_name,
    ecf_type,
):
    """Move an unused reservation to its amended source and discard any unsigned XML."""
    ecf_document = frappe.get_doc("ECF Document", amended_ecf.name)
    setattr(ecf_document, source_field, source.name)
    ecf_document.issue_date = source.get("posting_date") or source.get("transaction_date") or today()
    ecf_document.buyer_rnc = "" if ecf_type in {"46", "47"} else buyer_rnc
    ecf_document.buyer_name = buyer_name
    ecf_document.currency = source.get("currency") or "DOP"
    ecf_document.grand_total = _source_total(source, source.doctype)
    if ecf_type == "34":
        ecf_document.grand_total = abs(ecf_document.grand_total)
    if (
        source.doctype == "Sales Invoice"
        and ecf_type in {"33", "34"}
        and not is_contingency_replacement(source.get("dgii_contingency_replacement"))
    ):
        ecf_document.update(_sales_invoice_note_reference(source))
        ecf_document.modification_code = source.get("dgii_modification_code")
        ecf_document.modification_reason = source.get("dgii_modification_reason")
    ecf_document.generated_xml = None
    ecf_document.xml_validation_status = "Pendiente"
    ecf_document.signed_xml = None
    ecf_document.submission_xml = None
    ecf_document.security_code = None
    ecf_document.dgii_response_message = None
    ecf_document.track_id = None
    ecf_document.sequence_usage_status = "No informado"
    if source.doctype == "Sales Invoice":
        ecf_document.recipient_directory_status = "No consultado"
        ecf_document.recipient_directory_entry = None
        ecf_document.recipient_directory_checked_at = None
        ecf_document.buyer_delivery_status = "Pendiente"
        ecf_document.recipient_delivery_at = None
        ecf_document.recipient_acknowledgement_file = None
        ecf_document.recipient_delivery_message = None
    ecf_document.save(ignore_permissions=True)
    source.db_set(encf_field, ecf_document.encf, update_modified=False)
    return ecf_document


def _sales_invoice_note_reference(source):
    return_against = source.get("return_against")
    original_invoice, modified = _get_sales_invoice_note_source(return_against) if return_against else (None, None)
    if not original_invoice:
        frappe.throw(
            _("La nota e-CF debe estar relacionada con su factura original."),
            frappe.ValidationError,
        )
    modified_name = source.get("dgii_modified_ecf_document")
    if modified:
        if modified_name and modified_name != modified.name:
            frappe.throw(
                _("El e-CF modificado debe corresponder a la factura original indicada."),
                frappe.ValidationError,
            )
        if modified.company != source.company or modified.sales_invoice != return_against:
            frappe.throw(
                _("El e-CF modificado debe pertenecer a la factura original y a la misma empresa."),
                frappe.ValidationError,
            )
        return {
            "modified_ecf_document": modified.name,
            "modified_ecf_encf": modified.encf,
            "modified_ecf_issue_date": modified.issue_date,
            "modified_ecf_total": abs(Decimal(str(modified.grand_total or 0))),
        }

    if original_invoice.dgii_encf:
        frappe.throw(
            _("La factura original tiene un e-NCF, pero no se encontró su ECF Document asociado."),
            frappe.ValidationError,
        )
    if source.get("dgii_ecf_type") != "34" or not original_invoice.dgii_607_ncf:
        frappe.throw(
            _("La nota e-CF 34 requiere el e-CF o el NCF tradicional original modificado."),
            frappe.ValidationError,
        )
    try:
        modified_ncf = validate_traditional_ncf(original_invoice.dgii_607_ncf)
    except ValueError as error:
        frappe.throw(_(str(error)), frappe.ValidationError)
    if modified_name:
        frappe.throw(
            _("No enlaces un ECF Document cuando la factura original tiene un NCF tradicional."),
            frappe.ValidationError,
        )
    if source.get("dgii_607_modified_ncf"):
        try:
            if validate_traditional_ncf(source.get("dgii_607_modified_ncf")) != modified_ncf:
                frappe.throw(
                    _("El NCF modificado debe coincidir con el NCF de la factura original."),
                    frappe.ValidationError,
                )
        except ValueError as error:
            frappe.throw(_(str(error)), frappe.ValidationError)

    return {
        "modified_ecf_encf": modified_ncf,
        "modified_ecf_issue_date": original_invoice.posting_date,
        "modified_ecf_total": abs(Decimal(str(original_invoice.grand_total or 0))),
    }


def _purchase_invoice_note_reference(source):
    return_against = source.get("return_against")
    if not return_against:
        frappe.throw(
            _("La devolución de compra e-CF 34 debe indicar la factura original."),
            frappe.ValidationError,
        )
    original_invoice = frappe.get_doc("Purchase Invoice", return_against)
    ecf_documents = frappe.get_all(
        "ECF Document",
        filters={"purchase_invoice": original_invoice.name, "ecf_type": "41"},
        fields=["name"],
        limit_page_length=2,
    )
    if len(ecf_documents) != 1:
        frappe.throw(
            _("La factura original debe tener un único e-CF 41 propio asociado."),
            frappe.ValidationError,
        )
    modified = frappe.get_doc("ECF Document", ecf_documents[0].name)
    if modified.dgii_status not in {"Aceptado", "Aceptado condicional"}:
        frappe.throw(
            _("El e-CF 41 original debe estar aceptado por DGII antes de emitir la nota."),
            frappe.ValidationError,
        )
    return {
        "modified_ecf_document": modified.name,
        "modified_ecf_encf": modified.encf,
        "modified_ecf_issue_date": modified.issue_date,
        "modified_ecf_total": abs(Decimal(str(modified.grand_total or 0))),
    }


def _generate_xml_if_configured(ecf_document, ecf_type, company):
    if ecf_type in {"31", "32", "33", "34", "41", "44", "45", "46", "47"}:
        if not frappe.db.exists("ECF Settings", company):
            frappe.throw(
                _("Configura la ficha Configuración e-CF de la empresa antes de emitir un e-CF de venta."),
                frappe.ValidationError,
            )

        from dgii_encf.dgii_encf.doctype.ecf_document.ecf_document import generate_ecf_xml_for_document

        generate_ecf_xml_for_document(ecf_document.name)
    elif ecf_type == "43" and frappe.db.exists("ECF Settings", company):
        from dgii_encf.dgii_encf.doctype.ecf_document.ecf_document import generate_ecf_xml_for_document

        generate_ecf_xml_for_document(ecf_document.name)


def _source_buyer(source, source_doctype):
    if source_doctype == "Sales Invoice":
        party_doctype = "Customer"
        party_name = source.customer
        tax_id = source.get("tax_id")
        buyer_name = source.get("customer_name")
    elif source_doctype == "Purchase Invoice":
        party_doctype = "Supplier"
        party_name = source.supplier
        tax_id = None
        buyer_name = source.get("supplier_name")
    else:
        return "", ""
    party = frappe.get_cached_doc(party_doctype, party_name)
    tax_id = tax_id or party.get("tax_id")
    digits = "".join(character for character in str(tax_id or "") if "0" <= character <= "9")
    return (digits if len(digits) in {9, 11} else ""), buyer_name or party.get("customer_name") or party.get("supplier_name") or party.name


def _sales_invoice_export_country(invoice):
    address_candidates = [
        invoice.get("shipping_address_name"),
        invoice.get("customer_address"),
    ]
    if invoice.get("customer"):
        customer_address = frappe.get_cached_value(
            "Customer", invoice.customer, "customer_primary_address"
        )
        address_candidates.append(customer_address)
    for address_name in address_candidates:
        if not address_name:
            continue
        country = str(
            frappe.get_cached_value("Address", address_name, "country") or ""
        ).strip()
        if country:
            return country
    return ""


def _source_total(source, source_doctype):
    total = source.get("grand_total") or 0
    ecf_type = str(
        source.get("dgii_generate_ecf_type")
        if source_doctype == "Purchase Invoice"
        else source.get("dgii_ecf_type") or ""
    )
    purchase_withholding = source_doctype == "Purchase Invoice" and ecf_type in {"34", "41", "47"}
    sales_invoice = source_doctype == "Sales Invoice"
    if purchase_withholding or sales_invoice:
        from dgii_encf.dgii_encf.doctype.ecf_sequence.tax_integration import (
            annotate_native_withholding_types,
            ecf_gross_totals,
            map_native_withholding_allocations,
            native_withholding_account_types_for_invoice,
        )

        account_types = native_withholding_account_types_for_invoice(source, source_doctype)
        tax_rows = annotate_native_withholding_types(source.get("taxes") or [], account_types, source_doctype)
        allocations = map_native_withholding_allocations(
            source.get("items") or [],
            tax_rows,
            source.get("item_wise_tax_details") or [],
            source.get("conversion_rate") or 1,
            source_doctype=source_doctype,
        )
        if sales_invoice and ecf_type not in {"31", "33", "34"}:
            if allocations:
                raise ValueError(
                    f"El e-CF {ecf_type} no admite las retenciones configuradas en la factura."
                )
            return total
        grand_total = abs(total) if ecf_type == "34" else total
        base_grand_total = source.get("base_grand_total")
        if ecf_type == "34" and base_grand_total not in (None, ""):
            base_grand_total = abs(base_grand_total)
        totals = ecf_gross_totals(
            grand_total,
            base_grand_total,
            tax_rows,
            source.get("conversion_rate") or 1,
            source_doctype=source_doctype,
        )
        total = totals["grand_total"]
    return total


def _reserve_sequence_number(company, ecf_type):
    sequences = frappe.db.sql(
        """
        SELECT name, next_number, last_number, expiry_date
        FROM `tabECF Sequence`
        WHERE company = %(company)s
          AND ecf_type = %(ecf_type)s
          AND disabled = 0
          AND next_number <= last_number
          AND (expiry_date IS NULL OR expiry_date >= %(today)s)
        ORDER BY (expiry_date IS NULL), expiry_date, creation
        FOR UPDATE
        """,
        {"company": company, "ecf_type": ecf_type, "today": today()},
        as_dict=True,
    )
    if not sequences:
        frappe.throw(
            _("No hay una secuencia autorizada vigente y disponible para la empresa y el tipo de e-CF seleccionados."),
            frappe.ValidationError,
        )

    sequence = sequences[0]
    current_number = int(sequence.next_number)
    next_number = (
        f"{current_number + 1:010d}"
        if current_number < int(sequence.last_number)
        else None
    )
    frappe.db.sql(
        """
        UPDATE `tabECF Sequence`
        SET next_number = %(next_number)s, modified = %(modified)s, modified_by = %(modified_by)s
        WHERE name = %(name)s AND next_number = %(current_number)s
        """,
        {
            "next_number": next_number,
            "modified": now(),
            "modified_by": frappe.session.user,
            "name": sequence.name,
            "current_number": current_number,
        },
    )
    return sequence