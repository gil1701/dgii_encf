"""Extract selectable IR-2 line items from an official DGII Excel package.

This maintenance script needs the optional ``xlrd`` package. It reads cell
protection metadata only; it does not execute workbook macros.
"""

import argparse
import json
import re
import zipfile
from pathlib import Path


IR2_2026_SOURCE_URL = (
    "https://www.dgii.gov.do/herramientas/formularios/formularioDeclaraciones/ISR/"
    "Personas%20Jur%C3%ADdicas/IR-2-2026.zip"
)
ANNEX_SHEETS = {
    "A-1": ("A1", "Balance general — Manufactura, Comercio, Agropecuaria, Hoteles y Afines"),
    "A-2": ("A2", "Balance general — Bancos y Financieras"),
    "A-3": ("A3", "Balance general — Compañías de Seguros"),
    "B-1": ("B1", "Estado de resultados — Manufactura, Comercio y Agropecuaria"),
    "B-2": ("B2", "Estado de resultados — Bancos y Financieras"),
    "B-3": ("B3", "Estado de resultados — Compañías de Seguros"),
    "B-4": ("B4", "Estado de resultados — Hoteles y Afines"),
}
ACTIVITY_PROFILES = [
    "Manufactura, Comercio, Agropecuaria",
    "Hoteles y Afines",
    "Bancos y Financieras",
    "Compañías de Seguros",
    "Instituciones Electricas",
]
NUMBERED_LABEL = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*[.)]?\s+(.+)$")


def _is_unlocked(book, sheet, row, column):
    protection = getattr(book.xf_list[sheet.cell_xf_index(row, column)], "protection", None)
    return getattr(protection, "cell_locked", 1) == 0


def _number_code(value):
    number = float(value)
    if number.is_integer():
        return str(int(number))
    return str(number).rstrip("0").rstrip(".")


def extract_catalog(source_path):
    import xlrd

    with zipfile.ZipFile(source_path) as archive:
        workbook_name = next(name for name in archive.namelist() if name.lower().endswith(".xls"))
        book = xlrd.open_workbook(file_contents=archive.read(workbook_name), formatting_info=True)

    catalog = {
        "version": "IR-2-2026",
        "published_date": "2026-09-01",
        "source_url": IR2_2026_SOURCE_URL,
        "activity_profiles": ACTIVITY_PROFILES,
        "annexes": {},
    }

    for sheet_name, (annex_code, annex_label) in ANNEX_SHEETS.items():
        sheet = book.sheet_by_name(sheet_name)
        items = []
        for row in range(sheet.nrows):
            code_and_label = None
            excluded_columns = set()

            if sheet_name == "B-2":
                code = sheet.cell_value(row, 1)
                label = sheet.cell_value(row, 2)
                if isinstance(code, (int, float)) and isinstance(label, str) and label.strip():
                    code_and_label = (_number_code(code), label)
                    excluded_columns = {1, 2}
            else:
                for column in range(sheet.ncols):
                    value = sheet.cell_value(row, column)
                    if not isinstance(value, str):
                        continue
                    match = NUMBERED_LABEL.match(value)
                    if match:
                        code_and_label = (match.group(1), match.group(2))
                        excluded_columns = {column}
                        break

            if not code_and_label:
                continue

            if not any(
                _is_unlocked(book, sheet, row, column)
                for column in range(sheet.ncols)
                if column not in excluded_columns
            ):
                continue

            code, label = code_and_label
            item = {"code": code, "label": " ".join(label.split())}
            if any(existing["code"] == code for existing in items):
                raise ValueError(f"El anexo {annex_code} repite la casilla {code}.")
            items.append(item)

        if not items:
            raise ValueError(f"No se pudieron leer casillas editables para el anexo {annex_code}.")
        catalog["annexes"][annex_code] = {"label": annex_label, "items": items}

    return catalog


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source_zip", type=Path, help="Paquete IR-2-2026 oficial descargado desde DGII")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).resolve().parents[1]
        / "dgii_encf"
        / "dgii_fiscal_reports"
        / "data"
        / "ir2_2026_catalog.json",
    )
    args = parser.parse_args()
    catalog = extract_catalog(args.source_zip)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Escrito {args.output}: {sum(len(annex['items']) for annex in catalog['annexes'].values())} casillas")


if __name__ == "__main__":
    main()