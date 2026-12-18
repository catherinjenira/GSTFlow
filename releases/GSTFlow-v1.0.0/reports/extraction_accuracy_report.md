# GSTFlow Extraction & Validation Accuracy Report

- **Total Synthetic Invoices Evaluated:** 160 (120 PDF, 40 Image)
- **Execution Time:** 93.82s
- **Overall Field-Level Accuracy:** 99.92%
- **PDF Exact Invoice Match:** 120 / 120
- **Image (Tesseract OCR) Exact Invoice Match:** 39 / 40
- **Clean Invoices Passing Without Critical Errors:** 105 / 105

## Per-Field Extraction Accuracy

| Field | Accuracy (%) | Matched / Total |
|---|---:|---:|
| `supplier_gstin` | 100.0% | 160 / 160 |
| `invoice_number` | 100.0% | 160 / 160 |
| `invoice_date` | 100.0% | 160 / 160 |
| `taxable_value` | 100.0% | 160 / 160 |
| `cgst_amount` | 100.0% | 160 / 160 |
| `sgst_amount` | 100.0% | 160 / 160 |
| `igst_amount` | 99.38% | 159 / 160 |
| `total_amount` | 100.0% | 160 / 160 |

## Planted Error Detection Results

| Planted Error Type | Caught / Total | Detection Rate |
|---|---:|---:|
| `duplicate_invoice_number` | 5 / 5 | 100.0% |
| `incorrect_cgst_sgst_split` | 5 / 5 | 100.0% |
| `incorrect_gstin_checksum` | 5 / 5 | 100.0% |
| `incorrect_igst_application` | 5 / 5 | 100.0% |
| `incorrect_invoice_total` | 5 / 5 | 100.0% |
| `incorrect_taxable_value` | 5 / 5 | 100.0% |
| `invalid_gstin_format` | 5 / 5 | 100.0% |
| `missing_gstin` | 5 / 5 | 100.0% |
| `missing_invoice_date` | 5 / 5 | 100.0% |
| `rounding_mismatch` | 5 / 5 | 100.0% |
| `state_code_mismatch` | 5 / 5 | 100.0% |