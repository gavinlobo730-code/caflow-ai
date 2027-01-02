# Primary sources, fetched by hand

**Every `.gov.in` is refused at this environment's egress proxy** — `curl` to any of
them returns `CONNECT tunnel failed, response 403`, which is the network policy rather
than a block at the government end. So for most of this repository's history, statutory
constants have been written from knowledge and graded `[S]`, with the grade travelling
on every answer that uses them.

This directory is the exception. Everything here was **fetched from the publisher's own
site**, by the owner unless its section says otherwise (`partnership-and-llp/` was fetched
by Claude from India Code on 06-12-2026, when that site was reachable from this
environment), and extracted to text. A claim resting on a file in here is
`[P]` — primary — and may be marked `verified=True` in the code, which elsewhere it may
not be.

**That distinction is about PROVENANCE, not confidence.** A `[S]` figure may well be
right; it just has not been read off the document. The point of keeping these files is
that the next reader can check, and that a later correction has something to argue
against.

## What is here, and what it settled

### `icai/` — ICAI publications, cited and not reproduced
The Compendium of Accounting Standards (as on 1 July 2019) and the Guidance Note on Tax Audit (Revised 2023), downloaded by Claude
from ICAI's file server on 14-12-2026 (IST). They are ICAI's copyright and this repository is public, so `icai/README.md` records
each one's address, SHA-256 and size and the paragraphs read, and not the text.

### `accounting-standards/` — India Code
Fetched by Claude on **06-12-2026** (IST) from India Code (`indiacode.gov.in`): the Companies (Accounting Standards) Rules,
2021, G.S.R. 432(E) of 23-06-2021, as the Gazette PDF attached to the Rules' record (585 pages), extracted to text with
`pdftotext -layout`. Only Accounting Standard (AS) 1 and AS 2 are kept, in one file; `SHA256SUMS-2026-12-06.txt` records
the original PDF.

**What it settled.** The paragraphs of AS 2 the product cites: 5 (lower of cost and net realisable value), 6 to 13 (cost,
conversion, exclusions), 14 and 15 (specific identification), 16 and 17 (FIFO or weighted average, the fairest possible
approximation), 18 and 19 (standard cost and the retail method), 20 to 25 (net realisable value) and 26 (disclosure); and
AS 1 paragraph 10(b), consistency. Several citations in the code had the numbers wrong (paragraph 14 for the two formulas,
17 for standard cost, 24 for obsolescence) and one quoted words that are Ind AS 2's; they were corrected against this text.

### `ai-providers/` — Groq, Google
Sent by the owner on the night of **07-12-2026** (IST): what each AI provider says it does with the content sent to it, the
pages behind the sentence the AI screens show before a click (POST-A-641). `SHA256SUMS-2026-12-08.txt` records each original.

| File | What it is |
|---|---|
| `groq-your-data-in-groqcloud.txt` | Groq's "Your Data in GroqCloud" page, printed to PDF by the owner and extracted with `pdftotext -layout`: inference requests are not retained by default; inputs and outputs may be logged for up to 30 days for reliability or suspected abuse, and Zero Data Retention, switched on in the account's Data Controls, stops that |
| `gemini-api-additional-terms-2026-03-23.txt` | Google's Gemini API Additional Terms of Service, effective 23-03-2026, cut to the two sections on how Google uses data. On Paid Services Google does not use prompts or responses to improve its products and logs them for a limited time only to detect and prevent violations of its Prohibited Use Policy and for legal disclosures; they may be stored transiently or cached in any country where Google has facilities. The text is the owner's paste of the page (its "Copy page" button); the owner's PDF print of the page holds only its first part and the account's address, so only its checksum is kept |

**What it settled.** The AI notice may say, of the text model's account (zero data retention, recorded on 16-11-2026 in
`docs/compliance/06-data-protection-dpdp.md`), that the content is not stored, and of the image-reading account (paid
terms), that it is not used to improve the provider's products and is kept for a limited time only to detect abuse. Both
send the content out of India. Read again on the day the wording ships.

### `companies-act/` — India Code
Fetched by Claude on **07-12-2026** (IST) from India Code (`indiacode.gov.in`): the Companies Act, 2013 (18 of 2013) as on
01-09-2026, the English PDF attached to the Act's record (`A2013-18.pdf`, 369 pages), extracted to text with
`pdftotext -layout`. Only Schedule II is kept, in one file; `SHA256SUMS-2026-12-07.txt` records the original PDF. The site's
diagonal "India Code" watermark shows as stray letters between some lines.

**What it settled.** The useful lives in Part C that `apps/api/domain/fixed_assets/schedule_ii.py` holds were read against it
and all agree: factory buildings 30 years (the row says "-do-" of the 30 above it), general plant and machinery 15 and
continuous process plant 25, general furniture 10 and hotels' 8, office equipment 5, end user computers 3 and servers 6, motor
cars 8 and those run on hire 6, two-wheelers 10. The residual-value cap of five per cent is Part A paragraph 3(i) as substituted
by G.S.R. 627(E) of 29-08-2014 ("shall not be more than five per cent. of the original cost"), not the "Note 5" with the word
"ordinarily" the module used to quote, which is the 2013 text the substitution replaced; the module's comment now cites the
paragraph. Note 2 of Part C (an addition during the year is depreciated pro rata from the date of addition) is what the product's
monthly charge does. Used by the nightly robot CA (POST-A-648), which lets the product take each asset's life from this table.

**Added on 14-12-2026 (IST):** the owner sent the same PDF again (the SHA-256 recorded above, word for word), and **Schedule III** is
now kept too, as `companies-act-2013-schedule-iii.txt`: Division I (Accounting Standards), Division II (Ind AS) and Division III
(non-banking financial companies), as amended to the PDF's date, the substitutions of G.S.R. 1022(E) of 11-10-2018 and G.S.R.
207(E) of 24-03-2021 (the ageing tables among them) shown as footnotes. It is the text POST-A-595 (the captions to the statute's
own wording) reads, which the reading of 30-11-2026 did not keep. Schedule II Part C Note 2 also answers most of owner-list S32:
depreciation is calculated pro rata **up to the date** on which an asset is sold, discarded, demolished or destroyed, as well as
from the date of an addition; the note is Note 2, and Note 3 is the disclosure of methods and lives.

**Added on 16-12-2026 (IST)** for the check of the MCA filing walk-through (POST-C-214); `SHA256SUMS-2026-12-16.txt` records each source file.

| File | What it is |
|---|---|
| `companies-act-2013-s137-1-and-2.txt` | s.137(1) with all five of its provisos and s.137(2), from page 96 of the same PDF (22-12-2026, IST): the extract below drops the provisos after the first. The third is the One Person Company's: its financial statements within one hundred eighty days from the closure of the financial year |
| `companies-act-2013-ss92-137-139.txt` | ss.92, 137 and 139 of the Companies Act 2013 from the copy the owner sent: AOC-4 within 30 days of the AGM, an OPC within 180 days of the year end (s.137(1)); MGT-7 within 60 days (s.92(4)); the auditor's notice within 15 days (s.139(1)); the penalties of s.137(3) and s.92(5) |
| `registration-offices-and-fees-rules-2014-rule-12-extract.txt` | Rule 12 of the Companies (Registration Offices and Fees) Rules 2014 and the parts of its Table of Fees on delay: Rs 100 a day for forms under s.92 or s.137 whose period expires after 30-06-2018, uncapped (I.D); for other forms, from one times the filing fee up to 15 days (ss.139 and 157) to twelve times beyond 180 days (I.B). Transcribed by Claude from the owner's image PDF |
| `accounts-rules-2014-rule-12.txt` | Rule 12 of the Companies (Accounts) Rules 2014: AOC-4 and AOC-4 CFS, the NBFC Ind AS forms, CSR-2 as an addendum, XBRL for the classes the Central Government notifies, and the fees under the Fees Rules. Transcribed by Claude from the owner's image PDF |
| `management-and-administration-rules-2014-rules-11-12.txt` | Rules 11 and 12 of the Companies (Management and Administration) Rules 2014 as substituted in 2021: every company files its annual return on MGT-7 except a One Person Company and a small company, which file MGT-7A from FY 2020-21; a listed company or one with paid-up capital of Rs 10 crore or more or turnover of Rs 50 crore or more has it certified by a practising CS on MGT-8; Rule 12 files a copy with the Registrar with the fees specified. Transcribed by Claude from two one-page image PDFs the owner saved from MCA's e-book on 16-12-2026 (IST). Settles POST-C-209 and part of POST-C-182. |
| `registration-offices-and-fees-rules-2014-rules-7-8-8a-10-13.txt` | Rules 7, 8, 8A, 10 and 13 of the Companies (Registration Offices and Fees) Rules 2014: filing through the portal; authentication by the managing director, a director, the secretary or another key managerial person with a Class II or III DSC; pre-certification by a CA, CS or cost accountant in whole-time practice of AOC-4, ADT-1 and the other listed forms for companies other than OPCs and small companies; signing by an insolvency professional or liquidator; the Registrar's 30-day decision, 15-day resubmission and 30-day STP refiling windows; the modes of payment. Transcribed by Claude from three image PDFs and two screenshots the owner saved from MCA's e-book on 16-12-2026 (IST). Settles POST-C-191 and most of POST-C-182. |
| `registration-offices-and-fees-rules-2014-table-of-fees-registration.txt` | The Table of Fees, I.A(I): the Registrar's fee for registering a company with a share capital, nil up to Rs 10 lakh of nominal capital, then by bands. Transcribed by Claude from the same image PDF as the rule 12 extract, on 16-12-2026 (IST). |
| `spice-plus-part-a-instruction-kit-2023-04-10.txt`, `spice-plus-part-b-instruction-kit-2026-02-13.txt`, `spice-plus-part-b-annexure-b-stamp-duty.csv` | MCA's instruction kits for incorporation (SPICe+ Part A, name reservation; Part B, incorporation with CIN, DIN, PAN, TAN, GSTIN, ESIC, EPFO, PT, shops and establishments and a bank account in one form), downloaded by the owner from MCA's help kits on 16-12-2026 (IST), and the state stamp-duty table embedded in Part B. Name reservation Rs 1,000 for 20 days; the SRN is cancelled without the upload within 15 days and payment within 7 days; the form's fee is nil up to Rs 15 lakh of nominal capital. |
| `companies-act-2013-ss96-122-extract.txt` | Sections 96(1) and 122(1) to (4) of the Companies Act 2013: a One Person Company holds no annual general meeting, and the member's resolution entered in the minutes book, signed and dated, is deemed the date of the meeting for all purposes of the Act. Extracted from the whole Act the owner uploaded on 14-12-2026 (IST). Settles an OPC's annual-return date (POST-A-734). |
| `appointment-and-qualification-of-directors-rules-2014-rule-12a.txt` | Rule 12A of the Companies (Appointment and Qualification of Directors) Rules 2014 as it now stands: every DIN holder files DIR-3 KYC by 30 June of the year following every third consecutive financial year, and within 30 days of a change in mobile, email or address; with the amendment notes and the earlier annual 30 September text the e-book keeps. Transcribed by Claude from a 3-page image PDF the owner saved from MCA's e-book on 16-12-2026 (IST). Settles the rest of POST-C-182; the screen fix is POST-A-735. |
| `aqd-amendment-rules-2025-gsr-943e.txt` | G.S.R. 943(E) of 31-12-2025, the Companies (Appointment and Qualification of Directors) Amendment Rules, 2025, in force on 31-03-2026: Rule 12A substituted (DIR-3 KYC once every three years by 30 June, and within 30 days of a change in contact details), rule 11 updated, and Form No. DIR-3 KYC Web replacing the e-form and the web service, signed by the DIN holder with a certificate by a practising CA, cost accountant or CS. English half extracted from the Gazette PDF the owner saved from MCA's e-book on 16-12-2026 (IST). No transition provision. |

### `e-invoice/` — NIC's Invoice Registration Portal
Fetched **18-09-2026** from `einv-apisandbox.nic.in` (the API developer portal, which
needs no login for these) and `einvoice1.gst.gov.in`.

| File | What it is |
|---|---|
| `generate-irn-api-and-validations.txt` | the Generate IRN API doc, including the **39 system validations** plus the e-commerce, item, calculation-of-values and e-way-bill validations |
| `field-regular-expressions.txt` | the field-level regex for every INV-01 attribute — the authority on decimal precision and on which fields may be negative |
| `notified-schema-to-api-mapping.txt` | Form GST INV-01 as notified, mapped to API attribute paths (`TranDtls.SupTyp` and so on) |
| `eway-bill-schema-to-api-mapping.txt` | how an e-way bill is derived from an IRN request |
| `master-codes-transaction-and-document-types.txt` | `B2B / SEZWP / SEZWOP / EXPWP / EXPWOP / DEXP` and `INV / CRN / DBN` |
| `irp-error-codes.txt` | the IRP's error codes with reason and resolution |
| `sample-signed-invoice-decoded.json` | a **real signed INV-01 payload**, decoded out of the JWT in NIC's published sample |
| `sample-signed-qr-decoded.json` | the signed QR-code payload |
| `nic-api-onboarding-page.txt`, `nic-api-credentials-page.txt`, `nic-api-faqs-page.txt` | NIC's developer-portal pages on onboarding, API credentials and its FAQs, saved by the owner from his browser on 16-12-2026 (IST) because the site refuses this container (`SHA256SUMS-2026-12-16.txt`): credentials for GSPs, ERPs and ECOs; access through an ERP for taxpayers of any turnover; at most four Indian static IPs; the test summary report; 4-5 days to verify and whitelist (POST-C-070) |
| `eway-bill-api-prerequisites-and-onboarding.txt` | NIC's e-way bill developer portal, Pre-requisites and On-boarding Process, transcribed from the owner's screenshots of 16-12-2026 (IST): direct API access for GSPs and for taxpayers or transporters with around 10,000 transactions a month per GSTIN; at most 3 Indian static IPs; sandbox and production through NIC's e-way bill API helpdesk; 'For GSP' registration for everyone else. |

The sample payloads are worth more than they look: they are what the system actually
emits, rather than what a specification says it should.

**Read the validations file before changing anything about e-invoicing.** Several of its
rules are STRICTER than the CGST Rules, and the two must not be collapsed — see
`domain/gst/irp_validations.py` for that separation and why it is load-bearing.

### `gst-offline-utilities/` — GSTN's offline utilities (VBA source)
**Extracted 26-09-2026.** Downloaded by the owner as GSTN's published offline utilities
(macro-enabled `.xlsm` workbooks) on 25-09-2026 or 26-09-2026. **The page the three were
downloaded from and the exact day were not written down**, so neither is stated here
rather than invented; if the owner still has either, add it to this paragraph.

GSTR-9C, GSTR-8 and the annual GSTR-4 have no public API-schema document the way
e-invoice has: the only place GSTN publishes their JSON shape and the checks it runs is
inside the utility, whose macros therefore ARE the specification. Each `.xlsm` was
opened with `oletools.olevba --decode` and the decompressed VBA of the modules that
carry statutory content was committed as text (the generic infrastructure every GSTN
utility ships, a JSON library, a PDF renderer, a SHA-256 and a signing helper, was left
out because it says nothing about these returns). The workbooks themselves are not here.

| Directory | Source file | Version | Modules |
|---|---|---|---|
| `gstr9c/` | `GSTR_9C_Offline_Utility.xlsm` | (as uploaded) | 5 |
| `gstr8/` | `GSTR_8_Offline_Utility.xlsm` | (as uploaded) | 6 |
| `gstr4-annual/` | `GSTR_4_Annual_Offline_Utility(v4.2).xlsm` | v4.2 | 10 (CMP-08's four lines are among them) |

**What it settled, and the grade.** The FORM: JSON field names and nesting, which cells
must foot to which, and what the utility refuses before it will export. A claim about
the form that rests on these files is `[P]`. **It does NOT settle the law or the rates**:
a rate is an Excel cell value the VBA text does not carry (the GSTR-8 rate check is read
as a band from the macros alone), and which composition rate applies to a dealer is a
fact about the dealer. So `domain/gst/composition.py` and `domain/gst/gstr8.py` keep
`VERIFIED = False` and grade their rates `[S]`. The modules are read by
`domain/gst/composition.py`, `gstr8.py`, `gstr4_annual.py` and `gstr9c.py`; the
directory's own `README.md` says what each module is.

**Not here:** any other utility (GSTR-9, GSTR-1, GSTR-3B and the rest): only these three
have been extracted. (The GSTR-9 utility, version 2.2, was downloaded on 05-12-2026 and its
extraction is POST-A-630.) Nor a later version of the three above. A utility's version moves within a year, so a layout read from `gstr9c/`
may predate the one a CA is using today.

### `gst-notifications/` — CBIC
Fetched **18-09-2026** from `taxinformation.cbic.gov.in`. These settled the §50(3)
interest rate, which this repository had wrong three times; the reasoning is in
`domain/gst/late_filing.py` and in CLAUDE.md.

### Added to `gst-notifications/` on 05-12-2026
Fetched by the owner from CBIC's sites on the evening of **05-12-2026** (IST), except
10/2023 and 15/2024, which Claude downloaded the same evening from the GST Council's
Central Tax list (`gstcouncil.gov.in`). Text only; `SHA256SUMS-2026-12-05.txt` records
the checksum and size of each original PDF.

| File | What it is |
|---|---|
| `35-2021-central-tax.txt` | rule 45(3) from 01-10-2021: ITC-04 half-yearly above Rs 5 crore, annual otherwise |
| `01-2022-central-tax.txt`, `17-2022-central-tax.txt`, `10-2023-central-tax.txt` | the e-invoice turnover steps: Rs 20, 10 and 5 crore |
| `15-2024-central-tax.txt` | section 52 TCS at 0.25% central tax |
| `13-2025-central-tax.txt`, `15-2025-central-tax.txt` | the CGST (Third Amendment) Rules 2025 with the revised forms; the annual-return exemption up to Rs 2 crore from FY 2024-25 |
| `09-2025-central-tax-rate.txt`, `02-2025-compensation-cess-rate.txt` | the rate schedules and the cess changes in force from 22-09-2025 |
| `cgst-rules-consolidated-to-2022-12-26-part-1.txt`, `-part-2.txt` | CBIC's consolidated CGST Rules, current only to 26-12-2022: later amendments are read from the amending notifications |
| `73-2017-central-tax.txt`, `21-2021-central-tax.txt`, `23-2024-central-tax.txt` | the GSTR-4 and GSTR-7 late fees; fetched by Claude from the GST Council's site on 06-12-2026 (POST-A-603) |

### Added to `gst-notifications/` on 08-12-2026
Fetched by Claude on **08-12-2026** (IST); text only, `SHA256SUMS-2026-12-08.txt` records the original PDFs.

| File | What it is |
|---|---|
| `circular-246-03-2025-gst.txt` | CBIC Circular 246/03/2025-GST (30-01-2025), from `cbic-gst.gov.in`: the s.47(2) late fee runs on the complete annual return, GSTR-9 with GSTR-9C where one is due, to the 9C's date where it came later (POST-A-600) |
| `08-2025-central-tax.txt` | Notification 08/2025-Central Tax (23-01-2025), from `gstcouncil.gov.in`: for FY 2017-18 to 2022-23, the fee beyond the GSTR-9's date is waived where the 9C was furnished by 31-03-2025, with no refund |
| `circular-170-02-2022-gst.txt` | CBIC Circular 170/02/2022-GST (06-07-2022), from `gstcouncil.gov.in`: GSTR-3B Table 4(B)(1) for reversals absolute and not reclaimable, 4(B)(2) for those not permanent and reclaimable, with "such as" lists (POST-A-598) |

### Added to `gst-notifications/` on 14-12-2026
Downloaded by the owner from CBIC's tax-information site (`taxinformation.cbic.gov.in`) on **14-12-2026** (IST); text only,
`SHA256SUMS-2026-12-14.txt` records the original PDFs. **The site's own consolidated CGST Rules still read "Last updated
26-December-2022"** (the owner's download of 14-12-2026 is the same text, word for word, as
`cgst-rules-consolidated-to-2022-12-26-part-*.txt`), so the Rules are brought forward from the amending notifications, year by
year. Each notification names the one before it as the last amendment, which is how the chain is checked complete.

