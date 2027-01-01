# The no-assumption sweep: the first list (17-12-2026)

POST-A-732, the owner's rule of 15-12-2026: nothing the product computes or tells a CA, and nothing a ledger
line states, may rest on a figure, rate, date or legal reading that no primary source confirms. The item's
own words: "The first list, the product's places and the ledger's lines together, goes to the owner before
any change." **This is that list.** It went to the owner on 17-12-2026; what has changed since is in the last
section.

## How it was made

Three read-only passes on 17-12-2026 (IST):

- **The product's code:** every rate or statutory registry and its verified mark, every place that answers
  for a year, class or state it does not hold, every comment graded `[S]` or `[U]` or worded "reported",
  "unconfirmed" or "from memory", and a sample of the rule sentences a screen shows.
- **The records:** `docs/compliance/00` to `10`, the readings of 15-12-2026, every design record and
  CLAUDE.md.
- **The ledger:** every open line in `docs/open-items/` and the questions in the owner's list.

Each point was checked against the primary texts stored in `docs/compliance/sources/`. The detailed tables
are in this folder: [code.md](code.md), [records.md](records.md) and [ledger.md](ledger.md). **They are a
first pass**: before anything changes on a row, the row's source is read again and the change is made from
the text. Three findings were re-read by hand while this list was being put together, and all three held:
the §80CCD(2) proviso, the omission of Rule 26's provisos (the notification and CBIC's consolidated rules
agree) and the Rs 25,000 PF ceiling the payroll code already holds.

| pass | what was found |
|---|---|
| code | 40 registry rows, 16 places that answer for something not held, 52 graded comments, 18 rule sentences sampled (a sample, not a sweep) |
| records | 195 statements: 64 a stored text now confirms (46 fully, 18 in part), 14 a stored text contradicts, 4 contradicted only by rulings read but not stored, 37 left open, 76 with no stored source |
| ledger | 102 lines (93 ledger lines, 9 owner-list questions): 41 a stored text settles, 31 in part, 29 with no stored source, 1 not checked |

## 1. What the product gets wrong today, by a text already stored

These come first because a figure a CA sees is wrong or is presented as more certain than it is.

1. **The employer's pension contribution, §80CCD(2).** Under the new regime the engine allows 10 per cent of
   salary for a private-sector employee and warns that 14 per cent is "not verified". The stored section has
   the proviso substituting fourteen per cent where income is taxed under §115BAC(1A), inserted by the
   Finance (No. 2) Act 2024 with effect from 1-4-2025, so from tax year 2024-25. The allowance is too low
   (code.md P3-1).
2. **Answers that use another year's figures and do not say so.**
   - The three presumptive-income calculators (§44AD, §44ADA, §44AE) answer for any year with FY 2026-27
     limits and say nothing.
   - The TDS amount calculator, the section list and the 26Q warnings, and the §195 resolution: for a year
     the registry does not hold, they use FY 2026-27 figures and report them as verified, because they read
     that year's flag.
   - MAT for an earlier year would be computed at FY 2026-27's 14 per cent with no credit, covered only by
     the income-tax engine's general warning.
   - Payroll's PF and ESI rates for a year not held are taken from FY 2026-27 without a word; the tax-audit
     exclusion for presumptive declarers does the same for FY 2023-24 and 2024-25 (the figures happen to
     match).

   The screens offer only years that are held, so these are reached mainly by a direct request; the rule is
   broken all the same (code.md Part 2).
3. **Professional tax.** Tamil Nadu's slabs are marked "pending CA confirmation" in the code while the code
   calls them verified, applies them without a word and lets them override slabs a firm records. West
   Bengal's slabs name no source. Only Maharashtra's notification is stored (code.md P3-41).
4. **Chapter VI-A limits** (§80C, §80D, §80TTA and §80TTB, §24(b), §71(3A)) are held once, not by year, and
   carry no verified mark. The house-property and salary worksheets mark themselves unverified in a field no
   screen shows. The stored 1961 Act can confirm most of them (code.md P1-35, P1-27).
5. **The cost inflation index for 2001-02 to 2024-25** (24 years) was checked only against secondary
   publishers. The base notification is not stored and nothing on screen says so (code.md P1-6).
6. **ESI's wage base.** ESIC's circular of 11-12-2025, stored, applies the Code's §2(88) wage definition to
   ESI from 21-11-2025. The product still computes ESI on gross pay. The circular settles which definition
   applies; how the exclusions and the one-half rule then work for ESI is still to be read (records.md X15).
7. **Three readings that rulings point the other way on, read on 15-12-2026 but not stored:** whether
   surcharge and cess go on top of §206AA's 20 per cent floor (the code adds them), whether §201(1A)'s months
   run from the date of deduction (the code counts calendar months), and whether §80GG reaches a HUF (the code
   allows individuals only). The rulings are to be stored and read before the code changes either way.

## 2. Records a stored text contradicts

Correcting these changes no figure but stops a wrong statement being built on. Detail in records.md, rows X1
to X15.

- **Rule 26:** a company or LLP is not required by the rule to sign GST returns with a DSC. All the provisos
  of Rule 26(1) were omitted from 01-11-2021 (Notification 32/2021-CT); the records still call it a DSC rule.
- **GSTR-3B Table 3.2** is locked from the November 2025 period (advisory 640), not July 2025.
- **The three-year bar on returns** applies on the portal from the July 2025 period (advisory 607), not
  September.
- **E-invoicing below Rs 500 crore** can go through an ERP and direct API access, not only a GSP; the e-way
  bill API test is about 10,000 transactions a month per GSTIN, not a turnover line.
- **GSP eligibility** asks for no ISO 27001 certificate.
- **§400(2) of the 2025 Act** is a power to remove difficulties and says nothing about treaties.
- **MCA:** Rule 8(4) accepts a class II or class III DSC; the records say class 3 is mandatory.
- **DPDP Act:** a transfer abroad is restricted "by notification", not "by order"; the words "where a breach
  occurs" are not in the penalty Schedule.
- **ERI:** there are three types and the bank guarantee applies to all three.
- **AMT** is switched off for §115BAC by §115JC(5), not §115JEE (the effect is right, the citation is not).
- **E-way bill validity:** the 20 km slab also covers a multimodal shipment with a leg by ship.

## 3. Labels that still say unverified although the text is stored

