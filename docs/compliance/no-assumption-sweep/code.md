> First pass of 17-12-2026, made read-only for the no-assumption sweep (POST-A-732); see [README.md](README.md). Every row is re-read from its source before anything changes on it.

# POST-A-732 — first list: where the CODE rests on something no primary source confirms

Read-only pass over `apps/api/{domain,services,routers,core}` and `apps/web/{components,app,lib}` (tests, migrations, scripts and docs ignored), 17-12-2026.

**Covered.** Part 1: every `LATEST_VERIFIED*` constant, every `*VERIFIED = True/False` flag, every `verified=` registry entry, plus statutory tables that carry **no** verified mark at all (the due-date engine, the Chapter VI-A limits, the old CII rows, the PT slabs). Part 2: every year- or state-keyed fallback found by grepping for `.get(fy, …)`, `[LATEST…]`, `_FALLBACK` and similar, each traced to the routes that call it. Part 3: every `[S]`/`[U]` grade and every "from knowledge", "from memory", "egress refused", "unconfirmed", "not confirmable", "reported", "pending CA confirmation" comment attached to a figure, date or reading. Non-statutory hits (AI, mail, bank file layouts, UI) were dropped. Part 4: a best-effort **sample of about 18 sentences** (GST 7, TDS 3, income tax 5, payroll 3). It is not exhaustive.

**How "a stored source could confirm it?" was checked.** I grepped `docs/compliance/sources/` for the figure or the wording. "yes" means the words were found. "partial" means some of the documents are held and some are not. "no" means the document is not held. "not checked" means I did not look.

**Already known; listed but not re-derived:** the FY 2023-24 and 2024-25 income-tax and TDS years (POST-A-721); professional tax for only four states and LWF with no amounts (known, owner list S9).

**Counts.** Part 1: 40 rows. Part 2: 16 rows. Part 3: 52 rows. Part 4: 18 rows sampled.

**The most consequential findings, in order (detail in the tables):**
1. **Silent substitutions.**
   - `POST /api/income-tax/presumptive/{44ad,44ada,44ae}` answers for any year at FY 2026-27 limits and says nothing (P2-4).
   - `POST /api/tds/compute-amount`, `GET /api/tds/sections` and the 26Q warnings report `rates_verified: true` for a year the TDS registry does not hold. They are reading the flag of the substituted year (P2-7).
   - `section_195.resolve` does the same (P2-8).
   - `minimum_tax_rates_for` would apply FY 2026-27's 14% MAT with no credit to an earlier year. Only the ITR engine's general year sentence covers it (P2-3).
2. **Tamil Nadu professional-tax slabs.** A comment marks them "PENDING CA CONFIRMATION" (a revision is only "reported"), yet the code calls the four modelled states "verified against the state Act". They are applied silently and outrank a firm's own recorded slabs (P3-41).
3. **Income-tax worksheets graded `[S]` whose answers say nothing.** Chapter VI-A limits in the ITR engine are not year-versioned and carry no mark (80C, 80D, 80TTA/TTB, 24(b), 71(3A)). The house-property and salary worksheets expose only a `verified:false` field that no screen reads. The loss carry-forward expiry sentence is silent (P1-35, P1-27). The 1961 Act text now stored could confirm most of these.
4. **The engine under-claims §80CCD(2) on the strength of a reading that is now stale.** It applies 10% under the new regime and warns that the 14% "is not verified". `ita-1961-s80CCD.txt` now holds the proviso that gives 14% (P3-1, P4-6).
5. **Labels that are now wrong in the other direction.** Several flags still say unverified although the source is stored, and some answers say so on screen. GSTR-8 rate; IRN thresholds (Python says read, the browser copy says `[S]`); the July 2025 GSTR-3B lock; ITC-04 cadence; payroll EDLI and admin charge; s.195 FY 2025-26 (P3-24, 25, 29, 32, 43, 18).
6. **CII rows 2001-02 to 2024-25 (24 rows) have no source.** They were ported from an old frontend table and checked only against secondary publishers. The principal notification, S.O. 1790(E) of 2017, is not stored, and nothing on screen says so (P1-6).

---

## Part 1 — Rate and statutory registries and their verified marks

