> First pass of 17-12-2026, made read-only for the no-assumption sweep (POST-A-732); see [README.md](README.md). Every row is re-read from its source before anything changes on it.

# POST-A-732: first list of ledger lines that state a statutory point without a source, or carry an unconfirmed marker

Written 17-12-2026 (IST) from a read-only pass over the repository (worktree at the head checked out that day). Nothing in the ledger was changed. This is the ledger half of POST-A-732's first list; the product half (registries, [S]/[U] grades in code, fallbacks, screen sentences) is not in this file.

## How the list was made

- Every open line (`- **ID**`) of the twelve ledger files was extracted (475 lines), plus the 55 questions of `owner-list.md` section 4 (S1 to S55).
- A line is FLAGGED when it states a statutory point, rate, threshold, due date, figure or legal reading (not a code fact or a product decision) and either names no source it was read from (a file under `docs/compliance/sources/`, a named notification or section read on a date, `readings-2026-12-15.md`, or a primary text), or carries a marker word: `[S]`, `[U]`, reported, reportedly, commonly, probably, assumed, believed, recalled, from memory, recollection, search summary, medium or low confidence. A citation of `docs/compliance/01` to `08` or of CLAUDE.md alone was not counted as a source, because those are derived documents.
- A line that only names a section as a label, or that already says the point is unread and names what would settle it, was not flagged unless it carries a marker word.
- Owner-list questions were flagged only where the question itself states a figure or reading as fact, or carries a marker.
- The last column was checked by grep against `docs/compliance/sources/` (and `readings-2026-12-15.md`) where cheap: **yes** = a stored text holds the point; **partly** = a stored text holds part of it; **no** = nothing stored holds it; **not checked**.
- Two side lists close the file: lines whose marker word is benign (it names code, an operation, a refuted claim, or is negated, such as "not assumed"), and lines that state a commercial or vendor figure without a source (outside the statutory core, listed for the owner to decide).

## Counts

- Open ledger lines read: **475**; owner-list section 4 questions read: **55**.
- Ledger lines flagged: **93**; owner-list questions flagged: **9**; total **102**.
- A stored source could confirm it now: **yes 41**, **partly 31**, no 29, not checked 1 (ledger lines alone: yes 35, partly 29, no 28, not checked 1).
- Side lists: 41 lines with a benign marker word (no change needed); 10 lines with an unsourced commercial or vendor figure.

| File | Open lines read | Flagged | yes | partly | no | not checked |
|---|---|---|---|---|---|---|
| pre-demo-A-mine.md | 0 | 0 | 0 | 0 | 0 | 0 |
| pre-demo-B-ours.md | 9 | 1 | 0 | 1 | 0 | 0 |
| pre-demo-C-yours.md | 2 | 0 | 0 | 0 | 0 | 0 |
| post-demo-A-mine.md | 160 | 25 | 17 | 6 | 2 | 0 |
| post-demo-B-ours.md | 38 | 7 | 3 | 3 | 1 | 0 |
| post-demo-C-yours.md | 68 | 16 | 4 | 5 | 6 | 1 |
| post-demo-parked.md | 0 | 0 | 0 | 0 | 0 | 0 |
| new-findings.md | 62 | 4 | 3 | 1 | 0 | 0 |
| documents-to-receive.md | 76 | 26 | 8 | 7 | 11 | 0 |
| money-later.md | 24 | 2 | 0 | 2 | 0 | 0 |
| lawyer-later.md | 20 | 11 | 0 | 4 | 7 | 0 |
| marketing-website-later.md | 16 | 1 | 0 | 0 | 1 | 0 |
| owner-list.md | 55 (S1-S55) | 9 | 6 | 2 | 1 | 0 |

## Patterns worth knowing before the rewrite

- **Stale markers beside their own answer.** Several lines still carry the old `[S]`/"reported" sentence after a later reading in the same line, or elsewhere, settled it: POST-B-109 (20/2024-CT), POST-A-067 and S18 (advisory 543), POST-B-145 and S9 (ESIC coverage page), POST-C-129 (Maharashtra amendment PDF received 05-12-2026), POST-C-042 (says 15/2024-CT "not reachable"; it is stored and replaces "half per cent" by "0.25 per cent" from 10-07-2024), POST-B-251 (ERI scheme read 16-12-2026 under POST-C-177), POST-C-150 (EPF ceiling settled by owner-list S43). These need a rewrite only.
- **Lines that contradict a later reading.** POST-C-181 says filing needs a DSC for a company or LLP per Rule 26, which the readings of 15-12-2026 found omitted by Notification 32/2021-CT; POST-B-161 cites EPS para 11(3), superseded by EPS 2026 para 4(2) (POST-A-730); POST-C-125 and POST-B-161 state the Rs 15,000 PF ceiling, which owner-list S43 records as Rs 25,000 from 17-09-2026 (S.O. 5109(E)).
- **The DPDP Rules 2025 and the CERT-In Directions are not held**, so every line resting on DPDP Rule 3, 6, 7, 8, 13, 14 or 15 or on CERT-In's six hours and 180 days (lawyer-later, POST-B-040, POST-B-064, POST-B-261, POST-B-260) has no stored source; the DPDP Act itself is stored and settles only the s.6, s.7(a), s.10, s.12 and s.16 parts.
- **Professional tax and Labour Welfare Fund** lines (POST-C-124, POST-C-134, POST-C-146, POST-C-147, POST-B-159, S9) rest on search fragments; only Maharashtra is stored.

