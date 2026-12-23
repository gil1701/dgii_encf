import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from dgii_encf import installation


class TestUninstallCleanup(unittest.TestCase):
	def test_capture_records_only_app_owned_custom_fields(self):
		fields = [
			{
				"dt": "Sales Invoice",
				"fieldname": "dgii_ecf_type",
				"fieldtype": "Select",
				"default": None,
			}
		]
		fake_frappe = SimpleNamespace(
			get_all=Mock(return_value=fields),
			flags={},
			logger=Mock(return_value=Mock()),
		)

		with (
			patch.object(installation, "frappe", fake_frappe),
			patch.object(
				installation,
				"create_uninstall_audit_archive",
				return_value="private/files/dgii_encf_audit/audit.zip",
			) as create_archive,
		):
			installation.capture_uninstall_cleanup_state()

		create_archive.assert_called_once_with()
		fake_frappe.get_all.assert_called_once_with(
			"Custom Field",
			filters={"module": "dgii_encf"},
			fields=["dt", "fieldname", "fieldtype", "default"],
		)
		self.assertEqual(
			fake_frappe.flags[installation.UNINSTALL_CUSTOM_FIELDS_FLAG],
			[
				{
					"dt": "Sales Invoice",
					"fieldname": "dgii_ecf_type",
					"fieldtype": "Select",
					"default": None,
				}
			],
		)
		self.assertEqual(
			fake_frappe.flags[installation.UNINSTALL_AUDIT_ARCHIVE_FLAG],
			"private/files/dgii_encf_audit/audit.zip",
		)

	def test_uninstall_is_aborted_when_audit_archive_cannot_be_created(self):
		fake_frappe = SimpleNamespace(
			get_all=Mock(),
			flags={},
			logger=Mock(return_value=Mock()),
			throw=Mock(side_effect=RuntimeError("cancelled")),
		)

		with (
			patch.object(installation, "frappe", fake_frappe),
			patch.object(installation, "create_uninstall_audit_archive", side_effect=OSError("disk full")),
		):
			with self.assertRaisesRegex(RuntimeError, "cancelled"):
				installation.capture_uninstall_cleanup_state()

		fake_frappe.get_all.assert_not_called()
		fake_frappe.throw.assert_called_once()

	def test_after_uninstall_cleanup_is_noop_for_dry_run(self):
		fake_frappe = SimpleNamespace(
			get_installed_apps=Mock(return_value=["frappe", "erpnext", "dgii_encf"]),
			flags={installation.UNINSTALL_CUSTOM_FIELDS_FLAG: []},
		)

		with patch.object(installation, "frappe", fake_frappe):
			result = installation.cleanup_uninstalled_app_residuals()

		self.assertEqual(result, {"skipped": "dry_run"})

	def test_cleanup_drops_only_empty_unclaimed_columns(self):
		fields = [
			{"dt": "Sales Invoice", "fieldname": "dgii_empty", "fieldtype": "Data"},
			{"dt": "Sales Invoice", "fieldname": "dgii_used", "fieldtype": "Data"},
			{"dt": "Sales Invoice", "fieldname": "dgii_reclaimed", "fieldtype": "Data"},
		]
		database = SimpleNamespace(
			exists=Mock(side_effect=lambda doctype, name: doctype == "DocType"),
			table_exists=Mock(return_value=True),
			has_column=Mock(return_value=True),
			drop_columns=Mock(),
			commit=Mock(),
		)
		metadata = SimpleNamespace(has_field=Mock(side_effect=lambda fieldname: fieldname == "dgii_reclaimed"))
		fake_frappe = SimpleNamespace(
			get_installed_apps=Mock(return_value=["frappe", "erpnext"]),
			flags={installation.UNINSTALL_CUSTOM_FIELDS_FLAG: fields},
			db=database,
			clear_cache=Mock(),
			get_meta=Mock(return_value=metadata),
			logger=Mock(return_value=Mock()),
		)

		with (
			patch.object(installation, "frappe", fake_frappe),
			patch.object(installation, "_custom_field_has_data", side_effect=[False, True]),
			patch.object(installation, "remove_legacy_inbound_service_user", return_value="absent"),
		):
			result = installation.cleanup_uninstalled_app_residuals()

		database.drop_columns.assert_called_once_with("Sales Invoice", ["dgii_empty"])
		self.assertEqual(result["dropped_columns"], ["Sales Invoice.dgii_empty"])
		self.assertEqual(
			result["retained_columns"],
			["Sales Invoice.dgii_used", "Sales Invoice.dgii_reclaimed"],
		)
		database.commit.assert_called_once_with()

	def test_service_user_is_deleted_only_when_it_is_the_unmodified_app_identity(self):
		database = SimpleNamespace(exists=Mock(return_value=True), set_value=Mock())
		user = SimpleNamespace(
			first_name="DGII Incoming API",
			user_type="Website User",
			roles=[],
		)
		fake_frappe = SimpleNamespace(
			db=database,
			get_doc=Mock(return_value=user),
			delete_doc=Mock(),
			clear_cache=Mock(),
			logger=Mock(return_value=Mock()),
		)

		with patch.object(installation, "frappe", fake_frappe):
			result = installation.remove_legacy_inbound_service_user()

		self.assertEqual(result, "deleted")
		fake_frappe.delete_doc.assert_called_once_with(
			"User", "dgii-encf-service@example.com", ignore_permissions=True
		)
		database.set_value.assert_not_called()

	def test_service_user_with_roles_is_not_deleted(self):
		database = SimpleNamespace(exists=Mock(return_value=True), set_value=Mock())
		user = SimpleNamespace(
			first_name="DGII Incoming API",
			user_type="Website User",
			roles=[SimpleNamespace(role="Accounts User")],
		)
		fake_frappe = SimpleNamespace(
			db=database,
			get_doc=Mock(return_value=user),
			delete_doc=Mock(),
			logger=Mock(return_value=Mock()),
		)

		with patch.object(installation, "frappe", fake_frappe):
			result = installation.remove_legacy_inbound_service_user()

		self.assertEqual(result, "retained")
		fake_frappe.delete_doc.assert_not_called()
		database.set_value.assert_not_called()

if __name__ == "__main__":
	unittest.main()