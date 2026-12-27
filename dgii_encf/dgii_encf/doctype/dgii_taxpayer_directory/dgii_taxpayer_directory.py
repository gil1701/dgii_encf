import tempfile
from datetime import timedelta
from pathlib import Path

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, get_datetime, now_datetime
from frappe.utils.file_manager import get_file_path

from dgii_encf.dgii_encf.directory_upload import (
	cancel_directory_upload as cancel_upload,
	cleanup_expired_directory_uploads as cleanup_expired_uploads,
	finish_directory_upload as finish_upload,
	start_directory_upload as start_upload,
	write_directory_upload_chunk as write_upload_chunk,
)
from dgii_encf.dgii_encf.taxpayer_directory import (
	DirectoryDownloadForbiddenError,
	build_directory_index,
	download_directory_archive,
	get_directory_metadata,
	lookup_taxpayer,
)


INDEX_FILENAME = "dgii_rnc_directory.sqlite3"
DIRECTORY_UPDATE_INTERVAL = timedelta(days=1)


class DGIITaxpayerDirectory(Document):
	pass


def get_index_path():
	return Path(frappe.get_site_path("private", "files", INDEX_FILENAME))


@frappe.whitelist()
def get_taxpayer_name(tax_id, party_type):
	if frappe.session.user == "Guest":
		frappe.throw(_("Debes iniciar sesión para consultar el listado local DGII."), frappe.PermissionError)
	if party_type not in {"Customer", "Supplier"}:
		frappe.throw(_("Solo se permite consultar desde Cliente o Proveedor."), frappe.PermissionError)
	if not (
		frappe.has_permission(party_type, "read")
		or frappe.has_permission(party_type, "create")
	):
		frappe.throw(_("No tienes permiso para consultar este registro."), frappe.PermissionError)

	try:
		metadata = get_directory_metadata(get_index_path())
		result = lookup_taxpayer(get_index_path(), tax_id)
	except ValueError as error:
		frappe.throw(_(str(error)), frappe.ValidationError)

	return {
		"available": bool(metadata),
		"found": bool(result),
		"legal_name": result.get("legal_name") if result else "",
		"file_date": result.get("file_date") if result else (metadata or {}).get("file_date", ""),
		"record_count": (metadata or {}).get("record_count", 0),
	}


@frappe.whitelist()
def enqueue_directory_import():
	if not frappe.has_permission("DGII Taxpayer Directory", "write"):
		frappe.throw(_("No tienes permiso para actualizar el listado DGII."), frappe.PermissionError)

	directory = frappe.get_single("DGII Taxpayer Directory")
	file_url = directory.get("source_file")
	file_doc = _get_private_directory_file(file_url)
	directory.db_set("import_status", _("Importación encolada."), update_modified=False)
	frappe.enqueue(
		"dgii_encf.dgii_encf.doctype.dgii_taxpayer_directory.dgii_taxpayer_directory.import_directory_file",
		queue="long",
		timeout=1800,
		enqueue_after_commit=True,
		file_name=file_doc.name,
	)
	return {"queued": True}


@frappe.whitelist()
def enqueue_directory_download():
	if not frappe.has_permission("DGII Taxpayer Directory", "write"):
		frappe.throw(_("No tienes permiso para actualizar el listado DGII."), frappe.PermissionError)

	directory = frappe.get_single("DGII Taxpayer Directory")
	directory.db_set("import_status", _("Descarga del padrón DGII encolada."), update_modified=False)
	frappe.enqueue(
		"dgii_encf.dgii_encf.doctype.dgii_taxpayer_directory.dgii_taxpayer_directory.download_and_import_directory",
		queue="long",
		timeout=1800,
		enqueue_after_commit=True,
	)
	return {"queued": True}


@frappe.whitelist()
def start_large_directory_upload(file_name, file_size):
	_check_directory_write_permission()
	try:
		return start_upload(
			frappe.get_site_path("private", "files"),
			file_name,
			file_size,
			frappe.session.user,
		)
	except PermissionError as error:
		frappe.throw(_(str(error)), frappe.PermissionError)
	except ValueError as error:
		frappe.throw(_(str(error)), frappe.ValidationError)


