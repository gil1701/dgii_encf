import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from dgii_encf.dgii_encf.doctype.ecf_document.company_address import resolve_company_address_name


class ECFCompanyAddressTests(unittest.TestCase):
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