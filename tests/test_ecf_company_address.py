import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from dgii_encf.dgii_encf.doctype.ecf_document.company_address import (
    populate_issuer_address,
    resolve_company_address_name,
)


class ECFCompanyAddressTests(unittest.TestCase):
    def test_populates_issuer_address_from_company_default_address(self):
        settings = SimpleNamespace(company="Example Company", issuer_address="")
        company = SimpleNamespace(name="Example Company", get=lambda fieldname: None)
        address = SimpleNamespace(
            get=lambda fieldname: {
                "address_line1": "Calle 1",
                "address_line2": "Local 2",
                "city": "Santo Domingo",
                "state": "Distrito Nacional",
            }.get(fieldname)
        )
        get_company = Mock(return_value=company)
        get_default_address = Mock(return_value="Company Address")
        get_address = Mock(return_value=address)

        populate_issuer_address(settings, get_company, get_default_address, get_address)

        self.assertEqual(settings.issuer_address, "Calle 1, Local 2, Santo Domingo, Distrito Nacional")
        get_company.assert_called_once_with("Example Company")
        get_default_address.assert_called_once_with("Company", "Example Company")
        get_address.assert_called_once_with("Company Address")

    def test_preserves_manually_configured_issuer_address(self):
        settings = SimpleNamespace(company="Example Company", issuer_address="Dirección ingresada")
        get_company = Mock()

        populate_issuer_address(settings, get_company, Mock(), Mock())

        self.assertEqual(settings.issuer_address, "Dirección ingresada")
        get_company.assert_not_called()

    def test_leaves_issuer_address_empty_when_company_has_no_address(self):
        settings = SimpleNamespace(company="Example Company", issuer_address="")
        company = SimpleNamespace(name="Example Company", get=lambda fieldname: None)
        get_default_address = Mock(return_value=None)

        populate_issuer_address(settings, Mock(return_value=company), get_default_address, Mock())

        self.assertEqual(settings.issuer_address, "")
        get_default_address.assert_called_once_with("Company", "Example Company")

    def test_uses_default_linked_address_when_company_has_no_legacy_field(self):
        company = SimpleNamespace(name="Example Company", get=lambda fieldname: None)
        get_default_address = Mock(return_value="Company Address")

        address_name = resolve_company_address_name(company, get_default_address)

        self.assertEqual(address_name, "Company Address")
        get_default_address.assert_called_once_with("Company", "Example Company")

    def test_prefers_legacy_company_address_when_available(self):
        company = {"company_address": "Legacy Address", "name": "Example Company"}
        get_default_address = Mock()

        address_name = resolve_company_address_name(company, get_default_address)

        self.assertEqual(address_name, "Legacy Address")
        get_default_address.assert_not_called()


if __name__ == "__main__":
    unittest.main()