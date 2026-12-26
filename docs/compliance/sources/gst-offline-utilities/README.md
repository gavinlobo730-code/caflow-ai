# GSTN offline utilities, fetched by the owner and extracted 26-09-2026

GSTR-9C, GSTR-8 and the GSTR-4 Annual return have no public API-schema document
the way e-invoice and e-way bill do — the only place GSTN publishes their JSON
shape and validation rules is inside the **offline utility** itself, a
macro-enabled Excel workbook (`.xlsm`) a taxpayer fills in and exports to JSON
for upload to the portal. The macros ARE the specification.

**How this was extracted.** Each `.xlsm` is a zip; inside it,
`xl/vbaProject.bin` is an OLE compound file holding the VBA source in a
proprietary compressed form. `oletools.olevba --decode` (the same tool this
class of file is normally opened with for MALWARE analysis, because a macro
workbook is exactly the shape a malicious document takes) decompresses it back
to plain Basic source. What is committed here is the DECOMPRESSED SOURCE of
the modules that carry statutory content — the JSON field names, the
validation rules, the table-to-field mapping — with the generic
infrastructure every GSTN offline utility ships (a JSON parser/serializer
library, a PDF renderer, a SHA-256 implementation, a signing helper, a
suspicious-macro scanner's own output) left out, because none of it says
anything about GSTR-9C, GSTR-8 or GSTR-4 in particular.

**This replaces a claim, not just adds to it.** `THE-PLAN.md`'s 25-09-2026
entry says "the VBA macros behind all three offline utilities were extracted
... and are the primary source a future build should start from" — true of
the description, false of the artefact: nothing from that extraction was ever
written to disk, so the very first thing a future build found was the
original zip files and nothing else. This directory is that extraction, done
again and this time committed, specifically so the sentence is never true a
third time.

| Directory | Source file | Version |
|---|---|---|
| `gstr9c/` | `GSTR_9C_Offline_Utility.xlsm` | (as uploaded) |
| `gstr8/` | `GSTR_8_Offline_Utility.xlsm` | (as uploaded) |
| `gstr4-annual/` | `GSTR_4_Annual_Offline_Utility(v4.2).xlsm` | v4.2 |
| `gstr9/` | `GSTR-9 Offline Tool (v2.2).xlsm` in `GSTR_9_Offline_Utility.zip` (SHA-256 3959bab63211ab9f93d3bb2fec1e0efaabfb6c96901c19573e371c727e6a5810), fetched by Claude from the GST portal on 12-12-2026 | v2.2 (14-08-2026) |
| `gstr1-offline-tool/` | GSTN Returns Offline Tool `gst_offline_tool.zip` (GSTR-1), fetched by Claude from the GST portal on 12-12-2026 | V3.2.4 |

## What each module is

**gstr9c/** — `Export_JSON_Module` builds the upload JSON from the sheet
cells (the field names and nesting are the schema); `ValidateMod` and
`Validate_Functions` are the cross-checks the utility runs before it will
export (which cells must foot to which, what a blank means, what triggers a
hard stop vs. a warning); `Common_Module` and `Variable_Initialize` hold the
sheet/row/column constants the other two read positions from.

**gstr8/** — same three-way split: `ExportMod` (JSON shape), `ValidateMod`
(validation), `MainMod` (sheet layout and table structure), plus `ImportMod`
(reads a JSON back in — useful for confirming a field name the export side
states ambiguously) and `CommonUtil`/`ExtraMod` (shared helpers).

**gstr4-annual/** — this bundle is NOT one return. `CMP08Mod` is the
quarterly CMP-08 statement (small: four lines — outward supplies including
exempt, inward supplies attracting reverse charge including import of
services, tax paid, interest paid — each carrying taxable value plus
IGST/CGST/SGST/cess). `B2BMod`, `B2BRCMod`, `InoutsupMod`, `URPMod`, `IMPS`
and `TDSTCSMod` are the ANNUAL GSTR-4's own tables (outward B2B supplies,
inward reverse-charge supplies, inward supplies overall, inward from
unregistered persons, import of services, and TDS/TCS credit received) —
GSTR-4 consolidates the year's four CMP-08 statements and adds detail CMP-08
itself does not carry. `MainMod`/`HomeMod`/`CommonUtil` are sheet plumbing.

## What is NOT settled by reading this

The offline utility specifies the FORM — what JSON GSTN's own tool sends and
what it refuses before sending. It does not specify the RATE: CGST Act s.10's
composition levy is 1% for a manufacturer or trader, 1% for a restaurant/other
food-service supplier under the first proviso (with a further 5% band under
s.10(1) as amended), and 6% for another supplier of services under s.10(2A) up
to the ₹50 lakh limit — and WHICH of those a given registration is a fact
about the dealer's own business, not something the JSON shape states or this
extraction can answer. That has to be recorded, not derived, the same
discipline `vendors.msme_status` and `capital_gains.transferred_asset_nature`
already follow elsewhere in this product — and is `[S]`-graded here (egress to
every `.gov.in` is refused at this environment's proxy), so the rate figures
above are recorded from memory and must be confirmed against Rule 7 / s.10
before they are relied on for money.

**gstr1-offline-tool/** — not a macro workbook: the Returns Offline Tool is a small web application packed in an Inno Setup
installer, unpacked with `innoextract` and never run. `table-12-excerpts.txt` holds, verbatim and with line numbers, only
the lines that fix GSTR-1 Table 12's shape: the May 2021 start of rate-wise rows (`rt`, no `val`), the May 2025 split into
`hsn_b2b` and `hsn_b2c` with `user_desc` beside `desc`, the rates the tool accepts, and the HSN master the tool fills `desc`
from. `domain/gst/gstr1_builder.py` cites it (POST-A-602).
`what-the-tool-writes-and-refuses.txt` (added 26-12-2026 for POST-A-803, from the same program, fetched again and with the same
SHA-256) holds, verbatim and with line numbers, the code that writes each GSTR-1 section's entries and rate rows (the
amendment tables included) and the code that refuses a worksheet row. It is what GSTN's own program does with a worksheet;
it does not show that the tool or the portal accepted a file of ours. The tool was run on ours the same day (POST-C-032); what it did, and what that is worth, is in `apps/api/tests/fixtures/gstn_tools/README.md`.

**gstr9/** — the GSTR-9 offline utility, extracted the same way as 9C (POST-A-630): `Export_JSON.bas` builds the upload
JSON, `ValidateMod.bas` and `Validate_Functions.bas` are its checks, `Common_Module.bas` and `Variable_Initialize.bas` its
sheet constants. Its release notes record what Notification 13/2025-Central Tax changed: Table 6 gained 6A1 and 6A2 (with
label changes for 6H, 6J and 6M), Table 7 gained 7A1 and 7A2, Table 8 gained 8H1 (labels for 8B, 8H and 8I), Table 9 two
columns, Table 14 one column, and Tables 10 to 13 new labels; v2.2 aligned 6A1's label with the notified format.

