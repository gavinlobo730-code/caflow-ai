# MCA, EPFO and ESIC — where there is no API at all

Confidence grades and the sourcing caveat: see `00-how-to-read-this.md`.
**No primary source was read directly.**

---

## 0. The answer, first

| Body | Can software file programmatically? | Realistic ceiling |
|---|---|---|
| **MCA / ROC** | **No.** No API programme of any kind. No GSP-equivalent. | Generate the XBRL instance + prepare form data; a human logs into MCA21 V3, uploads, affixes DSC, pays. |
| **EPFO** | **No.** No employer-facing API for ECR upload, challan generation, UAN allotment or KYC. | Generate a valid ECR `.txt`; the employer uploads on the Unified Portal and pays. |
| **ESIC** | **No.** No API at all — the most clearly closed of the three. | Generate the monthly-contribution Excel; the employer uploads at esic.gov.in and pays. |

**Unlike GST, there is no programme to join.** No empanelment, no sandbox, no
published specification, no commercial gate that could be paid to open. The gap
between "we prepare a perfect file" and "we file" is **a human with a browser and
a DSC**, and it is not a coding problem.

Two honest qualifications:

1. **Absence of evidence.** It can be shown that no official API is documented or
   advertised; it cannot be proven none exists behind an unpublicised agreement.
   But the vendor ecosystem uniformly describes prepare-then-upload, which is
   what you would expect if none existed.
2. **Undocumented private endpoints exist and are not usable.** The MCA XBRL
   validation tool's pre-scrutiny step calls MCA servers; portals obviously have
   internal APIs. Reverse-engineering them would be unsupported, would breach
   portal terms, and would break without notice. **Out of scope on exactly the
   same grounds CLAUDE.md rules out net-banking screen-scraping.**

---

## 1. MCA / ROC

### What is prepared here `[P]`

A company's AOC-4, MGT-7 and ADT-1 (`domain/mca/annual_filing_pack`), and an LLP's Form 8 and Form 11 (`domain/mca/llp_form_8`, `llp_form_11`, `llp_filing`; POST-A-614), each to the last click: the CA types or uploads it on the portal and records the SRN here. The LLP forms follow the text of 2022 and MCA's kits of May 2024 and March 2022 (`sources/partnership-and-llp/`, `sources/mca-instruction-kits/`).

### V3 migration — complete

- **Set 1, 9 forms, live 31 August 2022** (DIR-3 KYC, CHG-*, DPT-3/4). `[P]`
- **Set 2, 56 forms, January 2023.** `[P/S]`
- **Lot 3, the final 38 company forms, live 14 July 2025** — including **13
  annual filing forms** (AOC-4, AOC-4 XBRL, AOC-4 CFS, MGT-7, MGT-7A, CSR-2) and
  **6 audit forms** (ADT-1/2/3, CRA-2/4). `[P]`

**Nothing remains on V2.** ⚠️ V2 was reportedly fully decommissioned **30 June
2026**, with master data, form tracker and DSC association going dark in phases
from mid-May 2026. `[S]` Sources conflict on whether "V2 shut down" means 2025 or
2026; the reconciliation that fits all of them is that *company e-filing* stopped
on V2 in June 2025 and the *residual read-only surfaces* went in June 2026. **That
reconciliation is inference, not sourced.** `[U]`

> **Worth a grep:** anything in the product still pointing at V2 `mcafoportal`
> URLs is broken.

### Is there a filing API? No.

**No official MCA API documentation, no developer portal, no partner programme,
no registration path** for third-party filing. `[S — searched specifically]`

⚠️ Several SEO/AI-generated posts assert "MCA V3 features API integration for
professionals". **Treat as false or badly worded.** They are almost certainly
describing MCA's *inbound* integrations — SPICe+/AGILE-PRO-S at incorporation
genuinely does talk to PAN/TAN, GSTN, EPFO, ESIC and banks, but that is **MCA
calling them**, not vendors calling MCA — plus V3's internal prefill. One such
page lists MCA V3 as integrating with "Income Tax, GST, EPFO, ESIC, DPIIT, Banks,
Aadhaar, DigiLocker", which is exactly the SPICe+ story.

### The offline utility — the closest thing to a machine interface

For Lot-3 annual forms, V3 offers both an online web form and an **offline Excel
utility**: `[S]`

1. The user starts the filing on the portal and enters basic details.
2. **The portal generates and serves a pre-filled Excel**, populated with
   prior-year financials and company data.
3. The user completes it offline.
4. The user uploads it back for validation and submission.

Prefilled prior-year figures can be edited but require a mandatory reason.
**Because the workbook is issued by the portal per filing, software cannot
originate one** — the realistic play is *populate a downloaded workbook*, not
*mail one in*.

⚠️ **Whether that is feasible or fragile could not be established** `[U]`:
unknown whether the workbook is macro-enabled, password-protected, or has a
stable cell layout across versions. Needs hands-on inspection of a real download.

### XBRL — the one genuinely machine-facing artefact

**Who must file AOC-4 XBRL** — Rule 3(1), Companies (Filing of Documents and
Forms in XBRL) Rules 2015: listed companies **and their Indian subsidiaries**;
paid-up capital **≥ ₹5 crore**; turnover **≥ ₹100 crore**; or any company
required to prepare them under **Ind AS**. Exempt: NBFCs, housing finance, banking
and insurance; not the power sector, whose exemption ended on 7-11-2017. Read
whole 29-12-2026 (G.S.R. 1372(E)); `domain/mca/xbrl_class` works it out. The rule
does not say a company that once filed in XBRL must go on doing so: the 2015
text's limb for companies "hitherto covered" was dropped in 2017.

**Two taxonomies for AOC-4** — **C&I** (the AS/Indian-GAAP one) and **Ind AS** —
chosen by reporting framework. **CRA-4** uses the separate **Costing** taxonomy.

**The confirmation that matters:** MCA released **XBRL Validation Tool V5.0**
around **12 July 2025**, and the announcement carried an explicit note addressed
to software vendors: `[P]`

> "For Software Vendors: Please ensure that the latest schema URL is used for the
> new MCA XBRL Validation Tool for all applicable taxonomies"

