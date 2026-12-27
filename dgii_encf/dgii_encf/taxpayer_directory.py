import codecs
import csv
import io
import os
import re
import sqlite3
import tempfile
import unicodedata
import zipfile
from contextlib import contextmanager
from datetime import date
from itertools import chain, islice
from pathlib import Path, PurePosixPath
from urllib.parse import urljoin, urlparse

import requests


DIRECTORY_MEMBER = "TMP/DGII_RNC.TXT"
DIRECTORY_DOWNLOAD_URL = "https://dgii.gov.do/app/WebApps/Consultas/RNC/RNC_CONTRIBUYENTES.zip"
MAX_DIRECTORY_DOWNLOAD_SIZE = 100 * 1024 * 1024
MAX_DIRECTORY_SIZE = 200 * 1024 * 1024
MAX_DIRECTORY_REDIRECTS = 5
MINIMUM_DIRECTORY_RECORDS = 100_000


class DirectoryDownloadForbiddenError(ValueError):
	pass


def normalize_tax_identifier(value):
	value = str(value or "").strip()
	if not re.fullmatch(r"[0-9][0-9\s-]*", value):
		raise ValueError("La cédula o el RNC solo puede contener dígitos, espacios y guiones.")

	identifier = re.sub(r"[\s-]", "", value)
	if not re.fullmatch(r"[0-9]{9}|[0-9]{11}", identifier):
		raise ValueError("La cédula debe tener 11 dígitos o el RNC 9 dígitos.")
	return identifier


def _normalize_registry_tax_identifier(value):
	value = str(value or "").strip()
	if not re.fullmatch(r"[0-9][0-9\s-]*", value):
		return ""
	identifier = re.sub(r"[\s-]", "", value)
	if len(identifier) == 8:
		return identifier.zfill(9)
	if len(identifier) == 10:
		return identifier.zfill(11)
	return identifier if len(identifier) in {9, 11} else ""


