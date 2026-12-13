#!/usr/bin/env bash
set -euo pipefail

usage() {
	printf 'Uso: bash apps/dgii_encf/scripts/deploy_pos_next_integration.sh <sitio> <install|update|verify>\n' >&2
	exit 2
}

[[ $# -eq 2 ]] || usage
SITE="$1"
ACTION="$2"
BENCH_COMMAND="${BENCH_COMMAND:-bench}"
BENCH_PYTHON="${BENCH_PYTHON:-env/bin/python}"
NODE_COMMAND="${NODE_COMMAND:-node}"
NPM_COMMAND="${NPM_COMMAND:-npm}"
YARN_COMMAND="${YARN_COMMAND:-yarn}"
POS_APP_PATH="apps/pos_next/POS"

if [[ "$NODE_COMMAND" == */* ]]; then
	export PATH="$(dirname "$NODE_COMMAND"):$PATH"
fi

case "$ACTION" in
	install|update|verify) ;;
	*) usage ;;
esac

if [[ ! -d "sites/$SITE" ]]; then
	printf 'No se encontró el sitio sites/%s. Ejecuta este script desde la raíz del bench.\n' "$SITE" >&2
	exit 1
fi

if [[ ! -f apps/dgii_encf/dgii_encf/hooks.py || ! -f apps/pos_next/pos_next/hooks.py ]]; then
	printf 'Se requieren los checkouts de dgii_encf y pos_next bajo apps/ del mismo bench.\n' >&2
	exit 1
fi

if ! command -v "$BENCH_COMMAND" >/dev/null 2>&1 || [[ ! -x "$BENCH_PYTHON" ]]; then
	printf 'No se encontró bench o su Python de entorno; configura BENCH_COMMAND/BENCH_PYTHON si usan otra ruta.\n' >&2
	exit 1
fi

if ! command -v "$NODE_COMMAND" >/dev/null 2>&1 || ! command -v "$NPM_COMMAND" >/dev/null 2>&1 || ! command -v "$YARN_COMMAND" >/dev/null 2>&1; then
	printf 'Se requieren Node.js, npm y Yarn para compilar y verificar las apps antes de modificar el sitio.\n' >&2
	exit 1
fi

node_version="$("$NODE_COMMAND" -p 'process.versions.node')"
node_major="${node_version%%.*}"
if [[ ! "$node_major" =~ ^[0-9]+$ ]] || (( node_major < 24 )); then
	printf 'Frappe 16 requiere Node.js 24 o superior para compilar; versión encontrada: %s.\n' "$node_version" >&2
	exit 1
fi

if [[ ! -x "$POS_APP_PATH/node_modules/.bin/vitest" ]]; then
	printf 'No están instaladas las dependencias de prueba de POSNext; instala apps/pos_next/POS antes de modificar el sitio.\n' >&2
	exit 1
fi

"$BENCH_PYTHON" - <<'PY'
import importlib
from pathlib import Path

bench_root = Path.cwd().resolve()
for app in ("dgii_encf", "pos_next"):
    module = importlib.import_module(app)
    module_path = Path(module.__file__).resolve()
    if not module_path.is_relative_to(bench_root / "apps" / app):
        raise SystemExit(f"{app} se importa desde {module_path}, no desde el checkout apps/{app}.")

from pos_next.api import credit_notes, dgii

required_dgii_api = (
	"is_pos_ecf_enabled",
	"get_pos_ecf_config",
	"apply_pos_ecf_fields",
	"get_pos_invoice_ecf_qr",
)
required_credit_note_api = (
	"prepare_sales_invoice_credit_note",
	"validate_sales_invoice_credit_note",
)
missing = [
    *(f"pos_next.api.dgii.{name}" for name in required_dgii_api if not callable(getattr(dgii, name, None))),
    *(f"pos_next.api.credit_notes.{name}" for name in required_credit_note_api if not callable(getattr(credit_notes, name, None))),
]
if missing:
    raise SystemExit("Faltan APIs requeridas para la integración POSNext: " + ", ".join(missing))
PY

installed_apps="$("$BENCH_COMMAND" --site "$SITE" list-apps)"
if ! awk '$1 == "erpnext" { found = 1 } END { exit !found }' <<< "$installed_apps"; then
	printf 'ERPNext debe estar instalado en %s antes de integrar dgii_encf y POSNext.\n' "$SITE" >&2
	exit 1
fi

has_site_app() {
	local app="$1"
	awk -v app="$app" '$1 == app { found = 1 } END { exit !found }' <<< "$installed_apps"
}

require_site_apps() {
	for app in dgii_encf pos_next; do
		if ! has_site_app "$app"; then
			printf 'La app %s no está instalada en %s.\n' "$app" "$SITE" >&2
			exit 1
		fi
	done
}

case "$ACTION" in
	install)
		"$BENCH_COMMAND" --site "$SITE" backup --with-files
		if ! has_site_app dgii_encf; then
			"$BENCH_COMMAND" --site "$SITE" install-app dgii_encf
		fi
		if ! has_site_app pos_next; then
			"$BENCH_COMMAND" --site "$SITE" install-app pos_next
		fi
		;;
	update)
		require_site_apps
		"$BENCH_COMMAND" --site "$SITE" backup --with-files
		;;
	verify)
		require_site_apps
		;;
esac

if [[ "$ACTION" != verify ]]; then
    "$BENCH_COMMAND" --site "$SITE" migrate
    "$BENCH_COMMAND" build --app dgii_encf
    "$BENCH_COMMAND" build --app pos_next
fi

"$BENCH_COMMAND" --site "$SITE" execute dgii_encf.installation.verify_app_installation

"$BENCH_PYTHON" - "$SITE" <<'PY'
import sys
import unittest

import frappe

frappe.init(site=sys.argv[1], sites_path="sites")
frappe.connect()
try:
    loader = unittest.TestLoader()
    suite = loader.discover("apps/dgii_encf/tests")
    for module in (
        "pos_next.test_pos_ecf_toggle",
        "pos_next.test_dgii_ecf",
        "pos_next.test_ecf_credit_notes",
        "pos_next.test_dgii_registry",
        "pos_next.test_dgii_registry_sync",
        "pos_next.test_ecf44_tax_exemption",
        "pos_next.test_receipt_ecf",
    ):
        suite.addTests(loader.loadTestsFromName(module))
    result = unittest.TextTestRunner(verbosity=2).run(suite)
finally:
    frappe.destroy()
sys.exit(0 if result.wasSuccessful() else 1)
PY

(
	cd apps/pos_next/POS
	"$NPM_COMMAND" run test:run -- \
		src/utils/__tests__/dgiiEcf.spec.js \
		src/utils/__tests__/dgiiEcfReceipt.spec.js
)

printf 'Integración dgii_encf + POSNext verificada para %s.\n' "$SITE"
printf 'Reinicia los servicios web y workers según la infraestructura del bench.\n'