## pre-demo-A-mine.md (Before the demo, A (mine))

No open lines.

## pre-demo-B-ours.md (Before the demo, B (ours))

| ID | the point it states | why flagged | a stored source could confirm it? |
|---|---|---|---|
| PRE-A-004 | Whether the GST portal accepts CGST and SGST differing by one paisa on a line | [S] | partly: e-invoice/generate-irn-api-and-validations.txt (the IRP takes each half as taxable value x rate / 2, no tolerance stated); the GSTR-1 portal's own check no |

## pre-demo-C-yours.md (Before the demo, C (yours))

No line flagged (2 open lines read).

## post-demo-A-mine.md (After the demo, A (mine))

| ID | the point it states | why flagged | a stored source could confirm it? |
|---|---|---|---|
| POST-B-109 | No consolidated month-end self-invoice ([S], tied to withdrawn 8/2017-CT(R)); the same line records 20/2024-CT settling it | [S] (stale beside the reading) | yes: gst-notifications/20-2024-central-tax.txt (already cited in the line) |
| POST-A-061 | GSTR-9 late-fee cap 0.04% / 0.5% of turnover in the State (Notification 7/2023-CT) | notification named, not stored; date read not given | partly: gst-notifications/README.md summarises 07/2023 (read 18-09-2026; file not kept); s.47(2) in gst-acts/cgst-act |
| POST-A-067 | The IRP 30-day limit applies to credit and debit notes too | [S], "reportedly" (stale beside the advisory read 14-12-2026) | yes: gstn-advisories/advisory-543-e-invoice-30-day-reporting-limit-aato-10-crore-2024-11-05.txt |
| POST-A-366 | A revised return (s.139(5)) replaces the original's loss use; updated return (s.139(8A)) open | [S], "unconfirmed assumption" | partly: income-tax/ita-1961-pages-*.txt (s.139); the set-off reading needs a CA or a ruling |
| POST-A-074 | s.32(2) unabsorbed depreciation and s.73A losses carry forward indefinitely | [S] | yes: income-tax/ita-1961-pages-0101-0200.txt (s.32(2)), 0201-0300.txt (s.73A); readings-2026-12-15.md POST-C-089 |
| POST-B-136 | Under-deduction under s.195 disallows the whole expenditure (s.40(a)(i)) | no source named | yes: income-tax/ita-1961-pages-0101-0200.txt (s.40) |
| POST-A-114 | s.32(1)(iia) additional depreciation at 20% and its third proviso | [S], VERIFIED=False | yes: income-tax/ita-1961-pages-0101-0200.txt (s.32); readings-2026-12-15.md POST-A-719 (4) |
| POST-B-148 | Overtime stays out of PF wages, enters ESI wages on the two-month test, is taxable for s.192 | no source named | partly: labour-codes/code-on-social-security-2020.txt (s.2(88)); the ESI two-month test no |
| POST-B-185 | Schedule III Division II splits doubtful receivables into SICR and credit impaired | no source named ("needs reading first") | yes: companies-act/companies-act-2013-schedule-iii.txt (Division II) |
| POST-B-199 | CGST s.15(2): incidental expenses are value of supply and take the principal supply's rate | no source named | partly: gst-acts/cgst-act-2017-consolidated (s.15(2), s.8); the rate reading may need a circular |
| POST-B-200 | GST rates were rationalised on 22-09-2025 | no source named | yes: gst-notifications/09-2025-central-tax-rate.txt |
| POST-B-107 | The 22-09-2025 re-rating of HSN codes | no source named | yes: gst-notifications/09-2025-central-tax-rate.txt |
| POST-B-210 | First proviso to s.16(2) covers "bill to ship to" | no source named | yes: gst-acts/cgst-act-2017-consolidated (s.16(2)) |
| POST-B-221 | A same-registration transfer moves on a Rule 55(1)(c) challan; a cross-registration one at a Rule 28 value | no source named | yes: gst-notifications/cgst-rules-consolidated (Rules 28, 55) |
| POST-B-223 | A s.17(5)(h) stock write-off reverses the credit taken | no source named | yes: gst-acts/cgst-act-2017-consolidated (s.17(5)(h)) |
| POST-B-187 | Companies Act s.128 requires accrual for companies; IT Act s.145/44AA | no source named | partly: income-tax/ita-1961-pages-0601-0700.txt (s.145), 0101-0200.txt (s.44AA); Companies Act s.128 not stored |
| POST-B-261 | DPDP Rule 14 requires the means of exercising rights to be published | no source named (grievance limit already called unconfirmed) | no: DPDP Rules not held |
| POST-B-159 | Labour Welfare Fund in 16 states | no source named for the count | no |
| POST-B-095 | GST three-year filing bar; enforcement date an [S] constant; s.39(11) proviso | [S] | yes: gstn-advisories/advisory-540 and advisory-607 (barring after three years), income-tax/finance-act-2023.txt (s.39(11)) |
| POST-B-099 | CMP-08 by the 18th after the quarter (Rule 62); GSTR-4 annual 30 June from FY 2024-25 (12/2024-CT); GSTR-9C 31 December, Rs 5 crore (Rule 80(3)) | [S], [S-gov] | yes: gst-notifications/12-2024-central-tax.txt, cgst-rules-consolidated (Rules 62, 80), 15-2025-central-tax.txt (9C exemption) |
| POST-B-100 | Rule 37A (26/2022-CT): reverse by 30 November where the supplier has not filed GSTR-3B by 30 September | notification named, not stored | yes: readings-2026-12-15.md POST-C-060 (Rule 37A dates) |
| POST-B-102 | ISD registration compulsory from 01-04-2025 (Finance Act 2024, Notification 16/2024-CT) | [S] | partly: income-tax/finance-act-2024-interim.txt (CGST ISD amendments); 16/2024-CT (the date) not held |
| POST-B-111 | Rule 43 provisos cut credit five percentage points a quarter when a capital good changes use | [S] ("all [S]") | yes: gst-notifications/cgst-rules-consolidated (Rule 43); readings-2026-12-15.md POST-C-054 |
| POST-B-119 | Under the 2025 Act s.139 maps to s.263; returns from 2027 for tax year 2026-27 | [S], "could not be confirmed" | yes: income-tax/income-tax-act-2025-navigator.txt (139 to 263), income-tax-act-2025.txt |
| POST-B-161 | EPS para 11(3) higher-pension option (SC 2022); EPS wages stay at Rs 15,000 | no source named; para superseded per readings (POST-A-730) | yes: labour-codes/eps-scheme-2026-gsr-527e-2026-06-29.txt (para 4(2)); Rs 15,000 out of date per owner-list S43 |

