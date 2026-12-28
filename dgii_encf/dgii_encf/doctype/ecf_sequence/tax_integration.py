import json
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP


DGII_INDICATORS = frozenset({"1", "2", "3", "4"})
DGII_WITHHOLDING_TYPES = frozenset({"ITBIS", "ISR"})
DEFAULT_ITEM_TAX_TEMPLATES = (
    {"indicator": "1", "title": "DGII ITBIS 18%", "rate": 18, "not_applicable": 0},
    {"indicator": "2", "title": "DGII ITBIS 16%", "rate": 16, "not_applicable": 0},
    {"indicator": "3", "title": "DGII ITBIS 0%", "rate": 0, "not_applicable": 0},
    {"indicator": "4", "title": "DGII Exento", "rate": 0, "not_applicable": 1},
)
INDICATOR_BY_RATE = {
    Decimal("18"): "1",
    Decimal("16"): "2",
    Decimal("0"): "3",
}
MONETARY_TOLERANCE = Decimal("0.02")


def indicator_for_rate(rate, not_applicable=False):
    if _truthy(not_applicable) or _is_not_applicable_rate(rate):
        return "4"
    if rate in (None, ""):
        return None
    try:
        normalized_rate = Decimal(str(rate).strip().rstrip("%"))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return INDICATOR_BY_RATE.get(normalized_rate)


def resolve_dgii_tax_indicator(
    item_tax_template=None,
    item_tax_rate=None,
    invoice_tax_rows=None,
    legacy_indicator=None,
    default_indicator="1",
):
    """Resolve DGII's billing indicator from ERPNext's selected tax template."""
    template_name = _get(item_tax_template, "name")
    explicit_indicator = _normalize_indicator(_get(item_tax_template, "dgii_tax_indicator"))
    if explicit_indicator:
        return explicit_indicator

    candidates = set()
    for tax in _get(item_tax_template, "taxes", []) or []:
        if _is_itbis_account(_get(tax, "tax_type")) and not _is_withholding_account(
            _get(tax, "tax_type")
        ):
            indicator = indicator_for_rate(
                _get(tax, "tax_rate"), _get(tax, "not_applicable")
            )
            if indicator:
                candidates.add(indicator)
    if candidates:
        return _one_indicator(candidates, template_name)

    item_tax_rates = _parse_item_tax_rate(item_tax_rate)
    for account, rate in item_tax_rates.items():
        if _is_itbis_account(account) and not _is_withholding_account(account):
            indicator = indicator_for_rate(rate)
            if indicator:
                candidates.add(indicator)
    if candidates:
        return _one_indicator(candidates, template_name)

    for tax in invoice_tax_rows or []:
        if _is_withholding_tax(tax):
            continue
        if not _is_itbis_account(
            f"{_get(tax, 'account_head', '')} {_get(tax, 'description', '')}"
        ):
            continue
        indicator = indicator_for_rate(_get(tax, "rate"))
        if indicator:
            candidates.add(indicator)
    if candidates:
        return _one_indicator(candidates, template_name)

    normalized_legacy_indicator = _normalize_indicator(legacy_indicator)
    if normalized_legacy_indicator:
        return normalized_legacy_indicator
    if template_name:
        raise ValueError(
            f"La plantilla de impuesto {template_name} no tiene un indicador DGII definido "
            "ni una tasa ITBIS identificable."
        )
    return _normalize_indicator(default_indicator) or "1"


