from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from io import BytesIO
import posixpath
import re
from pathlib import Path
from uuid import uuid4
import zipfile

from lxml import etree as ET

from dgii_encf.dgii_fiscal_reports.ir1_reporting import is_calculated_ir1_line


MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
OFFICE_REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PACKAGE_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
XML_NS = "http://www.w3.org/XML/1998/namespace"
NAMESPACES = {"m": MAIN_NS}
CELL_REFERENCE = re.compile(r"^[A-Z]{1,3}[1-9][0-9]*$")
FORM_TEMPLATES = {
	"IR-1-2017": "DGII FACTURACION ELECTRONICA/IR-1-2017.xlsx",
	"IR-1-2018": "DGII FACTURACION ELECTRONICA/Formulario  IR-1-2018 .xlsx",
	"IR-2-2026": "DGII FACTURACION ELECTRONICA/IR-2, Vers. 2026.xlsx",
}
IR2_AMOUNT_COLUMNS = {
	"A-1": "I",
	"A-2": "L",
	"A-3": "K",
	"B-1": "I",
	"B-2": "J",
	"B-3": "J",
	"B-4": "K",
}
IR2_ANNEX_D_INPUTS = (
	("annex_d_opening_inventory", "L56"),
	("annex_d_local_purchases", "L57"),
	("annex_d_import_purchases", "L58"),
	("annex_d_itbis_to_cost", "L59"),
	("annex_d_ending_inventory", "L60"),
)
VALUE_TYPES = {"Texto": "text", "Número": "number", "Fecha": "date"}


def get_official_return_template_path(form_version):
	relative_path = FORM_TEMPLATES.get(str(form_version or "").strip())
	if not relative_path:
		raise ValueError(f"No hay una plantilla oficial instalada para {form_version or '(sin versión)' }.")

	path = Path(__file__).resolve().parents[2] / relative_path
	if not path.is_file():
		raise ValueError(f"No se encuentra la plantilla oficial {path.name} en el código instalado de dgii_encf.")
	return path


def build_ir1_workbook_updates(workpaper):
	form_version = _get(workpaper, "form_version")
	if form_version not in {"IR-1-2017", "IR-1-2018"}:
		raise ValueError(f"La versión {form_version or '(sin versión)'} no corresponde a una plantilla IR-1 instalada.")

	package = _WorkbookPackage(get_official_return_template_path(form_version))
	updates = {}
	_ir1_annex_updates(
		package, updates, form_version, "Anexo B", "IRB", "D", ("J", "L"), _get(workpaper, "irb_line_rows") or []
	)
	_ir1_annex_updates(
		package, updates, form_version, "Anexo A", "IRA", "E", ("U",), _get(workpaper, "ira_line_rows") or []
	)
	return updates


def build_ir2_workbook_updates(workpaper):
	if _get(workpaper, "form_version") != "IR-2-2026":
		raise ValueError("El papel de trabajo no usa la versión IR-2-2026 incluida en la aplicación.")

	package = _WorkbookPackage(get_official_return_template_path("IR-2-2026"))
	updates = {}
	for row in _get(workpaper, "line_rows") or []:
		annex_code = str(_get(row, "annex_code") or "").strip().upper()
		sheet_name = f"{annex_code[0]}-{annex_code[1:]}" if len(annex_code) == 2 else ""
		amount_column = IR2_AMOUNT_COLUMNS.get(sheet_name)
		if not amount_column:
			raise ValueError(f"No hay una columna de importe configurada para el anexo {annex_code or '(vacío)'}.")

		line_code = str(_get(row, "line_code") or "").strip()
		sheet = package.get_sheet(sheet_name)
		matching_rows = _find_ir2_line_rows(package, sheet, line_code)
		if len(matching_rows) != 1:
			raise ValueError(
				f"No se encontró una única fila {annex_code} {line_code} en la hoja {sheet_name} de la plantilla oficial."
			)

		row_number = matching_rows[0].get("r")
		cell_reference = f"{amount_column}{row_number}"
		cell = package.get_cell(sheet, cell_reference)
		if cell is None:
			raise ValueError(f"La celda {sheet_name}!{cell_reference} no existe en la plantilla oficial.")
		if cell.find("m:f", NAMESPACES) is not None:
			continue
		updates[(sheet_name, cell_reference)] = _number_update(_get(row, "amount"))

	for fieldname, cell_reference in IR2_ANNEX_D_INPUTS:
		value = _get(workpaper, fieldname)
		if value in (None, ""):
			continue
		updates[("D", cell_reference)] = _number_update(value)

	return updates