@frappe.whitelist()
def upload_large_directory_chunk(upload_id, chunk_index, chunk_data):
	_check_directory_write_permission()
	try:
		return write_upload_chunk(
			frappe.get_site_path("private", "files"),
			upload_id,
			frappe.session.user,
			chunk_index,
			chunk_data,
		)
	except PermissionError as error:
		frappe.throw(_(str(error)), frappe.PermissionError)
	except ValueError as error:
		frappe.throw(_(str(error)), frappe.ValidationError)


@frappe.whitelist()
def finish_large_directory_upload(upload_id):
	_check_directory_write_permission()
	file_data = None
	file_doc = None
	try:
		file_data = finish_upload(
			frappe.get_site_path("private", "files"), upload_id, frappe.session.user
		)
		file_doc = frappe.get_doc(
			{
				"doctype": "File",
				"file_name": file_data["file_name"],
				"file_url": f"/private/files/{file_data['file_path'].name}",
				"file_size": file_data["file_size"],
				"content_hash": file_data["content_hash"],
				"is_private": 1,
				"attached_to_doctype": "DGII Taxpayer Directory",
				"attached_to_name": frappe.get_single("DGII Taxpayer Directory").name,
				"attached_to_field": "source_file",
			}
		)
		file_doc.flags.copy_from_existing_file = True
		file_doc.insert(ignore_permissions=True)
		frappe.get_single("DGII Taxpayer Directory").db_set(
			"source_file", file_doc.file_url, update_modified=False
		)
		frappe.db.after_rollback.add(lambda: file_data["file_path"].unlink(missing_ok=True))
		return {"file_url": file_doc.file_url, "file_name": file_doc.file_name}
	except PermissionError as error:
		if file_data and file_data["file_path"].exists():
			file_data["file_path"].unlink()
		frappe.throw(_(str(error)), frappe.PermissionError)
	except ValueError as error:
		if file_data and file_data["file_path"].exists():
			file_data["file_path"].unlink()
		frappe.throw(_(str(error)), frappe.ValidationError)
	except Exception:
		if file_doc and file_doc.name and frappe.db.exists("File", file_doc.name):
			file_doc.delete(ignore_permissions=True)
		elif file_data and file_data["file_path"].exists():
			file_data["file_path"].unlink()
		raise


@frappe.whitelist()
def cancel_large_directory_upload(upload_id):
	_check_directory_write_permission()
	try:
		return cancel_upload(
			frappe.get_site_path("private", "files"), upload_id, frappe.session.user
		)
	except PermissionError as error:
		frappe.throw(_(str(error)), frappe.PermissionError)
	except ValueError as error:
		frappe.throw(_(str(error)), frappe.ValidationError)


def cleanup_expired_large_directory_uploads():
	return cleanup_expired_uploads(frappe.get_site_path("private", "files"))


def _check_directory_write_permission():
	if frappe.session.user == "Guest" or not frappe.has_permission("DGII Taxpayer Directory", "write"):
		frappe.throw(
			_("No tienes permiso para cargar o actualizar el listado DGII."), frappe.PermissionError
		)


def schedule_automatic_directory_update():
	directory = frappe.get_single("DGII Taxpayer Directory")
	if not cint(directory.get("automatic_updates")):
		return {"queued": False, "reason": "disabled"}

	now = now_datetime()
	cutoff = now - DIRECTORY_UPDATE_INTERVAL
	for fieldname in ("last_imported_at", "last_automatic_attempt_at"):
		value = directory.get(fieldname)
		if value and get_datetime(value) > cutoff:
			return {"queued": False, "reason": "recent"}

	directory.db_set(
		{
			"last_automatic_attempt_at": now,
			"import_status": _("Actualización automática del padrón encolada."),
		},
		update_modified=False,
	)
	frappe.enqueue(
		"dgii_encf.dgii_encf.doctype.dgii_taxpayer_directory.dgii_taxpayer_directory.download_and_import_directory",
		queue="long",
		timeout=1800,
		enqueue_after_commit=True,
		automatic=True,
	)
	return {"queued": True}