MCA's own filing manual states companies may create XBRL documents in-house or
via a third party, that stakeholders should check software against MCA's
published **Business Rules**, and that **MCA recommends no specific software**.
`[P]`

**So instance documents can be generated programmatically and uploaded
manually.** The workflow:

```
generate instance → validate (offline, MCA tool) → pre-scrutinise (MCA tool,
requires internet — runs MCA's SERVER-side rules) → attach to AOC-4 XBRL on V3
→ DSC → submit
```

The pre-scrutiny step is a real MCA server call **exposed only through the
desktop tool**. It is not a documented API and must not be treated as one.

⚠️ No evidence of a version newer than V5.0 was found, but the download page
could not be read. **Verify the current tool version and schema URLs before
writing any generator** — the vendor note exists precisely because these move.

> **Recommendation: version the taxonomy/schema URL the way the rate registries
> are versioned** — a `LATEST_VERIFIED` marker plus a hand-download step. That is
> exactly the ITR JSON schema pattern already in CLAUDE.md §2, and for the same
> reason: it cannot be generated or inferred, somebody downloads it.

### DSC

**Class II or Class III, by the rule.** Rule 8(4) of the Companies (Registration Offices and Fees) Rules 2014 (stored) requires a DSC "of class II or Class III specification"; whether the V3 portal accepts only Class 3 in practice is not stored (corrected 17-12-2026, POST-A-732: this said "Class 3 mandatory"). `[P]` Associated on V3 under MCA Services → DSC Services →
Associate DSC, with different flows for **Director**, **Professional (CA/CS/CMA,
needs membership number)**, **Authorised Representative** and **Nodal officer**.
Only a **Business User** can associate a DSC. Where a form needs several
signatures, **each signatory affixes their own**. `[S]`

⚠️ Reported 15-day (upload signed PDF against the SRN) and 7-day (pay) windows
are secondary-source figures that may vary by form. **Verify before encoding them
as deadlines.** `[U]`

**Who signs what was NOT re-verified in this research** `[U]` — the general
position (AOC-4 by a director with CFO/CS where appointed, certified by a
practising professional; MGT-7 by a director and CS or PCS, with MGT-8 for larger
companies; ADT-1 filed by the company not the auditor; DIR-3 KYC by the director
and certified) should be checked against the Rules before it goes anywhere.

**Either way, the design implication holds:** the DSC is a hardware token in a
physical person's possession, and that person is usually the **client's**
director, not the CA. Same shape as GST signing and AA consent — *software
prepares, a named human signs*. Plan the UX around handoff and evidence of
handoff, never automation.

### Read APIs / company data

| Route | What | Notes |
|---|---|---|
| V3 master data lookup | company/LLP master data, DIN, charge index | Free, **web UI not an API** `[S]` |
| View Public Documents | actual filed documents | Paid; a ₹100/company figure appeared but is **unverified and likely stale** `[U]` |
| **data.gov.in OGD dataset** | bulk company master data — CIN, name, status, class, capital, RoC, activity | **MCA's genuine open-data publication.** ZIP bulk download. **Point-in-time snapshot, not live** — do not use for status checks `[P]` |
| Commercial resellers | Probe42, Signzy, Karza, Tofler, FileSure | License or scrape; **MCA endorses none** `[S]` |

### Operational reality — plan for the portal being down

- **A fire at the MCA21 data centre on 5 June 2026** forced a DR switchover and
  degraded services during a peak filing window. `[P — MCA's own account]`
- **General Circular 03/2026 dated 8 July 2026** extended the Companies
  Compliance Facilitation Scheme 2026 to **31 August 2026**, citing data-centre
  restoration. ICSI sought a further extension on 20 August 2026; **none had been
  notified** as at the sources seen. `[S]`, unconfirmed: the circular is not
  stored, and nothing the product computes rests on it.
- ICSI has filed **repeated representations** about V3 session timeouts, lost
  drafts and attachment failures. `[S]`

> **Any MCA-facing feature must be resumable and must never infer a filing
> outcome from a failed interaction.** The documented record is of instability
> during exactly the weeks the feature would be used.

---

## 2. EPFO

### The ECR file — format confirmed

Plain **text**, **11 fields**, delimiter **`#~#`**: `UAN`, `MEMBER_NAME`,
`GROSS_WAGES`, `EPF_WAGES`, `EPS_WAGES`, `EDLI_WAGES`, `EPF_CONTRI_REMITTED`,
`EPS_CONTRI_REMITTED`, `EPF_EPS_DIFF_REMITTED`, `NCP_DAYS`,
`REFUND_OF_ADVANCES`. `[P — EPFO's own PDF]`

Validations include EPS wages ≤ the wage ceiling, EDLI wages ≤ the wage ceiling,
EPF wages ≥ EPS wages per member, NCP days ≤ days in month. (The ceiling was ₹15,000
until 16-09-2026 and is ₹25,000 from 17-09-2026, S.O. 5109(E), `[P]`; whether the
portal's own validation has moved to the new figure is not confirmed anywhere read:
owner list S43, S48.)

⚠️ One source mentioned a `||` delimiter. **Believed wrong** — `#~#` is what the
ECR 2.0 sources overwhelmingly say.

### PF on wages above the ceiling — an employer's election, `[S]` (payroll-22)

Many employers contribute 12% on the whole PF wage rather than on the ₹15,000
ceiling. EPF Scheme 1952 **para 26(6)** is, as far as this pass could tell, the
provision: a **joint request** of employee and employer to contribute on wages
above the statutory ceiling. **Every statement here is `[S]`** — written from
knowledge, egress being refused — and `domain/payroll/pf_wage_election.py` has
`VERIFIED = False`.

What the product does: it records the **employer's assertion** (migration 477 —
`payroll_employees.pf_on_actual_wages`, an optional date it takes effect, an
optional reference), per employee, never inferred from wages. With it on, the
employee's 12%, the employer's 12% (so the EPF half) and the administrative
charge follow the whole PF wage; the ECR's EPF-wage column is uncapped. **EPS
wages, EPS contribution (₹1,250) and EDLI wages stay at the ceiling for
everyone.** The wage BASE is the same one the capped path uses (Basic + DA
before 21-11-2025, the Code on Social Security s.2(88) aggregate after).

**What nobody has read, and a person must establish before offering this to a
client:**

