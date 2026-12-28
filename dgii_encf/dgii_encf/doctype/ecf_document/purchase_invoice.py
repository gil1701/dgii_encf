import frappe
from frappe import _

from dgii_encf.dgii_encf.doctype.ecf_document.validation import (
    get_purchase_invoice_ecf_duplicate_exclusions,
    get_received_ecf_validation_invoice_name,
    is_matching_amended_purchase_invoice,
    is_verified_amended_purchase_invoice,
    received_ecf_link_belongs_to_invoice,
    validate_purchase_invoice_generated_ecf_type,
    validate_purchase_ecf_details,
    validate_received_document_for_purchase_invoice,
    validate_supplier_encf_requirement,
)
from dgii_encf.dgii_encf.doctype.ecf_document.purchase_invoice_totals import (
    calculate_purchase_invoice_itbis,
    received_ecf_totals_differences,
    validate_received_ecf_totals,
)
from dgii_encf.dgii_encf.doctype.ecf_document.purchase_credit_note_utils import (
    validate_purchase_credit_note_modification,
    validate_purchase_credit_note_source,
    validate_received_purchase_credit_note_totals,
)
from dgii_encf.dgii_encf.doctype.ecf_sequence.tax_integration import (
    annotate_native_withholding_types,
    native_withholding_account_types_for_invoice,
    purchase_ecf_gross_totals,
)
from dgii_encf.dgii_encf.inbound_services import (
    match_supplier_by_rnc,
    normalize_tax_id,
    parse_ecf_metadata,
)
from dgii_encf.dgii_encf.doctype.ecf_settings.feature_control import (
    ensure_electronic_invoicing_enabled,
    is_electronic_invoicing_enabled,
)
from dgii_encf.dgii_encf.doctype.ecf_document.submission_policy import is_anecf_state_blocking
from dgii_encf.dgii_encf.doctype.ecf_document.technical_contingency_policy import is_contingency_replacement


def validate_purchase_invoice_ecf(invoice, method=None):
    """Validate and normalize e-CF details received from a supplier."""
    if not is_electronic_invoicing_enabled(invoice.company):
        return
    verified_amended_from = _associate_received_ecf(invoice)
    _validate_purchase_invoice_supplier_ecf_type_selection(invoice)
    try:
        ecf_type, encf = validate_purchase_ecf_details(
            invoice.get("dgii_ecf_type"), invoice.get("dgii_encf")
        )
    except ValueError as error:
        frappe.throw(_(str(error)), frappe.ValidationError)

    if ecf_type:
        invoice.dgii_ecf_type = ecf_type
    if encf:
        invoice.dgii_encf = encf
    if str(invoice.get("dgii_ecf_type") or "") == "34" and invoice.get("dgii_received_document"):
        from dgii_encf.dgii_encf.doctype.ecf_document.purchase_credit_note import (
            validate_received_purchase_credit_note_invoice,
        )

        validate_received_purchase_credit_note_invoice(invoice)
    if encf:
        filters = {"supplier": invoice.supplier, "dgii_encf": encf}
        excluded_invoice_names = get_purchase_invoice_ecf_duplicate_exclusions(
            invoice.name, verified_amended_from
        )
        for amended_invoice_name in _get_matching_amended_purchase_invoice_chain(
            invoice, ecf_type, encf
        ):
            if amended_invoice_name not in excluded_invoice_names:
                excluded_invoice_names.append(amended_invoice_name)
        if excluded_invoice_names:
            filters["name"] = ["not in", excluded_invoice_names]
        if frappe.db.exists("Purchase Invoice", filters):
            frappe.throw(
                _("Este e-NCF ya está registrado para el mismo proveedor en otra factura de compra."),
                frappe.ValidationError,
            )
