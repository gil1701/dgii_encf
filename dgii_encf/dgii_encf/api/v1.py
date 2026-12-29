"""Version 1 public API for applications integrating with dgii_encf."""

from decimal import Decimal, ROUND_HALF_UP

import frappe
from frappe import _
from frappe.utils import cint, cstr, flt, getdate, today

from dgii_encf.dgii_encf.doctype.ecf_document.ecf_type_labels import ECF_TYPE_LABELS


API_VERSION = 1
POS_SALES_ECF_TYPES = ("31", "32", "44", "45")
NOTE_SOURCE_ECF_TYPES = ("31", "32", "44", "45")
ACCEPTED_DGII_STATUSES = {"Aceptado", "Aceptado condicional"}
RFCE_TAXPAYER_THRESHOLD_DOP = Decimal("250000")
CREDIT_NOTE_MODIFICATION_CODE = "3 - Corrige los montos del NCF modificado"
FULL_ANNULMENT_MODIFICATION_CODE = "1 - Anula el NCF modificado (anulación total)"


def _normalize_tax_id(value):
    return "".join(character for character in str(value or "") if character.isdigit())


def requires_buyer_tax_id(ecf_type, grand_total=0):
    """Return the centralized POS buyer-identity rule for the selected e-CF."""
    ecf_type = str(ecf_type or "").strip()
    return ecf_type in {"31", "44", "45"} or (
        ecf_type == "32" and flt(grand_total) >= float(RFCE_TAXPAYER_THRESHOLD_DOP)
    )


def _has_doctype(doctype):
    return bool(frappe.db.exists("DocType", doctype) and frappe.db.table_exists(doctype))


def _sequence_options(company, ecf_types):
    """Expose sequence availability and expiry only; never expose or reserve a number."""
    if not company or not _has_doctype("ECF Sequence"):
        return []

    sequences = frappe.get_all(
        "ECF Sequence",
        filters={"company": company, "disabled": 0, "ecf_type": ["in", list(ecf_types)]},
        fields=["ecf_type", "next_number", "last_number", "expiry_date", "creation"],
    )
    sequences.sort(
        key=lambda sequence: (
            not bool(sequence.get("expiry_date")),
            cstr(sequence.get("expiry_date") or ""),
            cstr(sequence.get("creation") or ""),
        )
    )
    available = {}
    for sequence in sequences:
        ecf_type = str(sequence.get("ecf_type") or "")
        try:
            if not sequence.get("next_number") or int(sequence.next_number) > int(sequence.last_number or 0):
                continue
        except (TypeError, ValueError):
            continue
        expiry_date = sequence.get("expiry_date")
        if expiry_date and getdate(expiry_date) < getdate(today()):
            continue
        available.setdefault(ecf_type, expiry_date)

    return [
        {
            "ecf_type": ecf_type,
            "label": ECF_TYPE_LABELS.get(ecf_type, f"e-CF {ecf_type}"),
            "available": ecf_type in available,
            "expiry_date": str(available[ecf_type]) if ecf_type in available and available[ecf_type] else None,
        }
        for ecf_type in ecf_types
    ]


def _assert_pos_company_access(company, pos_profile=None):
    user = getattr(getattr(frappe, "session", None), "user", "Guest")
    if user == "Guest":
        frappe.throw(_("Authentication is required to use the e-CF integration API."), frappe.PermissionError)

    if pos_profile:
        profile_company = frappe.db.get_value("POS Profile", pos_profile, "company")
        if profile_company != company:
            frappe.throw(_("The POS Profile does not belong to the selected company."), frappe.PermissionError)
        has_profile_access = frappe.db.exists("POS Profile User", {"parent": pos_profile, "user": user})
        if not has_profile_access and not frappe.has_permission("Sales Invoice", "create"):
            frappe.throw(_("You do not have access to this POS Profile."), frappe.PermissionError)
    elif not frappe.has_permission("Sales Invoice", "create"):
        frappe.throw(_("You do not have permission to create sales invoices."), frappe.PermissionError)


def _is_ecf_enabled(company):
    if not company or not frappe.db.exists("ECF Settings", company):
        return False
    from dgii_encf.dgii_encf.doctype.ecf_settings.feature_control import is_electronic_invoicing_enabled

    return bool(is_electronic_invoicing_enabled(company))


def is_company_ecf_enabled(company):
    """Return the company-level e-CF pause state for trusted app integrations."""
    return _is_ecf_enabled(company)


def _operation_types(operation):
    operation = str(operation or "sale").strip().lower()
    if operation in {"sale", "sales", "invoice"}:
        return POS_SALES_ECF_TYPES
    if operation in {"credit_note", "credit-note"}:
        return ("34",)
    if operation in {"debit_note", "debit-note"}:
        return ("33",)
    frappe.throw(_("Unsupported e-CF operation."), frappe.ValidationError)


