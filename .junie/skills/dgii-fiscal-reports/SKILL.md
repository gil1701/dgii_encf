---
name: dgii-fiscal-reports
description: Use for DGII 606/607 report generation, TXT layout/validation, source-invoice selection, B02/e-CF 32 consumer summaries, payment allocation categories, or fiscal report fields in dgii_encf.
---

# DGII 606/607 fiscal reporting

Use the local implementation as the starting point, but verify reporting rules against the current official DGII instructions and formats before changing fiscal classifications. A generated TXT is not the same as a complete OFV filing and is never automatically submitted to DGII.

## Code map

- Report DocType, source loading, validation, and TXT persistence: `dgii_encf/dgii_fiscal_reports/doctype/dgii_fiscal_report/dgii_fiscal_report.py`.
- Categories, formatting, thresholds, and source classification: `dgii_encf/dgii_fiscal_reports/reporting.py`.
- Posted payment allocations and DGII method validation: `dgii_encf/dgii_fiscal_reports/payment_entries.py`.
- Client controls: `dgii_encf/public/js/dgii_fiscal_report.js`; DocType schemas are in the fiscal report folders; installed Sales/Purchase/Payment Entry fields are listed in `dgii_encf/hooks.py` fixtures.
- Main tests: `tests/test_fiscal_reports.py`, `tests/test_payment_entry_reporting.py`, and `tests/test_frappe_module_layout.py`.

## Reporting invariants

- Load only qualifying submitted/posted source documents for the requested company, period, and selected e-CF environment. Keep counterpart identifiers in rows when the official file format requires them; company identification belongs in the report header.
- 606 is purchase detail, not a B02-style consumption summary. Preserve provider NCF/e-NCF and bill date logic, required expense classification and goods/services split, ITBIS/retention fields, payment method codes, and official row/record limits.
- 607 official filing and internal audit mode are different. Do not silently include e-CF in an officially presentable 607 when the current policy excludes them. The internal audit selector must remain clearly marked and must not imply that its TXT is suitable for OFV submission.
- A B02 is part of the 607 consumer summary. Keep its summary gross/ITBIS treatment as explicitly defined by the current UI/requirements (the implementation stores amount excluding ITBIS plus separate ITBIS), while also including a B02 in detail only when the official threshold/rules require it.
- For e-CF 32 consumer summary, preserve the strict under-RD$250,000 RFCE threshold and the selected environment/acceptance rules. This 607 audit summary is not the RFCE itself and is not an official substitute for an OFV report.
- Use actual posted `Payment Entry` allocations linked to the invoice. Do not infer form of payment from account name or `Paid` status. Include credit balance where appropriate, classify the DGII payment methods, reconcile the categories to the invoice total, and expose unclassified/unreconciled amounts rather than hiding them.
- For 606 purchase retention reporting, reinclude an older purchase invoice in a payment period only when a posted `Pay` reference has actual amounts entered in invoice currency and explicitly confirmed with support using `dgii_actual_withholdings_confirmed`, `dgii_ir17_actual_taxable_amount`, `dgii_ir17_actual_withheld_amount`, and/or `dgii_itbis_actual_withheld_amount`. Never report the hidden legacy prorated snapshots as actual retentions or estimate an unrecorded withholding from payment allocation; use the latest date among period payments with confirmed amounts. Validate ISR base/rate/category and cumulative caps against the native invoice withholding configuration. These report fields do not post any accounting entry or tax deduction, so do not double-enter the same retention in ERPNext accounting. Older payments without confirmed actual values are not automatically backfilled from estimates. For 607 customer withholdings, use explicit per-reference `dgii_607_itbis_withheld_amount` / `dgii_607_isr_withheld_amount` on posted `Receive` entries to submitted `Sales Invoice`, converted from invoice currency with its rate. Include an older invoice again only in periods with recorded withholding, retain its original invoice date/NCF, sum the actual amounts within that period and use the latest event date (the TXT has one retention-date column). Payment mix/outstanding is a snapshot through the report end date; exclude future payments. Do not infer withheld amounts from invoice tax rows or the legacy `Sales Invoice.dgii_607_retention_date`; no explicit withholding means no reported withholding.
- In `_tax_totals()`, do not infer a withholding from description/account words on an `Add` tax row; keep it in invoiced ITBIS when appropriate, while preserving explicit DGII withholding flags/types. The 606 withheld fields still use confirmed actual payment-reference amounts, not invoice template deductions.
- 606 and 607 payment categories differ. Do not map gift certificates or other local 607 categories into a 606 code that DGII does not define. Preserve the Payment Entry account validation and company-scoped account configuration.
- Do not invent missing taxpayer IDs, bill dates, tax categories, or payment methods. Permit data correction where designed, but require complete valid values when generating the TXT.
- TXT output must preserve the format's required column order, delimiters, decimal/date rules, UTF-8 and line endings. Store generated files privately and never auto-submit them to the DGII/OFV.

## Workflow and tests

1. Check the current DGII 606/607 instructions in `README.md` links and confirm the exact period/version/threshold rule from the official document before interpreting a screenshot or modifying logic.
2. Trace the source query through row mapping and TXT validation. Report whether a missing row is excluded by date, status, e-CF environment/acceptance, NCF, type, or audit-mode policy.
3. Add tests for source inclusion/exclusion, exact boundary values, net-vs-ITBIS separation, payment allocation reconciliation, missing classifications, row counts, field option validation, and deterministic TXT bytes as applicable.
4. Run `python -m unittest tests.test_fiscal_reports tests.test_payment_entry_reporting` if package invocation works; otherwise use `python -m unittest discover -s tests -p 'test_fiscal_reports.py'` plus the payment test module. Then run the wider suite when scope warrants.
5. Never build a report from real site data or attach test files to a shared site unless explicitly requested. Do not submit a TXT to OFV.