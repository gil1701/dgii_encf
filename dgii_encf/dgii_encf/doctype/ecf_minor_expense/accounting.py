from decimal import Decimal, InvalidOperation


def build_journal_entry_payload(expense):
    """Build a balanced ERPNext journal entry from an ECF Minor Expense."""
    rows = _get(expense, "items") or []
    if not rows:
        raise ValueError("El gasto menor debe tener al menos una línea.")

    accounts = []
    total = Decimal("0")
    for row in rows:
        expense_account = _get(row, "expense_account")
        cost_center = _get(row, "cost_center")
        if not expense_account or not cost_center:
            raise ValueError("Cada línea requiere cuenta de gasto y centro de costo.")

        try:
            amount = Decimal(str(_get(row, "amount") or 0))
        except (InvalidOperation, TypeError, ValueError) as error:
            raise ValueError("El monto de cada gasto debe ser numérico.") from error
        if not amount.is_finite() or amount <= 0:
            raise ValueError("El monto de cada gasto debe ser mayor que cero.")

        amount = float(amount)
        total += Decimal(str(amount))
        accounts.append(
            {
                "account": expense_account,
                "debit_in_account_currency": amount,
                "exchange_rate": 1,
                "cost_center": cost_center,
            }
        )

    payment_account = _get(expense, "payment_account")
    if not payment_account:
        raise ValueError("Selecciona la cuenta de contrapartida del gasto menor.")

    accounts.append(
        {
            "account": payment_account,
            "credit_in_account_currency": float(total),
            "exchange_rate": 1,
        }
    )
    return {
        "doctype": "Journal Entry",
        "voucher_type": "Journal Entry",
        "company": _get(expense, "company"),
        "posting_date": _get(expense, "posting_date"),
        "user_remark": "Gasto menor {0}{1}".format(
            _get(expense, "name"),
            " - " + _get(expense, "dgii_encf") if _get(expense, "dgii_encf") else "",
        ),
        "accounts": accounts,
    }


def validate_minor_expense_accounting(expense, method=None):
    import frappe
    from frappe import _
    from dgii_encf.dgii_encf.doctype.ecf_settings.feature_control import ensure_electronic_invoicing_enabled

    ensure_electronic_invoicing_enabled(expense.company)

    try:
        build_journal_entry_payload(expense)
    except ValueError as error:
        frappe.throw(_(str(error)), frappe.ValidationError)

    company_currency = frappe.db.get_value("Company", expense.company, "default_currency")
    if company_currency and company_currency != "DOP":
        frappe.throw(
            _("El registro contable de gastos menores requiere que la moneda de la empresa sea DOP."),
            frappe.ValidationError,
        )

    _validate_account(expense.payment_account, expense.company, {"Asset", "Liability"})
    for row in _get(expense, "items") or []:
        _validate_account(_get(row, "expense_account"), expense.company, {"Expense"})
        _validate_cost_center(_get(row, "cost_center"), expense.company)


def post_minor_expense_journal_entry(expense, method=None):
    """Create and link the expense journal entry within the source submit transaction."""
    import frappe
    from frappe import _

    frappe.db.sql(
        "SELECT name FROM `tabECF Minor Expense` WHERE name = %s FOR UPDATE",
        (expense.name,),
    )
    linked_entry = expense.get("journal_entry")
    if linked_entry:
        if not frappe.db.exists("Journal Entry", linked_entry):
            frappe.throw(_("El asiento contable vinculado ya no existe."), frappe.ValidationError)
        entry_status, entry_company = frappe.db.get_value(
            "Journal Entry", linked_entry, ["docstatus", "company"]
        )
        if entry_status == 1 and entry_company == expense.company:
            return linked_entry
        frappe.throw(
            _("El gasto menor ya tiene un asiento contable que no está enviado."),
            frappe.ValidationError,
        )

    journal_entry = frappe.get_doc(build_journal_entry_payload(expense))
    journal_entry.flags.ignore_permissions = True
    journal_entry.insert(ignore_permissions=True)
    journal_entry.submit()
    expense.journal_entry = journal_entry.name
    expense.db_set("journal_entry", journal_entry.name, update_modified=False)
    return journal_entry.name


def cancel_minor_expense_journal_entry(expense, method=None):
    """Cancel the linked journal entry when the source expense is cancelled."""
    import frappe
    journal_entry_name = expense.get("journal_entry")
    if not journal_entry_name or not frappe.db.exists("Journal Entry", journal_entry_name):
        return

    journal_entry = frappe.get_doc("Journal Entry", journal_entry_name)
    if journal_entry.docstatus == 1:
        journal_entry.flags.ignore_permissions = True
        journal_entry.cancel()


def _validate_account(account_name, company, allowed_root_types):
    import frappe
    from frappe import _

    account = frappe.db.get_value(
        "Account",
        account_name,
        ["company", "is_group", "disabled", "root_type", "account_currency"],
        as_dict=True,
    )
    if (
        not account
        or account.company != company
        or account.is_group
        or account.disabled
        or account.root_type not in allowed_root_types
        or account.account_currency != "DOP"
    ):
        frappe.throw(
            _("La cuenta {0} debe estar activa, ser de la empresa y tener una clasificación contable válida.").format(
                account_name
            ),
            frappe.ValidationError,
        )


def _validate_cost_center(cost_center_name, company):
    import frappe
    from frappe import _

    cost_center = frappe.db.get_value(
        "Cost Center",
        cost_center_name,
        ["company", "is_group", "disabled"],
        as_dict=True,
    )
    if (
        not cost_center
        or cost_center.company != company
        or cost_center.is_group
        or cost_center.disabled
    ):
        frappe.throw(
            _("El centro de costo {0} debe estar activo y pertenecer a la empresa.").format(
                cost_center_name
            ),
            frappe.ValidationError,
        )


def _get(document, fieldname):
    if isinstance(document, dict):
        return document.get(fieldname)
    getter = getattr(document, "get", None)
    value = getter(fieldname) if callable(getter) else None
    return value if value is not None else getattr(document, fieldname, None)