## post-demo-B-ours.md (After the demo, B (ours))

| ID | the point it states | why flagged | a stored source could confirm it? |
|---|---|---|---|
| POST-B-040 | DPDP Rule 6 lists encryption and masking among safeguards | no source named | no: DPDP Rules not held |
| POST-B-064 | DPDP Rule 6 lists backups among safeguards; CGST Rule 46(b) bars reusing an invoice number | no source named | partly: gst-notifications/cgst-rules-consolidated (Rule 46); DPDP Rules no |
| POST-B-113 | E-way bill API access: Rs 500 crore and above direct or GSP, Rs 100-500 crore GSP only | no source named (doc 08, Sept research) | partly: e-invoice/nic-api-onboarding-page.txt holds the e-invoice tiers; eway-bill-api-prerequisites-and-onboarding.txt gives none |
| POST-B-114 | E-invoice production direct API only above Rs 500 crore, Rs 100-500 crore GSP only; 24-hour IRN cancellation | no source named (doc 02, 08) | yes: e-invoice/nic-api-onboarding-page.txt, nic-api-faqs-page.txt (500 crore split) |
| POST-B-145 | ESI ceiling Rs 21,000 and Rs 25,000 for persons with disability, revised July 2019 | [S] (research text kept beside the 16-12-2026 confirmation) | yes: labour-codes/esic-coverage-page-reviewed-2025-04-04.txt (already cited in the line); the July 2019 date no |
| POST-B-248 | GSP empanelment closed; turnover bar Rs 10 crore, Rs 5 crore, then Rs 50 lakh; GST API consent 6 hours to 30 days | "reported", "uncorroborated", "almost certainly" | partly: gstn-partner/gsp-eligibility-batch-5.txt (average turnover at least Rs 50 lakh); consent duration no |
| POST-B-251 | ERI eligibility: company with net worth Rs 1 crore, or a CA, advocate or CS firm; ISA/CISA certificate, IP whitelisting | [S], [U] ("all grades are [S]/[U]") | yes: income-tax/cbdt-notification-210-2007-eri-scheme.txt, cbdt-notification-70-2009-eri-scheme-amendment.txt (read 16-12-2026 under POST-C-177, which also drops the IP and certificate claims) |

## post-demo-C-yours.md (After the demo, C (yours))