def _validate_purchase_invoice_supplier_ecf_type_selection(invoice):
    supplier_not_registered = (
        frappe.db.get_value("Supplier", invoice.supplier, "dgii_not_registered")
        if invoice.get("supplier")
        else 0
    )
    try:
        received_type = str(invoice.get("dgii_ecf_type") or "")
        is_return = str(invoice.get("is_return") or "").strip().casefold() in {
            "1", "true", "yes", "on"
        }
        if received_type == "34" and not is_return:
            raise ValueError("El e-CF 34 recibido solo se puede asociar a una devolución de compra.")
        if is_return and received_type and received_type != "34":
            raise ValueError("Una devolución de compra solo puede asociar un e-CF 34 recibido.")
        validate_supplier_encf_requirement(
            invoice.get("dgii_ecf_type"),
            invoice.get("dgii_encf"),
            supplier_not_registered,
            invoice.get("dgii_received_document"),
        )
        validate_purchase_invoice_generated_ecf_type(
            invoice.get("dgii_generate_ecf_type"), supplier_not_registered, invoice.get("is_return")
        )
        if str(invoice.get("dgii_generate_ecf_type") or "") == "34":
            if not invoice.get("return_against"):
                raise ValueError("El e-CF 34 requiere la factura de compra original en Return Against.")
            if invoice.get("dgii_ecf_type") or invoice.get("dgii_received_document"):
                raise ValueError("La devolución no puede emitir un e-CF propio y asociar otro e-CF recibido a la vez.")
            source_invoice = frappe.get_doc("Purchase Invoice", invoice.return_against)
            original_ecf_name = frappe.db.get_value(
                "ECF Document", {"purchase_invoice": source_invoice.name}, "name"
            )
            original_ecf = frappe.get_doc("ECF Document", original_ecf_name) if original_ecf_name else None
            validate_purchase_credit_note_source(invoice, source_invoice, original_ecf)
            modification_code, modification_reason = validate_purchase_credit_note_modification(
                invoice.get("dgii_generated_modification_code"),
                invoice.get("dgii_generated_modification_reason"),
            )
            if not modification_code or not modification_reason:
                raise ValueError("El código y la razón de modificación son obligatorios.")
            settings = frappe.get_cached_doc("ECF Settings", invoice.company)
            if original_ecf.dgii_environment != settings.environment:
                raise ValueError("El e-CF 41 original pertenece a otro ambiente DGII.")
    except ValueError as error:
        frappe.throw(_(str(error)), frappe.ValidationError)


@frappe.whitelist()
def get_purchase_invoice_ecf_state(name):
    invoice = frappe.get_doc("Purchase Invoice", name)
    invoice.check_permission("read")
    if invoice.docstatus != 1:
        return None

    document = frappe.db.get_value(
        "ECF Document",
        {"purchase_invoice": invoice.name},
        [
            "name",
            "dgii_status",
            "dgii_environment",
            "anecf_status",
            "signed_xml",
            "track_id",
            "ecf_type",
            "encf",
            "contingency_replacement",
        ],
        as_dict=True,
    )
    if not document or str(document.ecf_type) not in {"34", "41", "47"}:
        return None
    if (
        str(invoice.get("dgii_generate_ecf_type") or "") != str(document.ecf_type)
        or invoice.get("dgii_generated_encf") != document.encf
    ):
        return None

    document.printable = bool(
        document.signed_xml
        and not is_anecf_state_blocking(document.anecf_status)
        and not is_contingency_replacement(document.contingency_replacement)
        and document.dgii_status in {"Aceptado", "Aceptado condicional"}
    )
    document.pop("signed_xml", None)
    document.pop("encf", None)
    document.pop("contingency_replacement", None)
    return document


