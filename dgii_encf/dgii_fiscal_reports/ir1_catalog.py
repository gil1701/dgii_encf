import json
from collections import Counter
from functools import lru_cache
from pathlib import Path


CATALOG_PATH = Path(__file__).with_name("data") / "ir1_catalog.json"


@lru_cache(maxsize=1)
def get_ir1_catalog():
	with CATALOG_PATH.open(encoding="utf-8") as catalog_file:
		catalog = json.load(catalog_file)
	common_annexes = catalog.pop("common_annexes", {})
	for version in catalog["versions"].values():
		version["annexes"] = {
			**{annex_code: list(items) for annex_code, items in common_annexes.items()},
			**version.get("annexes", {}),
		}
	return catalog


def get_supported_ir1_versions():
	return tuple(get_ir1_catalog()["versions"])


def get_ir1_line(form_version, annex_code, line_code):
	version = get_ir1_catalog()["versions"].get(str(form_version or "").strip())
	if not version:
		return None
	annex = version["annexes"].get(str(annex_code or "").strip().upper())
	if not annex:
		return None
	line_code = str(line_code or "").strip()
	return next(
		(
			{"code": code, "label": label}
			for code, label in (_parse_catalog_item(item) for item in annex)
			if code == line_code
		),
		None,
	)


def get_ir1_catalog_line_name(form_version, annex_code, line_code):
	if not get_ir1_line(form_version, annex_code, line_code):
		return None
	return f"{str(form_version).replace('IR-1-', '')}-{str(annex_code).upper()}-{str(line_code).replace('.', '-')}"


def get_ir1_catalog_line_record_name(form_version, annex_code, line_code):
	import frappe

	return frappe.db.get_value(
		"DGII IR1 Catalog Line",
		{
			"form_version": form_version,
			"annex_code": str(annex_code or "").upper(),
			"line_code": str(line_code or "").strip(),
		},
		"name",
	)


def iter_ir1_catalog_lines(form_version=None):
	catalog = get_ir1_catalog()
	versions = catalog["versions"]
	if form_version:
		versions = {form_version: versions[form_version]} if form_version in versions else {}
	for version_name, version in versions.items():
		for annex_code, items in version["annexes"].items():
			for item in items:
				line_code, line_label = _parse_catalog_item(item)
				yield {
					"form_version": version_name,
					"annex_code": annex_code,
					"line_code": line_code,
					"line_label": line_label,
				}


def validate_ir1_catalog_line(form_version, annex_code, line_code, line_label=None):
	line = get_ir1_line(form_version, annex_code, line_code)
	if not line:
		if form_version not in get_supported_ir1_versions():
			raise ValueError(f"No hay un catálogo oficial instalado para la versión {form_version or '(sin versión)'}.")
		raise ValueError(f"La casilla {annex_code} {line_code} no existe en el catálogo oficial {form_version}.")
	if line_label and str(line_label).strip() != line["label"]:
		raise ValueError(
			f"La descripción de {annex_code} {line_code} no coincide con la publicada por la DGII: {line['label']}."
		)
	return line


def sync_ir1_catalog_lines():
	import frappe
	from frappe.model.rename_doc import rename_doc

	rows = list(iter_ir1_catalog_lines())
	line_keys = [(row["form_version"], row["annex_code"], row["line_code"]) for row in rows]
	if len(line_keys) != len(set(line_keys)):
		raise ValueError("El catálogo fuente IR-1 contiene códigos duplicados por versión y anexo.")

	for row in rows:
		existing_rows = frappe.get_all(
			"DGII IR1 Catalog Line",
			filters={
				"form_version": row["form_version"],
				"annex_code": row["annex_code"],
				"line_code": row["line_code"],
			},
			fields=["name"],
			order_by="name asc",
			limit_page_length=0,
		)
		if not existing_rows:
			frappe.get_doc({"doctype": "DGII IR1 Catalog Line", **row}).insert(ignore_permissions=True)
			continue

		preferred_name = get_ir1_catalog_line_name(
			row["form_version"], row["annex_code"], row["line_code"]
		)
		existing_names = {existing.get("name") for existing in existing_rows}
		canonical_name = preferred_name if preferred_name in existing_names else existing_rows[0].get("name")
		if frappe.db.exists("DGII IR1 Catalog Line", preferred_name) and preferred_name not in existing_names:
			raise ValueError(f"El nombre {preferred_name} ya pertenece a otra partida del catálogo IR-1.")

		for existing in existing_rows:
			if existing.get("name") == canonical_name:
				continue
			rename_doc(
				"DGII IR1 Catalog Line",
				existing.get("name"),
				canonical_name,
				force=True,
				merge=True,
				ignore_permissions=True,
				show_alert=False,
				rebuild_search=False,
			)

		existing = frappe.db.get_value(
			"DGII IR1 Catalog Line",
			canonical_name,
			["form_version", "annex_code", "line_code", "line_label"],
			as_dict=True,
		)
		if any(existing.get(fieldname) != row[fieldname] for fieldname in row):
			frappe.db.set_value("DGII IR1 Catalog Line", canonical_name, row, update_modified=False)


def verify_ir1_catalog_lines():
	import frappe

	expected = Counter(
		(row["form_version"], row["annex_code"], row["line_code"], row["line_label"])
		for row in iter_ir1_catalog_lines()
	)
	rows = frappe.get_all(
		"DGII IR1 Catalog Line",
		fields=["form_version", "annex_code", "line_code", "line_label"],
		limit_page_length=0,
	)
	actual = Counter(
		(
			row.get("form_version"),
			row.get("annex_code"),
			row.get("line_code"),
			row.get("line_label"),
		)
		for row in rows
	)
	if actual != expected:
		missing = list((expected - actual).elements())
		unexpected = list((actual - expected).elements())
		details = [
			f"faltan {len(missing)} partidas" if missing else "",
			f"hay {len(unexpected)} partidas duplicadas o no válidas" if unexpected else "",
		]
		frappe.throw(
			"El catálogo IR-1 no quedó sincronizado: "
			+ "; ".join(detail for detail in details if detail)
			+ ". Ejecuta migrate y vuelve a verificar la instalación."
		)
	return {"versions": list(get_supported_ir1_versions()), "lines": sum(expected.values())}


def _parse_catalog_item(item):
	code, separator, label = str(item).partition("|")
	if not separator:
		raise ValueError("Una partida del catálogo IR-1 debe separar el código y la descripción con '|'.")
	return code.strip(), label.strip()