@frappe.whitelist()
def get_capabilities(company, pos_profile=None, operation="sale"):
    """Return e-CF capabilities for an integration client without sequence reservation."""
    if not company:
        frappe.throw(_("Company is required."), frappe.ValidationError)
    _assert_pos_company_access(company, pos_profile)

    ecf_types = _operation_types(operation)
    settings_exists = bool(frappe.db.exists("ECF Settings", company))
    enabled = settings_exists and _is_ecf_enabled(company)
    settings = frappe.get_cached_doc("ECF Settings", company) if settings_exists else None
    options = _sequence_options(company, ecf_types) if enabled else [
        {
            "ecf_type": ecf_type,
            "label": ECF_TYPE_LABELS.get(ecf_type, f"e-CF {ecf_type}"),
            "available": False,
            "expiry_date": None,
        }
        for ecf_type in ecf_types
    ]
    return {
        "api_version": API_VERSION,
        "enabled": bool(enabled),
        "settings_available": settings_exists,
        "environment": settings.get("environment") if settings else None,
        "available_types": [option["ecf_type"] for option in options if option["available"]],
        "type_options": options,
        "buyer_identity_policy": {
            "required_types": ["31", "44", "45"],
            "threshold_type": "32",
            "threshold_amount": str(RFCE_TAXPAYER_THRESHOLD_DOP),
            "threshold_currency": "DOP",
        },
    }


def prepare_pos_sales_invoice(invoice, request_data=None):
    """Validate the fiscal intent on a native POS invoice before it is saved."""
    if invoice.get("doctype") != "Sales Invoice":
        return {}
    if cint(invoice.get("is_return")) or cint(invoice.get("is_debit_note")):
        return {}

    request_data = request_data or {}
    if not _is_ecf_enabled(invoice.get("company")):
        if cint(invoice.get("docstatus") or 0) == 0:
            if invoice.get("name") and _get_ecf_for_invoice(invoice.name):
                frappe.throw(
                    _("This invoice already has an e-CF record; its fiscal sequence and history were preserved."),
                    frappe.ValidationError,
                )
            meta = frappe.get_meta("Sales Invoice")
            for fieldname in ("dgii_ecf_type", "dgii_encf"):
                if meta.has_field(fieldname):
                    invoice.set(fieldname, None)
        return {}

    if not frappe.get_meta("Sales Invoice").has_field("dgii_ecf_type"):
        frappe.throw(_("The e-CF fields are missing. Run bench migrate for dgii_encf."), frappe.ValidationError)

    ecf_type = str(request_data.get("dgii_ecf_type") or invoice.get("dgii_ecf_type") or "").strip()
    if not ecf_type and cint(invoice.get("is_pos")):
        ecf_type = "32"
    if not ecf_type:
        return {}
    pos_profile = request_data.get("pos_profile") or invoice.get("pos_profile")
    _assert_pos_company_access(invoice.get("company"), pos_profile)
    if ecf_type not in POS_SALES_ECF_TYPES:
        frappe.throw(
            _("POS sales can issue e-CF 31, 32, 44 (Special Regimes), or 45 (Governmental)."),
            frappe.ValidationError,
        )

    options = _sequence_options(invoice.get("company"), (ecf_type,))
    if not options or not options[0]["available"]:
        frappe.throw(
            _("No hay una secuencia DGII vigente y disponible para el e-CF {0} de esta empresa.").format(ecf_type),
            frappe.ValidationError,
        )

    tax_id = _normalize_tax_id(
        request_data.get("dgii_customer_tax_id")
        or invoice.get("tax_id")
        or (frappe.db.get_value("Customer", invoice.get("customer"), "tax_id") if invoice.get("customer") else "")
    )
    requires_tax_id = requires_buyer_tax_id(ecf_type, invoice.get("grand_total"))
    if requires_tax_id and not tax_id:
        frappe.throw(
            _("La factura e-CF seleccionada requiere un RNC/Cédula verificado en el padrón DGII."),
            frappe.ValidationError,
        )
    if requires_tax_id and len(tax_id) not in {9, 11}:
        frappe.throw(_("The buyer RNC/Cédula must contain 9 or 11 digits."), frappe.ValidationError)

    invoice.set("dgii_ecf_type", ecf_type)
    return {
        "api_version": API_VERSION,
        "ecf_type": ecf_type,
        "buyer_tax_id": tax_id,
        "requires_buyer_tax_id": requires_tax_id,
    }


def _requires_dgii_payment_classification(invoice):
    if str(invoice.get("dgii_ecf_type") or "").strip():
        return True
    return any(
        str(invoice.get(fieldname) or "").strip().upper() in {"B02", "02"}
        for fieldname in ("ncf_type", "dgii_ncf_type", "dgii_document_type")
    )


def requires_dgii_payment_classification(invoice):
    """Return whether the source invoice needs a DGII payment form classification."""
    return _requires_dgii_payment_classification(invoice)


def prepare_sales_invoice_payment_classifications(invoice):
    """Snapshot configured payment form classifications onto native POS payment rows."""
    from dgii_encf.dgii_fiscal_reports.payment_entries import prepare_sales_invoice_payment_classifications as prepare

    return prepare(invoice)


