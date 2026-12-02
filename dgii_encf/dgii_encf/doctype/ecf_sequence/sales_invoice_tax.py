import json


def exempt_sales_invoice_for_ecf_44(invoice):
    """Remove ITBIS charges and item tax rates from e-CF 44 sales invoices."""
    if str(_get(invoice, "dgii_ecf_type") or "").strip() != "44":
        return False

    taxes = list(_get(invoice, "taxes") or [])
    remaining_taxes = [tax for tax in taxes if not _is_itbis(tax)]
    changed = len(remaining_taxes) != len(taxes)
    if changed:
        _set_table(invoice, "taxes", remaining_taxes)

    for item in _get(invoice, "items") or []:
        item_tax_template = _get(item, "item_tax_template")
        if item_tax_template:
            _set(item, "item_tax_template", "")
            changed = True

        raw_tax_rates = _get(item, "item_tax_rate")
        tax_rates = _parse_tax_rates(raw_tax_rates)
        if tax_rates is None:
            if raw_tax_rates:
                _set(item, "item_tax_rate", "{}")
                changed = True
            continue
        exempt_tax_rates = {
            account: rate for account, rate in tax_rates.items() if not _is_itbis_name(account)
        }
        if exempt_tax_rates != tax_rates:
            _set(item, "item_tax_rate", json.dumps(exempt_tax_rates))
            changed = True

    return changed


def _is_itbis(tax):
    return any(
        _is_itbis_name(_get(tax, field))
        for field in ("account_head", "description")
    )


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