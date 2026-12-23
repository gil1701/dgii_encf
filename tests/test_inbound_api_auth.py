import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import frappe.auth as frappe_auth

from dgii_encf.dgii_encf import inbound_api


class InboundAPIAuthenticationTests(unittest.TestCase):
	def test_app_configuration_does_not_create_inbound_user(self):
		created_user = SimpleNamespace(insert=Mock())
		fake_frappe = SimpleNamespace(
			flags=SimpleNamespace(in_install=True),
			db=SimpleNamespace(exists=Mock(return_value=False)),
			get_doc=Mock(return_value=created_user),
		)

		with (
			patch.object(inbound_api, "frappe", fake_frappe),
			patch(
				"dgii_encf.dgii_encf.doctype.ecf_document.printing.ensure_ecf_print_formats"
			),
			patch("dgii_encf.dgii_fiscal_reports.migration.migrate_legacy_fiscal_reports"),
			patch("dgii_encf.installation.ensure_dgii_item_tax_templates"),
		):
			inbound_api.ensure_app_configuration()

		fake_frappe.get_doc.assert_not_called()
		created_user.insert.assert_not_called()

	def test_cached_inbound_bearer_uses_non_persisted_frappe_identity(self):
		fake_frappe = SimpleNamespace(
			local=SimpleNamespace(
				request=SimpleNamespace(
					path="/fe/recepcion/api/ecf",
					headers={"Authorization": "Bearer cached-token"},
				)
			),
			cache=SimpleNamespace(get_value=Mock(return_value={"rnc": "101010101"})),
			set_user=Mock(),
		)

		with patch.object(inbound_api, "frappe", fake_frappe):
			inbound_api.validate_inbound_auth_for_frappe()

		fake_frappe.set_user.assert_called_once_with(inbound_api.INBOUND_AUTH_USER)

	def test_cached_bearer_passes_frappe_global_auth_without_user_record(self):
		session = SimpleNamespace(user="Guest")
		fake_frappe = SimpleNamespace(
			local=SimpleNamespace(
				request=SimpleNamespace(
					path="/fe/recepcion/api/ecf",
					headers={"Authorization": "Bearer cached-token"},
				)
			),
			session=session,
			get_request_header=Mock(return_value="Bearer cached-token"),
			cache=SimpleNamespace(get_value=Mock(return_value={"rnc": "101010101"})),
			set_user=Mock(side_effect=lambda user: setattr(session, "user", user)),
		)

		with (
			patch.object(inbound_api, "frappe", fake_frappe),
			patch.object(frappe_auth, "frappe", fake_frappe),
			patch.object(frappe_auth, "validate_oauth"),
			patch.object(frappe_auth, "validate_auth_via_api_keys"),
			patch.object(
				frappe_auth,
				"validate_auth_via_hooks",
				side_effect=inbound_api.validate_inbound_auth_for_frappe,
			),
			patch.object(frappe_auth, "validate_ip_address") as validate_ip_address,
		):
			frappe_auth.validate_auth()

		self.assertEqual(session.user, inbound_api.INBOUND_AUTH_USER)
		validate_ip_address.assert_called_once_with(inbound_api.INBOUND_AUTH_USER)

	def test_uncached_bearer_does_not_set_frappe_identity(self):
		fake_frappe = SimpleNamespace(
			local=SimpleNamespace(
				request=SimpleNamespace(
					path="/fe/recepcion/api/ecf",
					headers={"Authorization": "Bearer expired-token"},
				)
			),
			cache=SimpleNamespace(get_value=Mock(return_value=None)),
			set_user=Mock(),
		)

		with patch.object(inbound_api, "frappe", fake_frappe):
			inbound_api.validate_inbound_auth_for_frappe()

		fake_frappe.set_user.assert_not_called()


if __name__ == "__main__":
	unittest.main()