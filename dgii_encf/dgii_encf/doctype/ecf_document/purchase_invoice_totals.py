from decimal import Decimal, InvalidOperation, ROUND_HALF_UP


CENT = Decimal("0.01")


def calculate_purchase_invoice_itbis(taxes, total_taxes_and_charges=0):
    itbis_rows = []
    tax_descriptions = []
    has_deduction = False
    for tax in taxes or []:
        description = " ".join(
            str(tax.get(field) or "") for field in ("account_head", "description")
        ).casefold()
        tax_descriptions.append(description)
        is_deduction = (
            str(tax.get("add_deduct_tax") or "").casefold() == "deduct"
            or bool(str(tax.get("dgii_withholding_type") or "").strip())
            or str(tax.get("is_tax_withholding_account") or "").strip().casefold()
            in {"1", "true", "yes", "on"}
        )
        is_charge = str(tax.get("add_deduct_tax") or "").strip().casefold() == "add"
        has_deduction = has_deduction or is_deduction
        if (
            "itbis" not in description
            or is_deduction
            or (
                not is_charge
                and any(marker in description for marker in ("reten", "withhold"))
            )
            or any(
                marker in str(tax.get("account_head") or "").casefold()
                for marker in ("reten", "retenc", "withhold")
            )
        ):
            continue
        itbis_rows.append(tax)

    if not itbis_rows:
        if has_deduction or any(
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


def received_ecf_totals_differences(invoice_total, invoice_itbis, ecf_total, ecf_itbis):
    differences = []
    for label, invoice_value, ecf_value in (
        ("total", invoice_total, ecf_total),
        ("ITBIS", invoice_itbis, ecf_itbis),
    ):
        if invoice_value in (None, "") or ecf_value in (None, ""):
            continue
        try:
            invoice_amount = _amount(invoice_value, label)
            ecf_amount = _amount(ecf_value, label)
        except ValueError:
            continue
        if invoice_amount != ecf_amount:
            differences.append((label, f"{invoice_amount:.2f}", f"{ecf_amount:.2f}"))
    return differences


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