| ID | the point it states | why flagged | a stored source could confirm it? |
|---|---|---|---|
| POST-C-027 | Whether the GSTR-1 offline utility wants the first or last month of a quarter in "fp" | [S], "reported, not resolved" | yes, since the Returns Offline Tool manual was stored: the quarter ending month. Settled 24-12-2026 (`sentences-gst.md`); the ledger line is to be closed |
| POST-C-039 | Refund working follows Rule 89(4)/(5) | "recalled, medium confidence" | yes, and built on the text 27-12-2026: state-gst/maharashtra-gst-rules-2017-as-on-2026-07-31.txt (Rule 89 with every amendment to that day) and gst-notifications/05-2026-central-tax.txt (paragraph 19 and its forms) |
| POST-C-101 | s.92E audit report date: 30 October by arithmetic, 31 October "commonly" said | "commonly", "unconfirmed" | partly: income-tax/ita-1961-s44AB.txt (Explanation (ii)); a CBDT clarification no |
| POST-C-125 | PF on actual wages above Rs 15,000: EPF Scheme 1952 para 26(6) joint request; admin charge follows the EPF wage | [S] ("every statement of law is [S]-graded"), "assumes" | partly: labour-codes/epf-scheme-2026-gazette-473-2026-06-29.txt, code-on-social-security-2020.txt; the 1952 para 26(6) no; the Rs 15,000 is out of date per owner-list S43 |
| POST-C-132 | Gratuity: cap Rs 20 lakh, 15 days, /26; one-half wage rule applies to gratuity from 21-11-2025 | "secondary sources report"; FAQ "currently Rs 20 lakhs" | partly: labour-codes/gratuity-so-1419e-and-1420e-2018-03-29.txt, code-on-social-security-2020.txt (s.53, s.2(88)), mole-faqs-code-on-wages-2026-01.txt |
| POST-C-133 | ESI base: Position A or B ([U]); half-yearly ESI returns 11 November and 11 May; Rule 50/51 of the 1950 Rules | [U], "probably" (source title), "reported" | partly: labour-codes/esic-implementation-of-the-code-2025-11-28.txt, social-security-central-rules-gsr-344e-2026-05-08.txt; the 11 Nov/11 May returns not found there |
| POST-C-139 | EPF records kept "75 years from the date of entry" (HR commentary) | search figure; line already says unestablished | not checked: labour-codes/epf-scheme-2026-gazette-473-2026-06-29.txt is now held and may carry the record paragraph |
| POST-C-140 | ESI Regulation 66: five years from last entry for the Accident Book | no source named | no: ESI Regulations not held |
| POST-C-143 | Shram Suvidha unified EPFO/ESIC monthly return may exist | [U] | no |
| POST-C-146 | Which of 22 states levy PT: Odisha repealed from 01-04-2026, Punjab a Development Tax, Tamil Nadu dates Aug/Jan, returns 31 Oct/30 Apr | [S], [U], "reported", "probably" | no |
| POST-C-150 | ESI Rs 21,000 since 01-07-2019 (Rs 25,000 disability); raise to Rs 25,000-30,000 "reported"; EPF ceiling to Rs 25,000 cleared | [U], "reported" | yes: ESI from labour-codes/esic-coverage-page-reviewed-2025-04-04.txt; EPF settled by owner-list S43 (S.O. 5109(E), Rs 25,000 from 17-09-2026, read 19-11-2026; the copy is not under sources/), so the [U] text is stale |
| POST-C-168 | ERI duties: verification by the taxpayer under s.140, a 7-day service-request window, ISA/CISA certificate | no source named (doc 07, Sept research) | partly: income-tax/cbdt-notification-210-2007-eri-scheme.txt (duties); the 7-day window and ISA/CISA no (POST-C-177 says the page asks an audit report) |
| POST-C-171 | A CPC-TDS filing API may exist (test-dev.tdscpc.gov.in) | [S], [U] | no |
| POST-C-179 | Whether the Third Party Software Utility registration issues the SW id | [S], [U] | yes: income-tax/efiling-third-party-software-utility-developer-manual.txt (a Software Provider Id is mailed after ITD approval) |
| POST-C-181 | Filing needs a DSC for a company or LLP and EVC otherwise, per Rule 26 | no source named; contradicted by the readings of 15-12-2026 | yes: gst-notifications/32-2021-central-tax.txt (readings POST-C-176/190: the company-DSC proviso omitted from 01-11-2021) |
| POST-C-192 | Neither Udyam nor Shram Suvidha has a public API | [U] | no |

## post-demo-parked.md (Parked)

No open lines.

## new-findings.md (New findings)