def import_directory_file(file_name):
	directory = frappe.get_single("DGII Taxpayer Directory")
	file_doc = frappe.get_doc("File", file_name)
	if directory.get("source_file") != file_doc.file_url:
		frappe.throw(_("El archivo seleccionado cambió antes de iniciar la importación."), frappe.ValidationError)
	_get_private_directory_file(file_doc.file_url)
	directory.db_set("import_status", _("Importando archivo; el listado anterior sigue disponible."), update_modified=False)
	return _build_and_record_index(get_file_path(file_doc.file_url))


def download_and_import_directory(automatic=False):
	directory = frappe.get_single("DGII Taxpayer Directory")
	if automatic and not cint(directory.get("automatic_updates")):
		message = _("Actualización automática cancelada porque la opción fue desactivada; el índice anterior se conservó.")
		directory.db_set("import_status", message, update_modified=False)
		return {"updated": False, "disabled": True, "message": message}

	directory.db_set("import_status", _("Descargando el padrón oficial DGII; el listado anterior sigue disponible."), update_modified=False)
	archive_path = None
	index_path = get_index_path()
	try:
		index_path.parent.mkdir(parents=True, exist_ok=True)
		with tempfile.NamedTemporaryFile(
			prefix=".dgii_rnc_directory.", suffix=".zip", dir=index_path.parent, delete=False
		) as archive_file:
			archive_path = Path(archive_file.name)
		download_directory_archive(archive_path)
	except DirectoryDownloadForbiddenError as error:
		message = _("{0} El índice anterior se conservó.").format(str(error))
		if automatic:
			directory.db_set("automatic_updates", 0, update_modified=False)
			message = _(
				"{0} Se desactivaron las actualizaciones automáticas para evitar nuevos intentos; puedes reactivarlas manualmente."
			).format(message)
		directory.db_set("import_status", message, update_modified=False)
		if archive_path and archive_path.exists():
			archive_path.unlink()
		return {
			"updated": False,
			"manual_import_required": True,
			"automatic_updates_disabled": automatic,
			"message": message,
		}
	except Exception as error:
		_mark_directory_import_failed(error)
		if archive_path and archive_path.exists():
			archive_path.unlink()
		raise

	try:
		directory.db_set(
			"import_status",
			_("Descarga completa; importando padrón y conservando el índice anterior."),
			update_modified=False,
		)
		return _build_and_record_index(archive_path)
	finally:
		if archive_path and archive_path.exists():
			archive_path.unlink()


def _build_and_record_index(source_path):
	try:
		result = build_directory_index(source_path, get_index_path())
	except Exception as error:
		_mark_directory_import_failed(error)
		raise

	directory = frappe.get_single("DGII Taxpayer Directory")
	directory.db_set(
		{
			"import_status": _("Listado local actualizado correctamente."),
			"last_imported_at": now_datetime(),
			"file_date": result["file_date"] or None,
			"record_count": result["record_count"],
		},
		update_modified=False,
	)
	return result


def _mark_directory_import_failed(error):
	directory = frappe.get_single("DGII Taxpayer Directory")
	directory.db_set(
		"import_status",
		_("Falló la actualización: {0}. El índice anterior se conservó.").format(str(error)[:500]),
		update_modified=False,
	)
	frappe.log_error(title="Error al actualizar listado RNC DGII", message=frappe.get_traceback())


def _get_private_directory_file(file_url):
	if not file_url or not str(file_url).startswith("/private/files/"):
		frappe.throw(_("Adjunta el archivo oficial como archivo privado."), frappe.ValidationError)

	file_info = frappe.db.get_value(
		"File",
		{"file_url": file_url},
		["name", "is_private", "attached_to_doctype", "attached_to_name"],
		as_dict=True,
	)
	if (
		not file_info
		or not file_info.is_private
		or file_info.attached_to_doctype != "DGII Taxpayer Directory"
		or file_info.attached_to_name != "DGII Taxpayer Directory"
	):
		frappe.throw(_("El listado debe ser un archivo privado adjunto a esta configuración."), frappe.ValidationError)
	return frappe.get_doc("File", file_info.name)