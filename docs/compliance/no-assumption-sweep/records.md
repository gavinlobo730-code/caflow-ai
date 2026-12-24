> First pass of 17-12-2026, made read-only for the no-assumption sweep (POST-A-732); see [README.md](README.md). Every row is re-read from its source before anything changes on it.

# POST-A-732, first list: unconfirmed statements in the design and compliance records

Read-only research of 17-12-2026 (IST), on the repository as it stood that day. Nothing in the repository was changed. This list goes to the owner first.

**Files covered.** `docs/compliance/00` to `10`, `readings-2026-12-15.md` and `README.md` (not `sources/`); all of `docs/design-record/*.md`; the repository's `CLAUDE.md`.

**What was looked for.** Every statement of a statutory figure, rate, threshold, due date, section, rule or notification reading, or a regulator's practice, that is graded `[S]`, `[U]` or `SEPT`, or described as unconfirmed, not read, not verified, reported, commonly said, probably, assumed, said to be or written from memory. Each was checked against the texts now stored under `docs/compliance/sources/` (grep for the section, the figure or a phrase, then the passage read). Where `readings-2026-12-15.md` already gives a verdict, the verdict is cited instead of a second reading.

**Counts.** One row is one point; a point stated in several places is one row that names every place.

| | Rows |
|---|---|
| Total statements listed | 195 |
| Now confirmable from a stored text (fully 46, in part 18) | 64 |
| Contradicted by a stored text (wholly 6; in part 8, where one limb of the row is contradicted and another confirmed or open) | 14 |
| Contradicted only by a source that is not stored (rulings read on 15-12-2026, or a page read and not kept) | 4 |
| OPEN or NOT HELD in the readings, or the text is stored but the point is a reading nobody has done, or the text is stored and was not compared here | 37 |
| No stored source at all | 76 |

The last two rows are the work still to do. (A confirmed row whose record still calls the point `[S]` or unread is a record to correct, not a fact to find.)

**Skipped, and why.** (1) What the AI providers' APIs accept (`design-record/ai.md`: the `openai/gpt-oss` hints, error codes, token counting), Render, Supabase and Cloudflare menu names (`deployment-and-operations.md`), and the many "not verified in a browser" or "could not be read" notes about the product's own screens and reads (`tenancy-and-security.md`, `frontend.md`, `engineering-and-ci.md`, `workflow-and-team.md`). None of these is statutory. (2) `[P]` statements, which are in scope only where they carry one of the words above. (3) The `05` Account Aggregator market facts (bank coverage, vendor counts, prices) are given as a few merged rows: the route is closed and nothing computes from them. (4) `10`'s commercial "NOT READ" prices and times of outside services. (5) Unmarked statements were left out with three exceptions, listed under CLAUDE.md, where a computation or a legal claim rests on a text that is not stored.

---

## The contradictions in one place