def prepare_pos_sales_invoice_payments(invoice, method=None):
    """Prepare and validate POS payment classifications for the native e-CF source."""
    if not cint(invoice.get("is_pos")) or cint(invoice.get("is_return")):
        return
    if not _requires_dgii_payment_classification(invoice):
        return

    from dgii_encf.dgii_fiscal_reports.payment_entries import (
        SALES_INVOICE_PAYMENT_DGII_FIELD,
        VALID_PAYMENT_METHODS,
        get_dgii_payment_methods_for_modes,
    )

    payments = invoice.get("payments") or []
    if not payments:
        _reconcile_pos_sales_invoice_outstanding(invoice)
        _ensure_pos_sales_invoice_base_outstanding(invoice)
        return
    if not frappe.get_meta("Sales Invoice Payment").has_field(SALES_INVOICE_PAYMENT_DGII_FIELD):
        frappe.throw(_("dgii_encf payment fields are missing. Run bench migrate before submitting fiscal payments."))
    if not frappe.get_meta("Mode of Payment").has_field("dgii_encf_payment_method"):
        frappe.throw(_("dgii_encf payment settings are missing. Run bench migrate before submitting fiscal payments."))

    prepare_sales_invoice_payment_classifications(invoice)
    mode_names = [payment.get("mode_of_payment") for payment in payments if payment.get("mode_of_payment")]
    mappings = get_dgii_payment_methods_for_modes(mode_names, frappe)
    for payment in payments:
        amount = flt(payment.get("amount") or 0)
        if not amount:
            continue
        mode_of_payment = str(payment.get("mode_of_payment") or "").strip()
        payment_method = mappings.get(mode_of_payment)
        if payment_method not in VALID_PAYMENT_METHODS:
            frappe.throw(
                _("Configure a valid DGII payment method for Mode of Payment {0} before submitting this fiscal invoice.").format(
                    mode_of_payment or _("(not specified)")
                ),
                frappe.ValidationError,
            )
        payment.set(SALES_INVOICE_PAYMENT_DGII_FIELD, payment_method)

    _reconcile_pos_sales_invoice_outstanding(invoice)
    _ensure_pos_sales_invoice_base_outstanding(invoice)


def prepare_sales_invoice_before_submit(invoice, method=None):
    """Apply final e-CF fiscal adjustments and payment classification before posting."""
    if cint(invoice.get("is_pos")) and str(invoice.get("dgii_ecf_type") or "").strip():
        prepare_pos_sales_invoice(
            invoice,
            {
                "dgii_ecf_type": invoice.get("dgii_ecf_type"),
                "pos_profile": invoice.get("pos_profile"),
            },
        )
    if str(invoice.get("dgii_ecf_type") or "").strip() == "44":
        has_tax_data = bool(
            invoice.get("taxes_and_charges")
            or invoice.get("taxes")
            or invoice.get("total_taxes_and_charges")
            or invoice.get("base_total_taxes_and_charges")
        )
        from dgii_encf.dgii_encf.doctype.ecf_sequence.generation import apply_sales_invoice_ecf_44_exemption

        changed = apply_sales_invoice_ecf_44_exemption(invoice)
        if changed and has_tax_data:
            invoice.calculate_taxes_and_totals()
    prepare_pos_sales_invoice_payments(invoice, method)


def _ensure_pos_sales_invoice_base_outstanding(invoice):
    if not _requires_dgii_payment_classification(invoice):
        return
    if frappe.get_meta("Sales Invoice").has_field("base_outstanding_amount"):
        return
    if invoice.get("base_outstanding_amount") is not None:
        return
    outstanding_amount = flt(invoice.get("outstanding_amount") or 0)
    conversion_rate = flt(invoice.get("conversion_rate") or 1)
    invoice.set("base_outstanding_amount", flt(outstanding_amount * conversion_rate))


def ensure_pos_sales_invoice_base_outstanding(invoice):
    """Expose the company-currency balance compatibility shim to integrations."""
    return _ensure_pos_sales_invoice_base_outstanding(invoice)


def get_pos_sales_invoice_native_withholding_amount(invoice):
    """Return the native withholding deduction total in invoice currency."""
    from dgii_encf.dgii_encf.doctype.ecf_sequence.tax_integration import (
        native_withholding_deduction_totals,
    )

    totals = native_withholding_deduction_totals(
        invoice.get("taxes") or [], flt(invoice.get("conversion_rate") or 1)
    )
    return flt(totals.get("amount"))


def _reconcile_pos_sales_invoice_outstanding(invoice):
    if (
        not _requires_dgii_payment_classification(invoice)
        or flt(invoice.get("is_pos")) != 1
        or flt(invoice.get("is_return"))
    ):
        return
    if flt(invoice.get("write_off_amount")) or flt(invoice.get("advance_paid")) or flt(
        invoice.get("total_advance")
    ):
        return

    grand_total = flt(invoice.get("grand_total"))
    paid_amount = sum(max(flt(payment.get("amount")), 0) for payment in (invoice.get("payments") or []))
    withholding_amount = get_pos_sales_invoice_native_withholding_amount(invoice)
    try:
        precision = int(invoice.precision("outstanding_amount") or 2)
    except (AttributeError, TypeError):
        precision = 2
    expected_outstanding = flt(grand_total - paid_amount - withholding_amount, precision)
    if expected_outstanding < 0:
        return
    current_outstanding = flt(invoice.get("outstanding_amount"))
    if abs(current_outstanding - expected_outstanding) > 0.02:
        invoice.set("outstanding_amount", expected_outstanding)
        conversion_rate = flt(invoice.get("conversion_rate") or 1)
        invoice.set("base_outstanding_amount", flt(expected_outstanding * conversion_rate))


def reconcile_pos_sales_invoice_outstanding(invoice):
    """Reconcile a submitted POS invoice balance without creating accounting entries."""
    return _reconcile_pos_sales_invoice_outstanding(invoice)