1. Whether the joint request is **required** in law in every case, what form it
   takes, and whether EPFO accepts it for a given member.
2. Whether the **Code on Social Security 2020** carries para 26(6) forward in
   the same words.
3. Whether EPFO raises the **administrative charge** on the uncapped EPF wage
   for these members (the product assumes it follows the EPF wage).
4. The **higher-pension option** under EPS para 11(3) as the Supreme Court read
   it in 2022 is a different joint option exercised with EPFO and is **not
   modelled**; EPS wages are capped for every member, elected or not.

**Update of 19-11-2026** (EPFO's FAQs on the Revamped ECR, questions 17 and 18, and
EPFO's "Present rates of contribution" sheet, both read): EPFO states that
contribution on wages above the ceiling needs a **joint request** of employee and
employer under para 26(6) (the FAQ: "on the joint request in writing", with the
employer submitting a declaration that it will pay administrative charges on the
higher contribution), and that **the employer then pays the administrative charge
on the higher wages**. So point 3 is answered and the product's assumption stands;
point 1 is partly answered (a joint request in writing is required; its form and
EPFO's acceptance for a given member are not stated); points 2 and 4 are still
open. For a voluntary contribution of the employee's share alone (VPF) the FAQ
says the administrative charge stays on wages up to the ceiling.
`pf_wage_election.VERIFIED` stays False: the Scheme's own text is not read.

**Update of 19-11-2026, night** (the Employees' Provident Funds Scheme, 2026, read from the Gazette): the 1952 Scheme and its para 26(6) were replaced on 29-06-2026. **Para 9(4) of the 2026 Scheme** says "any employee and his employer may jointly opt in writing, to enrol such employee as a member or allow him to contribute on such wages exceeding wage ceiling limit and thereupon such employee shall be entitled to the benefits and be subject to the conditions of the Fund", the employer paying the administrative charges and complying with all statutory provisions. So point 2 is answered (the paragraph is carried forward), the joint option in writing is the Scheme's own words, and **no officer's allowance is mentioned** (the 1952 text had one); whether the portal still asks for one is in no document read. Para 19 now also puts voluntary contributions by the employee on wages above the ceiling in the Scheme text, with administrative charges on those wages. **Since 25-12-2026 (POST-C-125) `pf_wage_election.VERIFIED` is True of the figures the election moves**: the joint option (para 9(4)), the administrative charge on the whole wage (its proviso, and EPFO's answer 18) and EPS and EDLI at the ceiling are each read from a stored text. Still in no document read, and said on the screen: the form the joint option takes, and whether EPFO has to accept it first. Para 19, the employee's own contribution above the ceiling that the employer need not match, is recorded on its own in the employee's details since 26-12-2026 (POST-A-806, `domain/payroll/voluntary_pf.py`): a rate on the wages above the ceiling or a fixed amount, deducted from the employee and matched by nobody. Not in any document read, and said beside the file: how the portal checks column 9 for such a member, and where the extra administrative charge is raised.

✅ **READ ON 19-11-2026 AND WRONG; FIXED THE SAME NIGHT (POST-A-517).**
`domain/payroll/ecr.py` declared `EPF_CONTRI_REMITTED` as the employee's 12%
**plus** the employer's EPF half (so ₹2,350 / ₹1,250 / ₹1,100 for a ₹15,000
member) and its tests pinned that. EPFO's own User Manual for the Re-engineered ECR
(v3.0, page 8, attached by the owner from EPFO's Revamped ECR page) gives the
sample line `…#~#15000#~#15000#~#15000#~#15000#~#1800#~#1250#~#550#~#0#~#0` for
a ₹15,000 wage and names the columns Employee PF Contribution (7), Employer EPS
Contribution (8) and Employer PF Contribution (9); its sample return statement
(page 10) adds up the same way and its account 1 (page 22) is the employee share
plus the employer share; EPFO's rates sheet says the employer share is the difference of the employee share and the
pension contribution, and the ECR 2.0 Introduction (December 2016) names the columns EE Share Remitted, EPS
Contribution Remitted and ER Share Remitted. So the file this module built carried wrong figures in
columns 7 and 9, and an elected member's line, which followed the same
convention, was wrong in the same way. **Now:** column 7 is the employee's contribution alone (1,800 for a ₹15,000 wage), column 8 the pension share
(1,250) and column 9 is column 7 less column 8 (550), as EPFO's sample has them; the file is refused, by member, when the
employer's PF share it would declare is not the one the payslip and the ledger hold; the hand-off shows the three columns under
EPFO's names and account 1 as columns 7 and 9 together; an elected member follows the same rule (4,800 / 1,250 / 3,550 for a
₹40,000 wage). Whether the portal tolerates a one-rupee rounding difference on a line is not settled by the manual. An ECR
downloaded before this fix carries the old columns and is not to be uploaded.
The Employees' Provident Funds Scheme, 2026 (read 19-11-2026, night) prescribes the return as **Form VII**, "Electronic Challan-Cum-Return" (para 24(2)(ix)), with fourteen columns whose contribution columns come in the same order (8 "Employee PF contribution", 9 "Employer EPS contribution", 10 "Employer PF contribution"), so the fix stands on the Gazette's form too; the form adds three principal-employer columns and drops the refund of advance, and whether the portal's file has changed is not read (owner list S48).

### The Code on Social Security, 2020: what was read from its own text on 19-11-2026 `[P]`

Read section by section from India Code (indiacode.gov.in, the Government's own
site; its API serves each section of the Act as an item). What matters here:

- **s.2(88) wages** and its one-half proviso are as `domain/payroll/wage_base.py`
  has them (see POST-C-121 for what is still open: a notified percentage other
  than one-half, and one-time payments).
- **s.2(89) "wage ceiling"** is the amount notified "for the purposes of becoming a
  member under Chapter III and Chapter IV". **s.16** states the contribution on
  "the wages for the time being payable" and has no cap in its text; where the
  contribution cap sits is for the Scheme (owner list S43).
- **s.2(82) "superannuation"** is the attainment of the age fixed in the contract or conditions of service, and its proviso says
  "for the purposes of Chapter III, the age of superannuation shall be fifty-eight years" (read 19-11-2026, night; an earlier
  pass of this note missed it). The 2026 pension scheme ends membership on attaining the age of superannuation.
- **s.16(1)(a):** the employer's contribution is **ten per cent.** of wages, the
  employee's equal (the employee may pay more, the employer not being bound to),
  and **twelve per cent. applies to establishments or classes the Central
  Government notifies**. So ten per cent. is the statutory base and the 2018
  list of ten-per-cent classes is the classes not so notified (S46).
  **s.16(1)(b):** the pension share is not more than eight and one-third per cent.
  of wages or as notified; **s.16(1)(c):** insurance not more than one per cent.
  or as notified, plus up to one-fourth of it for administration.
- **First Schedule:** Chapter III applies to every establishment of twenty or more
  employees; s.1(5) lets a smaller one be covered by agreement, and s.1(8) keeps
  an establishment covered if its headcount later falls below the threshold.
- **s.143** lets the appropriate Government exempt an establishment or class from
  the provident fund, pension and insurance schemes (three years at first, on the
  schemes' conditions; the employer files returns electronically and pays
  inspection charges as the Central Government directs, s.143(6)).
- **s.164: the EPF Act 1952 is repealed.** Notifications and schemes made under it
  are deemed made under the Code and stay in force until repealed (s.164(2)(a)),
  but **the Employees' Provident Funds Scheme 1952, the Employees' Deposit Linked
  Insurance Scheme 1976 and the Employees' Pension Scheme 1995 remain in force for
  one year from the date of commencement only (s.164(2)(b))**: counted from
  21-11-2025, to **20-11-2026**. s.15 lets the Central Government frame the
  schemes, and s.163 lets it make orders to remove difficulties until two years
  after commencement. **What replaces the three schemes was found and read on
  19-11-2026 (night): the three 2026 schemes below, in force from 29-06-2026, which ended the old ones on that day
  and not at the one-year limit** (S47). Every statement in this note and in the product that cites a paragraph of
  the old schemes cites a replaced scheme (POST-A-525).
- **SUPERSEDED on 29-06-2026 (history only): the Employees' Provident Funds Scheme, 1952 as EPFO publishes it** (80 pages printed from epfo.gov.in on 19-11-2026; it
  names no Code and shows no 2026 amendment) `[P]`: **para 26** limits the contribution to "the amounts payable on a monthly pay
  of [fifteen thousand rupees]" and, in sub-paragraph (6), lets "an officer not below the rank of an Assistant Provident Fund
  Commissioner", on the joint request in writing of the employee and the employer, enroll an employee or allow contribution
  above that figure, on the employer's written undertaking to pay the administrative charges. **para 29** fixes the
  contribution at ten per cent. of "basic wages, dearness allowance (including the cash value of any food concession) and
  retaining allowance (if any)" (twelve per cent. for establishments the Central Government specifies), equal for employee and
  employer, each rounded to the nearest rupee with 50 paise or more counted up. **para 30 and 38:** the employer pays both shares
  and the administrative charge (a percentage of pay fixed by the Central Government) "within fifteen days of the close of
  every month", and sends a monthly abstract within twenty-five days, a Nil return if nothing was recovered. **para 32A:**
  damages of 5, 10, 15 and 25 per cent. a year of the arrears by period of default (under two months, two to four, four to six,
  six or more). The Scheme's base is "pay" (basic wages, dearness allowance, retaining allowance, food concession), not the
  Code's wider definition, which the product applies from 21-11-2025 (S47, POST-C-121).