def validate_official_return_manual_fields(form_version, manual_fields, automatic_updates=None):
	if not manual_fields:
		return
	template_path = get_official_return_template_path(form_version)
	package = _WorkbookPackage(template_path)
	updates = dict(automatic_updates or {})
	manual_keys = set()
	for row in manual_fields:
		key = _manual_cell_key(row)
		if key in updates:
			raise ValueError(f"La celda {key[0]}!{key[1]} está reservada para un valor del papel de trabajo.")
		if key in manual_keys:
			raise ValueError(f"La celda {key[0]}!{key[1]} está duplicada en los datos manuales.")
		manual_keys.add(key)
		updates[key] = _manual_value_update(row)
	package.validate_updates(updates)


def render_official_return_workbook(template_path, automatic_updates, manual_fields=()):
	package = _WorkbookPackage(template_path)
	updates = dict(automatic_updates or {})
	for key, update in _manual_updates(manual_fields).items():
		if key in updates:
			raise ValueError(f"La celda {key[0]}!{key[1]} está duplicada entre datos automáticos y manuales.")
		updates[key] = update

	package.validate_updates(updates)
	return package.render(updates)


def save_official_return_workbook(report, update_builder):
	report.check_permission("write")
	if report.generation_status != "Datos cargados":
		raise ValueError("Primero carga los saldos del libro mayor antes de generar el borrador oficial.")
	if not _truthy(_get(report, "manual_inputs_confirmed")):
		raise ValueError("Revisa los datos manuales y confirma los campos pendientes antes de generar el archivo.")
	try:
		unmapped_account_count = int(_get(report, "unmapped_account_count") or 0)
	except (TypeError, ValueError):
		raise ValueError("No se pudo validar el conteo de cuentas sin clasificar.") from None
	if unmapped_account_count > 0:
		raise ValueError("Mapea las cuentas con saldo sin clasificar y vuelve a cargar el papel de trabajo.")

	mapping, _ = report._get_sources()
	mapping_version = mapping.get("catalog_version") or mapping.get("form_version")
	if mapping_version != report.form_version:
		raise ValueError("La versión del mapeo cambió; vuelve a cargar los saldos antes de exportar.")
	if str(mapping.modified or "") != str(report.mapping_revision or ""):
		raise ValueError("El mapeo cambió después de cargar los saldos; actualiza el papel de trabajo antes de exportar.")

	template_path = get_official_return_template_path(report.form_version)
	content = render_official_return_workbook(
		template_path,
		update_builder(report),
		_get(report, "manual_fields") or [],
	)
	from frappe.utils import now_datetime
	from frappe.utils.file_manager import save_file

	stamp = now_datetime().strftime("%Y%m%d%H%M%S")
	filename = f"{report.name}-{stamp}-{uuid4().hex[:8]}.xlsx"
	file_doc = save_file(filename, content, report.doctype, report.name, is_private=1)
	return {
		"file_name": file_doc.file_name,
		"file_url": file_doc.file_url,
		"draft": True,
		"warning": "Borrador interno: revise todas las celdas, fórmulas, anexos y datos fiscales. No es una declaración presentada ni certificada por DGII.",
	}


def _ir1_annex_updates(package, updates, form_version, sheet_name, annex_code, code_column, amount_columns, line_rows):
	sheet = package.get_sheet(sheet_name)
	row_by_code = {}
	for row in sheet.findall("m:sheetData/m:row", NAMESPACES):
		code_cell = package.get_cell_in_row(row, code_column)
		if code_cell is None:
			continue
		code = _normalize_code(package.get_cell_value(code_cell))
		if code:
			row_by_code.setdefault(code, []).append(row)

	for line in line_rows:
		line_code = _normalize_code(_get(line, "line_code"))
		if not line_code:
			raise ValueError(f"Hay una casilla sin código en la hoja {sheet_name}.")
		if is_calculated_ir1_line(form_version, annex_code, line_code):
			continue
		matching_rows = row_by_code.get(line_code, [])
		if len(matching_rows) != 1:
			raise ValueError(f"No se encontró una única fila {sheet_name} {line_code} en la plantilla oficial.")

		amount_update = _number_update(_get(line, "amount"))
		try:
			cell_reference = _ir1_input_cell(package, sheet_name, matching_rows[0], amount_columns)
		except ValueError:
			if amount_update["value"] == 0:
				continue
			raise
		updates[(sheet_name, cell_reference)] = amount_update


