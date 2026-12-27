import base64
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from dgii_encf.dgii_encf.directory_upload import (
	MAX_DIRECTORY_UPLOAD_SIZE,
	DIRECTORY_UPLOAD_TTL_SECONDS,
	cancel_directory_upload,
	cleanup_expired_directory_uploads,
	finish_directory_upload,
	start_directory_upload,
	write_directory_upload_chunk,
)


class TaxpayerDirectoryUploadTests(unittest.TestCase):
	def test_uploads_chunks_and_reassembles_a_private_directory_file(self):
		with tempfile.TemporaryDirectory() as temporary_directory:
			root = Path(temporary_directory)
			upload = start_directory_upload(
				root, "RNC_CONTRIBUYENTES.zip", 6, "accounts@example.com", chunk_size=4
			)
			write_directory_upload_chunk(
				root, upload["upload_id"], "accounts@example.com", 0, base64.b64encode(b"1234").decode()
			)
			write_directory_upload_chunk(
				root, upload["upload_id"], "accounts@example.com", 1, base64.b64encode(b"56").decode()
			)

			result = finish_directory_upload(root, upload["upload_id"], "accounts@example.com")

			self.assertEqual(result["file_path"].read_bytes(), b"123456")
			self.assertEqual(result["file_size"], 6)
			self.assertEqual(result["content_hash"], hashlib.md5(b"123456", usedforsecurity=False).hexdigest())
			self.assertEqual(result["file_name"], "RNC_CONTRIBUYENTES.zip")
			self.assertFalse((root / ".dgii_rnc_uploads" / upload["upload_id"]).exists())

	def test_rejects_invalid_names_and_files_larger_than_the_directory_limit(self):
		with tempfile.TemporaryDirectory() as temporary_directory:
			root = Path(temporary_directory)
			for filename in ("../padrón.zip", "rnc.exe", ""):
				with self.subTest(filename=filename), self.assertRaises(ValueError):
					start_directory_upload(root, filename, 1, "accounts@example.com")

			with self.assertRaisesRegex(ValueError, "200 MiB"):
				start_directory_upload(
					root,
					"RNC_CONTRIBUYENTES.zip",
					MAX_DIRECTORY_UPLOAD_SIZE + 1,
					"accounts@example.com",
				)

	def test_rejects_wrong_owner_malformed_chunks_and_duplicate_chunks(self):
		with tempfile.TemporaryDirectory() as temporary_directory:
			root = Path(temporary_directory)
			upload = start_directory_upload(root, "directorio.csv", 4, "accounts@example.com", chunk_size=4)
			upload_id = upload["upload_id"]
			payload = base64.b64encode(b"1234").decode()

			with self.assertRaises(PermissionError):
				write_directory_upload_chunk(root, upload_id, "another@example.com", 0, payload)
			with self.assertRaises(ValueError):
				write_directory_upload_chunk(root, upload_id, "accounts@example.com", 0, "not-base64!")

			write_directory_upload_chunk(root, upload_id, "accounts@example.com", 0, payload)
			with self.assertRaisesRegex(ValueError, "ya fue recibido"):
				write_directory_upload_chunk(root, upload_id, "accounts@example.com", 0, payload)

	def test_cancel_removes_only_the_upload_owned_by_the_current_user(self):
		with tempfile.TemporaryDirectory() as temporary_directory:
			root = Path(temporary_directory)
			upload = start_directory_upload(root, "directorio.csv", 4, "accounts@example.com", chunk_size=4)

			with self.assertRaises(PermissionError):
				cancel_directory_upload(root, upload["upload_id"], "another@example.com")
			self.assertTrue(cancel_directory_upload(root, upload["upload_id"], "accounts@example.com"))
			self.assertFalse((root / ".dgii_rnc_uploads" / upload["upload_id"]).exists())

	def test_expired_upload_sessions_are_removed_by_cleanup(self):
		with tempfile.TemporaryDirectory() as temporary_directory:
			root = Path(temporary_directory)
			with mock.patch("dgii_encf.dgii_encf.directory_upload.time.time", return_value=100):
				upload = start_directory_upload(
					root, "directorio.csv", 4, "accounts@example.com", chunk_size=4
				)
			upload_path = root / ".dgii_rnc_uploads" / upload["upload_id"]
			with mock.patch(
				"dgii_encf.dgii_encf.directory_upload.time.time",
				return_value=100 + DIRECTORY_UPLOAD_TTL_SECONDS + 1,
			):
				removed = cleanup_expired_directory_uploads(root)

		self.assertEqual(removed, 1)
		self.assertFalse(upload_path.exists())


if __name__ == "__main__":
	unittest.main()