@frappe.whitelist()
def get_purchase_invoice_ecf_print_html(name):
    invoice = frappe.get_doc("Purchase Invoice", name)
    invoice.check_permission("read")
    if invoice.docstatus != 1:
        frappe.throw(_("Solo se puede imprimir el e-CF de una factura de compra enviada."), frappe.ValidationError)

    document_name = frappe.db.get_value("ECF Document", {"purchase_invoice": invoice.name}, "name")
    if not document_name:
        frappe.throw(_("La factura de compra no tiene un e-CF saliente asociado."), frappe.ValidationError)
    document = frappe.get_doc("ECF Document", document_name)
    if (
        str(document.ecf_type) not in {"34", "41", "47"}
        or str(invoice.get("dgii_generate_ecf_type") or "") != str(document.ecf_type)
        or invoice.get("dgii_generated_encf") != document.encf
    ):
        frappe.throw(_("El e-CF no coincide con los datos fiscales de la factura de compra."), frappe.ValidationError)
    if not document.signed_xml or document.dgii_status not in {"Aceptado", "Aceptado condicional"}:
        frappe.throw(_("La RI estará disponible después de la aceptación del e-CF por DGII."), frappe.ValidationError)

    original_user = frappe.session.user
    frappe.set_user("Administrator")
    try:
        from dgii_encf.dgii_encf.doctype.ecf_document.printing import ecf_print_html

        return str(ecf_print_html(document_name))
    finally:
        frappe.set_user(original_user)


def _get_matching_amended_purchase_invoice_chain(invoice, ecf_type, encf):
    amended_from = invoice.get("amended_from")
    excluded_names = []
    visited_names = {str(invoice.name)} if invoice.name else set()

    while amended_from:
        amended_name = str(amended_from).strip()
        if not amended_name or amended_name in visited_names:
            break
        visited_names.add(amended_name)

        source_invoice = frappe.db.get_value(
            "Purchase Invoice",
            amended_name,
            [
                "name",
                "amended_from",
                "docstatus",
                "company",
                "supplier",
                "dgii_ecf_type",
                "dgii_encf",
            ],
            as_dict=True,
        )
        if not is_matching_amended_purchase_invoice(
            source_invoice, invoice.company, invoice.supplier, ecf_type, encf
        ):
            break

        excluded_names.append(source_invoice.name)
        amended_from = source_invoice.get("amended_from")

    return excluded_names


def _associate_received_ecf(invoice):
    received_name = invoice.get("dgii_received_document")
    supplier_tax_id = frappe.db.get_value("Supplier", invoice.supplier, "tax_id") if invoice.supplier else None
    supplier_rnc = normalize_tax_id(supplier_tax_id)

    if not received_name and invoice.get("dgii_encf") and supplier_rnc:
        source_key = f"ECF-{supplier_rnc}-{invoice.dgii_encf.strip()}"
        received_name = frappe.db.get_value(
            "ECF Received Document",
            {"source_key": source_key, "company": invoice.company},
            "name",
        )
    if not received_name:
        return None

    frappe.db.sql(
        "SELECT name FROM `tabECF Received Document` WHERE name = %s FOR UPDATE",
        (received_name,),
    )
    received = frappe.db.get_value(
        "ECF Received Document",
        received_name,
        [
            "name",
            "document_kind",
            "acknowledgement_status",
            "company",
            "supplier",
            "rnc_emisor",
            "ecf_type",
            "encf",
            "purchase_invoice",
            "total",
            "total_itbis",
            "document_xml",
        ],
        as_dict=True,
    )
    if not received:
        frappe.throw(_("No se encontró el e-CF recibido seleccionado."), frappe.ValidationError)

    invoice.dgii_ecf_type = invoice.get("dgii_ecf_type") or received.ecf_type
    invoice.dgii_encf = invoice.get("dgii_encf") or received.encf
    existing_received_document = None
    if invoice.name:
        existing_received_document = frappe.db.get_value(
            "Purchase Invoice", invoice.name, "dgii_received_document"
        )
    verified_amended_from = _get_verified_amended_from(invoice, received)
    if received_ecf_link_belongs_to_invoice(
        verified_amended_from, received.get("purchase_invoice")
    ):
        frappe.db.set_value(
            "ECF Received Document",
            received.name,
            "purchase_invoice",
            None,
            update_modified=False,
        )
        received.purchase_invoice = None
    validation_invoice_name = get_received_ecf_validation_invoice_name(
        invoice.name,
        received,
        verified_amended_from=verified_amended_from,
        existing_invoice_received_document=existing_received_document,
    )
    try:
        validate_received_document_for_purchase_invoice(
            received,
            invoice.company,
            invoice.supplier,
            supplier_tax_id,
            invoice.dgii_ecf_type,
            invoice.dgii_encf,
            validation_invoice_name,
            amended_from=verified_amended_from,
        )
    except ValueError as error:
        frappe.throw(_(str(error)), frappe.ValidationError)
    invoice.dgii_received_document = received.name
    return verified_amended_from


