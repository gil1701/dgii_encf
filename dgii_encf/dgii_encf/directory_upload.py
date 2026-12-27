import base64
import binascii
import hashlib
import json
import math
import os
import re
import shutil
import time
import uuid
from pathlib import Path


MAX_DIRECTORY_UPLOAD_SIZE = 200 * 1024 * 1024
DIRECTORY_UPLOAD_CHUNK_SIZE = 4 * 1024 * 1024
DIRECTORY_UPLOAD_TTL_SECONDS = 24 * 60 * 60
UPLOAD_ID_PATTERN = re.compile(r"[0-9a-f]{32}")
ALLOWED_DIRECTORY_EXTENSIONS = {".csv", ".txt", ".zip"}


def start_directory_upload(
	root,
	file_name,
	file_size,
	user,
	*,
	max_size=MAX_DIRECTORY_UPLOAD_SIZE,
	chunk_size=DIRECTORY_UPLOAD_CHUNK_SIZE,
):
	root = Path(root)
	file_name = str(file_name or "").strip()
	if (
		not file_name
		or len(file_name) > 255
		or Path(file_name).name != file_name
		or "/" in file_name
		or "\\" in file_name
		or any(ord(character) < 32 for character in file_name)
		or Path(file_name).suffix.casefold() not in ALLOWED_DIRECTORY_EXTENSIONS
	):
		raise ValueError("Selecciona un archivo TXT, CSV o ZIP con un nombre válido.")

	try:
		file_size = int(file_size)
		chunk_size = int(chunk_size)
	except (TypeError, ValueError) as error:
		raise ValueError("El tamaño del archivo no es válido.") from error
	if file_size <= 0 or file_size > max_size:
		raise ValueError("El archivo debe tener un tamaño mayor que cero y no exceder 200 MiB.")
	if chunk_size <= 0 or chunk_size > DIRECTORY_UPLOAD_CHUNK_SIZE:
		raise ValueError("El tamaño del bloque de carga no es válido.")
	if not user:
		raise PermissionError("Debes iniciar sesión para cargar el padrón DGII.")

	session_root = root / ".dgii_rnc_uploads"
	session_root.mkdir(parents=True, exist_ok=True, mode=0o700)
	_cleanup_expired_uploads(session_root)
	upload_id = uuid.uuid4().hex
	session_path = session_root / upload_id
	session_path.mkdir(mode=0o700)
	metadata = {
		"file_name": file_name,
		"file_size": file_size,
		"chunk_size": chunk_size,
		"chunk_count": math.ceil(file_size / chunk_size),
		"user": user,
		"created_at": time.time(),
	}
	(session_path / "metadata.json").write_text(json.dumps(metadata), encoding="utf-8")
	return {
		"upload_id": upload_id,
		"chunk_size": chunk_size,
		"chunk_count": metadata["chunk_count"],
		"max_file_size": max_size,
	}


def write_directory_upload_chunk(root, upload_id, user, chunk_index, chunk_data):
	session_path, metadata = _get_upload_session(root, upload_id, user)
	if (session_path / "finalizing").exists():
		raise ValueError("La carga del padrón ya está finalizando.")
	try:
		chunk_index = int(chunk_index)
	except (TypeError, ValueError) as error:
		raise ValueError("El número de bloque no es válido.") from error
	if chunk_index < 0 or chunk_index >= metadata["chunk_count"]:
		raise ValueError("El número de bloque está fuera de rango.")
	if not isinstance(chunk_data, str):
		raise ValueError("El contenido del bloque no es válido.")
	expected_size = min(
		metadata["chunk_size"], metadata["file_size"] - chunk_index * metadata["chunk_size"]
	)
	if len(chunk_data) > math.ceil(expected_size / 3) * 4:
		raise ValueError("El bloque excede el tamaño permitido.")
	try:
		chunk = base64.b64decode(chunk_data, validate=True)
	except (binascii.Error, ValueError) as error:
		raise ValueError("El contenido del bloque no es Base64 válido.") from error
	if len(chunk) != expected_size:
		raise ValueError("El tamaño del bloque no coincide con lo esperado.")

	chunk_path = session_path / f"{chunk_index:08d}.part"
	try:
		with chunk_path.open("xb") as output_file:
			output_file.write(chunk)
	except FileExistsError as error:
		raise ValueError("Este bloque ya fue recibido.") from error
	return {"received": True, "chunk_index": chunk_index}