def build_directory_index(source_path, database_path, minimum_records=MINIMUM_DIRECTORY_RECORDS):
	source_path = Path(source_path)
	database_path = Path(database_path)
	database_path.parent.mkdir(parents=True, exist_ok=True)
	temporary_path = None
	connection = None

	try:
		with _open_directory_text(source_path) as (text_file, file_date):
			with tempfile.NamedTemporaryFile(
				prefix=f".{database_path.name}.", suffix=".tmp", dir=database_path.parent, delete=False
			) as temporary_file:
				temporary_path = Path(temporary_file.name)

			connection = sqlite3.connect(temporary_path)
			connection.execute("PRAGMA journal_mode=DELETE")
			connection.execute("CREATE TABLE taxpayer (tax_id TEXT PRIMARY KEY, legal_name TEXT NOT NULL)")
			connection.execute("CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
			inserted_rows = []
			read_rows = 0
			skipped_rows = 0

			for line_number, fields in _iter_taxpayer_rows(text_file):
				if not fields:
					continue

				if len(fields) < 2:
					skipped_rows += 1
					continue

				read_rows += 1
				tax_id = _normalize_registry_tax_identifier(fields[0])
				legal_name = _clean_name(fields[1])
				if not tax_id or not legal_name:
					skipped_rows += 1
					continue

				inserted_rows.append((tax_id, legal_name))
				if len(inserted_rows) >= 5000:
					connection.executemany("INSERT OR IGNORE INTO taxpayer (tax_id, legal_name) VALUES (?, ?)", inserted_rows)
					connection.commit()
					inserted_rows.clear()

			if inserted_rows:
				connection.executemany("INSERT OR IGNORE INTO taxpayer (tax_id, legal_name) VALUES (?, ?)", inserted_rows)
				connection.commit()

			unique_records = connection.execute("SELECT COUNT(*) FROM taxpayer").fetchone()[0]
			if unique_records < minimum_records:
				raise ValueError(
					f"El listado solo contiene {unique_records} identificaciones válidas; se requiere al menos {minimum_records}."
				)

			metadata = {
				"file_date": file_date.isoformat() if file_date else "",
				"record_count": str(unique_records),
				"read_rows": str(read_rows),
				"skipped_rows": str(skipped_rows),
			}
			connection.executemany("INSERT INTO metadata (key, value) VALUES (?, ?)", metadata.items())
			connection.commit()
			connection.close()
			connection = None

		os.replace(temporary_path, database_path)
		return {
			"file_date": file_date.isoformat() if file_date else "",
			"record_count": unique_records,
			"read_rows": read_rows,
			"skipped_rows": skipped_rows,
		}
	except (OSError, sqlite3.Error, zipfile.BadZipFile) as error:
		raise ValueError("No se pudo leer o indexar el archivo del listado oficial DGII.") from error
	finally:
		if connection:
			connection.close()
		if temporary_path and temporary_path.exists():
			temporary_path.unlink()


def download_directory_archive(destination_path):
	destination_path = Path(destination_path)
	destination_path.parent.mkdir(parents=True, exist_ok=True)
	temporary_path = None

	try:
		with _request_directory_archive() as response:
			if response.status_code == 403:
				raise DirectoryDownloadForbiddenError(
					"DGII rechazó la descarga automatizada (HTTP 403). Descarga el padrón desde la consulta oficial "
					"y usa Importar archivo adjunto."
				)
			if response.status_code != 200:
				raise ValueError(f"DGII respondió HTTP {response.status_code} al descargar el padrón.")

			content_length = response.headers.get("Content-Length")
			if content_length:
				try:
					content_length = int(content_length)
				except (TypeError, ValueError) as error:
					raise ValueError("DGII indicó un tamaño de descarga inválido.") from error
				if content_length <= 0 or content_length > MAX_DIRECTORY_DOWNLOAD_SIZE:
					raise ValueError("El padrón descargado excede el tamaño máximo permitido.")

			with tempfile.NamedTemporaryFile(
				prefix=f".{destination_path.name}.", suffix=".download", dir=destination_path.parent, delete=False
			) as temporary_file:
				temporary_path = Path(temporary_file.name)
				received_bytes = 0
				for chunk in response.iter_content(chunk_size=1024 * 1024):
					if not chunk:
						continue
					received_bytes += len(chunk)
					if received_bytes > MAX_DIRECTORY_DOWNLOAD_SIZE:
						raise ValueError("El padrón descargado excede el tamaño máximo permitido.")
					temporary_file.write(chunk)

		if received_bytes <= 0:
			raise ValueError("DGII devolvió un archivo vacío al descargar el padrón.")
		if content_length and received_bytes != content_length:
			raise ValueError("La descarga del padrón quedó incompleta.")
		if not zipfile.is_zipfile(temporary_path):
			raise ValueError("DGII no devolvió un ZIP válido del padrón de contribuyentes.")

		os.replace(temporary_path, destination_path)
		temporary_path = None
		return destination_path
	except requests.RequestException as error:
		raise ValueError("No se pudo conectar con la descarga pública del padrón DGII.") from error
	finally:
		if temporary_path and temporary_path.exists():
			temporary_path.unlink()


def _request_directory_archive():
	current_url = DIRECTORY_DOWNLOAD_URL
	for redirect_number in range(MAX_DIRECTORY_REDIRECTS + 1):
		response = requests.get(
			current_url,
			stream=True,
			timeout=(10, 60),
			allow_redirects=False,
			headers={"Accept": "application/zip", "User-Agent": "POS Next DGII registry updater"},
		)
		if response.status_code not in {301, 302, 303, 307, 308}:
			return response

		location = response.headers.get("Location")
		response.close()
		if not location:
			raise ValueError("DGII devolvió una redirección sin destino para el padrón.")
		redirected_url = urljoin(current_url, location)
		if not _is_allowed_directory_redirect(redirected_url):
			raise ValueError("DGII redirigió la descarga a un destino HTTPS no permitido.")
		if redirect_number >= MAX_DIRECTORY_REDIRECTS:
			raise ValueError("La descarga del padrón excedió el máximo de redirecciones permitido.")
		current_url = redirected_url
	raise ValueError("La descarga del padrón excedió el máximo de redirecciones permitido.")


def _is_allowed_directory_redirect(url):
	parsed_url = urlparse(url)
	hostname = (parsed_url.hostname or "").rstrip(".").casefold()
	return (
		parsed_url.scheme.casefold() == "https"
		and (hostname == "dgii.gov.do" or hostname.endswith(".dgii.gov.do"))
		and parsed_url.port in {None, 443}
		and not parsed_url.username
		and not parsed_url.password
	)


def lookup_taxpayer(database_path, tax_identifier):
	tax_id = normalize_tax_identifier(tax_identifier)
	database_path = Path(database_path)
	if not database_path.is_file():
		return None

	try:
		with sqlite3.connect(f"{database_path.resolve().as_uri()}?mode=ro", uri=True) as connection:
			row = connection.execute("SELECT legal_name FROM taxpayer WHERE tax_id = ?", (tax_id,)).fetchone()
			if not row:
				return None
			metadata = dict(connection.execute("SELECT key, value FROM metadata"))
	except sqlite3.Error as error:
		raise ValueError("El índice local del listado DGII no se puede leer; vuelve a importarlo.") from error

	return {
		"tax_id": tax_id,
		"legal_name": row[0],
		"file_date": metadata.get("file_date") or "",
	}


def get_directory_metadata(database_path):
	database_path = Path(database_path)
	if not database_path.is_file():
		return None

	try:
		with sqlite3.connect(f"{database_path.resolve().as_uri()}?mode=ro", uri=True) as connection:
			metadata = dict(connection.execute("SELECT key, value FROM metadata"))
	except sqlite3.Error as error:
		raise ValueError("El índice local del listado DGII no se puede leer; vuelve a importarlo.") from error

	return {
		"file_date": metadata.get("file_date") or "",
		"record_count": int(metadata.get("record_count") or 0),
		"read_rows": int(metadata.get("read_rows") or 0),
		"skipped_rows": int(metadata.get("skipped_rows") or 0),
	}


@contextmanager
def _open_directory_text(source_path):
	with source_path.open("rb") as source_file:
		if zipfile.is_zipfile(source_file):
			source_file.seek(0)
			with zipfile.ZipFile(source_file) as archive:
				members = [
					member
					for member in archive.infolist()
					if not member.is_dir()
					and PurePosixPath(member.filename.replace("\\", "/")).suffix.casefold() in {".csv", ".txt"}
				]
				if not members:
					raise ValueError("El ZIP no contiene un archivo TXT/CSV del listado DGII.")
				preferred_members = [
					member
					for member in members
					if "rnc_contribuyentes" in PurePosixPath(member.filename.replace("\\", "/")).name.casefold()
				]
				if preferred_members:
					member = max(preferred_members, key=lambda item: item.file_size)
				elif len(members) == 1:
					member = members[0]
				else:
					raise ValueError(
						"El ZIP contiene varios TXT/CSV y no identifica un archivo RNC_CONTRIBUYENTES."
					)
				member_name = member.filename.replace("\\", "/")
				is_official_archive = member_name.casefold() == DIRECTORY_MEMBER.casefold()
				if member.file_size <= 0 or member.file_size > MAX_DIRECTORY_SIZE:
					raise ValueError("El tamaño del archivo del listado DGII no es válido.")
				file_date = date(*member.date_time[:3]) if is_official_archive else None
				with archive.open(member) as binary_file:
					encoding = "latin-1" if is_official_archive else _detect_text_encoding_stream(binary_file)
					with io.TextIOWrapper(binary_file, encoding=encoding, newline="") as text_file:
						yield text_file, file_date
			return

		if source_path.stat().st_size <= 0 or source_path.stat().st_size > MAX_DIRECTORY_SIZE:
			raise ValueError("El tamaño del archivo del listado DGII no es válido.")
		with open(source_path, "r", encoding=_detect_text_encoding(source_path), newline="") as text_file:
			yield text_file, None


def _clean_name(value):
	value = re.sub(r"[\x00-\x1f\x7f-\x9f]+", " ", str(value or ""))
	return " ".join(value.split())


def _iter_taxpayer_rows(text_file):
	first_line = text_file.readline()
	if not first_line:
		return

	if "|" in first_line:
		for line_number, line in enumerate(chain((first_line,), text_file), start=1):
			line = line.rstrip("\r\n")
			if line:
				fields = [field.strip() for field in line.split("|")]
				if len(fields) != 11:
					raise ValueError(f"El renglón {line_number} no coincide con el formato esperado del listado DGII.")
				yield line_number, fields
		return

	sample_lines = [first_line, *islice(text_file, 29)]
	sample_text = "".join(sample_lines)
	try:
		delimiter = csv.Sniffer().sniff(sample_text, delimiters=",;\t|").delimiter
	except csv.Error:
		delimiter = max((",", ";", "\t", "|"), key=sample_text.count)
	reader = csv.reader(chain(sample_lines, text_file), delimiter=delimiter)
	preview = list(islice(reader, 30))
	header = next(
		((row_index, indexes) for row_index, fields in enumerate(preview) if (indexes := _header_indexes(fields))),
		None,
	)
	if not header:
		yield from enumerate(chain(preview, reader), start=1)
		return

	header_row_index, (identifier_index, legal_name_index) = header
	for row_number, fields in enumerate(preview[header_row_index + 1 :], start=header_row_index + 2):
		if max(identifier_index, legal_name_index) >= len(fields):
			yield row_number, []
		else:
			yield row_number, [fields[identifier_index], fields[legal_name_index]]
	for fields in reader:
		if max(identifier_index, legal_name_index) >= len(fields):
			yield reader.line_num, []
		else:
			yield reader.line_num, [fields[identifier_index], fields[legal_name_index]]


def _header_indexes(fields):
	columns = [_normalize_header(field) for field in fields]
	identifier_names = {
		"cedula",
		"identificacion",
		"numerornc",
		"numerodernc",
		"rnc",
		"rnccedula",
		"rncocedula",
		"rnccontribuyente",
		"identificacionfiscal",
		"taxid",
	}
	legal_name_names = {
		"contribuyente",
		"nombre",
		"nombrecontribuyente",
		"nombreorazonsocial",
		"nombrerazonsocial",
		"nombrerazonsocialcontribuyente",
		"nombrerazon",
		"razonsocial",
		"nombrecompleto",
		"legalname",
	}
	identifier_index = next((index for index, value in enumerate(columns) if value in identifier_names), None)
	legal_name_index = next((index for index, value in enumerate(columns) if value in legal_name_names), None)
	if identifier_index is None or legal_name_index is None:
		return None
	return identifier_index, legal_name_index


def _normalize_header(value):
	value = unicodedata.normalize("NFKD", str(value or "").casefold())
	value = "".join(character for character in value if not unicodedata.combining(character))
	return re.sub(r"[^a-z0-9]", "", value)


def _detect_text_encoding(source_path):
	with open(source_path, "rb") as source_file:
		return _detect_text_encoding_stream(source_file)


def _detect_text_encoding_stream(source_file):
	decoder = codecs.getincrementaldecoder("utf-8-sig")()
	try:
		while chunk := source_file.read(1024 * 1024):
			decoder.decode(chunk)
		decoder.decode(b"", final=True)
	except UnicodeDecodeError:
		encoding = "latin-1"
	else:
		encoding = "utf-8-sig"
	finally:
		source_file.seek(0)
	return encoding