def reconcile_pos_sales_invoice_after_submit(invoice, method=None):
    """Persist the final POS invoice balance after ERPNext posts its GL entries."""
    _reconcile_pos_sales_invoice_outstanding(invoice)
    current_outstanding = flt(invoice.get("outstanding_amount"))
    if (
        _requires_dgii_payment_classification(invoice)
        and flt(invoice.get("is_pos")) == 1
        and not flt(invoice.get("is_return"))
        and not flt(invoice.get("write_off_amount"))
        and not flt(invoice.get("advance_paid"))
        and not flt(invoice.get("total_advance"))
    ):
        db_set = getattr(invoice, "db_set", None)
        if callable(db_set):
            db_set("outstanding_amount", current_outstanding, update_modified=False)
        set_status = getattr(invoice, "set_status", None)
        if callable(set_status):
            set_status(update=True, update_modified=False)
    _ensure_pos_sales_invoice_base_outstanding(invoice)


def get_dgii_payment_method_for_pos(mode_of_payment):
    """Expose the configured DGII payment classification to integration apps."""
    from dgii_encf.dgii_fiscal_reports.payment_entries import get_dgii_payment_method_for_mode

    return get_dgii_payment_method_for_mode(mode_of_payment, frappe)


def validate_pos_payment_entry_classification(payment_entry, invoice):
    """Validate the configured payment method for a POS-integrated DGII invoice."""
    if not _requires_dgii_payment_classification(invoice):
        return None
    from dgii_encf.dgii_fiscal_reports.payment_entries import VALID_PAYMENT_METHODS

    mode_of_payment = str(payment_entry.get("mode_of_payment") or "").strip()
    payment_method = get_dgii_payment_method_for_pos(mode_of_payment)
    if payment_method not in VALID_PAYMENT_METHODS:
        frappe.throw(
            _("Configure a valid DGII payment method for Mode of Payment {0} before recording this payment.").format(
                mode_of_payment or _("(not specified)")
            ),
            frappe.ValidationError,
        )
    return payment_method


def _get_ecf_for_invoice(invoice_name, ecf_type=None):
    if not invoice_name or not _has_doctype("ECF Document"):
        return None
    filters = {"sales_invoice": invoice_name}
    if ecf_type:
        filters["ecf_type"] = str(ecf_type)
    rows = frappe.get_all(
        "ECF Document",
        filters=filters,
        fields=[
            "name", "company", "sales_invoice", "ecf_type", "encf", "dgii_status", "track_id",
            "ecf_sequence", "sequence_expiry_date", "dgii_environment", "issue_date", "grand_total",
            "currency", "buyer_rnc", "buyer_foreign_id", "buyer_name", "signed_xml",
            "modified_ecf_document", "modified_ecf_encf", "modification_code", "modification_reason",
        ],
        order_by="creation desc",
        limit_page_length=1,
    )
    return rows[0] if rows else None


def _assert_source_read_permission(doctype, name):
    if not frappe.has_permission(doctype, "read", name):
        frappe.throw(_("You do not have permission to view this source document."), frappe.PermissionError)


def _assert_pos_profile_read_access(pos_profile):
    user = getattr(getattr(frappe, "session", None), "user", "Guest")
    if user == "Guest":
        frappe.throw(_("Authentication is required to use the e-CF integration API."), frappe.PermissionError)
    if not pos_profile:
        frappe.throw(_("POS Profile is required."), frappe.ValidationError)
    has_profile_access = frappe.db.exists("POS Profile User", {"parent": pos_profile, "user": user})
    if not has_profile_access and not frappe.has_permission("Sales Invoice", "read"):
        frappe.throw(_("You do not have access to this POS Profile."), frappe.PermissionError)


@frappe.whitelist()
def get_source_status(source_doctype, source_name):
    """Return a safe status summary for a source document linked to an e-CF."""
    if source_doctype != "Sales Invoice" or not source_name:
        frappe.throw(_("Unsupported e-CF source document."), frappe.ValidationError)
    _assert_source_read_permission(source_doctype, source_name)
    source = frappe.get_cached_doc(source_doctype, source_name)
    ecf = _get_ecf_for_invoice(source_name, source.get("dgii_ecf_type"))
    if not ecf:
        return None
    expiry_date = ecf.get("sequence_expiry_date")
    if not expiry_date and ecf.get("ecf_sequence"):
        expiry_date = frappe.db.get_value("ECF Sequence", ecf.ecf_sequence, "expiry_date")
    return {
        "api_version": API_VERSION,
        "source_doctype": source_doctype,
        "source_name": source_name,
        "ecf_document": ecf.name,
        "ecf_type": str(ecf.ecf_type),
        "ecf_type_description": ECF_TYPE_LABELS.get(str(ecf.ecf_type), ""),
        "encf": ecf.encf,
        "status": ecf.dgii_status,
        "track_id": ecf.track_id,
        "environment": ecf.dgii_environment,
        "sequence_expiry_date": getdate(expiry_date).strftime("%d-%m-%Y") if expiry_date else None,
        "modified_ecf_document": ecf.modified_ecf_document,
        "modified_ecf_encf": ecf.modified_ecf_encf,
        "modification_code": ecf.modification_code,
        "modification_reason": ecf.modification_reason,
    }


