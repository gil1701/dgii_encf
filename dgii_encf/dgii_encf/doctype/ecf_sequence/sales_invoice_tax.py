import json


class _ECF44TaxError(ValueError):
    pass


def exempt_sales_invoice_for_ecf_44(invoice):
    """Remove ITBIS charges and item tax rates from e-CF 44 sales invoices."""
    try:
        return _exempt_sales_invoice_for_ecf_44(invoice)
    except _ECF44TaxError as exc:
        if not isinstance(invoice, dict):
            import frappe

            if getattr(frappe.local, "site", None):
                frappe.throw(str(exc))
        raise


def _exempt_sales_invoice_for_ecf_44(invoice):
    if str(_get(invoice, "dgii_ecf_type") or "").strip() != "44":
        return False

    taxes = list(_get(invoice, "taxes") or [])
    for tax in taxes:
        if not _is_withholding(tax) and _is_itbis_name(_get(tax, "description")) and not _is_itbis_name(
            _get(tax, "account_head")
        ):
            raise _ECF44TaxError(
                "La descripción menciona ITBIS, pero la cuenta no lo identifica; revise la fila de impuesto."
            )
    removed_positions = {index for index, tax in enumerate(taxes, 1) if _is_itbis(tax)}
    remaining_taxes = [tax for index, tax in enumerate(taxes, 1) if index not in removed_positions]
    removed_accounts = {_get(tax, "account_head") for tax in taxes if _is_itbis(tax)} - {None, ""}
    retained_accounts = {_get(tax, "account_head") for tax in remaining_taxes} - {None, ""}
    if removed_accounts & retained_accounts:
        raise _ECF44TaxError("La cuenta ITBIS también se usa en otra fila; revise los impuestos del e-CF 44.")

    _validate_tax_references(taxes, removed_positions)
    sales_template = _get(invoice, "taxes_and_charges")
    clear_sales_template = False
    if not remaining_taxes and sales_template:
        template_taxes = list(_load_sales_tax_template(sales_template))
        template_itbis_taxes = [
            tax for tax in template_taxes
            if not _is_withholding(tax) and (
                _is_itbis_name(_get(tax, "account_head")) or _is_itbis_name(_get(tax, "description"))
            )
        ]
        if template_itbis_taxes and len(template_itbis_taxes) != len(template_taxes):
            raise _ECF44TaxError(
                f"La plantilla de impuestos {sales_template} mezcla ITBIS con otros cargos; "
                "seleccione una plantilla compatible con el e-CF 44."
            )
        clear_sales_template = bool(template_itbis_taxes)

    item_changes = []
    for item in _get(invoice, "items") or []:
        item_tax_template = _get(item, "item_tax_template")
        clear_template = False
        if item_tax_template:
            template_taxes = _load_template_taxes(item_tax_template)
            accounts = [_get(tax, "tax_type") for tax in template_taxes]
            if any(not account for account in accounts):
                raise _ECF44TaxError(f"La plantilla {item_tax_template} tiene cuentas de impuesto incompletas.")
            itbis_accounts = [
                account for account in accounts
                if _is_taxable_itbis_account(account, removed_accounts, retained_accounts)
            ]
            if itbis_accounts and len(itbis_accounts) != len(accounts):
                raise _ECF44TaxError(
                    f"La plantilla {item_tax_template} mezcla ITBIS con otros impuestos; "
                    "seleccione una plantilla compatible con el e-CF 44."
                )
            clear_template = bool(itbis_accounts)

        raw_tax_rates = _get(item, "item_tax_rate")
        tax_rates = _parse_tax_rates(raw_tax_rates)
        if tax_rates is None:
            raise _ECF44TaxError("El item_tax_rate del artículo no es válido; revise sus impuestos para el e-CF 44.")
        exempt_tax_rates = {
            account: rate for account, rate in tax_rates.items()
            if not _is_taxable_itbis_account(account, removed_accounts, retained_accounts)
        }
        item_changes.append((item, clear_template, tax_rates, exempt_tax_rates))

    changed = bool(removed_positions)
    if changed:
        _set_table(invoice, "taxes", remaining_taxes)
        for index, tax in enumerate(remaining_taxes, 1):
            if _get(tax, "idx") is not None:
                _set(tax, "idx", index)

    if clear_sales_template:
        _set(invoice, "taxes_and_charges", "")
        changed = True

    for item, clear_template, tax_rates, exempt_tax_rates in item_changes:
        if clear_template:
            _set(item, "item_tax_template", "")
            changed = True
        if exempt_tax_rates != tax_rates:
            _set(item, "item_tax_rate", json.dumps(exempt_tax_rates))
            changed = True

    return changed


def _is_itbis(tax):
    return not _is_withholding(tax) and _is_itbis_name(_get(tax, "account_head"))


def _is_withholding(tax):
    flag = str(_get(tax, "is_tax_withholding_account") or "").strip().casefold()
    return (
        flag in {"1", "true", "yes", "on"}
        or bool(_get(tax, "dgii_withholding_type"))
        or str(_get(tax, "add_deduct_tax") or "").strip().casefold() == "deduct"
        or any(_is_withholding_name(_get(tax, field)) for field in ("account_head", "description"))
    )


def _is_withholding_name(value):
    return any(marker in str(value or "").casefold() for marker in ("reten", "retenc", "withhold"))


def _is_taxable_itbis_account(account, removed_accounts, retained_accounts):
    return account not in retained_accounts and not _is_withholding_name(account) and (
        account in removed_accounts or _is_itbis_name(account)
    )


def _validate_tax_references(taxes, removed_positions):
    for index, tax in enumerate(taxes, 1):
        if index in removed_positions or _get(tax, "charge_type") not in {
            "On Previous Row Amount", "On Previous Row Total"
        }:
            continue
        try:
            row_id = int(str(_get(tax, "row_id") or ""))
        except ValueError:
            row_id = 0
        if any(position < index for position in removed_positions) and (
            row_id < 1 or row_id >= index or any(position <= row_id for position in removed_positions)
        ):
            raise _ECF44TaxError(
                f"La fila de impuesto {index} depende de una fila afectada por la exención e-CF 44; "
                "revise las referencias y bases de impuestos."
            )


def _load_template_taxes(template_name):
    import frappe

    return frappe.get_cached_doc("Item Tax Template", template_name).get("taxes") or []


def _load_sales_tax_template(template_name):
    import frappe

    return frappe.get_cached_doc("Sales Taxes and Charges Template", template_name).get("taxes") or []


def _is_itbis_name(value):
    return "itbis" in str(value or "").casefold()


def _parse_tax_rates(value):
    if isinstance(value, dict):
        return value
    if not value:
        return {}
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return None
    return parsed if isinstance(parsed, dict) else None


def _get(value, key):
    if isinstance(value, dict):
        return value.get(key)
    getter = getattr(value, "get", None)
    return getter(key) if callable(getter) else getattr(value, key, None)


def _set(value, key, setting):
    if isinstance(value, dict):
        value[key] = setting
    else:
        setattr(value, key, setting)


def _set_table(document, fieldname, rows):
    if isinstance(document, dict):
        document[fieldname] = rows
    else:
        document.set(fieldname, rows)