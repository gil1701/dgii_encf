from decimal import Decimal, InvalidOperation, ROUND_HALF_UP


CENT = Decimal("0.01")


def calculate_purchase_invoice_itbis(taxes, total_taxes_and_charges=0):
    itbis_rows = []
    tax_descriptions = []
    for tax in taxes or []:
        description = " ".join(
            str(tax.get(field) or "") for field in ("account_head", "description")
        ).casefold()
        tax_descriptions.append(description)
        if "itbis" not in description or any(
            marker in description for marker in ("reten", "withhold")
        ):
            continue
        itbis_rows.append(tax)

    if not itbis_rows:
        if any(
            marker in description
            for description in tax_descriptions
            for marker in ("isr", "isc", "selectivo", "reten", "withhold", "recargo")
        ):
            return "0.00"
        return _format_amount(total_taxes_and_charges)

    total_itbis = sum(
        (_amount(tax.get("tax_amount"), "El ITBIS calculado en la factura de compra") for tax in itbis_rows),
        Decimal("0.00"),
    )
    return _format_amount(total_itbis)


def validate_received_ecf_totals(_invoice_total, invoice_itbis, _ecf_total, ecf_itbis):
    _amount(invoice_itbis, "El ITBIS de la factura de compra")
    _amount(ecf_itbis, "El ITBIS total del e-CF recibido")


def _amount(value, label):
    try:
        amount = Decimal(str(value or 0))
        if not amount.is_finite():
            raise InvalidOperation
        return amount.quantize(CENT, rounding=ROUND_HALF_UP)
    except (InvalidOperation, TypeError, ValueError) as error:
        raise ValueError(f"{label} no es válido.") from error


def _format_amount(value):
    return f"{_amount(value, 'El importe de ITBIS'):.2f}"