def electronic_invoicing_enabled(value):
    """Treat only an explicit false value as a pause for backward compatibility."""
    if value is None:
        return True
    if isinstance(value, bool):
        return value
    return str(value).strip().casefold() in {"1", "true", "yes"}


def is_electronic_invoicing_enabled(company=None):
    import frappe

    if company:
        settings = frappe.db.get_value(
            "ECF Settings",
            {"company": company},
            ["name", "electronic_invoicing_enabled"],
            as_dict=True,
        )
        if not settings:
            return False
        value = settings.electronic_invoicing_enabled
        return electronic_invoicing_enabled(value)

    settings = frappe.get_all("ECF Settings", fields=["electronic_invoicing_enabled"])
    if not settings:
        return False
    return any(electronic_invoicing_enabled(row.electronic_invoicing_enabled) for row in settings)


def lock_electronic_invoicing_enabled(company):
    import frappe

    rows = frappe.db.sql(
        "SELECT electronic_invoicing_enabled FROM `tabECF Settings` WHERE company = %s FOR UPDATE",
        (company,),
        as_dict=True,
    )
    if not rows:
        return False
    return electronic_invoicing_enabled(rows[0].electronic_invoicing_enabled)


def validate_electronic_invoicing_transition(company, currently_enabled, requested_enabled):
    import frappe
    from frappe import _

    currently_enabled = electronic_invoicing_enabled(currently_enabled)
    requested_enabled = electronic_invoicing_enabled(requested_enabled)
    if currently_enabled and not requested_enabled and frappe.db.exists(
        "ECF Document",
        {"company": company, "dgii_status": "Envío en curso"},
    ):
        frappe.throw(
            _("No se puede pausar mientras hay un envío a DGII en curso. Espera el resultado antes de pausar."),
            frappe.ValidationError,
        )
    return requested_enabled


def ensure_electronic_invoicing_enabled(company=None):
    import frappe
    from frappe import _

    if not is_electronic_invoicing_enabled(company):
        frappe.throw(
            _("La facturación electrónica está pausada para esta empresa. Actívala en Configuración e-CF para continuar."),
            frappe.ValidationError,
        )