def map_native_withholding_allocations(items, tax_rows, item_wise_rows, conversion_rate=1, source_doctype=None):
    """Map ERPNext withholding tax rows to e-CF line amounts when allocation is known."""
    item_names = {
        str(_get(item, "name") or _get(item, "source_row_name") or "")
        for item in items or []
    }
    allocations_by_item = {}
    for tax in tax_rows or []:
        account = str(_get(tax, "account_head", "") or "").strip()
        description = str(_get(tax, "description", "") or "").strip()
        category_type = _normalize_withholding_type(_get(tax, "dgii_withholding_type"))
        if not _is_native_withholding_row(tax, source_doctype):
            continue
        withholding_type = _withholding_type(category_type)

        raw_amount = _get(tax, "tax_amount_after_discount_amount")
        if raw_amount in (None, ""):
            raw_amount = _get(tax, "tax_amount", 0)
        amount = _absolute_money(raw_amount)
        raw_base_amount = _get(tax, "base_tax_amount_after_discount_amount")
        if raw_base_amount in (None, ""):
            raw_base_amount = _get(tax, "base_tax_amount")
        base_amount = (
            _absolute_money(raw_base_amount)
            if raw_base_amount not in (None, "")
            else _amount_in_base_currency(amount, conversion_rate)
        )
        if not amount:
            continue
        if withholding_type not in {"itbis", "isr"}:
            raise ValueError(
                f"La retención de la cuenta {account or description or '(sin cuenta)'} "
                "no se puede mapear a ITBIS o ISR para el e-CF."
            )
        _validate_withholding_deduction(tax, account or description, source_doctype)
        if not item_names:
            raise ValueError("La factura tiene una retención, pero no contiene artículos para asignarla.")

        tax_name = str(_get(tax, "source_row_name") or _get(tax, "name") or "")
        details = [
            detail
            for detail in item_wise_rows or []
            if str(_get(detail, "tax_row", "") or "") == tax_name
        ]
        tax_allocations = {}
        has_explicit_base_allocations = any(
            _get(detail, "base_amount") not in (None, "") for detail in details
        )
        if has_explicit_base_allocations and any(
            _get(detail, "base_amount") in (None, "") for detail in details
        ):
            raise ValueError(
                f"El desglose base por artículo de la retención de {account or description} está incompleto."
            )

        base_allocations = {}
        transaction_allocations = {}
        for detail in details:
            item_name = str(_get(detail, "item_row", "") or "")
            if item_name not in item_names:
                raise ValueError(
                    "El desglose por artículo de la retención contiene una línea desconocida."
                )
            item_amount = _absolute_money(_get(detail, "amount"))
            item_base_amount = _get(detail, "base_amount")
            if item_base_amount not in (None, ""):
                item_base_amount = _absolute_money(item_base_amount)
                transaction_allocations[item_name] = (
                    transaction_allocations.get(item_name, Decimal("0.00")) + item_amount
                )
            else:
                # ERPNext guarda Item Wise Tax Detail.amount en la moneda base de la empresa.
                item_base_amount = item_amount
            base_allocations[item_name] = (
                base_allocations.get(item_name, Decimal("0.00")) + item_base_amount
            )

        if not details:
            if len(item_names) != 1:
                raise ValueError(
                    f"La retención de la cuenta {account or description} no tiene desglose por artículo; "
                    "no se distribuirá entre varias líneas."
                )
            tax_allocations[next(iter(item_names))] = (amount, base_amount)
        else:
            allocated_base_total = sum(base_allocations.values(), Decimal("0.00"))
            if abs(allocated_base_total - base_amount) > MONETARY_TOLERANCE:
                raise ValueError(
                    f"El desglose base por artículo de la retención de {account or description} "
                    "no coincide con el importe base de la fila ERPNext."
                )
            if has_explicit_base_allocations:
                allocated_transaction_total = sum(
                    transaction_allocations.values(), Decimal("0.00")
                )
                if abs(allocated_transaction_total - amount) > MONETARY_TOLERANCE:
                    raise ValueError(
                        f"El desglose por artículo de la retención de {account or description} "
                        "no coincide con el importe de la fila ERPNext."
                    )
            elif not allocated_base_total:
                raise ValueError(
                    f"El desglose base por artículo de la retención de {account or description} "
                    "no permite distribuir el importe de la fila ERPNext."
                )
            else:
                remaining_amount = amount
                ordered_allocations = list(base_allocations.items())
                for index, (item_name, item_base_amount) in enumerate(ordered_allocations):
                    if index == len(ordered_allocations) - 1:
                        item_amount = remaining_amount
                    else:
                        item_amount = (amount * item_base_amount / allocated_base_total).quantize(
                            Decimal("0.01"), rounding=ROUND_HALF_UP
                        )
                        remaining_amount -= item_amount
                    transaction_allocations[item_name] = item_amount

            tax_allocations = {
                item_name: (transaction_allocations[item_name], item_base_amount)
                for item_name, item_base_amount in base_allocations.items()
            }

        fieldname = "itbis_withheld" if withholding_type == "itbis" else "isr_withheld"
        base_fieldname = f"base_{fieldname}"
        for item_name, item_amount in tax_allocations.items():
            item_result = allocations_by_item.setdefault(item_name, {})
            item_result[fieldname] = item_result.get(fieldname, Decimal("0.00")) + item_amount[0]
            item_result[base_fieldname] = (
                item_result.get(base_fieldname, Decimal("0.00")) + item_amount[1]
            )

    return allocations_by_item