- **SUPERSEDED on 29-06-2026 (history only): the Employees' Pension Scheme, 1995 and the Employees' Deposit-Linked Insurance Scheme, 1976 as EPFO publishes them**
  (printed 19-11-2026; the pension copy's latest note is of 14-06-2024 and names the Code once, in an inserted 2023 note on the
  higher-pension option; the insurance copy names no year after 2017) `[P]`: the **pension ceiling is in the Pension Scheme**
  (para 3: the contribution is "limited to the amount payable on his pay of fifteen thousand rupees only"; para 6(a): the
  Scheme applies to a provident fund member "whose pay on such date is less than or equal to fifteen thousand rupees") and the
  **insurance ceiling in the Insurance Scheme** (para 7 proviso: limited to "a monthly pay of fifteen thousand rupees"), so all
  three schemes keep Rs 15,000 in their own text. The pension share is 8.33% of pay; membership of the Pension Fund ends "from
  the date of attaining 58 years of age" (para 6, Explanation; 6A), with deferment to 60 at the member's option (para 12(7B)).
  Both schemes require payment within fifteen days of the close of the month and round each contribution to the nearest rupee,
  50 paise counted up; damages on late contributions to either fund are one per cent. of the arrear per month or part (EPS para
  5, EDLI para 8-A). The insurance rate (0.5%) is not in the Scheme text: it is fixed under section 6C of the repealed Act and,
  in the Code, by section 16(1)(c) "as notified".

