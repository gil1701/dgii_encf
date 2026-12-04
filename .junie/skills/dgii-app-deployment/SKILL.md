---
name: dgii-app-deployment
description: Use when installing/updating dgii_encf, coordinating it with customized POSNext, synchronizing fixtures, running Frappe migrations/builds/tests, or verifying a Docker/bench deployment for this project.
---

# Safe deployment and verification of dgii_encf

This skill is for requested setup/release work. Do not infer permission to alter a live site from a code-change request. Confirm the exact bench, site, Compose project, and containers first; this environment has used separate `frappe-latest` and `frappe` stacks that must not be conflated.

## Source of truth and install surface

- Read the install/deployment sections of `README.md`, `dgii_encf/hooks.py`, `setup.py`, and `scripts/deploy_pos_next_integration.sh`.
- DocTypes and fixtures are versioned in this app; `install-app`/`migrate` synchronize them per site. Per-company settings, credentials/certificates, approved ranges, trust fingerprints, private provider endpoints, and real account mappings are site data and must never be copied from a test site or committed as fixtures.
- `dgii_encf` requires ERPNext. Customized POSNext is an optional separate app/repository; the complete POS checkout behavior requires compatible versions of both apps. Keep source changes in the correct repository and preserve pre-existing local changes.
- For combined POSNext releases, inspect the script's assumptions and actual bench root before use. `verify` performs checks without migration/build; `install` and `update` are mutating workflows and `update` creates a backup first. Do not assume its current requirements or commands match an arbitrary deployment.

## Safe release sequence

1. Confirm exact target site and containers from evidence; verify the target site exists in that bench and both expected apps are installed when required.
2. Check current Node/Yarn and bench/app versions. Use the version required by the installed Frappe release; do not replace runtime packages or alter a Docker image unless the task explicitly asks for persistent environment changes.
3. Before any requested migration, make a site-specific backup including files (`bench --site <site> backup --with-files`) and confirm the backup command succeeded.
4. Run focused unit tests before deployment. For `dgii_encf`, the suite is under `tests/`; for coordinated POSNext work use the script or POSNext's documented focused Python/Vue tests. Never skip or weaken failing tests.
5. Run migration for the confirmed site; build `dgii_encf` when assets, translations, or client scripts changed. Build `pos_next` separately only when that app changed or combined deployment explicitly requires it.
6. Restart only the explicitly authorized services. Never touch the separate `frappe` stack when the request specifies `frappe-latest`; do not recreate databases, Redis, volumes, or unrelated containers.
7. Verify app versions, migration fields/fixtures, worker health, internal ping and login HTTP status after restart. A first 502 during process startup is not final evidence; retry boundedly and check workers/scheduler before reporting success.
8. Report exact commands, target site/services, backup location, test results, migration/build exit status, and any remaining failures. Do not claim a live test invoice was created or DGII accepted a document unless that actually happened and was explicitly authorized.

## Safety boundaries

- Never print secrets, site configuration passwords, private keys, signed XML, personal identifiers, or customer data in logs/reports. If a prior command exposed credentials, do not repeat them and advise appropriate rotation without changing encryption keys blindly.
- Do not generate, sign, transmit, query, retry, or cancel real e-CF documents as a deployment smoke test. Use isolated unit fixtures or an explicitly authorized test environment and never consume production sequences.
- A `restart` does not apply changed Compose environment variables; a recreate may be required, but only for the specified service and with the user's explicit deployment request. Do not modify the container named `frappe` when only `frappe-latest` was authorized.
- If the repository checkout is bind-mounted, confirm the container's actual imported module path/version before concluding that code is stale. A worker restart may reload Python code; it does not repair mismatched bind mounts, failed DB credentials, missing site directories, or incorrect app names.