def _get_verified_amended_from(invoice, received):
    amended_from = invoice.get("amended_from")
    if not amended_from:
        return None

    source_invoice = frappe.db.get_value(
        "Purchase Invoice",
        amended_from,
        ["name", "docstatus", "company", "supplier", "dgii_received_document"],
        as_dict=True,
    )
    if not is_verified_amended_purchase_invoice(
        source_invoice,
        invoice.company,
        invoice.supplier,
        received.name,
        received.get("purchase_invoice"),
    ):
        return None

    return amended_from


def _received_ecf_itbis(received):
    total_itbis = received.get("total_itbis")
    if total_itbis not in (None, "") and (
        not received.document_xml or frappe.utils.flt(total_itbis)
    ):
        return total_itbis

    if not received.document_xml:
        return 0

    from dgii_encf.dgii_encf.doctype.ecf_document.ecf_document import _private_file_content

    try:
        metadata = parse_ecf_metadata(_private_file_content(received.document_xml))
    except ValueError as error:
        frappe.throw(_(str(error)), frappe.ValidationError)
    return metadata["total_itbis"]


def link_received_purchase_invoice(invoice, method=None):
    """Keep the received e-CF's reverse link to its manually reviewed purchase invoice."""
    if int(invoice.docstatus or 0) != 2 and invoice.get("dgii_received_document") and invoice.name:
        frappe.db.set_value(
            "ECF Received Document",
            invoice.dgii_received_document,
            "purchase_invoice",
            invoice.name,
            update_modified=False,
        )


def unlink_received_purchase_invoice(invoice, method=None):
    """Release the received e-CF reverse link when its purchase invoice is cancelled."""
    received_name = invoice.get("dgii_received_document")
    if int(invoice.docstatus or 0) != 2 or not received_name or not invoice.name:
        return

    frappe.db.sql(
        "SELECT name FROM `tabECF Received Document` WHERE name = %s FOR UPDATE",
        (received_name,),
    )
    linked_invoice = frappe.db.get_value("ECF Received Document", received_name, "purchase_invoice")
    if received_ecf_link_belongs_to_invoice(invoice.name, linked_invoice):
        frappe.db.set_value(
            "ECF Received Document",
            received_name,
            "purchase_invoice",
            None,
            update_modified=False,
        )