def _ir1_input_cell(package, sheet_name, row, amount_columns):
	candidates = []
	for column in amount_columns:
		cell_reference = f"{column}{row.get('r')}"
		cell = package.get_cell(package.get_sheet(sheet_name), cell_reference)
		if cell is None or cell.find("m:f", NAMESPACES) is not None:
			continue
		style_id = int(cell.get("s", "0"))
		if style_id in package.unlocked_style_ids and not package.get_cell_value(cell):
			candidates.append(cell_reference)
	if len(candidates) != 1:
		raise ValueError(f"No hay una única celda de entrada desbloqueada para la fila {sheet_name} {row.get('r')}.")
	return candidates[0]


def _find_ir2_line_rows(package, sheet, line_code):
	if not line_code:
		return []
	pattern = re.compile(r"^\s*" + re.escape(line_code) + r"(?=$|\s|\.(?!\d))")
	normalized_code = _normalize_code(line_code)
	matching_rows = []
	for row in sheet.findall("m:sheetData/m:row", NAMESPACES):
		if any(
			pattern.match(_normalize_text(package.get_cell_value(cell)))
			or (
				_column_name(cell.get("r", "")) == "B"
				and _normalize_code(package.get_cell_value(cell)) == normalized_code
			)
			for cell in row.findall("m:c", NAMESPACES)
		):
			matching_rows.append(row)
	return matching_rows


def _manual_updates(manual_fields):
	updates = {}
	for row in manual_fields or []:
		key = _manual_cell_key(row)
		if key in updates:
			raise ValueError(f"La celda {key[0]}!{key[1]} está duplicada en los datos manuales.")
		updates[key] = _manual_value_update(row)
	return updates


def _manual_cell_key(row):
	sheet_name = str(_get(row, "sheet_name") or "").strip()
	cell_reference = str(_get(row, "cell_reference") or "").strip().upper()
	if not sheet_name or not CELL_REFERENCE.fullmatch(cell_reference):
		raise ValueError("Cada dato manual requiere nombre de hoja y una referencia de celda válida, por ejemplo B12.")
	return sheet_name, cell_reference


def _manual_value_update(row):
	value_type = str(_get(row, "value_type") or "").strip()
	if value_type not in VALUE_TYPES:
		raise ValueError("Selecciona Texto, Número o Fecha para cada valor manual.")
	value = _get(row, "value")
	if value in (None, ""):
		raise ValueError("Completa el valor manual o elimina la fila vacía.")
	if value_type == "Texto":
		return {"type": "text", "value": str(value)}
	if value_type == "Número":
		return _number_update(value)
	try:
		parsed_date = value if isinstance(value, date) else date.fromisoformat(str(value).strip())
	except (TypeError, ValueError):
		raise ValueError("Los valores manuales de fecha deben estar en formato AAAA-MM-DD.") from None
	if isinstance(parsed_date, datetime):
		parsed_date = parsed_date.date()
	if parsed_date < date(1900, 1, 1):
		raise ValueError("La fecha debe ser igual o posterior al 1900-01-01 para Excel.")
	return {"type": "date", "value": parsed_date}


def _number_update(value):
	try:
		amount = Decimal(str(value))
		if not amount.is_finite():
			raise InvalidOperation
	except (InvalidOperation, TypeError, ValueError):
		raise ValueError(f"El valor {value!r} no es un número finito válido.") from None
	return {"type": "number", "value": amount}


def _normalize_code(value):
	if value in (None, ""):
		return ""
	try:
		decimal_value = Decimal(str(value).strip())
		if decimal_value.is_finite():
			float_normalized = Decimal(format(float(decimal_value), ".15g"))
			if abs(decimal_value - float_normalized) <= max(abs(decimal_value), Decimal("1")) * Decimal("1e-14"):
				decimal_value = float_normalized
			return format(decimal_value.normalize(), "f")
	except (InvalidOperation, TypeError, ValueError):
		pass
	return str(value).strip()


def _normalize_text(value):
	return re.sub(r"\s+", " ", str(value or "").replace("\xa0", " ")).strip()


def _get(value, fieldname):
	if isinstance(value, dict):
		return value.get(fieldname)
	getter = getattr(value, "get", None)
	if callable(getter):
		return getter(fieldname)
	return getattr(value, fieldname, None)


def _truthy(value):
	return str(value or "").strip().casefold() in {"1", "true", "yes", "on"}


def _qname(namespace, localname):
	return f"{{{namespace}}}{localname}"


def _parse_xml(content):
	parser = ET.XMLParser(remove_comments=False, resolve_entities=False, no_network=True)
	return ET.fromstring(content, parser=parser)