These need a re-grade, and some an unverified flag turned off once the row is re-read: the GSTR-8 rate
(shown on screen), the IRN thresholds (the browser's copy), the July 2025 GSTR-3B lock, the ITC-04 cadence,
payroll's EDLI and administration charges, §195 for FY 2025-26; and in the records the CMP-08 rates, the IFF
cap, the e-way bill validity slabs, the §44AB thresholds, the loss carry-forward periods and the §54 caps.

## 4. Ledger lines to rewrite

- **A stale marker beside its own answer:** POST-B-109, POST-A-067 with S18, POST-B-145 with S9, POST-C-129,
  POST-C-042 (calls Notification 15/2024-CT unreachable; it is stored), POST-B-251, POST-C-150.
- **A line a later reading contradicts:** POST-C-181 (DSC under Rule 26), POST-B-161 (cites the old pension
  scheme's paragraph), POST-C-125 and POST-B-161 (state the Rs 15,000 PF ceiling, which is Rs 25,000 from
  17-09-2026).
- **Professional tax and labour welfare fund lines** rest on search fragments; only Maharashtra is stored.
- **The DPDP Rules 2025 and CERT-In's Directions are not stored**, so every line resting on them names no
  source.

## 5. Texts to fetch

Most of the open rows wait on a text that is not stored: the DPDP Rules 2025; CERT-In's Directions of 2022;
the treaty texts behind §90(2) (the §195 module rests on them); the §393 payment-code table and Protean's
statement file specification; the base cost inflation index notification of 2017 and each later one; each
levying state's professional-tax and labour welfare fund notifications; Notification 78/2020-CT; and the
rulings of 15-12-2026. Each is fetched where the network allows and otherwise asked of the owner by its exact
name.

## 6. The order the changes would take

Once the owner has seen this list, each step as its own batch, every row re-read from its text first:

1. The product's wrong figures in section 1 that a stored text settles (§80CCD(2), the silent
   substitutions, the professional-tax labels, the Chapter VI-A limits).
2. The records corrected (section 2) and re-graded (section 3).
3. The ledger lines rewritten (section 4).
4. The texts fetched (section 5), then the open rows read area by area; where no text settles a point, the
   screen says so and the CA supplies the figure or chooses the reading.

## What has changed since (kept up to date as each batch lands)

- **17-12-2026, the first batch of step 1:**
  - §80CCD(2) allows 14 per cent of salary under the new regime from FY 2024-25 (10 per cent before), and the
    warning that said 14 per cent was unverified is gone;
  - the TDS amount calculator, the section list, the 26Q warnings and the §195 resolution ask whether the year
    REQUESTED is held, so another year's figures are no longer called verified, and the calculator and the
    list carry the sentence saying so;
  - the §195 gap sentence no longer calls a substituted year "reconciled";
  - the three presumptive-income calculators name the year whose limits they used and say, in words, when it
    is not the year asked.