def get_sales_invoice_receipt_metadata(invoice_name):
    """Return e-CF-owned receipt metadata; commercial invoice fields stay in POSNext."""
    if not invoice_name:
        return None
    if not frappe.has_permission("Sales Invoice", "read", invoice_name):
        frappe.throw(_("You do not have permission to view this invoice."), frappe.PermissionError)
    invoice = frappe.get_cached_doc("Sales Invoice", invoice_name)
    if not invoice.get("dgii_ecf_type"):
        return None
    status = get_source_status("Sales Invoice", invoice_name)
    return {
        "api_version": API_VERSION,
        "dgii_ecf_type": str(invoice.dgii_ecf_type),
        "ecf_type_description": ECF_TYPE_LABELS.get(str(invoice.dgii_ecf_type), ""),
        "dgii_encf": invoice.get("dgii_encf"),
        "sequence_expiry_date": status.get("sequence_expiry_date") if status else None,
        "company_tax_id": frappe.db.get_value("Company", invoice.company, "tax_id"),
        "dgii_modified_invoice": invoice.get("return_against"),
        "dgii_modified_ecf_encf": status.get("modified_ecf_encf") if status else None,
        "buyer_identity_required": requires_buyer_tax_id(invoice.dgii_ecf_type, invoice.get("grand_total")),
    }


def get_sales_invoice_ecf_numbers(invoice_names, pos_profile=None):
    """Return e-NCF numbers for a bounded set of readable POS invoices."""
    if isinstance(invoice_names, str):
        invoice_names = [invoice_names]
    elif not isinstance(invoice_names, (list, tuple, set)):
        frappe.throw(_("Invoice names must be a list."), frappe.ValidationError)

    names = list(
        dict.fromkeys(str(name).strip() for name in invoice_names if name and str(name).strip())
    )
    if len(names) > 100:
        frappe.throw(_("At most 100 invoice names can be requested at once."), frappe.ValidationError)
    if not names:
        return {}

    meta = frappe.get_meta("Sales Invoice")
    if not meta.has_field("dgii_ecf_type") or not meta.has_field("dgii_encf"):
        return {}

    filters = {"name": ["in", names]}
    if pos_profile:
        _assert_pos_profile_read_access(pos_profile)
        filters["pos_profile"] = pos_profile
    else:
        for name in names:
            _assert_source_read_permission("Sales Invoice", name)

    invoices = frappe.get_all(
        "Sales Invoice",
        filters=filters,
        fields=["name", "dgii_ecf_type", "dgii_encf"],
        limit_page_length=100,
    )
    return {
        invoice.name: invoice.dgii_encf
        for invoice in invoices
        if invoice.get("dgii_ecf_type") and invoice.get("dgii_encf")
    }


@frappe.whitelist()
def get_sales_invoice_qr(invoice_name):
    """Return validated DGII QR data from a signed and accepted e-CF."""
    if not invoice_name:
        return None
    if not frappe.has_permission("Sales Invoice", "read", invoice_name):
        frappe.throw(_("You do not have permission to view this invoice."), frappe.PermissionError)

    ecfs = frappe.get_all(
        "ECF Document",
        filters={"sales_invoice": invoice_name},
        fields=["name", "dgii_status", "track_id"],
        order_by="creation desc",
        limit_page_length=5,
    ) if _has_doctype("ECF Document") else []
    if not ecfs:
        return None

    from dgii_encf.dgii_encf.doctype.ecf_document.printing import (
        DGII_ENVIRONMENTS,
        _make_qr_png_data_uri,
        build_dgii_qr_url,
        extract_ecf_print_data,
    )
    from dgii_encf.dgii_encf.doctype.ecf_document.schema_validation import validate_ecf_xml
    from dgii_encf.dgii_encf.doctype.ecf_document.signing import verify_xml_signature

    for ecf_row in ecfs:
        status = ecf_row.get("dgii_status")
        if status in {"Enviado", "En proceso"} and ecf_row.get("track_id") and frappe.has_permission(
            "ECF Document", "write", ecf_row.name
        ):
            try:
                from dgii_encf.dgii_encf.doctype.ecf_document.ecf_document import query_dgii_status

                result = query_dgii_status(ecf_row.name)
                status = (result or {}).get("status") or frappe.db.get_value(
                    "ECF Document", ecf_row.name, "dgii_status"
                ) or status
            except Exception:
                status = frappe.db.get_value("ECF Document", ecf_row.name, "dgii_status") or status
        if status not in ACCEPTED_DGII_STATUSES:
            continue

        ecf = frappe.get_doc("ECF Document", ecf_row.name)
        if not ecf.signed_xml or ecf.dgii_environment not in DGII_ENVIRONMENTS:
            continue
        file_name = frappe.db.get_value("File", {"file_url": ecf.signed_xml}, "name")
        if not file_name:
            continue
        signed_file = frappe.get_doc("File", file_name)
        if not signed_file.is_private:
            frappe.throw(_("The signed e-CF XML must be private to generate its DGII QR."), frappe.ValidationError)
        signed_content = signed_file.get_content()
        expected_buyer_rnc = None if str(ecf.ecf_type) in {"46", "47"} or ecf.buyer_foreign_id else ecf.buyer_rnc
        try:
            validate_ecf_xml(
                signed_content,
                ecf.ecf_type,
                ecf.encf,
                expected_rnc_emisor=frappe.db.get_value("Company", ecf.company, "tax_id"),
                expected_rnc_comprador=expected_buyer_rnc,
                expected_issue_date=getdate(ecf.issue_date).strftime("%d-%m-%Y"),
                expected_total=ecf.grand_total,
            )
            verify_xml_signature(signed_content)
            data = extract_ecf_print_data(signed_content)
            if data["ecf_type"] != str(ecf.ecf_type):
                raise ValueError("El tipo de e-CF del XML no coincide con el documento.")
            qr_url = build_dgii_qr_url(
                ecf_type=data["ecf_type"],
                environment=ecf.dgii_environment,
                issuer_rnc=data["issuer"]["tax_id"],
                buyer_rnc=data["buyer"]["tax_id"],
                encf=data["encf"],
                issue_date=data["issue_date"],
                total=data["totals"].get("MontoTotal"),
                signature_datetime=data["signature_datetime"],
                security_code=data["security_code"],
                currency=ecf.currency or "DOP",
            )
            qr_data_uri = _make_qr_png_data_uri(qr_url)
        except ValueError as error:
            frappe.throw(_(str(error)), frappe.ValidationError)
        return {
            "qr_data_uri": qr_data_uri,
            "security_code": data["security_code"],
            "signature_datetime": data["signature_datetime"],
        }
    return None