| # | file:line | what it rests on | state | a stored source could confirm it? | does the screen or answer say it is unconfirmed? |
|---|---|---|---|---|---|
| 1 | apps/api/domain/income_tax/statutory_rates.py:110-210 | Individual slabs, §87A, surcharge, cess, CG rates; FY 2025-26 and 2026-27 held; `LATEST_VERIFIED_FY` 2026-27 | verified (both years). Earlier years: known, POST-A-721 | yes (finance-act-2025/2026, ita-1961 s87A, s111A, s112, s112A) | n/a; unheld year: see P2-1 |
| 2 | apps/api/domain/income_tax/entity_rates.py:97-141 | Firm/LLP 30%, company 25/30%, 115BAA 22%, 115BAB 15%, foreign company 35/50%; FY 2025-26 and 2026-27 | verified | yes (finance-act-2026-part-2) | n/a; P2-2 |
| 3 | apps/api/domain/income_tax/presumptive.py:72-107 | 44AD 8/6%, 2 cr/3 cr; 44ADA 50%, 50 L/75 L; 44AE ₹1,000/ton, ₹7,500; FY 2025-26 and 2026-27 | verified | yes (ita-1961-s44AD/ADA, ITA 2025 s.58) | n/a; P2-4 |
| 4 | apps/api/domain/income_tax/minimum_tax.py:126-173 | MAT 15% (FY 25-26), 14% with no credit (FY 26-27); AMT 18.5%, ₹20 L | verified | yes (finance-act-2026-part-1 s.59; ita-1961-s115JB/JC) | n/a; P2-3 |
| 5 | apps/api/domain/income_tax/tax_audit.py:115-141 | §44AB 1 cr / 10 cr (5 cr in FY 19-20) / 50 L, FY 2019-20 to 2026-27. FY 20-21 to 24-25 are copies of FY 25-26 | verified (read 15-17-12-2026) | yes (FA 2020 s23, FA 2021 s13, ita-1961-s44AB, ITA 2025 s.63) | proviso wording before FY 2023-24 is not held, and the answer says so |
| 6 | apps/api/domain/income_tax/capital_gains_engine.py:136-166 (and 70-80) | CII table 2001-02 to 2026-27. Only 376 (FY 25-26) and 384 (FY 26-27) were read. The other 24 rows were "ported verbatim from the pre-existing frontend" and cross-checked against secondary publishers | unmarked (24 rows) / verified (2 rows) | **no** (principal S.O. 1790(E) of 05-06-2017 and its amendments not stored) | **no** |
| 7 | apps/api/domain/tds/section_rates.py:694, 809, 845; :305 | Resident TDS rates and limits FY 2025-26 and 2026-27; §194A class limits `THRESHOLD_CLASSES_194A_VERIFIED=True` | verified (known, Dec 2026) | yes (finance-act-2025, ITA 2025 s.393) | n/a; P2-7 |
| 8 | apps/api/domain/tds/section_195_rates.py:249-449 | s.195 rates by nature, surcharge ladders, cess; FY 2025-26 (read 17-12) and 2026-27 | verified | yes (finance-act-2025, finance-act-2026-part-2) | n/a; P2-8; stale wording P3-18 |
| 9 | apps/api/domain/payroll/statutory.py:130-148 | PF wage ceiling ₹15,000 (to 16-09-2026). S.O. 2702(E) known "from secondary reports only" | graded verified=False | no (S.O. 2702(E) not stored; the old schemes' text was read) | **no** (the flag is read nowhere) |
| 10 | apps/api/domain/payroll/statutory.py:194-248 | `PayrollRates` FY 2025-26 and 2026-27 have no `verified` field, yet `LATEST_VERIFIED_FY="2026-27"`. The comment says EDLI 0.5%, admin 0.5% with ₹500 minimum, and the ESI ₹21,000 limit were "NOT read" | carried (the marker overstates) | partial: EDLI 0.5% yes (edli-contribution-rate-so-3581e); admin 0.5% and ₹500 yes for 2018 (S.O. 2011(E), under the 1952 Scheme); ESI ₹21,000 only on an ESIC web page | **no** |
| 11 | apps/api/domain/income_tax/return_type.py:403-436 | §140B additional tax 25/50/60/70%, AY 2020-21 to 2027-28. Every entry verified=False; `LATEST_VERIFIED_AY=None` | graded [S] | **yes** (finance-act-2025.txt has "seventy per cent"; ita-1961 pages) | yes (caveat on every answer) |
| 12 | apps/api/domain/income_tax/return_type.py:90-96 | §139(5) revised-return window of 31 Dec, before AY 2026-27 | graded [S] | **yes** (ita-1961 "three months prior to the end of the relevant assessment year") | yes |
| 13 | apps/api/domain/income_tax/xbrl_taxonomy.py:98-103 | MCA XBRL tags `MCA_2023` verified=False; `LATEST_VERIFIED_TAXONOMY=None` | graded verified=False | no (POST-C-170) | yes (`taxonomy_notice`) |
| 14 | apps/api/domain/income_tax/itr_json.py:209-327 | ITR JSON schemas, AY 2026-27 | verified | yes (schemas committed) | n/a |
| 15 | apps/api/domain/income_tax/advance_tax_interest_engine.py:177 | §234C unforeseen-income proviso `UNFORESEEN_PROVISO_VERIFIED=True` | verified | yes (ita-1961-s234C) | n/a |
| 16 | apps/api/domain/gst/late_filing.py:88-165, 466-661 | §50(1) 18% and §50(3) 24% (Notification 13/2017-CT, FA 2022 s.111). §47 late fees per notification, `verified=True` | verified (claimed read 18-09-2026) | **partial**: 13/2017-CT and FA 2022 s.111 not stored; the Act gives only the ceilings; some late-fee notifications stored (21/2021, 73/2017, 52/2023, …) | n/a (source on each answer) |
| 17 | apps/api/domain/gst/hsn_digits.py:91-103 | HSN digit table (Notification 78/2020-CT, 12/2017-CT); `VERIFIED=True` "read 30-11-2026" | verified (claimed) | no (neither notification stored; advisory 597 is) | n/a |
| 18 | apps/api/domain/gst/irn_scope.py:151-169 | Rule 48(4) e-invoice limits 500→5 cr; `VERIFIED=True` | verified | partial (01/2022, 17/2022, 10/2023 stored; 61/2020, 88/2020, 05/2021, 13/2020 not) | n/a; stale `[S]` label P3-25 |
| 19 | apps/api/domain/gst/irn_worklist.py:88 | 30-day IRP window from 01-04-2025, ₹10 cr | verified | yes (advisory-543) | n/a |
| 20 | apps/api/domain/gst/irp_validations.py:67 | IRP field regexes | verified | yes (e-invoice/field-regular-expressions) | n/a |
| 21 | apps/api/domain/gst/composition.py:55-68 | Composition 1% / 5% / 6% combined; s.10(2A) ₹50 L; `VERIFIED=False` | graded [S] | **yes** (Rule 7 table in cgst-rules-consolidated part-1: ½%, 2½%, ½%, 3% CGST; s.10(2A) "fifty lakh") | yes (`composition_rates_verified`, Cmp08Panel callout) |
| 22 | apps/api/domain/gst/gstr8.py:135-145 | s.52 TCS 1% then 0.5% from July 2024; `VERIFIED=False` | graded [S], but the rate was read 05-12-2026 | **yes** (15-2024-central-tax.txt) | says unverified ("not independently verified"): stale |
| 23 | apps/api/domain/gst/gstr9c.py:117-145 | GSTR-9 exemption ≤ ₹2 cr (read); GSTR-9C above ₹5 cr; self-certification from FY 2020-21; 9a binding; `VERIFIED=False` | graded [S] (5 cr, self-certification) | partial (15/2025-CT stored; CGST Act consolidated could confirm the self-certification change; the 5 cr notification is not stored) | flag `gstr9c_verified` read by Gstr9cWorking; the threshold label itself is unmarked |
| 24 | apps/api/domain/gst/gstr4_annual.py:76 | GSTR-4 annual layout taken from the offline utility's VBA; `VERIFIED=False` | graded verified=False | yes (gst-offline-utilities/gstr4-annual) | flag `gstr4_annual_verified` is served, no screen reads it |
| 25 | apps/api/domain/gst/iff.py:90-96, 150-160 | IFF ₹50 L a month cap, window, basis of the cap; `VERIFIED=False` | graded [S] | yes for ₹50 L (Rule 59(2) in consolidated rules); the cap basis is not stated in the rule | flag `verified` is served, no screen found reading it |
| 26 | apps/api/domain/gst/itc_04.py:78-117, 185 | ITC-04 table names and columns, three cadences, 25th due date; `VERIFIED=False` | graded [S] | partial: Rule 45(3) cadence and the 25th are stored and already read in delivery_challan.py:875; table names are not | yes (`FORM_NUMBERING` sentence, Itc04Panel) |
| 27 | apps/api/domain/gst/return_period.py:91-94 | QRMP quarter windows "written from the notifications … rather than read off them"; `VERIFIED=False` | graded [S] | partial (Rule 61A in consolidated rules; notifications 82/84/85-2020 not stored) | only the fp/ret_period caveat |
| 28 | apps/api/domain/gst/gstr1_3b_tie_out.py:92-100 | `VERIFIED=False` only because the advisory names no rows; lock date 01-07-2025 read | graded verified=False | yes (advisory-606) | n/a |
| 29 | apps/api/domain/income_tax/self_assessment.py:79-84 | §140A(1) appropriation order: fee, interest, tax; `VERIFIED=False` | graded [S] | yes (ita-1961 pages) | yes (`UNVERIFIED_NOTE` in caveats) |
| 30 | apps/api/domain/income_tax/chapter_vi_a.py:66-71 | Every Chapter VI-A limit in that module; `VERIFIED=False` | graded [S] | yes, probably (ita-1961; not checked one by one) | yes (caveats travel into ITR warnings) |
| 31 | apps/api/domain/income_tax/additional_depreciation.py:86-95 | §32(1)(iia) 20% and provisos; `VERIFIED=False` | graded [S] | yes ("twenty per cent of the actual cost" found) | yes (note travels) |
| 32 | apps/api/domain/income_tax/schedule_s.py:80-110 | Salary §10 exemption list and survival under §115BAC; §17(2)(vii) ₹7.5 L; `VERIFIED=False` | graded [S] | yes ("seven lakh and fifty thousand" found) | **no** (only a `verified:false` field; no screen reads it) |
| 33 | apps/api/domain/income_tax/house_property.py:94-112 | §24(a) 30%; §24(b) ₹2 L / ₹30,000; 01-04-1999; 5 years; 2 self-occupied houses; `VERIFIED=False` | graded [S] | yes ("thirty per cent of the annual value", "1st day of April, 1999" found) | **no** (`verified` field only) |
| 34 | apps/api/domain/income_tax/loss_carry_forward.py:37-57 | Carry-forward periods (business 8 years etc.); `VERIFIED=False` | graded [S] | yes ("eight assessment years immediately succeeding" found) | partly: `verified:false` on the rule list; **the derived expiry sentence is silent** |
| 35 | apps/api/domain/income_tax/itr_engine.py:40-100 | 80C ₹1.5 L, 80CCD(1B) ₹50k, 80D ₹25k/₹50k/₹5k, 80TTA ₹10k, 80TTB ₹50k, 24(b) ₹2 L, 71(3A) ₹2 L. Not year-versioned ("stable"); 80D graded [S] at :140 | unmarked / graded [S] (80D) | yes for 1961-Act years (ita-1961 text); not checked for FY 2026-27 under the 2025 Act | **no** |
| 36 | apps/api/domain/income_tax/aop_boi.py:62-64; relief_reach.py:46 | §167B wording; which assessee each relief reaches; `VERIFIED=False`, `REACH_VERIFIED=False` | graded [S] | yes, probably (ita-1961) | aop: only the MMR-surcharge caveat; relief_reach: **no** |
| 37 | apps/api/domain/related_party/disclosure.py:72-89, 100-105 | AS 18 related-party rules; 20% significant influence (AS 23); `VERIFIED=False` | graded [S] | no (AS 18 and AS 23 not stored; only AS 1 and AS 2) | not traced (no reader of `VERIFIED` found) |
| 38 | apps/api/domain/payroll/pf_wage_election.py:95 | PF wage election: para 9(4) EPF Scheme 2026 read; admin-charge base [S] | graded verified=False | partial (epf-scheme-2026 stored) | yes (sentence at :148) |
| 39 | apps/api/domain/dpdp/retention.py:128-135, 268-357 | Retention periods: Co. Act s.128(5) 8 years, IT r.6F 6 years, CGST s.36, PMLA s.12 5 years, DPDP r.6 1 year. "Search results only" | graded per rule (CORROBORATED / SECONDARY / NOT_ESTABLISHED) | partial: r.6F and CGST s.36 stored; s.128, PMLA and DPDP Rules not | yes (`confidence` per rule) |
| 40 | apps/api/domain/compliance_engine.py:29-424 | Due-date engine. ITR dates [P]; TCS March read. Unmarked: GSTR-1 11th/13th, 3B 20th/22nd/24th by state (Notif. 29/2020), PMT-06 25th, IFF 13th, GSTR-9 31 Dec, ESI 15 days (Reg. 31), TDS deposit 7th / 30 Apr (Rule 30(2)) | unmarked (most) | partial: 22nd/24th, 25th, 13th, 30 Nov, EPF 15 days, Rule 30/31A stored; GSTR-1 "11th" and GSTR-9 "31 Dec" not found by grep; ESI regulations not stored | **no** |

---

## Part 2 — Fallbacks: answering for a year, class or state not held

| # | file:line | what it rests on | state | a stored source could confirm it? | does the screen or answer say it is unconfirmed? |
|---|---|---|---|---|---|
| 1 | apps/api/domain/income_tax/statutory_rates.py:221-227 | `rates_for` → FY 2026-27 slabs for any unheld year | substituted with a flag | n/a | yes: `fy_rate_gap` sentence in ITR warnings, payroll gaps (routers/payroll.py:3660), unforeseen_offer, AI brief; the screen's year picker offers only held years |
| 2 | apps/api/domain/income_tax/entity_rates.py:144-147 | `entity_rates_for` → FY 2026-27 entity rates | substituted with a flag (only via the ITR engine) | n/a | only through the ITR engine's year sentence; a foreign company is refused for an unheld year (:218) |
| 3 | apps/api/domain/income_tax/minimum_tax.py:176-179 | `minimum_tax_rates_for` → FY 2026-27: **14% MAT, no credit, 2025-Act citations** for an earlier year (15% with credit there) | substituted with a flag (only via the ITR engine) | n/a | only the ITR engine's general "treat every figure as indicative" sentence; no MAT-specific word |
| 4 | apps/api/domain/income_tax/presumptive.py:110-115; routers/income_tax.py:1876-1925 | `limits_for` → FY 2026-27 limits. `POST /api/income-tax/presumptive/{44ad,44ada,44ae}` accepts any `fy` | **substituted silently** | n/a | **no** (payload has no year or verified field). The computation screen sends only years from the server's picker, so it is reachable by API only. FY 2022-23 §44ADA would get the 75 L limit that began in FY 2023-24 |
| 5 | apps/api/domain/income_tax/tax_audit.py:451-454 | `_presumptive_exclusion` calls `presumptive.limits_for` for FY 2023-24 / 2024-25, which are not held, and gets FY 2026-27 limits | **substituted silently** (figures happen to match) | yes (finance-act-2023.txt ss.16-17) | **no** |
| 6 | apps/api/domain/income_tax/tax_audit.py:149-163 | `thresholds_for` → FY 2025-26 figures for an unheld year (docstring says "earliest seeded year"; code says 2025-26) | substituted with a flag | n/a | yes (`_year_caveats`: "No §44AB figures are held for FY …") |
| 7 | apps/api/domain/tds/section_rates.py:946-973 | `tds_rates_for` → FY 2026-27 TDS rates and limits | flagged in the register (services/tds_register_service.py:282-293) and in routers/tds_workspace.py:845. **Silent** in `POST /api/tds/compute-amount` (routers/tds.py:342-349), `GET /api/tds/sections` (:375, :437), `tds_computer._warnings_26q` (:735-741), `lower_deduction.py:98`, `deductee_payment_code.py:153` | n/a | **no** on those paths: `rates_verified` reports the substituted year's `True`. The 26Q "below threshold" warnings use FY 2026-27 limits |
| 8 | apps/api/domain/tds/section_195_rates.py:483-497; section_195.py:239-240 | `rates_for` → FY 2026-27 s.195 rates | substituted; `meta.rates_verified` = substituted entry's `True` | n/a | register raises `GAP_195_RATES_UNVERIFIED`, but its sentence (residency.py:293) says the year's rates "were reconciled", which misdescribes a substitution; the resolution itself says verified |
| 9 | apps/api/domain/income_tax/capital_gains_engine.py:181-201 | `cii_for` → newest index (384) for an unknown year; a pre-2001 acquisition gets no indexation | substituted with a flag | n/a | yes (`indexation_is_estimated` + note; register stores NULL). For pre-2001 the note calls it "provisional", which is the wrong reason |
| 10 | apps/api/domain/payroll/statutory.py:271-281 | `rates_for` → FY 2026-27 PF/ESI rates for an unheld year (ceilings resolved by date) | substituted silently (PF/ESI part) | n/a | **no** for PF/ESI; the income-tax part is flagged (P2-1) |
| 11 | apps/api/domain/payroll/statutory.py:166-168 | `_ceiling_in_force_on` before 01-09-2014 → ₹15,000 | substituted silently | no | no (negligible) |
| 12 | apps/api/domain/gst/classifier.py:74-80 | B2CL limit: a missing or bad date → current ₹1 L | substituted silently | yes (12-2024-central-tax) | no (minor) |
| 13 | apps/api/domain/compliance_engine.py:134-147 | Quarterly GSTR-3B with unknown state → 22nd (the earlier date) | substituted with a flag | partial | yes (`gst_state_category` None → "assumed") |
| 14 | apps/api/services/vendor_tds.py:55-68 | Unusable bill date → `fy=None` → current-year law | substituted silently (documented) | n/a | no |
| 15 | apps/api/domain/gst/late_filing.py (late_fee) | Unheld (return, FY) | refuses (no fallback) | — | yes (`GAP_LATE_FEE_RATES_NOT_HELD`) |
| 16 | apps/api/domain/income_tax/return_type.py (additional_tax); routers/payroll.py:9255-9300 (§89) | Unheld AY / unheld year | refuses (no fallback) | — | yes |

---

## Part 3 — Comments and strings graded `[S]`/`[U]` or worded "unconfirmed / from knowledge / reported …"

| # | file:line | what it rests on | state | a stored source could confirm it? | does the screen or answer say it is unconfirmed? |
|---|---|---|---|---|---|
| 1 | apps/api/domain/income_tax/itr_engine.py:56-69, 915-955 | §80CCD(2): 14% for a non-government employee under §115BAC(1A) "not independently confirmed". The engine **uses 10%** | graded "pending verification" | **yes** (ita-1961-s80CCD.txt carries the proviso substituting "fourteen per cent") | yes (warning), but the warning is now stale |
| 2 | apps/api/domain/income_tax/itr_engine.py:138-141 | §80D ₹25k/₹50k/₹5k, senior-citizen expenditure route | graded [S] | yes, probably (ita-1961) | **no** |
| 3 | apps/api/domain/income_tax/capital_gains_engine.py:122-131 | §55(2)(ac) dates: FMV 31-01-2018; acquired before 01-02-2018 | graded [S] | **yes** (ita-1961-pages-0201-0300 has both dates) | no |
| 4 | apps/api/domain/income_tax/capital_gains_engine.py:70-80 | CII and "only immovable property gets an indexation choice" ported from the old frontend | unmarked to user | partial (ita-1961 / FA 2024 for the choice; CII see P1-6) | no |
| 5 | apps/api/domain/income_tax/capital_gains_engine.py:860-870 | Order of the comparison against the second proviso to §48 not read; takes the higher | graded "could not be read" | yes, probably (ita-1961 s.48) | not checked |
| 6 | apps/api/domain/income_tax/reinvestment_exemption.py:70-107 | §54 / 54B / 54EC / 54F figures and windows (₹50 L, six months, 2/3 years) | graded [S] | yes, probably ("fifty lakh rupees" in ita-1961 pages) | yes (CapitalGains.tsx:1208 "written from knowledge") |
| 7 | apps/api/domain/income_tax/house_property.py:79-81 (see P1-33) | §22-§25 constants | graded [S] | yes | no |
| 8 | apps/api/domain/income_tax/schedule_s.py:65-67, 95 (see P1-32) | Salary exemptions and new-regime survival | graded [S] | yes | no |
| 9 | apps/api/domain/income_tax/chapter_vi_a.py:3-7, 68-71 | Every limit, window and condition in the module | graded [S] | yes, probably | yes |
| 10 | apps/api/domain/income_tax/self_assessment.py:66-84 | §140A Explanation wording | graded [S] | yes | yes |
| 11 | apps/api/domain/income_tax/additional_depreciation.py:75-95 | §32(1)(iia) | graded [S] | yes | yes |
| 12 | apps/api/domain/income_tax/loss_carry_forward.py:37-45 | Carry-forward periods | graded [S] | yes | partly (P1-34) |
| 13 | apps/api/domain/income_tax/relief_reach.py:38-46 | Who each relief reaches (87A, 16(ia), senior slabs, salary head) | graded [S] | yes, probably | no |
| 14 | apps/api/domain/income_tax/aop_boi.py:44-64, 84-95 | §167B wording; §2(29C) MMR "including surcharge" reading | graded [S] | yes, probably | MMR reading: yes; §167B wording: no |
| 15 | apps/api/domain/income_tax/return_type.py:14-22, 87-96, 290, 366, 403, 532 | §139(5) pre-AY 2026-27; updated-return window; §140B bands ("60/70 reported") | graded [S] | yes (finance-act-2025, ita-1961) | yes |
| 16 | apps/api/domain/income_tax/loss_utilisation.py:27; services/bf_loss_service.py:22 | A revised return replaces the original's use of a loss | graded [S] | yes, probably (s.139(5)) | not traced |
| 17 | apps/api/domain/income_tax/statutory_rates.py:20-31; domain/tds/section_rates.py:47-56 | Docstrings say FY 2025-26 was verified against a "training-confirmed" Finance Act | stale wording (entries are verified, Dec 2026; known) | yes | n/a (code comment) |
| 18 | apps/api/domain/tds/section_195_rates.py:457-461; routers/tds.py:463-468; domain/tds/residency.py:293-297 | Docstrings say "True for FY 2026-27 alone" and "FY 2025-26 reconciled, not checked line by line"; the user gap sentence says a year's rates "were reconciled" | stale (FY 2025-26 verified 17-12-2026) | yes | the gap sentence misdescribes |
| 19 | apps/api/domain/tds/interest.py:62-70 | §201(1A) month counted as calendar months touched | graded [S] | partial (ita-1961 s.201 rates found; the counting convention is administrative) | **no** (the answer says "counted by calendar month", not that it is unconfirmed) |
| 20 | apps/api/domain/tds/residency.py:178-201 | §194T to a non-resident partner: which provision governs is unsettled → refused | graded "could not be settled" | yes, probably (ITA 2025 s.393; ita-1961 s.195, s.194T) | yes (refusal sentence) |
| 21 | apps/api/domain/tds/deductee_payment_code.py:72-82 | PAN 4th-character holder types | graded [S] | no | no (low risk) |
| 22 | apps/api/domain/tds/keying_sheet.py:15-20 | FVU / RPU file facts | graded [S] | no | yes (`NO_FVU_FILE_IS_PRODUCED` gap) |
| 23 | apps/api/domain/gst/composition.py:31-34 (see P1-21) | Composition rates | graded [S] | yes | yes |
| 24 | apps/api/domain/gst/gstr8.py:40-50, 443 | "widely reported as Notification 15/2024"; the refusal sentence says the rate "is [S]-graded" | stale (rate read 05-12-2026) | yes | says unconfirmed (stale) |
| 25 | apps/api/domain/gst/irn_scope.py:153; apps/web/lib/invoices/compliance.ts:262-265 | "⚠️ [S] — written from knowledge" on the IRN thresholds, while `VERIFIED=True` and the docstring says read. The browser mirror (business logic in the frontend) carries the same `[S]` label | stale / contradictory | partial (P1-18) | n/a |
| 26 | apps/api/domain/gst/gstr9c.py:74, 98-107, 123, 133, 145, 281, 296 | GSTR-9C ₹5 cr; self-certification permanent from FY 2020-21; 9a and 12E bindings | graded [S] | partial | flag read by Gstr9cWorking |
| 27 | apps/api/domain/gst/rule_37a.py:43-60 | Rule 37A text; supplier 30 Sep and recipient 30 Nov deadlines (Notification 26/2022-CT); re-availment | graded [S] | partial ("37A" appears in consolidated rules part-1; 26/2022-CT not stored separately; not read here) | not traced |
| 28 | apps/api/domain/gst/gstr9_builder.py:70-73 | GSTR-9 table layout before FY 2024-25 | graded [S] | partial (gstr9 offline-utility VBA stored; advisory-557) | not traced (figures unaffected) |
| 29 | apps/api/domain/gst/gstr1_3b_tie_out.py:491 | `locks_outward` docstring says `[S]` though the date was read | stale | yes (advisory-606) | n/a |
| 30 | apps/api/domain/gst/gstr1_3b_tie_out.py:55-57; services/gstr3b_tie_out_service.py:146-148 | Whether the portal puts RCM-held-out supplies in 3.1(a) | graded "could not be confirmed" | not checked (gstr-3b-manual stored) | yes |
| 31 | apps/api/domain/gst/gstr3b_computer.py:225-229 | Advances go in 3.1(a), net of adjustments | graded [S] | not checked (gstr-3b-manual stored) | not traced |
| 32 | apps/api/domain/gst/delivery_challan.py:35-37 vs :875-890 | Docstring says the ITC-04 limit and due dates are `[S]`; the same file later reads Rule 45(3) (₹5 cr) | stale in part | yes (consolidated rules) | n/a |
| 33 | apps/api/domain/gst/itc_04.py:44-48, 78, 93, 100, 115, 185 (see P1-26) | Table names, cadences, 25th | graded [S] | partial | yes |
| 34 | apps/api/domain/gst/iff.py:90-96, 150-160 (see P1-25) | ₹50 L cap; cap measured on invoice value | graded [S] | yes (₹50 L) | not shown |
| 35 | apps/api/domain/gst/uqc.py:44-61 | 44 UQC codes carried from an older repository list | graded [S] | not found (not in e-invoice validations or GSTR-1 Table 12 excerpts) | not traced |
| 36 | apps/api/domain/gst/section_18_6.py:29-48 | Rule 40(2) (5 points a quarter) vs Rule 44(6) (pro-rata months) | graded [S] | **yes** (both rules in consolidated rules part-1) | yes (both readings reported) |
| 37 | apps/api/domain/gst/rcm_documents.py:57-62 | Old s.31(3)(f) proviso: consolidated monthly self-invoice not built | graded [S] | yes (CGST Act consolidated) | n/a (refuses) |
| 38 | apps/api/domain/gst/validator.py:123-128 | Portal tolerance between camt and samt | graded [S] | no | no |
| 39 | apps/api/domain/gst/return_period.py:67-70, 285-292 | Quarterly `fp` / `ret_period` month in the payload | graded [S] | not checked (gstr1-offline-tool stored) | yes (`PAYLOAD_PERIOD_CAVEAT`) |
| 40 | apps/api/domain/gst/gstr1_builder.py:386-400 | `inv_typ` codes R / SEWP / SEWOP / DE "could not be verified" | graded "could not be verified" | partial (SEWP appears in the gstr9 VBA; not in the GSTR-1 tool excerpts) | no |
| 41 | apps/api/routers/payroll.py:321-345; domain/payroll/professional_tax.py:34; routers/payroll.py:396-399 | **Tamil Nadu PT half-yearly slabs "PENDING CA CONFIRMATION"; a revision is only "reported"** (₹180/425/930). Yet the code says modelled states are "verified against the state Act", and the code outranks firm-recorded slabs | unmarked to user (known PT item, but this contradiction is new) | no (no TN text stored) | **no** |
| 42 | apps/api/routers/payroll.py:285-301, 262-283 | West Bengal slabs: no source or read date. Karnataka: read on India Code 30-11-2026, not stored. Maharashtra: stored | unmarked (WB) | WB no; KA no (not stored); MH yes | no |
| 43 | apps/api/domain/payroll/statutory.py:2-6, 56-60, 230-238 | ₹500 admin minimum "no primary source confirming it survived" the 2018 cut; EDLI and admin "as notified … NOT read" | graded "agreement, not verification" | **yes** (S.O. 2011(E) 2018 has 0.50% and ₹500; S.O. 3581(E) 2026 has EDLI ½%), though the 2018 one is under the 1952 Scheme | no |
| 44 | apps/api/domain/payroll/statutory.py:17-19; wage_base.py:90-94 | ESI computed on gross; the Code's narrower wage definition "UNCONFIRMED" | graded unconfirmed | partial (labour-codes/esic-wage-definition-s2-88.txt) | no |
| 45 | apps/api/domain/payroll/pf_wage_election.py:14-22, 61, 148 | Admin charge follows the EPF wage for an elected member | graded [S] | partial | yes |
| 46 | apps/api/domain/payroll/gratuity.py:109-111 | ₹20 L ceiling carried from the repealed Act (S.O. 1420(E)); no Code notification read | carried | yes for S.O. 1420(E) (gratuity-so-1419e-and-1420e); no for the Code | yes ("every settlement says so") |
| 47 | apps/api/domain/payroll/leave_encashment.py:48-49 | §10(10AA) ₹25 L, Notification 31/2023 | unmarked | no (notification not stored) | not traced |
| 48 | apps/web/app/payroll/reports/page.tsx:144-180 | Half-yearly ESI return 11 Nov / 11 May. "Whether it still exists could not be settled"; built in the browser; the row text carries no such word | unmarked to user | partial (ESIC pages stored, not the regulations) | **no** (the row also feeds the overdue / due-soon banner) |
| 49 | apps/api/domain/reporting/schedule_iii.py:111-114, 234-240 | Schedule III "could not be read": caption spellings; credit card → Short-term Borrowings | graded [S] | **yes** (companies-act-2013-schedule-iii.txt now stored: "Loans repayable on demand") | no |
| 50 | apps/api/domain/fixed_assets/cwip.py:29-32 | CWIP ageing row labels and band captions | graded [S] | not found ("temporarily suspended" absent from the stored Schedule III) | not traced (figures unaffected) |
| 51 | apps/api/domain/banking/pdc.py:23-29, 64-70 | Cheque valid 3 months (RBI, from 01-04-2012) | graded [S] | no (RBI circular not stored) | yes (sentence says "[S]") |
| 52 | apps/api/domain/related_party/disclosure.py:72-76; dpdp/retention.py:128-135; demo/fixture.py:695 | AS 18 text (P1-37); retention "search results only" (P1-39); demo-fixture exemptions [S] | graded [S] | no / partial / n/a | see P1 rows; demo: n/a |

Also met and judged fine (they refuse or decline rather than state a figure): esic.py:27 (reason codes), identity.py:30-82 (ESIC and LIN patterns), lwf.py (known), bonus_register.py:54 (forms), practice/concentration.py and analytics.py (ICAI percentage), act_2025.py:18 (unconfirmed section map not used), msmed_interest.py:77, gstr4_annual.py:80-89, gst_rule_43_service.py:142 (stays monthly).

---

## Part 4 — User-facing statutory sentences with a citation and no sign the text was read (SAMPLE ONLY)

How far I got: about 18 sentences sampled. GST: late_filing, compliance_engine, eway, gstr9c, house_property-style NOT_MODELLED lists. TDS: interest, compute routes. Income tax: itr_engine warnings, house_property, return_type. Payroll: gratuity, bonus, ESI. This is not a sweep.

| # | file:line | what it rests on | state | a stored source could confirm it? | does the screen or answer say it is unconfirmed? |
|---|---|---|---|---|---|
| 1 | apps/api/domain/gst/late_filing.py:340-344, 359-362 | "Section 50(1) at 18% per annum (Notification 13/2017-Central Tax)" on Rule 37 and Rule 42 interest | verified (claimed read 18-09-2026) | partial (13/2017-CT not stored; Rule 42(2) stored) | n/a |
| 2 | apps/api/domain/compliance_engine.py:117-128 → deadline screens | GSTR-1 11th (monthly) / 13th (QRMP) | **18-12-2026: named** (s.37(1) as stored says the tenth and lets the Commissioner extend it; the extension notifications are not held, POST-A-743) | no | the engine's note says so; the screen shows the date |
| 3 | apps/api/domain/compliance_engine.py:130-147 | GSTR-3B 20th; QRMP 22nd/24th by state (Notification 29/2020) | **18-12-2026: read** (rule 61(1)(i) and (ii) with its Table) | yes | n/a (unknown state: "assumed") |
| 4 | apps/api/domain/compliance_engine.py:174-177 | GSTR-9 due 31 December (s.44) | **18-12-2026: read** (rule 80(1)) | yes | n/a |
| 5 | apps/api/domain/compliance_engine.py:371-395 | ESI deposit within 15 days (ESI Regulation 31; "21st until 2017") | unmarked | no (ESI regulations not stored) | no |
| 6 | apps/api/domain/income_tax/itr_engine.py:946-954 | "§80CCD(2) … understood to have raised this to 14% … not verified … so the lower figure is used" | **18-12-2026: found fixed** (the cap is read from ita-1961-s80CCD.txt and its footnote 89: 14% under the new regime from FY 2024-25, s.124(2) of the 2025 Act; `section_80ccd2_cap_percent`) | **yes** (ita-1961-s80CCD.txt) | says unverified when the text is held |
| 7 | apps/api/domain/tds/interest.py:205, 226, 278 | "§201(1A)(ii) charges 1.5% for every month or part of a month … counted by calendar month" | **18-12-2026: read** (s.201(1A)(i) and (ii), 1% and 1.5%; 2025 Act s.398(3)(a) the same; s.234E(1)-(3) and s.427 for the ₹200-a-day fee and its cap; the fee's "paid before delivery" was cited to s.234E(4) and is s.234E(3), corrected). The month count is not in either text and stays two readings (POST-A-726 (3)) | yes | the two readings are shown |
| 8 | apps/api/routers/tds.py:330-360 | Compute-amount answer: `rates_verified: true` for a substituted year | **18-12-2026: found fixed** (`rates_verified` and `rate_gap` are asked of the year REQUESTED, so a substituted year says it is not verified) | n/a | no (P2-7) |
| 9 | apps/api/domain/gst/eway.py:170-211 | "exceeds the ₹50,000 limit in Rule 138(1)", Explanation 2 measurement | **18-12-2026: read** (rule 138(1), "exceeding fifty thousand rupees"; Explanation 2 includes the taxes and cess charged) | yes | n/a |
| 10 | apps/api/domain/gst/gstr9c.py:125-131 | Label "Above ₹5 crore — GSTR-9 and GSTR-9C, self-certified" | **18-12-2026: read** (rule 80(3) as substituted by 30/2021-CT, "exceeds five crore rupees" and "self-certified"; rule 80(3A) for FY 2020-21; Circular 246/03/2025-GST dates it 01-08-2021); the label cites rule 80(3). `VERIFIED` stays False: the Table 5 and 7 row signs are in no stored text | yes | via `gstr9c_verified` (still False, for the row signs) |
| 11 | apps/api/domain/income_tax/house_property.py:113-125 | NOT_MODELLED: "§25A, §25B … taxed in the year of receipt, with a 30% deduction"; "§71(3A) under the old regime, nothing under §115BAC(2)" | **18-12-2026: read** (s.25A(1)-(2), 30%; the stored Act has no s.25B, so the note no longer cites it; 2025 Act s.23(3) the same; the set-off bar is s.115BAC(2)(ii)(b), now cited; s.71(3A)'s two lakh rupees read) | yes | n/a |
| 12 | apps/api/domain/income_tax/loss_carry_forward.py:155-157 | Expiry sentence "§72(3): 8 assessment years from …" | **18-12-2026: read** (s.72(3), "more than eight assessment years immediately succeeding the assessment year for which the loss was first computed"; ss.71B and 74 the same; POST-A-368) | yes | n/a |
| 13 | apps/api/domain/income_tax/return_type.py:288-291, 530-536 | Revised-return and §140B caveats | **18-12-2026: read** (the old s.139(5) in the stored Act's footnote 55, Act 13 of 2021 w.e.f. 1-4-2021; the 48 months of s.139(8A) in its footnote 56, Act 7 of 2025 w.e.f. 1-4-2025; s.140B read 15-12-2026) | yes | yes |
| 14 | apps/api/domain/income_tax/tax_audit.py:465-469 | "s.58(2) reaches a business only up to ₹2,00,00,000 … ₹75,00,000" | verified (ITA 2025 read) | yes | n/a |
| 15 | apps/api/domain/payroll/bonus.py:135-180 | Bonus ₹21,000 eligibility / ₹7,000 calculation ceiling (S.O. 4711(E), 4710(E)) | verified | yes (labour-codes bonus S.O.s) | n/a |
| 16 | apps/api/domain/payroll/gratuity.py:109-111, 300-320 | ₹20 lakh gratuity ceiling | carried and said | partial | yes |
| 17 | apps/web/app/payroll/reports/page.tsx:157-180 | "Half-yearly ESI return — ESIC Portal (employees ≤ ₹21,000/month)" | unmarked | partial | no (P3-48) |
| 18 | apps/api/domain/banking/pdc.py:66-70 | Stale-cheque sentence (RBI, 3 months) | graded [S] and said | no | yes |
