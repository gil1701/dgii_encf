import json
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

import frappe
from frappe.utils import cint


EXPENSE_TYPE_2 = "2 - Trabajos, suministros y servicios"
EXPENSE_TYPE_9 = "9 - Compras y gastos que formarán parte del costo de venta"
AMOUNT_PRECISION = Decimal("0.01")
AMOUNTS_AUTO_FIELD = "dgii_606_amounts_auto"


def apply_purchase_invoice_606_defaults(invoice, method=None):
    """Suggest 606 category 9 when a purchase includes inventory; otherwise use category 2."""
    items = [item for item in (invoice.get("items") or []) if item.get("item_code")]
    if not items:
        return

    default_value = get_purchase_invoice_606_expense_type(invoice)
    current_value = invoice.get("dgii_606_expense_type")
    previous_default = invoice.get("dgii_606_expense_type_auto")

    if not current_value or (previous_default and current_value == previous_default):
        invoice.dgii_606_expense_type = default_value
        invoice.dgii_606_expense_type_auto = default_value
    elif previous_default:
        invoice.dgii_606_expense_type_auto = ""


def apply_purchase_invoice_606_amount_defaults(invoice, method=None):
    """Suggest a reconciling goods/services split without replacing manual corrections."""
    if cint(invoice.get("docstatus")):
        return

    suggested = get_purchase_invoice_606_amounts(invoice)
    if suggested is None:
        return

    current = {
        "goods_amount": _money(invoice.get("dgii_606_goods_amount")),
        "services_amount": _money(invoice.get("dgii_606_services_amount")),
    }
    previous_auto = _read_amount_snapshot(invoice.get(AMOUNTS_AUTO_FIELD))
    if previous_auto is not None:
        if current != previous_auto:
            setattr(invoice, AMOUNTS_AUTO_FIELD, "")
            return
    elif any(current.values()):
        return

    invoice.dgii_606_goods_amount = str(suggested["goods_amount"])
    invoice.dgii_606_services_amount = str(suggested["services_amount"])
    setattr(
        invoice,
        AMOUNTS_AUTO_FIELD,
        json.dumps({fieldname: str(amount) for fieldname, amount in suggested.items()}, sort_keys=True),
    )


def get_purchase_invoice_606_expense_type(invoice):
    items = [item for item in (invoice.get("items") or []) if item.get("item_code")]
    if not items:
        return ""
    return EXPENSE_TYPE_9 if any(_is_inventory_item(item) for item in items) else EXPENSE_TYPE_2


def get_purchase_invoice_606_amounts(invoice):
    """Split invoice net total by stock/fixed-asset lines versus service lines."""
    items = list(invoice.get("items") or [])
    if not items:
        return None

    goods_lines = Decimal("0")
    all_lines = Decimal("0")
    for item in items:
        line_amount = _line_net_amount(item, invoice)
        if line_amount is None:
            return None
        all_lines += line_amount
        if _is_inventory_item(item) or cint(item.get("is_fixed_asset")):
            goods_lines += line_amount

    if not all_lines:
        return None

    invoice_net_total = _invoice_net_total(invoice, all_lines)
    goods_amount = (invoice_net_total * goods_lines / all_lines).quantize(
        AMOUNT_PRECISION, rounding=ROUND_HALF_UP
    )
    services_amount = (invoice_net_total - goods_amount).quantize(
        AMOUNT_PRECISION, rounding=ROUND_HALF_UP
    )
    return {"goods_amount": goods_amount, "services_amount": services_amount}


def _is_inventory_item(item):
    is_stock_item = item.get("is_stock_item")
    if is_stock_item is None and item.get("item_code"):
        is_stock_item = _get_item_is_stock_item(item.item_code)
    return bool(cint(is_stock_item)) and not cint(item.get("is_fixed_asset"))


def _line_net_amount(item, invoice):
    for fieldname in ("net_amount", "amount"):
        value = item.get(fieldname)
        if value not in (None, ""):
            return _money(value)
    base_net_amount = item.get("base_net_amount")
    if base_net_amount not in (None, ""):
        conversion_rate = _money(invoice.get("conversion_rate")) or Decimal("1")
        return _money(base_net_amount) / conversion_rate
    return None


def _invoice_net_total(invoice, fallback):
    value = invoice.get("net_total")
    if value not in (None, ""):
        return _money(value)
    base_value = invoice.get("base_net_total")
    if base_value not in (None, ""):
        conversion_rate = _money(invoice.get("conversion_rate")) or Decimal("1")
        return _money(base_value) / conversion_rate
    return fallback


def _money(value):
    try:
        return Decimal(str(value or "0")).quantize(AMOUNT_PRECISION, rounding=ROUND_HALF_UP)
    except (InvalidOperation, TypeError, ValueError):
        return Decimal("0.00")


def _read_amount_snapshot(value):
    if not value:
        return None
    try:
        snapshot = json.loads(value) if isinstance(value, str) else value
    except (TypeError, ValueError):
        return None
    if not isinstance(snapshot, dict) or not {"goods_amount", "services_amount"}.issubset(snapshot):
        return None
    return {fieldname: _money(snapshot[fieldname]) for fieldname in ("goods_amount", "services_amount")}


def _get_item_is_stock_item(item_code):
    return frappe.db.get_value("Item", item_code, "is_stock_item")