| ID | the point it states | why flagged | a stored source could confirm it? |
|---|---|---|---|
| POST-A-610 | s.80JJAA: 30% of additional employee cost for three years | no source named (text "read first", not yet) | yes: income-tax/ita-1961-pages-0301-0400.txt (s.80JJAA) |
| POST-A-611 | s.44AB clauses (c)-(e) are the presumptive limbs 44AD(4)/(5), 44ADA, 44AE, 44BB, 44BBB; audit carries s.271B | no source named | yes: income-tax/ita-1961-s44AB.txt |
| POST-A-612 | s.194Q applies only to a buyer whose preceding-year turnover exceeded the limit | no source named | yes: income-tax/ita-1961-pages-0701-0800.txt (s.194Q, Rs 10 crore) |
| POST-A-476 | Filing classes from doc 08 (Sept 2026): IRN/EWB direct API, GST via GSP, ITR via ERI, PT "22 state systems", MCA second DSC | September research, not re-read (doc 08 only) | partly: docs/compliance/09 grades each READ or SEPT; e-invoice/*, gstn-partner/*, income-tax/efiling-eri-* hold the READ ones; PT count no |

## documents-to-receive.md (Documents to receive)

| ID | the point it states | why flagged | a stored source could confirm it? |
|---|---|---|---|
| POST-C-129 | Maharashtra PT: 28-02-2026 amendment moved due dates from month-end to the 15th; Rule 11 annual return below Rs 1,00,000 | [S], "reportedly", "reported" (Rule 11 part was read 30-11-2026) | yes: state-professional-tax/maharashtra-pt-amendment-rules-2026-02-28.pdf (received 05-12-2026); West Bengal and Tamil Nadu no |
| POST-C-124 | PT slabs: Tamil Nadu H2 2024-25 schedule 180/425/930; Karnataka Rs 25,000 threshold; West Bengal; Maharashtra after 2024 | "reported inconsistently", "corrected from knowledge", "not independently confirmed" | partly: state-professional-tax/maharashtra-pt-rate-schedules.txt; Karnataka, TN, WB no |
| POST-C-050 | GST interest divisor 365 even in a leap year; GSTR-7 Rs 25/day max Rs 1,000; GSTR-8 Rs 100/day max Rs 5,000; GSTR-4 caps | [S] (365 divisor); late-fee figures partly read 30-11-2026 | partly: gst-notifications/23-2024-central-tax.txt, 21-2021-central-tax.txt, gst-acts/cgst-act (s.47, s.50); the 365 divisor no |
| POST-C-042 | Composition rates "from memory" (1%/5%/6%), e-commerce TCS band "reportedly" 15/2024-CT, IFF Rs 50 lakh cap [S]; stale beside its own 30-11 reading | [S], "from memory", "reportedly"; says 15/2024-CT "not reachable" | yes: gst-notifications/15-2024-central-tax.txt (half per cent replaced by 0.25 per cent, 10-07-2024), cgst-rules-consolidated (Rules 7, 59); 52/2018 and 2/2019-CT(R) no |
| POST-C-136 | Earlier years' slab rates for s.89 relief: "every figure is [S]-graded" before FY 2020-21 | [S] | partly: income-tax/finance-act-2021-first-schedule.txt, finance-act-2022-first-schedule.txt; FY 2019-20 and earlier no |
| POST-B-162 | Bonus forms: Form C under Rule 4(c), Form D under Rule 5 of the Payment of Bonus Rules 1975; Rs 7,000 base | no source named | partly: labour-codes/bonus-calculation-ceiling-so-4710e-2026-08-25.txt (Rs 7,000); the 1975 Rules no |
| POST-B-163 | AS 15 normally wants an actuarial valuation, not the Gratuity Act formula | no source named | partly: icai/README.md cites the Compendium (AS 15 not recorded as read) |
| POST-B-120 | ITR e-verify in 30 days (Notification 5/2022); ERI consent 7 days to 1 year (+6 months), 7-day verification; GST API consent 6 hours to 30 days | [S, per docs 03, 07, 08] | partly: income-tax/cbdt-notification-05-2022-systems-e-verification-30-days.txt (30 days); ERI and GST durations no (gstn-faqs advisory 2025-09-29 gives no duration) |
| POST-B-256 | AOC-4 XBRL mandatory: listed, paid-up Rs 5 crore, turnover Rs 100 crore, Ind AS; once XBRL always XBRL | graded [P] but only doc 04 named; line waits on the rules | no: companies-act/accounts-rules-2014-rule-12.txt delegates the class to a notification; the XBRL Rules 2015 not held |
| POST-A-071 | Finance (No. 2) Act 2024 fork: s.111A 15 to 20%, s.112A 10%/Rs 1 lakh to 12.5%/Rs 1.25 lakh, s.112 20% to 12.5% | no source named (CLAUDE.md only) | yes: income-tax/finance-no-2-act-2024.txt, ita-1961-s111A.txt, s112A.txt, s112.txt |
| POST-A-267 | ESI deposit closed when paid on or before the 15th of the next month | no source named | yes: labour-codes/esic-contribution-page-reviewed-2025-04-04.txt (within 15 days of the month's last day) |
| POST-C-047 | COVID concessions to 13/2017-CT: nil and 9% interest, 01-02-2020 to 31-08-2020 | no source named (to be fetched) | no: 31/2020, 51/2020, 08/2021, 18/2021 not held |
| POST-C-148 | Rule 3(7)(i): SBI rate on the first day of the previous year, published 1 April | no source named (a plan note) | yes: income-tax/income-tax-rules-1962-part-1.txt (Rule 3); 2026 Rules pages 001-400 also name SBI |
| POST-B-198 | Deferred duty: Customs Act s.47(2) proviso with Notification 134/2016-Cus; s.27 refund | no source named | no: customs texts not held |
| POST-C-163 | AA coverage: about 72 banks, 65 of 72 current, FD/RD 40%, 176-179 FIPs | [S] | no (route closed) |
| POST-C-166 | AA ecosystem: 16-18 licensed AAs, PhonePe cancelled 26-08-2025, first-year cost Rs 5-25 lakh | [S] (partly re-read 16-12-2026) | partly: rbi-account-aggregator/nbfc-aa-directions-2025.txt (para 29); the rest no |
| POST-C-170 | MCA XBRL tool V5.0 (July 2025), schema URL under mca.gov.in/V3XBRL/, C&I 2016 taxonomy unchanged | "believed", vendor notes | no |
| POST-C-107 | RPU v1.1 removed three challan fields, v1.2 partly reinstated; FVU licence for SaaS hosting | "reportedly", [U] | no |
| POST-C-127 | An October 2025 ESIC circular puts zero-day filings under scrutiny | no source named (the manual part is dated 11-09-2026) | no |
| POST-C-186 | Whether the MCA V3 offline workbook is macro-enabled or stable | [U] | no |
| POST-C-075 | MSMED: 15 days default, 45 only under a written agreement; s.43B(h) micro and small only | no source named | yes: msmed-act/msmed-act-2006.txt (s.15); s.43B(h) in income-tax/ita-1961-pages-*.txt |
| POST-C-104 | Trust fixture with 85% application (s.11) | no source named | yes: income-tax/ita-1961-pages-0001-0100.txt (s.11) |
| POST-C-119 | UAE and Singapore treaties have no FTS article | no source named | no: treaty texts not held (POST-A-727) |
| POST-C-134 | PT fragments: Gujarat nil below Rs 12,000; Telangana and AP nil to Rs 15,000 then 150/200; Kerala half-yearly capped Rs 1,250; 18 unmodelled states | "search gives fragments" (search summary), no source named | no |
| POST-C-135 | Bonus computed on Rs 7,000 or the minimum wage, whichever is higher | no source named | yes: labour-codes/bonus-calculation-ceiling-so-4710e-2026-08-25.txt; code-on-wages-2019-bonus-sections.txt s.26(2) |
| POST-C-147 | Sixteen states levy Labour Welfare Fund | no source named for the count | no |

## money-later.md (Money, later)

| ID | the point it states | why flagged | a stored source could confirm it? |
|---|---|---|---|
| POST-B-062 | NIC e-invoice production whitelists up to 4 Indian static IPs (4-5 days); ERI production at most 4 | "Reported", "reportedly", [U] | partly: NIC yes, e-invoice/nic-api-onboarding-page.txt (4 IPs, 4-5 days); ERI no (efiling-external-agency-onboarding.txt gives no number) |
| POST-B-249 | NIC e-invoice production allows at most 4 static IPs; ERI production "probably" needs one | "probably", no source named | partly: NIC yes, e-invoice/nic-api-onboarding-page.txt; ERI no |

## lawyer-later.md (Lawyer, later)

| ID | the point it states | why flagged | a stored source could confirm it? |
|---|---|---|---|
| POST-B-259 | DPDP Rule 3 standalone notice, in force 13-05-2027; IT SPDI Rules 2011 privacy-policy duty | "medium confidence", "recalled", no source named | no: DPDP Rules 2025 and SPDI Rules not held (readings POST-C-197) |
| POST-B-263 | Whether a CA's checklist fits DPDP s.7(a) "voluntarily provided" is disputed; s.6 consent elements | [S] | partly: dpdp/dpdp-act-2023.txt holds s.6 and s.7(a); the dispute itself needs counsel |
| POST-B-266 | DPDP Rule 6 requires safeguards flowed down to a processor by contract; date 13-05-2027 | no source named | no: DPDP Rules not held |
| POST-C-003 | Proviso to Companies (Accounts) Rules 2014 Rule 3(1) requires an edit log | no source named (a counsel question) | no: Rule 3 of the Accounts Rules not stored (only Rule 12) |
| POST-B-051 | DPDP Rule 7: Board notice without delay, then within 72 hours; CERT-In six-hour and 180-day directions | [S] | no: DPDP Rules and CERT-In Directions not held |
| POST-B-061 | CERT-In Directions expect ICT logs kept 180 days within India | "understood to", "searched, medium-high confidence" | no: CERT-In Directions not held |
| POST-B-081 | s.7(a) would not cover secondary uses (AI training, analytics) | no source named (doc 06 only) | partly: dpdp/dpdp-act-2023.txt holds s.7(a); the reading needs counsel |
| POST-A-705 | Rule 3(1) proviso edit log keeps who changed what; DPDP right to erasure | no source named | partly: dpdp/dpdp-act-2023.txt (s.12 erasure); Accounts Rules Rule 3 not stored |
| POST-B-271 | DPDP Rule 14 obliges publication of the retention position | no source named | no: DPDP Rules not held |
| POST-B-278 | DPDP Rule 15 negative list and Significant Data Fiduciary designation by notification | no source named | partly: dpdp/dpdp-act-2023.txt (s.10, s.16(1)); Rules 13 and 15 not held |
| POST-B-316 | DPDP Rules 8 and 14 require consent, purpose and retention-expiry tagging | no source named | no: DPDP Rules not held |

## marketing-website-later.md (Marketing website, later)

| ID | the point it states | why flagged | a stored source could confirm it? |
|---|---|---|---|
| POST-B-260 | CERT-In 2022 directions: incident report within 6 hours, logs kept 180 days in India | "reportedly", "searched, medium-high" | no: CERT-In Directions not held |

## owner-list.md (The owner's list, section 4 (questions))

| ID | the point it states | why flagged | a stored source could confirm it? |
|---|---|---|---|
| S9 | ESI ceiling for disabled employees Rs 25,000 "graded [S]"; Odisha "reported" to have repealed PT; Punjab a development tax | [S], "reported" | partly: labour-codes/esic-coverage-page-reviewed-2025-04-04.txt (Rs 25,000, confirmed 16-12-2026 under POST-B-145); PT no |
| S18 | IRP 30-day limit for turnover Rs 10 crore and over from 01-04-2025; "the ledger's source is a research summary" | research summary | yes: gstn-advisories/advisory-543-e-invoice-30-day-reporting-limit-aato-10-crore-2024-11-05.txt (POST-A-067 records S18 answered 14-12-2026; the entry is not marked answered) |
| S21 | The product assumes a revised return's loss use replaces the original's (graded [S]) | "assumes", [S] | yes: income-tax/ita-1961-pages-0001-0100.txt (s.139(5), (8A) and its provisos), 0501-0600.txt (s.140B(2)), income-tax-act-2025.txt (s.263(5), (6)); answered 18-12-2026, POST-A-366 |
| S22 | Unabsorbed depreciation and s.73A losses carry forward with no time limit; set-off against any head except salary | [S], "believes" | yes: income-tax/ita-1961-pages-0101-0200.txt (s.32(2)), 0201-0300.txt (s.73A); readings-2026-12-15.md POST-C-089 |
| S23 | EPF deposit by "the 15th of the next month, with a short grace" (a recollection) | "recollection" | yes: labour-codes/epf-scheme-2026-gazette-473-2026-06-29.txt para 20(1) ("within fifteen days of the close of every month"); grace no |
| S25 | s.112A exemption Rs 1,00,000 before 23-07-2024 and Rs 1,25,000 after; rates 10% and 12.5% | [S], "from recollection", "believes" | yes: income-tax/finance-no-2-act-2024.txt, ita-1961-s112A.txt |
| S26 | Form 3CD clause 32 columns (AY, nature, as returned, as assessed, remarks), as the product "recalls" | "recalls" | yes: income-tax/form-3cd.txt (clause 32), form-3ca-3cd-efiling-schema-v2.5.json |
| S46 | A small client with fewer than 20 employees voluntarily covered may be at 10% | no source named | no: the 10% classes notification not held |
| S53 | Each registration is a distinct person (CGST s.25(4)) | no source named | yes: gst-acts/cgst-act-2017-sections-25-31.txt |

## Side list A: commercial or vendor figures stated without a source

Not statutory, so outside the rule's core; listed because the rule also says no figure is assumed.

| ID | the point it states | why flagged | a stored source could confirm it? |
|---|---|---|---|
| POST-B-268 | Tally installed base 2-3 million; ICAI 98,967 registered firms, 72,696 proprietorships | "reported", "low confidence", "medium" | no |
| POST-B-273 | Vyapar and Zoho prices; audit's Rs 15,000-40,000 per firm per year | "searched, medium confidence", "assumed" | no |
| POST-B-277 | Zoho publishes a 99.9% monthly SLA | "searched, medium-high" | no |
| POST-B-265 | About 100,000 CA firms; stack Rs 40,000-80,000 a year; ceiling 200 firms at Rs 25,000 | no source named (deleted September audit) | no |
| POST-B-007 | Penetration test costs lakhs of rupees | "recalled", "low confidence" | no |
| POST-B-067 | Render Standard plan has 2 GB RAM | "recalled as 2 GB; check" | no |
| POST-C-169 | ASP per-call cost Rs 5 (one vendor), 10 paise to Rs 1 | "reported" | no |
| POST-C-173 | ASP price "reportedly Rs 5"; GSTN auth AES-256-ECB unconfirmed; GSTR-9C "assume portal-only" | "reportedly", "assume", "unconfirmed" | no |
| POST-C-183 | Meta business verification takes 2 to 5 business days, up to 14 | "reported" | no |
| POST-B-258 | A Class 3 DSC costs roughly Rs 850-4,500; an expired DSC is "the commonest cause" of a stalled MCA filing | no source named | no |

## Side list B: marker word present but benign (no change needed)

| ID | where the word sits | why benign |
|---|---|---|
| POST-A-589 | "Not assumed": PF and s.192 treatment of increment arrears is to be read first | marker only in "not assumed"; already says unread |
| POST-A-475 | [S] and [P] defined as grades for the impossibility review | marker used as a definition |
| POST-A-500 | code "assumes" the amr list | code fact, not statutory |
| POST-A-521 | month the pension share stops "not to be assumed" (S44) | marker only in "not to be assumed"; already says unread |
| POST-A-725 | regime-election code "assumes" Form 10-IEA; rule 136 read | code fact; sourced to readings-2026-12-15 |
| POST-A-726 | "nothing on the platform is assumed"; each point sourced to readings-2026-12-15 | marker in the owner's rule |
| POST-A-730 | "the reported one-year transition was never brought into force" | "reported" names a refuted claim; sourced |
| POST-A-732 | the rule's own line | marker words quoted |
| POST-C-225 | naming brief "assumes no legal reading" | marker negated |
| POST-A-522 | "very probably wrong" judges the product against EPFO's FAQ (sourced) | judgement, sourced |
| POST-A-656 | "search engine" names a refuted FAQ; "not assumed" | marker names a correction |
| POST-A-415 | "reported rows" (code) | code word |
| POST-A-078 | "reported beside it" (code) | code word |
| POST-B-137 | "a reported adjustment" (code) | code word |
| POST-B-138 | "reported skipped" (code) | code word |
| POST-B-175 | "never from memory" (method) | marker negated |
| POST-B-241 | "not from memory" (method) | marker negated |
| POST-C-018 | "assume" (an operations check) | not statutory |
| POST-C-080 | "assumes", "reported" (code) | code words |
| POST-C-086 | "reported, never zero" (code) | code word |
| POST-C-200 | "search engine" describes the research awaiting re-verification | the line is the re-verify task |
| POST-B-001 | "assumed a staging environment" (operations) | not statutory |
| POST-B-050 | "reported build" (code) | code word |
| POST-B-085 | [S] grade on Groq's request hints (vendor API behaviour) | vendor fact, not statutory |
| POST-A-172 | "production reported" (a library defect) | not statutory |
| POST-C-009 | "reported-exposure category" (code) | code word |
| POST-C-016 | doc "assumes" Cloudflare's production branch | operations |
| POST-C-022 | vendor dashboard steps written "from memory" | operations, not statutory |
| POST-C-079 | key names "must not be assumed" | marker negated |
| POST-C-138 | "a pattern written from memory would refuse" | marker negated |
| POST-C-172 | the enquiries would close the [U] items of docs 02 and 03 | refers to other documents' grades |
| POST-C-194 | "nobody may write it from memory" | marker negated |
| POST-A-367 | "reported" (code) | code word |
| POST-A-368 | "nothing is assumed"; S35 pending | marker negated; already says unread |
| POST-A-084 | form numbers "read from the text, not assumed" | marker negated |
| POST-B-086 | "no figure is assumed" (AI budget) | marker negated |
| POST-B-133 | codes not "written from memory" | marker negated |
| POST-B-342 | which companies follow Ind AS "is not assumed" | marker negated |
| POST-B-059 | "/health reported drift" (operations) | code word |
| S45 | "very probably wrong" judges the product against EPFO's FAQ | judgement, sourced |
| S43 | "as reported": the S.O. 5109(E) copy was compared with the e-Gazette's and matches | marker names a confirmation |

## Limits of this pass

- Judgement on "states a reading" versus "names a section as a label" was made line by line from condensed views (the sentences carrying a section, figure or marker) and full text where unclear; a second reader may move a few low-priority lines either way.
- The design records the ledger cites were not swept here.
- "yes" means the stored text holds the point, found by grep and a short read; it is not yet a confirmed reading. Each still has to be read and cited in the line's own rewrite.