def native_withholding_deduction_totals(tax_rows, conversion_rate=1, source_doctype=None):
    """Return ERPNext withholding deductions already subtracted from invoice totals."""
    by_type = native_withholding_deduction_totals_by_type(tax_rows, conversion_rate, source_doctype)
    return {
        "amount": sum((totals["amount"] for totals in by_type.values()), Decimal("0.00")),
        "base_amount": sum((totals["base_amount"] for totals in by_type.values()), Decimal("0.00")),
    }


def native_withholding_deduction_totals_by_type(tax_rows, conversion_rate=1, source_doctype=None):
    """Return ERPNext tax-row withholding deductions separated by DGII tax type."""
    totals = {
        withholding_type: {"amount": Decimal("0.00"), "base_amount": Decimal("0.00")}
        for withholding_type in ("itbis", "isr")
    }
    for tax in tax_rows or []:
        if not _is_native_withholding_row(tax, source_doctype):
            continue
        account = str(_get(tax, "account_head", "") or "").strip()
        description = str(_get(tax, "description", "") or "").strip()
        withholding_type = _withholding_type(
            _normalize_withholding_type(_get(tax, "dgii_withholding_type"))
        )
        raw_amount = _get(tax, "tax_amount_after_discount_amount")
        if raw_amount in (None, ""):
            raw_amount = _get(tax, "tax_amount", 0)
        amount = _absolute_money(raw_amount)
        if not amount:
            continue
        if withholding_type not in totals:
            raise ValueError(
                f"La retención de la cuenta {account or description or '(sin cuenta)'} "
                "no se puede mapear a ITBIS o ISR para el e-CF."
            )
        _validate_withholding_deduction(tax, account or description, source_doctype)

        raw_base_amount = _get(tax, "base_tax_amount_after_discount_amount")
        if raw_base_amount in (None, ""):
            raw_base_amount = _get(tax, "base_tax_amount")
        base_amount = (
            _absolute_money(raw_base_amount)
            if raw_base_amount not in (None, "")
            else _amount_in_base_currency(amount, conversion_rate)
        )
        totals[withholding_type]["amount"] += amount
        totals[withholding_type]["base_amount"] += base_amount
    return totals


def _is_native_withholding_row(tax, source_doctype=None):
    category_type = _normalize_withholding_type(_get(tax, "dgii_withholding_type"))
    if _truthy(_get(tax, "is_tax_withholding_account")) or category_type:
        return True
    if (
        source_doctype == "Purchase Invoice"
        and str(_get(tax, "add_deduct_tax") or "").strip().casefold() == "add"
    ):
        return False
    return _is_withholding_tax(tax)


def purchase_ecf_gross_totals(grand_total, base_grand_total, tax_rows, conversion_rate=1, is_return=False):
    """Compatibility wrapper for the invoice gross-total calculation."""
    if _truthy(is_return):
        grand_total = _absolute_money(grand_total)
        base_grand_total = _absolute_money(base_grand_total)
    return ecf_gross_totals(
        grand_total, base_grand_total, tax_rows, conversion_rate, source_doctype="Purchase Invoice"
    )


