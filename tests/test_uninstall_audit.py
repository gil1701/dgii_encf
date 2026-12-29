import hashlib
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from dgii_encf import uninstall_audit


class TestUninstallAudit(unittest.TestCase):
	def test_row_as_dict_falls_back_when_attribute_is_not_callable(self):
		class FrappeRow(dict):
			as_dict = None

		record = uninstall_audit._row_as_dict(FrappeRow({"name": "E310000000001"}))

		self.assertEqual(record, {"name": "E310000000001"})

	def test_creates_and_verifies_an_empty_archive(self):
		with tempfile.TemporaryDirectory() as temporary_directory:
			archive_path = Path(temporary_directory) / "audit.zip"

			uninstall_audit._write_archive(str(archive_path), "test.local", [], [])
			uninstall_audit._verify_archive(str(archive_path))

			with zipfile.ZipFile(archive_path) as archive:
				manifest = json.loads(archive.read("manifest.json"))

		self.assertEqual(manifest["archive_format"], "dgii_encf_audit")
		self.assertEqual(manifest["archive_version"], 1)
		self.assertEqual(manifest["entries"], [])

	def test_archives_records_and_attachments_with_hashes_and_safe_paths(self):
		record = {"doctype": "ECF Document", "name": "E310000000001", "signed_xml": "<Signed/>"}
		attachment_content = b"signed fiscal attachment"
		attachment = {
			"file_name": "../../signed.xml",
			"attached_to_doctype": "ECF Document",
			"attached_to_name": "E310000000001",
			"content": attachment_content,
		}

		with tempfile.TemporaryDirectory() as temporary_directory:
			archive_path = Path(temporary_directory) / "audit.zip"
			uninstall_audit._write_archive(
				str(archive_path),
				"test.local",
				[("records/ECF_Document.jsonl", "ECF Document", [record])],
				[attachment],
			)
			uninstall_audit._verify_archive(str(archive_path))

			with zipfile.ZipFile(archive_path) as archive:
				manifest = json.loads(archive.read("manifest.json"))
				attachment_entry = manifest["attachments"][0]
				self.assertEqual(
					archive.read("records/ECF_Document.jsonl").decode("utf-8"),
					json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n",
				)
				self.assertEqual(archive.read(attachment_entry["path"]), attachment_content)
				self.assertEqual(attachment_entry["sha256"], hashlib.sha256(attachment_content).hexdigest())
				self.assertTrue(attachment_entry["path"].startswith("attachments/"))
				self.assertNotIn("..", attachment_entry["path"])

	def test_rejects_archive_entries_that_do_not_match_manifest_hashes(self):
		with tempfile.TemporaryDirectory() as temporary_directory:
			archive_path = Path(temporary_directory) / "audit.zip"
			uninstall_audit._write_archive(
				str(archive_path),
				"test.local",
				[("records/ECF_Document.jsonl", "ECF Document", [{"name": "original"}])],
				[],
			)
			with zipfile.ZipFile(archive_path) as source:
				entries = {name: source.read(name) for name in source.namelist()}
			entries["records/ECF_Document.jsonl"] = b'{"name":"tampered"}\n'
			with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as changed:
				for name, content in entries.items():
					changed.writestr(name, content)

			with self.assertRaisesRegex(RuntimeError, "suma de verificación"):
				uninstall_audit._verify_archive(str(archive_path))

	def test_redacts_credentials_and_certificate_attachment_from_settings(self):
		fields = [
			SimpleNamespace(fieldname="dgii_access_token", fieldtype="Password"),
			SimpleNamespace(fieldname="certificate_password", fieldtype="Password"),
			SimpleNamespace(fieldname="certificate_file", fieldtype="Attach"),
			SimpleNamespace(fieldname="company", fieldtype="Link"),
		]
		fake_frappe = SimpleNamespace(get_meta=lambda doctype: SimpleNamespace(fields=fields))
		record = {
			"doctype": "ECF Settings",
			"dgii_access_token": "secret-token",
			"certificate_password": "secret-password",
			"certificate_file": "/private/files/company.p12",
			"company": "Example Company",
		}

		with patch.object(uninstall_audit, "frappe", fake_frappe):
			result = uninstall_audit._sanitize_record("ECF Settings", record)

		self.assertEqual(result, {"doctype": "ECF Settings", "company": "Example Company"})

	def test_builds_site_archive_from_app_records_custom_fields_and_safe_attachments(self):
		with tempfile.TemporaryDirectory() as temporary_directory:
			file_rows = [
				SimpleNamespace(
					name="FILE-SIGNED",
					file_name="signed.xml",
					attached_to_doctype="ECF Document",
					attached_to_name="E310000000001",
				),
				SimpleNamespace(
					name="FILE-CERT",
					file_name="company.p12",
					attached_to_doctype="ECF Settings",
					attached_to_name="ECF-SETTINGS-1",
				),
			]

			def get_all(doctype, **kwargs):
				if doctype == "Module Def":
					return [SimpleNamespace(name="dgii_encf")]
				if doctype == "DocType":
					return [
						SimpleNamespace(name="ECF Document", issingle=0, istable=0),
						SimpleNamespace(name="ECF Settings", issingle=1, istable=0),
					]
				if doctype == "Custom Field":
					return [
						{"dt": "Sales Invoice", "fieldname": "dgii_ecf_type", "fieldtype": "Select"},
						{"dt": "ECF Settings", "fieldname": "certificate_password", "fieldtype": "Password"},
					]
				if doctype == "ECF Document":
					return [{"name": "E310000000001"}]
				if doctype == "Sales Invoice":
					return [
						{
							"name": "SINV-1",
							"modified": "2026-12-14 12:00:00",
							"dgii_ecf_type": "31",
						}
					]
				if doctype == "File":
					return file_rows
				return []

			def get_doc(doctype, name):
				if doctype == "ECF Document":
					return SimpleNamespace(
						as_dict=lambda: {
							"doctype": doctype,
							"name": name,
							"signed_xml": "/private/files/signed.xml",
						}
					)
				return SimpleNamespace(get_content=lambda: b"signed XML content")

			def get_meta(doctype):
				if doctype == "ECF Settings":
					fields = [
						SimpleNamespace(fieldname="certificate_password", fieldtype="Password"),
						SimpleNamespace(fieldname="certificate_file", fieldtype="Attach"),
					]
				else:
					fields = [SimpleNamespace(fieldname="signed_xml", fieldtype="Attach")]
				return SimpleNamespace(fields=fields)

			fake_frappe = SimpleNamespace(
				local=SimpleNamespace(site="test.local"),
				get_all=Mock(side_effect=get_all),
				get_doc=Mock(side_effect=get_doc),
				get_single=Mock(
					return_value=SimpleNamespace(
						as_dict=lambda: {
							"doctype": "ECF Settings",
							"company": "Example Company",
							"certificate_password": "secret",
							"certificate_file": "/private/files/company.p12",
						}
					)
				),
				get_meta=get_meta,
				db=SimpleNamespace(table_exists=Mock(return_value=True), has_column=Mock(return_value=True)),
				get_site_path=lambda *parts: str(Path(temporary_directory, *parts)),
			)

			with patch.object(uninstall_audit, "frappe", fake_frappe):
				archive_relative_path = uninstall_audit.create_uninstall_audit_archive()

			archive_path = Path(temporary_directory, *archive_relative_path.split("/"))
			with zipfile.ZipFile(archive_path) as archive:
				manifest = json.loads(archive.read("manifest.json"))
				records = archive.read("records/ECF_Settings.jsonl").decode("utf-8")
				custom_fields = archive.read("custom_fields/Sales_Invoice.jsonl").decode("utf-8")
				self.assertIn("signed.xml", [item["file_name"] for item in manifest["attachments"]])
				self.assertNotIn("company.p12", archive.namelist())
				self.assertNotIn("secret", records)
				self.assertIn('"dgii_ecf_type": "31"', custom_fields)
				self.assertEqual(archive.read(manifest["attachments"][0]["path"]), b"signed XML content")


if __name__ == "__main__":
    unittest.main()