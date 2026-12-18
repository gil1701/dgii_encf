import json
from functools import lru_cache
from pathlib import Path


CATALOG_PATH = Path(__file__).with_name("data") / "ir2_2026_catalog.json"


@lru_cache(maxsize=1)
def get_ir2_catalog():
	with CATALOG_PATH.open(encoding="utf-8") as catalog_file:
		return json.load(catalog_file)


def get_supported_ir2_versions():
	return (get_ir2_catalog()["version"],)


def get_ir2_line(form_version, annex_code, line_code):
	catalog = get_ir2_catalog()
	if form_version != catalog["version"]:
		return None
	annex = catalog["annexes"].get(str(annex_code or "").upper())
	if not annex:
		return None
	return next((item for item in annex["items"] if item["code"] == str(line_code or "").strip()), None)


def get_ir2_catalog_line_name(form_version, annex_code, line_code):
	if not get_ir2_line(form_version, annex_code, line_code):
		return None
	return f"{form_version.replace('IR-2-', '')}-{str(annex_code).upper()}-{str(line_code).replace('.', '-')}"


def iter_ir2_catalog_lines():
	catalog = get_ir2_catalog()
	for annex_code, annex in catalog["annexes"].items():
		for item in annex["items"]:
			yield {
				"form_version": catalog["version"],
				"annex_code": annex_code,
				"line_code": item["code"],
				"line_label": item["label"],
			}


def validate_ir2_catalog_line(form_version, annex_code, line_code, line_label=None):
	item = get_ir2_line(form_version, annex_code, line_code)
	if not item:
		if form_version not in get_supported_ir2_versions():
			raise ValueError(f"No hay un catálogo oficial instalado para la versión {form_version or '(sin versión)'}.")
		raise ValueError(f"La casilla {annex_code} {line_code} no existe en el catálogo oficial {form_version}.")
	if line_label and str(line_label).strip() != item["label"]:
		raise ValueError(
			f"La descripción de {annex_code} {line_code} no coincide con la publicada por la DGII: {item['label']}."
		)
	return item


def sync_ir2_catalog_lines():
	import frappe

	catalog = get_ir2_catalog()
	for row in iter_ir2_catalog_lines():
		name = get_ir2_catalog_line_name(row["form_version"], row["annex_code"], row["line_code"])
		if not frappe.db.exists("DGII IR2 Catalog Line", name):
			frappe.get_doc({"doctype": "DGII IR2 Catalog Line", "name": name, **row}).insert(
				ignore_permissions=True
			)
			continue

		existing = frappe.db.get_value(
			"DGII IR2 Catalog Line", name, ["form_version", "annex_code", "line_code", "line_label"], as_dict=True
		)
		if any(existing.get(fieldname) != row[fieldname] for fieldname in row):
			frappe.db.set_value("DGII IR2 Catalog Line", name, row, update_modified=False)

	if frappe.db.exists("DocType", "DGII IR2 Account Mapping"):
		for mapping in frappe.get_all(
			"DGII IR2 Account Mapping",
			fields=["name", "form_version", "activity_profile", "catalog_version", "catalog_activity_profile"],
			limit_page_length=0,
		):
			if (
				mapping.form_version == catalog["version"]
				and not mapping.catalog_version
				and mapping.activity_profile in catalog["activity_profiles"]
			):
				frappe.db.set_value(
					"DGII IR2 Account Mapping",
					mapping.name,
					{
						"catalog_version": catalog["version"],
						"catalog_activity_profile": mapping.activity_profile,
					},
					update_modified=False,
				)