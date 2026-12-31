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

	def test_inbound_renderer_preserves_http_status_code(self):
		renderer = inbound_api.InboundServiceRenderer("/fe/aprobacioncomercial/api/ecf")
		fake_frappe = SimpleNamespace(local=SimpleNamespace(response={}))
		response = inbound_api._json_response({"mensaje": "Conflicto"}, 409)
		captured = {}

		def fake_build_response(data, http_status_code=None, headers=None):
			captured["data"] = data
			captured["http_status_code"] = http_status_code
			captured["headers"] = headers
			return captured

		with (
			patch.object(inbound_api, "frappe", fake_frappe),
			patch.object(renderer, "build_response", side_effect=fake_build_response),
		):
			result = renderer._build_response(response)

		self.assertEqual(result["http_status_code"], 409)
		self.assertEqual(renderer.http_status_code, 409)
		self.assertEqual(fake_frappe.local.response["http_status_code"], 409)
		self.assertIn(b"Conflicto", result["data"])


if __name__ == "__main__":
	unittest.main()