@frappe.whitelist()
def prepare_purchase_invoice_from_received_ecf(name):
    """Find or create the supplier, then return defaults for a review-only draft."""
    if not frappe.has_permission("Purchase Invoice", "create"):
        frappe.throw(_("No tienes permiso para crear facturas de compra."), frappe.PermissionError)

    received = frappe.get_doc("ECF Received Document", name)
    received.check_permission("read")
    ensure_electronic_invoicing_enabled(received.company)
    frappe.db.sql(
        "SELECT name FROM `tabECF Received Document` WHERE name = %s FOR UPDATE",
        (name,),
    )
    if received.document_kind != "e-CF recibido" or received.acknowledgement_status != "Recibido":
        frappe.throw(_("Solo se pueden preparar compras desde e-CF recibidos técnicamente."), frappe.ValidationError)
    if received.purchase_invoice:
        frappe.throw(_("Este e-CF recibido ya está asociado a una factura de compra."), frappe.ValidationError)
    if str(received.ecf_type) in {"33", "34", "41", "43", "47"}:
        frappe.throw(_("Este tipo de e-CF no se puede preparar como factura de compra estándar."), frappe.ValidationError)

    rnc = normalize_tax_id(received.rnc_emisor)
    if len(rnc) not in (9, 11):
        frappe.throw(_("El XML recibido no contiene un RNC o cédula válido para identificar al proveedor."), frappe.ValidationError)

    suppliers = frappe.db.sql(
        """SELECT name, tax_id, IFNULL(disabled, 0) AS disabled FROM `tabSupplier`
        WHERE REGEXP_REPLACE(IFNULL(tax_id, ''), '[^0-9]', '') = %s
        LIMIT 2""",
        (rnc,),
        as_dict=True,
    )
    if len(suppliers) > 1:
        frappe.throw(
            _("Hay más de un proveedor con el RNC/cédula {0}. Corrige los registros duplicados antes de preparar la compra.").format(rnc),
            frappe.ValidationError,
        )

    supplier = match_supplier_by_rnc(rnc, suppliers)
    supplier_created = False
    if supplier:
        supplier_record = suppliers[0]
        if supplier_record.disabled:
            frappe.throw(
                _("El proveedor {0} existe, pero está deshabilitado. Actívalo o revisa el registro antes de continuar.").format(supplier),
                frappe.ValidationError,
            )
    else:
        supplier_name = str(received.supplier_name or "").strip()
        if not supplier_name:
            frappe.throw(
                _("El XML no incluye la razón social del emisor. Registra el proveedor manualmente con el RNC/cédula {0}.").format(rnc),
                frappe.ValidationError,
            )
        if not frappe.has_permission("Supplier", "create"):
            frappe.throw(_("No tienes permiso para crear el proveedor que envió este e-CF."), frappe.PermissionError)

        supplier_group = _default_supplier_group()
        supplier_doc = frappe.get_doc(
            {
                "doctype": "Supplier",
                "supplier_name": supplier_name[:140],
                "supplier_type": "Company" if len(rnc) == 9 else "Individual",
                "supplier_group": supplier_group,
                "tax_id": rnc,
            }
        )
        supplier_doc.insert()
        supplier = supplier_doc.name
        supplier_created = True

    received.db_set("supplier", supplier, update_modified=False)
    if supplier_created:
        received.db_set("supplier_created_from_ecf", 1, update_modified=False)

    return {
        "company": received.company,
        "supplier": supplier,
        "bill_no": received.encf,
        "bill_date": _purchase_bill_date(received.issue_date),
        "dgii_ecf_type": received.ecf_type,
        "dgii_encf": received.encf,
        "dgii_received_document": received.name,
    }


def _default_supplier_group():
    buying_settings = frappe.get_meta("Buying Settings")
    supplier_group = None
    if buying_settings.has_field("supplier_group"):
        supplier_group = frappe.db.get_single_value("Buying Settings", "supplier_group")
    if not supplier_group:
        supplier_group = frappe.defaults.get_global_default("default_supplier_group")

    if supplier_group:
        is_group = frappe.db.get_value("Supplier Group", supplier_group, "is_group")
        if is_group is not None and not is_group:
            return supplier_group

    groups = frappe.get_all(
        "Supplier Group",
        filters={"is_group": 0},
        fields=["name"],
        order_by="lft asc",
        limit_page_length=1,
    )
    if not groups:
        frappe.throw(
            _("Crea un grupo de proveedores antes de preparar compras desde e-CF recibidos."),
            frappe.ValidationError,
        )
    return groups[0].name


def _purchase_bill_date(issue_date):
    from datetime import datetime

    try:
        return datetime.strptime(str(issue_date or ""), "%d-%m-%Y").date().isoformat()
    except ValueError:
        return None