| # | Where | What the record says | What the stored text says |
|---|---|---|---|
| X1 | 02:83-94, 02:117, 02:252 (s.9 item 1), 07:148-155, 07:725, 07:761, 08:236, 08:633 | Rule 26: companies (and LLPs) must authenticate by DSC; the EVC question is "the single highest-priority item" | `gst-notifications/cgst-rules-consolidated-to-2022-12-26-part-1.txt` Rule 26 fn.1 (l.1304) and Notification 32/2021-CT para 2(i)(b): "all the provisos shall be omitted" w.e.f. 01-11-2021; LLPs were never named (readings POST-C-176 and 190, FIX) |
| X2 | 02:159-162 | GSTR-3B Tables 3.1 and 3.2 locked from the July 2025 period | `gstn-advisories/advisory-640`: Table 3.2 non-editable "from November-2025 tax period onwards" (3.1 from July 2025 is right, advisory 606) |
| X3 | 02:163-165 | Three-year bar enforced on the portal from the September 2025 period | `gstn-advisories/advisory-607`: "will be implemented on the GST portal from July 2025 Tax period" |
| X4 | 02:186 (and 08:656) | e-invoice for Rs 100-500 crore: GSP route only | `e-invoice/nic-api-onboarding-page.txt` access table: below Rs 500 crore "Through ERP: yes" and "Through 'Direct API Access Users': yes" |
| X5 | 02:216-218, 07:288-294, 08:681-691 | e-way bill: the same Rs 500 crore direct-access line, Rs 100-500 crore GSP-only; API enablement self-service | `e-invoice/eway-bill-api-prerequisites-and-onboarding.txt`: direct API needs "around 10 thousand transactions per month per GSTIN" (no turnover line), shortlisting, a helpdesk email for sandbox, a test summary report and IP whitelisting; the NIC table gives the ERP route below Rs 500 crore (in part) |
| X6 | 02:39 | GSP must hold ISO/IEC 27001 or equivalent | `gstn-partner/gsp-eligibility-batch-5.txt` l.115-127: India backend, 1 lakh transactions, privacy policy, IT Act security; no ISO 27001 (the doc's own note of 16-12-2026 says so; the sentence above it was not corrected) |
| X7 | 03:78-82 | s.400(2) of the 2025 Act makes CBDT circulars on DTAA application binding | `income-tax/income-tax-act-2025.txt` l.23118-23120: s.400(2) "The Board may issue guidelines ... to remove any difficulty"; nothing on treaties |
| X8 | 04:135-139, 07:538-542, 08:790-797, 09 (41) | MCA: "Class 3 mandatory" DSC | `companies-act/registration-offices-and-fees-rules-2014-rules-7-8-8a-10-13.txt` Rule 8(4) l.23: valid only if "of class II or Class III specification" (portal practice may differ; the rule does not say Class 3) (in part) |
| X9 | 05:640-660, 05:698, 05:714, 05:724 | The purpose taxonomy "states in its own text" the licensee class each code is for | the doc's own note of 16-12-2026 (ReBIT and Sahamati pages read, not stored): "Neither page names a licensee class"; not stored, so counted under "not stored" |
| X10 | 06:157-159 | Transfer abroad is permitted unless the Government restricts it "by order" | `dpdp/dpdp-act-2023.txt` s.16(1) l.515-517: "by notification" (readings POST-C-197, small FIX) (in part, wording) |
| X11 | 06:171-173 | Rs 250 crore "where a breach occurs" | the Act's Schedule: the figure is right, the words "where a breach occurs" are not in it (readings POST-C-197) (in part, wording) |
| X12 | 08:701, 08:1289, 08:1496-1505 | ERI: "two types"; the bank guarantee attaches to Type 1, not Type 2, "contrary to the uploaded research" | `income-tax/efiling-eri-registration-help.txt` l.22-28: three types; "For Type 2 and 3 ERI: Undertaking, Bank Guarantee, Audit Report", Type 1 Undertaking and Bank Guarantee. The uploaded research was right |
| X13 | design-record/tax-income-tax.md:18-28 | AMT is disapplied for s.115BAC through s.115JEE; which sub-section of s.115BAC it names "could not be read" | `income-tax/ita-1961-s115JC.txt` l.25-28: it is **s.115JC(5)**: not applicable where "(i) such person has exercised the option referred to in sub-section (5) of section 115BAC ... or (ii) ... computed under sub-section (1A) of section 115BAC"; s.115JEE (pages-0401-0500 l.2252-2261) has no such limb. The effect stands, the citation is wrong |
| X14 | design-record/tax-gst.md:1213-1215 | E-way bill validity: the 20 km slab keys only on over-dimensional cargo | `gst-notifications/cgst-rules-...-part-2.txt` Rule 138(10) l.2196-2212: the 20 km slab is for ODC "or multimodal shipment in which at least one leg involves transport by ship" (the slabs themselves are confirmed) (in part) |
| X15 | 04:667-683, design-record/annual-update-and-statutory-data.md:20-27 | ESI base: whether the Code's s.2(88) wage displaces the ESI Act's for contributions is unconfirmed; the product computes ESI on gross | `labour-codes/esic-wage-definition-s2-88.txt` (ESIC, 11-12-2025): "A new wages definition u/s 2(88) has been defined for purpose under the Code including ESIC", w.e.f. 21-11-2025. The record calls this unconfirmed and the product still uses gross (in part: the circular settles which definition, not how the product must compute) |
| X16 | 03:536-566 (and readings POST-C-112) | s.90(2): the treaty rate is a ceiling with no surcharge or cess, "the mainstream professional position" | not contradicted; NOT HELD (no DTAA text stored). Listed here because `section_195.py` rests on it |

Three more points are contradicted only by rulings read on 15-12-2026 on indiankanoon.org, which are not stored: surcharge and cess on the s.206AA 20% floor (the code adds them; the rulings support not adding them), s.201(1A) months (the code counts calendar months; the rulings support periods from the date of deduction), and s.80GG for a HUF (the code allows individuals only; the rulings support HUFs). See the readings table.

---

## `docs/compliance/02-gst.md`

| # | file:line | the statement | grade or wording | stored source? |
|---|---|---|---|---|
| 1 | 02:22 | No direct-to-GSTN route for returns at any turnover | `[S]` | none |
| 2 | 02:29-32, 02:49-53, 07:186-191, 08:1279 | GSP batch 5 asks only Rs 50 lakh average turnover (07: "neither confirmed nor refuted, treat as [U]") | `[P, unverified]`, `[U]` | confirmed by `gstn-partner/gsp-eligibility-batch-5.txt` l.12, 48 ("Average turnover of at least 50 lakh"); 07's sentence is stale |
| 3 | 02:36-40, 07:178-184, 07:637-641, 08:623-626 | GSP criteria: India backend, 1 lakh GST transactions a month, privacy policy, IT Act, 60% per section and 70% overall, affidavit not to sell financial products; ISO 27001 | `[P/S]`, `[S]` | confirmed by `gsp-eligibility-batch-5.txt` l.80-111, 115-127, 135-136; **ISO 27001 contradicted** (X6) |
| 4 | 02:43-47, 07:193-196, 08:627 | Whether GSP applications are open; GSTN "stopped accepting"; no batch 6 | `[U]`, `[S]` | confirmed in substance by `gstn-partner/gsp-ecosystem-5th-batch-page-2026-12-16.txt` (batch 5 result, 13 selected, nothing later) |
| 5 | 02:56, 07:196, 08:624 | ASP route needs no empanelment, only a contract with a GSP | `[S]` | none |
| 6 | 02:62-63, 07:147, 08:629 | Per-GSTIN API consent: 6 hours to 30 days, OTP, revocable | `[P/S]`, `[S]` | in part: `gstn-faqs/taxpayer-advisory-transparency-of-data-access-via-gsp-asp-2025-09-29.txt` l.12, 28 (consents listed and revocable); the 6 h to 30 d range none |
| 7 | 02:67-70, 07:157-163, 07:632-636 | Since the advisory of 29-09-2025 every OTP consent is mailed and SMSed naming the ASP, with a revoke dashboard | `[P/S]`, `[S-gov]` "not fetched" | confirmed by the same advisory (stored) |
| 8 | 02:83-94, 02:117, 02:252, 07:148-155, 07:725, 07:761, 08:236, 08:633 | Rule 26: DSC mandatory for companies and LLPs | `[P/S]`, `[U]`, `[S]` | **contradicted** (X1) |
| 9 | 02:105-112, 08:931-933 | DSC chain via emSigner, detached signature; eSign via licensed ESPs | `[S]`, `[U]` | none |
| 10 | 02:115-121 | A CA signs only as authorised signatory or as a GST Practitioner under Rule 83 with PCT-05 | `[P/S]` | texts stored (`cgst-rules ... part-1/2`, Rules 26 and 83); not compared |
| 11 | 02:143, 07:87, 07:727, 08 table | GSTR-9 FILE by API "probable" | `[S]` | none |
| 12 | 02:144, 02:147, 07:88, 07:728 | GSTR-9C by API unknown; registration, refunds, payments by API unknown | `[U]` | none |
| 13 | 02:145 | IMS accept/reject/pending by API | `[S]` | none (`gstn-faqs/ims-faqs.txt` describes the portal, not an API) |
| 14 | 02:151, 02:155 | API versions per endpoint; GSTN uses AES-256-ECB | `[U]` | none |
| 15 | 02:159-162, design-record/tax-gst.md:1364 | GSTR-3B 3.1 and 3.2 locked from July 2025 | `[P/S]`; "a `[S]` named constant, VERIFIED False" | 3.1: confirmed by `gstn-advisories/advisory-606`; **3.2 contradicted** (X2) |
| 16 | 02:163-165 | Three-year bar on the portal from the September 2025 period; "reported advisory dates conflict" | `[P/S]` | **contradicted** (X3); the proviso to ss.37, 39, 44, 52 and Notif 28/2023 w.e.f. 01-10-2023 confirmed by advisories 540 and 607 |
| 17 | 02:166-169 | Rates to 5% and 18% plus a 40% rate from 22-09-2025; "notification unread" | `[S]`, "widely reported" | confirmed by `gst-notifications/09-2025-central-tax-rate.txt` l.3224 ("with effect from the 22nd day of September, 2025") |
| 18 | 02:170-171 | "January 2026 hard ITC validations", "April 2026 mandatory e-invoicing" | `[U]` | none |
| 19 | 02:175-178 | e-invoice threshold Rs 5 crore from 01-08-2023 (Notif 10/2023), any year from 2017-18; 30-day limit for AATO Rs 10 crore from 01-04-2025 | `[P/S]` | confirmed by `gst-notifications/10-2023-central-tax.txt` l.25 and `gstn-advisories/advisory-543` |
| 20 | 02:179-180, 07:227-228 | Six IRPs; NIC runs 1 and 2, free | `[P/S]`, `[S]` | none |
| 21 | 02:186, 08:656 | e-invoice Rs 100-500 crore: GSP route only | `[S]` | **contradicted** (X4) |
| 22 | 02:196-202, 07:234-250, 08:656-662 | NIC credentials to "GSPs, ERPs and ECOs"; ERP category with no turnover bar; test summary report, four static IPs, 4-5 days, testing through a real ERP; no ERP fee | `[S]`, `[U]` | confirmed by `e-invoice/nic-api-credentials-page.txt` l.16, 25-28, 48-49 and `nic-api-onboarding-page.txt` l.31-33, 68-74, 99 and its table ("Through ERP: yes / yes"); fee none |
| 23 | 07:252-262 | Taxpayer direct-API ladder contradicted (Rs 500 cr, Rs 10 cr, Rs 5-10 cr); "settled" 30-11-2026 as NIC's Rs 100 crore policy | `[S]`/`[U]` | in part: `nic-api-onboarding-page.txt` l.29-30 ("annual turnover of Rs 100 crore and above ... allowed to get the access to the APIs") and its table (direct API above Rs 500 crore only): the stored page states both |
| 24 | 02:216-218, 07:288-294, 08:681-691 | e-way bill: same Rs 500 crore direct line; Rs 100-500 crore GSP-only; API enablement self-service | `[S]` | **contradicted in part** (X5); the 'For GSP' dropdown is confirmed |
| 25 | 02:221, 07:307 | One GSP serves returns, e-way bill and IRP under one contract | `[S]` | none |
| 26 | 02:233-240, 07:169-173, 08:628 | GSP to ASP 10 paise to Rs 1 a call; GSTN cost recovery; 15-25 days; licence fee; VAPT | `[S]`, `[U]` | none |
| 27 | 07:176-177 | GSP batch 1 Rs 5 cr capital and Rs 10 cr turnover; batch 2 Rs 2 cr and Rs 5 cr | `[S]` | none (only batch 5 stored) |
| 28 | 07:279-283 | Advisory of 17-06-2026: Ship-to GSTIN mandatory in IRN and EWB-by-IRN APIs from 01-08-2026 | `[S-gov]` "not fetched" | none (not among the stored advisories) |
| 29 | 08:643, 08:939 | GSTIN validation and filing history only through a GSP | `[S]` | none |

## `docs/compliance/03-income-tax-and-tds.md`

| # | file:line | the statement | grade or wording | stored source? |
|---|---|---|---|---|
| 30 | 03:62-73 | TDS consolidated in ss.392-402: 192 to 392, 194-series to 393(1), 195 to 393(2), 206C to 394, 139 to 263 | `[S]` | confirmed by `income-tax/income-tax-act-2025.txt` l.21551 (s.392), 21636 (s.393(1)), 22014-22016 (s.393(2), non-resident), 22723 (s.394), 15751 (s.263) |
| 31 | 03:75-76, 07:475-480, 08:767-770 | s.393 payment codes 1001-1067 (07, 08: perhaps 1001-1092 with TCS at 1068-1092; "unverified either way") | Protean annexure; `[S]` | none (the Protean specification is not in `sources/`) |
| 32 | 03:78-82 | s.400(2) makes CBDT circulars on DTAA application binding | correction note | **contradicted** (X7) |
| 33 | 03:84-86 | Rates and thresholds substantively unchanged by the 2025 Act | `[S]` | confirmable: the s.393(1) table is stored; FY 2026-27 rates read (CLAUDE.md, POST-A-722); not re-compared here |
| 34 | 03:107-111 | Old form numbers rejected at validation; old sections "may lead to processing errors" | `[S]` | none |
| 35 | 03:113-117 | ITR-1 to 7 for AY 2026-27 notified 30-03-2026 under the 1961 Act | `[S]` | in part: `income-tax/itr-3-ay2026-27-gsr-228e.txt`, `itr-5 ... 229e`, `itr-6 ... 230e` (three of seven) |
| 36 | 03:119-120 | TDS return due dates 31 Jul, 31 Oct, 31 Jan, 31 May unchanged | `[S]` | confirmed by Rule 219(4) of the 2026 Rules (03 l.40-41 cites it; `income-tax-rules-2026-pages-*.txt`) |
| 37 | 03:198-201, 03:612 | Whether the ERI scheme survives the 2025 Act; the s.139(1B) equivalent | `[U]` "the whole ERI route rests on this" | answered in substance by `income-tax-act-2025.txt` s.536(2)(j): any "notification ... or any scheme framed" under the repealed Act continues so far as not inconsistent, as if under the corresponding provision; the corresponding power is not named |
| 38 | 03:222-224, 07:333-336, 08:700 | ERI eligibility: company with net worth of Rs 1 crore or more; a firm of CAs, CSs or advocates; an individual CA | `[S]` | confirmed by `income-tax/cbdt-notification-70-2009-eri-scheme-amendment.txt` para 5(1)(b)-(d) |
| 39 | 03:340-344, 07:346-350, 08:704, 08:1498-1501 | ERI fee Rs 4,600 (to "NSDL - ERI") or Rs 27,245 | `[S]`, `[P, stale]` | none (the ERI registration page names no fee, 09) |
| 40 | 03:344, 07:351-352, 07:642-643, 08:705 | ERI registration valid two years, "renewed from 1 April" | "reportedly", `[S]` | two years confirmed by `income-tax/cbdt-notification-210-2007-eri-scheme.txt` para 7 ("valid for a period of two years and may be extended"); "from 1 April" none |
| 41 | 03:346-357, 07:334-336, 07:354-356, 08:701-703 | ERI approval SLA; ISA/CISA due-diligence certificate required; ISO 27001 not required | `[U]`, `[S]` | none |
| 42 | 03:264-266 | ITD ERI API spec frozen since 2021 (assume newer exists); AIS, 26AS, 10E, 10-IEA, ITR-U by API unconfirmed | `[U]` | in part: `income-tax/efiling-eri-api-specification-v1.1.txt` (17-11-2021) is the latest published (doc note 16-12-2026); the API list none |
| 43 | 03:279 | Do the External Agency UAT and 4-IP steps bind ERIs? | `[U]` | answered by the doc's own note of 16-12-2026 (POST-C-092): the stored ERI page and API spec mention neither |
| 44 | 03:368-371, 07:406, 08:710 | e-verification within 30 days (Notif 5/2022, effective 01-08-2022); an unverified return is treated as not filed | `[P/S]`, `[S]` | in part: `income-tax/cbdt-notification-05-2022-systems-e-verification-30-days.txt` paras 4, 10 confirm 30 days and 01-08-2022; para 6(ii) says a LATE verification makes the verification date the date of furnishing "and all consequences of late filing ... shall follow", narrower than "not filed" |
| 45 | 03:420-431, 07 (s.3.5) | TIN e-TDS file spec public?; may Protean's FVU be hosted in a SaaS? | `[U]` | none |
| 46 | 03:444-451, design-record/tax-tds.md:14-36 | RPU/FVU v1.1 "reportedly removed" three challan fields; caret-delimited header, batch, challan, deductee hierarchy | `[S]`, "reportedly" | none (Protean spec NOT HELD, readings POST-C-118) |
| 47 | 03:536-566, design-record/annual-update-and-statutory-data.md:40, readings l.130 | s.90(2): the treaty rate is a ceiling on the whole tax, no surcharge or cess ("the mainstream professional position"); drives `section_195.py` | legal reading, unsourced | NOT HELD: no DTAA text stored (readings POST-C-112) |
| 48 | 03:585-590 | Every s.195 rate year is `verified=False` | stale wording | stale: readings POST-C-112 and CLAUDE.md (POST-A-722) record FY 2025-26 and 2026-27 rates read against Part II of the First Schedule |

## `docs/compliance/04-mca-epfo-esic.md`

| # | file:line | the statement | grade or wording | stored source? |
|---|---|---|---|---|
| 49 | 04:46-50 | MCA V2 decommissioned 30-06-2026; e-filing left V2 in June 2025 | `[S]`, `[U]` inference | none |
| 50 | 04:56, 07:532-536, 08:790, 09 (MCA row, SEPT) | No MCA filing API, developer portal or partner programme | `[S]`, SEPT | none |
| 51 | 04:71-86 | V3 offline Excel utility for Lot-3 forms; can it be populated by software | `[S]`, `[U]` | none |
| 52 | 04:135-139, 07:538-542, 08:790-797 | MCA DSC: Class 3 mandatory; each signatory affixes their own; DSC costs Rs 850-4,500 | `[S]` | **contradicted in part** (X8); cost none |
| 53 | 04:141-143, 04:719 | SRN windows: 15 days to upload the signed PDF, 7 days to pay | `[U]` | confirmed for SPICe+ only: `companies-act/spice-plus-part-b-instruction-kit-2026-02-13.txt` l.180-181 and Part A l.125; other forms none |
| 54 | 04:145-150, 04:719, 09:27, 09 (41) | Who signs and certifies AOC-4, MGT-7/MGT-8, ADT-1, DIR-3 KYC "NOT re-verified" | `[U]`, "NOT confirmed" | confirmed: Rule 8(5) (MD, director, secretary or KMP) and Rule 8(12)(b)(iv) l.39 ("AOC-4 certification by the Chartered Accountant or the Company Secretary or ... the Cost Accountant, in whole-time practise") in `registration-offices-and-fees-rules-2014-rules-7-8-8a-10-13.txt`; MGT-8 classes in `management-and-administration-rules-2014-rules-11-12.txt`; DIR-3 KYC certificate in `aqd-amendment-rules-2025-gsr-943e.txt`; s.92(1),(2) in `companies-act-2013-ss92-137-139.txt` |
| 55 | 04:161-164 | V3 master data is a free web UI; View Public Documents Rs 100 a company; resellers | `[S]`, `[U]` | none |
| 56 | 04:171-175 | General Circular 03/2026 extended CCFS 2026 to 31-08-2026; ICSI representations | `[S]` | none |
| 57 | 04:194-196 | Whether the ECR portal's validation moved to the Rs 25,000 ceiling | "not confirmed anywhere read" | none (S.O. 5109(E) itself was read 19-11-2026 but is not stored in `sources/`) |
| 58 | 04:201-243, design-record/payroll.md:122 | PF on wages above the ceiling: a joint option (para 26(6), now para 9(4)); the administrative charge follows the EPF wage; `VERIFIED` False | `[S]` | confirmed in substance by `labour-codes/epf-scheme-2026-gazette-473-2026-06-29.txt` para 9(4) (l.3371) and para 18(3) proviso (l.3725) and `epfo-revamped-ecr-faqs-2025-10-08.txt` Q17-18 (the doc's own updates); the flag and grade not moved |
| 59 | 04:386-392 | Sequential month-wise ECR filing blocks; four-month relaxation | `[S]` | confirmed by `labour-codes/epfo-revamped-ecr-faqs-2025-10-08.txt` Q24-25 (l.132-137) and the launch circular l.26, 56-59 |
| 60 | 04:494-498 | EDLI benefit reforms (237th CBT) | `[S]` | none (benefit-side) |
| 61 | 04:504-515, 07:502-509, 07:604, 08:813-821 | No EPFO employer API; RPA evidence; EPFO 3.0 OTP replacing DSC; summary-only ECR downloads from 11-03-2026 | `[S]` | none (09 reads the channel as the establishment login, READ) |
| 62 | 04:521-531, 08:474-481 | ESIC upload: Excel template, all columns text, `.xls` 97-2003 | `[S]`, `[U]` | none |
| 63 | 04:533-537, 09 (34), 09 (36) | ESI 3.25% and 0.75%, ceiling Rs 21,000 (Rs 25,000 with a disability); Rs 176 exemption; "Rule 50" for the Rs 25,000 | `[P/S]`; "until a source is read" | confirmed by `labour-codes/esic-contribution-page-reviewed-2025-04-04.txt` l.6-7 (rates w.e.f. 01-07-2019; Rs 176) and `esic-coverage-page-reviewed-2025-04-04.txt` l.7 (Rs 21,000 from 01-01-2017, Rs 25,000 for persons with disability); the Rule 50 citation none |
| 64 | 04:544-552 | ESIC reason codes: no authoritative numeric mapping | `[U]` | none |
| 65 | 04:563-566, 07:521-523 | ESIC circular of October 2025 on zero-day workers | `[S]` | none |
| 66 | 04:569-571 | IP registration within 10 days; mobile and bank mandatory (circular 29-06-2020) | `[S]` | none |
| 67 | 04:613-616 | The Code on Social Security adopts the 50% wage rule for PF | `[S]` | confirmed by `labour-codes/code-on-social-security-2020.txt` s.2(88) l.619-621 ("exceeds one-half ... shall be deemed") |
| 68 | 04:667-683, design-record/annual-update-and-statutory-data.md:20-27 | ESI base: whether s.2(88) displaces the ESI Act definition; the product uses gross | `[U]`, "unconfirmed" | **answered against the record's caution, in part** (X15) |
| 69 | 04:686-688 | Gratuity reached by the same redefinition | `[U]` | texts stored (`code-on-social-security-2020.txt` s.53, s.2(88)); READ and built 25-12-2026 (POST-C-132): section 53(2), section 2(88) and the Ministry's FAQs of 25-10-2026, questions 106 and 107 |
| 70 | 04:718 | Whether the Rs 500 A/c-2 minimum survived June 2018 | verify-list item | confirmed by `labour-codes/epf-administrative-charges-so-2011e-2018-05-21.txt` l.30-31 ("five hundred rupees per month per establishment"); the list item is stale |
| 71 | 04:720-721 | Shram Suvidha unified EPFO/ESIC return | `[U]` | none |

## `docs/compliance/05-bank-data-and-the-account-aggregator.md` (route closed; nothing computes from it)

| # | file:line | the statement | grade or wording | stored source? |
|---|---|---|---|---|
| 72 | 05:50-57, 08 B.5, CLAUDE.md:1752 | An FIU is an entity registered with and regulated by a financial-sector regulator; a CA firm is not eligible | `[S]` | confirmed by `rbi-account-aggregator/nbfc-aa-directions-2025.txt` para 3(12) l.100 and 3(10) l.97 |
| 73 | 05:66-76 | The partner route is "documented"; shell-FIU pattern watched; AAs barred by FIPs | `[S]` | none |
| 74 | 05:79-81 | Reciprocity: an RE joining as FIU must join as FIP (RBI circular 26-10-2023) | `[S]` | confirmed for RBI-regulated entities by `nbfc-aa-directions-2025.txt` para 29 (l.203) |
| 75 | 05:290-300 | Seventeen licensed AAs; PhonePe exit 26-08-2025; about seven with traction | `[S]` | none |
| 76 | 05:329-334, 05:392-397, 05:685 | Purpose code guidance PC001; 102 "within the scope of their regulatory permissions"; "most appropriate purpose code" | `[S]` | none stored (pages read 16-12-2026, not kept) |
| 77 | 05:640-660, 05:698, 05:714, 05:724 | Each purpose code names its licensee class, "settled from the taxonomy's own text" | `[S]` | **contradicted by a page read and not stored** (X9) |
| 78 | 05:745-751 | GSTN FI type with an 18-month window; no ITR FI type | `[P/S]`, `[U]` | in part: `nbfc-aa-directions-2025.txt` para 3(11) names GSTN an FIP; the rest none |
| 79 | 05:755-762, 05:814, 05:851-857, 05:877-880 | Bank coverage by account type; 176-179 FIPs; AA costs | `[S]`, `[U]` | none |
| 80 | 05:421 | ICAI's Code of Ethics bars listing on service-marketplace aggregators | `[S]` | none (`icai/` holds the Compendium and the 3CD guidance note only) |
| 81 | 06:1089-1104 | Whether an AA must also register as a DPDP Consent Manager | `[S]`, `[U]` | none |

## `docs/compliance/06-data-protection-dpdp.md`

| # | file:line | the statement | grade or wording | stored source? |
|---|---|---|---|---|
| 82 | 06:20-31 (and `domain/dpdp/retention.py` "from 13-05-2027") | DPDP Rules 2025 notified 13-11-2025 (G.S.R. 846(E)); phasing by Rule 1: 13-11-2025, 13-11-2026, 13-05-2027 | `[P/S]` | NOT HELD: Rules not stored (readings POST-C-197); the Act's s.1(2) leaves dates to notification |
| 83 | 06:39 | The Board's inquiry and penalty machinery from 13-11-2026 | `[S]` | none |
| 84 | 06:49-51 | A company's returns, trial balance and bank statements are not personal data | `[S]` | confirmed in principle by `dpdp/dpdp-act-2023.txt` s.2(t) l.113 ("any data about an individual") and s.2(j) l.73 |
| 85 | 06:61-63 | Extraterritorial reach (offering goods or services to principals in India) | `[S]` | confirmed by `dpdp-act-2023.txt` s.3(b) (l.336) |
| 86 | 06:66-70 | The CA firm is the Data Fiduciary, PracticeSync the Processor | `[S]` legal reading | definitions stored (s.2(i) l.71, s.2(k)); the application to this product is a reading nobody has done |
| 87 | 06:84-91 | s.7(a) legitimate use "actively disputed" | `[S]` | text stored (s.7(a) l.271 and its illustration); the dispute is a reading, none |
| 88 | 06:97-118 (and `retention.py` one-year access logs) | Rule 3 notice; Rule 6 safeguards including MFA and logs kept at least one year | `[S]` "Verified 2026-09-04" | NOT HELD (readings POST-C-197, POST-C-202) |
| 89 | 06:120-129 | Rule 7 breach notice: without delay, then within 72 hours | `[S]` | NOT HELD |
| 90 | 06:131-140 | Rule 8: three-year inactivity, 48 hours' notice, Third Schedule; a CA platform "almost certainly not" in it | `[U]` | Rules NOT HELD; but s.8(7) of the Act (stored) lets a legal retention duty prevail, so the feared collision cannot arise (readings POST-C-197) |
| 91 | 06:142-149 | Rule 13 SDF duties; draft numbering moved | `[S]` | NOT HELD |
| 92 | 06:153-155 | Rule 14 rights; a 90-day grievance cap | `[U]` | NOT HELD (s.13(2) says "such period as may be prescribed") |
| 93 | 06:157-159 | Rule 15: transfer abroad restricted "by order" | `[S]` | **contradicted in wording** (X10) |
| 94 | 06:171-173 | Penalties Rs 250 crore "where a breach occurs", Rs 200 crore; all monetary | `[S]` | figures confirmed by the Act's Schedule; **wording contradicted** (X11) |
| 95 | 06:470-481 | EPF record retention "75 years"; ESI Regulation 66 five years (Accident Book) | "not established" | a stored text bears on it: `labour-codes/social-security-central-rules-gsr-344e-2026-05-08.txt` r.53(1)(e) l.9517 ("registers and other records shall be preserved in original for a period of five calendar years from the date of last entry"); whether it reaches EPF and ESI records needs reading |
| 96 | 06:1071-1080 | Consent Manager: net worth Rs 2 crore; may not act as fiduciary or processor for the same principal | `[S]` "Verified" | NOT HELD (First Schedule of the Rules) |

## `docs/compliance/07-getting-permission-to-file.md` (points shared with 02 and 03 are in those tables)

| # | file:line | the statement | grade or wording | stored source? |
|---|---|---|---|---|
| 97 | 07:53-57 | External Agency is for government departments, approved undertakings and RBI-approved banks | `[S-gov]` | none (`income-tax/efiling-external-agency-onboarding.txt` stored; not compared) |
| 98 | 07:230-232, 08:657-658 | e-invoice sandbox is self-service, free, any GSTIN, no IP whitelisting | `[S]` | confirmed by `e-invoice/nic-api-credentials-page.txt` l.25-28 and `nic-api-faqs-page.txt` Q9 |
| 99 | 07:264-267, 07:644-648 | TLS 1.2; GoI IT security; NIC may block for malicious traffic | `[S]` | confirmed by `e-invoice/nic-api-onboarding-page.txt` l.17-22, 31 |
| 100 | 07:325-329, 08:1293, 08:1300 | ERI registration on the e-filing portal (Others, e-Return Intermediary, PAN/TAN, OTP); Type 3 is the offline-utility developer | `[S-gov]` "not fetched", `[S]`, `[U]` | confirmed by `income-tax/efiling-eri-registration-help.txt` l.10-28 |
| 101 | 07:396, 03:374 | "Any request submitted by ERI on your behalf will not be completed if it is not verified by you" | `[S]` (03: `[P]`) | none (the sentence is not in a stored file) |
| 102 | 07:429-432, 07:444-454, 03:489, 03:528, 08:738-756, 09:24, 10:171 | RPU and FVU still in the loop; TRACES 2.0 live 01-04-2026 and processing in 2-4 hours; a CPC-TDS OpenAPI portal (test-dev host only, 1-24 hour approvals, TSP users, a support address); no TSP scheme | `[S]`, `[U]`, SEPT | none (`income-tax/efiling-tds-compliance-faqs.txt` stored; not compared) |
| 103 | 07:484-492, 08:777-779, 09:26, 10:173 | Form 16 must come from TRACES (Circular 04/2013, Notif 09/2019); under the 2025 Act Rule 215(1) "is reported to require" the whole Form 130 from TRACES, not before Form 138 is processed | `[S]`, "reported", SEPT | confirmed in part by `income-tax/income-tax-rules-2026-rule-215.txt` r.215(1) (furnished "after generating and downloading the same from the web portal specified by the Director General of Income-tax (Systems)") and r.215(2) (Parts A, B, C); "TRACES" by name, "from the filed statement" and "not before 138 is processed" are not in the rule; the 1961-Act circulars are not stored |
| 104 | 07:548-561, 08:797-803 | MCA XBRL Validation Tool V5.0 (July 2025); schema under `mca.gov.in/V3XBRL/`; C&I 2016 taxonomy unchanged; `xbrl_taxonomy.MCA_2023` unverified | `[S-gov]`, `[S]` | none (the XBRL Rules 2015 are not stored either) |

## `docs/compliance/08-government-api-access-the-verified-position.md` (points shared with 02, 03, 04, 07 are in those tables)

| # | file:line | the statement | grade or wording | stored source? |
|---|---|---|---|---|
| 105 | 08:569, 08:859-862, 08:1304 | Maharashtra notification of 28-02-2026 amending PT Rule 11(3): due dates from month-end to the 15th | `[S]` | stored but not read: `state-professional-tax/maharashtra-pt-amendment-rules-2026-02-28.pdf` (Marathi, kept as a PDF, not extracted); the product holds no PT dates |
| 106 | 08:863-865, 08:1290 | Maharashtra trade circular of 13-03-2026: relaxation, registration to 30-04-2026 | `[S]` | none |
| 107 | 08:701, 08:1289, 08:1494-1505 | ERI has two types; the bank guarantee attaches to Type 1, not Type 2 | `[S]` | **contradicted** (X12) |
| 108 | 08:882-893 | DigiLocker via API Setu; fees, audit and eligibility of a CA SaaS as Requester | `[S]`, `[U]` | largely answered by `digilocker/requester-terms-of-use-2025-06-02.txt` and `partner-onboarding-sop-2024-06-05.txt` (the doc's own note of 16-12-2026); whether SOP 3(iv) binds a Requester remains open |
| 109 | 08:907-926 | Protean PAN verification: eligible categories (AIR/SFT filers, more than 500 deductees a quarter), documents, charges | `[S]`, `[U]` | none |
| 110 | 08:964 (B.6) | Udyam and Shram Suvidha have no public API | `[U]` | none |

## `docs/compliance/09-the-filing-access-table.md` (every SEPT cell, and the "NOT confirmed" ones)

| # | file:line | the statement | grade or wording | stored source? |
|---|---|---|---|---|
| 111 | 09:20 | e-way bill: who can obtain it ("as for the IRN"), cost and time, signature "none" | SEPT | in part: the same row's READ cell (`eway-bill-api-prerequisites-and-onboarding.txt`: a taxpayer or transporter with about 10,000 transactions a month, or a GSP) answers who; the cost, the time and "no signature" have none |
| 112 | 09:21 | GSTR-1, 3B, 9: the product's company by contract with a GSP; ASP per-call price from one undated source; weeks | SEPT | none |
| 113 | 09:23 | ITR file id: "no fee in the manual; days" | SEPT | in part: `income-tax/efiling-third-party-software-utility-developer-manual.txt` names no fee and says the id and a secret key come by email after approval (l.74-77); the time none |
| 114 | 09:24 | TDS and TCS statements: upload under the TAN login and the CSI check | "NOT confirmed" | none |
| 115 | 09:26 | Form 16/16A generated by TRACES from the filed statement | SEPT | see row 103 (confirmed in part by Rule 215(1)) |
| 116 | 09:29, 10:176 | ESIC: no route; the employer's portal login | SEPT | none |
| 117 | 09:30, 10:177 | Professional tax: no route, state by state; the count of levying states is unconfirmed | SEPT | none (see row 193) |
| 118 | 09:34-35 | "Two outputs ... only on facts graded SEPT (that the IRP signs, and that NIC grants production credentials)" | SEPT (stale) | stale: the table's own cells now grade both READ; confirmed by `e-invoice/generate-irn-api-and-validations.txt` l.38-40 ("SignedInvoice ... digitally signed") and `nic-api-credentials-page.txt` |
| 119 | 09 (27) | A small deductor may still furnish TDS statements on paper (Rule 31A(3)(iii)); "TIN-FC counter" in no source | upload-pack item | Rule 31A stored in `income-tax/income-tax-rules-1962-part-*.txt`; not compared |
| 120 | 09 (37) | ESIC mid-period coverage; 17-digit code; 19-digit challan; no DSC or OTP; zero-contribution declaration | "rest on no source read" | none |
| 121 | 09 (40) | AOC-4 XBRL classes are left to the XBRL Rules 2015 (not read) | not read | none (`companies-act/accounts-rules-2014-rule-12.txt` stored; XBRL Rules 2015 not) |
| 122 | 09 (41) | V3 web forms since FY 2022-23; DIN-linked Class 3 DSC; no OTP alternative; SRN under My Applications | "no source read" | none (the DSC class point is row 52) |

## `docs/compliance/10-registrations-and-outside-services.md`

| # | file:line | the statement | grade or wording | stored source? |
|---|---|---|---|---|
| 123 | 10:209-210 | WhatsApp Business is issued by Meta through a BSP after business verification | SEPT | none |
| 124 | 10:113, 10:117 | The ERI bank guarantee's amount | NOT READ | none |

## `docs/compliance/01-what-exists-today.md`

| # | file:line | the statement | grade or wording | stored source? |
|---|---|---|---|---|
| 125 | 01:145-148, 03:308-315, 07:50-52, 07:358-365, 07:799, 08:1299 | Which registration issues the `SW########` id: "probably" the Third Party Software Utility Developer registration, separate from ERI; "no source says that registration issues the id" | `[U]`, "unconfirmed", `[S-gov]` | confirmed by `income-tax/efiling-third-party-software-utility-developer-manual.txt` l.74-77: after ITD approval a confirmation email carries the "Software Provider Id" and "Secret Key" (09 already grades it READ) |
| 126 | 03:310, 07:363, 08:1299 | An ITR without an approved software id is automatically rejected | `[S]` | in part: the stored ITR schemas carry `CreationInfo` (09: READ); "rejected" itself none |

## `docs/compliance/readings-2026-12-15.md` (points the product rests on that the record leaves OPEN or NOT HELD; verdicts cited, not re-read)

| # | file:line | the statement | grade or wording | stored source? |
|---|---|---|---|---|
| 127 | readings l.47; Part 4 point 1 | Form 121 (15G) under 60: which "maximum amount not chargeable to tax" the aggregate is tested against | OPEN | texts stored (s.393(6), Form 121), silent; a High Court ruling (not stored) says "basic exemption limit" without settling old against new regime |
| 128 | l.132; point 2 | Surcharge and cess on the s.206AA 20% floor (the code adds them) | OPEN | **contradicted by rulings not stored**: they support no surcharge and no cess |
| 129 | l.152; point 3; design-record/tax-tds.md:138-150 | s.201(1A) "month or part of a month" counted as calendar months | OPEN; record `[S]` | **contradicted by rulings not stored**: ITAT and HC support periods from the date of deduction (TRACES itself uses calendar months) |
| 130 | l.175 | Field lists of 26QB, 26QC, 26QD and Form 141 | NOT HELD | none |
| 131 | l.211 | Form 143 (27EQ) layout and Protean's file spec | NOT HELD | none |
| 132 | l.227; point 4; design-record/tax-tds.md:275 | A purchase return against a part-deposited deduction | OPEN | texts stored, both readings possible; point 4 partly (excess deposited is refundable to the deductor) |
| 133 | l.246; point 5 | Form 3CD cl.34(a) col.(10): "not deposited" at the date the report is signed | OPEN, then supported | settled by ICAI guidance (cited, not stored in text) and matches the code |
| 134 | l.272; point 6 | Challan in whole rupees; challan at least the exact paise | OPEN, then settled | settled by the second round (sources cited there, not in `sources/`) |
| 135 | l.275 | A holiday 7th: General Clauses Act s.10 relief | NOT HELD | none |
| 136 | l.292; design-record/tax-tds.md:283 | A minor-head-400 (demand) challan settling deducted tax; counted as a deposit today | NOT HELD | none (ITNS 281 / OLTAS definitions) |
| 137 | l.348 | Well-formed PANs that can never be a real payee's (POST-A-078) | NOT HELD | none |
| 138 | l.409 | GSTR-3B Table 4 locked on the portal? | SETTLED 19-12-2026 (POST-A-729: advisories 535 to 694 read, none locks it; Table 4 stays editable). Before: NOT HELD | the only stored text (circular 170, l.111-114) says Table 4 is "editable"; advisories 535 to 673 not all read |
| 139 | l.431, 441; point 7; design-record/fixed-assets-and-inventory.md:80-90 | s.18(6): Rule 40(2) or Rule 44(6); which head; both reported (35% against 36.67% at 38 months) | OPEN; record `[S]` | both texts confirmed (`cgst-rules ... part-1`), their conflict open; point 7 settles nothing |
| 140 | l.463; point 8 | Rule 37 interest start: availment or day 181 | OPEN | point 8 settles nothing |
| 141 | l.530; point 9; design-record/tax-gst.md:540 | Rule 43 one-sixtieth "tax period" for a QRMP filer | OPEN | point 9 settles nothing |
| 142 | l.562; point 10; design-record/tax-gst.md:724-730 | Rule 37A s.50 interest start when the reversal is late | OPEN | point 10 partly favours 1 December |
| 143 | l.592 | The Board's notification naming EVC as a verification mode, and for whom | NOT HELD | none |
| 144 | l.618; point 11; design-record/banking-and-multicurrency.md:183-189 | A company credit card under Short-term borrowings | OPEN (accounting judgement); record `[S]` | Schedule III stored (`companies-act-2013-schedule-iii.txt`); the text allows either caption |
| 145 | l.631; design-record/ledger-and-money.md:113 | A post-dated cheque is stale after three calendar months | SETTLED 19-12-2026 (POST-A-729: RBI/2011-12/251 stored). Before: NOT HELD; record `[S]` | none (RBI cheque-validity circular not reached) |
| 146 | l.669 | Everything resting on the DPDP Rules 2025 | NOT HELD | none (rows 82-96) |
| 147 | l.701 | s.36 retention anchor for a client exempt from GSTR-9 (Notif 15/2025) | OPEN edge | texts stored; the edge is a reading |
| 148 | l.708 | PMLA s.12 record retention | NOT HELD | none |
| 149 | l.780; point 12 | s.80GG for a HUF (the code allows individuals only) | OPEN | **contradicted by rulings not stored**: they support HUFs |
| 150 | l.781; point 13; design-record/tax-income-tax.md:298 | s.2(29C) maximum marginal rate with the AOP's own-bracket surcharge | OPEN, then supported; record `[S]` | rulings (not stored) support the code |
| 151 | l.817; point 14 | 48-month updated-return window for AY 2022-23 | OPEN, then settled yes | settled by the second round |
| 152 | l.851; point 15 | MSMED s.16: the Bank Rate in force at each monthly rest | OPEN, then supported | supports the code (sources cited there) |
| 153 | l.869 | New-regime standard deduction before FA 2023 | NOT HELD | none (pre-2023 s.115BAC(2) not stored) |
| 154 | l.872 | s.112A Rs 1 lakh exemption for earlier years | NOT HELD | none |
| 155 | l.874 | Co-operative 15% MAT and AMT start date | NOT HELD | none (FA 2022 not stored whole) |
| 156 | l.902 | s.44AB proviso wording for FY 2022-23 and earlier | NOT HELD | none |
| 157 | l.915 | The notification bringing CoSS s.164(1) item 3 (EPF Act repeal) into force; "probably exists" | NOT HELD | none |
| 158 | l.928 | EPFO's User Manual v3.0 | NOT HELD | none in `sources/` (04 says it was read on 19-11-2026; it is not stored) |
| 159 | l.946; point 16 | The pension share in the month a member turns 58 | OPEN | point 16 settles nothing |
| 160 | l.961; point 17; design-record/payroll.md:202 | Whether S.O. 2011(E) (0.50%, Rs 500, Rs 75) survives the 2026 EPF Scheme | OPEN (legal reading) | S.O. 2011(E) stored; its survival is the reading; point 17 settles nothing |

## Design records

| # | file:line | the statement | grade or wording | stored source? |
|---|---|---|---|---|
| 161 | tax-gst.md:85-92 | CMP-08 rates 1%, 5%, 6% ("the restaurant limb the least certain"); `VERIFIED = False` | `[S]` | confirmed by `gst-notifications/cgst-rules-consolidated-to-2022-12-26-part-1.txt` Rule 7 table l.552-575: CGST half per cent (manufacturers; others), two and a half per cent (Schedule II para 6(b)), three per cent (s.10(2A)); 1, 5 and 6 per cent with SGST |
| 162 | tax-gst.md:104-106 | GSTR-8 TCS rate band forks in July 2024 (exactly 1% before, 0.5% to 1% from) | `[S]` | confirmed in substance by `gst-notifications/15-2024-central-tax.txt` (10-07-2024: CGST "half per cent" to "0.25 per cent", from publication), i.e. 1% to 0.5% in all; the 0.5-1% band is the utility's check, not the law |
| 163 | tax-gst.md:114-116 | GSTR-9C bindings 12E to Table 6O and Table 9 to row 9d | `[S]`. **24-12-2026: read and the record corrected.** The code has bound 12E to 7J and 9Q to Table 9's tax payable since 30-11-2026; both instructions are in the stored FORM GSTR-9C, and the record now says so | stored (`gst-notifications/FORM-GSTR-9C-cbic-forms-page-copy.txt`) |
| 164 | tax-gst.md:260-270 | IRN scope (Rule 48(4)): every threshold and date `[S]`, `VERIFIED` False | `[S]` | in part: Rs 5 crore and 01-08-2023 (`10-2023-central-tax.txt` l.25); the 30-day clock (`advisory-543`); the first proviso's exempt classes none |
| 165 | tax-gst.md:492-496 | GSTR-9 form numbering and row labels written from knowledge | `[S]`. **24-12-2026: compared.** Four figures and ten labels or notes were wrong and are corrected (`sentences-gst.md`, area 6); the base form's wording for 7J, 8D and 8G is still in no stored text | `gstn-faqs/gstr-9-manual.txt`, `gst-offline-utilities/gstr9/`, Notifications 12/2024 and 13/2025-Central Tax |
| 166 | tax-gst.md:534-536 | Whether a quarterly GSTR-1's `fp` carries the first or the last month | `[S]` | settled 24-12-2026: the last month (Returns Offline Tool manual; `sentences-gst.md`) |
| 167 | tax-gst.md:556-564 | IFF: months 1 and 2, Rs 50 lakh a month, window to the 13th | `[S]`, `VERIFIED` False | confirmed by `cgst-rules ... part-1` Rule 59(2) l.2777-2780 ("first and second months of a quarter, up to a cumulative value of fifty lakh rupees ... till the 13th day") |
| 168 | tax-gst.md:732 | Rule 37A dates, 30 September and 30 November | `[S]` | confirmed (readings POST-C-060; `cgst-rules ... part-1` l.1606-1620) |
| 169 | tax-gst.md:836-839 | Interest divisor 365 even in a leap year; the 2020 concessional-rate notifications not held | `[S]` | none |
| 170 | tax-gst.md:1039-1041 | HSN digit tables (4 or 6 digits by turnover) | `[S]` | in part: `gstn-advisories/advisory-597` l.6 confirms Notification 78/2020 makes 4 or 6 digits mandatory by the preceding year's AATO; the turnover lines are in 78/2020, not stored |
| 171 | tax-gst.md:1104 | Which Table 13 row a Rule 55 delivery challan belongs in | unconfirmed reading (S30) | none |
| 172 | tax-gst.md:1159-1162 | Whether Table 12 may carry two rows for one HSN under different UQCs "could not be checked" | unconfirmed | answered by readings POST-C-045 (the GSTR-1 offline tool's duplicate check): FIX, key rows on HSN, UQC and rate; the record still says unchecked |
| 173 | tax-gst.md:1213-1215 | E-way bill validity slabs, 200 km a day and 20 km for over-dimensional cargo | `[S]` | slabs confirmed by `cgst-rules ... part-2` Rule 138(10) l.2196-2212 (200 km from 01-01-2021, Notif 94/2020, l.2309); **the 20 km scope contradicted in part** (X14) |
| 174 | tax-gst.md:1362 | GSTR-2B generated on the 14th of the next month | `[S]` | confirmed by `gstn-faqs/ims-faqs.txt` l.76 ("GSTR-2B will continue to be generated on 14th of every month") |
| 175 | tax-gst.md:1366, documents-sales-purchase.md:116-123 | ITC-04 cadence: the Rule 45(3) limit "could not confirm", so no cadence is chosen | `[S]` | confirmed by `cgst-rules ... part-1` Rule 45(3) Explanation l.2236-2239: six months from 1 April and 1 October where the preceding year's aggregate turnover exceeds Rs 5 crore, a financial year otherwise; due the 25th |
| 176 | documents-sales-purchase.md:122 | Every period and clause of Rule 55 | `[S]` | stored (`cgst-rules ... part-1` l.2609); not compared here |
| 177 | documents-sales-purchase.md:10 | Whether the portal accepts unequal CGST and SGST halves | `[S]` | none |
| 178 | documents-sales-purchase.md:239 | No consolidated month-end RCM self-invoice, tied to the withdrawn Notif 8/2017-CT(R) | `[S]` | none (8/2017 not stored; the Rule 46 proviso not compared) |
| 179 | ledger-and-money.md:111 | Interest on a late payment is in the value of supply, CGST s.15(2)(d) | `[S]` | confirmed by `gst-acts/cgst-act-2017-consolidated-to-2022-09-28.txt` l.1172 |
| 180 | fixed-assets-and-inventory.md:245 | AS 2 paragraphs once written from memory | corrected | confirmed by `accounting-standards/as-1-and-as-2-from-the-2021-rules.txt` (corrected 06-12-2026) |
| 181 | tax-income-tax.md:18-28 | AMT disapplied for s.115BAC via s.115JEE; the sub-section not read | `[S]` on the citation | **contradicted** (X13) |
| 182 | tax-income-tax.md:48-58 | s.54, 54B, 54EC, 54F caps and windows | `[S]` | confirmed (readings POST-C-090 item 1); the record still says `[S]` |
| 183 | tax-income-tax.md:160-170 | s.139(5) windows and s.140B bands | `[S]` | confirmed (POST-C-090 item 4); s.140B(3A)'s extra 10% (FA 2026) not modelled |
| 184 | tax-income-tax.md:240-250, 317 | Loss carry-forward periods 8/4/8/8/8, `VERIFIED` False | `[S]` | confirmed (readings POST-C-089, both Acts) |
| 185 | tax-income-tax.md:262-270 | s.44AB thresholds for every year `verified=False`, reconciled not read | `[S]` | confirmed (readings POST-C-076; CLAUDE.md: FY 2019-20 to 2026-27 read 17-12-2026); the record is not updated |
| 186 | tax-income-tax.md:298 | s.167B provisos | `[S]` | s.167B(1) and (2)(i) confirmed (POST-C-088) |
| 187 | tax-income-tax.md:302 | House-property and salary readings | `[S]` | confirmed with fixes (POST-C-087) |
| 188 | tax-income-tax.md:314 | How a revised return replaces the set-off of the one it revises | `[S]` (S21) | read 18-12-2026 from s.139(5), s.139(8A), s.140B(2) and s.263(5)-(6) of the 2025 Act (POST-A-366, built) |
| 189 | tax-income-tax.md:324 | The 30-day e-verification flag waits for "the owner's reading of the rule" | unread | confirmable: Notification 5/2022 is stored (row 44) |
| 190 | tax-tds.md:306 | FY 2025-26 text of s.194R, 194-O, 194S "not held" | not held | in part: `income-tax/finance-act-2022-s59-section-194R.txt` and `s60-section-194S.txt` are stored (readings POST-C-117) |
| 191 | payroll.md:202 | September 2026 (the month of 17-09-2026) keeps Rs 15,000; Rs 25,000 by S.O. 5109(E) | "no text read says which ceiling" (S43) | none: S.O. 5109(E) was read on 19-11-2026 but is not stored in `sources/` |
| 192 | payroll.md:202 (gratuity entry) | Gratuity ceiling Rs 20 lakh carried from S.O. 1420(E) under s.164(2)(a); base under s.2(88) | legal reading (S50) | texts stored (`labour-codes/gratuity-so-1419e-and-1420e-2018-03-29.txt`, `code-on-social-security-2020.txt` s.53, s.164); READ and built 25-12-2026 (POST-C-132): the cap by s.164(2)(a) and the Ministry's answer 129, the base by the leaving date |

## `CLAUDE.md`

| # | file:line | the statement | grade or wording | stored source? |
|---|---|---|---|---|
| 193 | CLAUDE.md:1264-1279, 08:570, 08:866-869, design-record/payroll.md:210 | Twenty-two states levy professional tax, "probably one or two too high" (Odisha reported repealed from 01-04-2026; Punjab's a development tax) | `[S]`, "reported", "probably" | none (only Maharashtra is stored) |
| 194 | CLAUDE.md:1008-1022 | The §92E variant of the audit-report date: 30 October by arithmetic, "professional sources commonly say 31 October", unconfirmed; and "Explanation (ii) ... substituted by the Finance Act 2020" | "commonly", "unconfirmed" | wording confirmed by `income-tax/ita-1961-s44AB.txt` l.37 ("date one month prior to the due date") and `finance-act-2020-s23-section-44AB.txt` l.16, which shows FA 2020 **inserted** the words "date one month prior to" rather than substituting the Explanation; the 30 or 31 October day stays a reading |
| 195 | CLAUDE.md:1437-1442 | The canonical caption spelling (hyphenated "Short-term", plural "Employee Benefits Expense") was taken "on convergence", Schedule III "could not be reached" | owner decision without a reading | confirmed by `companies-act/companies-act-2013-schedule-iii.txt` Division I l.114 ("Long-term borrowings"), l.119 ("Short-term borrowings"), l.1097 ("Employee benefits expense"); the sentence is stale |

Three unmarked statements in CLAUDE.md that rest on a text not stored (not counted above):

- CLAUDE.md:739-746: the proviso to Rule 3(1) of the Companies (Accounts) Rules 2014 requires an edit log, and TallyPrime's edit log cannot be switched off yet lets a voucher be deleted. Only Rule 12 of those Rules is stored (`companies-act/accounts-rules-2014-rule-12.txt`).
- CLAUDE.md:1246-1253: "ESI contributions round up to the next whole rupee", quoted from "ESIC's filing manual". The manual is not stored. The stored 2026 EPF, EPS and EDLI Schemes round to the NEAREST rupee (`epf-scheme-2026-gazette-473-2026-06-29.txt` l.3734), which is a different rule for a different contribution.
- CLAUDE.md:780: Notification 66/2017-Central Tax removed the tax on advances for goods. It is not stored.

---

## What to do with this (suggestions, nothing done)

1. Correct the 14 statements a stored text contradicts (X1 to X15, less X9, whose source is not stored). X1 (Rule 26), X12 (ERI bank guarantee), X13 (s.115JC(5)) and X15 (ESI base) are the ones a decision or a computation rests on.
2. Re-grade the confirmed rows in the record that still calls them `[S]` or unread: rows 2, 7, 17, 19, 22, 30, 38, 54, 58, 59, 63, 67, 70, 125, 161, 162, 167, 168, 174, 175, 179, 182-185, 195. Several of them are `VERIFIED = False` flags in the code that a build item could now turn.
3. Fetch, in this order, the texts most of the open rows wait on: the DPDP Rules 2025 (rows 82-96), Protean's statement file specification and the s.393 payment-code annexure (rows 31, 46, 130-131), the DTAA texts for the treaty ceiling (row 47), S.O. 5109(E) into `sources/` (rows 57, 191), Notification 78/2020 (row 170), and each levying state's PT notification (row 193).
