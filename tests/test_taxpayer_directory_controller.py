import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

import frappe

from dgii_encf.dgii_encf import taxpayer_directory
from dgii_encf.dgii_encf.doctype.dgii_taxpayer_directory import dgii_taxpayer_directory


class TaxpayerDirectoryControllerTests(unittest.TestCase):
	def test_large_upload_requires_write_permission(self):
		with (
			mock.patch.object(dgii_taxpayer_directory.frappe, "session", mock.Mock(user="Accounts User")),
			mock.patch.object(dgii_taxpayer_directory.frappe, "has_permission", return_value=False),
			mock.patch.object(dgii_taxpayer_directory.frappe, "throw", side_effect=PermissionError),
			mock.patch.object(dgii_taxpayer_directory, "_", side_effect=lambda message: message),
			mock.patch.object(dgii_taxpayer_directory, "start_upload") as start_upload,
			self.assertRaises(PermissionError),
		):
			dgii_taxpayer_directory.start_large_directory_upload("directory.zip", 10)

		start_upload.assert_not_called()

	def test_large_upload_completion_attaches_file_privately_to_directory(self):
		with tempfile.TemporaryDirectory() as temporary_directory:
			file_path = Path(temporary_directory) / "dgii-rnc-upload-id.zip"
			file_path.write_bytes(b"synthetic archive")
			directory = mock.Mock()
			directory.name = "DGII Taxpayer Directory"
			file_doc = mock.Mock(file_url="/private/files/dgii-rnc-upload-id.zip", file_name="directory.zip")
			file_doc.name = "FILE-0001"
			database = mock.Mock()
			with (
				mock.patch.object(dgii_taxpayer_directory.frappe, "session", mock.Mock(user="Accounts User")),
				mock.patch.object(dgii_taxpayer_directory.frappe, "has_permission", return_value=True),
				mock.patch.object(
					dgii_taxpayer_directory.frappe, "get_site_path", return_value=temporary_directory
				),
				mock.patch.object(dgii_taxpayer_directory, "finish_upload", return_value={
					"file_path": file_path,
					"file_name": "directory.zip",
					"file_size": len(b"synthetic archive"),
					"content_hash": "test-hash",
				}),
				mock.patch.object(dgii_taxpayer_directory.frappe, "get_doc", return_value=file_doc) as get_doc,
				mock.patch.object(dgii_taxpayer_directory.frappe, "get_single", return_value=directory),
				mock.patch.object(dgii_taxpayer_directory.frappe, "db", database),
			):
				result = dgii_taxpayer_directory.finish_large_directory_upload("a" * 32)

		file_doc.insert.assert_called_once_with(ignore_permissions=True)
		self.assertTrue(file_doc.flags.copy_from_existing_file)
		self.assertEqual(result["file_url"], file_doc.file_url)
		self.assertEqual(directory.db_set.call_args.args[:2], ("source_file", file_doc.file_url))
		file_properties = get_doc.call_args.args[0]
		self.assertEqual(file_properties["is_private"], 1)
		self.assertEqual(file_properties["attached_to_doctype"], "DGII Taxpayer Directory")
		self.assertEqual(file_properties["attached_to_field"], "source_file")
		database.after_rollback.add.assert_called_once()

	def test_automatic_schedule_is_opt_in_and_enqueues_at_most_once_per_day(self):
		now = datetime(2026, 12, 25, 12, 0)
		fields = {"automatic_updates": 1}
		directory = mock.Mock()
		directory.get.side_effect = fields.get

		def db_set(fieldname, value=None, **kwargs):
			if isinstance(fieldname, dict):
				fields.update(fieldname)
			else:
				fields[fieldname] = value

		directory.db_set.side_effect = db_set
		with (
			mock.patch.object(dgii_taxpayer_directory.frappe, "get_single", return_value=directory),
			mock.patch.object(dgii_taxpayer_directory, "_", side_effect=lambda message: message),
			mock.patch.object(dgii_taxpayer_directory, "now_datetime", return_value=now),
			mock.patch.object(dgii_taxpayer_directory.frappe, "enqueue") as enqueue,
		):
			first_result = dgii_taxpayer_directory.schedule_automatic_directory_update()
			second_result = dgii_taxpayer_directory.schedule_automatic_directory_update()

		self.assertTrue(first_result["queued"])
		self.assertFalse(second_result["queued"])
		enqueue.assert_called_once_with(
			"dgii_encf.dgii_encf.doctype.dgii_taxpayer_directory.dgii_taxpayer_directory.download_and_import_directory",
			queue="long",
			timeout=1800,
			enqueue_after_commit=True,
			automatic=True,
		)
		self.assertEqual(fields["last_automatic_attempt_at"], now)

	def test_automatic_schedule_does_nothing_when_disabled_or_recently_imported(self):
		now = datetime(2026, 12, 25, 12, 0)
		for fields in (
			{"automatic_updates": 0},
			{"automatic_updates": 1, "last_imported_at": now - timedelta(hours=12)},
		):
			with self.subTest(fields=fields):
				directory = mock.Mock()
				directory.get.side_effect = fields.get
				with (
					mock.patch.object(dgii_taxpayer_directory.frappe, "get_single", return_value=directory),
					mock.patch.object(dgii_taxpayer_directory, "now_datetime", return_value=now),
					mock.patch.object(dgii_taxpayer_directory.frappe, "enqueue") as enqueue,
				):
					result = dgii_taxpayer_directory.schedule_automatic_directory_update()

				self.assertFalse(result["queued"])
				enqueue.assert_not_called()
				directory.db_set.assert_not_called()

	def test_automatic_worker_rechecks_opt_in_before_download(self):
		directory = mock.Mock()
		directory.get.return_value = 0
		with (
			mock.patch.object(dgii_taxpayer_directory.frappe, "get_single", return_value=directory),
			mock.patch.object(dgii_taxpayer_directory, "_", side_effect=lambda message: message),
			mock.patch.object(dgii_taxpayer_directory, "download_directory_archive") as download,
		):
			result = dgii_taxpayer_directory.download_and_import_directory(automatic=True)

		self.assertFalse(result["updated"])
		self.assertTrue(result["disabled"])
		download.assert_not_called()

	def test_forbidden_download_is_reported_as_manual_fallback_without_losing_index(self):
		with tempfile.TemporaryDirectory() as temporary_directory:
			index_path = Path(temporary_directory) / "dgii_rnc_directory.sqlite3"
			index_path.write_bytes(b"previous-index")
			download_paths = []
			directory = mock.Mock()

			def reject_download(archive_path):
				download_paths.append(Path(archive_path))
				raise taxpayer_directory.DirectoryDownloadForbiddenError(
					"DGII rechazó la descarga automatizada (HTTP 403). Descarga el padrón desde la consulta oficial "
					"y usa Importar archivo adjunto."
				)

			with (
				mock.patch.object(dgii_taxpayer_directory.frappe, "get_single", return_value=directory),
				mock.patch.object(dgii_taxpayer_directory, "_", side_effect=lambda message: message),
				mock.patch.object(dgii_taxpayer_directory, "get_index_path", return_value=index_path),
				mock.patch.object(dgii_taxpayer_directory, "download_directory_archive", side_effect=reject_download),
				mock.patch.object(dgii_taxpayer_directory.frappe, "log_error") as log_error,
			):
				result = dgii_taxpayer_directory.download_and_import_directory()

			self.assertFalse(result["updated"])
			self.assertTrue(result["manual_import_required"])
			self.assertIn("Importar archivo adjunto", result["message"])
			self.assertEqual(index_path.read_bytes(), b"previous-index")
			self.assertEqual(len(download_paths), 1)
			self.assertFalse(download_paths[0].exists())
			log_error.assert_not_called()
			self.assertTrue(
				any("Importar archivo adjunto" in str(call) for call in directory.db_set.call_args_list)
			)

	def test_automatic_forbidden_download_disables_opt_in(self):
		with tempfile.TemporaryDirectory() as temporary_directory:
			directory = mock.Mock()
			directory.get.return_value = 1
			with (
				mock.patch.object(dgii_taxpayer_directory.frappe, "get_single", return_value=directory),
				mock.patch.object(dgii_taxpayer_directory, "_", side_effect=lambda message: message),
				mock.patch.object(
					dgii_taxpayer_directory,
					"get_index_path",
					return_value=Path(temporary_directory) / "dgii_rnc_directory.sqlite3",
				),
				mock.patch.object(
					dgii_taxpayer_directory,
					"download_directory_archive",
					side_effect=taxpayer_directory.DirectoryDownloadForbiddenError("HTTP 403"),
				),
				mock.patch.object(dgii_taxpayer_directory.frappe, "log_error") as log_error,
			):
				result = dgii_taxpayer_directory.download_and_import_directory(automatic=True)

		self.assertFalse(result["updated"])
		self.assertTrue(result["manual_import_required"])
		self.assertTrue(result["automatic_updates_disabled"])
		self.assertTrue(
			any(call.args[:2] == ("automatic_updates", 0) for call in directory.db_set.call_args_list)
		)
		log_error.assert_not_called()