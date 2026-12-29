---
name: dgii-xml-tax-validation
description: Use when changing or diagnosing e-CF XML tax calculations, ITBIS, ISC/additional taxes, fiscal indicators, e-CF type-specific tax rules, tax totals, or DGII XSD validation in dgii_encf.
---

# Fiscal calculations and XML validation

This skill covers fiscal correctness from ERPNext tax rows to the serialized DGII XML. Do not weaken validation just to allow a document to pass.

## Trace the calculation

- Start with `dgii_encf/dgii_encf/doctype/ecf_document/xml_generation.py`, then inspect its invoice mapping and validation helpers in `validation.py` and `schema_validation.py`.
- Inspect the source transaction's item-level fiscal indicator, net amount, discounts, `taxes` rows, `item_wise_tax_detail`, `included_in_print_rate`, and tax totals. A grand total or `total_taxes_and_charges` is not automatically the ITBIS amount.
- Keep ITBIS separate from ISC and other additional taxes. Validate ITBIS against identifiable ITBIS tax rows; validate additional taxes against their own DGII code, amounts, and per-item allocation. Preserve currency conversion, rounding, and existing tolerance unless official requirements and reproducible evidence justify a change.
- Compute `ValorPagar` according to the e-CF format (`MontoTotal − MontoAvancePago ± SaldoAnterior`, with the global discount adjustment when its Norma 10-07 indicator is used), not by subtracting ITBIS/ISR withholding. The current generator does not serialize those adjustments, so for emitted documents `ValorPagar` equals `MontoTotal`; keep retention amounts in their separate header/detail fields for both sales and purchases.
- For `Purchase Invoice`, do not infer a withholding from a free-text label on an `Add` row; count an ITBIS `Add` charge even if its description says «retención». Explicit DGII withholding metadata remains authoritative, and the withholding deduction belongs in its own `Deduct` row.
- Respect type-specific schemas and rules. In particular, type 44's exemption behavior is a scoped rule; do not generalize it to other e-CF types or remove taxes from every invoice. For type 44, the pre-validation helper may clear the invoice's sales-tax-template link only when no tax rows remain and that template contains only ITBIS; keep blocking mixed templates or ones with other charge rows so exemption does not silently discard them.
- Additional tax codes `001`–`039` are not interchangeable based only on rate. Preserve code/description meaning, specific versus ad-valorem ISC, per-line reference quantities/units, alcohol degrees where required, and restrictions of each e-CF/RFCE XSD. Unknown or unsupported values must fail clearly rather than disappear from XML.
- For an e-CF 32 RFCE, verify against the RFCE XSD separately; it is not just the full XML with a different filename.

## Required regression matrix

When tax behavior changes, cover at least the relevant cases from this matrix:

- ITBIS alone at 18% and at other supported rates/indicators.
- ITBIS plus ISC/additional tax, proving the ITBIS comparison does not use aggregate taxes.
- Exempt and zero-rate lines, with no fabricated ITBIS.
- A genuine ITBIS mismatch and a missing/ambiguous ITBIS row, both rejected.
- Multiple lines, discounts, rounding boundaries, and the documented monetary tolerance.
- Additional tax code, per-item allocation, and missing reference metadata negative cases.
- Type-specific behavior for 31, 32, 33, 34, 44, and 45 when affected; explicitly preserve type 44 exemption behavior.
- Full e-CF and RFCE XSD validation for any serialization/schema change.

Do not assume the historical POSNext payload is fully recoverable from a traceback. Distinguish a reproducible unit-test fixture from a past live invoice for which the pre-submit tax snapshot is unavailable. If missing tax rows originate upstream in POSNext, state its input contract and identify the separate POSNext change rather than attributing it to ERPNext without evidence.

## Tests

- `tests/test_ecf_generation.py`, `tests/test_ecf_xml_validation.py`, `tests/test_ecf_discount_xml.py`, `tests/test_sales_invoice_tax.py`, `tests/test_credit_note_totals.py`, and the applicable type-specific tests.
- Run focused tests before the wider `python -m unittest discover -s tests`. Use XSD validation where the local schemas and dependencies are available. Record exact commands and actual outcomes.
- Never send test XML to production DGII, consume a sequence, alter a live fiscal record, or loosen an assertion/tolerance to make the suite pass.