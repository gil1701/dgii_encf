---
name: erpnext-posnext-accounting
description: Use for dgii_encf integrations with ERPNext Sales Invoice/Purchase Invoice/Payment Entry, credit and debit notes, POSNext, received-e-CF purchase matching, electronic-invoicing pause, or minor-expense accounting.
---

# ERPNext and POSNext integration

The DGII app should extend standard ERPNext documents at explicit Frappe hooks and preserve normal accounting behavior when e-invoicing is paused. POSNext is a separate optional app; the POS-specific UI/API cannot be delivered by changing `dgii_encf` alone.

## Locate the integration

- Review `dgii_encf/hooks.py` and `README.md` before editing event order or app installation behavior.
- Sales lifecycle and notes: `ecf_sequence/generation.py`, `ecf_document/sales_invoice.py`, `ecf_document/debit_note.py`, `ecf_document/debit_note_utils.py`, `public/js/sales_invoice.js`, and `tests/test_sales_invoice_note.py` / `test_sales_debit_note.py`.
- Purchase/received e-CF: `ecf_document/purchase_invoice.py`, `purchase_invoice_totals.py`, `ecf_received_document/ecf_received_document.py`, `public/js/purchase_invoice.js`, and `tests/test_encf_validation.py` / `test_purchase_invoice_totals.py`.
- Company pause: `ecf_settings/feature_control.py` and `tests/test_ecf_feature_control.py`.
- Minor expense accounting: `ecf_minor_expense/accounting.py`, `ecf_minor_expense/ecf_minor_expense.py`, and `tests/test_minor_expense_accounting.py`.
- POSNext checkout/API implementation lives in the separate `../pos_next` checkout (when present), especially its hooks, API, POS Vue components, and `docs/DEPLOYMENT.md`.

## Integration rules

- If e-invoicing is disabled for a company, ordinary ERPNext sales invoices must follow standard ERPNext behavior: no e-CF creation, sequence reservation, signing, or transmission. Do not delete or mutate existing e-CF records, invoices, or sequence counters. Preserve this guard at server-side hooks, not only in the UI.
- The normal `Sales Invoice` submit path is the shared integration point for POSNext and other callers submitting that DocType. Use post-commit queueing for network operations; do not block accounting submission on an unsafe network side effect. Keep DGII responses/status recorded on the linked `ECF Document` and expose printing from the source invoice only when acceptance is recorded.
- e-CF 33/34 require their own original e-CF reference, modification code, and reason. Transfer validated fields from the invoice/note into XML generation; don't rely on `Remarks` as a substitute.
- For received supplier e-CF, verify supplier/company/RNC and existing association. Editing the invoice already linked to the received document and making a proper amended invoice are allowed only under the current link rules; unrelated invoices must not reuse it. On cancellation, release only the stale association that belongs to the canceled invoice; preserve audit history and do not clear a different invoice's link.
- Compare received invoice total and ITBIS with the correct source fields/tax rows, not unrelated charges. Do not count ISC or withholdings as ITBIS. Keep the validation at the appropriate submit boundary and cover invoice amendments.
- e-CF 43 minor expenses use a separate expense DocType, not a Sales Invoice. If changing accounting, maintain balanced journal entries, company/account/cost-center validation, duplicate prevention, and linked cancellation; cancellation of the local entry does not cancel the e-CF at DGII.
- For POSNext work, inspect the actual POSNext checkout and import path first. Compare the loaded runtime/module file with the edited checkout before concluding an `ImportError` is a missing function. Preserve optional-app compatibility and test the combined hooks/APIs.
- Keep all site-specific credentials, sequences, trust fingerprints, provider URLs, and account mappings out of fixtures and source code.

## Testing

- Add regression tests for paused vs enabled company state, active e-CF submit, sequence not consumed while paused, edit/amend/cancel association cases, note fields, and accounting linkage as relevant.
- For a POSNext change, test the API import in a clean process and run POSNext's focused Python and JavaScript tests in addition to dgii_encf tests. Never modify ERPNext core merely to work around an app-hook import issue.
- Do not create, submit, or post a real invoice/payment/journal entry on a shared site as a test.