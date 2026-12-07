def resolve_company_address_name(company, get_default_address):
    """Return the linked default address, supporting legacy Company fields."""
    return company.get("company_address") or get_default_address("Company", company.name)


def address_text(address):
    parts = [
        address.get("address_line1"),
        address.get("address_line2"),
        address.get("city"),
        address.get("state"),
    ]
    return ", ".join(str(part).strip() for part in parts if part and str(part).strip())


def company_address_text(company, get_default_address, get_address):
    address_name = resolve_company_address_name(company, get_default_address)
    if not address_name:
        return ""
    return address_text(get_address(address_name))


def populate_issuer_address(settings, get_company, get_default_address, get_address):
    if getattr(settings, "issuer_address", None) or not getattr(settings, "company", None):
        return

    company = get_company(settings.company)
    settings.issuer_address = company_address_text(company, get_default_address, get_address)[:100]