| File | What it is |
|---|---|
| `04-2023-central-tax.txt` | Notification 04/2023-Central Tax (31-03-2023), the CGST (Amendment) Rules 2023: rule 8 and FORM GST REG-01. Names 26/2022 as the last amendment |
| `38-2023-central-tax.txt` | Notification 38/2023-Central Tax (04-08-2023, G.S.R. 590(E)), the Second Amendment 2023: among others rules 43 (Explanation 1(c) omitted, Explanation 3 from 01-10-2023), 46(f) (the proviso on the recipient's address), 59, 88C, 89, 138E and the new 138F. Names 04/2023 |
| `51-2023-central-tax.txt` | Notification 51/2023-Central Tax (29-09-2023, G.S.R. 707(E)), the Third Amendment 2023, in supersession of 45/2023: online money gaming (rules 14, 31A, 46(f), 64 and 87). Names 38/2023 |
| `52-2023-central-tax.txt` | Notification 52/2023-Central Tax (26-10-2023), the Fourth Amendment 2023: rules 28, 142 and 159. Names 51/2023, so 2023 is complete |
| `12-2024-central-tax.txt` | Notification 12/2024-Central Tax (10-07-2024, G.S.R. 376(E)), the CGST (Amendment) Rules 2024: among others rules 36(4), 37A, 59, 88B, 89, 96 and, from a date to be notified, 138(3). Names 52/2023 |
| `20-2024-central-tax.txt` | Notification 20/2024-Central Tax (08-10-2024), the Second Amendment 2024: from 01-11-2024 the proviso to rule 46 that allowed a consolidated month-end self-invoice for section 9(4) supplies is omitted, and the new rule 47A requires the self-invoice under section 31(3)(f) within thirty days of receiving the supply (POST-B-109); also rules 36(3), 66 (GSTR-7 by the 10th), 86 and 88B. Names 12/2024 |
| `07-2025-central-tax.txt` | Notification 07/2025-Central Tax (23-01-2025, G.S.R. 72(E)), the CGST (Amendment) Rules 2025: rules 16, 19 and 87. Names 20/2024 (G.S.R. 626(E) of 08-10-2024) |
| `09-2025-central-tax.txt` | Notification 09/2025-Central Tax (11-02-2025): brings rules 2, 24, 27 and 32 of the 2024 Amendment Rules (12/2024) into force on 11-02-2025, among them the ENR-03 enrolment proviso to rule 138(3), and rules 8 and 37 and clause (ii) of rule 38 on 01-04-2025 |
| `11-2025-central-tax.txt` | Notification 11/2025-Central Tax (27-03-2025, G.S.R. 201(E)), the Second Amendment 2025: rule 164. Names 07/2025 |
| `18-2025-central-tax.txt` | Notification 18/2025-Central Tax (31-10-2025, G.S.R. 805(E)), the Fourth Amendment 2025: rules 9, 11 and 14 (registration). Names 13/2025 (G.S.R. 672(E) of 17-09-2025), which names 11/2025 |
| `20-2025-central-tax.txt` | Notification 20/2025-Central Tax (31-12-2025), the Fifth Amendment 2025: rules 31C and 86B. Names 18/2025, so 2025 is complete |
| `05-2026-central-tax.txt` | Notification 05/2026-Central Tax (26-10-2026, G.S.R. 919(E)), the CGST (Amendment) Rules 2026, in force from 01-11-2026 save as otherwise provided: among much else rule 62(5) (the composition annual return, GSTR-4, by 30 June, was 30 April), rule 63 (GSTR-5 by the 13th, was the 20th), rule 138(2A) (metro railway), the registration rules and forms, the GSTR-9 and GSTR-9C instructions (the 2023-24 and 2024-25 relaxations extended to 2025-26 onwards) and, **from 01-01-2027, FORM GST INV-01 schema version 1.2 with two new supply types, RCMDOM (a domestic supply from an unregistered person under reverse charge) and RCMIMP (import of services)** (POST-A-711). As published it named 18/2025 as the last amendment; the corrigendum of 18-11-2026 (item 40) corrects that to 20/2025 (G.S.R. 950(E) of 31-12-2025), so the chain has no gap |
| `corrigendum-05-2026-central-tax-2026-11-18.txt` | The corrigenda of 18-11-2026 (listed on CBIC's site under 19-11-2026) to the English text of 05/2026 (G.S.R. 919(E), Gazette Issue No. 846): forty corrections of numbering, wording and the registration and refund forms, a proviso on revalidating RFD-05 and RFD-06 orders, and the note of the last amendment (item 40). None touches FORM GST INV-01 (item 67) or the rules on returns |
| `corrigendum-05-2026-central-tax-2026-11-25.txt` | The corrigenda of 25-11-2026 to the same text: two more grounds in the registration rules on the Gazette's page 118 (no business from the declared place of business; an invoice or bill issued without a supply) |
| `04-2026-central-tax.txt` | Notification 04/2026-Central Tax (26-10-2026), under rule 48(4): amends Notification 13/2020-Central Tax so that, **from 01-01-2027**, the e-invoice is required for a supply received from an unregistered person on which the recipient pays tax under reverse charge, and for an import of services, beside supplies to registered persons and exports (POST-A-711) |
| `08-2026-central-tax.txt` | Notification 08/2026-Central Tax (25-11-2026), the CGST (Second Amendment) Rules 2026, from 01-12-2026: rule 20(5) and (6), cancellation of registration on application. Names 05/2026, so the chain is complete to 25-11-2026 |
| `14-2022-central-tax.txt` | Notification 14/2022-Central Tax (05-07-2022), the CGST (Amendment) Rules 2022 that add Table 3.1.1 to FORM GSTR-3B: 3.1.1(i) the supplies on which an electronic commerce operator pays tax under section 9(5) (reported by the operator) and 3.1.1(ii) those made through an operator (reported by the supplier), with instructions (4) and (5) keeping both out of 3.1(a) (POST-B-094) |
| `17-2017-central-tax-rate.txt` | Notification 17/2017-Central Tax (Rate) (28-06-2017, G.S.R. 696(E)), under section 9(5): the operator pays the tax on (i) passenger transport by radio-taxi, motorcab, maxicab and motor cycle and (ii) hotel and lodging accommodation, except where the supplier is liable to register under section 22(1) (POST-B-094) |
| `23-2017-central-tax-rate.txt` | Notification 23/2017-Central Tax (Rate) (22-08-2017, G.S.R. 1048(E)): adds (iii) house-keeping services such as plumbing and carpentering, with the same exception |
| `17-2021-central-tax-rate.txt` | Notification 17/2021-Central Tax (Rate) (18-11-2021), from 01-01-2022: (i) widened to an omnibus or any other motor vehicle, and (iv) restaurant service added, except at "specified premises" (a hotel with a declared tariff above Rs 7,500 a unit a day). Names 23/2017 as the last amendment |
| `16-2023-central-tax-rate.txt` | Notification 16/2023-Central Tax (Rate) (19-10-2023, G.S.R. 771(E)), from 20-10-2023: clause (i) becomes any motor vehicle except an omnibus, and a new (ia) puts passenger transport by an omnibus through an operator under section 9(5) except where the supplier is a company. Names 17/2021 |
| `08-2025-central-tax-rate.txt` | Notification 08/2025-Central Tax (Rate) (16-01-2025, G.S.R. 47(E)), from 01-04-2025: "specified premises" takes the meaning in clause (xxxvi) of paragraph 4 of Notification 11/2017-Central Tax (Rate). Names 16/2023 |
| `17-2025-central-tax-rate.txt` | Notification 17/2025-Central Tax (Rate) (17-09-2025), from 22-09-2025: adds (v) local delivery services, except where the supplier is liable to register under section 22(1). Names 08/2025, so the chain runs unbroken from 2017 to September 2025. **CBIC's history page listed only 23/2017 and 17/2021** (it says it is filled in "in a phased manner"); 16/2023, 08/2025 and 17/2025 were found from the 2025 list and each notice's note of the last amendment |
| `09-2026-central-tax-rate.txt` | Notification 09/2026-Central Tax (Rate) (27-10-2026), from 01-11-2026: clause (v) becomes "delivery services, other than postal and courier services", with the same exception. Names 17/2025, and nothing later amends 17/2017 on CBIC's 2026 list, so the list is complete to 14-12-2026 (POST-B-094) |

### `income-tax/` — Income Tax Department
Fetched by the owner from `incometaxindia.gov.in` on the evening of **05-12-2026** (IST)
and extracted to text with `pdftotext -layout`. `SHA256SUMS-2026-12-05.txt` records the
checksum and size of each original PDF.

| Files | What they are |
|---|---|
| `finance-act-2026-part-1.txt`, `-part-2.txt` | the Finance Act 2026 as passed (sections 139(1) Explanation 2, 139(5) and the new 234-I among them) |
| `income-tax-act-2025.txt`, `income-tax-act-2025-navigator.txt` | the Income-tax Act 2025 (30 of 2025) and the Department's navigator of old to new sections |
| `ita-1961-s*.txt` | fourteen sections of the 1961 Act as amended: 44AB, 44AD, 44ADA, 80CCD, 87A, 111A, 112, 112A, 115BAC, 115JB, 115JC, 234A, 234B, 234C |
| `income-tax-rules-1962-part-1.txt` to `-part-7.txt` | the Income-tax Rules 1962 as on 01-04-2026, in the seven parts the site serves (Appendix I is in parts 6 and 7) |
| `form-3ca.txt`, `form-3cb.txt`, `form-3cd.txt` | the tax-audit report forms under rule 6G |
| `form-3ca-3cd-efiling-schema-v2.5.json`, `form-3cb-3cd-efiling-schema-v2.5.json`, `form-3ca-3cd-efiling-schema-change-document-v2.5.txt`, `form-3cb-3cd-efiling-schema-change-document-v2.5.txt` | added 14-12-2026 (IST), fetched by Claude from `www.incometax.gov.in` (Downloads, Income Tax Forms, the common offline utility for Form 3CA-3CD and 3CB-3CD): the e-filing JSON schema of the tax-audit report, version 2.5 of 31-03-2026, and its change documents; recorded in `SHA256SUMS-2026-12-14.txt` (POST-C-094) |
| `income-tax-rules-2026-form-*.txt`, `income-tax-rules-2026-rule-215.txt` | Rule 215 and Forms 26, 121, 123, 124 and 141 of the Income-tax Rules 2026 (the whole Rules were added on 14-12-2026, below) |
| `itr2-utilities-rebate-87a-ay-2024-25-and-2025-26.txt` | how the Department's ITR-2 workbooks of both years work the section 87A rebate: formulas and code extracted 26-12-2026, the workbooks themselves not stored (POST-A-871) |
| `itr-utilities-ay-2022-23-and-2023-24.txt` | how the Department's ITR-2 workbooks of AY 2022-23 and AY 2023-24 work the surcharge, and what its ITR-3 and ITR-4 rules of both years say of the standard deduction, Form 10-IE and the presumptive limit: extracted 31-12-2026, the workbooks not stored (POST-A-959) |
| `finance-acts-2020-and-2021-s2-12-cess.txt` | section 2(12) of both Acts, the 4% cess and who is outside it, for tax deducted from a non-resident (POST-A-959) |
| `cii-notification-70-2025.txt`, `cii-notification-85-2026.txt` | the Cost Inflation Index: 376 for 2025-26 (S.O. 2954(E)) and 384 for 2026-27 (S.O. 3889(E)) |

**Added on the night of 6 to 7 December 2026 (IST)**, fetched by the owner from the e-Gazette and the
Income Tax Department's site; `SHA256SUMS-2026-12-07.txt` records each original PDF.

| File | What it is |
|---|---|
| `taxation-and-other-laws-amendment-act-2026-act-21.txt` | the Taxation and Other Laws (Amendment) Act, 2026 (21 of 2026), deemed in force from 01-04-2026: Schedules I, IV and V of the 2025 Act, section 10A of the Payment and Settlement Systems Act, serial 9 and the new 9A of the Finance Act 2026's surcharge tables (POST-C-217, POST-A-654) |
| `notification-157-2026-so-6485e-s393-business-trust.txt` | CBDT Notification 157/2026, S.O. 6485(E) of 30-11-2026: no deduction under section 393(1) Table serial 4(ii) on a business trust's unit income that is a dividend from a special purpose vehicle that exercised the section 200 option (tax year 2026-27) |
| `ita-1961-s206AA.txt` | section 206AA of the 1961 Act as amended: the twenty per cent floor and the two provisos giving five per cent for sections 194-O and 194Q (POST-A-638) |

**Added on 14-12-2026 (IST)**, fetched by the owner from the Income Tax Department's site: the **Income-tax Act 1961 as amended**,
the Department's consolidated PDF, which the owner split into parts of 100 pages to upload; each part is extracted to text with
`pdftotext -layout` and `SHA256SUMS-2026-12-14.txt` records each original part. The parts follow the PDF's own page order, which
opens with one page of section 139 and then runs from section 1.

| Files | What they are |
|---|---|
| `ita-1961-pages-0001-0100.txt` | pages 1 to 100: sections 1 to 31 (Chapters I to IV, the definitions in section 2, salaries, house property) |
| `ita-1961-pages-0101-0200.txt` | pages 101 to 200: sections 32 to 47A (depreciation, 43B, the presumptive sections 44AD to 44BBB) |
| `ita-1961-pages-0201-0300.txt` | pages 201 to 300: sections 48 to 80EE (capital gains, Chapters V, VI and VI-A to 80EE) |
| `ita-1961-pages-0301-0400.txt` | pages 301 to 400: sections 80EEA to 92CC (the rest of Chapter VI-A including 80JJAA, Chapters VI-B to X) |
| `ita-1961-pages-0401-0500.txt` | pages 401 to 500: sections 92CD to 115TC (Chapters X-A to XII-DA, including 115A) |
| `ita-1961-pages-0501-0600.txt` | pages 501 to 600: sections 115TCA to 140B (Chapters XII-EB to XIII, and Chapter XIV from section 140) |
| `ita-1961-pages-0601-0700.txt` | pages 601 to 700: the rest of Chapter XIV to section 184 (Chapters XIV-A to XVI) |
| `ita-1961-pages-0701-0800.txt` | pages 701 to 800: Chapter XVII from section 185, deduction and collection at source (194Q, 195, 198, 199 and 201 among them) |
| `ita-1961-pages-0801-0900.txt` | pages 801 to 900: sections 221 to 261 (Chapters XIX-AA to XX) |
| `ita-1961-pages-0901-1000.txt` | pages 901 to 1,000: sections 262 onwards (Chapters XX-A to XXI) and the start of the Schedules |
| `ita-1961-pages-1001-1100.txt` | pages 1,001 to 1,100: the First to Fourth Schedules |
| `ita-1961-pages-1101-1117.txt` | pages 1,101 to 1,117: the Fifth to Fourteenth Schedules, the end of the Act |

**Also added on 14-12-2026 (IST)**, sent by the owner from the Income Tax Department's site the same day: the **Income-tax
Rules 2026 as amended** (G.S.R. 198(E) of 20-03-2026, CBDT Notification 22/2026), the Department's consolidated PDF dated
23-10-2026, split by the owner into parts of 100 pages. It carries the corrigendum G.S.R. 286(E) of 16-04-2026 and the Second
to Seventh Amendment Rules 2026 as footnotes beside the text they change. It holds rules 1 to 333 and Appendices I and II;
**the forms (Appendix III) are not in it**, so Form 143's own layout, for one, is still not held. Each part is extracted with
`pdftotext -layout` and `SHA256SUMS-2026-12-14.txt` records each original part.

| Files | What they are |
|---|---|
| `income-tax-rules-2026-pages-001-100.txt` | pages 1 to 100: rules 1 to 84 (definitions, the recognised stock exchange, depreciation under section 33, the salary and perquisite rules) |
| `income-tax-rules-2026-pages-101-200.txt` | pages 101 to 200: rules 85 to 171 (the accountant's reports, safe harbours, valuation) |
| `income-tax-rules-2026-pages-201-300.txt` | pages 201 to 300: rules 172 to 240, deduction and collection at source among them: rule 205 (Form 124), rule 215 (the certificates, Forms 130 to 133), rule 216 (the TAN), rule 218 (when tax deducted or collected is paid) and rule 219 (the quarterly statements, Forms 138, 140, 143 and 144, and their due dates) |
| `income-tax-rules-2026-pages-301-400.txt` | pages 301 to 400: rules 241 to 315 (rule 245, the Annual Information Statement in Form 168; income-tax practitioners; the allowances for Schedule III of the Act) |
| `income-tax-rules-2026-pages-401-424.txt` | pages 401 to 424: rules 316 to 333 (electronic furnishing and payment) and Appendices I and II (the depreciation rates) |

**Also added on 14-12-2026 (IST)**, sent by the owner: the **Finance Act 2023** (No. 8 of 2023, assented 31-03-2023), the
Gazette text, recorded in `SHA256SUMS-2026-12-14.txt`.

| File | What it is |
|---|---|
| `finance-act-2023.txt` | the Finance Act 2023 in full: Chapter II the rates (the First Schedule's Part I for AY 2023-24 and Part III for FY 2023-24), Chapter III the Income-tax Act amendments, and Chapter IV's GST part: sections 137 to 159 amend the CGST Act (sections 10, 16, 17, 23, 30, 37, 39, 44, 52, 54, 56, 62, 109, 110, 114, 117 to 119, 122, 132 and 138, a new 158A, and Schedule III) and the sections after them the IGST Act (POST-A-609 for the income-tax years; the CGST Act above for the rest) |
| `finance-act-2024-interim.txt` | the Finance Act 2024 (No. 8 of 2024, assented 15-02-2024), the interim Act: section 2 applies the Finance Act 2023's rates to the assessment year and financial year from 01-04-2024 with modifications, a few Income-tax Act amendments (206C(1G) among them), and CGST sections 2(61), 20 and a new 122A (sections 11 to 13, from a date to be notified). |
| `finance-no-2-act-2024.txt` | the Finance (No. 2) Act 2024 (No. 15 of 2024, assented 16-08-2024), the full Budget of July 2024: Chapter II the rates for FY 2024-25 (the First Schedule), Chapter III the Income-tax Act amendments (capital gains from 23-07-2024 among them), and Chapter IV's GST part, sections 114 onwards, amending CGST sections 9, 10, 11, 13, 16, 17, 21, 30, 31, 35, 39, 49 to 51, 54, 61 to 66, 70, 73 to 75 (and a new 74A), 104, 107, 109, 112, 122, 127, 128 (and a new 128A), 140 and 171, then the IGST Act (POST-A-609; the CGST Act above) |
| `finance-act-2025.txt` | the Finance Act 2025 (No. 7 of 2025, assented 29-03-2025): Chapter II the rates for FY 2025-26, Chapter III the Income-tax Act amendments, and Chapter IV's GST part, sections 121 onwards, amending CGST sections 2, 12, 13, 17, 20, 34, 38, 39, 107, 112, 122A and 148 and Schedule III, then the IGST Act; Notification 16/2025-Central Tax (listed on CBIC's site, not held) brought clauses (ii) and (iii) of section 121, sections 122 to 124 and 126 to 134 into force, by its own description |

**Added on 15-12-2026 (IST)**, sent by the owner from the Income Tax Department's site (`www.incometaxindia.gov.in`, Acts, then
Finance Acts), each a web print of one part of a Finance Act rather than the Gazette copy, recorded in `SHA256SUMS-2026-12-15.txt`.
Only the parts needed were taken: the rate tables and the sections whose start dates the consolidated Income-tax Act does not carry.

| File | What it is |
|---|---|
| `finance-act-2022-first-schedule.txt` | the First Schedule of the Finance Act 2022: Part I the rates for AY 2022-23 (FY 2021-22), Part II the TDS rates for FY 2022-23, Part III the salary-TDS and advance-tax rates for FY 2022-23, Part IV the agricultural-income rules; it names s.115BBH, which that Act brought in |
| `finance-act-2021-first-schedule.txt` | the First Schedule of the Finance Act 2021: Part I the rates for AY 2021-22 (FY 2020-21), Part II the TDS rates for FY 2021-22, Part III the salary-TDS and advance-tax rates for FY 2021-22, Part IV the agricultural-income rules |
| `finance-act-2022-s59-section-194R.txt` | section 59 of the Finance Act 2022: inserts s.194R (benefit or perquisite of a business or profession, 10%, the Rs 20,000 limit and the Rs 1 crore / Rs 50 lakh proviso) with effect from 01-07-2022 |
| `finance-act-2022-s60-section-194S.txt` | section 60 of the Finance Act 2022: inserts s.194S (transfer of a virtual digital asset, 1%, the Rs 50,000 and Rs 10,000 limits) with effect from 01-07-2022 |
| `finance-act-2021-s13-section-44AB.txt` | section 13 of the Finance Act 2021: in the proviso to s.44AB(a) substitutes "ten crore rupees" for "five crore rupees" and deems a non-account-payee cheque or draft to be cash; it states no date of its own, so the Act's section 1 governs |
| `finance-act-2021-s1-commencement.txt` | section 1 of the Finance Act 2021 (No. 13 of 2021): sections 2 to 88 come into force on 01-04-2021, sections 108 to 123 on notification, save as otherwise provided |
| `finance-act-2022-s1-commencement.txt` | section 1 of the Finance Act 2022 (No. 6 of 2022): sections 2 to 85 come into force on 01-04-2022, sections 100 to 114 on notification, save as otherwise provided |
| `finance-act-2020-s23-section-44AB.txt` | section 23 of a Finance Act taken from the site's 2020 entry (the page does not print the Act's name): inserts the proviso to s.44AB(a) reading "five crore rupees" for "one crore rupees" where cash receipts and cash payments are each within 5%, and "date one month prior to" in Explanation (ii) |
| `finance-act-2020-s1-commencement.txt` | section 1 of the Finance Act 2020 (No. 12 of 2020, the site's "relevant extracts"): sections 2 to 104, which a footnote says is to be read as 106, come into force on 01-04-2020, sections 118 to 131 and 134 on notification, save as otherwise provided |
| `finance-act-2022-s57-section-194-IA.txt` | section 57 of the Finance Act 2022: s.194-IA deducts one per cent of the consideration or the stamp duty value, whichever is higher, the Rs 50 lakh test applies to both, and "stamp duty value" takes s.56's meaning |
| `finance-act-2022-s58-section-194-IB.txt` | section 58 of the Finance Act 2022: omits "or section 206AB" from s.194-IB(4) |
| `finance-act-2022-s62-section-206AB.txt` | section 62 of the Finance Act 2022: s.206AB(1) reaches s.194-IA, s.194-IB and s.194M as well, and s.206AB(3)'s "specified person" is one who did not furnish the return for the one preceding year whose s.139(1) date has passed, with TDS and TCS of Rs 50,000 or more in it |
| `finance-act-2022-s61-section-201.txt` | section 61 of the Finance Act 2022: a further proviso to s.201(1A), interest is paid as the Assessing Officer's order for the default says |
| `finance-act-2022-s63-section-206C.txt` | section 63 of the Finance Act 2022: the same further proviso in s.206C(7) for TCS |
| `finance-act-2022-s64-section-206CCA.txt` | section 64 of the Finance Act 2022: s.206CCA(3)'s non-filer test becomes the one preceding year with TDS and TCS of Rs 50,000 or more, as s.206AB's |
| `cbdt-circular-07-2026.txt` | CBDT Circular No. 07/2026 (F. No. 225/128/2026/ITA-II, 28-09-2026), under s.119 of the 1961 Act read with s.536 of the 2025 Act: the due date of the return for AY 2026-27 for the persons in Sl. No. 2 of the Table in Explanation 2 to s.139(1) (a company, an assessee whose accounts must be audited, and a partner of such a firm, where s.92E does not apply) moves from 31-10-2026 to 21-11-2026, and the s.44AB specified date for the audit report with it, to 21-10-2026; it says nothing of interest or fees. Born digital; the owner downloaded it from the Department's circulars list, which on 15-12-2026 (last updated 29-09-2026) holds seven circulars for 2026, none on salary TDS |
| `cbdt-circular-02-2026.txt` | CBDT Circular No. 2/2026 (F. No. 275/10/2026-IT (8), March 2026; the list says published 25-03-2026), under s.119 of the 1961 Act: the due date for issuing the s.203 TDS certificate (Rule 31) for the quarter ending 31-12-2025 moves to 31-03-2026, and a certificate issued by then is treated as issued in time. A scanned page read by the scanner's own text layer, so its number and day are smudged; the circulars list gives both |

**Added on 16-12-2026 (IST)** for the check of the ITR filing walk-through (POST-C-214); `SHA256SUMS-2026-12-16.txt` records each file.

| File | What it is |
|---|---|
| `cbdt-notification-05-2022-systems-e-verification-30-days.txt` | CBDT (Directorate of Systems) Notification No. 05 of 2022, 29-07-2022, in force from 01-08-2022 under Rule 14 of the CPR Scheme 2011: a return must be e-verified, or its ITR-V sent by Speed Post only to CPC Bengaluru 560500 (the dispatch date counts), within 30 days of transmission; if it is done later, the date of e-verification is the date the return is furnished and all the consequences of late filing follow. Sent by the owner (a phone scan), transcribed by Claude |
| `efiling-third-party-software-utility-developer-manual.txt` | the e-filing portal's manual for the Third Party Software Utility Developer registration (PAN, software product name, assessment year and forms, attested documents; approved by the Department, which then emails the Software Provider Id, a secret key and a number of iterations). The PDF is dated June 2015 and names the old portal address (POST-C-179) |
| `efiling-eri-registration-help.txt` | the e-filing portal's help page for registering as an e-Return Intermediary: the PAN or TAN must already be registered; Type 1 attaches an undertaking and a bank guarantee, Types 2 and 3 also an audit report; the Registrar approves |
| `efiling-eri-api-specification-v1.1.txt` | The e-filing portal's ERI API Specification v1.1 of 17-11-2021 (first released 29-10-2021): the three ERI types, the session models (Type 2 through the API gateway with client ID, secret, ERI user ID and password; Type 3 through the web API on the taxpayer's or Type 1's credentials) and the DSC signature on payloads. The API Specifications page, read on 16-12-2026 (IST), names no newer release. Settles POST-C-092. |
| `efiling-external-agency-onboarding.txt` | Section 3.2 of the e-filing portal's External Agency registration manual: share IP addresses with efilingwebmanager, a UAT on a testing portal, approval by the competent authority, then API-gateway credentials. A category for government departments, approved undertakings and RBI banks, not ERIs; it names no number of IPs. Fetched on 16-12-2026 (IST). |
| `cbdt-notification-210-2007-eri-scheme.txt` | CBDT Notification 210/2007, the Electronic Furnishing of Return of Income Scheme 2007, as issued: an ERI must be a public sector or substantially-public company, a firm of CAs or advocates, a CA or advocate, or a DDO; Class II DSC; security and archival policies; due diligence by the Registrar; two years' validity, extendable by two; one year's retention of each return's data. Downloaded by the owner from incometaxindia.gov.in on 16-12-2026 (IST). Amended by Notification 70/2009, the next row (POST-C-177). |
| `cbdt-notification-70-2009-eri-scheme-amendment.txt` | CBDT Notification 70/2009, substituting para 5 of the 2007 scheme from 27-07-2007: an ERI may also be a company incorporated in India with a net worth of Rs 1 crore or more, a firm of CAs, CSs or advocates, or a CA, CS, advocate or tax return preparer. The only later notification the Department's search returned for 'e-Return Intermediary' on 16-12-2026 (IST). |
| `efiling-tds-compliance-faqs.txt` | the e-filing portal's TDS Compliance FAQs (updated 02-04-2026) on the move to the 2025 Act: the Act is chosen by the earlier of credit or payment; rates and thresholds are unchanged under s.393; a correction statement for an old-Act period may be filed after 01-04-2026, within two years from the end of the tax year in which the original statement was due, in the old Act's forms (FAQs 11, 12, with s.397(3)(f) of the 2025 Act); the RPU and TRACES take both formats (FAQ 10); Form 141 replaces Forms 26QB, 26QC, 26QD and 26QE for events from 01-04-2026 (FAQ 9). Fetched by Claude (POST-C-214) |

**Read on 16-12-2026 (IST) and CITED, not stored**: Protean eGov Technologies is a private company (the CBDT's e-TDS/TCS intermediary), so its pages are recorded here by address and SHA-256 as Claude fetched them, and only the facts the TDS walk-through check (POST-C-214) relies on are stated:

| Page | SHA-256 (size) | What it settles |
|---|---|---|
| tinpan.proteantech.in/downloads/e-tds/eTDS-download-regular.html | c442020bd3cf4044c413198a243ce5e2b7bb0d167e989bf60e268b2a163767c6 (55479) | the statements for TY 2026-27 onwards are Forms 138, 140, 144 and 143 (were 24Q, 26Q, 27Q and 27EQ), each with Form 27A; RPU 1.2 and FVU 1.2 for TY 2026-27 onwards, RPU 6.0 and FVU 9.5 up to FY 2025-26; file formats for 138/140/143/144 dated 22-07-2026 |
| tinpan.proteantech.in/downloads/e-tds/download/Key Features _RPU and FVU version 1.2.pdf | 171feed0dee09215c58996d4c24ccac11ff614a45f85202b7ef4b4398007d05c (174373) | what RPU and FVU 1.2 change for Forms 138, 140, 143 and 144: Form 138 drops surcharge, cess and penalty from the challan details and adds interest and other allocations and a contact number |
| tinpan.proteantech.in/faqs/e-tds/faq-etdsgeneral.html | 55d18ed2dd60739083fcdc33cf9065e9734effa34aeb9aa8c224655c7dd213e3 (66812) | the CBDT appointed the DGIT (Systems) as e-Filing Administrator and Protean as e-TDS/TCS intermediary, which runs TIN Facilitation Centres |
| tinpan.proteantech.in/faqs/e-tds/faq-etdsfurnishing.html | 124638d5299cfb02281b72bdcff7f8ac39e0e1490fb406c4cd7800db2165b192 (100191) | a statement taken at a TIN-FC is filed with Form 27A, which must be the one the FVU generates (from 01-02-2014), and a provisional receipt is issued; upload charges apply |

**Added on 07-12-2026 (IST)**, read by Claude on the e-filing portal (`www.incometax.gov.in`), which answers from this environment; the file records each PDF's address, SHA-256 and size.

| File | What it is |
|---|---|
| `efiling-itr-3-validation-rules-v1.0-ay2025-26.txt`, `efiling-itr-5-…`, `efiling-itr-6-…`, and the same three for `ay2024-25` | the CBDT e-Filing Validation Rules of the two years before AY 2026-27, fetched 28-12-2026 (IST) and compared with that year's: the rows of the manufacturing, trading and profit and loss accounts, the balance sheet and Schedules DPM and DOA carry the same numbers, but for the rows for futures and options (12c and 12d), which AY 2026-27 added (POST-A-609). The schemas themselves are `apps/api/domain/income_tax/schemas/` |
| `efiling-validation-rules-ay2026-27-revised-return-fee.txt` | the CBDT e-Filing Validation Rules for AY 2026-27 (ITR-5 and ITR-6, version 1.0) on the s. 234-I fee: Rs 1,000 or Rs 5,000 on a return under s. 139(5) filed after 31/12/2026 (POST-A-658) |
| `efiling-itr-7-validation-rules-v1.0-ay2026-27.txt` | the CBDT e-Filing Validation Rules for ITR-7, AY 2026-27, version 1.0 of 9 July 2026, fetched 28-12-2026 (IST) from incometax.gov.in: how Part B1 takes a trust's income, what was applied and what is set apart, how Part B3 takes the income where a condition of the exemption is not met, and the limit on anonymous donations (POST-C-104). It names no date of its own for the schema, which is still V0.1 |

**Added on the night of 7 to 8 December 2026 (IST)**, sent by the owner from the Income Tax Department's site;
`SHA256SUMS-2026-12-08.txt` records each original PDF.

| File | What it is |
|---|---|
| `itr-3-ay2026-27-gsr-228e.txt`, `itr-5-ay2026-27-gsr-229e.txt`, `itr-6-ay2026-27-gsr-230e.txt` | the forms ITR-3, ITR-5 and ITR-6 for AY 2026-27 as notified on 30-03-2026 (G.S.R. 228(E) and 230(E) are printed in the English text; 229(E) for ITR-5 is read from the Hindi notes that number the amendments before and after it). The forms only: the instructions to each are still wanted (POST-A-657) |

### `gst-acts/` — India Code
Read on **07-12-2026** (IST) from India Code (indiacode.gov.in), the Legislative Department's repository, from each section's own record there; there is no PDF, so no checksum line. The item ids are in the file.

| File | What it is |
|---|---|
| `cgst-act-2017-sections-25-31.txt` | the CGST Act 2017, section 25 (registration; (4): each registration a distinct person) and section 31 (tax invoice; (3)(d) the receipt voucher for an advance, (3)(e) the refund voucher where no supply is made) (POST-A-608) |

**Added on 14-12-2026 (IST)**, downloaded by the owner from CBIC's tax-information site (`taxinformation.cbic.gov.in`), the
complete-Act PDF; `SHA256SUMS-2026-12-14.txt` records it. **The site's text reads "Last Updated: 28-September-2022"** and carries
the Finance Act 2022's changes in force from 01-10-2022 and nothing later. The Act is brought forward from the GST chapters of the
Finance Acts: 2023 (`income-tax/finance-act-2023.txt`, sections 137 to 159), 2024 (the interim Act's sections 11 to 13 and the Finance (No. 2) Act 2024's sections 114 onwards), 2025 (`income-tax/finance-act-2025.txt`, sections 121 onwards) and 2026
(`income-tax/finance-act-2026-part-2.txt`, sections 153 to 156), and the CGST (Amendment) Act 2023, on online gaming, which CBIC's Amendments tab does not list (its newest entry is of 2020) and which no item here depends on.

| File | What it is |
|---|---|
| `cgst-act-2017-consolidated-to-2022-09-28.txt` | the CGST Act 2017 as amended to 01-10-2022, every section and Schedule, with the amending Acts and notifications as footnotes |

### `labour-codes/` — the Gazette, ESIC
Fetched by the owner from the e-Gazette and ESIC's site on the evening of **05-12-2026**
(IST). `SHA256SUMS-2026-12-05.txt` records each original PDF.

| Files | What they are |
|---|---|
| `commencement-*.txt` | S.O. 5319(E) to 5322(E) of 21-11-2025: the Social Security Code, the Industrial Relations Code, the OSH Code and the Code on Wages come into force |
| `epf-scheme-2026-gazette-473-2026-06-29.txt` | the Employees' Provident Fund Scheme 2026 |
| `social-security-central-rules-gsr-344e-2026-05-08.txt` | the Social Security (Central) Rules 2026 |
| `esic-implementation-of-the-code-2025-11-28.txt`, `esic-wage-definition-s2-88.txt` | ESIC's letters of 28-11-2025 and 11-12-2025 |
| `esic-contribution-page-reviewed-2025-04-04.txt`, `esic-coverage-page-reviewed-2025-04-04.txt` | ESIC's own Contribution and Coverage pages (reviewed 04-04-2025, before the Code came into force), **transcribed on 16-12-2026 from the owner's screenshots**, no file checksum: rates 0.75% and 3.25% from 01-07-2019; an employee on an average daily wage up to Rs 176 pays no contribution while the employer pays its share; payment within 15 days of the last day of the month; contribution periods 1 April to 30 September and 1 October to 31 March, with cash benefit periods 1 January to 30 June and 1 July to 31 December; the coverage wage limit Rs 21,000 a month from 01-01-2017, Rs 25,000 for persons with disability (POST-C-214, POST-B-145) |
| `gratuity-so-1419e-and-1420e-2018-03-29.txt` | the gratuity ceiling of Rs 20 lakh |
| `bonus-calculation-ceiling-so-4710e-2026-08-25.txt`, `bonus-eligibility-so-4711e-2026-08-25.txt` | the bonus notifications under section 26 of the Code on Wages |

**Added on the night of 6 to 7 December 2026 (IST)**, fetched by the owner from the e-Gazette;
`SHA256SUMS-2026-12-07.txt` records each original PDF. The schemes were first read on 19-11-2026
from the same Gazette copies (owner list rows D11d to D11h); these are the copies kept.

| Files | What they are |
|---|---|
| `eps-scheme-2026-gsr-527e-2026-06-29.txt`, `eps-scheme-2026-corrigendum-gsr-704e-2026-08-04.txt` | the Employees' Pension Scheme, 2026 and its corrigendum |
| `eps-scheme-2026-amendment-gsr-847e-2026-09-25.txt`, `eps-scheme-2026-amendment-gsr-890e-2026-10-15.txt` | its two amendments, both in force from 17-09-2026: paragraph 7(1)(iii) (who joins on the new wage ceiling) and the Central Government's 1.16% limited to wages up to Rs 15,000 |
| `eps-contribution-rate-so-3580e-2026-07-01.txt` | S.O. 3580(E): the employer's pension contribution, eight and one-third per cent, from 29-06-2026 |
| `edli-scheme-2026-gsr-526e-2026-06-29.txt`, `edli-scheme-2026-corrigendum-gsr-705e-2026-08-04.txt` | the Employees' Deposit-Linked Insurance Scheme, 2026 and its corrigendum |
| `edli-contribution-rate-so-3581e-2026-07-01.txt` | S.O. 3581(E): the insurance contribution, one-half per cent of wages, from 29-06-2026 |
| `epf-administrative-charges-so-2011e-2018-05-21.txt` | S.O. 2011(E) of 21-05-2018 under paragraphs 30 and 39 of the EPF Scheme 1952, with EPFO's covering letter WSU/44(2)97/4570 of 28-05-2018: the administrative charge from 01-06-2018 is 0.50% of pay, subject to a minimum of Rs 75 a month for a non-functional establishment with no contributory member and Rs 500 a month for other establishments. Added 15-12-2026 (IST), sent by the owner from EPFO's circulars list, the latest of the three administrative-charge circulars there; a scan with no text layer, transcribed by Claude (the English page in full; the Hindi page not), recorded in `SHA256SUMS-2026-12-15.txt` |
| `epfo-revamped-ecr-launch-circular-2025-09-26.txt` | EPFO Circular No. Compliance/ECR Revamp/2025/12997 of 26-09-2025: the revamped ECR from wage month September 2025, return separated from payment, interest under s.7Q mandatory with the contribution, the three return types and the revision conditions, a four-month relaxation, the pension share restricted after 58 unless flagged for deferred pension, and the ECR format unchanged. A scan, transcribed in full by Claude on 15-12-2026 |
| `epfo-revamped-ecr-faqs-2025-10-08.txt` | EPFO's FAQs on the revamped ECR, No. Compliance (V.6)/e-office-704368/2025/13202 of 08-10-2025: 26 questions and five on exempted establishments (arrears are due in the month they are disbursed; the .txt layout is unchanged; a nil month is paid by Direct Challan Entry; the User Manual v3.0 is on epfindia.gov.in/site_en/revamped_ecr.php). A scan, transcribed by Claude on 15-12-2026, in full except question 23 (dos and don'ts), which is summarised and says so |

**Added on 07-12-2026 (IST)** from India Code (indiacode.gov.in), the Legislative Department's repository, read from each section's own record there; there is no PDF, so no checksum line. The item ids are in the file.

| Files | What they are |
|---|---|
| `code-on-wages-2019-bonus-sections.txt` | the Code on Wages, 2019: section 2 (definitions, among them "wages" in clause (y)), 26 (eligibility, the minimum and the maximum bonus, the calculation ceiling), 27 (proportionate reduction), 28 (working days), 29 (disqualification), 32, 33 and 36 (gross profits, available surplus, set on and set off), 39 (time limit for payment) and 69 (repeal of the Payment of Bonus Act 1965 and savings) |
| `mole-faqs-code-on-wages-2026-01.txt` | the Labour Ministry's FAQs on the Code on Wages, January 2026, from labour.gov.in (address, SHA-256 and size in the file): Q4 says allowances above the notified percentage are added back to wages, "increasing the base for PF, gratuity, and bonus" (POST-A-656, POST-A-666) |

**Added on the night of 7 to 8 December 2026 (IST)**, sent by the owner (the Gazette copies of both Codes, and the press
release from pib.gov.in printed to PDF); `SHA256SUMS-2026-12-08.txt` records each original PDF.

| File | What it is |
|---|---|
| `code-on-social-security-2020.txt` | the Code on Social Security, 2020 (36 of 2020), the Gazette of 29-09-2020, in two PDFs (pages 1 to 60, and 61 on). Section 2(88) defines wages; its first proviso adds back the excluded payments of sub-clauses (a) to (i) beyond one-half of all remuneration "or such other per cent. as may be notified". Section 164(2)(b) keeps the EPF, EDLI and Pension schemes and the ESI regulations in force "to the extent they are not inconsistent with the provisions of this Code" for one year from commencement (POST-A-656) |
| `osh-code-2020.txt` | the Occupational Safety, Health and Working Conditions Code, 2020 (37 of 2020), India Code's copy (`2020-37.pdf`, read 29-12-2026), whole. Section 32 is annual leave with wages, section 26 the weekly holiday, section 27 overtime at twice the rate; "worker" is section 2(1)(zzl) and "establishment" section 2(1)(v) |
| `code-on-wages-2019.txt` | the Code on Wages, 2019 (29 of 2019), the Gazette of 08-08-2019, whole |
| `pib-2192463-labour-codes-in-force-2025-11-21.txt` | PIB release 2192463 of 21-11-2025, the Labour Ministry's announcement that the four Codes are in force: it says the existing Acts' rules, notifications and schemes "will continue to remain in force" during the transition, and says nothing of the one-half test |

### `partnership-and-llp/` — India Code
Fetched by Claude on **06-12-2026** (IST) from India Code (`indiacode.gov.in`, the
Legislative Department's repository of central Acts; its old address `indiacode.nic.in`
now only redirects there), as the English PDF attached to each central Act's record, and
extracted to text with `pdftotext -layout`. `SHA256SUMS-2026-12-06.txt` records each
original PDF. The text carries the site's diagonal "India Code" watermark as stray letters
between some lines.

| Files | What they are |
|---|---|
| `indian-partnership-act-1932.txt` | the Indian Partnership Act 1932 (9 of 1932) as on 07-07-2025: s. 2(b) "business", s. 4 "partnership" and "firm", ss. 7, 8, 42 and 43 |
| `limited-liability-partnership-act-2008.txt` | the Limited Liability Partnership Act 2008 (6 of 2009) as on 01-09-2026: s. 2(1)(e) "business", s. 3 (body corporate, perpetual succession), s. 11(1)(a), s. 34(4) audit and s. 75 (a defunct LLP struck off) |

**What it settled (POST-A-636).** Both Acts make a firm and an LLP an arrangement for
carrying on a business, and neither makes it have income under the Income-tax Act's head
"profits and gains of business or profession" in a given year, which is the test of the
31 August row of the ITR due-date table. An LLP continues while not carrying on business
(s. 3(2), and s. 75 provides for striking one off for exactly that). So a firm and an LLP
whose audit is unknown keep 31 July, the earliest date, and are not given a proprietorship's
31 August; `services/compliance_obligation_service.py` says why beside `_CARRIES_ON_BUSINESS`.

### `state-professional-tax/` — Maharashtra, Karnataka and West Bengal
Fetched by the owner from `mahagst.gov.in` on the evening of **05-12-2026** (IST). The
two rate schedules are text. **The Profession Tax (Amendment) Rules 2026 of 28-02-2026
are kept as the PDF**, the one exception to the text-only rule here, because the Marathi
font in it does not extract to text and it has to be read from the page images.

**Added on 17-12-2026 (IST)**, fetched by Claude from India Code's search interface
(`indiacode.gov.in/server/api/...`) for the no-assumption sweep (POST-A-732);
`SHA256SUMS-2026-12-17.txt` records each PDF as served (India Code watermarks its copies).

| File | What it is, and what it settled |
|---|---|
| `karnataka-pt-act-1976-as-amended-to-act-22-of-2026.txt` | the Karnataka Act in English, as amended through Act 22 of 2026. Schedule entry 1: salary or wage of Rs 25,000 a month and above pays Rs 200 a month, except February, which pays Rs 300 (Act 33 of 2025, from 01-04-2025). It confirms the product's Karnataka slab |
| `west-bengal-pt-act-1979-as-enacted.txt` | the West Bengal Act as first enacted (Act 6 of 1979): entry 1 runs from nil at Rs 500 a month to Rs 250 a year above Rs 2,000. It is the only West Bengal text India Code holds; today's slabs come from later amending Acts that are not stored, so the product does not compute West Bengal |

### `gstn-faqs/` — GSTN's tutorial site
Fetched by Claude on **08-12-2026** (IST) from `tutorial.gst.gov.in`, which answers where
`www.gst.gov.in`'s news pages refuse an automated reader. `ims-faqs.txt` is GSTN's
Invoice Management System FAQs (the dashboard, imports of goods and GSTIN amendments);
the GSTR-3B walk-through's IMS step cites it by question (POST-A-598).
`SHA256SUMS-2026-12-08.txt` records the page.

**Added on 14-12-2026 (IST)**, fetched by Claude from the same site; `SHA256SUMS-2026-12-14.txt` records each page.

| File | What it is |
|---|---|
| `unbarring-of-returns-faqs.txt`, `unbarring-of-returns-manual.txt` | the portal's "Application for Unbarring Returns": a return barred three years after its due date (ss. 37, 39, 44 and 52 as amended by the Finance Act 2023) can be unbarred on an application the tax officer approves, and the barred returns are then filed within 30 days of the approval (POST-C-044) |
| `gstr-9-manual.txt` | the portal's GSTR-9 manual: Table 8A is filled from GSTR-2A up to FY 2022-23 and from GSTR-2B from FY 2023-24 (POST-A-063, with advisory 557 below) |

**Added on 16-12-2026 (IST)**, fetched by Claude from the same site for the check of the filing walk-throughs (POST-C-214); `SHA256SUMS-2026-12-16.txt` records each page.

| File | What it is |
|---|---|
| `gstr-1-manual.txt` | the portal's GSTR-1 manual: Prepare Online or Prepare Offline (JSON), Generate Summary, Proceed to File/Summary, File Statement, the declaration and the authorised signatory, FILE WITH DSC or FILE WITH EVC (an OTP to the signatory's email and mobile), the ARN displayed, and a notice by email and SMS to the authorised signatory on filing |
| `gstr-3b-manual.txt` | the portal's GSTR-3B manual. It still says the values auto-populated from GSTR-1/1A can be edited; advisory 606 below made them non-editable from the July 2025 tax period, and the advisory governs |
| `gstr-9-faqs.txt` | the portal's GSTR-9 FAQs: GSTR-9 cannot be filed until every GSTR-1/IFF and GSTR-3B of the year is filed (FAQs 9 and 16), cannot be filed without paying any late fee (36), cannot be revised once filed (46), and further tax is paid after filing through DRC-03 from the cash ledger (37). Its FAQ 3 still describes a CA or Cost Accountant audit for GSTR-9C, which Rule 80(3) no longer requires |
| `taxpayer-advisory-transparency-of-data-access-via-gsp-asp-2025-09-29.txt` | GSTN's advisory of 29-09-2025: an ASP fetches a taxpayer's data through a GSP only on OTP consent, after the taxpayer sets API access to Yes for a duration under My Profile, Manage API Access; active tokens can be viewed and revoked, and access attempts are logged (POST-C-187) |

### `gstn-advisories/` — the GST portal's News and Updates
Fetched by Claude on **14-12-2026** (IST) from `www.gst.gov.in`'s own feed (`/fomessage/newsupdates/<number>`, the address its News and Updates page reads), which answers an automated reader where the page itself is drawn in the browser. One file per advisory, named by its number, subject and date. `SHA256SUMS-2026-12-14.txt` records each advisory as served. The feed held 244 advisories numbered 450 to 693 (June 2023 to December 2026); these nine are the ones a ledger item waits on.

| Advisory | What it settles |
|---|---|
| 540, 607, 633 | the three-year bar on filing GSTR-1, 3B, 4, 5, 5A, 6, 7, 8 and 9. 607 (07-06-2025) says it "will be implemented on the GST portal from July 2025 Tax period"; 633 (29-10-2025, stored 24-12-2026 from the portal's own advisories feed) says the same "from November 2025 Tax period", with a table of the periods barred from 1 December 2025 (GSTR-1 and GSTR-3B of October 2022, GSTR-9 of FY 2020-21). Neither says the other was put off, so the product names both (POST-C-044, POST-A-732) |
| 543 | from 01-04-2025 an e-invoice may not be reported more than 30 days after its date by a taxpayer with AATO of Rs 10 crore or more, and "this restriction would apply to all document types (Invoices/Credit Notes/Debit Notes)" (POST-A-067) |
| 557 | GSTR-9 Table 8A is auto-filled from GSTR-2B from FY 2023-24 (Notifications 12/2024 and 20/2024, the second substituting "ITC as per GSTR-2B (table 3 thereof)"), and from GSTR-2A for FY 2022-23 (POST-A-063) |
| 597 | Table 13 of GSTR-1/1A (documents issued) is mandatory from the May 2025 return period (POST-A-415) |
| 668 | the e-way bill enhancements of the advisories of 9 and 17 June 2026 (the Ship-to GSTIN one among them) were put on hold on 29-07-2026 and the advisories withdrawn (POST-C-067, POST-C-065) |
| 678, 688 | e-invoicing of the recipient's self-invoice under reverse charge (RCMDOM) and of import of services (RCMIMP) from 01-01-2027 (POST-A-711) |
| 687 | from 01-01-2027 an e-way bill number is 14 digits (was 12) and a consolidated e-way bill number 11 (was 10) (POST-A-712) |
| 606 | from the July 2025 tax period (GSTR-3B furnished in August 2025) the liability auto-populated from GSTR-1, GSTR-1A or IFF is non-editable in GSTR-3B, and is corrected through GSTR-1A for the same period before GSTR-3B. **Transcribed on 16-12-2026 from the owner's screenshot** of services.gst.gov.in/services/advisoryandreleases/read/606, because the feed refused an automated reader that day; no file checksum (POST-C-214) |
| 624 | from the October 2025 tax period a recipient may keep four kinds of record Pending in IMS for one tax period only (a month for a monthly filer, a quarter for a quarterly one), counted from the period the supplier communicated it: a credit note or its upward amendment; a downward amendment of a credit note whose original was rejected; a downward amendment of an invoice or debit note whose original was accepted and the GSTR-3B filed; and an e-commerce operator's document downward amendment on the same terms. A recipient may also declare the ITC actually availed and reverse only that. Prospective, for records filed after the rollout. IMS FAQ 11 (gstn-faqs/ims-faqs.txt) still lists the older position. **Transcribed on 16-12-2026 from the owner's screenshot, signed out**; no file checksum (POST-C-214) |
| 535 | **fetched 19-12-2026** (`SHA256SUMS-2026-12-19.txt`): from the January 2025 tax period (tentatively) the liability auto-populated in GSTR-3B from GSTR-1/1A/IFF is restricted from change, and "locking of auto-populated ITC in GSTR-3B, after the roll out of IMS, will be implemented from a later date" by a separate advisory. None of advisories 536 to 694 (read 19-12-2026 and 15-12-2026) locks the ITC, so Table 4 stays editable (POST-A-729, the former POST-C-028) |
| 643 | **fetched 19-12-2026**: the Electronic Credit Reversal and Re-claimed Statement (from the August 2023 period) and the RCM Liability/ITC Statement (from August 2024) gain two checks "shortly": the reclaim in 4(D)(1) may not exceed the reclaim statement's closing balance plus the period's 4(B)(2), and RCM ITC in 4(A)(2) and 4(A)(3) may not exceed 3.1(d) plus the RCM statement's closing balance; a negative closing balance blocks GSTR-3B until reversed (POST-A-729) |
| the PDF 643 links to | **fetched 26-12-2026** (`SHA256SUMS-2026-12-26.txt`), `advisory-pdf-electronic-credit-reversal-and-re-claimed-statement.txt`: what the reclaim statement adds (Table 4(B)(2)) and takes away (4(D)(1)), that it opened with a figure each taxpayer declared to the portal, and that a breach only warned (POST-C-031) |
| 640 | from the November 2025 tax period Table 3.2 of GSTR-3B (inter-state supplies to unregistered persons, composition taxpayers and UIN holders) is non-editable and corrected through GSTR-1A for the same period; GSTR-1A can be filed any time after GSTR-1 until GSTR-3B is filed. **Transcribed on 16-12-2026 from the owner's screenshot, signed out**; no file checksum (POST-C-214) |

### `gst-hsn-sac/` — GSTN's code list
Fetched by Claude on **14-12-2026** (IST) from `tutorial.gst.gov.in/downloads/HSN_SAC.xlsx`, the HSN and SAC master the GST portal publishes. `hsn-master.csv` (sheet HSN_MSTR) and `sac-master.csv` (sheet SAC_MSTR) are its two sheets, code and description, as served; `SHA256SUMS-2026-12-14.txt` records the workbook. It settles what each code names: 998211 is "Legal advisory and representation services concerning criminal law", 998221 "Financial auditing services", 998222 "Accounting and bookkeeping services", 998231 "Corporate tax consulting and preparation services" and 998232 "Individual tax preparation and planning services" (POST-A-606). It is the master behind the IRP's code check (POST-C-068); the IRP's port-code list is not in it.

### `dpdp/` — MeitY

| File | What it is |
|---|---|
| `dpdp-act-2023.txt` | the Digital Personal Data Protection Act 2023 (No. 22 of 2023) as published in the Gazette on 11-08-2023, fetched by Claude on 15-12-2026 from MeitY's copy; recorded in `SHA256SUMS-2026-12-15.txt`. Read for POST-C-197 and POST-C-202: the penalties and s.8(7), under which another law's retention duty prevails. The DPDP Rules 2025 are the next row |
| `dpdp-rules-2025-gsr-846e-2025-11-13.txt` | the Digital Personal Data Protection Rules 2025, G.S.R. 846(E) of 13-11-2025, the Gazette copy in Hindi and English, fetched by Claude on 17-12-2026 (IST) from MeitY's own site and recorded in `SHA256SUMS-2026-12-17.txt`. Rule 1(2) to (4): rules 1, 2 and 17 to 21 in force on publication, rule 4 one year after, and rules 3, 5 to 16, 22 and 23 eighteen months after (13-05-2027). Read for the no-assumption sweep (POST-A-732): it settles the ledger lines that rested on "DPDP Rule 3, 6, 7, 8, 13, 14 or 15" |

### Added to `gst-notifications/` on 15-12-2026

| File | What it is |
|---|---|
| `32-2021-central-tax.txt` | Notification 32/2021-Central Tax of 29-08-2021, fetched by Claude on 15-12-2026 from cbic-gst.gov.in and recorded in `SHA256SUMS-2026-12-15.txt`: it omits every proviso to Rule 26 of the CGST Rules from 01-11-2021, the one requiring a company to sign with a DSC among them (read for POST-C-176 and POST-C-190; the fix is POST-A-728) |

### Added to `gst-notifications/` on 19-12-2026
Downloaded by the owner from CBIC's tax information site (`taxinformation.cbic.gov.in` → GST → Notifications) during the Saturday session of **19-12-2026** (IST), one at a time, with each notification's amendment history checked on the same site; text only, `SHA256SUMS-2026-12-19.txt` in the directory records the original PDFs. A `...-cbic-reference-text.txt` is CBIC's own consolidated text, which CBIC marks as prepared only for ease of reference; the notifications beside it are the law. **CBIC's amendment-history column is not complete**: it omits 78/2020 under 12/2017 and 10/2023 under 13/2020, both of which say in their own words that they amend those notifications.

| File | What it is |
|---|---|
| `02-2019-central-tax-rate.txt` | Notification No. 2/2019-Central Tax (Rate) of 07-03-2019 (in force 01-04-2019): central tax at 3 per cent on first supplies up to an aggregate turnover of Rs 50 lakh by a registered person not eligible for s.10(1) composition, with its conditions and Annexure. The text as issued ("to be published" copy, G.S.R. number blank), downloaded by the owner from CBIC's tax information site and sent on 19-12-2026 (IST); extracted with pdftotext -layout. Later amendments, if any, are not in it. |
| `13-2017-central-tax.txt` | Notification No. 13/2017-Central Tax of 28-06-2017 (in force 01-07-2017): the rates of interest under s.50(1) (18 per cent), s.50(3) (24 per cent), s.54(12) (6 per cent), s.56 (6 per cent) and the proviso to s.56 (9 per cent) of the CGST Act. The text as issued ("to be published" copy, G.S.R. number blank), downloaded by the owner from CBIC's tax information site and sent on 19-12-2026 (IST); extracted with pdftotext -layout. Later amendments are not in it. |
| `31-2020-central-tax.txt` | Notification No. 31/2020-Central Tax of 03-04-2020, amending Notification 13/2017-Central Tax (conditional lower interest for tax periods February to April 2020). |
| `51-2020-central-tax.txt` | Notification No. 51/2020-Central Tax of 24-06-2020, amending Notification 13/2017-Central Tax (lower interest for tax periods February to July 2020). |
| `08-2021-central-tax.txt` | Notification No. 08/2021-Central Tax of 01-05-2021, amending Notification 13/2017-Central Tax (lower interest for March and April 2021). |
| `18-2021-central-tax.txt` | Notification No. 18/2021-Central Tax of 01-06-2021, amending Notification 13/2017-Central Tax (lower interest for tax periods March to May 2021). |
| `13-2017-central-tax-as-amended-to-2022-03-30-cbic-reference-text.txt` | CBIC's reference text of Notification No. 13/2017-Central Tax "as amended up to 30.03.2022" ("prepared only for the purpose of ease of reference"; it is CBIC's consolidation, not the Gazette). Its footnote 1 records the s.50(3) entry as substituted to 18 per cent "by Section 116 of Finance Act, 2022 dated 30.03.2022 read with Sixth Schedule w.e.f. 01.07.2017"; the primary text for that is the Finance Act 2022 itself. |
| `09-2019-central-tax-rate.txt` | Notification No. 9/2019-Central Tax (Rate) of 29-03-2019 (in force 01-04-2019), amending Notification 2/2019-Central Tax (Rate): condition 8 (credit on stock paid back on opting in) and Explanation (iii) (the composition rules apply). |
| `18-2019-central-tax-rate.txt` | Notification No. 18/2019-Central Tax (Rate) of 30-09-2019 (in force 01-10-2019), amending Notification 2/2019-Central Tax (Rate): aerated water (2202 10 10) added to the Annexure of excluded goods. |
| `12-2017-central-tax.txt` | Notification No. 12/2017-Central Tax of 28-06-2017 (in force 01-07-2017), under the first proviso to rule 46 of the CGST Rules: HSN digits on a tax invoice by annual turnover in the preceding financial year (up to Rs 1.5 crore nil; above Rs 1.5 crore up to Rs 5 crore two; above Rs 5 crore four). |
| `78-2020-central-tax.txt` | Notification No. 78/2020-Central Tax of 15-10-2020, under the first proviso to rule 46 of the CGST Rules: substitutes the Table in Notification 12/2017-Central Tax with effect from 01-04-2021 (aggregate turnover in the preceding financial year up to Rs 5 crore four digits; above Rs 5 crore six), with a proviso that a person up to Rs 5 crore may omit the HSN code on a tax invoice for supplies to unregistered persons. |
| `66-2017-central-tax.txt` | Notification No. 66/2017-Central Tax of 15-11-2017, under section 148 of the CGST Act, superseding Notification 40/2017-Central Tax: a registered person who has not opted for the composition levy under section 10 pays central tax on an outward supply of GOODS at the time of supply in section 12(2)(a) (the date of issue of the invoice, or the last date on which it should have been issued), including where section 14 applies. So an advance received for goods is not taxed on receipt. Services are untouched (section 13(2)). |
| `04-2018-central-tax.txt` | Notification No. 4/2018-Central Tax of 23-01-2018, under section 128 of the CGST Act: waives the section 47 late fee for FORM GSTR-1 above Rs 25 a day (central tax), and above Rs 10 a day where there are no outward supplies in the month or quarter. |
| `75-2018-central-tax.txt` | Notification No. 75/2018-Central Tax of 31-12-2018, under section 128 of the CGST Act, amending 4/2018-Central Tax: inserts a proviso waiving the whole GSTR-1 late fee for July 2017 to September 2018 where the return is furnished between 22-12-2018 and 31-03-2019. |
| `74-2019-central-tax.txt` | Notification No. 74/2019-Central Tax of 26-12-2019 (deemed in force from 19-12-2019), under section 128 of the CGST Act, amending 4/2018-Central Tax: inserts a proviso waiving the whole GSTR-1 late fee for July 2017 to November 2019 where the return is furnished between 19-12-2019 and 10-01-2020 (extended to 17-01-2020 by 04/2020). |
| `04-2020-central-tax.txt` | Notification No. 04/2020-Central Tax of 10-01-2020, under section 128 of the CGST Act, amending 4/2018-Central Tax: in the third proviso (inserted by 74/2019) substitutes 17-01-2020 for 10-01-2020. |
| `33-2020-central-tax.txt` | Notification No. 33/2020-Central Tax of 03-04-2020, under section 128 of the CGST Act, amending 4/2018-Central Tax: inserts, after the third proviso, a proviso waiving the GSTR-1 late fee for March, April and May 2020 and the quarter ending 31-03-2020 where furnished by 30-06-2020. Replaced by 53/2020. |
| `53-2020-central-tax.txt` | Notification No. 53/2020-Central Tax of 24-06-2020, under section 128 of the CGST Act, amending 4/2018-Central Tax: substitutes a proviso (its text says the third; CBIC's reference text reads it, with a corrigendum of 25-06-2020 that is not held here, as replacing the proviso 33/2020 inserted) waiving the GSTR-1 late fee for March to June 2020 and the quarters January-March and April-June 2020 where furnished by the dates in its Table. |
| `20-2021-central-tax.txt` | Notification No. 20/2021-Central Tax of 01-06-2021, under section 128 of the CGST Act, amending 4/2018-Central Tax: from the tax period June 2021 (or the quarter ending June 2021) caps the GSTR-1 late fee (central tax) at Rs 250 for a nil return, Rs 1,000 up to Rs 1.5 crore turnover and Rs 2,500 above Rs 1.5 crore up to Rs 5 crore. |
| `04-2018-central-tax-as-amended-to-2021-06-01-cbic-reference-text.txt` | CBIC's reference text of Notification No. 4/2018-Central Tax as amended up to 01-06-2021 (by 75/2018, 74/2019, 04/2020, 53/2020 read with its corrigendum of 25-06-2020, and 20/2021). |
| `76-2018-central-tax.txt` | Notification No. 76/2018-Central Tax of 31-12-2018, under section 128 of the CGST Act, superseding 28/2017, 50/2017 and 64/2017-Central Tax: waives the section 47 late fee for FORM GSTR-3B from July 2017 above Rs 25 a day (central tax), and above Rs 10 a day where the central tax payable in the return is nil; and waives the whole fee for July 2017 to September 2018 where the return is furnished between 22-12-2018 and 31-03-2019. |
| `32-2020-central-tax.txt` | Notification No. 32/2020-Central Tax of 03-04-2020 (in force from 20-03-2020), under section 128 of the CGST Act, amending 76/2018-Central Tax: inserts a proviso and Table waiving the GSTR-3B late fee for February to April 2020 by class of taxpayer where the return is furnished by the dates given (the Table was substituted by 52/2020). |
| `52-2020-central-tax.txt` | Notification No. 52/2020-Central Tax of 24-06-2020, under section 128 of the CGST Act, amending 76/2018-Central Tax: substitutes the February-July 2020 Table (by turnover and the State of the principal place of business), and caps the GSTR-3B late fee for July 2017 to January 2020 at Rs 250 (nil where no central tax is payable) where furnished between 01-07-2020 and 30-09-2020. |
| `57-2020-central-tax.txt` | Notification No. 57/2020-Central Tax of 30-06-2020 (in force from 25-06-2020), under section 128 of the CGST Act, amending 76/2018-Central Tax as amended by 52/2020: caps the GSTR-3B late fee at Rs 250 (nil where no central tax is payable) for the February-July 2020 classes who miss the Table's dates but furnish by 30-09-2020, and for taxpayers above Rs 5 crore for May to July 2020. |
| `09-2021-central-tax.txt` | Notification No. 09/2021-Central Tax of 01-05-2021 (in force from 20-04-2021), under section 128 of the CGST Act, amending 76/2018-Central Tax: waives the GSTR-3B late fee for March and April 2021 (and the January-March 2021 quarter) for a stated number of days from the due date, by class of taxpayer (the Table was substituted by 19/2021). |
| `19-2021-central-tax.txt` | Notification No. 19/2021-Central Tax of 01-06-2021 (in force from 20-05-2021), under section 128 of the CGST Act, amending 76/2018-Central Tax: substitutes the March-May 2021 waiver Table; caps the GSTR-3B late fee for July 2017 to April 2021 at Rs 500 (Rs 250 where no central tax is payable) where furnished between 01-06-2021 and 31-08-2021 (extended to 30-11-2021 by 33/2021); and from the tax period June 2021 caps it at Rs 250 nil, Rs 1,000 up to Rs 1.5 crore and Rs 2,500 above Rs 1.5 crore up to Rs 5 crore (central tax). |
| `33-2021-central-tax.txt` | Notification No. 33/2021-Central Tax of 29-08-2021, under section 128 of the CGST Act, amending 76/2018-Central Tax: substitutes 30-11-2021 for 31-08-2021 as the end of the GSTR-3B amnesty window for July 2017 to April 2021. |
| `76-2018-central-tax-as-amended-to-2021-08-29-cbic-reference-text.txt` | CBIC's reference text of Notification No. 76/2018-Central Tax as amended up to 29-08-2021 (by 32/2020, 52/2020, 57/2020, 09/2021, 19/2021 and 33/2021). |
| `07-2023-central-tax.txt` | Notification No. 07/2023-Central Tax of 31-03-2023, under section 128 of the CGST Act: waives the section 47 late fee on the return under section 44 for FY 2022-23 onwards above Rs 25 a day (aggregate turnover up to Rs 5 crore) or Rs 50 a day (above Rs 5 crore up to Rs 20 crore), each capped at 0.02 per cent of turnover in the State or Union territory (central tax); and caps the fee at Rs 10,000 for any of FY 2017-18 to 2021-22 where the return is furnished between 01-04-2023 and 30-06-2023. |
| `09-2022-central-tax.txt` | Notification No. 09/2022-Central Tax of 05-07-2022, under clause (b) of section 1(2) of the Finance Act 2022: appoints 05-07-2022 as the date on which clause (c) of section 110 and section 111 of that Act come into force. Section 1(2)(b) reaches only sections 100 to 114, so section 116 (and the Sixth Schedule it gives effect to) is outside this notification. |
| `13-2020-central-tax.txt` | Notification No. 13/2020-Central Tax of 21-03-2020 (in force 01-10-2020), under rule 48(4) of the CGST Rules, superseding 70/2019-Central Tax: notifies a registered person, other than those in rule 54(2), (3), (4) and (4A), whose aggregate turnover in a financial year exceeds Rs 100 crore as the class who shall issue e-invoices for supplies to registered persons. |
| `61-2020-central-tax.txt` | Notification No. 61/2020-Central Tax of 30-07-2020, under rule 48(4) of the CGST Rules, amending 13/2020-Central Tax: adds a Special Economic Zone unit to the persons excluded, and substitutes Rs 500 crore for Rs 100 crore. |
| `70-2020-central-tax.txt` | Notification No. 70/2020-Central Tax of 30-09-2020, under rule 48(4) of the CGST Rules, amending 13/2020-Central Tax: the turnover test becomes 'any preceding financial year from 2017-18 onwards' in place of 'a financial year', and supplies 'for exports' are added to supplies to a registered person. |
| `88-2020-central-tax.txt` | Notification No. 88/2020-Central Tax of 10-11-2020, under rule 48(4) of the CGST Rules, amending 13/2020-Central Tax: substitutes Rs 100 crore for Rs 500 crore with effect from 01-01-2021. |
| `05-2021-central-tax.txt` | Notification No. 05/2021-Central Tax of 08-03-2021, under rule 48(4) of the CGST Rules, amending 13/2020-Central Tax: substitutes Rs 50 crore for Rs 100 crore with effect from 01-04-2021. |
| `23-2021-central-tax.txt` | Notification No. 23/2021-Central Tax of 01-06-2021, under rule 48(4) of the CGST Rules, amending 13/2020-Central Tax: adds a government department and a local authority to the persons excluded. |
| `13-2020-central-tax-as-amended-to-2022-08-01-cbic-reference-text.txt` | CBIC's reference text of Notification No. 13/2020-Central Tax as amended up to 01-08-2022 (by 61/2020, 70/2020, 88/2020, 05/2021, 23/2021, 01/2022 and 17/2022): excluded are a government department, a local authority, a Special Economic Zone unit and the persons in rule 54(2), (3), (4) and (4A); the limit is Rs 10 crore in any preceding financial year from 2017-18; supplies to a registered person or for exports. It predates 10/2023-Central Tax (Rs 5 crore from 01-08-2023), which CBIC's amendment history does not list. |
| `84-2020-central-tax.txt` | Notification No. 84/2020-Central Tax of 10-11-2020, under the provisos to section 39(1) and 39(7) of the CGST Act: registered persons (other than those under section 14 of the IGST Act) with aggregate turnover up to Rs 5 crore in the preceding financial year who opt under rule 61A(1) furnish a return every quarter from January 2021 and pay tax every month; a person whose turnover crosses Rs 5 crore during a quarter loses the option from the first month of the next quarter; with the deemed options for October 2020 filers. |
| `01-2017-compensation-cess-rate.txt` | Notification No. 1/2017-Compensation Cess (Rate), New Delhi, 28 June 2017 (G.S.R. 720(E)), under section 8(2) of the GST (Compensation to States) Act: the principal rate Schedule for goods, S. Nos. 1 to 56 as first issued, in force from 1 July 2017. Entries 43 (ambulances), 44 (electric vehicles), 45 (three-wheelers), 46 (cars for persons with disability) and 49 (hydrogen fuel-cell vehicles) are NIL here, and S. No. 56 makes every good not in S. Nos. 1 to 55 NIL. This copy does NOT include the later amendments (3/2017, 5/2017, 1/2018, 2/2018, 2/2019, 1/2021, 2/2021, 1/2023, 2/2023, 3/2023, 2/2025, 3/2025), all held beside it. 6/2017 amends the services table 2/2017, not this Schedule, … |
| `02-2017-compensation-cess-rate.txt` | Notification No. 2/2017-Compensation Cess (Rate), New Delhi, 28 June 2017 (G.S.R. 709(E)), under section 8(1) and (2) of the GST (Compensation to States) Act: the cess on services. Sl. 1 (transfer of the right to use goods) and Sl. 2 (transfer of right in goods without transfer of title) carry the same rate of cess as the supply of similar goods involving transfer of title, so they follow the goods Schedule of 1/2017-Compensation Cess (Rate); Sl. 3, any other supply of services, is Nil. In force from 1 July 2017. |
| `03-2017-compensation-cess-rate.txt` | Notification No. 3/2017-Compensation Cess (Rate), New Delhi, 18 July 2017 (G.S.R. 892(E)): amends 1/2017-Compensation Cess (Rate) by substituting the rates against S. Nos. 10 to 15 (cigarettes); inserts no entry; in force from 18 July 2017. |
| `05-2017-compensation-cess-rate.txt` | Notification No. 5/2017-Compensation Cess (Rate), New Delhi, 11 September 2017: amends 1/2017-Compensation Cess (Rate) by substituting S. Nos. 47 and 48 (hybrid vehicles, with a 15% limb (d)) and replacing S. No. 52 with S. Nos. 52 (17%), 52A (20%) and 52B (22%, SUVs). Its note says the principal was last amended by 3/2017-Compensation Cess (Rate). |
| `06-2017-compensation-cess-rate.txt` | Notification No. 6/2017-Compensation Cess (Rate), New Delhi, 13 October 2017: amends 2/2017-Compensation Cess (Rate) (the SERVICES table, not the goods Schedule) by inserting Sl. 2A, leasing of motor vehicles purchased and leased before 1 July 2017, at 65 per cent of the goods cess, the entry ceasing to apply on and after 1 July 2020. The note to 1/2018-Compensation Cess (Rate) names 6/2017 as the last amendment of the goods notification; this text shows it amends 2/2017. |
| `07-2017-compensation-cess-rate.txt` | Notification No. 7/2017-Compensation Cess (Rate), New Delhi, 13 October 2017: cess on motor vehicles of headings 8702 and 8703 at 65 per cent of the 1/2017 rate where (1) bought and leased before 1 July 2017, or (2) supplied by a registered person who bought them before 1 July 2017 without availing central excise, VAT or other credit; nothing in it applies on or after 1 July 2020. |
| `01-2018-compensation-cess-rate.txt` | Notification No. 1/2018-Compensation Cess (Rate), New Delhi, 25 January 2018 (G.S.R. 93(E)): amends 1/2017-Compensation Cess (Rate) by inserting S. No. 42A (old and used motor vehicles, NIL, unless the supplier availed input tax credit, CENVAT credit or VAT credit on them) and making column (2) of S. No. 43 read 8702 or 8703. Its note says the principal was last amended by 6/2017-Compensation Cess (Rate) of 13 October 2017, which CBIC's amendment-history page for 1/2017 does not list. |
| `02-2018-compensation-cess-rate.txt` | Notification No. 2/2018-Compensation Cess (Rate), New Delhi, 26 July 2018 (G.S.R. 704(E)): amends 1/2017-Compensation Cess (Rate) by inserting S. No. 41A (coal rejects supplied by a coal washery, cess already paid and no credit availed, NIL) and S. No. 42B (fuel cell motor vehicles, NIL); in force from 27 July 2018. |
| `02-2019-compensation-cess-rate.txt` | Notification No. 2/2019-Compensation Cess (Rate), New Delhi, 30 September 2019 (G.S.R. 707(E)): amends 1/2017-Compensation Cess (Rate) by inserting S. No. 4A (caffeinated beverages, 12%), rewording S. No. 42 (motor vehicles for not more than 13 persons, other than S. Nos. 50 and 51), rewording S. No. 46 (small cars for persons with orthopedic physical disability, on a Department of Heavy Industries certificate; still NIL) and changing column (2) of S. Nos. 50 and 51; in force from 1 October 2019. |
| `01-2021-compensation-cess-rate.txt` | Notification No. 1/2021-Compensation Cess (Rate), New Delhi, 30 September 2021 (G.S.R. 710(E)): amends 1/2017-Compensation Cess (Rate) by inserting S. No. 4B (carbonated beverages of fruit drink or with fruit juice, heading 2202, 12%); in force from 1 October 2021. |
| `02-2021-compensation-cess-rate.txt` | Notification No. 2/2021-Compensation Cess (Rate), New Delhi, 28 December 2021 (G.S.R. 901(E)): amends 1/2017-Compensation Cess (Rate) by changing the tariff codes in column (2) of S. Nos. 25, 37, 38 (tobacco) and 54 (aircraft, 8802 or 8806); in force from 1 January 2022. |
| `01-2023-compensation-cess-rate.txt` | Notification No. 1/2023-Compensation Cess (Rate), New Delhi, 28 February 2023: amends 1/2017-Compensation Cess (Rate) by rewording S. No. 41A to coal rejects supplied to or by a coal washery (still NIL); in force from 1 March 2023. Its note says the principal was last amended by 2/2021-Compensation Cess (Rate). |
| `02-2023-compensation-cess-rate.txt` | Notification No. 2/2023-Compensation Cess (Rate), New Delhi, 31 March 2023: amends 1/2017-Compensation Cess (Rate) by moving S. Nos. 1, 5, 6, 7, 19 to 24 and 26 to 36 (pan masala and tobacco) to a rate per unit on the retail sale price ("R"), inserting S. Nos. 24A, 36A and 36B, changing the tariff codes of S. Nos. 25, 37 and 38, and adding Explanation clause (4) and an illustration; in force from 1 April 2023. Its note says the principal was last amended by 1/2023. With it every amendment in the chain from 3/2017 to 3/2025 is held, and every entry any of them inserted is either named in 2/2025 or 3/2025 or was NIL when inserted (41A, 42A, 42B). |
| `03-2023-compensation-cess-rate.txt` | Notification No. 3/2023-Compensation Cess (Rate), New Delhi, 26 July 2023: amends 1/2017-Compensation Cess (Rate) to implement the 50th GST Council's decisions: limits S. Nos. 1, 5, 6, 7, 19 to 24, 26 to 36 to goods with a declared retail sale price and inserts S. Nos. 1A, 5A, 6A, 7A, 19A to 23A, 26A to 35A and 36C to 36E for the same goods without one, substitutes S. Nos. 24A to 24C, 36A and 36B, and rewords S. No. 52B (utility vehicles); in force from 27 July 2023. Its note says the principal was last amended by 2/2023-Compensation Cess (Rate) of 31 March 2023, which is not held. |
| `01-2025-compensation-cess-rate.txt` | Notification No. 01/2025-Compensation Cess (Rate), New Delhi, 16 January 2025, under section 11(1) of the CGST Act and section 6(1) of the IGST Act read with section 11 of the GST (Compensation to States) Act: exempts the intra-State and inter-State supply of taxable goods by a registered supplier to a registered recipient for export from so much of the compensation cess as exceeds 0.1 per cent, on nine conditions (tax invoice; export within ninety days of the invoice; the supplier's GSTIN and invoice number on the shipping bill or bill of export; the recipient registered with an Export Promotion Council or Commodity Board; and the rest), the supplier losing the exemption if the goods are … |
| `03-2025-compensation-cess-rate.txt` | Notification No. 03/2025-Compensation Cess (Rate), New Delhi, 31 December 2025, under section 8(2) of the GST (Compensation to States) Act: amends the Schedule to Notification 1/2017-Compensation Cess (Rate) by substituting 'Nil' in column (4) against sixty-two entries (S. Nos. 1, 1A, 5 to 38 and their lettered entries), in force from 1 February 2026. Its note records the principal as last amended by 02/2025-Compensation Cess (Rate) of 17-09-2025 (held beside it, in force 22-09-2025, which set 'Nil' against another set of entries). Whether these two between them leave any entry of the 1/2017 Schedule carrying a rate is read only against the Schedule as amended, which is not held. |
| `52-2018-central-tax.txt` | Notification No. 52/2018-Central Tax, New Delhi, 20 September 2018, under section 52(1) of the CGST Act: every electronic commerce operator, not being an agent, shall collect an amount at half per cent of the net value of intra-State taxable supplies made through it by other suppliers where the operator collects the consideration. The owner reports CBIC's amendment-history column for it is empty, although Notification 15/2024-Central Tax (held beside it) substitutes '0.25 per cent' for 'half per cent' from 10-07-2024 and names this notification as its principal; CBIC's history column has omitted amendments before (78/2020 under 12/2017, 10/2023 under 13/2020, 11/2017 under 6/2017). |
| `02-2018-integrated-tax.txt` | Notification No. 02/2018-Integrated Tax, New Delhi, 20 September 2018, under the second proviso to section 20 of the IGST Act read with section 52(1) of the CGST Act: every electronic commerce operator, not being an agent, shall collect an amount at one per cent of the net value of inter-State taxable supplies made through it by other suppliers where the operator collects the consideration. The owner reports CBIC's amendment-history column for it is empty; CBIC's history column has omitted amendments before, so whether a 2024 Integrated Tax notification reduced this rate (as 15/2024-Central Tax reduced the central rate) is not settled by that column. |
| `01-2024-integrated-tax.txt` | Notification No. 01/2024-Integrated Tax, New Delhi, 10 July 2024, under the second proviso to section 20 of the IGST Act read with section 52(1) of the CGST Act: in Notification 02/2018-Integrated Tax (held beside it) 'half per cent.' is substituted for 'one per cent.', in force from its publication in the Official Gazette. With 15/2024-Central Tax this halves the section 52 TCS rate on both the integrated and the central side; the State-tax half rests on each State's own notification, which CBIC does not publish. CBIC's 2024 Integrated Tax list (owner's screenshot) shows this as the year's only notification, subject 'Seeks to amend Notification No. 02/2018-Integrated Tax, dated … |
| `12-2018-union-territory-tax.txt` | Notification No. 12/2018-Union Territory Tax, New Delhi, 28 September 2018, under section 22(1) read with section 21 of the UTGST Act and section 52(1) of the CGST Act: every electronic commerce operator, not being an agent, shall collect an amount at half per cent of the net value of intra-Union Territory (without legislature) taxable supplies made through it by other suppliers where the operator collects the consideration; in force from 1 October 2018. The twin of 52/2018-Central Tax for the Union Territory half. |
| `13-2018-union-territory-tax.txt` | Notification No. 13/2018-Union Territory Tax, New Delhi, 28 September 2018, under section 22(1) read with section 21 of the UTGST Act, section 20 of the IGST Act and section 52(1) of the CGST Act: every electronic commerce operator, not being an agent, shall collect an amount at one per cent of the net value of inter-Union Territory (without legislature) taxable supplies made through it by other suppliers where the operator collects the consideration; in force from 1 October 2018. Its rate is the same as 02/2018-Integrated Tax for inter-State supplies. |
| `01-2024-union-territory-tax.txt` | Notification No. 01/2024-Union Territory Tax, New Delhi, 10 July 2024, under section 22(1) read with section 21 of the UTGST Act and section 52(1) of the CGST Act: in Notification 12/2018-Union Territory Tax (held beside it) '0.25 per cent.' is substituted for 'half per cent.', in force from its publication in the Official Gazette. CBIC's 2024 Union Territory Tax list (owner's screenshot) shows this as the year's only notification; it amends 12/2018 alone, and no 2024 Union Territory Tax notification amends 13/2018-Union Territory Tax. |
| `06-2017-central-tax.txt` | Notification No. 6/2017-Central Tax of 19-06-2017 (in force 22-06-2017), by the Central Board of Excise and Customs under rule 26(1) of the CGST Rules: the modes of verification are (i) Aadhaar-based Electronic Verification Code and (ii) bank-account-based one time password, with verification within two days of furnishing; clause (ii) was substituted by 11/2017-Central Tax. CBIC's listing shows no amendment history for it, though 11/2017 amends it. |
| `11-2017-central-tax.txt` | Notification No. 11/2017-Central Tax of 28-06-2017 (deemed in force 22-06-2017), by the Central Board of Excise and Customs under rule 26(1) of the CGST Rules, amending 6/2017-Central Tax: clause (ii) becomes an EVC generated through net banking login on the common portal, and a new clause (iii) adds an EVC generated on the common portal. |
| `82-2020-central-tax.txt` | Notification No. 82/2020-Central Tax of 10-11-2020, under section 164 of the CGST Act: the Central Goods and Services Tax (Thirteenth Amendment) Rules, 2020. From 01-01-2021 it substitutes rule 59 (GSTR-1, and the invoice furnishing facility for a quarterly filer: registered-recipient supplies up to fifty lakh rupees in each of the first two months, furnished from the 1st to the 13th of the next month), rule 60 (GSTR-2A and the new GSTR-2B) and rule 61 (GSTR-3B: monthly by the 20th; quarterly by the 22nd or the 24th of the month after the quarter by the State of the principal place of business, with PMT-06 for the first two months by the 25th), and inserts rule 61A (opting for quarterly … |
| `83-2020-central-tax.txt` | Notification No. 83/2020-Central Tax of 10-11-2020 (in force 01-01-2021), by the Commissioner under the SECOND proviso to section 37(1) read with section 168 of the CGST Act, superseding 74/2020 and 75/2020-Central Tax: FORM GSTR-1 for each tax period is due by the eleventh day of the following month, and by the thirteenth for a quarterly filer under the proviso to section 39(1). CBIC lists three amendments, each a one-off extension (12/2021 for April 2021, 17/2021 for May 2021 by 15 days, 25/2022 for November 2022 in certain districts of Tamil Nadu). |
| `12-2021-central-tax.txt` | Notification No. 12/2021-Central Tax of 01-05-2021, by the Commissioner under the second proviso to section 37(1) read with section 168 of the CGST Act, amending 83/2020-Central Tax: GSTR-1 for April 2021 of a monthly filer under section 39(1) is due by the twenty-sixth of the following month. |
| `17-2021-central-tax.txt` | Notification No. 17/2021-Central Tax of 01-06-2021, by the Commissioner under the second proviso to section 37(1) read with section 168 of the CGST Act, amending 83/2020-Central Tax: adds May 2021 to the April 2021 extension, so GSTR-1 for May 2021 of a monthly filer is due by the twenty-sixth of June 2021. |
| `25-2022-central-tax.txt` | Notification No. 25/2022-Central Tax of 13-12-2022, by the Commissioner under the proviso to section 37(1) read with section 168 of the CGST Act, amending 83/2020-Central Tax: GSTR-1 for November 2022 of a monthly filer whose principal place of business is in the districts of Chennai, Tiruvallur, Chengalpattu, Kancheepuram, Tiruvannamalai, Ranipet, Vellore, Villupuram, Cuddalore, Thiruvarur, Nagapattinam, Mayiladuthurai and Thanjavur in Tamil Nadu is due by the thirteenth of the following month. |
| `83-2020-central-tax-as-amended-to-2022-12-13-cbic-reference-text.txt` | CBIC's reference text of Notification No. 83/2020-Central Tax as amended to 13-12-2022 ('Text of Amended Notification (As on Date)', the row for 25/2022), with the amendments by 12/2021, 17/2021 and 25/2022 worked in and footnoted. A convenience text, not a notification: where it and the notifications differ, the notifications govern. |
| `85-2020-central-tax.txt` | Notification No. 85/2020-Central Tax of 10-11-2020 (in force 01-01-2021), under section 148 read with section 39(7) of the CGST Act: a quarterly filer under the proviso to section 39(1) may, for the first or second month of the quarter, deposit in the electronic cash ledger 35 per cent of the tax paid in cash in the preceding quarter's return (or the whole of the last month's, if that quarter was filed monthly), with no deposit where the ledger balance covers the liability or the liability is nil; only after a complete tax period has been returned. The text as issued. |
| `16-2024-central-tax.txt` | Notification No. 16/2024-Central Tax of 06-08-2024, under section 1(2)(b) of the Finance Act 2024 (8 of 2024): appoints 01-10-2024 for section 13 (new CGST s.122A, the penalty for not registering machines under a s.148 special procedure) and 01-04-2025 for sections 11 and 12 (the new CGST s.2(61) and s.20: an office that receives input-service invoices, reverse-charge ones included, for distinct persons must register as an Input Service Distributor and distribute the credit). The Finance Act 2024 itself is held at income-tax/finance-act-2024-interim.txt. |
| `26-2022-central-tax.txt` | Notification No. 26/2022-Central Tax, New Delhi, 26 December 2022: the Central Goods and Services Tax (Fifth Amendment) Rules, 2022, made under section 164 of the CGST Act. In force on publication save as otherwise provided (para 5, rule 37(1), from 1 October 2022). It amends rules 8, 9, 12, 37, inserts rule 37A (reversal where the supplier has not furnished GSTR-3B by 30 September after the year; reverse by 30 November; re-avail when the supplier files), adds provisos to rules 46(f) and 46A, inserts rule 59(6)(d), a proviso to rule 87(8), inserts rule 88C (DRC-01B Part A), amends rules 89, 108, 109 (substituted), inserts rule 109C, amends rules 138 and 161, FORM GST REG-01, REG-17, … |
| `30-2021-central-tax.txt` | Notification No. 30/2021-Central Tax of 30-07-2021 (in force 01-08-2021), under section 164 of the CGST Act: the Central Goods and Services Tax (Sixth Amendment) Rules, 2021. It substitutes rule 80 (GSTR-9 by 31 December; GSTR-9A for a composition taxpayer; GSTR-9B for an e-commerce operator; and, above Rs 5 crore aggregate turnover, a SELF-CERTIFIED reconciliation statement in FORM GSTR-9C with the annual return), amends the GSTR-9 instructions for FY 2020-21, and amends FORM GSTR-9C: 'Others' rows in Sl. 9 and 11 and Pt. V, Pt. V renamed 'Additional Liability due to non-reconciliation', the auditor's verification replaced by the registered person's own, paragraph 7 of the instructions … |
| `FORM-GSTR-1-cbic-forms-page-copy.txt` | FORM GSTR-1 (details of outward supplies of goods or services) as CBIC's tax information site serves it on its Forms page (GST, then Forms), downloaded by the owner on 19-12-2026, with its printed instructions 1 to 18. Its footnotes stop at Notification 82/2020-Central Tax (instruction 18, HSN digits), and it does NOT show the changes Notification 26/2022-Central Tax made to the form on 26-12-2022 (Table 3 substituted; Tables 4C, 5B, 10A(1) and 10B(1) omitted; Table 7 substituted; Tables 4A, 5A, 9, 9A, 9B, 9C, 10, 11 and 12 reworded; Tables 14, 14A, 15 and 15A inserted), held beside it as 26-2022-central-tax.txt; read the two together, with any later amending notification, for the form as … |
| `FORM-GSTR-1A-cbic-forms-page-copy.txt` | FORM GSTR-1A (amendment of outward supplies of goods or services for the current tax period) as CBIC's tax information site serves it on its Forms page, downloaded by the owner on 19-12-2026, with its instructions. The form was inserted by Notification 12/2024-Central Tax (held). The site refuses this container. Text extracted with pdftotext -layout. |
| `FORM-GSTR-3B-cbic-forms-page-copy.txt` | FORM GSTR-3B as CBIC's tax information site serves it on its Forms page (GST, then Forms), downloaded by the owner on 19-12-2026 (file FORM_GSTR-3B.pdf, 3 pages), with its three printed instructions. WARNING: this copy is patched for Notification 12/2024-Central Tax (Table 6.1 substituted and Table 6.2 omitted, from 11-02-2025 by 09/2025-Central Tax) and for 05/2026-Central Tax (the rule reference, from 01-11-2026), but it does NOT show the changes Notification 14/2022-Central Tax made to the form on 05-07-2022, held beside it as 14-2022-central-tax.txt: Table 3.1.1 (supplies notified under section 9(5)) inserted and 3.1(a) made 'other than those covered in 3.1.1'; Table 4(B)(1) reworded to … |
| `FORM-GSTR-9C-cbic-forms-page-copy.txt` | FORM GSTR-9C as CBIC's tax information site serves it on its Forms page (GST, then Forms), downloaded by the owner on 19-12-2026. WARNING: this copy does NOT show the changes Notification 30/2021-Central Tax made from 01-08-2021: it still carries the auditor's verification and Part B (Certification), which 30/2021 replaced and omitted, although its footnotes cite later notifications (12/2024, 05/2026). Read it only as the base text of the form, with 30-2021-central-tax.txt and the later amending notifications applied; it is not the form as it stands. The site refuses this container. Text extracted with pdftotext -layout. |
| `FORM-GST-ITC-04-cbic-forms-page-copy.txt` | FORM GST ITC-04 (details of goods or capital goods sent to job worker and received back) as CBIC's tax information site serves it on its Forms page (GST, then Forms), downloaded by the owner on 19-12-2026 (file FORM_GST_ITC-04.pdf, 3 pages): the form as substituted by Notification 39/2018-Central Tax of 04-09-2018, its only footnote. Table 4 is goods sent for job work; Table 5 is goods received back or sent out from the job worker's place of business, printed as an unlettered first part (received back from the job worker to whom the goods were sent), then (A) (received back from a job worker other than the one they were sent to) and (B) (sent to a job worker and then supplied from the job … |
| `finance-act-2022-gazette.txt` | The Finance Act, 2022 (No. 6 of 2022), Gazette of India Extraordinary, Part II Section 1, No. 6 of 30 March 2022 (assent 30 March 2022), the whole Act with its nine Schedules. Section 1(2) brings sections 2 to 85 into force on 1 April 2022 and leaves sections 100 to 114 (the CGST amendments, s.111 substituting s.50(3)) to a notified date (Notification 9/2022-Central Tax appointed 5 July 2022 for s.110(c) and s.111). Section 116 is outside that range: it amends Notification G.S.R. 661(E) of 28 June 2017 (13/2017-Central Tax) retrospectively in the manner of the Sixth Schedule, which substitutes 18 for 24 against serial number 2 (sub-section (3) of section 50) with effect from 1 July 2017; … |

### `msmed-act/` — India Code
Fetched by Claude on **08-12-2026** (IST) from India Code (the central Act's own file,
A2006-27.pdf). The Micro, Small and Medium Enterprises Development Act 2006 as amended:
section 2 defines "appointed day" and "Reserve Bank" and does not define "bank rate";
section 16 charges compound interest with monthly rests "at three times of the bank rate
notified by the Reserve Bank" (POST-A-596).

### `rbi-bank-rate/` — Reserve Bank of India
Fetched by Claude on **08-12-2026** (IST) from `rbi.org.in`, Notifications: the RBI's
notice of every change in the Bank Rate from 08-02-2023 to 04-12-2026, one file per
change, named by the day it took effect. Each notice names the one before it, so the
chain is unbroken. `domain/income_tax/msmed_interest.BANK_RATE_HISTORY` is read from
them (POST-A-596). Add the next notice after each Monetary Policy Committee meeting that
changes the rate, then move `BANK_RATE_CHECKED_ON`.

### `rbi-circulars/` — Reserve Bank of India
Fetched by Claude on **19-12-2026** (IST) from `rbi.org.in`, Notifications; `SHA256SUMS-2026-12-19.txt` records each page as served.

| File | What it is |
|---|---|
| `2011-11-04-payment-of-cheques-drafts-pay-orders-validity-three-months.txt` | RBI/2011-12/251, DBOD.AML BC.No.47/14.01.001/2011-12 of 04-11-2011, under s.35A of the Banking Regulation Act 1949: from 01-04-2012 banks should not pay a cheque, draft, pay order or banker's cheque bearing that date or a later one if presented beyond three months from its date. Addressed to scheduled commercial banks (excluding RRBs) and local area banks; RBI's directions to co-operative and regional rural banks are not stored. Read for the post-dated cheque register's stale warning (`domain/banking/pdc.py`; POST-A-729, the former POST-C-161) |

### `gstn-partner/` — GSTN's own site (gstn.org.in)
Saved by the owner from `gstn.org.in`, which refuses this container, on **16-12-2026** (IST); `SHA256SUMS-2026-12-16.txt` records both files.

| File | What it is |
|---|---|
| `gsp-ecosystem-5th-batch-page-2026-12-16.txt` | the GSP 5th Batch Empanelment tab: the batch is concluded (registration closed 25-07-2024; thirteen GSPs selected), the seven-step process, and direct API access to the GST System, the e-way bill system and the IRP for an empanelled GSP; no 6th batch announced (POST-C-178) |
| `gsp-eligibility-batch-5.txt` | GSTN's eligibility criteria for batch 5: Rs 50 lakh average turnover over FY 2020-21 to 2022-23 (relaxed for an MSME), three years' audited accounts, the eleven-test technical demonstration, India-based backend, one lakh transactions a month, privacy policy, IT Act security, the affidavit on financial products and MPLS within 60 days (POST-C-178) |

### `digilocker/` — API Setu's DigiLocker page (apisetu.gov.in)
Fetched by Claude from the documents linked at `https://apisetu.gov.in/digilocker` on **16-12-2026** (IST); `SHA256SUMS-2026-12-16.txt` records both source PDFs.

| File | What it is |
|---|---|
| `requester-terms-of-use-2025-06-02.txt` | DigiLocker's Terms of Use for Requester, updated 02-06-2025: consent-only access, no storing or caching outside the transaction unless a law requires it, a 24-hour breach report, no platform charges today (9), an annual CERT-In empanelled audit (15), no data stored or sent outside India without authorization (18) |
| `partner-onboarding-sop-2024-06-05.txt` | DigiLocker's Partner Organisation Onboarding SOP of 05-06-2024: who may become an issuer or requester (3), the vetting, committee and CEO approval and technical onboarding (4), the registration guidelines (5) and the flow with Aadhaar-OTP entity verification of the CIN, GSTIN, PAN and Udyam number and the STQC audit report (6) |

### `rbi-account-aggregator/` — Reserve Bank of India
Fetched by Claude from `www.rbi.org.in` on **16-12-2026** (IST); `SHA256SUMS-2026-12-16.txt` records the page.

| File | What it is |
|---|---|
| `nbfc-aa-directions-2025.txt` | the Reserve Bank of India (Non-Banking Financial Companies - Account Aggregator) Directions, 2025 (RBI/DoR/2025-26/368, 28-11-2025): definitions including the Financial Information User (8(12)) and the financial sector regulators (8(10)), registration, duties, the consent artefact (15 to 21), use of information (27, 28), joining as an FIU and an FIP (29), data security, and the repeal of the earlier directions (61) |

## How to add to this directory

Extract the PDF to text and commit the text, not the PDF: the text is what is greppable,
diffable and reviewable, and a 147-page Gazette PDF will not upload through most of the
paths a human has to use to get it here. Record **where it came from and on what date**
in the table above. A file with no provenance is worth less than no file, because it
reads as authoritative.

### Added to `accounting-standards/` on 19-12-2026
Fetched by Claude on 19-12-2026 (IST) from India Code: the same Rules PDF as on 06-12-2026 (identical SHA-256), and this
time AS 3 (Cash Flow Statements), AS 15 (Employee Benefits), AS 18 (Related Party Disclosures) and AS 23 (Accounting for
Investments in Associates in Consolidated Financial Statements) are kept, in `as-3-15-18-23-from-the-2021-rules.txt`. They
answer POST-A-743 items (9) and (16) and POST-B-163's AS 15; each is read where its item is built.

### Added to `gst-acts/` on 19-12-2026
The IGST Act, 2017, consolidated "As on 1st September, 2026", whole, fetched by Claude on 19-12-2026 (IST) from India Code
(`igst-act-2017-as-on-2026-09-01.txt`). It answers POST-A-743 item (13): sections 7, 8, 10, 12, 13 and 16.

### Added to `companies-act/` on 19-12-2026
Fetched by Claude on 19-12-2026 (IST) from India Code: section 128 of the Act (POST-A-743 item (11)); rule 3 of the
Companies (Accounts) Rules 2014 with the three notifications that insert and date the edit-log proviso to rule 3(1)
(POST-C-003, POST-A-705; G.S.R. 624(E) of 2022 is missing because India Code's record carries the wrong file, so rule 3 is
not proven current); rule 2(1)(t) of the Specification of Definitions Details Rules as inserted in 2021 and substituted in
2022 (POST-A-734's half that is not MCA's instruction kits); and the XBRL Rules 2015 with their amendments to 2017
(POST-B-256). mca.gov.in still refuses this container, so later amendments were not checked.

### `pmla/` — India Code and the Enforcement Directorate
Fetched by Claude on 19-12-2026 (IST): section 12 of the Prevention of Money-laundering Act, 2002 (India Code, consolidated
as on 27-07-2025); the PML (Maintenance of Records) Rules, 2005 as the Enforcement Directorate and India Code both serve
them, consolidated only to 23-10-2017; and the sixteen amending notifications India Code lists from 12-12-2017 to
17-10-2023. They answer most of POST-A-743 item (11). **Not here:** the Ministry of Finance notification of 03-05-2023 that
brings chartered accountants within the Act; neither site carries it, so it stays on the owner's list.

### Added to `income-tax/` on 19-12-2026
Fetched by Claude on 19-12-2026 (IST). From India Code's Gazette copies: the Finance Act 2018's section 21 (s.54EC, POST-A-743
item (10)); the Finance Act 2021's sections 50 to 58 (the TDS and TCS sections, POST-C-110); and the Finance Act 2020's First
Schedule and sections 73 to 95 (POST-C-136). From the e-filing portal (www.incometax.gov.in, Downloads > Income Tax Returns):
CBDT's e-Filing validation rules and the JSON schemas for ITR-3, ITR-5 and ITR-6, AY 2026-27 (for POST-A-657; the
Department's instruction booklets themselves are on incometaxindia.gov.in, which refuses this container). POST-A-743 item
(28) needed nothing: the first proviso to s.44AB as inserted by the Finance Act 2020 (s.23) and raised by the Finance Act
2021 (s.13) was already stored here.

### Added to `income-tax/` on 19-12-2026, by the owner
Downloaded by the owner on 19-12-2026 (IST) from www.incometaxindia.gov.in (Notifications) and stored as text with the
source on the first lines; `SHA256SUMS-2026-12-19.txt` records each PDF as received. The Director General of Income-tax
(Systems)'s Notification 2/2024 of 31-03-2024 on the time to verify a return (`cbdt-notification-02-2024-systems-e-verification-time-limit.txt`;
POST-B-120, POST-A-068); CBDT Notification 31/2023, S.O. 2276(E) of 24-05-2023, the Rs 25 lakh leave-encashment limit
(`cbdt-notification-31-2023-leave-encashment-25-lakh.txt`; POST-A-743 item (15)); and the cost inflation index chain
(POST-A-743 item (18)): 44/2017 (S.O. 1790(E), the base table), 62/2022 (S.O. 2735(E), FY 2022-23), 21/2023 (S.O. 1692(E),
FY 2023-24 marked provisional), 39/2023 (S.O. 2571(E), the same index without that word) and 44/2024 (S.O. 2103(E), FY
2024-25), as `cii-notification-<number>-<year>.txt`. The years 2018-19 to 2021-22 are not held. The owner's search of the
site's ITR downloads for 2026 found no instruction booklet for ITR-3, ITR-5 or ITR-6: each form's link opens the notified
form already stored here (POST-A-657); and its search of the 2026 notifications found no e-verification notification for
returns under the 2025 Act.

### `it-act/` — CERT-In and India Code
Fetched by Claude on 19-12-2026 (IST): CERT-In's Directions under s.70B(6) of the IT Act of 28-04-2022, its extension of
27-06-2022 and its FAQs of May 2022 (www.cert-in.org.in; POST-A-743 item (17)); and the IT (Reasonable Security Practices
and Procedures and Sensitive Personal Data or Information) Rules, 2011, G.S.R. 313(E), India Code's copy (POST-A-743 item
(37), in the lawyer group).

### Added to `labour-codes/` on 19-12-2026
Fetched by Claude on 19-12-2026 (IST) from labour.gov.in: the Code on Wages (Central) Rules, 2026 (G.S.R. 343(E) of
08-05-2026) and its corrigendum (G.S.R. 629(E) of 15-07-2026); the Ministry's FAQs of 30-12-2025, 16-03-2026 and 25-10-2026;
and S.O. 2442(E) and 2443(E) of 12-05-2026 naming the gratuity competent and appellate authorities. **What they settled:**
the Central Rules carry the bonus provisions (Chapter V and Appendices A to D, for POST-A-666) and nine forms, none of them a
bonus register or return, so nothing replaces Forms C and D (POST-B-162); no notification sets another percentage for the
wage definition's one-half test, which the FAQs answer instead (POST-A-524); and labour.gov.in lists no notification under
s.53 of the Code on Social Security. The four e-Gazette numbers the project cited for gratuity (272371, 272376, 272377,
272378) are career-centre notifications under Chapter XIII, so that citation was wrong (POST-B-163).

### Added to `rbi-circulars/` on 19-12-2026
Fetched by Claude on 19-12-2026 (IST) from www.rbi.org.in: the matching cheque-validity circulars for regional rural banks
(RBI/2011-12/260), State and central co-operative banks (RBI/2011-12/270) and urban co-operative banks (RBI/2011-12/288);
and the press releases of 04-07-2018 and 09-07-2018 recording that FBIL, not RBI, has published the reference rates since
10-07-2018 (POST-B-179).

### `sbi/` — State Bank of India
Fetched by Claude on 19-12-2026 (IST) from sbi.co.in (it redirects to sbi.bank.in): the MCLR historical table, one row per
effective date (`sbi-mclr-historical-data-2026-12-19.txt`). It is the MCLR, not the rate SBI charges on a particular kind of
loan, so it is not the rate "in respect of loans for the same purpose" the perquisite rule asks for (read 22-12-2026).

Fetched by Claude on 22-12-2026 (IST) from sbi.bank.in: SBI's page "Interest Rates for the purpose of computing perquisite
valuation", which is that rate, for 1 April of each year by kind of loan. The parts for 2025 and 2026 are stored
(`interest-rates-perquisite-calculation-2026-12-22.txt`); the home-loan sheets are pictures there and were transcribed by eye.
The page also carries 2022, 2023 and 2024. Used by `domain/payroll/sbi_loan_rates.py` (POST-A-761).

### `protean/` — Protean's TIN site
Fetched by Claude on 19-12-2026 (IST) from tinpan.proteantech.in, Downloads > e-TDS/e-TCS: the regular and correction file
formats for Forms 138, 140, 143 and 144 (tax year 2026-27 on) and for 24Q, 26Q, 27Q and 27EQ (to FY 2025-26), the sample
files, the key-features notes for RPU and FVU 1.2, 6.0 and 9.5, and the Gazette extracts of Forms 138, 143 and 144 (Form
140's is an image only). The spreadsheets are kept as cell dumps; the FVU zips are recorded by checksum and not stored. They
answer POST-C-107 and POST-B-137 and the spreadsheets POST-C-199 asked for. **Not published there:** the CSI file layout and
the consolidated ("Conso") file description (that one comes from TRACES), and Form 138's Q4 format ("expected to be released
soon").

### Added to `gst-offline-utilities/` on 19-12-2026
Fetched by Claude on 19-12-2026 (IST) from tutorial.gst.gov.in: the Returns Offline Tool V3.2.4's release notes and its
"FAQs and User Manual"; the UQC list as found in the hidden master sheet of the GSTR-1 Excel template V2.2 (45 codes) and of
the ITC-04 offline utility v2.15 (43 codes, which differ: GGR for GGK, no LTR or MTS) for POST-A-743 item (27); and the
GSTR-3B Excel utility V5.8's VBA that writes the upload JSON, including Table 5.

### Added to `gstn-faqs/` on 19-12-2026
Fetched by Claude on 19-12-2026 (IST) from tutorial.gst.gov.in: the portal's manuals and FAQs for GSTR-1 (Table 13), ITC-04
and GSTR-3B (POST-A-415, POST-A-432, POST-A-059). The statutory forms with their printed instructions are CBIC's and are not
here.

### Added to `gst-offline-utilities/` on 22-12-2026
From GSTN's ITC-04 offline tool v2.15 (tutorial.gst.gov.in, already recorded on 19-12-2026): its State list, table headings and
instructions (`itc-04-offline-utility-v2.15-states-tables-and-instructions.txt`). The list is 01 to 38 without 28, and 97; it
has no 96. Used by `domain/gst/itc_04.py` (POST-A-432).

### `central-acts/` — general Acts other rules are read by
Fetched by Claude on 25-12-2026 (IST) from India Code (indiacode.gov.in): sections 6, 8 and 24 of the General Clauses Act, 1897
(`general-clauses-act-1897-sections-6-8-24.txt`). **What it settles:** section 8(1) reads a reference in any enactment to a provision
that was repealed and re-enacted "with or without modification" as a reference to the provision re-enacted, "unless a different
intention appears", so the Income-tax Acts' references to section 4(2) and (3) of the Payment of Gratuity Act, 1972 reach section 53
of the Code on Social Security, 2020 (POST-C-132). Section 9 (`general-clauses-act-1897-section-9.txt`, read 26-12-2026) leaves the
first day out of a period "from" a day; the thirty days to verify an income-tax return are counted so (POST-A-908).

### Added to `income-tax/` on 25-12-2026
Section 3 of the Finance Act 2016 and of the Finance Act 2017, as far as each amends section 2(42A) (the twenty-four months of an unlisted
share, and of land or building), taken by Claude from the Acts on India Code (indiacode.gov.in); hashes in `SHA256SUMS-2026-12-25.txt`.
Used by `domain/income_tax/capital_gains_engine.py`.
Also sections 1 and 33 of the Finance Act 2018 (`finance-act-2018-s33-section-112A.txt`): section 112A as it was inserted from
1 April 2019, ten per cent. on long-term capital gains "exceeding one lakh rupees". It is the figure for FY 2023-24 and for a
transfer before 23 July 2024 in `domain/income_tax/statutory_rates.py` (POST-A-721); the consolidated section stored shows only
the amended words.

### Added to `companies-act/`, `accounting-standards/`, `partnership-and-llp/` and `central-acts/` on 25-12-2026
Fetched by Claude on 25-12-2026 (IST) from India Code (indiacode.gov.in) for the company-law sentence pass of the no-assumption
sweep (POST-A-732; `../no-assumption-sweep/sentences-company-law.md`). Each has its line in the `SHA256SUMS-2026-12-25.txt` beside it.
- `companies-act/companies-act-2013-s2-definitions-extract.txt` (section 2, whole) and
  `companies-act/companies-act-2013-ss64-73-129-134-143-185-188.txt` (sections 64, 73 to 74, 129 to 130, 134 to 135, 143 to 144
  and 185 to 188), from the Act as on 01-09-2026.
- `companies-act/companies-act-2013-ss152-155.txt` (sections 152 to 155, the Director Identification Number), from the same file,
  for the DIN refusal (`../no-assumption-sweep/sentences-banking-privacy-assistant.md`).
- `companies-act/auditors-report-order-2020-so-849e.txt`: the Companies (Auditor's Report) Order 2020.
- `companies-act/msme-form-i-order-2019-so-368e.txt`: the Order of 22-01-2019 under section 405 (MSME Form I, by 31 October and
  30 April).
- `companies-act/registration-of-charges-rules-2014-rule-3.txt` (Form CHG-1),
  `companies-act/audit-and-auditors-rules-2014-rule-4.txt` (Form ADT-1) and
  `companies-act/incorporation-fourth-amendment-rules-2018-gsr-1219e.txt` (rule 23A, Form INC-20A). India Code holds two records
  named for that amendment and one carries another notification; the sums file says which was used.
- `accounting-standards/as-5-10-11-26-from-the-2021-rules.txt`: AS 5, AS 10, AS 11 and AS 26 from the same Rules PDF as before
  (identical SHA-256).
- `accounting-standards/as-20-from-the-2021-rules.txt` (added 26-12-2026): AS 20, Earnings Per Share, whole with its illustrations, from the
  same Rules PDF (identical SHA-256).
- `accounting-standards/as-28-from-the-2021-rules.txt` (added 29-12-2026): AS 28, Impairment of Assets, whole with its illustrations, from the same
  Rules PDF (identical SHA-256). What an asset is written down to, how a group shares a loss (paragraphs 87 and 88), and how far one is reversed (101, 107, 108).
- `accounting-standards/as-21-and-as-27-from-the-2021-rules.txt` (added 31-12-2026): AS 21, Consolidated Financial Statements, and AS 27, Financial Reporting of
  Interests in Joint Ventures, whole, from the same Rules PDF (identical SHA-256). AS 21 has no worked example.
- `partnership-and-llp/llp-rules-2009-rules-24-25-as-notified.txt`: rule 3 and rules 24 to 26 of the LLP Rules 2009 as notified
  (a scanned Gazette, so the print is poor; amendments not checked).
- `central-acts/constitution-article-279A-as-on-2026-09-10.txt` (added 26-12-2026, India Code): the GST Council; clause (4)(g) is the list of
  special category States the GST registration limit is read by.
- `central-acts/indian-trusts-act-1882-sections-1-3.txt` and `central-acts/societies-registration-act-1860-sections-1-3.txt`:
  what the client's MCA tab tells a trust and a society. India Code prints State amendments inside the 1860 Act's sections.

### Added to `state-gst/` (new) and `state-professional-tax/` on 25-12-2026
Fetched by the owner on 25-12-2026 (IST) from the Maharashtra GST Department's site (mahagst.gov.in, which refuses this container):
GST > Rules > MGST; GST > Notifications / GR > MGST, years 2018 and 2024; PT and Other Acts > Notifications. Each file's sum is in the
`SHA256SUMS-2026-12-25.txt` beside it. The Marathi headings are in a font that does not extract; the English text of each is complete.
- `state-gst/maharashtra-gst-rules-2017-as-on-2026-07-31.txt`: the whole Rules, "last amended by the notification 20/2025- State Tax
  dated 05.02.2026", the Department's own consolidation (it says it has no legal force). Rule 7, the STATE half of the composition rate:
  half per cent of the turnover in the State (a manufacturer), two and a half per cent (a supplier under paragraph 6(b) of Schedule II),
  half per cent of the turnover of TAXABLE supplies (any other supplier under s.10(1) and (2)) and three per cent (s.10(2A)): the same
  rates and bases as the central Rule 7. POST-A-743 (25).
- `state-gst/maharashtra-52-2018-state-tax.txt` (20-09-2018): an electronic commerce operator collects half per cent under s.52(1) of the
  State Act; `state-gst/maharashtra-15-2024-state-tax.txt` (12-08-2024): "0.25 per cent." in its place, "on the 10th of July 2024".
  The State half of GSTR-8's rate, for Maharashtra. POST-C-042.
- `state-gst/maharashtra-26-2024-state-tax.txt` (9-12-2024): FORM GSTR-3B for October 2024 is due on 21-11-2024 for a monthly filer
  whose principal place of business is in Maharashtra. The STATE half; Notification 26/2024-Central Tax is not stored.
- `state-professional-tax/maharashtra-tax-laws-amendment-act-2024-s5-commencement.txt` (9-8-2024): section 5 of the Maharashtra Tax Laws
  (Amendment) Act, 2024 is in force from 1-9-2024. The site's list calls it an exemption for the central armed police forces; the
  notification itself does not say what section 5 does. The same list, read on the owner's screenshot, holds nothing dated 2025 and for
  2026 only the change to rule 11(3), so no later rate change is notified there than the 1-4-2023 schedule stored on 5-12-2026.

### West Bengal, added to `state-professional-tax/` on 25-12-2026
Fetched by the owner on 25-12-2026 (IST) from the Notifications box of professiontax.wb.gov.in (which resets this container's connection).
- `west-bengal-finance-act-2026.txt` (West Bengal Act XIII of 2026, Kolkata Gazette of 7-8-2026): section 2(2)(a) replaces the slabs of
  section 3(2) of the 1979 Act with a flat "two thousand five hundred rupees per annum", and section 2(2)(b) adds section 3(2A): that rate
  "shall not apply" to the persons for whom the State notifies a different rate in the Schedule, "whether per annum or per month". Section
  2(1) reaches an employee working in any part of the State wherever the employer or the place of payment is. Section 2(4) adds "the
  details of manpower hired and/ or supplied" to the employer's return.
- `west-bengal-1406-ft-2026-08-18.txt`: section 2(1), 2(2)(a) and 2(4) are in force from 1-10-2026. Clause (c) says the new Schedule
  comes into force on dates to be appointed.
- `west-bengal-1607-ft-2026-09-16-new-schedule.txt` (Notification 1607-F.T., Kolkata Gazette of 16-9-2026): the new Schedule under
  section 3(2A). Part A Sl. 1, employees by MONTHLY salary, from 1-10-2026: nil up to Rs 20,000; Rs 100 a month up to 30,000; Rs 140 up
  to 50,000; Rs 170 up to 1,00,000; Rs 208 above. Part B (nil, from 1-10-2026): persons with a physical handicap who are not liable to
  income tax, on a medical certificate; the defence forces; the Border Security Force on active duty. Part A Sl. 2 and 3 and Part C (a
  person's own enrolment, a company's Rs 2,500 among them) apply from FY 2027-28. Checked against the page image. It says nothing of
  a month before October 2026, whose Schedule is still not held, nor of any due date.
- `west-bengal-department-faq-2026-12-25.txt`: the payroll answers of the Department's FAQ, transcribed from the owner's screenshots:
  payment by the 21st of the next month, a yearly return by 30 April. It calls itself general guidance only and is NOT the Rules.
  Not stored, as it settles nothing here: Notification 827-F.T. of 18-6-2013 (enrolment of several branches).
- `west-bengal-pt-act-1979-department-copy-2008.txt` and `west-bengal-pt-rules-1979-department-copy-2008.txt`: the Department's own
  consolidations, both files made on 17-6-2008, so later amendments are NOT in them. Section 2(j): salary is every remuneration received on
  a regular basis, in cash or in kind, with the perquisites and profits in lieu of section 17 of the Income-tax Act 1961; section 2(f): a
  person employed for not more than 180 days in the year is outside the Act; section 4: an employee also taxed at a higher entry, or with
  two employers, may give a certificate and pay the tax himself. Rule 12: each month's tax is paid "within twenty-one days from the expiry
  of each month"; an annual return is due "within one month" from the end of the year. The FAQ above, which is current, gives the same two
  dates and says every employer now files yearly; rule 12 of 2008 had larger employers file quarterly, and the amendment between is not held.
- `west-bengal-pt-schedule-from-2014-04-01.txt` (440-L and 848-F.T. of 2014, with the change of 1-8-2016): an employee's month before
  October 2026: nil up to Rs 10,000, then Rs 110 up to 15,000, Rs 130 up to 25,000, Rs 150 up to 40,000 and Rs 200 above. The file was made on
  22-8-2016, so a change between then and 30-9-2026 would not be in it; the FAQ's Rs 10,000 limit agrees with it.

### Greater Chennai, added to `state-professional-tax/` on 25-12-2026
- `chennai-corporation-press-release-2026-08-04.txt` (R.D. PT C.No/3555/2026, fetched by the owner on 25-12-2026 (IST) from
  chennaicorporation.gov.in): the half-yearly tax by half-yearly GROSS income "w.e.f. II/2024-2025": nil up to Rs 21,000; Rs 180 to
  30,000; Rs 425 to 45,000; Rs 930 to 60,000; Rs 1,025 to 75,000; Rs 1,250 above; and the older column from 1-4-2018 (135, 315, 690,
  1,025, 1,250). Checked against the page image. It cites rule 277(2) of the Tamil Nadu Urban Local Bodies Rules, 2023 (deducted from
  the salaries of August and January) and rule 277(3) (what is deducted in August 2026 is paid by 30-9-2026 with Form 14). It does NOT
  say by when January's deduction is paid; rule 277(3) does (31 March), stored below. It binds employers within the Corporation's limits
  only; every other local body in the State revises its own.

### Added to `gst-notifications/` on 25-12-2026
Downloaded by the owner on 25-12-2026 (IST) from CBIC's tax information site (`taxinformation.cbic.gov.in` → GST → Notifications → Central
Tax), each the text as issued; `SHA256SUMS-2026-12-25.txt` records the originals.
- `26-2024-central-tax.txt` (18-11-2024): FORM GSTR-3B for October 2024 is due on 21-11-2024 for a monthly filer whose principal place of
  business is in Maharashtra or Jharkhand. Maharashtra's own half is `state-gst/maharashtra-26-2024-state-tax.txt`; Jharkhand's is not held.
- `28-2023-central-tax.txt` (31-07-2023): sections 137 to 162 of the Finance Act 2023 (stored), except 149 to 154, are in force from
  1-10-2023, and 149 to 154 from 1-8-2023. Section 139 is among the first: clause (fa) of section 17(5), credit on goods or services for
  corporate social responsibility under section 135 of the Companies Act, is blocked from 1-10-2023.
- `70-2019-central-tax.txt` (13-12-2019): e-invoicing above Rs 100 crore from 1-4-2020. Superseded by 13/2020 (stored) of 21-3-2020, in force
  1-10-2020, which CBIC's own history page describes as "the date for implementation of e-invoicing extended to 01.10.2020" (the owner's
  screenshot, 25-12-2026).
- `34-2023-central-tax.txt` (31-07-2023, in force 1-10-2023): a person selling goods through an operator who collects tax under section 52, at or
  below the registration limit, need not register, on eight conditions, among them a PAN declared on the portal and an enrolment number
  granted there (conditions (iii) to (vii)), no inter-State supply and one State only.
- `10-2019-central-tax.txt` (7-3-2019, in force 1-4-2019): a person who supplies goods only need not register up to Rs 40 lakh in the year,
  except those bound to register under section 24, makers of the goods in its Table (ice cream, pan masala, tobacco), and persons supplying
  within Arunachal Pradesh, Manipur, Meghalaya, Mizoram, Nagaland, Puducherry, Sikkim, Telangana, Tripura or Uttarakhand. CBIC's history page
  lists two amendments and no later one (the owner's screenshot, 25-12-2026).
- `03-2022-central-tax.txt` (31-3-2022, in force 1-4-2022) and `15-2022-central-tax.txt` (13-7-2022, in force 18-7-2022): the two amendments.
  They add makers of fly ash bricks, aggregates and blocks, bricks of fossil meals, building bricks and earthen or roofing tiles to the goods
  left out. Neither moves the Rs 40 lakh or the list of States.
- `10-2019-central-tax-as-amended-to-2022-07-13-cbic-reference-text.txt`: CBIC's own consolidation, "prepared only for the purpose of ease of
  reference". Anybody else's limit is section 22(1) itself (`gst-acts/`, as on 28-09-2022): Rs 20 lakh, and Rs 10 lakh for a supply from a
  special category State. Explanation (iii) takes that list from article 279A(4)(g) of the Constitution (stored since 26-12-2026, below) less
  seven States it names, which leaves Manipur, Mizoram, Nagaland and Tripura; the second proviso lets a notification raise the Rs 10 lakh for
  a State, and whether one has is not checked.
- `65-2017-central-tax.txt` (15-11-2017) and `06-2019-central-tax.txt` (29-1-2019, in force 1-2-2019), from India Code on 26-12-2026: a person
  supplying services through an operator who collects tax under section 52 (not a section 9(5) service) need not register while the year's
  turnover is within Rs 20 lakh, or Rs 10 lakh for the special category States as section 22 reads them.
- `79-2020-central-tax.txt` (15-10-2020), from India Code on 26-12-2026: inserts instruction 2A into FORM GSTR-9 (Tables 4 to 7 take the values
  of the financial year only, and an earlier year's is not to be reported) and substitutes FORM GSTR-2A.
- `17-2024-central-tax.txt` (27-09-2024): the GST sections of the Finance (No. 2) Act 2024 (stored) in force: sections 118, 142, 148 and 150 from
  the day the notification was published, and 114 to 117, 119 to 141, 143 to 147, 149 and 151 to 157 from 1-11-2024. So from 1-11-2024 clause
  (i) of section 17(5) blocks "section 74 in respect of any period up to Financial Year 2023-24" and no longer names sections 129 and 130
  (section 119), and the time of supply of a reverse-charge service whose invoice the recipient issues looks to that invoice's date (section 117).
- `circular-172-04-2022-gst.txt` (06-07-2022): the proviso that closes section 17(5)(b), credit allowed for what a law obliges an employer to
  provide, reaches the whole of clause (b); "leasing" in it means motor vehicles, vessels and aircraft only; perquisites under the contract of
  employment bear no GST; the credit ledger pays output tax only, never reverse-charge tax, interest, fee or penalty.
- `circular-98-17-2019-gst.txt` (23-04-2019), `circular-123-42-2019-gst.txt` (11-11-2019) and `circular-142-12-2020-gst.txt` (09-10-2020), from
  cbic-gst.gov.in on 27-12-2026 for the worked examples they print: the order in which credit is used under rule 88A, and the limits of rule
  36(4) that ended on 01-01-2022. What is held to them is in `../published-examples.md`.
- `circular-167-23-2021-gst.txt` (17-12-2021) and `circular-240-34-2024-gst.txt`, from India Code on 27-12-2026 as annexes of two Maharashtra trade
  circulars, and TRANSCRIBED from the page images because the copies' own text is a poor scan reading. Where an e-commerce operator pays the tax
  under section 9(5): the tax is paid in cash and never from credit, no credit is reversed for those supplies, they stay in the supplier's
  aggregate turnover, and for a restaurant's service it is the operator who issues the invoice. Entry 11 says which rows carried them before the
  returns had rows of their own (Table 3.1.1 of GSTR-3B, 14/2022; Tables 14 and 15 of GSTR-1, 26/2022).

### Fetched by Claude from India Code on 25-12-2026
From `indiacode.gov.in` (its search answered from here), each the PDF the site holds, extracted with pdftotext; the `SHA256SUMS-2026-12-25.txt`
beside each records the original and the item it came from. India Code gives no promise that a later amendment is on it.
- `gst-notifications/31-2019-central-tax.txt` (28-06-2019), paragraph 23: FORM GSTR-4 as the annual return, with its instructions. Table 6 is the
  "tax rate wise details of outward supplies / inward supplies attracting reverse charge during the year", net of advances, notes and
  amendments; Table 7 is the TDS and TCS credit, auto-populated; Table 8 the tax, interest and late fee payable and paid; Table 9 the refund from
  the cash ledger. The amendments of 2024 and 2026 were already stored.
- `gst-notifications/39-2018-central-tax.txt` (04-09-2018): FORM GSTR-9 as first notified. `49-2018-central-tax.txt` (13-09-2018): FORM GSTR-9C as
  first notified, whole. `74-2018-central-tax.txt` (31-12-2018): both forms substituted.
- `gst-notifications/11-2017-central-tax-rate.txt` (28-06-2017): the rates on services as issued, heading 9971 (financial and related services) among
  them. Later amendments of that heading are not checked.
- The annual return's extended dates. FY 2017-18: `removal-of-difficulties-order-01-2018`, `03-2018`, `06-2019`, `08-2019` and `10-2019` take it from
  31-12-2018 to 31-01-2020, and `06-2020-central-tax.txt` to 05-02-2020 or 07-02-2020 by State. FY 2018-19: `08-2019` to 31-03-2020, then `15-2020`,
  `41-2020`, `69-2020` and `80-2020` to 31-12-2020. FY 2019-20: `95-2020` to 28-02-2021 and `04-2021` to 31-03-2021 (both from
  CBIC's site, sent by the owner the same day with the history page, which lists no later change; India Code's file under 04/2021 is a
  different document).
- `gst-acts/gst-compensation-to-states-act-2017.txt` (15 of 2017): section 8 levies the cess, section 9 gives its returns, section 11 applies the
  CGST and IGST Acts to it.
- `labour-codes/esi-general-regulations-1950-india-code.txt`: regulation 31 (contributions within 15 days of the last day of the month they fall
  due in) and regulation 32(2) (the register of employees is kept five years from its last entry). The copy carries amendments that name the
  Insolvency and Bankruptcy Code 2016 and does not say the date it is corrected to.
- `labour-codes/esi-act-1948-india-code.txt` (34 of 1948, as amended to 2010): section 2(9) and 2(22), and section 42(1), which exempts
  a low-paid employee from their own share. `labour-codes/esi-central-rules-1950-india-code.txt`: rule 2(1-B) (the average daily
  wage), rule 50 (the wage limit and the cover to the end of the contribution period) and rule 52 (the exemption); superseded on
  08-05-2026 by G.S.R. 344(E). `labour-codes/epf-act-1952-india-code.txt` (19 of 1952): section 2(b), "basic wages", and section 6. All
  three fetched 26-12-2026.
- `state-professional-tax/maharashtra-pt-rules-1975-india-code.txt`, fetched 26-12-2026: rule 11 (who files monthly and who yearly, and
  by when) and rule 11A (a new employer), before the amendments of 2019 and of 28-02-2026.
- `partnership-and-llp/llp-second-amendment-rules-2022.txt`: LLP Forms 8 and 11 (with fourteen others) as substituted in 2022, field by field.

### Added to `income-tax/` on 25-12-2026, sent by the owner from incometaxindia.gov.in
- `cii-notification-73-2021.txt` (S.O. 2336(E) of 15-06-2021): the cost inflation index for FY 2021-22 is 317, for AY 2022-23 and after. Its note
  names the notification before it, S.O. 1879(E) of 12-06-2020.

### `income-tax/rules-2026-amendments/` — the Income-tax Rules 2026 as amended during 2026
Fetched by Claude on 26-12-2026 (IST) from the e-filing portal (`www.incometax.gov.in`, its Latest News files): the third to the twelfth
amendment (Notifications 97, 120, 121, 134, 137, 139, 155, 156, 161 and 167 of 2026) and the Second Removal of Difficulties Order
(162/2026). `SHA256SUMS-2026-12-26.txt` records the PDFs. The first is 55/2026; the second, G.S.R. 646(E) of 21-07-2026
(94/2026: which funds a non-resident investor may hold), came from the owner the same day. **What they settle:** the copy of the Rules stored on 14-12-2026 carries every change up to the
seventh (rule 281A and Form 173A are in it, and the fifth's additions to rules 215, 218 and 219) and does NOT carry the eighth
(rule 189A), the ninth (rule 288A), the tenth (rule 281B), the eleventh (4-12-2026: rule 75 substituted whole) or the twelfth (rules 281C and
281D). Read against the product: rule 75
still asks a non-resident for Form No. 41 with the certificate of residence, which is what the TDS screens say; what is new is Form No. 41A, for income from
the transfer of an investment made before 1 April 2017 (POST-A-902). The others reach a block return, valuers, a penalty waiver, mergers of
registered non-profits, and exemptions of foreign bodies, none of which the product does.

### `court-judgments/` — two judgments the product rests on
Fetched by Claude on 26-12-2026 (IST) from Indian Kanoon, which publishes the courts' own text: *GE India Technology Centre (P) Ltd v. CIT*
(Supreme Court, 09-09-2010: section 195 reaches only a sum chargeable under the Act, the first question `domain/tds/section_195.py` asks) and
*Om Shankar Metal v. Assistant Commissioner* (Delhi High Court, 09-10-2026: the interest on a rule 37 reversal sent back undecided, which is why
`domain/gst/late_filing.py` shows two figures and chooses neither). The minutes of the 47th and 48th GST Council meetings
(`gstcouncil.gov.in`, read the same day, 26 MB and 21 MB, not stored) record rule 88B, the substituted rule 37(1) and rule 37A, and say nothing of the
day interest starts on either reversal, so that question stays open on every text found.

### 26-12-2026 (IST), brought by the owner, and what the e-filing portal answered
Sums of the files as received: `SHA256SUMS-2026-12-26.txt`, in this folder.
- `income-tax/treaties/singapore.txt` and `united-arab-emirates-synthesised.txt`: the two tax treaties with their protocols (and, for the UAE, the
  Multilateral Instrument), pasted from the Department's pages into Word. The page is a scrolling box, so printing it gives one screen. Rates and
  articles are read out in POST-C-119. Both cover "income-tax including any surcharge thereon", which is what the product's treaty ceiling rests on.
- `pmla/so-2036e-2023-05-03-professionals.txt`: the five activities that bring a practising chartered accountant within the money-laundering Act.
- `income-tax/traces-e-tutorial-download-conso-file.txt`: a statement filed with TRACES is revised using its consolidated file, which exists from FY
  2007-08, only once the statement is processed, zipped under the password TAN_request number.
- `income-tax/cbdt-circular-03-2023-inoperative-pan.txt`: an inoperative PAN bears the higher rate from 1 July 2023.
- `income-tax/challans/`: the portal's FAQs for ITNS 281N and 280N, the 2025 Act's challans: their heads, and what one challan may not mix.
- `income-tax/efiling-form-121-user-manual.txt`: the 26 characters of a Form 121 declaration's number.
- `income-tax/faqs-on-permanent-account-number.txt`: how a PAN is made up; its four digits run from 0001 to 9999.
- `income-tax/cbdt-circular-09-2025-inoperative-pan-relief.txt`: no liability at the higher rate where the PAN is made operative in time.
- `income-tax/finance-bill-2019-interim.txt`, `taxation-laws-amendment-act-46-of-2019.txt`, `taxation-and-other-laws-act-38-of-2020.txt`, `taxation-laws-amendment-act-34-of-2021.txt` and
  `budget-speech-2025-26-tds-on-rent.txt`, fetched by Claude on 27-12-2026 (IST): rent bore no deduction up to Rs 2,40,000 a year until 31-03-2025, and none of the four
  touches the first proviso to section 44AB.
- `income-tax/form-121-faqs-2026-04-23.txt`, brought by the owner on 27-12-2026 (IST): who may give a Form 121. For anybody but a resident of sixty or more, the limit is on the
  AGGREGATE of the incomes it covers; which regime's limit is meant is not said.
- `income-tax/cpc-tds-notification-01-2026-form-121-number.txt`: the number of a Form 121 declaration. The scan's text layer prints the leading D as a
  zero; the page shows D000000001.
- `income-tax/cbdt-circular-17-2014-salary-tds.txt`: paragraph 4.8.1, no cess on salary tax taken at 20% for want of a PAN.
- `pmla/so-2135e-2023-05-09-company-services.txt`: acting for others as a formation agent, director, trustee or nominee, and what is outside it.
- `labour-codes/mole-additional-faqs-on-labour-codes-2026-12-22.txt` and `mole-press-release-pf-wage-ceiling-2026-09-16.txt`, fetched by Claude from
  labour.gov.in: the first cites the Employees' State Insurance (General) Regulations, 2026 (POST-A-905) and EPFO's own FAQs on the Rs 25,000 limit.
- `labour-codes/epfo-faqs-wage-ceiling-25000-2026-09.txt`: EPFO's 48 questions on the Rs 25,000 limit; Q7 works September 2026 in two parts.
- `labour-codes/epf-wage-ceiling-so-5109e-2026-09-17-with-epfo-circular.txt`: the notification itself, with EPFO's circular of 25-09-2026 that sends it on.
- Not stored: ESIC's "Employers Booklet" (made in December 2014: 4.75%, Rs 15,000 and 21 days, all since changed).
- `labour-codes/esi-general-regulations-2026-gazette-690-2026-11-21.txt`: the ESI Regulations in force from 21-11-2026, English text and forms.
- `labour-codes/epfo-circular-2026-10-13-september-2026-due-date.txt`: September 2026's PF return and payment moved to 31 October 2026.
- `e-invoice/irp-tool-format-e-rcm-self-invoice.txt`: the e-invoice portal's bulk tool for a reverse-charge self-invoice from 1 January 2027: its fields, rules and the file it writes.
- `e-invoice/irp-tool-master-codes-2026-02-01.txt`: that tool's port, country, currency, unit and state codes.
- `e-invoice/irp-bulk-schema-and-rules-1.01.txt`: the file the portal's bulk upload takes: its fields, JSON schema, rules and a sample.
- `e-invoice/irp-tool-format-a.txt`: the portal's bulk tool for a sale, a credit note and a debit note: what it refuses a row with, and the file it writes.
- `income-tax/cii-notification-63-2019.txt`, `income-tax/circular-7-2007-refund-of-s195-tds.txt`, `income-tax/tds-cpc-notification-9-2019-form-16-part-b.txt`: the 2019-20 index; when TDS paid on a non-resident comes back to the deductor; Form 16 Part B from TRACES.
- `income-tax/circular-2-2011-refund-of-tds-on-residents.txt`: a refund of excess TDS on residents, for periods up to 31-03-2010 only.
- `income-tax/cii-notification-32-2020.txt`, `income-tax/cii-notification-26-2018.txt`: the index for 2020-21 (301) and 2018-19 (280); with these every year in the table is read.
- `labour-codes/esi-wage-ceiling-so-6339e-2026-11-20.txt`: the Rs 21,000 and Rs 25,000 ESI limits, set under the Code from 21-11-2026.
- `labour-codes/esi-exempted-employee-so-6338e-2026-11-20.txt`: who bears no ESI share of their own from 21-11-2026: a wage within rule 52 of the 1950 Rules.
- `e-invoice/iris-irp-api-integration-page-2026-12-26.txt`: the sixth e-invoice portal's page on connecting a taxpayer's own system.

### `mca-instruction-kits/` — the Ministry of Corporate Affairs' own guides
Downloaded by the owner from mca.gov.in on 26-12-2026 (IST): LLP Form 8 (file last changed May 2024), LLP Form 11 (March 2022), AOC-4 (August 2025) and MGT-7 (August 2025).

### `mca-xbrl/` — the Ministry of Corporate Affairs' XBRL page
Downloaded by the owner from mca.gov.in on 26-12-2026 (IST).
- `mca-xbrl/c-and-i-taxonomy-2016-names.txt`: the names MCA's XBRL taxonomy gives the balance sheet, the profit and loss and the general information (the taxonomy is the ICAI's, so no more of it is kept).
- `mca-xbrl/c-and-i-business-rules-v1.3.txt`: what MCA's tool checks in an XBRL file of an ordinary company's accounts.

### `e-way-bill/` — NIC's e-way bill portal
Downloaded by the owner from ewaybillgst.gov.in on 26-12-2026 (IST).
- `e-way-bill/bulk-generation-tool-2026-10-05.txt` and `vehicle-update-tool-2026-10-05.txt`: what the portal's own two Excel tools refuse a row with, and
  the code by which each writes its file.
- `e-way-bill/bulk-generation-format-1.1.1026.txt` and `vehicle-update-format-1.1.1026.txt`: the portal's own file formats for making e-way bills in
  bulk and for changing the vehicle.

**Added on 27-12-2026 (IST)**, downloaded by the owner from incometaxindia.gov.in; `income-tax/SHA256SUMS-2026-12-27.txt` records the original PDF.
- `income-tax/cbdt-circular-24-2022-salary-tds.txt` (07-12-2022): tax from salaries for 2022-23, with nine worked examples in Annexure I, all in the old regime.
  The old regime's slabs, rebate and cess have not changed since, so the examples check every year the product holds. Two slips of its own: Example 4 adds
  Rs 3,50,000, 2,00,000 and 1,40,000 to Rs 7,40,000, and Example 9 takes Rs 34,800 as two thirds of Rs 6,000.
- `income-tax/cbdt-circular-03-2025-salary-tds.txt` (20-02-2025; a scan, its text layer has small slips, so the page images were read): what the Finance Acts of 2023 and
  2024 changed for tax from salaries in 2024-25. Its new-regime slabs, the rebate to Rs 7,00,000, the old regime's surcharge, the 10, 7.5 and 5 per cent. for a house, and the
  Rs 25,00,000 of leave encashment are each what the product holds. It has no worked example. Paragraph 5 prints section 192(2B) as it stands from 01-10-2024 (POST-A-929).
- `income-tax/budget-speech-2025-26-annexure-personal-tax.txt` (01-02-2025), fetched by Claude from indiabudget.gov.in: the new regime's tax at nine incomes, before and after the
  rates of 2025-26.
- `state-professional-tax/tamil-nadu-urban-local-bodies-rules-2023-profession-tax.txt` (G.O. Ms. No. 45 of 12-04-2023, in force 13-04-2023), brought by the owner:
  rules 274 to 288 with Forms 14 and 15, out of 404 pages. Tax on the average half-yearly income of the PREVIOUS year; deducted from the pay of August and January;
  paid by 30 September and 31 March; 1% a month simple interest when late. Its table is that of 1-4-2018 and binds each town until its council revises it, as Greater
  Chennai did from the second half of 2024-25.
- `e-way-bill/cbic-e-way-bill-faqs-2019-06-18.txt`, fetched by Claude from cbic-gst.gov.in on 27-12-2026 (IST): how a day of validity is counted (made on 14 March, the first
  day ends at the midnight between 15 and 16 March) and that the validity starts at the first Part-B entry. Its 100 km is the figure before 01-01-2021.
- `e-invoice/gstn-e-invoice-faqs-1.3-2020-11-11.txt`, brought by the owner on 27-12-2026 (IST): an IRN is cancelled within 24 hours of reporting, whole and not in part, not while its
  e-way bill is active, and its invoice number can never be used for another IRN. Its turnover figures and its "no time window" for reporting are older than today's rules.
- `labour-codes/epf-contribution-rate-so-3582e-2026-07-01.txt`, brought by the owner on 27-12-2026 (IST): provident fund at twelve per cent. for every establishment but the jute, beedi,
  brick, coir (other than spinning) and guar gum industries and one with an approved insolvency plan, from 21-11-2025, in place of S.O. 320(E) of 1997.

### Professional tax and Labour Welfare Fund of more States, fetched by Claude from India Code on 27-12-2026 (IST)

Each file opens with its India Code number and the PDF's SHA-256. A State's Act on India Code is as current as its last amendment note, which the file's first line names;
a rate that a State notifies apart from its Act is NOT in it.

- `state-professional-tax/`: Chhattisgarh's exemption of everybody from 01-04-2011; Odisha's Repeal Bill of 22-09-2026 (from prsindia.org), which recites the Repeal Ordinance
  of 21-04-2026; Jharkhand's Act, Rules of 2012 and S.O. 31 of 2020; Punjab's State Development Tax Act and Rules of 2018; Tripura's rates of 25-07-2018, their corrigendum
  and the Rules of 1998; Madhya Pradesh's Act and Rules of 1995 with the Schedule of Act 20 of 2018 (transcribed from PRS's copy); the Acts of Telangana, Andhra Pradesh (to Act 42 of 2020), Bihar (2011) and Gujarat (to 2021, maximum rates only); the amending Acts of 2012 of
  Manipur and Nagaland, whose dates of commencement are not held.

### `state-labour-welfare-fund/`: eight States and Chandigarh, fetched by Claude from India Code on 27-12-2026 (IST)

- Karnataka (to 07-01-2026), Maharashtra (to Mah. 25 of 2024), Goa (to February 2026), Andhra Pradesh (to Act 7 of 2015), Telangana, Gujarat,
  the Punjab Act as Haryana amended it to 2019, its extension to Chandigarh (2009), and West Bengal's amending Acts of 2017 and 2023.

### `customs/`: ICEGATE, fetched by Claude on 27-12-2026 (IST)

- `icegate-bill-of-entry-message-format-2.27-extract.txt` (04-09-2026): the parts of the Bill of Entry message that describe an invoice, an item and its duties. Every item
  carries its invoice's serial number and its own, a quantity, a three-letter unit code, the eight-digit tariff item, a description and a unit price; Customs works the duty.
- `jnch-public-notice-57-2024-exchange-rates.txt` (27-06-2024; transcribed from a scan): the customs exchange rate since 4-7-2024. The rate is the one in force on the day the bill of entry
  or shipping bill is presented (Customs Act s.14), published on ICEGATE on the first and third Thursdays and in force from the next midnight; it is no longer notified.

### `customs/`: the Customs Act and the deferred-payment papers, fetched by Claude on 28-12-2026 (IST)

- `customs-act-1962-ss-2-27-28C-28D-47.txt`: India Code's print "As on the 25th August, 2026". It does not carry section 18A or Explanation 2 to section 27(1), which are in
  `../income-tax/finance-act-2025.txt`, sections 93 and 94.
- `notification-134-2016-customs-nt.txt` (the Deferred Payment of Import Duty Rules, 2016) with `notification-28-2017-customs-nt.txt` and `notification-13-2026-customs-nt.txt`
  (the due dates from 1 March 2026). The amendment of 3-8-2023 (G.S.R. 585(E)) is NOT held, so what rule 7 says today was not read.
- `notification-135-2016-customs-nt.txt` and `notification-12-2026-customs-nt.txt`: who may defer (Authorised Economic Operators of Tier Two and Three; eligible manufacturer
  importers until 31 March 2028). `circular-52-2016-customs.txt` explains the procedure.
- `notification-75-2003-customs-nt.txt`: 6% a year on a refund paid late (section 27A). Not checked for a later change. The rate section 47(2) charges on duty paid late is not held.

### `income-tax/`: the e-filing portal's own pages on TDS statements, fetched by Claude on 27-12-2026 (IST)

The Form 138, 140, 143 and 144 user manuals say how each statement is uploaded: the FVU's file in a .zip, under the TAN login, at e-File, Income Tax Forms, File Income Tax Forms. The e-Pay Tax questions say where a TAN user downloads the list of paid challans (the CSI file), before signing in or after. The older manual, "TDS Statement Upload/View", is of 2016 in its own properties and 2020 in its address, and is the only one found for a quarter up to March 2026.

### `income-tax/`: earlier years' rates, read by Claude on 28-12-2026 (IST)

- `individual-rates-fy-2015-16-to-2019-20.txt`: Paragraph A of Parts I and III of the First Schedule to the Finance Acts 2016, 2017 and 2018 and the Finance (No. 2) Act 2019, with their cess and section 87A provisions, and section 53 of the Finance Act 2020 (section 115BAC as first enacted). From India Code's Gazette copies.
- `finance-bill-2022-first-schedule-surcharge.txt`: the surcharge ladder for AY 2022-23 as the Bill prints it. It says thirty-five per cent. above Rs 5 crore, as the Department's copy of the Act does; Part III of the Finance Act 2021 says thirty-seven for the same year's salary. Which was charged is in no text held.
- `finance-bill-2023-memorandum-section-193.txt`: what clause (ix) of the proviso to section 193 excused until 31 March 2023.
- Section 197B (three-fourths of most TDS rates from 14 May 2020 to 31 March 2021) is in `taxation-and-other-laws-act-38-of-2020.txt`, already held.

### `gst-acts/constitution-seventh-schedule-entries-84-92A-51-54.txt`, read by Claude on 28-12-2026 (IST)

The four entries whose duty or tax the Explanations to CGST Rules 42 and 43 take out of the exempt and the total turnover, copied from India Code's print of the Constitution; the
file's head says where it is from and its SHA-256.

### `gst-council/`, read by Claude on 29-12-2026 (IST)

Two of the GST Council's own newsletters (`gstcouncil.gov.in`, the page "GST Council Newsletter", which runs to April 2026). Text only; `SHA256SUMS-2026-12-29.txt`
records the text files, and the PDFs' SHA-256 are `a0cd7387...` (December 2025) and `747cf960...` (April 2026).

| File | What it says that is used |
|---|---|
| `newsletter-2025-12.txt` | page 3: Notification 19/2025-Central Tax (Rate) of 31-12-2025 amends 9/2025 from 1 February 2026: Schedule VII (14%) and its entries go, biris (2403 19 21, 2403 19 29) into Schedule II, pan masala (2106 90 20) and the rest of headings 2401 to 2404 into Schedule III |
| `newsletter-2026-04.txt` | Notification 1/2026-Central Tax (Rate) of 30-04-2026 re-words the entries of heading 2202 in Schedules I and III of 9/2025 |

They describe the two notifications and are not them: the entries they touch carry an open point on the GST rate list (migration 976) until the texts are read. The Council's
own list of Central Tax (Rate) notifications (`gstcouncil.gov.in/cgst-rate-notification`) stops at 8/2025.

### Added to `gst-council/`, read by Claude on 1-1-2027 (IST): both halves of two GST rates, for every State

Text only; `SHA256SUMS-2027-01-01.txt` records the files, and each file's head names the page it is from (and the PDF's SHA-256 where there is one).

| File | What it says that is used |
|---|---|
| `cbec-faqs-on-gst-2017-03-31-composition-rates.txt` | the Board's FAQ, 2nd edition, pages 23 to 25: Q 14, a trader 0.5, a manufacturer 1 and a restaurant 2.5 per cent "under one Act, and same rate would be applicable in the other Act also" (the manufacturer's came down to 0.5 later) |
| `minutes-23rd-meeting-2017-11-10-decision-on-composition.txt` | paragraph 66(i): "a uniform rate of tax at the rate of 1%" for manufacturers and traders, the trader on taxable goods only; no change for restaurants |
| `pib-32nd-meeting-2019-01-10.txt` | paragraph 3: services under composition at "6% (3% CGST +3% SGST)" |
| `pib-53rd-meeting-2024-06-22.txt` | paragraph 5: the e-commerce operator's tax from "0.5% CGST + 0.5% SGST/ UTGST" to "0.25% CGST + 0.25% SGST/UTGST"; the release itself says only the notifications have the force of law |

### The Input Service Distributor and Form GSTR-7, read by Claude on 29-12-2026 (IST)

| File | What it says that is used |
|---|---|
| `gst-notifications/circular-260-06-2026-gst.txt` | CBIC Circular 260/06/2026-GST (26-10-2026), from a third party's copy compared with a second one: credit is available for distribution in the month the distributor finds it prima facie eligible, not when the invoice appears (Sr. 3); the recipients make every reversal under section 17(1), (2) and (4), not the distributor (Sr. 4) nor the registration that passed the credit on (Sr. 7); an invoice under Rule 54(1A) goes in GSTR-1 and is not turnover, nor "Net ITC" in a refund (Sr. 5, 6) |
| `gst-notifications/form-gstr-6-as-on-2019-10-09.txt` | FORM GSTR-6 as printed, with its instructions; Notification 05/2026-Central Tax, stored beside it, takes out Tables 7 and 11 |
| `gstn-faqs/gstr-6-faqs.txt`, `gstr-6-manual.txt`, `gstr-6a-faqs.txt` | the portal's own pages: cess never crosses to another head and a head may go negative while the total stays right (Q18); no electronic credit ledger (Q9), no reverse charge (Q10); a nil return is mandatory (Q2); a unit in an SEZ gets integrated tax only; every ISD credit note names its ISD invoice |
| `gstn-faqs/gstr-7-faqs.txt`, `gstr-7-manual.txt` | Form GSTR-7: due the 10th, Table 3 invoice by invoice from September 2025, central and State tax equal, tables of amendments |

`SHA256SUMS-2026-12-29.txt` in each folder records the text files.

### GST deducted at source (CGST Act section 51), read by Claude on 29-12-2026 (IST)

| File | What it says that is used |
|---|---|
| `gst-notifications/50-2018-central-tax.txt` | section 51 in force from 1 October 2018, and the bodies that deduct under its clause (d): an authority or board with 51 per cent. or more of Government, a society a Government set up, a public sector undertaking |
| `gst-notifications/57-2018-central-tax.txt`, `61-2018-central-tax.txt`, `73-2018-central-tax.txt` | who is left out: Defence authorities outside Annexure A, one public sector undertaking to another, and one person who must deduct to another |
| `gst-notifications/25-2024-central-tax.txt` | from 10 October 2024 any registered person receiving metal scrap of Chapters 72 to 81 from a registered person deducts, and that person is not among those left out above |
| `gst-notifications/22-2021-central-tax.txt` | the late fee of FORM GSTR-7 from June 2021: 25 rupees a day and 1,000 rupees at most, for the central half (Notification 23/2024, stored here, says it again from November 2024 with nothing for a return with no tax) |
| `gstn-faqs/gstr-7a-faqs.txt`, `gstr-7a-manual.txt` | the certificate is the portal's own, made from the filed return, and needs no signature; there is nothing for this product to print |
| `gstn-faqs/registration-as-a-tax-deductor-or-collector-manual.txt`, `registration-as-a-tax-deductor-faqs.txt` | the registration is separate from an ordinary one and may be taken on a TAN |

The proviso to section 39(3), added by the Finance (No. 2) Act 2024 section 124 and in force from 1 November 2024 (Notification 17/2024, stored here), makes a return owed "for every calendar month whether or not any deductions have been
made during the said month". GSTN's questions 8 and 28 (`gstn-faqs/gstr-7-faqs.txt`) still say none is needed; the Act governs, and no late fee falls on a month with no tax in it.

The six notifications and four pages are added to `SHA256SUMS-2026-12-29.txt` in each folder.

### Two texts for two items of Claude's own list, fetched by Claude on 30-12-2026 (IST)

Both items are built (POST-A-959, POST-A-966), each from its text.

| File | What it is for |
|---|---|
| `income-tax/finance-act-2022.txt` | the Finance Act 2022 in full, for the rates of FY 2021-22 that an updated return needs, read 31-12-2026 (POST-A-959): the First Schedule, section 29 (section 115JC's rates) and Chapter III |
| `gst-notifications/form-gstr-5-as-on-2019-04-23.txt` | FORM GSTR-5 and its instructions as on 23-04-2019, for the return of a non-resident taxable person (POST-A-966). Its header names the three later changes, all stored here |
| `gst-notifications/05-2018-central-tax.txt` | Notification 5/2018-Central Tax, from the GST Council's own site: the late fee of a GSTR-5 is Rs 25 a day (central tax), and Rs 10 where its central tax is nil (POST-A-966, fetched 31-12-2026) |

`SHA256SUMS-2026-12-30.txt` in each folder records the original PDF and the text.

### Papers of the States, brought by the owner and fetched by Claude on 02-01-2027 (IST)

`SHA256SUMS-2027-01-02.txt` in each folder records the original file. Each text says at its top whether it is the file's own text or was read from the page pictures, and what it does not settle.

- `state-professional-tax/`: Gujarat from the Surat corporation's answers; Telangana's Rules, Schedule, Form V and help page; Kerala's order of 27-6-2024; Puducherry's G.O.Ms. 24/F3/2017.
- `state-labour-welfare-fund/`: Gujarat's gazette of 15-11-2016; Haryana's page with its yearly limits to January 2026.
- `labour-codes/gujarat-code-on-wages-rules-2021-10-05.txt`: Gujarat's final wage rules. The text layer is poor.
- `e-way-bill/cag-report-12-2025-appendix-i.txt`: the national auditor's table of every State's limit for goods moving inside it. A secondary source: a State's own notification outranks it.

### `state-minimum-wages/`: five States, brought by the owner or fetched by Claude on 02-01-2027 (IST)

Each from the State's own labour site or gazette, fetched 02-01-2027 (IST); the address and the day stand at the top of each text. Haryana from 1-4-2026 with the Labour Commissioner's letter of 5-10-2026; Uttar Pradesh from 1-10-2026 to 31-3-2027 (its second group is "districts with a municipal corporation" and the order names none); Gujarat's allowance for the same half-year over five basic orders; Goa's basic wages of 11-8-2023; Andhra Pradesh's index for the half-year, which has no wage in it; Andhra Pradesh's contract-labour wages to 31-3-2026, lapsed.