def ecf_gross_totals(grand_total, base_grand_total, tax_rows, conversion_rate=1, source_doctype=None):
    """Restore deductible ERPNext withholdings to the e-CF gross total, without changing ERPNext."""
    try:
        rate = Decimal(str(conversion_rate or 1))
        transaction_total = Decimal(str(grand_total or 0))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError("El total o tipo de cambio de la factura no es numérico.")
    if rate <= 0:
        raise ValueError("El tipo de cambio debe ser mayor que cero para calcular el total bruto del e-CF.")
    if base_grand_total in (None, ""):
        base_total = transaction_total * rate
    else:
        try:
            base_total = Decimal(str(base_grand_total))
        except (InvalidOperation, TypeError, ValueError):
            raise ValueError("El total base de la factura no es numérico.")
    deductions = native_withholding_deduction_totals(tax_rows, rate, source_doctype)
    return {
        "grand_total": (transaction_total + deductions["amount"]).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        ),
        "base_grand_total": (base_total + deductions["base_amount"]).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        ),
    }


def native_withholding_account_types_from_categories(categories):
    """Map each configured Tax Withholding Category account to its DGII tax type."""
    account_types = {}
    for category in categories or []:
        withholding_type = _normalize_withholding_type(
            _get(category, "dgii_withholding_type")
        )
        if not withholding_type:
            continue
        for account_row in _get(category, "accounts", []) or []:
            account = str(
                _get(account_row, "account") or _get(account_row, "account_head") or ""
            ).strip()
            if not account:
                continue
            existing_type = account_types.get(account)
            if existing_type and existing_type != withholding_type:
                raise ValueError(
                    f"La cuenta {account} está asociada a categorías DGII de retención incompatibles."
                )
            account_types[account] = withholding_type
    return account_types


def native_withholding_categories_for_invoice(invoice, source_doctype):
    """Return ERPNext withholding categories selected on the invoice, party, or Item."""
    import frappe

    category_names = {
        str(_get(invoice, "tax_withholding_category") or "").strip()
    } - {""}
    party_field = "supplier" if source_doctype == "Purchase Invoice" else "customer"
    party_doctype = "Supplier" if source_doctype == "Purchase Invoice" else "Customer"
    party_name = _get(invoice, party_field)
    if party_name:
        party = frappe.get_cached_doc(party_doctype, party_name)
        category_name = str(_get(party, "tax_withholding_category") or "").strip()
        if category_name:
            category_names.add(category_name)

    for withholding_entry in _get(invoice, "tax_withholding_entries", []) or []:
        category_name = str(
            _get(withholding_entry, "tax_withholding_category") or ""
        ).strip()
        if category_name:
            category_names.add(category_name)

    for item_row in _get(invoice, "items", []) or []:
        category_name = str(_get(item_row, "tax_withholding_category") or "").strip()
        if not category_name:
            item_code = _get(item_row, "item_code")
            if item_code:
                item = frappe.get_cached_doc("Item", item_code)
                item_category_field = (
                    "purchase_tax_withholding_category"
                    if source_doctype == "Purchase Invoice"
                    else "sales_tax_withholding_category"
                )
                category_name = str(_get(item, item_category_field) or "").strip()
        if category_name:
            category_names.add(category_name)

    return [
        frappe.get_cached_doc("Tax Withholding Category", category_name)
        for category_name in sorted(category_names)
    ]


def native_withholding_account_types_for_invoice(invoice, source_doctype):
    categories = native_withholding_categories_for_invoice(invoice, source_doctype)
    return native_withholding_account_types_from_categories(categories)


