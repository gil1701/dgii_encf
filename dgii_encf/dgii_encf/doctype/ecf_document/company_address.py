def resolve_company_address_name(company, get_default_address):
    """Return the linked default address, supporting legacy Company fields."""
    return company.get("company_address") or get_default_address("Company", company.name)