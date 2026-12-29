import hashlib
import json
import os
import re
import tempfile
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import frappe


APP_NAME = "dgii_encf"
ARCHIVE_FORMAT = "dgii_encf_audit"
ARCHIVE_VERSION = 1
AUDIT_DIRECTORY = "dgii_encf_audit"
BATCH_SIZE = 500
SECRET_FIELDNAMES = {
    "certificate_password",
    "dgii_access_token",
    "dgii_commercial_approval_token",
    "dgii_status_api_key",
    "password",
}
PRIVATE_FILE_EXTENSIONS = {".key", ".p12", ".pfx", ".pem"}


def create_uninstall_audit_archive():
    doctypes = _get_app_doctypes()
    doctype_names = [row.name for row in doctypes]
    custom_fields = frappe.get_all(
        "Custom Field",
        filters={"module": APP_NAME},
        fields=["dt", "fieldname", "fieldtype"],
        order_by="dt asc, idx asc",
    )
    record_groups = [
        (
            f"records/{_safe_component(row.name)}.jsonl",
            row.name,
            _iter_doctype_records(row.name, bool(row.issingle), bool(row.istable)),
        )
        for row in doctypes
    ]
    record_groups.extend(_iter_custom_field_groups(custom_fields))

    site_name = str(getattr(frappe.local, "site", "site") or "site")
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    filename = f"dgii_encf_audit_{_safe_component(site_name)}_{timestamp}_{uuid.uuid4().hex[:8]}.zip"
    archive_dir = Path(frappe.get_site_path("private", "files", AUDIT_DIRECTORY))
    archive_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(archive_dir, 0o700)
    archive_path = archive_dir / filename

    descriptor, temporary_name = tempfile.mkstemp(
        prefix=".dgii_encf_audit_", suffix=".tmp", dir=str(archive_dir)
    )
    os.close(descriptor)
    os.chmod(temporary_name, 0o600)
    try:
        _write_archive(
            temporary_name,
            site_name,
            record_groups,
            _iter_attached_files(doctype_names),
        )
        _verify_archive(temporary_name)
        os.replace(temporary_name, archive_path)
        os.chmod(archive_path, 0o600)
    except Exception:
        try:
            os.unlink(temporary_name)
        except FileNotFoundError:
            pass
        raise

    return f"private/files/{AUDIT_DIRECTORY}/{filename}"


def _get_app_doctypes():
    modules = frappe.get_all(
        "Module Def", filters={"app_name": APP_NAME}, fields=["name"], order_by="name asc"
    )
    module_names = [row.name for row in modules]
    if not module_names:
        raise RuntimeError("No se encontraron módulos instalados de dgii_encf para archivar.")

    doctypes = frappe.get_all(
        "DocType",
        filters={"module": ["in", module_names], "custom": 0},
        fields=["name", "issingle", "istable"],
        order_by="name asc",
    )
    if not doctypes:
        raise RuntimeError("No se encontraron DocTypes de dgii_encf para archivar.")
    return doctypes


def _iter_doctype_records(doctype, is_single, is_table):
    if is_single:
        yield _sanitize_record(doctype, frappe.get_single(doctype).as_dict())
        return

    offset = 0
    while True:
        rows = frappe.get_all(
            doctype,
            fields=["*"] if is_table else ["name"],
            order_by="name asc",
            limit_start=offset,
            limit_page_length=BATCH_SIZE,
        )
        if not rows:
            break
        for row in rows:
            record = _row_as_dict(row)
            if not is_table:
                record = frappe.get_doc(doctype, record["name"]).as_dict()
            yield _sanitize_record(doctype, record)
        offset += len(rows)
        if len(rows) < BATCH_SIZE:
            break


def _iter_custom_field_groups(custom_fields):
    fields_by_doctype = {}
    for field in custom_fields:
        doctype = field.get("dt")
        fieldname = field.get("fieldname")
        fieldtype = field.get("fieldtype")
        if not doctype or not fieldname:
            continue
        if fieldtype == "Password" or (
            doctype == "ECF Settings" and fieldtype in {"Attach", "Attach Image"}
        ):
            continue
        fields_by_doctype.setdefault(doctype, []).append(fieldname)

    for doctype, fieldnames in sorted(fields_by_doctype.items()):
        if not frappe.db.table_exists(doctype):
            continue
        available_fields = [
            fieldname for fieldname in dict.fromkeys(fieldnames) if frappe.db.has_column(doctype, fieldname)
        ]
        if not available_fields:
            continue
        yield (
            f"custom_fields/{_safe_component(doctype)}.jsonl",
            doctype,
            _iter_custom_field_values(doctype, available_fields),
        )


def _iter_custom_field_values(doctype, fieldnames):
    offset = 0
    or_filters = [[doctype, fieldname, "is", "set"] for fieldname in fieldnames]
    while True:
        rows = frappe.get_all(
            doctype,
            fields=["name", "modified", *fieldnames],
            or_filters=or_filters,
            order_by="name asc",
            limit_start=offset,
            limit_page_length=BATCH_SIZE,
        )
        if not rows:
            break
        for row in rows:
            record = _row_as_dict(row)
            yield {
                "doctype": doctype,
                "name": record.get("name"),
                "modified": record.get("modified"),
                "values": {
                    fieldname: record.get(fieldname)
                    for fieldname in fieldnames
                    if record.get(fieldname) not in (None, "")
                },
            }
        offset += len(rows)
        if len(rows) < BATCH_SIZE:
            break