class _WorkbookPackage:
	def __init__(self, source):
		self.source_path = Path(source) if isinstance(source, (str, Path)) else None
		try:
			self.content = self.source_path.read_bytes() if self.source_path else bytes(source)
			self.archive = zipfile.ZipFile(BytesIO(self.content), "r")
		except (OSError, TypeError, zipfile.BadZipFile) as error:
			raise ValueError("No se pudo leer la plantilla Excel como un libro OOXML válido.") from error

		self.entries = {item.filename: item for item in self.archive.infolist()}
		if len(self.entries) != len(self.archive.infolist()):
			raise ValueError("La plantilla Excel contiene nombres de archivo ZIP duplicados.")
		if any("vbaProjectSignature" in name or name.startswith("_xmlsignatures/") for name in self.entries):
			raise ValueError("La plantilla contiene una firma digital que se invalidaría al completar sus celdas.")
		self.workbook_root = _parse_xml(self.archive.read("xl/workbook.xml"))
		self.relationship_root = _parse_xml(self.archive.read("xl/_rels/workbook.xml.rels"))
		self.sheet_paths = self._get_sheet_paths()
		self.shared_strings = self._get_shared_strings()
		self.styles = _parse_xml(self.archive.read("xl/styles.xml"))
		self.unlocked_style_ids = self._get_unlocked_style_ids()
		self.sheet_roots = {}
		self.updated_sheet_paths = set()

	def _get_sheet_paths(self):
		relationships = {
			row.get("Id"): row.get("Target")
			for row in self.relationship_root.findall(_qname(PACKAGE_REL_NS, "Relationship"))
		}
		sheets = {}
		for sheet in self.workbook_root.findall("m:sheets/m:sheet", NAMESPACES):
			relationship_id = sheet.get(_qname(OFFICE_REL_NS, "id"))
			target = relationships.get(relationship_id)
			if not target:
				raise ValueError(f"La hoja {sheet.get('name')} no tiene una relación válida en el libro.")
			path = posixpath.normpath(target.lstrip("/"))
			if not path.startswith("xl/"):
				path = posixpath.normpath(posixpath.join("xl", path))
			if path.startswith("../") or path not in self.entries:
				raise ValueError(f"No se encontró el archivo de la hoja {sheet.get('name')} en la plantilla.")
			sheets[sheet.get("name")] = path
		return sheets

	def _get_shared_strings(self):
		if "xl/sharedStrings.xml" not in self.entries:
			return []
		root = _parse_xml(self.archive.read("xl/sharedStrings.xml"))
		return ["".join(text.text or "" for text in item.findall(".//m:t", NAMESPACES)) for item in root.findall("m:si", NAMESPACES)]

	def _get_unlocked_style_ids(self):
		cell_xfs = self.styles.find("m:cellXfs", NAMESPACES)
		if cell_xfs is None:
			return set()
		unlocked = set()
		for style_id, style in enumerate(cell_xfs.findall("m:xf", NAMESPACES)):
			protection = style.find("m:protection", NAMESPACES)
			if protection is not None and protection.get("locked") in {"0", "false"}:
				unlocked.add(style_id)
		return unlocked

	def get_sheet(self, sheet_name):
		if sheet_name not in self.sheet_paths:
			raise ValueError(f"La hoja {sheet_name} no existe en la plantilla oficial.")
		path = self.sheet_paths[sheet_name]
		if path not in self.sheet_roots:
			self.sheet_roots[path] = _parse_xml(self.archive.read(path))
		return self.sheet_roots[path]

	def get_cell(self, sheet, cell_reference):
		for cell in sheet.findall("m:sheetData/m:row/m:c", NAMESPACES):
			if cell.get("r") == cell_reference:
				return cell
		return None

	def get_cell_in_row(self, row, column):
		for cell in row.findall("m:c", NAMESPACES):
			if _column_name(cell.get("r", "")) == column:
				return cell
		return None

	def get_cell_value(self, cell):
		cell_type = cell.get("t")
		if cell_type == "inlineStr":
			return "".join(text.text or "" for text in cell.findall(".//m:t", NAMESPACES))
		value = cell.find("m:v", NAMESPACES)
		if value is None or value.text is None:
			return ""
		if cell_type == "s":
			try:
				return self.shared_strings[int(value.text)]
			except (IndexError, ValueError):
				raise ValueError("La plantilla tiene una referencia inválida a sharedStrings.") from None
		return value.text

	def validate_updates(self, updates):
		seen = set()
		for key, update in updates.items():
			if not isinstance(key, tuple) or len(key) != 2:
				raise ValueError("Cada celda debe identificarse con hoja y referencia, por ejemplo ('IR-1', 'A10').")
			sheet_name, cell_reference = key
			cell_reference = str(cell_reference or "").strip().upper()
			if not CELL_REFERENCE.fullmatch(cell_reference):
				raise ValueError(f"La referencia de celda {cell_reference or '(vacía)'} no es válida.")
			normalized_key = (str(sheet_name).strip(), cell_reference)
			if normalized_key in seen:
				raise ValueError(f"La celda {normalized_key[0]}!{cell_reference} está duplicada.")
			seen.add(normalized_key)
			self._validate_cell(normalized_key[0], cell_reference, update)

	def _validate_cell(self, sheet_name, cell_reference, update):
		sheet = self.get_sheet(sheet_name)
		cell = self.get_cell(sheet, cell_reference)
		if cell is None:
			raise ValueError(f"La celda {sheet_name}!{cell_reference} no está disponible en la plantilla.")
		if cell.find("m:f", NAMESPACES) is not None:
			raise ValueError(f"La celda {sheet_name}!{cell_reference} contiene una fórmula oficial y no se puede sustituir.")
		style_id = int(cell.get("s", "0"))
		if style_id not in self.unlocked_style_ids:
			raise ValueError(f"La celda {sheet_name}!{cell_reference} no está desbloqueada para captura manual.")
		if self.get_cell_value(cell):
			raise ValueError(f"La celda {sheet_name}!{cell_reference} ya contiene un valor en la plantilla.")
		if not isinstance(update, dict) or update.get("type") not in {"text", "number", "date"}:
			raise ValueError(f"El valor para {sheet_name}!{cell_reference} tiene un tipo no permitido.")
		if update.get("type") == "text":
			if not isinstance(update.get("value"), str):
				raise ValueError(f"El valor de texto para {sheet_name}!{cell_reference} no es válido.")
		elif update.get("type") == "number":
			_number_update(update.get("value"))
		elif update.get("type") == "date" and not isinstance(update.get("value"), date):
			raise ValueError(f"La fecha para {sheet_name}!{cell_reference} no es válida.")

	def render(self, updates):
		self.validate_updates(updates)
		for (sheet_name, cell_reference), update in updates.items():
			sheet = self.get_sheet(sheet_name)
			cell = self.get_cell(sheet, cell_reference.upper())
			self._set_cell_value(cell, update)
			self.updated_sheet_paths.add(self.sheet_paths[sheet_name])

		self._request_formula_recalculation()
		output = BytesIO()
		with zipfile.ZipFile(output, "w") as generated:
			for filename, original_info in self.entries.items():
				if filename in self.sheet_roots:
					content = _serialize_xml(self.sheet_roots[filename])
				elif filename == "xl/workbook.xml":
					content = _serialize_xml(self.workbook_root)
				else:
					content = self.archive.read(filename)
				generated.writestr(original_info, content)
		return output.getvalue()

	def _set_cell_value(self, cell, update):
		for child in list(cell):
			if child.tag in {_qname(MAIN_NS, "v"), _qname(MAIN_NS, "is")}:
				cell.remove(child)
		cell.attrib.pop("t", None)
		if update["type"] == "text":
			cell.set("t", "inlineStr")
			inline_string = ET.SubElement(cell, _qname(MAIN_NS, "is"))
			text = ET.SubElement(inline_string, _qname(MAIN_NS, "t"))
			text.set(_qname(XML_NS, "space"), "preserve")
			text.text = update["value"]
			return

		value = update["value"]
		if update["type"] == "date":
			value = (value - date(1899, 12, 30)).days
		cell.set("t", "n")
		ET.SubElement(cell, _qname(MAIN_NS, "v")).text = format(Decimal(str(value)), "f")

	def _request_formula_recalculation(self):
		calc = self.workbook_root.find("m:calcPr", NAMESPACES)
		if calc is None:
			calc = ET.SubElement(self.workbook_root, _qname(MAIN_NS, "calcPr"))
		calc.set("calcMode", "auto")
		calc.set("fullCalcOnLoad", "1")
		calc.set("forceFullCalc", "1")


def _column_name(cell_reference):
	match = re.match(r"^[A-Z]+", str(cell_reference or "").upper())
	return match.group(0) if match else ""


def _serialize_xml(root):
	return ET.tostring(root, encoding="utf-8", xml_declaration=True, standalone=True)