- **17-12-2026, the second batch of step 1:** every Chapter VI-A figure the income-tax engine uses was read off
  both Acts: §80C, §80CCD(1B), §80D with its check-up sub-limit, §80TTA, §80TTB, §24(b) and §71(3A) in the
  engine, and §80DD, §80DDB, §80E, §80EE, §80EEA, §80GG and §80U in the deductions module (the 1961 Act as
  amended for FY 2025-26, the 2025 Act's ss.22, 109, 123, 124, 126 to 131, 134, 153 and 154 for FY 2026-27).
  Every figure matched; the module is marked read and its answers no longer say the limits were "recorded
  from knowledge". One RULE did not: the preventive health check-up's ₹5,000 is for the assessee's side and
  the parents' side together (§80D(2A); 2025 Act s.126(3)), and the engine allowed ₹5,000 on each side, an
  over-claim of up to ₹5,000. It is fixed in the same change.
- **17-12-2026, the third batch of step 1:** professional tax. Karnataka's Act as amended through Act 22 of 2026
  was fetched from India Code and stored; it matches the product's slab. Tamil Nadu's amounts (marked "pending
  CA confirmation" in the code) and West Bengal's (India Code holds only the 1979 Act as enacted, also stored)
  rest on no text, so the two states are no longer computed: a run deducts nothing there, names the gap and
  uses the slabs a firm records in Settings. The employee form's labels say so.
- **17-12-2026, the fourth batch of step 1:** labels a stored text now settles. §140A(1)'s order for a short
  self-assessment payment (fee, then interest, then tax) was read off the Explanation and the 2025 Act's s.266,
  so the module is marked read and its answers no longer say the order is "recorded from knowledge".
  §32(1)(iia)'s additional depreciation was read off the clause and the 2025 Act's s.33(8)-(9): marked read, and
  the sentence a tick asserts now names ships and aircraft and calls the four exclusions the SECOND proviso, as
  the readings of 15-12-2026 asked. The GSTR-8 range sentence no longer points a CA at a code file: it says the
  central-tax half is read (Notification 15/2024-Central Tax) and the integrated and State halves are not held.
  Stale "written from knowledge" labels on the e-invoice thresholds (both copies), the July 2025 GSTR-3B lock
  and the ITC-04 limit, all read earlier, were corrected.
- **17-12-2026, step 2 (records a stored text contradicts):** every contradiction in section 2 was corrected in
  the record itself, each from its stored text and saying what it used to say: Rule 26 (`02`, `07`, `08`), the
  GSTR-3B Table 3.2 lock and the three-year bar dates (`02`), the e-invoice and e-way bill access routes (`02`,
  `07`, `08`), the GSP criteria's absent ISO 27001 (`02`), s.400(2) of the 2025 Act (`03`), the MCA certificate
  class under Rule 8(4) (`04`, `07`, `08`), the two DPDP wordings (`06`), the three ERI types and their bank
  guarantee (`08`), the AMT citation §115JC(5) (the income-tax design record), the e-way bill's ship limb (the
  GST design record) and the ESI wage base, pointed at POST-C-133 (`04` and the annual-update record). X9 (the
  Account Aggregator purpose taxonomy) stays as it was: its source is not stored.
- **17-12-2026, the cost inflation index:** the base notification (CBDT Notification 44/2017, S.O. 1790(E)) and
  its yearly amendments for 2018-19 to 2024-25 could not be fetched (the Department's notification site refuses
  this environment), so the 24 older indices stay as they are and now SAY so: an indexed figure that rests on a
  year other than 2025-26 or 2026-27 carries a sentence naming the year as not read off its notification, shown
  beside the indexed cost on the calculator and the register's preview. The texts stay on section 5's list.
- **17-12-2026, step 3 begun (ledger lines):** the ten lines the ledger table names as contradicting a later
  reading or keeping a stale marker beside their own answer carry a dated sweep note naming the stored text that
  settles or contradicts them: POST-C-181, POST-B-161, POST-C-125, POST-C-042, POST-B-109, POST-A-067, POST-B-145,
  POST-B-251, POST-C-150 and POST-C-129; owner list S18 is marked answered (advisory 543). The other flagged lines
  in `ledger.md` follow in later batches.
- **17-12-2026, step 3 continued:** eight more ledger lines carry a sweep note, each written after its source
  was opened: POST-A-074 (no period for §32(2) and §73A), POST-B-136 (§40(a)(i)), POST-B-185 (Schedule III
  Division II), POST-B-200 and POST-B-107 (Notification 9/2025-CT(Rate) from 22-09-2025), POST-B-210 (the
  "bill to ship to" rule is the Explanation to s.16(2)(b), not a proviso), POST-B-221 (Rule 28's second proviso,
  which the line omits, deems the invoice value the open market value where the recipient has full credit) and
  POST-B-223 (§17(5)(h)); owner list S22 is marked partly answered. The loss carry-forward module, which the
  readings of 15-12-2026 confirmed against both Acts, is marked read.
- **17-12-2026, step 3 continued:** forty-one more ledger lines carry a sweep note. Thirteen are confirmed by a
  stored text, quoted (among them CMP-08, GSTR-4 and GSTR-9C dates, the three-year bar, §80JJAA, §194Q, §44AB's
  clauses, the 2024 capital-gains rates, ESI's deposit day, MSMED s.15 and the bonus base); three are corrected in
  part (POST-B-113 and POST-B-114 said "GSP only" below Rs 500 crore; POST-B-248's Rs 10 crore and Rs 5 crore are
  not in GSTN's criteria); and the rest say UNCONFIRMED and name the text that would settle them (chiefly the DPDP
  Rules, CERT-In's Directions, state professional-tax notifications, customs texts and treaties).
- **17-12-2026, step 3 finished for this list:** the remaining flagged ledger lines carry a sweep note (confirmed
  and quoted, confirmed in part, UNCONFIRMED naming what would settle it, or an unconfirmed commercial figure), and
  owner list S9, S21, S23, S25, S26 and S46 say what the stored texts settle. S25 corrected the product: §112A as
  substituted from 23-07-2024 gives FY 2024-25 ONE Rs 1,25,000 limit on the aggregate of gains before and after
  that date, and the calculator gave a sale of April to 22 July 2024 only Rs 1,00,000; it now applies Rs 1,25,000
  to all of FY 2024-25.
- **17-12-2026, step 4 begun (texts fetched):** the DPDP Rules 2025 (G.S.R. 846(E) of 13-11-2025) were fetched
  from MeitY's own site and stored. They confirm the ledger lines that rested on Rules 3, 6, 7 and 14 (notice,
  safeguards, the 72-hour Board report, the rights request and the 90-day grievance period), correct two
  (POST-B-271 put retention in Rule 14; POST-B-316 read "tagging" into Rules 8 and 14), and corrected the privacy
  record itself: it said Rule 6 names MFA, need-to-know access, vulnerability assessments and incident-response
  procedures and called that verified; the Rule names none of them. CERT-In's Directions could not be fetched
  (its site refuses this environment) and stay on the owner's list with the 2017 cost inflation index
  notification and the Tamil Nadu and West Bengal professional-tax texts.
- **17-12-2026, step 4, the last silent substitutions (code.md Part 2):** every answer built on another year's figures now
  says so in the answer itself:
  - minimum tax (P2-3): a MAT or AMT answer for a year the module does not hold names the year whose rate it used and says
    that year's rate and credit rules belong to its own Finance Act, which is not held; the income-tax engine now passes the
    year ASKED, where it used to pass the year it had substituted, so the module could see it;
  - payroll (P2-10): a run for a year holding no PF or ESI contribution rates names that in its gaps beside the income-tax
    one, so finalising needs the typed reason (the wage ceilings are read for the month and are not part of it); this also
    covers P2-11, a wage month before 1 September 2014, which falls in a year not held;
  - the tax audit's presumptive exclusion (P2-5): FY 2023-24 and 2024-25 are held by the tax-audit module and not by the
    presumptive one, and the answer now carries the presumptive module's own sentence for them.
  Kept as they are, with the reason: P2-12 (the B2CL limit for a missing date) and P2-14 (current TDS law for an unusable
  bill date) answer only a document with no date, and production's `client_sales_invoices.invoice_date` and
  `purchase_bills.bill_date` are both NOT NULL (read 17-12-2026), so no stored document reaches either; P2-6, P2-9, P2-13,
  P2-15 and P2-16 already said so or refused.
- **17-12-2026, step 4, two GST figures read off the stored rules:**
  - the composition levy (code.md P1-21): Rule 7 as substituted by Notification 50/2020-CT, read in the consolidated rules,
    gives the CENTRAL half of each rate the product holds (half per cent for a manufacturer or a trader, two and a half for a
    restaurant, three under s.10(2A)); the State half is under each State's own rules, not held, so the flag stays unverified
    and the CMP-08 panel and the registration form now say exactly which half is read, in the server's words, where they used
    to say the rate was "recorded from the Finance Act". Reading the rule found that the manufacturer and the trader share one
    category with different bases (whole turnover against taxable supplies): every statement for that category says so, and
    splitting it is POST-A-742. The s.10(2A) limit of fifty lakh rupees is read off the Act;
  - the invoice furnishing facility (P1-25): Rule 59(2) gives the fifty lakh rupees a month, the 1st-to-13th window, the first
    two months of a quarter and registered recipients; of the later notifications held, none amends sub-rule (2), so the module
    is marked read and its test now holds each figure to the rule's words. The basis of the "cumulative value" is not in the
    rule and stays a reading, said on every answer.
- **18-12-2026, step 4, the code notes a stored text settles (code.md Part 3):**
  - the reinvestment exemptions (P3-6): every window and limit of s.54, s.54B, s.54EC and s.54F is read off the stored 1961 Act
    and a test holds each constant to its words; the one date no stored text gives (s.54EC's narrowing to land or building
    from 1 April 2018, a Finance Act 2018 change) is marked as such;
  - the grandfathering dates of s.55(2)(ac) (P3-3): both read in the 1961 Act and found again in the 2025 Act;
  - FY 2025-26's slab entry (P3-17): the module said it was verified against a "training-confirmed" Finance Act; it is now
    held to the stored Finance Act 2025 by a test (the new-regime table, s.87A, and the old-regime slabs and surcharge of Part
    III of its First Schedule), and the TDS module's matching sentence names the section-by-section readings of POST-A-722;
  - the consolidated self-invoice (P3-37): s.31(3)(f) carries no proviso in the stored Act, so one document per bill is what
    it asks, and the note says so instead of "could not be confirmed";
  - Schedule III's caption spellings (P3-49): the stored Schedule writes "Short-term borrowings", "Long-term borrowings",
    "Short-term loans and advances" and "Employee benefits expense", which are the canonical spellings; that a credit card's
    balance is a loan repayable on demand is now labelled a reading;
  - the half-yearly ESI return (P3-48): no text held says it is still owed, and the payroll calendar's two rows now say so in
    place of a plain description (the Rs 21,000 limit, also unread, is no longer repeated there).
  Not settled by any stored text, and so on the owner's list as POST-A-743: P1-16, P1-17, P1-18 (the notifications behind
  the GST interest rates, the HSN digits and the early e-invoice limits), P1-27 (the quarterly scheme's notifications), P3-30
  and P3-31 (Form GSTR-3B's own instructions; the stored manual does not settle either), P3-48's regulation, P3-51 (the RBI
  cheque circular), P1-37 (AS 23) and P1-39 (s.128 and PMLA s.12). P3-29 and P3-32 were already corrected; P3-46 (gratuity)
  already says on every settlement that its figure is carried over.
- **18-12-2026, step 4, the calendar's GST due dates (code.md Part 4 rows 2 to 4):** GSTR-3B's 20th and the quarterly 22nd or
  24th are read in rule 61(1)(i) and (ii) with its Table; GSTR-9's 31 December in rule 80(1); the IFF's 13th in rule 59(2); PMT-06's
  25th in rule 61(3) (the engine's note cited rule 61A, which is the quarterly option itself, and now names 61(3)). GSTR-1's 11th
  and quarterly 13th are not in the stored texts: s.37(1) says the tenth and lets the Commissioner extend it by notification, and
  those notifications are not held (POST-A-743); the engine's note says so and the dates stay as the portal uses them.
  Rule 138(1)'s e-way bill limit ("exceeding fifty thousand rupees", Explanation 2 counting the taxes and cess charged) and s.72(3)'s
  eight assessment years are read too (rows 9 and 12).
- **18-12-2026, step 4, TDS interest and the late-statement fee (code.md Part 4 row 7):** s.201(1A)'s 1% and 1.5% a month and
  s.234E's Rs 200 a day, capped at the tax, are read in the stored 1961 Act and found again in the 2025 Act (s.398(3)(a), s.427);
  a test holds each figure to its words. The answer said the fee is payable before delivery under s.234E(4); the Act puts that in
  s.234E(3), and (4) only dates the section from 1 July 2012. Corrected on the answer, the risk register's note and the record.
- **18-12-2026, step 4, the house-property notes (code.md Part 4 row 11):** s.25A's 30% on arrears and unrealised rent is read,
  with the 2025 Act's s.23(3); the stored Act runs from s.25A to s.26, so the note's s.25B (no longer in the Act) is dropped. The
  new regime's set-off bar is cited to s.115BAC(2)(ii)(b), and s.71(3A)'s two lakh rupees is read.
- **18-12-2026, step 4, GSTR-9C (code.md Part 4 row 10):** the five-crore line and self-certification from FY 2020-21 are read in
  rule 80(3) and (3A) (Circular 246/03/2025-GST dates the change to 1 August 2021); the label cites rule 80(3) and a test holds it.
  The statement still says its figures are unchecked, because the signs of Table 5's and 7's adjustment rows are in no stored text.
- **18-12-2026, step 4, whether a supply is inter-State:** the basis sentence on every invoice cited "CGST §8(1)"; the stored
  CGST Act's s.8 is the composite and mixed supply rule, and its s.2(64) and (65) give an intra-State supply the meaning in
  section 8 of the IGST Act. The sentences now cite IGST §7 (different states) and §8 (the same state), without sub-section
  numbers, because the IGST Act is not stored; it is added to POST-A-743 as item (13). Item (5) there is settled by rule 80(3).
- **18-12-2026, step 4, GST modules with no reading recorded (Part 4 widened beyond the sample):** read and found right against
  the stored Act and Rules: Rule 46(b)'s sixteen characters, letters, digits, hyphen and slash (the invoice-series refusals);
  s.16(2)(aa), s.49(4) with s.2(82) (reverse charge paid in cash; Rule 36(4)'s answers); Rule 46(p) and s.2(47)/(78) (the supply
  classification warnings); s.2(62)(a) with Rule 36(1)(d) (a bill of entry); s.25(1) (registration state-wise). Corrected: GSTR-2B's
  place-of-supply reason cited a bare "§16(2) with §12/§13", and CGST ss.12 and 13 are the time of supply; it now names CGST s.16(2)
  with IGST ss.12 and 13. Not settled: the Customs Act sections the bill-of-entry notes cite (ss.27, 47, the s.47(2) proviso and
  Notification 134/2016-Customs) are not stored; they are citations, not figures, and stay as written.
- **18-12-2026, step 4, s.43B(h):** the clause and the first proviso's carve-out ("except the provisions of clause (h)") are read in
  the stored 1961 Act, and MSMED Act s.15 (45 days), s.2(b) (the appointed day, acceptance and deemed acceptance) and s.2(n) (a micro
  or small enterprise) in the stored MSMED Act: the module's sentences are right. That the clause reaches AY 2024-25 onwards (Finance
  Act 2023) has no footnote in the stored Act; the Finance Act 2023 is added to POST-A-743 as item (14).
- **18-12-2026, step 4, payroll perquisites and leave encashment:** rule 3(1)'s accommodation table (10% above 40 lakh, 7.5% above
  15 lakh, 5% elsewhere, 2011 census) is read in the stored 1962 Rules, substituted by the IT (Eighteenth Amendment) Rules 2023 with
  effect from 1-9-2023, which is what the module holds; the pre-amendment table it keeps for earlier years is not in the stored
  text (it was substituted). The leave-encashment limit of Rs 25,00,000 is a notified figure in both Acts (s.10(10AA)(ii); the 2025
  Act's Schedule entry 14(c)); CBDT Notification 31/2023 is not stored and is added to POST-A-743 as item (15).
- **18-12-2026, step 4, the return windows and two stale rows (code.md Part 4 rows 6, 8 and 13):** the revised return's rule before 1-3-2026 is read in the stored Act's footnote 55 to s.139(5), which quotes the sub-section as it stood (Act 13 of 2021, w.e.f. 1-4-2021: "at any time before three months prior to the end of the relevant assessment year or before the completion of the assessment, whichever is earlier"), and the updated return's forty-eight months in footnote 56 (Act 7 of 2025, w.e.f. 1-4-2025); the answer quotes the first and no longer calls either read from knowledge. Rows 6 (the s.80CCD(2) cap) and 8 (the compute-amount answer's verified flag) were already fixed in step 1 and are marked so. AS 3, the cash-flow standard POST-A-348 waits on, is not stored (only AS 1 and AS 2 are).
- **18-12-2026, step 4, which form a TDS statement goes on:** the product cited "Rule 31A(4)" (and "(4)(a)", "(4)(b)") in about fifty
  places for the split of deductions between 26Q and 27Q. The stored rule 31A(1) names the forms ((a) 24Q for salary, (b)(i) 27Q for
  a non-resident deductee, (b)(ii) 26Q for every other); rule 31A(4) is what a deductor records when preparing a statement. Every
  citation now names rule 31A(1), and the two sentences that name the year's form cite the year's rule (`vocabulary.statement_rule`:
  rule 219(1) and its Table of the 2026 Rules from tax year 2026-27, where the forms are 138, 144, 140 and 143).
- **18-12-2026 (IST), sweep batch 3:** Part 3 of `code.md` was checked file by file against the code as it stands. Rows 2 (§80D), 24 (GSTR-8) and 25 (the IRN thresholds) were already settled and are marked so; row 10 (§140A's Explanation) and row 18 (the s.195 registry) kept a stale sentence each, now corrected; row 33 (ITC-04) is read for its cadences and due date in Rule 45(3) with Notification 35/2021-CT, and its form's table names stay graded because the form is not stored. Still open in Part 3 for want of a text: row 16 (a revised return standing in the original's place is a reading, not words of s.139(5)), row 26 (GSTR-9C's table bindings, beside the stored 9C utility), row 27 (Notification 26/2022-CT), row 47 (Notification 31/2023's Rs 25 lakh), and rows 21, 22, 35, 38, 40, 50 and 51, where no stored text reaches.
- **19-12-2026, every open point traced to the document it needs:** the three passes (code, records, ledger) were walked row by row against what is now stored, what later batches settled and what the ledger already asks. What a stored text settles is Claude's reading and went to POST-A-759 with the stale notes found on the way; three record sentences that rest on nothing the product computes are reworded rather than asked; every document neither stored nor asked was added to POST-A-743 as items (17) to (38) (CERT-In's Directions and CBDT Notification 44/2017, asked until then only in the owner list, among them), and item (14) was struck because the Finance Act 2023 is stored. docs/open-items/documents-by-website.md is now the whole fetch list. Not traced, and said: the full set of rule sentences screens show (the code pass sampled 18; a rough count is several hundred in the browser and over a thousand with the server's answers) is left to the area-by-area work of step 4.
- **22-12-2026, the notes a stored text already settles (POST-A-759, POST-A-765, POST-A-432):** AOC-4 is certified by a chartered
  accountant, company secretary or cost accountant in practice, except for a One Person Company or a small company (Fees Rules rule
  8(12)(b)(iv)); the DPDP log period is rule 6(1)(e) with rule 8(3), which also asks for ERASURE after the year (POST-A-769); the
  IGST sub-sections are back in the inter-State sentences (IGST Act stored); GSTR-9's layout before FY 2024-25 is the utility's own;
  the work-in-progress ageing labels are Schedule III's; ITC-04's tables and State list are GSTN's tool's (22-12-2026). Rows 138 and
  145 of `records.md` were settled by POST-A-729 and are marked. **One trace of 19-12-2026 was wrong and was not followed:** a partner's
  salary or interest is Sl. No. 7 of the 2025 Act's table "FOR PAYMENTS TO ANY PERSON" (s.393(3)), not of the residents' table
  (s.393(1)), so whether it or Sl. No. 17 of s.393(2) governs a non-resident partner is still open and the product still refuses it.
- **24-12-2026, the rule sentences, GST area 1 (POST-A-732):** the full pass of the sentences a person is shown began; its
  record is `sentences-gst.md`. Area 1 (late fees, interest, due dates, the three-year bar, the correction windows,
  composition, GSTR-4, GSTR-8, quarterly returns and the IFF): 100 sentences that state a rule, 88 right, 4 corrected, 8 that
  already say the point is unsettled. A figure was wrong: a GSTR-8 due before 1 October 2022 was priced at section 47(1)'s
  fee, and the sub-section named section 52 only from that day (Finance Act 2022 s.108). A date in a file was wrong: a
  quarterly GSTR-1 and GSTR-3B file carried the quarter's first month, and GSTN's offline tool manual and the portal's
  GSTR-3B manual say the last (this settles POST-C-027). And every quarterly GSTR-1 now states rule 59(3): what was
  furnished through the IFF is not furnished again in the quarterly return.
- **24-12-2026, the rule sentences, GST areas 2 and 3 (POST-A-732):** GSTR-1 and the documents behind it (101 sentences that
  state a rule: 90 right, 6 corrected, 4 waiting on a document, 1 held for the correction below) and GSTR-3B with input tax
  credit (51: 43 right, 8 corrected). No figure or date was wrong in these two areas' sentences; the corrections are to
  what a sentence says the law is (FORM GSTR-1A left out, section 39(9) for a filed GSTR-3B, rule 43's provisos as
  substituted, the reasons GSTR-2B marks a credit unavailable, reverse charge and GSTR-2B). One figure WAS found beside
  them and is corrected next: the row of GSTR-3B Table 4(A) a blocked credit on an import or a reverse-charge supply is
  shown in (Circular 170/02/2022-GST, paragraph 4.3(A)). One question goes to the owner's list for a practising CA: whether
  a reverse-charge invoice from a registered supplier is held to GSTR-2B. The golden fingerprints of the GSTR-3B computer
  were regenerated because they hash the rule 36(4) sentences: 90 of 300 cases carry one of the reworded sentences.
- **24-12-2026, a figure corrected (POST-A-732):** GSTR-3B Table 4(A)(1) now shows the whole of an import's IGST and cess,
  the part blocked under section 17(5) included, as Circular 170/02/2022-GST paragraph 4.3(A) says each field of Table
  4(A) does; the blocked part used to fall into row 4(A)(5). The totals, the credit and the tax payable were never wrong.
- **24-12-2026, the rule sentences, GST area 4 (POST-A-732):** e-invoice, e-way bill, delivery challans and FORM GST ITC-04:
  135 sentences that state a rule, 121 right, 11 corrected, 1 that says it is unconfirmed, 2 waiting on a document
  (Notification 70/2019-Central Tax). No figure was wrong. One point is open and worth settling: which midnight ends an
  e-way bill's day (Explanation 1 to rule 138(10)); the product's served date and NIC's sample agree, its walk-through
  said a day earlier and was corrected, and the portal's FAQ would settle it.
- **24-12-2026, the rule sentences, GST area 5, and a date corrected (POST-A-732):** the filing walk-throughs for GSTR-1,
  GSTR-3B, GSTR-9 and the IRN: 122 sentences that state a rule, 107 right, 13 corrected, 2 waiting on a document (that a
  filed GSTR-3B is given an ARN). **A date was wrong:** the annual return and the GSTR-9C for FY 2020-21 are due on
  28 February 2022 (rule 80(1A) and (3A)), and the product gave 31 December 2021; the late fee for that year, the
  calendar and the day GST records of that year may be released (now 28 February 2028, was 31 December 2027) follow the
  rule's date. **The line above that the three-year bar "applies on the portal from the July 2025 period (advisory
  607)" is half of what GSTN said:** advisory 633 of 29 October 2025, stored today from the portal's own feed, says
  "from November 2025 Tax period" in the same sentence, and neither advisory says the other was put off, so the product
  now names both and no longer says a barred return cannot be filed at all (GSTN's FAQs give an application to unbar it,
  and 30 days once approved). Also corrected: imports and the Invoice Management System (GSTN's page gives two answers),
  the day Table 4's layout changed (the August 2022 tax period, not a day), rule 88A's citation, the other modes of
  signing with a code, the e-invoice schema version from 1 January 2027, and the name of the ARN.
- **24-12-2026, the rule sentences, GST area 6, and six figures corrected (POST-A-732):** the annual return (GSTR-9) and the
  reconciliation statement (GSTR-9C): 117 sentences that state a rule, 85 right, 23 corrected, 1 that says it is
  unconfirmed, 8 waiting on a document (the base FORM GSTR-9 and a complete FORM GSTR-9C). **Figures:** GSTR-9's total
  turnover, row 5N, is the form's 4N + 5M - 4G and was 5M + 4H, so a client's reverse-charge purchases were in its
  turnover and its credit notes were not taken off; for a year before FY 2024-25 a reclaimed credit was in both 6B and
  6H, so 8B counted it twice; 6J ran the wrong way; GSTR-9C's 7F is 4N less 4G and was 4N; 5R and 7G run "Q - P" and
  "F - E" and ran the other way; and the annual return's late fee takes its daily rate from the turnover of the year the
  return is for (Notification 7/2023-Central Tax, "in the relevant financial year"), where the product had used a rate
  only when two years agreed and otherwise the lowest. **The entry above for area 5 overstated one effect:** no rupee
  late fee moved with the FY 2020-21 due date, only the count of days late, the calendar and the retention date; the
  fee for a year before FY 2022-23 is not worked out except at the 2023 amnesty's ceiling. Also read: the signs FORM
  GSTR-9C prints against Table 5's rows, so the sentence that called them unread is corrected and the module's
  unverified flag is lifted; working 5P and 7E out by those signs is not built and goes to the ledger at the end.
- **24-12-2026, the GST sentence pass, a figure found while reading the services.** GSTR-3B Table 3.1(a) now carries the
  value of a client's own sales on which the customer pays the tax, with no tax, as FORM GSTR-3B's row (a) and GSTN's
  GSTR-3B FAQs (3.1(a) is filled from GSTR-1 Table 4B too) have it; the product had put that value in no row of Table
  3.1. No tax, credit or turnover figure moved. The entry is in `sentences-gst.md` under "Figures corrected"; the
  sentences of that area are counted when the area is written up.
- **24-12-2026, the GST sentence pass, area 7: the GSTR-2B reconciliation, the IMS worksheet and the server's other GST
  sentences.** 55 sentences that state a rule, 47 right, 5 corrected, 3 that say they are unconfirmed, none waiting on a
  document. **Readings the product acted on that were wrong:** a filing date before the end of the period was refused
  outright, where GSTN's GSTR-1 FAQ 41 lets a casual taxable person and a registration being cancelled file earlier and
  its GSTR-3B FAQs have a cancelled quarterly filer file the month after; a non-resident taxable person was treated as
  filing GSTR-1 and GSTR-3B, where sections 37(1) and 39(1) leave one out and rule 63 gives FORM GSTR-5; and the calendar
  generated GSTR-1, GSTR-3B and GSTR-9 deadlines for registration types those sections and section 44 leave out. Also:
  the IMS worksheet now says a credit note can be kept pending for one tax period only (GSTN's advisory of 23 September
  2025), and the refusals of CMP-08 and GSTR-4 no longer tell an Input Service Distributor that it files GSTR-1 and
  GSTR-3B. For the ledger at the end: the first registration of a client has no end date to record; the filing-date
  refusal does not yet name the exception; the annual return is still offered for a casual taxable person; GSTR-5, 6, 7
  and 8 have no dates on the calendar.
- **24-12-2026, the GST sentence pass, area 8: the GST screens' own sentences.** 78 sentences that state a rule, 66
  right, 6 corrected, 6 that say they are unconfirmed (each a screen's telling of a point already listed). Corrected: a
  zero-rated supply on payment of tax is IGST section 16(4), not "CGST s.16(3)(b)"; Table 3.1's netting of credit notes
  is the form's instruction, not section 37; Table 3.2 is filled by the portal and locked from November 2025, not
  "checked"; FORM GSTR-4 is section 39(2) with rule 62(1)(ii), not section 44 with rule 80(3); an unregistered seller's
  number in GSTR-8 is the form's "Enrolment no.", not "Rule 12(1A)"; and the Amendments tab now names FORM GSTR-1A. No
  figure changed. Left for the end: the two "ARN (Acknowledgment Reference Number)" labels, which the nightly browser
  check reads.
- **24-12-2026, the GST sentence pass, area 9: the GST sentences on the document screens.** 106 sentences that state a
  rule, 89 right, 15 corrected, 2 waiting on a document. **A figure the product worked out that was wrong:** the row of
  GSTR-3B Table 3.1 was chosen from an invoice's supply type alone, while GSTR-1's table is chosen from the supply type,
  the invoice type and the place of supply, so a deemed export also marked zero-rated went to row (b) and, inside the
  State, lost its central and State tax from the return, and an SEZ supply or an export left at "Taxable" went to row
  (a). GSTN's GSTR-3B FAQs give row (a) Table 6C and row (b) Tables 6A and 6B; the row now follows the GSTR-1 table.
  Corrected sentences: the blocked-credit clauses for insurance and travel benefits (section 17(5)(b)(i) and (iii), not
  the numbering before 1 February 2019) and the thirteen-seat limit for a motor vehicle; "(CGST Act §8)" beside the
  inter-State choice on five screens (IGST Act sections 7 and 8); an import of services under IGST section 5(3); the
  zero-rated routes under IGST section 16(1), (3) and (4); and a deemed export, which is not zero-rated. For the ledger
  at the end: the cess on a zero-rated supply made on payment of tax, and the reach of the proviso closing section
  17(5)(b).
- **24-12-2026, the GST sentence pass, area 10: the GST sentences the server says outside its GST modules.** 102
  sentences that state a rule, 72 right, 21 corrected, 1 that says it is unconfirmed, 8 waiting on a document. No figure
  changed. Corrected: the invoice PDF cited the supplier's particulars to rule 46(b) (the serial number) for rule 46(a),
  and put an unregistered supplier on section 31(3)(c), which is a registered person's bill of supply; "bill to ship to"
  is the Explanation to section 16(2)(b), not the first proviso; the signature is dispensed with for an electronic
  invoice issued under the Information Technology Act, not by "the first proviso" and not only for a digital signature;
  rule 34 takes the Customs rate for goods and the accounting rate for services; the assistant's brief gave the 22nd and
  24th to "small taxpayers" where they are a quarterly filer's; the two assistants' briefs, the built-in answer and the
  seeded GST engagement letter now cite the 11th to Notification 83/2020-Central Tax, the 20th to rule 61 and 31
  December to rule 80; a State code is rule 10(1)'s, not "CGST s.25 and the IGST Act's own list"; rule 46(n) is the
  inter-State invoice; and a ledger narration for integrated tax cites the IGST Act. Waiting: the length of a port code,
  and the compensation cess narrations (the Compensation Act is not stored). **This closes the GST pass: 967 sentences
  in ten areas, 808 right, 113 corrected, 20 that say they are unconfirmed, 26 waiting on a document.**
- **24-12-2026, the TDS sentence pass, area 1: the TDS engine (`sentences-tds.md`).** 209 sentences that state a rule, 169
  right, 24 corrected, 13 that say they are unconfirmed, 3 waiting on a document. Figures and readings corrected: the 2%
  limb of section 194J holds a film royalty and a call-centre operator for FY 2025-26 as well (section 194J(1) and its last
  proviso); a dividend is among the natures relieved from the no-PAN rate (Rule 37BC(1); rule 217(1)); Form 27Q asks for a
  tax identification number only below 20% and for the country of every deductee (the file format); and the sections a
  lower-deduction certificate reaches are the ones section 197(1) names, and every deduction from tax year 2026-27 (section
  395(1) of the 2025 Act). Section 194G charges "any person" and not a resident alone; Forms 145, 146 and 41 are named
  beside 15CA, 15CB and 10F. A certificate against section 194Q is reached and not applied, in words: how its amount counts
  against a section that taxes only the excess over Rs 50 lakh is a question for a practising CA.
- **24-12-2026, the TDS sentence pass, area 2: the TDS services and routes (`sentences-tds.md`).** 58 sentences that state a
  rule, 37 right, 14 corrected, 5 that say they are unconfirmed, 2 waiting on a document. No amount of tax was wrong; the
  explanations beside it were. A purchase of goods from a payee with no PAN was deducted at 5% and described as "20%"; a
  purchase past Rs 50 lakh was described as charged on the whole; a landlord with an inoperative PAN was told there was no PAN;
  the credit for tax already withheld was cited to section 200, and "credit or payment" to section 194; a non-resident's payment
  was sent to Form 27Q in a year whose form is 144. The treaty-rates screen named the UAE and Singapore as having no article on
  fees for technical services, which no stored text supports and a search extract of Notification 185/2005 contradicts for
  Singapore; it names no country now.
- **24-12-2026, the TDS sentence pass, areas 3 and 4: the screens, and what the server says elsewhere. TDS is finished** (`sentences-tds.md`):
  450 sentences, 313 right, 110 corrected, 17 that say they are unconfirmed, 10 waiting on a document. Two rules area 1 had read from the
  2025 Act as first printed were wrong, because the Finance Act 2026 amends that Act from its first day. **From here on every reading of
  the Income-tax Act 2025 is made with `finance-act-2026-part-1.txt` beside it** (its sections 2 to 129 are in force from 1 April 2026 by its
  s.1(2)(a), except where a section says otherwise). The sections of the 2025 Act it amends: 2, 7, 21, 22, 29, 58, 66, 69, 70, 93, 99, 140, 147,
  149, 150, 162, 164, 165, 166, 169, 195, 202, 203, 204, 206, 217, 218, 227, 228, 232, 235, 262, 263, 266, 267, 270, 275, 279, 280, 283, 286, 295,
  296, 332, 349, 351, 352, 354, 363, 379, 393, 394, 395, 397 (from 1 October 2026), 399, 400, 402, 411, 413, 423, 424, 425, 427, 428, 438, 439,
  440, 446, 454, 466, 467, 470, 471 and 473 to 477; it omits 443 and 447. Of the 1961 Act it amends 92CA, 139, 140B, 144B, 144C, 147, 148, 150,
  153, 153B, 220, 222, 234H, 245, 245MA, 254, 270A, 270AA, 274 to 278A, 280, 292B and 292BB, and nothing in 192 to 206. The next areas:
  income tax, payroll, company law, and the rest.
- **25-12-2026, the income-tax sentence pass, area 1: the tax engine (`sentences-income-tax.md`).** 172 sentences that state a rule, 144
  right, 19 corrected, 9 that say they are unconfirmed. Seven figures were wrong: the surcharge just above a limit, the surcharge on other
  income beside a large gain, a higher presumptive income shown and not taxed, a loss set off against a presumptive income from tax year
  2026-27, a transporter who replaced a lorry, the insurer's refund under s.80DDB, and an uninsured parent beside an insured one under s.80D.
  Nobody live is affected.
- **25-12-2026, the income-tax sentence pass, area 2: capital gains, house property, salary and losses (`sentences-income-tax.md`).** 157
  sentences that state a rule, 141 right, 12 corrected, 3 that say they are unconfirmed, 1 waiting on a document (the index notifications
  of 2018-19 to 2021-22, which India Code does not hold either). Seven figures were wrong: an unlisted bond sold from 23-07-2024, an unlisted
  share sold before it, an improvement cost taken off a crypto sale, a second house exempted with no test, a bond indexed before that day,
  an asset from before April 2001 not indexed at all, and the gain the reinvestment sections were given. Nobody live is affected: the
  register is empty. **Where a Finance Act is not stored, India Code (`indiacode.gov.in`) answers from this container and holds 2016 to
  2026.**
- **25-12-2026, the income-tax sentence pass, area 3 (`sentences-income-tax.md`).** 307 sentences: the tax audit and its report, Form
  3CD and Form No. 26, section 80JJAA, section 43B(h) with the MSMED interest, depreciation and the books laid out as the return's
  schedules. 265 right, 27 corrected, 14 say they are unconfirmed, 1 waits on a document. For tax year 2026-27 the answer named Forms
  3CA/3CB-3CD where rule 47 gives Form No. 26, and section 271B where the Finance Act 2026 gives a fee under section 428; the Form 3CD
  register had no clause 29A or 29B and nine headings said what the form does not. The interest under MSMED s.16 leaves out the days
  after the last whole month and now says so (POST-A-865, a reading nobody here can give). Read for it and stored: the Finance Act
  2017, s.20. The ICAI Guidance Note was fetched again (same checksum) and paragraphs 72.2 and 78.9 read.
- **25-12-2026, the income-tax sentence pass, area 4 (`sentences-income-tax.md`).** 99 sentences: interest on advance tax,
  self-assessment, the kinds of return, the filing's steps, the keying sheet and the credit Form 26AS gives. 84 right, 13 corrected,
  2 say they are unconfirmed. Two computations were wrong and are corrected with tests. Interest on short advance tax was measured
  against the tax before the tax deducted at source (Explanation 1 to sections 234B and 234C), asked no Rs 10,000 (section 208) and
  did not round the sum to Rs 100 (rule 119A(c); rule 269(c) of the 2026 Rules). And the keying sheet left a house-property loss off
  ITR-1 and ITR-4, whose House Property box takes it as a minus figure (the Department's schemas; rule 12(1)(a)(ii)). The credit
  typed on the advance-tax screen is stored since 26-12-2026 (POST-A-869). Asked for: the notification that put a section 112A gain of up
  to Rs 1,25,000 within ITR-1 and ITR-4 (POST-A-743, item 55).
- **25-12-2026, the income-tax sentence pass, area 5 (`sentences-income-tax.md`).** 173 sentences of the income-tax routes and
  services. 167 right, 1 corrected (a loss carried forward is the 2025 Act's sections 110 to 113, not 110 to 112), 4 already say
  what is not settled, 1 waits on a document (Challan No. ITNS 280, for its minor heads). Read for it: the seventh proviso to
  section 139(8A) and section 263(6) of the 2025 Act, section 140B(3A) (Finance Act 2026, s.6), rule 136 of the 2026 Rules,
  AS 2 paragraph 16, and paragraphs 62.1 and 68.12 of the ICAI Guidance Note (fetched copy, not stored).
- **25-12-2026, the income-tax sentence pass, area 6 (`sentences-income-tax.md`).** The income-tax screens: 343 strings read, 214 of
  them state a rule. 202 right, 7 corrected (what "salary" is for house rent allowance; a HUF's unused exemption against a gain; the
  three deductions the new regime leaves; a company at exactly ₹400 crore; the reinvestment panel's note, which still said its
  figures had not been read; ITR-4 and s.44AE; the fourth income of the s.234C proviso), 3 already say what is not settled, 2 wait
  on a document (Challan No. ITNS 280; a downloaded Form 26AS). One route sentence of area 5 was corrected with them, so the
  income-tax pass stands at 1,122 sentences: 1,001 right, 81 corrected, 35 unconfirmed, 5 waiting. No figure changed.
- **25-12-2026 (IST), the payroll sentence pass, area 1: the payroll engine (`sentences-payroll.md`).** 319 strings of
  `apps/api/domain/payroll` read against the labour codes, schemes, notifications, the Ministry's and EPFO's answers, the two state
  Acts held and the income-tax Acts and Rules; 147 state a rule. 110 right, 6 corrected (the reason given for holding back relief on
  salary arrears, which cited a proviso to section 89 that the stored Act does not have and a consequence no text held states; the
  sub-clause of section 115BAC(2) that bars a house-property loss; where Schedule III names salaries and contributions; the Code's
  wages described as the pay recorded here; the Ministry's answer on incentives; the Rules that changed the house valuation), 17
  already say what is not settled, 14 wait on a document (POST-A-743 items (34), (53), (54) and four new, (57) to (60)). Two
  sentences were written new: a house valued for a year before 1 September 2023 says its rate was not read from a text held. The 24
  ESI sentences and the employee form were left, as the owner set them aside. No figure changed.
- **25-12-2026 (IST), the payroll sentence pass, areas 2 and 3: the payroll routes and services, and the payroll screens.** 166
  strings of the routes and services and 237 of the screens; 60 state a rule. 49 right, 5 corrected (the route's note on arrears
  relief; the twenty persons of bonus, cited to section 41(2) of the Code on Wages; two notices that said a chartered accountant
  must authorise or submit the returns, which no text held says; the leaver's hint that named the repealed Bonus Act alone), 4
  already say what is not settled, 2 wait on a document (item (61), new, and items (53) and (54)). The payroll pass stands at 207
  sentences: 159 right, 11 corrected, 21 unconfirmed, 16 waiting. ESI and the employee form were left; one ESI inconsistency seen
  on the way is written down in the record and not touched. No figure changed.
- **25-12-2026 (IST), the company-law sentence pass (`sentences-company-law.md`).** The engine, the routes and services and the
  screens of the annual MCA forms, the year end and its notes, Schedule III's statements, ageing schedules and ratios, and the
  fixed-asset register: 613 strings read, 164 state a rule. 129 right, 28 corrected, 7 already say or now say what is not
  settled, none waits on a document. The corrections are citations and statements, not figures: the ratios are item (xii) of
  the Additional Regulatory Information and not "clause (Q)"; Division I sets no form for a cash flow statement; land's rule
  is AS 10 paragraph 60 and not Schedule II; a revised life is AS 10 with AS 5 and not Note 7; the share capital note is 6.A
  and not section 64; a borrowings note no longer asserts hypothecation for every client; an LLP's prescribed statement is
  named; Form MGT-7 is not the private company's alone; a society and a trust are told what their Acts say. Texts fetched
  from India Code that day are listed in the record; two asks are new (POST-A-743 items (62) and (63)). No figure changed.
- **25-12-2026 (IST), the banking, privacy, assistant and practice sentence pass (`sentences-banking-privacy-assistant.md`).**
  Four smaller areas and a last scan of every file no area's list had held, in one record: 741 strings read, 100 state a rule
  that no earlier record counted. 81 right, 15 corrected, 2 say what is not settled, 2 wait on a document. Corrected: the stale-cheque note and the breach register each said a stored text
  "is not read here" (RBI's three other circulars on the three months; CERT-In's Directions and their six hours); the
  money-laundering identity record runs from the end of the relationship (PMLA s.12(4)), not from "the completion of the
  transaction"; the assistant's rate block is headed with a tax year for 2026-27, gives the 2025 Act's own sections (s.202(1),
  s.156, s.19(1)) and says the rebate is a resident individual's and stops at the slab tax; the seeded income-tax and tax-audit
  engagement letters name the 2025 Act's sections and Form No. 26 beside the 1961 Act's; the DIN refusal cites s.152(3), the bar
  on appointing a director without one, and not s.153. One ask is new (POST-A-743 item (64))
  and one finding (POST-A-870, the assessment-year wording from 1 April 2027). No figure changed.
- **26-12-2026 (IST), ESI and the employee form, the last of the sentence passes (`sentences-payroll.md`, areas 4 and 5).** The owner
  said on 25-12-2026 that both could be read. 45 sentences state a rule: 25 right, 14 corrected, 6 say what is not settled. Two of the
  corrections move a figure or a date: the half-yearly ESI return is due 12 May and not 11 May (regulation 26, 42 days), and an
  employee's own ESI share was deducted, for a wage month before 8 May 2026, from somebody whose full month averages Rs 176 a day or
  less (section 42(1) with rule 52). The rest name ESIC's own filing manual where only that says it, the Ministry's FAQs in place of
  a superseded rule 50, and the two texts the employee form had left out. The ESI Act 1948, the ESI (Central) Rules 1950 and the EPF
  Act 1952 were fetched from India Code; the last settles three sentences of area 1. The payroll pass ends at 252 sentences: 186
  right, 26 corrected, 27 unconfirmed, 13 waiting on a document. **With it every area has been read, and POST-A-732 is closed.** What
  still waits on a text is POST-A-743's.
- **1-1-2027, the State half of two GST rates, read for every State (POST-A-997).** The composition levy's and the e-commerce operator's State halves were taken at the
  central rate for every State but Maharashtra. Both are read now in texts that speak for all of them (`sources/gst-council/`, and GSTN's two offline tools), so no CA is
  asked for them and no figure is withheld.