def get_ecf_for_invoice(invoice_name, ecf_type=None):
    """Internal application API: fetch the latest e-CF linked to a sales invoice."""
    return _get_ecf_for_invoice(invoice_name, ecf_type)


def _get_sales_invoice_note_context(source_name, company, customer, note_type):
    note_type = str(note_type)
    options = _sequence_options(company, (note_type,))
    if not options or not options[0]["available"]:
        frappe.throw(_("No active DGII sequence is available for e-CF {0}.").format(note_type))

    _assert_source_read_permission("Sales Invoice", source_name)
    source = frappe.get_cached_doc("Sales Invoice", source_name)
    if (
        source.docstatus != 1
        or cint(source.get("is_return"))
        or cint(source.get("is_debit_note"))
        or source.company != company
        or source.customer != customer
    ):
        frappe.throw(_("The source must be a submitted invoice for the same company and customer."))

    ecf = _get_ecf_for_invoice(source_name)
    if not ecf or str(ecf.ecf_type) not in NOTE_SOURCE_ECF_TYPES:
        frappe.throw(_("The source invoice must have a supported associated e-CF."))
    if note_type == "34" and ecf.dgii_status not in ACCEPTED_DGII_STATUSES:
        frappe.throw(_("The original e-CF must be accepted by DGII before a credit note can be issued."))
    if note_type == "33":
        from dgii_encf.dgii_encf.doctype.ecf_document.debit_note_utils import validate_debit_note_source

        try:
            validate_debit_note_source(source, ecf)
        except ValueError as error:
            frappe.throw(_(str(error)), frappe.ValidationError)
    return source, ecf


def get_note_source_context(source_name, company, customer, note_type):
    """Resolve and validate the native source and e-CF for a POS note operation."""
    return _get_sales_invoice_note_context(source_name, company, customer, note_type)


def prepare_pos_debit_note(invoice, pos_profile=None):
    """Prepare POS-specific debit-note references using dgii_encf-owned fiscal data."""
    if invoice.get("doctype") != "Sales Invoice" or not cint(invoice.get("is_debit_note")):
        frappe.throw(_("A POS e-CF 33 must be a Sales Invoice debit note."))
    if not pos_profile:
        frappe.throw(_("A POS Profile is required to create an e-CF 33 debit note."))
    _assert_pos_company_access(invoice.get("company"), pos_profile)
    profile_company = frappe.db.get_value("POS Profile", pos_profile, "company")
    if profile_company != invoice.get("company"):
        frappe.throw(_("The POS Profile must belong to the debit note company."), frappe.PermissionError)
    source_name = invoice.get("return_against")
    if not source_name:
        frappe.throw(_("Select the original invoice for this electronic debit note."))
    source, ecf = _get_sales_invoice_note_context(
        source_name, invoice.get("company"), invoice.get("customer"), "33"
    )
    invoice.set("dgii_ecf_type", "33")
    invoice.set("dgii_modified_ecf_document", ecf.name)
    invoice.set("dgii_modification_code", "3 - Corrige los montos del NCF modificado")
    return source, ecf


def prepare_pos_debit_note_draft(invoice, pos_profile=None):
    """Prepare an editable native POS debit note with source data kept out of its lines."""
    source_name = invoice.get("return_against")
    if not pos_profile:
        frappe.throw(_("A POS Profile is required to create an e-CF 33 debit note."))
    _assert_pos_company_access(invoice.get("company"), pos_profile)
    source, ecf = _get_sales_invoice_note_context(
        source_name, invoice.get("company"), invoice.get("customer"), "33"
    )
    from dgii_encf.dgii_encf.doctype.ecf_document.debit_note_utils import prepare_debit_note_document

    prepare_debit_note_document(invoice, source.name, ecf.name)
    invoice.set("pos_profile", pos_profile)
    invoice.set("dgii_ecf_type", "33")
    return source, ecf


def validate_pos_debit_note(invoice, pos_profile=None):
    """Revalidate fiscal context for a POS debit note before ERPNext submits it."""
    source, ecf = prepare_pos_debit_note(invoice, pos_profile)
    if cint(invoice.get("update_stock")) or invoice.get("payments"):
        frappe.throw(_("An electronic debit note cannot create POS payments or stock movements."))
    if invoice.get("return_against") != source.name:
        frappe.throw(_("The debit note must reference its original invoice."))
    reason = cstr(invoice.get("dgii_modification_reason") or invoice.get("remarks") or "").strip()
    if not reason:
        frappe.throw(_("Enter the reason for the electronic debit note."))
    if len(reason) > 90:
        frappe.throw(_("The electronic debit-note reason cannot exceed 90 characters."))
    invoice.set("dgii_modification_reason", reason)
    return {"source": source.name, "ecf_document": ecf.name, "ecf_type": "33"}


