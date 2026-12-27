import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from dgii_encf.dgii_encf.taxpayer_directory import (
	DIRECTORY_DOWNLOAD_URL,
	MAX_DIRECTORY_DOWNLOAD_SIZE,
	DirectoryDownloadForbiddenError,
	build_directory_index,
	download_directory_archive,
	get_directory_metadata,
	lookup_taxpayer,
	normalize_tax_identifier,
)


def _directory_line(tax_id, legal_name, *, commercial_name="", activity=""):
	fields = [tax_id, legal_name, commercial_name, activity, "", "", "", "", "01/01/2020", "ACTIVO", "NORMAL"]
	return " | ".join(fields)


class TaxpayerDirectoryTests(unittest.TestCase):
	def test_reads_index_with_relative_database_path(self):
		with tempfile.TemporaryDirectory() as temporary_directory:
			root = Path(temporary_directory)
			csv_path = root / "RNC_CONTRIBUYENTES.csv"
			database_path = root / "dgii_rnc_directory.sqlite3"
			csv_path.write_text("RNC,Nombre\n101123456,EMPRESA EJEMPLO\n", encoding="utf-8")
			build_directory_index(csv_path, database_path, minimum_records=1)
			relative_database_path = Path(os.path.relpath(database_path, Path.cwd()))

			metadata = get_directory_metadata(relative_database_path)
			result = lookup_taxpayer(relative_database_path, "101123456")

		self.assertEqual(metadata["record_count"], 1)
		self.assertEqual(result["legal_name"], "EMPRESA EJEMPLO")

	def test_uses_the_pos_next_registry_archive_and_imports_its_csv_member(self):
		self.assertEqual(
			DIRECTORY_DOWNLOAD_URL,
			"https://dgii.gov.do/app/WebApps/Consultas/RNC/RNC_CONTRIBUYENTES.zip",
		)
		with tempfile.TemporaryDirectory() as temporary_directory:
			root = Path(temporary_directory)
			archive_path = root / "RNC_CONTRIBUYENTES.zip"
			database_path = root / "dgii_rnc_directory.sqlite3"
			with zipfile.ZipFile(archive_path, "w", zipfile.ZIP_DEFLATED) as archive:
				archive.writestr(
					"RNC_CONTRIBUYENTES.csv",
					"RNC,Nombre/Razón Social\n101123456,EMPRESA EJEMPLO\n00123456789,PERSONA EJEMPLO\n",
				)

			result = build_directory_index(archive_path, database_path, minimum_records=2)

			self.assertEqual(result["record_count"], 2)
			self.assertEqual(lookup_taxpayer(database_path, "101123456")["legal_name"], "EMPRESA EJEMPLO")
			self.assertEqual(lookup_taxpayer(database_path, "00123456789")["legal_name"], "PERSONA EJEMPLO")

	def test_imports_pos_next_header_aliases_and_restores_missing_leading_zeroes(self):
		with tempfile.TemporaryDirectory() as temporary_directory:
			root = Path(temporary_directory)
			csv_path = root / "RNC_CONTRIBUYENTES.csv"
			database_path = root / "dgii_rnc_directory.sqlite3"
			csv_path.write_text(
				"Listado de contribuyentes\n"
				"RNC/Cédula,Nombre o Razón Social,Estado\n"
				"12345678,EMPRESA EJEMPLO,ACTIVO\n"
				"1234567890,PERSONA EJEMPLO,ACTIVO\n",
				encoding="utf-8",
			)

			result = build_directory_index(csv_path, database_path, minimum_records=2)

			self.assertEqual(result["record_count"], 2)
			self.assertEqual(lookup_taxpayer(database_path, "012345678")["legal_name"], "EMPRESA EJEMPLO")
			self.assertEqual(lookup_taxpayer(database_path, "01234567890")["legal_name"], "PERSONA EJEMPLO")

	def test_normalizes_nine_digit_rnc_and_eleven_digit_cedula_without_losing_leading_zero(self):
		self.assertEqual(normalize_tax_identifier("101-12345-6"), "101123456")
		self.assertEqual(normalize_tax_identifier("001-2345678-9"), "00123456789")

	def test_rejects_non_numeric_or_wrong_length_identifiers(self):
		for value in ("", "12345678", "1234567890", "12A456789", "123-456-"):
			with self.subTest(value=value), self.assertRaises(ValueError):
				normalize_tax_identifier(value)

	def test_imports_official_zip_and_looks_up_rnc_and_cedula_by_exact_identifier(self):
		with tempfile.TemporaryDirectory() as temporary_directory:
			root = Path(temporary_directory)
			archive_path = root / "DGII_RNC.zip"
			database_path = root / "private" / "dgii_rnc_directory.sqlite3"
			contents = "\r\n".join(
				[
					_directory_line("101123456", "COMPAÑÍA EJEMPLO, SRL"),
					_directory_line("00123456789", "JUAN PÉREZ"),
					_directory_line("101123456", "NOMBRE DUPLICADO"),
				]
			)
			with zipfile.ZipFile(archive_path, "w", zipfile.ZIP_DEFLATED) as archive:
				member = zipfile.ZipInfo("TMP/DGII_RNC.TXT", date_time=(2026, 1, 2, 0, 0, 0))
				archive.writestr(member, contents.encode("latin-1"), compress_type=zipfile.ZIP_DEFLATED)

			result = build_directory_index(archive_path, database_path, minimum_records=2)

			self.assertEqual(result["record_count"], 2)
			self.assertEqual(lookup_taxpayer(database_path, "101-12345-6")["legal_name"], "COMPAÑÍA EJEMPLO, SRL")
			self.assertEqual(lookup_taxpayer(database_path, "001-2345678-9")["legal_name"], "JUAN PÉREZ")
			self.assertEqual(lookup_taxpayer(database_path, "101123456")["file_date"], "2026-01-02")

	def test_imports_a_single_csv_wrapped_in_zip_and_preserves_utf8_names(self):
		with tempfile.TemporaryDirectory() as temporary_directory:
			root = Path(temporary_directory)
			archive_path = root / "RNC_Contribuyentes_Actualizado_19_Dic_2026.zip"
			database_path = root / "dgii_rnc_directory.sqlite3"
			contents = (
				"RNC,Nombre/Razón Social\n"
				'101123456,"COMPAÑÍA EJEMPLO, SRL"\n'
				'00123456789,"JUAN PÉREZ"\n'
			).encode("utf-8")
			with zipfile.ZipFile(archive_path, "w", zipfile.ZIP_DEFLATED) as archive:
				archive.writestr("RNC_Contribuyentes_Actualizado_19_Dic_2026.csv", contents)

			result = build_directory_index(archive_path, database_path, minimum_records=2)

			self.assertEqual(result["record_count"], 2)
			self.assertEqual(result["file_date"], "")
			self.assertEqual(lookup_taxpayer(database_path, "101123456")["legal_name"], "COMPAÑÍA EJEMPLO, SRL")
			self.assertEqual(lookup_taxpayer(database_path, "00123456789")["legal_name"], "JUAN PÉREZ")

	def test_rejects_zip_with_csv_and_additional_file(self):
		with tempfile.TemporaryDirectory() as temporary_directory:
			root = Path(temporary_directory)
			archive_path = root / "directory.zip"
			database_path = root / "dgii_rnc_directory.sqlite3"
			with zipfile.ZipFile(archive_path, "w", zipfile.ZIP_DEFLATED) as archive:
				archive.writestr("directory.csv", "101123456,EMPRESA\n")
				archive.writestr("unexpected.txt", "contenido")

			with self.assertRaisesRegex(ValueError, "ZIP"):
				build_directory_index(archive_path, database_path, minimum_records=1)

	def test_downloads_official_zip_to_the_requested_path(self):
		with tempfile.TemporaryDirectory() as temporary_directory:
			archive_path = Path(temporary_directory) / "dgii_rnc.zip"
			with tempfile.SpooledTemporaryFile() as payload_buffer:
				with zipfile.ZipFile(payload_buffer, "w", zipfile.ZIP_DEFLATED) as archive:
					archive.writestr("TMP/DGII_RNC.TXT", "contenido sintético")
				payload_buffer.seek(0)
				payload = payload_buffer.read()

			response = mock.MagicMock()
			response.__enter__.return_value = response
			response.status_code = 200
			response.headers = {"Content-Length": str(len(payload))}
			response.iter_content.return_value = [payload[:8], payload[8:]]
			with mock.patch("requests.get", return_value=response) as get:
				download_directory_archive(archive_path)
			self.assertEqual(archive_path.read_bytes(), payload)
			get.assert_called_once_with(
				DIRECTORY_DOWNLOAD_URL,
				stream=True,
				timeout=(10, 60),
				allow_redirects=False,
				headers={"Accept": "application/zip", "User-Agent": "POS Next DGII registry updater"},
			)

	def test_rejects_download_over_size_limit_before_streaming(self):
		with tempfile.TemporaryDirectory() as temporary_directory:
			archive_path = Path(temporary_directory) / "dgii_rnc.zip"
			response = mock.MagicMock()
			response.__enter__.return_value = response
			response.status_code = 200
			response.headers = {"Content-Length": str(MAX_DIRECTORY_DOWNLOAD_SIZE + 1)}
			with mock.patch("requests.get", return_value=response):
				with self.assertRaisesRegex(ValueError, "tamaño máximo"):
					download_directory_archive(archive_path)

		self.assertFalse(archive_path.exists())
		response.iter_content.assert_not_called()

	def test_follows_https_redirects_only_within_dgii_domain(self):
		with tempfile.TemporaryDirectory() as temporary_directory:
			archive_path = Path(temporary_directory) / "dgii_rnc.zip"
			with tempfile.SpooledTemporaryFile() as payload_buffer:
				with zipfile.ZipFile(payload_buffer, "w", zipfile.ZIP_DEFLATED) as archive:
					archive.writestr("RNC_CONTRIBUYENTES.csv", "RNC,Nombre\n")
				payload_buffer.seek(0)
				payload = payload_buffer.read()

			redirect = mock.MagicMock(status_code=302, headers={"Location": "/download/RNC_CONTRIBUYENTES.zip"})
			response = mock.MagicMock()
			response.__enter__.return_value = response
			response.status_code = 200
			response.headers = {"Content-Length": str(len(payload))}
			response.iter_content.return_value = [payload]
			with mock.patch("requests.get", side_effect=[redirect, response]) as get:
				download_directory_archive(archive_path)

			self.assertEqual(archive_path.read_bytes(), payload)
			self.assertEqual(get.call_count, 2)
			self.assertEqual(
				get.call_args_list[1].args[0], "https://dgii.gov.do/download/RNC_CONTRIBUYENTES.zip"
			)

	def test_rejects_redirects_outside_https_dgii_domains(self):
		with tempfile.TemporaryDirectory() as temporary_directory:
			archive_path = Path(temporary_directory) / "dgii_rnc.zip"
			redirect = mock.MagicMock(
				status_code=302, headers={"Location": "https://download.example.net/RNC_CONTRIBUYENTES.zip"}
			)
			with mock.patch("requests.get", return_value=redirect) as get:
				with self.assertRaisesRegex(ValueError, "destino HTTPS no permitido"):
					download_directory_archive(archive_path)

		self.assertFalse(archive_path.exists())
		get.assert_called_once()

	def test_enforces_streaming_size_limit_when_content_length_is_missing(self):
		with tempfile.TemporaryDirectory() as temporary_directory:
			archive_path = Path(temporary_directory) / "dgii_rnc.zip"
			response = mock.MagicMock()
			response.__enter__.return_value = response
			response.status_code = 200
			response.headers = {}
			response.iter_content.return_value = [b"12345"]
			with mock.patch(
				"dgii_encf.dgii_encf.taxpayer_directory.MAX_DIRECTORY_DOWNLOAD_SIZE", 4
			):
				with mock.patch("requests.get", return_value=response):
					with self.assertRaisesRegex(ValueError, "tamaño máximo"):
						download_directory_archive(archive_path)

		self.assertFalse(archive_path.exists())

	def test_rejects_non_zip_download(self):
		with tempfile.TemporaryDirectory() as temporary_directory:
			archive_path = Path(temporary_directory) / "dgii_rnc.zip"
			response = mock.MagicMock()
			response.__enter__.return_value = response
			response.status_code = 200
			payload = b"pagina HTML DGII"
			response.headers = {"Content-Length": str(len(payload))}
			response.iter_content.return_value = [payload]
			with mock.patch("requests.get", return_value=response):
				with self.assertRaisesRegex(ValueError, "ZIP válido"):
					download_directory_archive(archive_path)

		self.assertFalse(archive_path.exists())

	def test_rejects_non_success_http_response(self):
		with tempfile.TemporaryDirectory() as temporary_directory:
			archive_path = Path(temporary_directory) / "dgii_rnc.zip"
			response = mock.MagicMock()
			response.__enter__.return_value = response
			response.status_code = 403
			with mock.patch("requests.get", return_value=response):
				with self.assertRaisesRegex(ValueError, "HTTP 403"):
					download_directory_archive(archive_path)

		self.assertFalse(archive_path.exists())

	def test_explains_manual_fallback_when_dgii_forbids_automated_download(self):
		with tempfile.TemporaryDirectory() as temporary_directory:
			archive_path = Path(temporary_directory) / "dgii_rnc.zip"
			response = mock.MagicMock()
			response.__enter__.return_value = response
			response.status_code = 403
			with mock.patch("requests.get", return_value=response):
				with self.assertRaisesRegex(DirectoryDownloadForbiddenError, "Importar archivo adjunto"):
					download_directory_archive(archive_path)

		self.assertFalse(archive_path.exists())

	def test_imports_headered_csv_with_quoted_commas_and_normalizes_control_characters(self):
		with tempfile.TemporaryDirectory() as temporary_directory:
			root = Path(temporary_directory)
			csv_path = root / "DGII_RNC.csv"
			database_path = root / "dgii_rnc_directory.sqlite3"
			csv_path.write_text(
				'RNC,Nombre/Razón Social\n101123456,"EMPRESA, EJEMPLO SRL"\n00123456789,"PERSONA\tFÍSICA"\n',
				encoding="utf-8",
			)

			result = build_directory_index(csv_path, database_path, minimum_records=2)

			self.assertEqual(result["record_count"], 2)
			self.assertEqual(lookup_taxpayer(database_path, "101123456")["legal_name"], "EMPRESA, EJEMPLO SRL")
			self.assertEqual(lookup_taxpayer(database_path, "00123456789")["legal_name"], "PERSONA FÍSICA")

	def test_failed_import_keeps_previous_index_available(self):
		with tempfile.TemporaryDirectory() as temporary_directory:
			root = Path(temporary_directory)
			archive_path = root / "DGII_RNC.zip"
			bad_archive_path = root / "wrong.zip"
			database_path = root / "dgii_rnc_directory.sqlite3"
			with zipfile.ZipFile(archive_path, "w", zipfile.ZIP_DEFLATED) as archive:
				archive.writestr("TMP/DGII_RNC.TXT", _directory_line("101123456", "REGISTRO VIGENTE"))
			with zipfile.ZipFile(bad_archive_path, "w", zipfile.ZIP_DEFLATED) as archive:
				archive.writestr("otro.txt", "contenido inválido")

			build_directory_index(archive_path, database_path, minimum_records=1)
			with self.assertRaises(ValueError):
				build_directory_index(bad_archive_path, database_path, minimum_records=1)

			self.assertEqual(lookup_taxpayer(database_path, "101123456")["legal_name"], "REGISTRO VIGENTE")

	def test_returns_none_for_unknown_id_or_missing_directory(self):
		with tempfile.TemporaryDirectory() as temporary_directory:
			database_path = Path(temporary_directory) / "missing.sqlite3"
			self.assertIsNone(lookup_taxpayer(database_path, "101123456"))


if __name__ == "__main__":
	unittest.main()