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

require_site_apps() {
	local installed_apps
	installed_apps="$("$BENCH_COMMAND" --site "$SITE" list-apps)"
	for app in dgii_encf pos_next; do
		if ! awk -v app="$app" '$1 == app { found = 1 } END { exit !found }' <<< "$installed_apps"; then
			printf 'La app %s no está instalada en %s.\n' "$app" "$SITE" >&2
			exit 1
		fi
	done
}

case "$ACTION" in
	install)
		"$BENCH_COMMAND" --site "$SITE" install-app dgii_encf
		"$BENCH_COMMAND" --site "$SITE" install-app pos_next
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

"$BENCH_PYTHON" - <<'PY'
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
	"generate_credit_note_xml",
)

missing = [
	*(f"pos_next.api.dgii.{name}" for name in required_dgii_api if not callable(getattr(dgii, name, None))),
	*(f"pos_next.api.credit_notes.{name}" for name in required_credit_note_api if not callable(getattr(credit_notes, name, None))),
]
if missing:
	raise SystemExit("Faltan APIs requeridas para la integración POSNext: " + ", ".join(missing))
PY

"$BENCH_PYTHON" -m unittest discover -s apps/dgii_encf/tests
"$BENCH_PYTHON" -m unittest \
	pos_next.test_pos_ecf_toggle \
	pos_next.test_dgii_ecf \
	pos_next.test_ecf_credit_notes \
	pos_next.test_dgii_registry \
	pos_next.test_dgii_registry_sync \
	pos_next.test_ecf44_tax_exemption \
	pos_next.test_receipt_ecf

(
	cd apps/pos_next/POS
	npm run test:run -- \
		src/utils/__tests__/dgiiEcf.spec.js \
		src/utils/__tests__/dgiiEcfReceipt.spec.js
)

printf 'Integración dgii_encf + POSNext verificada para %s.\n' "$SITE"
printf 'Reinicia los servicios web y workers según la infraestructura del bench.\n'