def prepare_pos_credit_note(invoice):
    """Prepare e-CF 34 fields for a POS return from its accepted original e-CF."""
    if not cint(invoice.get("is_return")) or not invoice.get("return_against"):
        return None
    _assert_source_read_permission("Sales Invoice", invoice.return_against)
    original_invoice = frappe.get_cached_doc("Sales Invoice", invoice.return_against)
    original_ecf = _get_ecf_for_invoice(invoice.return_against)
    if not original_ecf:
        if original_invoice.get("dgii_ecf_type") or original_invoice.get("dgii_encf"):
            frappe.throw(
                _("The original invoice has an e-CF marker but no associated ECF Document."),
                frappe.ValidationError,
            )
        return None
    source, ecf = _get_sales_invoice_note_context(
        invoice.return_against, invoice.get("company"), invoice.get("customer"), "34"
    )
    invoice.set("dgii_ecf_type", "34")
    invoice.set("dgii_modified_ecf_document", ecf.name)
    return_total = abs(Decimal(str(invoice.get("grand_total") or 0))).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    original_total = abs(Decimal(str(ecf.grand_total or 0))).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    invoice.set(
        "dgii_modification_code",
        FULL_ANNULMENT_MODIFICATION_CODE
        if abs(return_total - original_total) <= Decimal("0.01")
        else CREDIT_NOTE_MODIFICATION_CODE,
    )
    reason = cstr(
        invoice.get("remarks") or invoice.get("dgii_modification_reason") or "Devolución de productos POS"
    )
    invoice.set("dgii_modification_reason", reason.strip()[:90])
    return {"source": source.name, "ecf_document": ecf.name, "ecf_type": "34"}


def get_note_source_invoices(company, search=None, limit=20, start=0, pos_profile=None):
    """List native invoices with linked e-CF data for POS debit-note selection."""
    _assert_pos_profile_read_access(pos_profile)
    if frappe.db.get_value("POS Profile", pos_profile, "company") != company:
        frappe.throw(_("The POS Profile does not belong to the selected company."), frappe.PermissionError)
    if not company or not _has_doctype("ECF Document"):
        return []
    limit = max(1, min(cint(limit) or 20, 100))
    start = max(0, cint(start))
    params = {"company": company, "limit": limit, "start": start}
    where = [
        "ecf.company = %(company)s",
        "ecf.ecf_type IN ('31', '32', '44', '45')",
        "si.docstatus = 1",
        "COALESCE(si.is_return, 0) = 0",
        "COALESCE(si.is_debit_note, 0) = 0",
    ]
    if search and cstr(search).strip():
        where.append(
            "(ecf.encf LIKE %(search)s OR si.name LIKE %(search)s "
            "OR si.customer LIKE %(search)s OR si.customer_name LIKE %(search)s)"
        )
        params["search"] = f"%{cstr(search).strip()}%"
    return frappe.db.sql(
        f"""
        SELECT DISTINCT si.name, si.customer, si.customer_name, si.posting_date,
            si.posting_time, si.grand_total, ecf.ecf_type, ecf.encf, ecf.dgii_status AS status
        FROM `tabECF Document` ecf
        INNER JOIN `tabSales Invoice` si ON si.name = ecf.sales_invoice
        WHERE {' AND '.join(where)}
        ORDER BY si.posting_date DESC, si.posting_time DESC, si.name DESC
        LIMIT %(limit)s OFFSET %(start)s
        """,
        params,
        as_dict=True,
    )


def get_pos_credit_notes(pos_profile, search=None, limit=20, start=0):
    """Return e-CF 34 source records for the POS credit-note history screen."""
    _assert_pos_profile_read_access(pos_profile)
    if not pos_profile or not _has_doctype("ECF Document"):
        return {"credit_notes": [], "total_count": 0}
    limit = max(1, min(cint(limit) or 20, 100))
    start = max(0, cint(start))
    params = {"pos_profile": pos_profile, "limit": limit, "start": start}
    where = ["ecf.ecf_type = '34'", "si.is_return = 1", "si.docstatus = 1", "si.pos_profile = %(pos_profile)s"]
    if search and cstr(search).strip():
        where.append(
            "(ecf.encf LIKE %(search)s OR si.name LIKE %(search)s OR si.return_against LIKE %(search)s "
            "OR si.customer LIKE %(search)s OR si.customer_name LIKE %(search)s "
            "OR original_ecf.encf LIKE %(search)s)"
        )
        params["search"] = f"%{cstr(search).strip()}%"
    where_clause = " AND ".join(where)
    total_count = frappe.db.sql(
        f"""
        SELECT COUNT(ecf.name) AS total_count
        FROM `tabECF Document` ecf
        INNER JOIN `tabSales Invoice` si ON si.name = ecf.sales_invoice
        LEFT JOIN `tabECF Document` original_ecf ON original_ecf.name = ecf.modified_ecf_document
        WHERE {where_clause}
        """,
        params,
        as_dict=True,
    )[0].total_count
    notes = frappe.db.sql(
        f"""
        SELECT ecf.name AS ecf_document, ecf.encf, ecf.issue_date, ecf.grand_total, ecf.currency,
            ecf.dgii_status, ecf.track_id, ecf.sequence_usage_status, ecf.modification_code,
            ecf.modification_reason,
            COALESCE(NULLIF(ecf.modified_ecf_encf, ''), original_ecf.encf) AS modified_ecf_encf,
            si.name AS sales_invoice, si.return_against, si.customer, si.customer_name, si.posting_date
        FROM `tabECF Document` ecf
        INNER JOIN `tabSales Invoice` si ON si.name = ecf.sales_invoice
        LEFT JOIN `tabECF Document` original_ecf ON original_ecf.name = ecf.modified_ecf_document
        WHERE {where_clause}
        ORDER BY si.posting_date DESC, si.posting_time DESC, ecf.creation DESC
        LIMIT %(limit)s OFFSET %(start)s
        """,
        params,
        as_dict=True,
    )
    return {"credit_notes": notes, "total_count": total_count or 0, "limit": limit, "start": start}