def annotate_native_withholding_types(tax_rows, account_types, source_doctype=None):
    """Use the category mapping as the source of truth, falling back to row metadata."""
    annotated = []
    for tax in tax_rows or []:
        as_dict = getattr(tax, "as_dict", None)
        row = dict(tax) if isinstance(tax, dict) else as_dict() if callable(as_dict) else {}
        row["dgii_withholding_type"] = native_withholding_type_for_tax_row(row, account_types, source_doctype)
        annotated.append(row)
    return annotated


def native_withholding_type_for_tax_row(tax, account_types, source_doctype=None):
    account = str(_get(tax, "account_head") or "").strip()
    mapped_type = _normalize_withholding_type((account_types or {}).get(account))
    explicit_type = _normalize_withholding_type(_get(tax, "dgii_withholding_type"))
    if mapped_type or explicit_type:
        return (mapped_type or explicit_type).upper()

    label = f"{account} {_get(tax, 'description') or ''}"
    if (
        _is_total_deduction(tax, source_doctype)
        and _is_itbis_account(label)
        and (
            _truthy(_get(tax, "is_tax_withholding_account"))
            or _is_withholding_account(label)
        )
    ):
        return "ITBIS"
    return ""


def ensure_default_item_tax_templates_for_item(item, method=None):
    """Attach default Item Tax Templates unless Item/Item Group already defines company taxes."""
    import frappe

    if not frappe.db.has_column("Item Tax Template", "dgii_tax_indicator"):
        return False

    all_templates = frappe.get_all(
        "Item Tax Template",
        fields=["name", "title", "company", "dgii_tax_indicator", "disabled"],
    )
    templates = [row for row in all_templates if not _truthy(_get(row, "disabled"))]
    companies = {row.company for row in templates if row.company}
    if not companies:
        return False
    company_by_template = {
        row.name: row.company for row in all_templates if row.company
    }
    active_company_by_template = {
        row.name: row.company for row in templates if row.company
    }
    template_by_company_indicator = {}
    for row in templates:
        indicator = _normalize_indicator(row.dgii_tax_indicator)
        if not row.company or not indicator:
            continue
        key = (row.company, indicator)
        if key not in template_by_company_indicator or _is_default_template_title(row.title, indicator):
            template_by_company_indicator[key] = row.name
    item_taxes = _get(item, "taxes", []) or []
    existing_companies = {
        company_by_template.get(_get(row, "item_tax_template"))
        for row in item_taxes
        if _get(row, "item_tax_template")
    }
    group_companies = _item_group_tax_companies(
        _get(item, "item_group"), active_company_by_template
    )
    legacy_indicator = _normalize_indicator(_get(item, "dgii_tax_indicator")) or "1"
    changed = False
    for company in sorted(companies):
        if company in existing_companies or company in group_companies:
            continue
        template_name = template_by_company_indicator.get((company, legacy_indicator))
        if not template_name:
            template_name = template_by_company_indicator.get((company, "1"))
        if template_name:
            _append(item, "taxes", {"item_tax_template": template_name})
            changed = True
    return changed


