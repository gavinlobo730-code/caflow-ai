# Bulk Import (CSV / XLSX) — Client Workspace

Lets a CA firm onboard a client's existing records in bulk instead of re-keying
them one at a time. Built for the first-firm trial, where a client typically
arrives with hundreds/thousands of historical records (often exported from Tally
or kept in Excel).

## What can be imported

| Entity | Where | Endpoint (reused) | References |
|--------|-------|-------------------|------------|
| **Sales Invoices** | Sales → Sales Invoices | `POST /api/sales-invoices/` | Customer (by name) |
| **Customers** | Sales → Customers | `POST /api/customers/` | — |
| **Receipts** | Sales → Receipts | `POST /api/receipts/` | Customer (by name) |
| **Vendors** | Purchases → Vendors | `POST /api/vendors/` | — |
| **Purchase Bills** | Purchases → Purchase Bills | `POST /api/purchase-bills/` | Vendor (by name) |
| **Payments to suppliers** | Purchases → Payments | `POST /api/purchase-payments` | Vendor (by name), Purchase Bill (by number, optional) |
| **Loans** | Accounting → Loans & FDs (firm or client) | `POST /api/accounting/loans` | Client (by name, in the firm's file only) |
| **Fixed deposits** | Accounting → Loans & FDs (firm or client) | `POST /api/accounting/fixed-deposits` | Client (by name, in the firm's file only) |
| **Employees** | Payroll → Employees | `POST /api/payroll/employees` | — |
| **Sales Credit Notes** | Sales → Credit Notes | `POST /api/credit-notes/` | Customer (by name), Sales Invoice (by number, optional) |
| **Sales Debit Notes** | Sales → Debit Notes | `POST /api/sales-debit-notes/` | Customer (by name), Sales Invoice (by number, optional) |
| **Purchase Debit Notes** | Purchases → Debit Notes | `POST /api/debit-notes/` | Vendor (by name), Purchase Bill (by number, optional) |
| **Purchase Credit Notes** | Purchases → Credit Notes | `POST /api/purchase-credit-notes/` | Vendor (by name), Purchase Bill (by number, optional) |

Each appears as an **Import** button next to the entity's "New / Add" button.

## How it works (and why it's safe)

Importers do **not** create records by a parallel code path. Each maps the
uploaded rows onto the *exact same* payload the manual form already posts, then
calls that existing endpoint once per record. So all server-side rules apply
unchanged — GST computation, integer-paise arithmetic, numbering, RLS /
authorization, TDS, draft status. Invoices and bills land as **drafts**; nothing
is issued or submitted automatically.

Pipeline (shared `CsvImportModal`):

1. **Template** — download a CSV or XLSX template (headers + a hint row).
2. **Upload** — `.csv`, `.xlsx`, or `.xls`. Excel is parsed client-side (first
   sheet) into CSV text, so both formats run through one pipeline.
3. **Validate** — required columns + per-entity rules (dates, amounts, formats,
   name → id lookups).
4. **Preview** — every row shown with a per-row status. Rows with errors are
   highlighted and **skipped**; the user can re-upload a corrected file.
5. **Import** — records created via the existing endpoint; a final report lists
   how many imported and the reason for every failure.

Pure mapping/validation lives in
[`apps/web/lib/imports/mappers.ts`](../apps/web/lib/imports/mappers.ts)
(`buildCustomers`, `buildVendors`, `buildPurchaseBills`, `buildReceipts`,
`buildEmployees`) — unit-tested in `imports.test.ts`. Sales invoices use the
earlier `lib/invoices/importMapping.ts`. The generic upload/preview UI is
[`apps/web/components/CsvImportModal.tsx`](../apps/web/components/CsvImportModal.tsx).

## Units (everywhere)

- Rupees → **integer paise** (`round(₹ × 100)`) — never float.
- Percent → **basis points** (`round(% × 100)`), e.g. GST `18` → `1800`, TDS `2` → `200`.
- Booleans accept `yes / y / true / 1` (case-insensitive).

## Order of import (because of references)

Some records reference others by **name**, so import the referenced entity first:

1. **Customers** and **Vendors** (no references) →
2. **Sales Invoices** / **Receipts** (need customers) and **Purchase Bills** (need vendors) →
3. **Credit & Debit Notes** (need customers/vendors; a linked Invoice No/Bill No is optional but recommended — see below).

Unknown names are reported per-row and skipped, never silently created.

---

## Column reference

### Sales Invoices (multi-line)
`invoice_no`* · `customer`* · `invoice_date`* (YYYY-MM-DD) · `due_date` ·
`supply_state_code` · `product_service`* · `description`* · `hsn_sac` ·
`quantity`* · `rate`* (₹) · `gst_rate`* (%) ·
`supply_type` · `invoice_type` · `reverse_charge`.

Rows sharing an `invoice_no` group into one multi-line invoice. `product_service`
is required on every line (see below). `description`, `rate` and `gst_rate` are
each required only when the row's `product_service` has none of its own to
inherit.

**The last three are the GSTR-1 classification** (task #157), and they decide
which table of the return the supply lands in:

| Column | Accepts | Blank means |
|---|---|---|
| `supply_type` | `taxable`, `zero_rated`, `nil_rated`, `exempt`, `non_gst` | `taxable` |
| `invoice_type` | `Regular`, `SEZ_with_payment`, `SEZ_without_payment`, `Deemed_export` | `Regular` |
| `reverse_charge` | `yes` / `no` (also y/n, true/false, 1/0) | `no` |

Case and separators are forgiving — `Zero Rated` and `zero_rated` both work —
but a value that matches nothing **rejects the row** rather than falling back to
the default. Importing `exemtp` as `taxable` would declare an exempt supply as
taxable turnover, which surfaces months later as a wrong GSTR-1 table 8.

All three are header-level facts, so rows sharing an `invoice_no` must agree on
them, exactly as they must agree on `invoice_date`.

### Customers
`name`* · `gstin` · `state_code` (auto-derived from GSTIN if blank) · `pan` ·
`email` · `phone` · `city` · `state` · `opening_balance` (₹) · `credit_days` (default 30).
GSTIN/PAN format-validated when present; duplicate names within the file are skipped.

### Vendors
`name`* · `gstin` · `pan` · `email` · `phone` · `tds_applicable` (yes/no) ·
`tds_section` (194C/194I/194J/194H/194A) · `tds_rate` (%) · `opening_balance` (₹).
When `tds_applicable` is yes, a valid section and a positive rate are required.

### Purchase Bills (multi-line)
`vendor`* · `bill_no` · `bill_date`* (YYYY-MM-DD) · `due_date` · `product_service`* ·
`description`* · `hsn_sac` · `quantity`* · `rate`* (₹) · `gst_rate`* (%).
`product_service` is required on every line (see below); `description`, `rate`
and `gst_rate` are required only when the row's `product_service` has none of its
own to inherit. A `gst_rate` over 100 is refused in the preview (type `18`, not
`1800`), as the server refuses it at POST; the sales, credit-note and debit-note
imports ask the same.
Rows sharing a `bill_no` group into one multi-line bill (absent a `bill_no`,
rows group by `vendor` + `bill_date`). A `bill_no` reused across two vendors is rejected.

### Receipts
`customer`* · `receipt_date`* (YYYY-MM-DD) · `amount`* (₹) ·
`payment_mode`* (bank/cash/cheque/upi/neft/rtgs) · `reference_no`.
Imports **unallocated** receipts; matching a receipt to specific invoices stays a manual step.

### Payments to suppliers
`vendor`* · `payment_date`* (YYYY-MM-DD) · `amount`* (₹) · `payment_mode`* (bank/cash/cheque/upi/neft/rtgs) · `bill_no` · `reference_no`.
Rows with the same supplier, day, mode and reference are ONE payment, set against each bill they name, because the bank has one line for it. A `bill_no` the
supplier does not have, or has twice, or a draft's, is an error and never an advance; a blank one is an advance, from which the server deducts TDS where the
supplier is marked, and the report says how much. The account it was paid from is chosen once for the file.

### Loans
`lender`* · `loan_type`* (term loan/overdraft/cash credit/home loan/vehicle loan/personal loan/other) · `account_number` · `principal`* (₹) · `outstanding`* (₹) ·
`interest_rate`* (% a year) · `emi` (₹) · `disbursed_on`* · `matures_on` · `notes`; and `client`* first, in a file uploaded on the firm's page.

### Fixed deposits
`bank`* · `fd_number` · `principal`* (₹) · `interest_rate`* · `start_date`* · `maturity_date`* · `maturity_amount` (the receipt's own amount only) ·
`interest_paid` · `added_every` · `days_left` · `tds` (blank is yes) · `notes`; and `client`* first, in a file uploaded on the firm's page. With no amount and no
terms the maturity amount stays unknown; with terms the server works it out.

### Employees
`name`* · `pan` · `aadhaar` · `designation` · `department` · `basic`* (₹/month) ·
`hra_percent` (default 40) · `pf_applicable` (default yes) · `esi_applicable`
(default yes) · `pt_applicable` (default no).

**Aadhaar — privacy by design:** the template accepts the full 12-digit Aadhaar,
but PracticeSync derives and stores **only the last 4 digits** (`aadhaar_last4`).
The full number is never sent to or persisted by the backend (UIDAI norms). The
backend rejects any `aadhaar_last4` that is not exactly 4 digits.

(\* = required) — Sales-invoice columns are documented in
[`SALES_INVOICE_IMPORT.md`](./SALES_INVOICE_IMPORT.md).

### Credit & Debit Notes (Sales Credit Notes, Sales Debit Notes, Purchase Debit Notes, Purchase Credit Notes)

`customer`*/`vendor`* · `invoice_no`/`bill_no` (optional, recommended) · `credit_note_date`*/`debit_note_date`*
(YYYY-MM-DD) · `reason` · `is_interstate` (yes/no) · `is_reverse_charge` (yes/no, purchase side only) ·
`note_ref` (optional grouping key) · `product_service`* · `description` · `hsn_sac` · `quantity`* · `rate` (₹) ·
`gst_rate` (%).

**`product_service` is REQUIRED on every line of every document importer — Sales Invoices, Purchase Bills and
all four notes.** The backend line models (`InvoiceLineIn`, `SalesInvoiceLineIn`, `PurchaseBillLineIn`) make
`service_catalogue_id` mandatory on every line item, so a row with no matched Product/Service is refused in the
preview (the column is marked required and the mapper refuses a blank one) instead of passing it and failing
at POST in the final report, as a description-only invoice or bill row used to (PRE-A-011). A name the catalogue
does not hold yet is the Resolve step's **"+ Add"**; the importer never creates a catalogue item from a
spreadsheet cell, because an item needs an HSN from the firm library, a kind and a GST rate that a cell cannot
supply.

Rows group into one note by `note_ref` if given, else by `invoice_no`/`bill_no`, else by
`customer`/`vendor` + note date (same fallback `purchase_bills` uses for a blank `bill_no`).

**Linking an existing Invoice No/Bill No is the only reliable way to get correct GST treatment.** When
given, the linked document's own `is_interstate` is used (the `is_interstate` column is ignored in that
case); when blank, `is_interstate` falls back to the column. This matters because the four backend
endpoints handle it inconsistently: `POST /api/credit-notes/` **always** re-derives `is_interstate` from a
linked `sales_invoice_id` and forces `false` when none is linked (so a standalone Sales Credit Note can
never be interstate via the API today); `POST /api/debit-notes/`, `POST /api/sales-debit-notes/` and
`POST /api/purchase-credit-notes/` trust the client-sent value directly with no auto-derivation. Linking the
original document sidesteps all three behaviours correctly at once.

## Scale

Designed for hundreds-to-thousands of rows. Parsing and grouping happen in the
browser in one pass; records are then created sequentially through the existing
APIs so server-side rules and rate limits are respected.

## Tests

```bash
cd apps/web
node --experimental-strip-types --test lib/imports/imports.test.ts                  # customers, vendors, bills, receipts, employees
node --experimental-strip-types --test lib/imports/creditDebitNoteImports.test.ts   # credit & debit notes (all four)
node --experimental-strip-types --test lib/imports/vendorPayments.test.ts           # payments to suppliers
node --experimental-strip-types --test lib/imports/loansAndDeposits.test.ts         # loans and fixed deposits
node --experimental-strip-types --test lib/invoices/importMapping.test.ts           # sales invoices
```

## Not yet covered (deliberately)

Nothing that has a create form is left. The chart of accounts, vouchers, opening documents, the opening fixed-asset register and payroll attendance have importers
of their own on their screens. **The practice's own fee invoices need none**: the practice bills from its own books, so its Sales screen, opened from My practice →
Billing, imports them as **Sales Invoices** above, like any client's.