- **The three 2026 schemes under the Code, read from the Gazette on 19-11-2026 (night) `[P]`:** the Employees' Provident Funds
  Scheme, 2026 (G.S.R. 525(E), Gazette No. 473), the Employees' Deposit-Linked Insurance Scheme, 2026 (G.S.R. 526(E), No. 474)
  and the Employees' Pension Scheme, 2026 (G.S.R. 527(E), No. 475), all of 29-06-2026, made under section 15(1)(a), (c) and (b)
  "in supersession of" the 1952, 1976 and 1995 schemes (the pension one also of the 1971 Family Pension Scheme) and in force on
  publication, with the amendments G.S.R. 847(E) of 25-09-2026 and G.S.R. 890(E) of 15-10-2026 and the corrigenda G.S.R. 802(E)
  and 800(E) of 10-09-2026 (Hindi text only). **The ceiling is the notified wage ceiling in all three, and no Scheme states a
  figure:** provident fund para 18(3), pension para 4(1) and the first proviso to 4(2), insurance para 5(1) ("wages as defined in
  clause (88) of section 2 of the Code, subject to the wage ceiling specified in clause (89)"). **The one Rs 15,000 left is the
  Central Government's own 1.16% pension contribution (G.S.R. 890(E)),** not the employer's share. Rate 12% (10% for notified
  classes), on "wages actually drawn or payable during the month", each contribution to the nearest rupee, 50 paise up (para 18);
  the joint option in para 9(4) with no officer's allowance; voluntary contributions in para 19; the payment and the return
  (Form VII, fourteen columns, para 24(2)(ix)) each within fifteen days of the close of the month (paras 20(1), 24(2)(ix),
  28(3)); a late-return fee of Rs 500 a day capped at the month's administrative charge (para 29(2)); damages of 0.25%, 0.50%
  and 1% of the arrears a month by length of default (para 23); membership of the pension scheme for a person whose wages on
  the day of joining are at or below the notified ceiling and, from 17-09-2026, for a provident fund member with wages at or
  below it on that day (pension para 7(1)(i) to (iii)); the administrative-charge percentage and the insurance rate are fixed
  by notification and stated in no Scheme (S49). Time-limited reliefs in the Annexure: the Employees' Enrolment Campaign, 2026
  (to 31-10-2026), VISHWAS, 2026 and AMNESTY, 2026 (six months from 29-06-2026, extendable by up to six months). Still open:
  the wage month of September 2026 and the portal's file against Form VII (S43, S48, POST-A-516); the ceiling
  notification's own e-Gazette copy was compared on 19-11-2026 (night) and matches its figure and date.
- **The Social Security (Central) Rules, 2026 (G.S.R. 344(E) of 8-05-2026), read from the Gazette on 19-11-2026 (evening) `[P]`:**
  made under sections 154, 155, 158 and 159, in force on publication, superseding twelve earlier sets including the ESI (Central)
  Rules 1950 and the Payment of Gratuity (Central) Rules 1972. **They do not mention the one-half wage rule or any other
  percentage.** Rule 19: ESI employer 3.25%, employee 0.75% of wages payable, each rounded to the next higher rupee (rule 19(2):
  no employer share for up to three years for an employee with a disability, reimbursed by the Government; not modelled).
  Chapter V (rules 31 to 34): gratuity nomination in Form III, application in Form IV within thirty days, the employer's Form V
  notice within fifteen days and payment by the thirtieth day, and a **fixed-term employee whose term expires eligible after one year** (rule 33(1)(a), with the second proviso to section 53(1); the product builds that, and for one who leaves before the term ends shows both readings, the section's five years and the Ministry's one year, POST-C-132).
  Rule 53: registers and the wage slip (Form V of the Wages (Central) Rules, 2026) kept five calendar years, and a unified annual
  return in Form XXIII by 28 or 29 February for the gratuity and maternity chapters. Rule 5: registration on the Shram Suvidha
  portal, the registration number quoted on all documents. Rule 65: exemption needs 500 contributory members and Rs 50 crore. No
  provident fund return, UAN or due-date rule is in them (the 2026 Scheme has those). **Gratuity: the Payment of Gratuity Act 1972 is
  repealed by section 164(1) of the Code and section 53 governs; the cap is "such amount as may be notified" and no notification
  under section 53 has been read; the 2018 figure is kept in force by section 164(2)(a), and the Ministry says it remains
  (POST-A-526, POST-C-132).**

### ⭐ The revamped ECR — VERIFIED, effective wage month September 2025

**VERIFIED 2026-09-04**, including a search for a deferral or relaxation. The
launch had one, it has expired, and enforcement is fully live.

**Two circulars, not one**: the launch circular of **26 September 2025**, and a
**FAQ circular of 8 October 2025**. `[P/S]`

**The file format did NOT change** — confirmed by EPFO's own material and by a
payroll vendor answering exactly this question. The `.txt` layout and the 11-field
`#~#` schema are unchanged; employers upload the same file. **Only the workflow
and the validations changed.** `[P/S]`

What did change:

1. **Return and payment are separated, and ordered.** The employer must
   **submit and approve the return FIRST**, and only then generate the challan
   and pay. Two states per month, in sequence.
2. **Sequential month-wise filing is enforced by blocking**, not advised.
   *"You cannot file for October if September is still pending."* `[S]`
   There was an **initial four-month relaxation** at launch; after it, the system
   blocks a Regular Return for a month unless the data from **four months prior**
   is fully filed and validated. From wage month September 2025 that relaxation
   expired around January 2026 — **it is fully live now**.
3. **Pending pre-September-2025 months must also be filed through the revamped
   system** (FAQ 3, circular 08-10-2025).
4. **THREE return types**, which the first research pass under-described:
   - **Regular** — contributions for all active members for a wage month;
   - **Supplementary** — to add employees registered *after* that month's
     Regular Return was approved;
   - **Revised** — to correct wages or contribution details already submitted.
5. **§7Q interest and §14B damages are auto-computed by EPFO** and surfaced in
   the *Due Deposit Balance Summary* at challan generation. **§7Q interest is
   payable with the principal**; **§14B damages may be paid forthwith or
   later** — an option, not the same obligation.
6. **System-based validations** now reject what previously passed silently —
   wages, UAN validity, ineligible pension contributions.

> **What this means for the code — BUILT, migration 335** (task #122).
>
> `GET /runs/{run_id}/ecr` used to build a file **per run**, with no notion of
> return type and no notion of month sequence, so it could hand a CA a
> perfectly-formed October file while September was outstanding and call that
> done. The file was never wrong — the format did not change — but the upload
> would be refused.
>
> What now exists:
>
> - **`public.epfo_ecr_filings`** records what the CA actually filed, per wage
>   month and return type, typed in from the portal. Nothing observes a filing,
>   because there is no EPFO API; nothing infers one either, and in particular
>   finalising a run is NOT treated as a filing. **Deliberately not
>   `public.filings`**: that table drives `journal_period_lock_reason`, whose
>   premise is that a GST return cannot be recalled. A Revised ECR is the
>   sanctioned correction path, so recording an ECR there would freeze a month
>   of ledger and fight the very correction EPFO expects.
> - **`domain/payroll/ecr_sequence.py`** answers *"which months are outstanding,
>   in order"* and *"which return does this month need"*. Every earlier
>   outstanding month is named, not a four-month window: the launch relaxation
>   has already moved once, and encoding it would err in the only direction that
>   matters. A month that needs both a Supplementary and a Revised gets **both**
>   — picking one silently drops the other. The launch circular of 26-09-2025
>   ranks neither, so either may go first; what it does state is encoded
>   (POST-A-730, read 15-12-2026): a Revised is accepted only while no other
>   return for the month is in process (5(iii)), a downward revision only before
>   the payment process is begun (5(i)), and a member already on a submitted
>   return is not listed for another. 5(iii)'s payment condition and 5(ii)'s
>   "no such restriction" for an upward revision are not reconciled by the
>   circular, so the CA is shown both.
> - **Submitted is not approved.** Only an approved Regular clears a month, since
>   the portal blocks a later month unless the earlier one is filed *and*
>   validated.
> - **The honest limit is stated in the sentence the CA reads**: outstanding
>   months are drawn from the months this system holds a finalised run for and
>   the months the CA declares as run elsewhere or with no employees
>   (POST-B-165, 23-12-2026). A month in neither will still block the upload,
>   so an empty list means "nothing outstanding that we know about", never
>   "nothing outstanding"; one between two known months is named.
> - **A month with no employees has no return.** EPFO's FAQs of 08-10-2025,
>   question 21, send its administrative charge through "Direct Challan Entry".
> - **§7Q and §14B are still not computed, anywhere**, and that is now enforced
>   rather than intended: `test_nothing_in_payroll_computes_7q_or_14b` tokenises
>   every payroll module and fails if either section number appears outside a
>   string or a comment.
>
> What remains is the upload itself, and it is not code: EPFO has no employer
> API, so a human takes the file to the portal and then tells the product what
> they did.

### The return and the payment are two acts with two references, and the walk-through follows the manual's order (POST-A-518, 519)

EPFO's User Manual for the Re-engineered ECR (v3.0, pages 3 to 15, 21 and 22, read 19-11-2026) walks the monthly return in this order: Payments, Return
Filing, the wage month, View/Upload; the file, the return type (Regular, Supplementary or Revised), the contribution rate (12% or 10%) and a
remark; the portal checks the file and gives an error file or a **Return File ID** (12 digits in the manual's example) and a return statement; the
employer approves or rejects the statement (once approved, the wages and contribution details cannot be modified); the Due Deposit Balance Summary
offers full payment, part payment by a contribution file, administrative and inspection charges, and the interest and damages the portal
computes; Prepare Challan and Finalize, and only then the **TRRN** (15 digits in the manual's example); Pay, through a bank, and the receipt from
View/Pay Challan. The 2026 Scheme puts the return (Form VII) and the payment in two steps as well (paras 24(2)(ix) and 28(3)). The product's
walk-through and hand-off follow this order; its record of a filing holds the return (type, dates, approval and the Return File ID, migration 769)
and not the payment, which stays unbuilt (owner list: the EPF deposit record). The walk-through no longer says there is no DSC and no OTP in the
monthly flow, because the manual's home page carries a notice that the OTP-based second step on the employer login "has been temporarily relaxed"
and another that "the existing digital signature process has been changed" and does not say whether either touches the return; and it no longer
says a month with no contributory members needs a NIL return, because the FAQs (question 21) have the administrative and inspection charges
for a month with no active members paid through Direct Challan Entry, which the portal enables only then. EPFO's upload notice (page 7) asks for
letters and digits only in a file's name and a small-case extension, so the download is named like `ECR202609.txt`.

### Rates — and what actually moved in 2025

| Account | What | Rate |
|---|---|---|
| A/c 1 | EPF — employee 12% + employer 3.67% | |
| A/c 10 | EPS — employer | 8.33%, on wages up to the notified ceiling → max ₹1,250 at ₹15,000, ₹2,083 at ₹25,000 (from 17-09-2026) |
| A/c 2 | EPF **admin charges** | **0.50%**, w.e.f. 1 June 2018 (was 0.65%, before that 0.85%) |
| A/c 21 | **EDLI** — employer | 0.50% (the insurance rate is "as notified": owner list S49), on wages up to the notified ceiling → max ₹75 at ₹15,000, ₹125 at ₹25,000 |
| A/c 22 | EDLI admin | **Nil since 1 April 2017** |

Minimum for A/c 2: **₹500/month**, and **₹75/month** where the establishment has no contributory member that month. **`[P]` as of 2018: read on 19-11-2026 in EPFO's own "Present rates of contribution" sheet** (listed on its Employer Documents page as Contribution Rate 12-06-2018).

> **Every one of these matches `domain/payroll/statutory.py` exactly, and EPFO's
> own rates sheet of 2018 states each of them** (0.5% administrative charge from
> 1 June 2018 with a ₹500 minimum, EDLI 0.5% at ₹75 a head, EDLI administrative
> charge nil from 1 April 2017, EPS 8.33%). `[P]`
>
> **The old open item is closed (19-11-2026):** whether the ₹500 minimum survived
> the June 2018 cut from 0.65%. The sheet's table gives ₹500 for "01.06.2018
> onwards" at 0.50%, and the 2025 manual's example (account 2 of ₹975 on wages of
> ₹1,95,000) agrees with 0.5%. The sheet is of 2018, so it says nothing of the Code
> on Social Security. **One thing it adds is not in the code:** a month with no
> contributory member carries a ₹75 minimum, where the code says such a month owes
> nothing (POST-A-523).

**No 2025 admin-charge notification was found.** What actually moved in 2025:

- **EDLI benefit reforms** (237th CBT): minimum ₹50,000 where death occurred
  before a year of continuous service; a gap of up to two months counts as
  continuous; benefit admissible where death occurs within six months of the last
  contribution. `[S]` **These are benefit-side and change nothing an employer
  remits or a payroll engine computes.**
- The **revamped ECR** above.
- The **Labour Codes** below.

### UAN / KYC

**No official API.** `[S]` UAN generation and activation via Aadhaar face
authentication on **UMANG** `[P]`; bulk UAN generation without Aadhaar rolled out
in 2025; employer-portal KYC approval queue. Third-party "EPFO APIs" are
**verification** services (Signzy, AadhaarKYC) — a different thing, and none of
them file.

> A documented case exists of an employer using **RPA (UiPath) to drive the EPFO
> portal UI**. That is the clearest available evidence that no API exists. `[S]`

**EPFO 3.0** is a cloud re-platforming programme focused on *member* services
(UPI/ATM withdrawal, auto-claims). Some coverage claims "better payroll
integration"; **no employer API was announced.** Treat as aspiration. `[S]`

---

## 3. ESIC

**Mechanism:** employer logs in → File Monthly Contribution → key in online **or
download the sample Excel template** for the month → fill → upload → submit →
generate challan → pay. `[S]`

**Columns (six per insured person):** `IP Number` (10 digits), `IP Name`, `No. of
Days`, `Total Monthly Wages`, `Reason Code`, `Last Working Day`.

⚠️ The frequently repeated rules — **all columns formatted as Text**, saved as
**Excel 97-2003 `.xls`** — trace to guidance from around **2011**. They may still
hold (the portal is old), but **verify against a freshly downloaded template**.
Getting this wrong produces silent upload rejections. `[U]`

**Rates:** employer **3.25%**, employee **0.75%**, ceiling **₹21,000/month**
(₹25,000 for employees with disability), both from 1 January 2017 on ESIC's own page (reviewed 04-04-2025, stored). `[P]`
No text under the Code on Social Security that is held states the ₹25,000: the run names each person it keeps in ESI (POST-B-145).
⚠️ Proposals to raise the ceiling to ₹25,000–₹30,000 have been reported
repeatedly; **₹21,000 still stands** as at the 2026 sources seen, but this is
exactly the figure that moves by notification.

**API: none.** Searched specifically — no documentation, no developer portal, no
web-service spec. ESIC's published technical contact is an IT support desk, which
is the opposite of a developer programme.

### Reason codes — the research independently confirms the code's refusal

**Four differently-phrased searches failed to obtain an authoritative numeric
mapping.** `[U]` What could be established: codes are **numeric**, entered against
an IP with zero days/wages, `0` where the question does not arise; some require a
Last Working Day; categories include *On Leave, Left Service, Retired, Out of
Coverage, Expired, Non-Implemented Area, Retrenchment*. Only two numeric mappings
surfaced, both from low-quality sources. **Published guides disagree on the
numbering.**

> `domain/payroll/esic.py` already says, in the code:
>
> > "The numeric coding could not be confirmed against an authoritative ESIC
> > source when this was written. Published guides disagree about which number
> > means what."
>
> **Independent research reached the identical conclusion.** The module's
> decision — refuse, name the employee as a problem for the CA, withhold the
> file, and auto-write `0` only where wages are positive — is correct and
> nothing here argues for changing it.
>
> ⚠️ **ESIC issued a circular in October 2025 flagging misuse of filings showing
> zero-day workers.** `[S]` Zero-day rows are now under active scrutiny, which
> **raises** the cost of a wrong reason code. The refusal is more right now than
> when it was written.

**IP registration:** mandatory within **10 days** of joining; produces a 10-digit
insurance number; mobile and bank details mandatory per an ESIC circular of 29
June 2020; a **Bulk IP Aadhaar Upload** Excel facility exists. `[S]`

---

## 4. Cross-cutting: the Labour Codes and the 50% wage rule

**VERIFIED 2026-09-04**, including adversarial searches for a deferral, a stay
or transitional relief. None found. No primary document could be opened (see
`00`), but the chain is corroborated across independent sources and, unlike the
rest of this file, **it changes a number the product computes today**.

### The chain of commencement

| Date | What |
|---|---|
| **21 Nov 2025** | All four Labour Codes in force (PIB). The EPF Act 1952 and ESI Act 1948 stand subsumed into the **Code on Social Security 2020** |
| **8 May 2026** | Final **Rules under the Code on Social Security** notified (the Social Security (Central) Rules, 2026, G.S.R. 344(E); e-Gazette id CG-DL-E-08052026-272366; read on 19-11-2026, evening: owner list D12) |
| **29 May 2026** | Ministry of Labour notification declaring **₹15,000 the wage ceiling for Chapter III (EPF)** under the new Code (S.O. 2702(E)) |
| **29 June 2026** | The Employees' Provident Funds Scheme, 2026, the Employees' Pension Scheme, 2026 and the Employees' Deposit-Linked Insurance Scheme, 2026 (G.S.R. 525(E), 527(E), 526(E)) replace the three old schemes |
| **17 September 2026** | Ministry of Labour S.O. 5109(E): **₹25,000** the wage ceiling for Chapter III, from publication, superseding S.O. 2702(E) (read from the e-Gazette's own copy on 19-11-2026, `[P]`: No. 4918, F. No. R-12025/01/2026-SS-II; owner list D1, S43) |

So the framework is not "commenced but awaiting rules" any more. The rules are
notified and the ceiling has been formally re-notified under the new Code.

### The rule

**s. 2(y), Code on Wages 2019** defines wages as **basic pay + dearness
allowance + retaining allowance**, then lists exclusions (HRA, conveyance,
overtime, employer PF contribution, statutory bonus and others). Then:

> the exclusions **shall not exceed 50% of total remuneration**, and **the excess
> shall be deemed to form part of wages**.

**The Code on Social Security adopts that definition for computing PF
contributions.** `[S]`

> It is best read, as one commentary titles it, as **a cap on exclusions, not a
> ceiling on wages**. It does not force basic to be 50% of CTC; it adds back
> whatever excess there is.

**(Out of date from 17-09-2026.)** The EPF ceiling was **₹15,000** until 16-09-2026 and is notified at **₹25,000** from
17-09-2026 (S.O. 5109(E); owner list S43, POST-A-516); the ESI ceiling is **₹21,000** (unchanged since January 2017).
That is what bounded the damage when this section was written.

### ✅ FIXED — what the code does now

`routers/payroll.py` computed `pf_wages = basic + da` with no add-back. It now
calls `domain/payroll/wage_base.compute`, which applies §2(y) for any payroll
month **ending on or after 21-11-2025** and reproduces the old figure exactly
for every earlier month.

The failure it closes, and the arithmetic is a test rather than a claim:

```
total remuneration        28,000   (10,000 basic + 18,000 HRA)
exclusions = 64% of total  ->  excess over the 14,000 half = 4,000 deemed wages

wages OLD (basic + DA)    10,000
wages NEW (with add-back) 14,000   <- both under the 15,000 ceiling
employee PF @12%           1,200  ->  1,680
```

**₹480 a month on each side.** Above the ceiling nothing changes, because
`min(wages, 15000)` already made the add-back moot.

**Which components are excluded, and the rule for deciding.** Of what the
product models, exactly two are named by the statute closely enough to classify
without judgement — **HRA** is clause (f) verbatim, **LTA** is clause (d), *"the
value of any travelling concession"*. Everything else stays on the wage side,
deliberately:

- it is **the direction that cannot under-deduct** — misclassifying a wage as
  excluded short-credits an employee's provident fund and draws §7Q interest;
  the opposite merely over-states;
- and the two obvious candidates do not survive reading the clauses. A cash
  **medical allowance** is not clause (b), which is amenities *in kind* excluded
  by government order. A **special allowance** is not clause (e), which is about
  defraying expenses actually entailed by the job — and *RPFC v. Vivekananda
  Vidyamandir* (2019) held universally-paid allowances to be basic wages.

So a component the module has never heard of is treated as a wage, and adding an
excluded one is a deliberate act requiring a clause to cite.

**One-time earnings are inside the test** (POST-A-524, 22-12-2026, correcting what
stood here): statutory bonus outside the contract (a), overtime (h) and commission
(i) count toward the one-half in the month they are paid. **The employer's own PF
contribution (c) has two readings** — the proviso speaks of payments "to the
employee", the Ministry's FAQs of 16-03-2026 count it — so the employer records
which one is followed (POST-A-768, 23-12-2026).

**Migration 334** stores `pf_wages_paise`, `pf_wages_addback_paise` and
`pf_wages_rule_applied` on every slip, following the rule of migrations 295 and
329: a figure the ECR and the ledger must agree on is stored, never recomputed
from inputs that can move. **There is no backfill, deliberately** — slips before
commencement were right for their period, and released slips record what the
employer actually remitted. Correcting an under-remitted past month is a CA's
decision with a statutory consequence, not a migration.

### ESI — the error probably runs the OTHER way, and this is less certain

`_compute_esi` takes **gross**, which was right under ESI Act §2(9), where
"wages" was already broad. Under the Code's definition ESI wages would be the
**narrower** basic + DA + retaining allowance **with the same 50% add-back** —
which is generally **less than gross**.

So where the EPF base is probably **under**-stated, the ESI base may be
**over**-stated. **Updated 17-12-2026 (POST-A-732):** ESIC's own letter of
11-12-2025 (stored: `sources/labour-codes/esic-wage-definition-s2-88.txt`) says
the Code's s.2(88) wage definition "has been defined for purpose under the Code
including ESIC" from 21-11-2025, and that "a large no. of exempted employees ...
is likely to be brought back/covered" under it, which is about COVERAGE (the
₹21,000 test) as much as contributions. This record used to say eligibility is
assessed on gross; ESIC's letter points the other way. What the letter does not
say is how contributions are charged on that base in practice; the Labour
Ministry's answers do (the Code's wages from 21-11-2025), and **the product has
charged ESI on the Code's wages for months from then on since December 2026
(POST-A-751)**, on gross before. Rule 50's contribution-period continuation already works in
`domain/payroll/statutory.py`.

### Gratuity

**BUILT 25-12-2026 (POST-C-132).** Section 53(2) of the Code pays gratuity on "the rate of wages last drawn" and wages are defined
once, in section 2(88), so the same redefinition reaches it. The Ministry of Labour's compilation of FAQs of 25-10-2026 (stored)
says so in terms: question 106 (the new definition for employees leaving from 21-11-2025), 107 (past service is recalculated on the
new base), 128 (it does not wait for the Rules), 129 (the Rs 20 lakh cap remains) and 71 (fifteen days' wages a year). That is the
Ministry's published view and not law, and every settlement says so, with the figure on basic and DA beside it. A leaving date before
21-11-2025 stays on basic and DA. `domain/payroll/gratuity.py` holds the rule.

**The tax relief** follows the same wage: section 10(10)(ii) of the 1961 Act and section 19(1), Table Sl. No. 5, of the 2025 Act
both point at section 4(2) and (3) of the repealed Act, and section 8(1) of the General Clauses Act, 1897 (stored) reads that as
section 53(2) and (3) of the Code. No circular of the tax department on it has been read, which the settlement says. **From FY
2026-27 an earlier employer's gratuity reduces nothing for a covered employee**: section 19(2)(a) aggregates for Sl. No. 6 (any
other gratuity) alone, where the 1961 Act's provisos reached both limbs.

**A fixed-term employee who leaves before the term ends** is the one point the Code and the Ministry put differently: section 53(1)
waives the five years on the expiry of the term, and questions 76 and 99 say one year under the contract is enough though the
employee leaves early. The settlement names the amount on each and the CA records which the employer follows.

### What to do about it

**Not a formula tweak.** It needs, in order:

1. A **CA to confirm** the add-back applies as described for EPF, and to settle
   the ESI question above.
2. A per-employee **salary-structure input** the product does not currently
   hold: the split of total remuneration into wage and excluded components. The
   employee master has basic and DA; it does not have "what fraction of total
   remuneration is excluded", which is what the rule needs.
3. **Period-awareness**, since months before 21 Nov 2025 are computed on the old
   definition and must stay that way.

Until (1) and (2) exist, the honest behaviour is the one this codebase already
uses everywhere else: **compute what can be computed, and report the gap by
name** — the `statutory_gaps` shape in `services/payroll/run_builder.py`, so a CA sees which
employees have a structure where the add-back could bite rather than getting a
confident wrong number.

Tracked as task #121.

## 5. Verify before relying on any of this

1. **The 50% wage rule and the current state of Labour Code rules.** Highest
   priority — it changes computed deductions, not just paperwork.
2. The ESIC Excel template's current formatting rules, against a fresh download.
3. Whether the MCA V3 offline workbook can be populated programmatically.
4. The current MCA XBRL tool version and schema URLs.
5. Whether the ₹500 A/c-2 minimum survived the June 2018 rate cut.
6. ANSWERED 27-12-2026 (POST-C-143): what the rules ask on the Labour Ministry's
   portal is one return a YEAR, Form XXIII (rule 53(5)), not a monthly file for
   EPFO and ESIC, whose monthly returns stay their own. `[P]`
7. The MCA 15-day/7-day SRN windows, and who signs what.
8. Whether anything in the product still points at MCA V2 URLs.