def apply_sales_invoice_item_tax_defaults(invoice, method=None):
    """Apply ERPNext's 18% default to untaxed sales lines when the company template exists."""
    import frappe

    ecf_type = str(_get(invoice, "dgii_ecf_type") or "").strip()
    if ecf_type == "44" or (ecf_type and ecf_type not in {"31", "32", "33", "34", "45", "46"}):
        return False
    if not frappe.db.has_column("Item Tax Template", "dgii_tax_indicator"):
        return False

    company = _get(invoice, "company")
    default_templates = _company_tax_templates(company)
    if not default_templates or (ecf_type == "46" and not default_templates.get("3")):
        return False

    from erpnext.stock.get_item_details import get_item_tax_template

    changed = False
    for row in _get(invoice, "items", []) or []:
        existing_template_name = _get(row, "item_tax_template")
        if existing_template_name and ecf_type == "46":
            existing_template = frappe.get_cached_doc("Item Tax Template", existing_template_name)
            if _is_default_dgii_18_template(existing_template):
                _set(row, "item_tax_template", default_templates.get("3"))
                changed = True
            continue
        if existing_template_name:
            continue
        item_code = _get(row, "item_code")
        if not item_code:
            continue
        item = frappe.get_cached_doc("Item", item_code)
        legacy_indicator = _normalize_indicator(_get(item, "dgii_tax_indicator"))
        default_indicator = "3" if ecf_type == "46" else legacy_indicator or "1"
        default_template = default_templates.get(default_indicator)
        context = {
            "item_code": item_code,
            "child_doctype": "Sales Invoice Item",
            "company": _get(invoice, "company"),
            "tax_category": _get(invoice, "tax_category"),
            "bill_date": _get(invoice, "posting_date"),
            "posting_date": _get(invoice, "posting_date"),
            "transaction_date": _get(invoice, "posting_date"),
            "base_net_rate": _get(row, "base_net_rate") or _get(row, "base_rate"),
        }
        template_name = None if ecf_type == "46" else get_item_tax_template(context, item=item)
        if not template_name:
            template_name = default_template
        if template_name:
            _set(row, "item_tax_template", template_name)
            changed = True
    return changed


def _company_tax_templates(company):
    import frappe

    rows = frappe.get_all(
        "Item Tax Template",
        filters={
            "company": company,
            "disabled": 0,
        },
        fields=["name", "title", "dgii_tax_indicator"],
        order_by="name asc",
    )
    result = {}
    for row in rows:
        indicator = _normalize_indicator(row.dgii_tax_indicator)
        if not indicator:
            continue
        if indicator not in result or _is_default_template_title(row.title, indicator):
            result[indicator] = row.name
    return result


def _is_default_template_title(title, indicator):
    default_title = _default_template_title(indicator)
    return bool(title and default_title and (title == default_title or title.startswith(f"{default_title} - ")))


def _default_template_title(indicator):
    return next(
        (
            definition["title"]
            for definition in DEFAULT_ITEM_TAX_TEMPLATES
            if definition["indicator"] == indicator
        ),
        None,
    )


def _is_default_dgii_18_template(template):
    taxes = _get(template, "taxes", []) or []
    return (
        _is_default_template_title(_get(template, "title"), "1")
        and bool(taxes)
        and all(
            _is_itbis_account(_get(tax, "tax_type"))
            and not _is_withholding_account(_get(tax, "tax_type"))
            and indicator_for_rate(_get(tax, "tax_rate"), _get(tax, "not_applicable")) == "1"
            for tax in taxes
        )
    )


def _item_group_tax_companies(item_group, company_by_template):
    import frappe

    companies = set()
    while item_group:
        group = frappe.get_cached_doc("Item Group", item_group)
        for row in group.get("taxes") or []:
            if _get(row, "tax_category"):
                continue
            company = company_by_template.get(_get(row, "item_tax_template"))
            if company:
                companies.add(company)
        item_group = group.get("parent_item_group")
    return companies


def _withholding_type(category_type=None):
    return _normalize_withholding_type(category_type)


def _is_total_deduction(tax, source_doctype=None):
    category = _get(tax, "category")
    add_deduct = str(_get(tax, "add_deduct_tax", "") or "").strip()
    if source_doctype != "Sales Invoice":
        return category == "Total" and add_deduct == "Deduct"
    if (category or add_deduct) and not (category == "Total" and add_deduct == "Deduct"):
        return False
    # Las filas de ventas no tienen category ni add_deduct_tax; el signo afecta el total.
    amount = _get(tax, "tax_amount_after_discount_amount")
    if amount in (None, ""):
        amount = _get(tax, "tax_amount", 0)
    base_amount = _get(tax, "base_tax_amount_after_discount_amount")
    if base_amount in (None, ""):
        base_amount = _get(tax, "base_tax_amount")
    return _signed_money(amount) < 0 and (
        base_amount in (None, "") or _signed_money(base_amount) < 0
    )