def _row_as_dict(row):
    as_dict = getattr(row, "as_dict", None)
    return as_dict() if callable(as_dict) else dict(row)


def _iter_attached_files(doctype_names):
    offset = 0
    while True:
        files = frappe.get_all(
            "File",
            filters={"attached_to_doctype": ["in", doctype_names]},
            fields=["name", "file_name", "attached_to_doctype", "attached_to_name"],
            order_by="name asc",
            limit_start=offset,
            limit_page_length=BATCH_SIZE,
        )
        if not files:
            break
        for file_row in files:
            if file_row.attached_to_doctype == "ECF Settings":
                continue
            filename = str(file_row.file_name or "")
            if Path(filename).suffix.lower() in PRIVATE_FILE_EXTENSIONS:
                continue
            file_doc = frappe.get_doc("File", file_row.name)
            content = file_doc.get_content()
            if isinstance(content, str):
                content = content.encode("utf-8")
            if not isinstance(content, bytes):
                raise RuntimeError(f"No se pudo leer el adjunto fiscal {file_row.name}.")
            yield {
                "file_name": filename,
                "attached_to_doctype": file_row.attached_to_doctype,
                "attached_to_name": file_row.attached_to_name,
                "content": content,
            }
        offset += len(files)
        if len(files) < BATCH_SIZE:
            break


def _sanitize_record(doctype, record):
    meta = frappe.get_meta(doctype)
    excluded = set(SECRET_FIELDNAMES)
    for field in meta.fields:
        if field.fieldtype == "Password":
            excluded.add(field.fieldname)
        if doctype == "ECF Settings" and field.fieldtype in {"Attach", "Attach Image"}:
            excluded.add(field.fieldname)

    sanitized = {}
    for key, value in dict(record).items():
        if key in excluded:
            continue
        sanitized[key] = _sanitize_nested_value(value)
    return sanitized


def _sanitize_nested_value(value):
    if isinstance(value, dict):
        doctype = value.get("doctype")
        if doctype:
            return _sanitize_record(doctype, value)
        return {key: _sanitize_nested_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_sanitize_nested_value(item) for item in value]
    return value


def _write_archive(archive_path, site_name, record_groups, attachments):
    entries = []
    record_counts = []
    attachment_manifest = []
    with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for entry_name, doctype, records in record_groups:
            digest = hashlib.sha256()
            size = 0
            count = 0
            with archive.open(entry_name, "w") as stream:
                for record in records:
                    payload = (
                        json.dumps(record, ensure_ascii=False, sort_keys=True, default=str) + "\n"
                    ).encode("utf-8")
                    stream.write(payload)
                    digest.update(payload)
                    size += len(payload)
                    count += 1
            entries.append({"path": entry_name, "sha256": digest.hexdigest(), "size": size})
            record_counts.append({"doctype": doctype, "path": entry_name, "count": count})

        for index, file_record in enumerate(attachments, start=1):
            content = file_record["content"]
            digest = hashlib.sha256(content).hexdigest()
            safe_name = _safe_component(Path(file_record["file_name"]).name)[:80] or "attachment"
            entry_name = f"attachments/{index:06d}_{digest[:16]}_{safe_name}"
            archive.writestr(entry_name, content)
            entries.append({"path": entry_name, "sha256": digest, "size": len(content)})
            attachment_manifest.append(
                {
                    "path": entry_name,
                    "file_name": file_record["file_name"],
                    "attached_to_doctype": file_record["attached_to_doctype"],
                    "attached_to_name": file_record["attached_to_name"],
                    "sha256": digest,
                    "size": len(content),
                }
            )

        manifest = {
            "archive_format": ARCHIVE_FORMAT,
            "archive_version": ARCHIVE_VERSION,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "site": site_name,
            "application": APP_NAME,
            "records": record_counts,
            "attachments": attachment_manifest,
            "entries": entries,
            "redactions": [
                "Password fields and known credential fields are excluded.",
                "ECF Settings certificate attachments and private-key files are excluded.",
            ],
        }
        archive.writestr(
            "manifest.json",
            json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2).encode("utf-8"),
        )


def _verify_archive(archive_path):
    with zipfile.ZipFile(archive_path, "r") as archive:
        corrupt_entry = archive.testzip()
        if corrupt_entry:
            raise RuntimeError(f"El archivo de auditoría está corrupto en {corrupt_entry}.")
        manifest = json.loads(archive.read("manifest.json").decode("utf-8"))
        if manifest.get("archive_format") != ARCHIVE_FORMAT or manifest.get("archive_version") != ARCHIVE_VERSION:
            raise RuntimeError("El formato del archivo de auditoría no se pudo verificar.")
        for entry in manifest.get("entries", []):
            content = archive.read(entry["path"])
            if len(content) != entry["size"] or hashlib.sha256(content).hexdigest() != entry["sha256"]:
                raise RuntimeError(f"La suma de verificación no coincide para {entry['path']}.")


def _safe_component(value):
    component = re.sub(r"[^A-Za-z0-9._-]+", "_", str(value or "")).strip("._")
    return component[:120] or "unknown"