def finish_directory_upload(root, upload_id, user):
	root = Path(root)
	session_path, metadata = _get_upload_session(root, upload_id, user)
	finalizing_path = session_path / "finalizing"
	try:
		with finalizing_path.open("x", encoding="utf-8"):
			pass
	except FileExistsError as error:
		raise ValueError("La carga del padrón ya está finalizando.") from error

	file_name = metadata["file_name"]
	file_path = root / f"dgii-rnc-upload-{upload_id}{Path(file_name).suffix.casefold()}"
	temporary_path = root / f".{file_path.name}.tmp"
	content_hash = hashlib.md5(usedforsecurity=False)
	written_bytes = 0
	final_file_created = False
	try:
		with temporary_path.open("xb") as output_file:
			for chunk_index in range(metadata["chunk_count"]):
				chunk_path = session_path / f"{chunk_index:08d}.part"
				if not chunk_path.is_file():
					raise ValueError("Faltan bloques; la carga del padrón no está completa.")
				expected_size = min(
					metadata["chunk_size"], metadata["file_size"] - chunk_index * metadata["chunk_size"]
				)
				if chunk_path.stat().st_size != expected_size:
					raise ValueError("Un bloque guardado tiene un tamaño inesperado.")
				with chunk_path.open("rb") as chunk_file:
					while chunk := chunk_file.read(1024 * 1024):
						output_file.write(chunk)
						content_hash.update(chunk)
						written_bytes += len(chunk)
			output_file.flush()
			os.fsync(output_file.fileno())
		if written_bytes != metadata["file_size"]:
			raise ValueError("La carga del padrón no coincide con el tamaño original.")
		os.replace(temporary_path, file_path)
		final_file_created = True
		shutil.rmtree(session_path)
		return {
			"file_path": file_path,
			"file_name": file_name,
			"file_size": written_bytes,
			"content_hash": content_hash.hexdigest(),
		}
	except Exception:
		if temporary_path.exists():
			temporary_path.unlink()
		if final_file_created and file_path.exists():
			file_path.unlink()
		if finalizing_path.exists():
			finalizing_path.unlink()
		raise


def cancel_directory_upload(root, upload_id, user):
	session_path, _ = _get_upload_session(root, upload_id, user)
	shutil.rmtree(session_path)
	return True


def cleanup_expired_directory_uploads(root):
	session_root = Path(root) / ".dgii_rnc_uploads"
	if not session_root.is_dir():
		return 0
	return _cleanup_expired_uploads(session_root)


def _get_upload_session(root, upload_id, user):
	if not isinstance(upload_id, str) or not UPLOAD_ID_PATTERN.fullmatch(upload_id):
		raise ValueError("El identificador de carga no es válido.")
	session_path = Path(root) / ".dgii_rnc_uploads" / upload_id
	try:
		metadata = json.loads((session_path / "metadata.json").read_text(encoding="utf-8"))
	except (OSError, json.JSONDecodeError) as error:
		raise ValueError("La sesión de carga del padrón no existe o expiró.") from error
	if metadata.get("user") != user:
		raise PermissionError("La sesión de carga pertenece a otro usuario.")
	created_at = metadata.get("created_at")
	if not isinstance(created_at, (int, float)) or created_at < time.time() - DIRECTORY_UPLOAD_TTL_SECONDS:
		shutil.rmtree(session_path)
		raise ValueError("La sesión de carga del padrón expiró; inicia una carga nueva.")
	if (session_path / "finalizing").exists():
		raise ValueError("La carga del padrón ya está finalizando.")
	return session_path, metadata


def _cleanup_expired_uploads(session_root):
	cutoff = time.time() - DIRECTORY_UPLOAD_TTL_SECONDS
	removed = 0
	for session_path in session_root.iterdir():
		if not session_path.is_dir() or not UPLOAD_ID_PATTERN.fullmatch(session_path.name):
			continue
		try:
			metadata = json.loads((session_path / "metadata.json").read_text(encoding="utf-8"))
		except (OSError, json.JSONDecodeError):
			continue
		if isinstance(metadata.get("created_at"), (int, float)) and metadata["created_at"] < cutoff:
			shutil.rmtree(session_path)
			removed += 1
	return removed