def _validate_withholding_deduction(tax, label, source_doctype=None):
    if source_doctype not in (None, "Sales Invoice", "Purchase Invoice"):
        raise ValueError("El origen de la factura para la retención no es válido.")
    row_origins = set()
    if _get(tax, "doctype") == "Purchase Taxes and Charges":
        row_origins.add("Purchase Invoice")
    elif _get(tax, "doctype") == "Sales Taxes and Charges":
        row_origins.add("Sales Invoice")
    if _get(tax, "parenttype") in {"Sales Invoice", "Purchase Invoice"}:
        row_origins.add(_get(tax, "parenttype"))
    if len(row_origins) > 1 or (source_doctype and row_origins and source_doctype not in row_origins):
        raise ValueError(f"El origen de la retención de {label} contradice la factura.")
    if _is_total_deduction(tax, source_doctype):
        return
    category = _get(tax, "category")
    add_deduct = _get(tax, "add_deduct_tax")
    if source_doctype == "Sales Invoice" and not category and not add_deduct:
        raise ValueError(
            f"La retención de {label} no es una deducción negativa de ventas con importes consistentes."
        )
    raise ValueError(
        f"La retención de {label} debe ser una fila ERPNext de categoría "
        "Total configurada como Deduct."
    )


def _is_withholding_tax(tax):
    if _truthy(_get(tax, "is_tax_withholding_account")):
        return True
    label = f"{_get(tax, 'account_head', '')} {_get(tax, 'description', '')}".casefold()
    return _is_withholding_account(label)


def _is_withholding_account(value):
    label = str(value or "").casefold()
    return any(marker in label for marker in ("reten", "retenc", "withhold"))


def _is_itbis_account(value):
    return "itbis" in str(value or "").casefold()


def _parse_item_tax_rate(value):
    if isinstance(value, dict):
        return value
    if not value:
        return {}
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _one_indicator(indicators, template_name):
    if len(indicators) != 1:
        raise ValueError(
            f"La plantilla de impuesto {template_name or '(sin nombre)'} contiene tasas ITBIS ambiguas."
        )
    return next(iter(indicators))


def _normalize_indicator(value):
    value = str(value or "").strip()
    if " - " in value:
        value = value.split(" - ", 1)[0].strip()
    return value if value in DGII_INDICATORS else None


def _normalize_withholding_type(value):
    value = str(value or "").strip().upper()
    if value not in DGII_WITHHOLDING_TYPES:
        return None
    return value.lower()


def _is_not_applicable_rate(value):
    if isinstance(value, str) and value.strip().casefold() in {
        "not applicable",
        "not_applicable",
        "no aplicable",
    }:
        return True
    try:
        return Decimal(str(value).strip()) == Decimal("-1")
    except (InvalidOperation, TypeError, ValueError):
        return False


def _signed_money(value):
    try:
        amount = Decimal(str(value or 0))
        if not amount.is_finite():
            raise ValueError
        return amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError("El importe de la retención no es numérico.")


def _absolute_money(value):
    return abs(_signed_money(value))


def _amount_in_base_currency(amount, conversion_rate):
    try:
        rate = Decimal(str(conversion_rate or 1))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError("El tipo de cambio no es válido para convertir la retención a moneda base.")
    if rate <= 0:
        raise ValueError("El tipo de cambio debe ser mayor que cero para convertir la retención.")
    return (amount * rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _truthy(value):
    return str(value or "").strip().casefold() in {"1", "true", "yes", "on"}


def _get(value, key, default=None):
    if isinstance(value, dict):
        return value.get(key, default)
    getter = getattr(value, "get", None)
    return getter(key, default) if callable(getter) else getattr(value, key, default)


def _set(value, key, setting):
    if isinstance(value, dict):
        value[key] = setting
    else:
        setattr(value, key, setting)


def _append(document, fieldname, row):
    if isinstance(document, dict):
        document.setdefault(fieldname, []).append(row)
    else:
        document.append(fieldname, row)