def _get_linked_received_ecf_totals(invoice):
    received_name = invoice.get("dgii_received_document")
    if not received_name:
        return None

    received = frappe.db.get_value(
        "ECF Received Document",
        received_name,
        ["total", "total_itbis", "currency"],
        as_dict=True,
    )
    if not received:
        frappe.throw(
            _("No se encontró el e-CF recibido vinculado a esta factura de compra."),
            frappe.ValidationError,
        )
    return received


def _warn_received_ecf_totals(invoice, received, invoice_itbis, ecf_itbis):
    invoice_currency = str(invoice.get("currency") or "").upper()
    received_currency = str(received.get("currency") or "").upper()
    if invoice_currency != "DOP" or received_currency != "DOP":
        frappe.msgprint(
            _("Revise manualmente los importes de la factura y del e-CF recibido: no es posible compararlos automáticamente en la misma moneda. Este aviso no impide contabilizar.")
        )
        return

    invoice_total = invoice.get("grand_total")
    withholding_rows = invoice.get("taxes") or []
    withholdings_reconciled = True
    if withholding_rows:
        try:
            account_types = native_withholding_account_types_for_invoice(invoice, "Purchase Invoice")
            tax_rows = annotate_native_withholding_types(
                withholding_rows, account_types, source_doctype="Purchase Invoice"
            )
            invoice_total = purchase_ecf_gross_totals(
                invoice_total,
                invoice.get("base_grand_total"),
                tax_rows,
                invoice.get("conversion_rate") or 1,
            )["grand_total"]
        except ValueError:
            withholdings_reconciled = False

    differences = received_ecf_totals_differences(
        invoice_total, invoice_itbis, received.get("total"), ecf_itbis
    )
    if differences:
        details = "<br>".join(
            _("{0}: factura {1}; e-CF {2} DOP").format(label, invoice_amount, ecf_amount)
            for label, invoice_amount, ecf_amount in differences
        )
        if withholdings_reconciled:
            message = _(
                "Los importes difieren después de considerar las retenciones identificadas. "
                "Revise otros ajustes; la diferencia no impide contabilizar."
            )
        else:
            message = _(
                "Los importes difieren. Revise las retenciones y otros ajustes; "
                "la diferencia no impide contabilizar."
            )
            message += "<br>" + _(
                "No se pudieron conciliar automáticamente todas las retenciones; revise su clasificación DGII."
            )
        frappe.msgprint(message + "<br>" + details)


def validate_purchase_invoice_ecf_before_submit(invoice, method=None):
    if not is_electronic_invoicing_enabled(invoice.company):
        return
    validate_purchase_invoice_ecf(invoice, method)
    received_totals = _get_linked_received_ecf_totals(invoice)
    if received_totals:
        try:
            invoice_itbis = calculate_purchase_invoice_itbis(
                invoice.get("taxes"), invoice.get("total_taxes_and_charges")
            )
            ecf_itbis = _received_ecf_itbis(received_totals)
            if str(invoice.get("dgii_ecf_type") or "") == "34" and invoice.get("is_return"):
                if str(invoice.get("currency") or "").upper() != str(
                    received_totals.get("currency") or ""
                ).upper():
                    raise ValueError("La devolución y el e-CF 34 recibido deben estar en la misma moneda.")
                validate_received_purchase_credit_note_totals(
                    invoice.get("grand_total"),
                    invoice_itbis,
                    received_totals.get("total"),
                    ecf_itbis,
                )
            else:
                validate_received_ecf_totals(
                    invoice.get("grand_total"),
                    invoice_itbis,
                    received_totals.get("total"),
                    ecf_itbis,
                )
        except ValueError as error:
            frappe.throw(_(str(error)), frappe.ValidationError)
        if not (str(invoice.get("dgii_ecf_type") or "") == "34" and invoice.get("is_return")):
            _warn_received_ecf_totals(invoice, received_totals, invoice_itbis, ecf_itbis)
    _validate_purchase_invoice_supplier_ecf_type_selection(invoice)