---
name: dgii-ecf-lifecycle
description: Use for changes to Dominican Republic electronic tax invoice (e-CF) issuance, XML generation/signing, authorized sequences, DGII submission/status polling, received e-CF, commercial approval, or printed representation/QR in dgii_encf.
---

# DGII e-CF lifecycle in dgii_encf

Use this skill when a task changes the e-CF lifecycle or asks to diagnose it. Treat the signed XML and the recorded DGII response as the source of truth; an ERPNext invoice is the source transaction, not proof of DGII acceptance.

## First inspect

- Read `README.md` sections on automatic issuance, received documents, feature pause, printing, and security.
- Trace the relevant hooks in `dgii_encf/hooks.py` before changing behavior.
- Issuance: `dgii_encf/dgii_encf/doctype/ecf_sequence/generation.py`, `ecf_document/validation.py`, `ecf_document/xml_generation.py`, `ecf_document/signing.py`, `ecf_document/schema_validation.py`, `ecf_document/dgii_client.py`, `ecf_document/ecf_document.py`, and `ecf_document/submission_policy.py`.
- Reception and commercial approval: `inbound_api.py`, `inbound_services.py`, `ecf_received_document/ecf_received_document.py`, `approval.py`, `approval_endpoint.py`, and `approval_retry.py`.
- Printed representation: `ecf_document/printing.py`, `fixtures/print_format.json`, and the `ECF Document` / `ECF Received Document` client scripts.

## Invariants to preserve

- After a successful submission from a standard ERPNext Desk form, the global `dgii_encf` form handler opens the native print page with `frm.print_doc()`. It does not invoke the browser's physical print dialog or force a format; background/API submissions have no browser to navigate. Keep e-CF RI acceptance checks intact when users choose an RI format.
- Keep sequence allocation transactional and concurrency-safe. Never invent, reset, reuse, or consume a real DGII sequence during tests or diagnosis.
- Follow the configured environment (`TesteCF`, `CerteCF`, or `eCF`) end to end. Do not infer production acceptance from a test-environment response or from a locally simulated response.
- Validate the XML against the matching local DGII XSD and verify the digital signature before submission. Preserve private storage for signed XML, certificates, and credentials.
- For e-CF `ValorPagar`, follow the official total/advance/prior-balance formula, including the global discount adjustment if the Norma 10-07 indicator is used; do not subtract withheld ITBIS or ISR, which are reported separately. Since the current generator emits none of those adjustments, its `ValorPagar` is `MontoTotal` when present.
- Treat a confirmed pre-transmission network failure differently from a DGII rejection, a successful response, an active request, or an uncertain timeout. Only the explicitly eligible failure path can be retried; uncertain outcomes require checking with DGII before any resend.
- A full e-CF submission with `TrackId` is polled and its response/state is recorded on `ECF Document`. The DOP e-CF 32 below RD$250,000 uses synchronous RFCE behavior and does not follow the regular TrackId path; respect the exact `<` threshold and its security-code query flow.
- Keep the company-level electronic-invoicing pause effective for new issuance while retaining existing documents, sequences, historical status, and eligible printing. Do not delete issued documents to simulate deactivation.
- A received e-CF is not accepted merely because its XML was delivered locally. Preserve signature/RNC trust checks, DGII status/environment checks, and the distinction between receipt and commercial approval (ACECF/ARECF).
- An uncertain commercial-approval delivery must not silently generate a new approval or duplicate an already accepted decision. A retry reuses the same signed ACECF and follows the current confirmation policy.
- Print only the DGII representation format for the appropriate document after the required DGII acceptance state. Use the signed XML for line details and official QR data; do not silently substitute purchase-invoice values when they disagree.
- The native ERPNext print menu on `Sales Invoice` and `Purchase Invoice` offers the app's `DGII e-CF RI - Sales Invoice` / `DGII e-CF RI - Purchase Invoice` formats. They are selectable, not global defaults; the invoice-source renderer requires a submitted invoice and an exact e-NCF/source link, then delegates to the existing signed-XML RI checks. A purchase can resolve its own issued e-CF or its linked accepted supplier e-CF.
- The native print menu also offers type-specific formats for sales/purchase credit notes (e-CF 34) and debit notes (e-CF 33). They require a submitted matching ERPNext note and exact linked e-CF type; purchase notes may resolve the company's own type 34 or a supplier e-CF 33/34 received and linked to that purchase. They reuse the signed-XML RI validators and do not generate or alter fiscal documents.
- **Technical contingency & Serie B sequences:** `ECF Technical Contingency` in `Borrador` offers **Consultar ventanas DGII** (reusing `get_dgii_maintenance_windows()`) to prefill `incident_started_at` and `reason` without activating the contingency or declaring in OFV. During `En contingencia`, `Sales Invoice` submission reserves the next `Bxx` from `ECF Physical Sequence` (`FOR UPDATE`), skips e-CF generation/DGII submission, and appends a row to `receipts` with `source_sales_invoice`. In `Pendiente de regularización`, `replace_contingency_receipts_bulk()` processes eligible notified rows within the 30-day deadline using per-row savepoints, idempotently skipping linked rows, issuing code `4` replacements with `buyer_delivery_status = "No requerida: reemplazo de contingencia"`, and returning a `replaced`/`skipped`/`failed` summary.

## Workflow

1. Identify whether the change is issuance, receipt, approval, status polling, or printing; find the hook, controller, and existing tests for that path.
2. Reproduce the behavior with a unit test or fixture. Do not create/submit a real invoice, send anything to DGII, reserve a sequence, or use live credentials as a test.
3. Make the smallest change while preserving the state machine, private-data handling, permission checks, environment separation, and transaction boundaries.
4. Add success and negative tests: malformed XML/signature, wrong RNC or environment, missing TrackId/security code, DGII rejection, network failure versus uncertain result, and duplicate/retry behavior as applicable.
5. Run the focused tests first, then the relevant full app tests. If XSD tooling/dependencies are unavailable, report the limitation; do not claim schema validation passed.
6. Only perform a live migration/build/restart when explicitly requested and after confirming the exact bench, site, and services. Never create or resend a fiscal document as an operational smoke test.

## Tests and references

- Core: `tests/test_ecf_generation.py`, `tests/test_ecf_xml_validation.py`, `tests/test_ecf_workflow.py`, `tests/test_ecf_submission_policy.py`, `tests/test_dgii_endpoints.py`, `tests/test_dgii_client_tokens.py`.
- Received/approval: `tests/test_inbound_services.py`, `tests/test_inbound_provider_mock.py`, `tests/test_supplier_approval_endpoint.py`, `tests/test_commercial_approval_retry.py`.
- Printing: `tests/test_ecf_printing.py` and `tests/test_frappe_module_layout.py`.
- Official requirements must be checked against the applicable DGII technical/XSD documents in `DGII/` and the relevant official service description; never rely only on a prior chat summary.