def prepare_ecf_note_document(document, method=None):
    """Populate type-34 references centrally before the ECF Document is validated."""
    if str(document.get("ecf_type") or "") != "34" or not document.get("sales_invoice"):
        return
    return_invoice = frappe.get_cached_doc("Sales Invoice", document.sales_invoice)
    if not return_invoice.get("is_return") or not return_invoice.get("return_against"):
        return
    original_ecf = _get_ecf_for_invoice(return_invoice.return_against)
    if not original_ecf:
        frappe.throw(_("El e-CF 34 debe referenciar el e-CF asociado a la factura original."), frappe.ValidationError)
    if document.get("modified_ecf_document") and document.modified_ecf_document != original_ecf.name:
        frappe.throw(_("La nota de crédito debe modificar el e-CF vinculado a la factura original."), frappe.ValidationError)

    buyer_rnc = _normalize_tax_id(
        original_ecf.get("buyer_rnc")
        or return_invoice.get("tax_id")
        or frappe.db.get_value("Customer", return_invoice.customer, "tax_id")
    )
    buyer_foreign_id = cstr(original_ecf.get("buyer_foreign_id") or "").strip()
    buyer_name = cstr(
        original_ecf.get("buyer_name")
        or return_invoice.get("customer_name")
        or frappe.db.get_value("Customer", return_invoice.customer, "customer_name")
    ).strip()
    buyer_total = (
        original_ecf.get("grand_total")
        if cstr(original_ecf.get("currency") or "DOP").strip().upper() == "DOP"
        else return_invoice.get("base_grand_total")
    )
    if requires_buyer_tax_id(original_ecf.ecf_type, buyer_total) and (
        (len(buyer_rnc) not in {9, 11} and not buyer_foreign_id) or not buyer_name
    ):
        frappe.throw(
            _("El e-CF original debe contener identificación fiscal o extranjera y nombre del comprador para emitir e-CF 34."),
            frappe.ValidationError,
        )

    document.modified_ecf_document = original_ecf.name
    document.modified_ecf_encf = original_ecf.encf
    document.modified_ecf_issue_date = original_ecf.issue_date
    document.modified_ecf_total = abs(flt(original_ecf.grand_total))
    document.buyer_rnc = buyer_rnc or None
    document.buyer_foreign_id = buyer_foreign_id or None
    document.buyer_name = buyer_name or None
    return_total = abs(Decimal(str(return_invoice.get("grand_total") or 0))).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    original_total = abs(Decimal(str(original_ecf.grand_total or 0))).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    document.modification_code = (
        FULL_ANNULMENT_MODIFICATION_CODE
        if abs(return_total - original_total) <= Decimal("0.01")
        else CREDIT_NOTE_MODIFICATION_CODE
    )
    reason = cstr(return_invoice.get("remarks") or "").strip() or "Devolución de productos"
    document.modification_reason = reason[:90]


def get_note_print_data(invoice_name, ecf_type=None):
    """Return e-CF-owned note status and original-reference fields."""
    if not invoice_name or not _has_doctype("ECF Document"):
        return {}
    if not frappe.has_permission("Sales Invoice", "read", invoice_name):
        frappe.throw(_("You do not have permission to view this invoice."), frappe.PermissionError)
    ecf_type = str(ecf_type or frappe.db.get_value("Sales Invoice", invoice_name, "dgii_ecf_type") or "")
    if ecf_type not in {"33", "34"}:
        return {}
    note = frappe.get_all(
        "ECF Document",
        filters={"sales_invoice": invoice_name, "ecf_type": ecf_type},
        fields=["name", "encf", "dgii_status", "track_id", "modified_ecf_document", "modified_ecf_encf", "modification_code", "modification_reason"],
        order_by="creation desc",
        limit_page_length=1,
    )
    if not note:
        return {}
    note = note[0]
    modified_encf = note.modified_ecf_encf
    if not modified_encf and note.modified_ecf_document:
        modified_encf = frappe.db.get_value("ECF Document", note.modified_ecf_document, "encf")
    return {
        "dgii_encf": note.encf,
        "dgii_modified_invoice": frappe.db.get_value("Sales Invoice", invoice_name, "return_against"),
        "dgii_modified_ecf_encf": modified_encf,
        "dgii_modification_code": note.modification_code,
        "dgii_modification_reason": note.modification_reason,
        "dgii_ecf_status": note.dgii_status,
        "dgii_ecf_track_id": note.track_id,
    }