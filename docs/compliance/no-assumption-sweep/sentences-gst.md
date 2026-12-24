# GST: the rule sentences, checked one by one (POST-A-732)

Started 24-12-2026 (IST). The first pass of this sweep sampled eighteen of the sentences that state a rule to a person. This
file is the full pass for GST: every sentence a GST module can show a person, each read against a text stored under
`docs/compliance/sources/`, area by area.

## How it is made

- The candidates are every string a GST module can put on a screen, in an answer or in a refusal: the literals of
  `apps/api/domain/gst/`, the GST services and routers and the filing walk-throughs, and the GST screens of `apps/web`
  (docstrings and comments are not candidates; nobody is shown them). About 1,430 in all.
- A candidate that states no rule (a plain message such as "period month must be 01-12") is set aside and not counted.
- Each sentence that states a section, rule, notification, form or table, a figure, a rate, a date or a number of days is
  read against the stored text and put in exactly one column:
  - **right**: the stored text confirms every point in it;
  - **corrected**: the text contradicts it, or it said "not verified" of a point a stored text settles; the correction is
    listed below, with a test where a figure or a date the product works out was wrong;
  - **says it is unconfirmed**: the sentence itself tells the reader the point is not settled or is a reading, and no stored
    text settles it. The document that would is named.
  - **waiting on a document** (from area 2): the sentence states a point that no stored text reaches and does not say so.
    It is listed below with the document that would settle it, and it is left as it stands until that document is read,
    because nothing in it has been shown wrong.
- A count is of sentences as written in the code; a sentence built from parts counts once.

## The tally

| Area | Sentences that state a rule | Right | Corrected | Says it is unconfirmed | Waiting on a document |
|---|---|---|---|---|---|
| 1. Late fees, interest, due dates, the three-year bar, correction windows, composition, GSTR-4, GSTR-8, quarterly returns and the IFF | 100 | 88 | 4 | 8 | 0 |
| 2. GSTR-1 and the documents behind it: invoice particulars and series, HSN and units, advances, amendments, reverse-charge documents, registrations, inter-State supply, rule 28, cess, the bill of entry and GST on a bank line | 101 | 90 | 7 | 0 | 4 |
| 3. GSTR-3B and input tax credit: the credit ledger, the GSTR-1 tie-out, rules 36(4), 37A, 42 and 43, section 18(6) and the reversal entry | 51 | 43 | 8 | 0 | 0 |
| 4. E-invoice, e-way bill, delivery challans and FORM GST ITC-04 | 135 | 121 | 11 | 1 | 2 |
| 5. The filing walk-throughs for GSTR-1, GSTR-3B, GSTR-9 and the IRN (the e-way bill's is counted in area 4) | 122 | 107 | 13 | 0 | 2 |

The seventh correction of area 2 is the bill of entry's "blocked tax does not reach GSTR-3B Table 4(A)(1)", corrected
with the figure it described (see "Figures corrected" below).

The due dates the calendar works out were read with area 1 and are all right: GSTR-1 on the 11th and, for a quarterly
filer, the 13th (Notification 83/2020-Central Tax as amended); GSTR-3B on the 20th, and the 22nd or 24th by the State in
the Table to rule 61(1)(ii), whose two lists the engine's state codes match; PMT-06 on the 25th (rule 61(3)); the IFF by
the 13th (rule 59(2)); GSTR-9 on 31 December (rule 80(1)); CMP-08 on the 18th and GSTR-4 on 30 April, 30 June from
FY 2024-25 (rule 62(1) with Notification 12/2024-Central Tax); and the 30 November windows of sections 16(4), 34(2),
37(3) and 39(9). **One of these was not all right, and area 5 found it:** for FY 2020-21 alone, rule 80(1A) and (3A) make
the annual return and the GSTR-9C due on 28 February 2022, and the calendar gave 31 December 2021 (see "Figures
corrected").

## What was corrected

### Area 1

1. **A figure: the late fee on a GSTR-8 that was due before 1 October 2022.** The product priced a late statement of an
   e-commerce operator at Rs 200 a day (Rs 100 under each Act), capped at Rs 10,000, for every year from FY 2018-19.
   Section 47(1) named the statement under section 52 only from 1 October 2022: section 108(c) of the Finance Act 2022
   inserted "or section 52", and CBIC's consolidated Act dates it "w.e.f. 1st October, 2022 vide Notification No.
   18/2022 - CT". Before that day the sub-section charged a fee on the details under section 37 and the returns under
   sections 39 and 45 only. A statement due before that day is now refused in words and no fee is worked out; whether a
   fee runs from 1 October 2022 on a statement already late then is not settled by any stored text and is said so. Who it
   could have reached: an e-commerce operator's statement for October 2018 to August 2022 filed late. No screen asks
   this figure today (the function is reached only by its tests), so no client has been shown it.
   Test: `test_gstr8_due_before_section_47_named_section_52_is_charged_nothing`, with the Act's and the Finance Act's
   words held by `test_the_day_section_47_named_section_52_is_the_acts_own`.
2. **A date in a file: the period a quarterly GSTR-1 and GSTR-3B file carries.** A quarterly (QRMP) return's GSTN file
   carried the quarter's FIRST month in its period field, with a sentence saying this had not been checked against the
   offline tool. GSTN's Returns Offline Tool manual (stored) says: "You need to select the quarter ending month and include
   the invoices of the three months", and the portal's GSTR-3B manual: "you are required to file Form GSTR-3B for the last
   month of the quarter, example June, September". The first month is the period the Invoice Furnishing Facility for
   month 1 is filed under. The file now carries the quarter's LAST month; the return is still stored and locked under the
   first month, and the sentence says both. Who it could have reached: a quarterly filer whose CA uploaded the prepared
   file (no pilot firm uses the product yet). This settles POST-C-027.
   Tests: `test_the_gstr1_payload_covers_the_quarter_too`, `test_a_quarterly_return_carries_all_three_months`,
   `test_the_quarters_last_month_is_what_gstn_says_to_file_under`.
3. **A sentence that left a rule out: rule 59(3).** Every quarterly GSTR-1 said the Invoice Furnishing Facility is
   available, and did not say that "the details of outward supplies furnished using the IFF, for the first and second
   months of a quarter, shall not be furnished in FORM GSTR-1 for the said quarter" (rule 59(3)). The prepared quarterly
   return carries every document of the three months, because nothing records what was furnished through the facility. The
   sentence now says so and tells the CA to leave those documents out of what is uploaded. Recording what was furnished
   through the facility, so the quarterly return leaves it out by itself, is a build and is to be written into the ledger.
4. **Two sentences that named the old GSTR-8 years**: the source line under the GSTR-8 fee, and the refusal that lists
   which fees are held, now say "where it was due on or after 1 October 2022".

### Area 2

5. **Two sentences that left FORM GSTR-1A out.** The exception report and the amendment proposal said a filed GSTR-1 is
   corrected only in a later period's amendment tables. The proviso to rule 59(1) (Notification 12/2024-Central Tax, stored)
   lets it be amended in FORM GSTR-1A before the same period's GSTR-3B is filed. Both now say so, and the proposal says
   GSTR-1A is not prepared here.
6. **The amendment window sentence** said "30 November following the financial year end" and left out "or the day the
   annual return is furnished, whichever is earlier" (sections 37(3) and 39(9)). The date the product works out was already
   the earlier of the two; only the sentence was short.
7. **A reason not in any text.** A supply to an SEZ or a deemed export with no recipient GSTIN was refused "which is what
   their refund claim matches on". The portal's manual says only that these are entered among the B2B invoices with a
   checkbox; the reason is gone and the refusal stands.
8. **AS 2's paragraph.** The bill of entry cited "AS-2 paragraph 6" for a duty recoverable from nobody being cost.
   Paragraph 6 says cost includes the costs of purchase; paragraph 7 is the one that names duties and taxes "other than
   those subsequently recoverable". It now cites both.
9. **A blocked-credit clause that a later Act changes.** Clause (i) of section 17(5) was shown as the 2022 consolidation
   words it. Section 119 of the Finance (No. 2) Act 2024 (stored) narrows it to section 74 "in respect of any period up to
   Financial Year 2023-24", from a day to be notified; the label now says so and that the notification is not held.

### Area 3

10. **The GSTR-3B recompute refusal** pointed at "a later period's amendment tables (CGST §37(3), §39(9))". A GSTR-3B has no
    amendment tables; section 39(9) corrects it "in the return to be furnished for the month or quarter during which such
    omission or incorrect particulars are noticed". It now says a later period's return, section 39(9).
11. **Section 18(6)** said neither rule 40(2) nor rule 44(6) "has been read against the Rules themselves". Both are stored
    and were read: each says it is for section 18(6) and they give different figures. The sentence now says that no text
    held says which governs, which is the true state. Nothing is chosen.
12. **Rule 43, an asset that moved between uses.** The caveat described the provisos to rule 43(1)(c) and (d) as they stood
    before their substitution (both "reduce the input tax by five percentage points a quarter before it joins Tc"). As
    stored: the proviso to (c) adds the credit of the time spent under (a), at five percentage points a quarter or part,
    to output tax; the proviso to (d) adds the credit claimed under (b) to Tc. Still not modelled, and now described as
    the rule stands.
13. **Rule 43, the excluded duties.** The caveat glossed the constitutional entries as "central and state excise on
    petroleum, tobacco and alcohol", which is in no stored text. It now names the entries as the Explanation does.
14. **Why GSTR-2B marks a document's credit unavailable (two sentences).** One reason cited "CGST §16(2)(aa) with IGST
    §12", which the form does not; the other said "the supplier furnished the return after the §16(4) cut-off", a cause
    the form does not state. Both now use the words of the instructions to FORM GSTR-2B (Notification 12/2024-Central
    Tax): the supplier and the place of supply are in one State and the recipient in another; the recipient is not
    entitled to the credit under section 16(4).
15. **Reverse charge and GSTR-2B (two sentences, one on the GSTR-3B screen).** Both said of every reverse-charge supply
    that "no supplier files it, so GSTR-2B cannot carry it and Rule 36(4) does not reach it". The stored FORM GSTR-2B has
    a section for exactly these (Table 3, Part A, Section III: supplies "on which tax is to be paid on reverse charge
    basis, which have been declared and filed by your suppliers"), and says an import of services is not in the
    statement. The sentences now say the credit is not withheld because the tax is paid in cash, that GSTR-2B carries a
    reverse-charge supply only where a registered supplier declared it, and that these bills are not compared with it.
    **What the product does was not changed**, because it is a legal reading and not arithmetic: see the question for a
    practising CA below.

### Area 4

First read by a read-only helper against the stored texts, then each finding checked again here before anything was changed.

16. **The classes left out of e-invoicing** were put on "the first proviso to Rule 48(4)", on the invoice's own panel and in
    the browser's copy. Rule 48(4) has one proviso, a power for the Commissioner to exempt for a specified period. The
    classes (an SEZ unit, a government department, a local authority, and the suppliers of rule 54(2), (3), (4) and (4A))
    are left out by Notification 13/2020-Central Tax itself, as amended by 61/2020 and 23/2021. The six classes listed
    were right.
17. **Why an export, an SEZ supply or a deemed export owes an IRN.** One sentence said of all of them that "the sub-rule
    names exports ... the recipient's registration does not enter it". It is the notification that names a supply "to a
    registered person or for exports". An SEZ supply or a deemed export is in the class because its recipient is
    registered, and NIC's validations take one only with the recipient's GSTIN. Each kind now has its own sentence. The
    answer did not change: one with no GSTIN recorded is still listed as owing an IRN.
18. **The ordinary B2C sentence** said rule 48(4) reaches "a supply to a registered person, an export or a supply to an SEZ".
    It now gives the notification's two limbs.
19. **The e-invoice screen's heading** cited "CGST Act §31B". There is no section 31B; it is section 31 with rule 48(4).
20. **Goods that need no e-way bill.** The sentence said "goods exempt under Notification 2/2017-Central Tax (Rate) or
    listed in its Annexure". Rule 138(14)(a) is the Annexure to rule 138 itself; (e) is goods "other than de-oiled cake"
    specified in the Schedule to that notification.
21. **Extending an e-way bill** was said to be allowed "where a consignment is still in transit". The second and third
    provisos to rule 138(10): only "under circumstances of an exceptional nature, including trans-shipment", by the
    transporter, and "within eight hours from the time of its expiry".
22. **How long an e-way bill lasts, in the filing walk-through.** It said "midnight ending day N, counting the day it is
    generated as day 1", a day EARLIER than the date the product itself shows on the bill and on the lapsing list (the day
    of generation plus the days granted, valid through that day). It now gives the product's day in the words of
    Explanation 1 and says the portal's printed date is the one to go by. See "waiting on a document" for the point
    underneath.
23. **The job worker's challan on FORM GST ITC-04.** The gap said "the form asks for its number and date". Instruction 2 of
    the form: those two columns are mandatory "where fresh challan are required to be issued by the job worker", otherwise
    optional, and GSTN's offline tool takes either challan.
24. **The value of a deemed supply under section 143** was called "a s.15 and Rule 28 question". Rule 28 is the rule for
    distinct and related persons; the sentence now says section 15 and the valuation rules.
25. **A non-numeric HSN** was said to be refused "as error 2176". The stored list gives 2176 as the error for an HSN code
    the portal does not accept and does not say which error a code that fails the field's pattern returns; the sentence
    now says the first only.
26. **"Part A's first four fields"** of an e-way bill, in the walk-through. FORM GST EWB-01 is not stored and the four are
    NIC's mapping fields, not the form's; it now says "the first four rows".

Brought up to date, not counted as a correction: how far a later change to the e-invoice turnover limit was looked for.
It named the Council's list as read on 5 December 2026 (ending at 11/2025). Notification 04/2026-Central Tax of 26 October
2026 (stored) amends 13/2020 and recites 10/2023 as the last amendment before it, so the sentence now rests on that.

### Area 5

First read by a read-only helper against the stored texts, then each finding checked again here before anything was changed.
The e-way bill's walk-through was read with area 4 and is counted there.

27. **The three-year bar, on every walk-through and on the list of returns nearing it.** Two sentences in the product
    disagreed: the walk-throughs said the portal enforces the bar "from the November 2025 tax period" and the list said
    "from the July 2025 tax period". Both are GSTN's words: advisory 607 of 7 June 2025 says "will be implemented on the
    GST portal from July 2025 Tax period" and advisory 633 of 29 October 2025 (fetched from the portal's own feed and
    stored on 24-12-2026) says the same "from November 2025 Tax period". Neither says the other was put off. The
    walk-throughs now say "enforced on the portal since 2025" and the list gives both advisories with their dates. The
    walk-throughs also said such a return "can no longer be furnished on the portal at all" and "cannot be made". GSTN's
    FAQs on barring and unbarring of returns (stored): the "taxpayer can raise an application for unbarring such
    returns", and on approval "a time period of 30 days will be given to the taxpayer to file the barred returns". Both
    sentences now say so.
28. **GSTR-3B, the Invoice Management System and imports.** "Reverse-charge documents and import records from ICEGATE
    do not pass through IMS and go straight to GSTR-2B (Q8)". Q8 of GSTN's IMS FAQs does list "ICEGATE documents" among
    the records that are not part of IMS. The same page's Import of Goods part says "Bill of Entry data are updated in
    the IMS on near real-time basis from ICEGATE system" and that a bill of entry accepted or left with no action reaches
    GSTR-2B. The sentence now gives both answers and does not choose.
29. **GSTR-3B Table 4, the day the new layout reached the portal.** "live on the portal from 01-09-2022". That day is in
    no stored text. GSTN's GSTR-3B manual shows the old Table 4 "(up to 07 2022)" and the new "(from 08 2022)", so the
    sentence now says "on the portal from the August 2022 tax period".
30. **GSTR-3B Table 6, rule 88A.** "Rule 88A (inserted by Notification 16/2019-Central Tax under §49B, w.e.f.
    29-03-2019)". The stored Rules' footnote: "Inserted vide Notification No. 16/2019-CT dated 29.03.2019". That is the
    notification's date; the day it took effect and the words "under section 49B" are not in the stored text. Now
    "Notification 16/2019-Central Tax of 29-03-2019".
31. **Signing with a code, GSTR-1 and GSTR-3B (two sentences).** "The portal also takes a code from Aadhaar or from a
    net-banking login". The stored manuals show one code on the filing screen, sent to the signatory's mobile and e-mail.
    Notification 6/2017-Central Tax as amended by 11/2017 NOTIFIES the other modes ("Aadhaar based Electronic
    Verification Code (EVC)", "Electronic verification code generated through net banking login on the common portal").
    Now "The notified modes also include...".
32. **A nil GSTR-1 by SMS.** "(CGST Rule 67A); the portal's Returns Dashboard says so too." No stored text shows the
    Returns Dashboard saying it. The clause is gone and rule 67A stands alone.
33. **The e-invoice schema (two sentences).** "the notified JSON schema, version 1.1". Right today (NIC: "Presently it
    should be passed as '1.1'"), and Notification 05/2026-Central Tax, item 67, substitutes "Schema (Version 1.2)" in
    FORM GST INV-01 "with effect from 1st day of January, 2027". Both sentences now give both versions and the day.
34. **The number a filed return is given (three walk-throughs).** "Acknowledgement Reference Number (ARN)". GSTN's
    GSTR-1 FAQ, question 35: "Application Reference Number (ARN) gets generated on successful filing of Form GSTR-1";
    Notifications 26/2022 and 05/2026-Central Tax print the same expansion on their forms. The label now says
    "Application Reference Number (ARN)". The two boxes where a CA types the number on the GSTR-1 and GSTR-3B screens
    carry the old expansion too and are to be corrected with the web screens (the nightly browser drive finds them by
    that label, so the label and the drive change together).
35. **The annual return's due date for FY 2020-21**, which the GSTR-9 walk-through prints. See "Figures corrected".

## Figures corrected

- **The due date of the annual return (GSTR-9) and the reconciliation statement (GSTR-9C) for FY 2020-21.** Rule
  80(1A), in the rule itself: "Notwithstanding anything contained in sub-rule (1), for the financial year 2020-2021 the
  said annual return shall be furnished on or before the twenty-eighth day of February, 2022"; rule 80(3A) says the same
  of the GSTR-9C. The product gave 31 December 2021 for that year, two months early. What it reached: the late fee
  worked out for a FY 2020-21 annual return furnished late (it counted up to 59 days too many, at up to Rs 200 a day
  until the cap); the GSTR-9 walk-through's "due" date and the calendar's obligation for that year; and the day the
  product says GST records of FY 2020-21 may be released (72 months from the annual return's due date, CGST Act s.36),
  which read 31 December 2027 where the rule gives 28 February 2028, so it would have allowed those records to be
  released two months early. Who it could have reached: a client whose FY 2020-21 annual return is being priced or
  whose FY 2020-21 GST records are being considered for erasure; nobody else, and no other year. An obligation row
  already stored for that year keeps the date it was stored with until the calendar is generated again. Other years'
  dates moved by a notification outside the Rules (FY 2017-18 to 2019-20 are reported to have been) are not held: their
  notifications are not stored, and the product still gives 31 December for them.
  Test: `test_fy_2020_21_runs_from_the_date_rule_80_1a_gives_its_annual_return`, which also holds the rule's words.

- **GSTR-3B Table 4(A): the row that shows blocked tax on an import of goods.** Circular 170/02/2022-GST, paragraph
  4.3(A): "Total ITC (eligible as well as ineligible) is being auto-populated from statement in FORM GSTR-2B in different
  fields of Table 4A", and (B): the section 17(5) part is reported in Table 4(B)(1). The product's totals of Table 4(A),
  4(B)(1) and 4(C) followed the circular, and so did its two reverse-charge rows. The import row did not: the part of a
  bill of entry's IGST or cess that the CA marked blocked was shown in row 4(A)(5) "All other ITC", so row 4(A)(1) was
  lower than the portal's own figure (which comes from GSTR-2B's bill-of-entry section) by exactly the blocked tax, and
  row 4(A)(5) higher by the same. The tax payable and the credit were never wrong. Who it could have reached: a client
  that imports goods on which part of the tax is blocked (a car, say), whose CA compares the prepared GSTR-3B row by row
  with the portal; the annual return's row 6E, which adds up the year's 4(A)(1), moved with it. The row is now gross,
  like the others, and the bill of entry says where the return shows the blocked part.
  Tests: `test_blocked_import_tax_is_shown_in_the_import_row_and_taken_out_in_4b1`, with the circular's words held by
  `test_the_circular_says_each_field_of_4a_carries_the_ineligible_credit_too`.

## A question for a practising CA (to go on the owner's list)

- **Is the credit on a reverse-charge invoice from a REGISTERED supplier held to GSTR-2B like any other bill?** Section
  16(2)(aa) conditions credit on the supplier having furnished the invoice, rule 36(4) reaches "invoices or debit notes the
  details of which are required to be furnished under sub-section (1) of section 37", and a registered supplier declares a
  reverse-charge supply in GSTR-1. The product allows the credit on every reverse-charge bill without asking GSTR-2B,
  which is right for an unregistered supplier and an import of services and is a reading for a registered one. Needed: a
  CBIC circular on the point, or a practising CA's reading. Meanwhile nothing is withheld and the sentence says the bills
  are not compared.

## What is waiting on a document

### Area 2

| Sentence | What it states | The document that would settle it |
|---|---|---|
| Bill of entry: the whole assessment is paid before the goods are cleared | Customs Act s.47 | The Customs Act 1962, section 47 |
| Bill of entry: deferred payment of duty is not modelled | Customs Act s.47(2) proviso with Notification 134/2016-Customs | The same, and Notification 134/2016-Customs (N.T.) |
| Bill of entry: a refund of duty is its own event | Customs Act s.27 | The Customs Act 1962, section 27 |
| Compensation cess: credit of cess is used only against cess | GST (Compensation to States) Act 2017 s.11(2), proviso | The GST (Compensation to States) Act 2017 |

### Area 4

| Sentence | What it states | The document that would settle it |
|---|---|---|
| An invoice dated before 1 October 2020 owes no IRN whatever the turnover (two sentences) | Notification 13/2020-Central Tax came into force on 1 October 2020 (read) and superseded 70/2019-Central Tax "except as respects things done or omitted to be done before such supersession" | Notification 70/2019-Central Tax, for the day it was to come into force |

**The e-way bill's day, which no stored text settles.** Explanation 1 to rule 138(10): "each day shall be counted as the
period expiring at midnight of the day immediately following the date of generation". Those words can mean the midnight
at which the day of generation ends, or the one at which the following day ends, a day apart. The product SERVES the
second (the day of generation plus the days granted, valid through that day), and NIC's own sample response reads that
way if it was a one-day bill (generated 5 August 2020 at 15:18, valid till 6 August 2020 at 23:59; the sample does not
show its distance). The product's own notes and its walk-through described the first. The walk-through now matches what
is served and defers to the portal's date, the notes say the point is open, and no arithmetic was changed. If the first
reading were right, the lapsing list would show a bill as live for a day after it lapsed, so this is worth settling:
the e-way bill portal's FAQ on how a day of validity is counted (the site refuses this container; the owner can save
the page from a browser).

Says it is unconfirmed (1): the IRN panel's sentence that the 30-day reporting clock is assumed where the turnover is not
recorded.

Also noted in area 4: the product builds no IRN payload (prepare-only), so it sends no schema version. The IRN
walk-through's two sentences did name "version 1.1", right today (NIC: "Presently it should be passed as '1.1'");
Notification 05/2026-Central Tax, item 67, substitutes version 1.2 in FORM GST INV-01 from 1 January 2027, and area 5
made both sentences say so. NIC's updated API specification for version 1.2 is not stored; it goes on the list of new
items for the day real IRN generation is built.

Also found in area 2 and not a sentence: the list of blocked-credit clauses a CA can choose on a bank line is the 2022
consolidation's, and section 139 of the Finance Act 2023 (stored) inserts clause (fa), corporate social responsibility
spending, from a day to be notified. The notification bringing it into force (28/2023-Central Tax is the one GSTN's
advisories cite for that Act's GST sections) is not stored, so the clause is not offered yet. Adding it is a database
change and is to be written into the ledger with the notification as what it waits for.

### Area 5

| Sentence | What it states | The document that would settle it |
|---|---|---|
| GSTR-3B walk-through, two sentences: once filing is real the product "records the real ARN" for a GSTR-3B, and the CA is told to "record the real ARN against this return" | That a filed GSTR-3B is given an ARN. The stored GSTR-3B manual says only that "the success message is displayed" and the status changes to Filed; the ARN is stated for GSTR-1 (FAQ 35) and GSTR-9 (manual, step 29) | GSTN's GSTR-3B FAQs (the question on what is received after filing), or a filed GSTR-3B's own PDF |

Not re-read in this pass, and said so: the GSTR-3B walk-through's sentence that none of GSTN's advisories 536 to 694 (to
1 December 2026) locks the auto-populated credit of Table 4 rests on the reading of 19 December 2026 (POST-A-729). Advisory
694 was fetched again on 24-12-2026 and is about amending a principal place of business; the range between was not read
again.

## What says it is unconfirmed, and the document that would settle it

### Area 1

| Sentence | What is not settled | What would settle it |
|---|---|---|
| The day interest starts on a rule 37 reversal made from 1 October 2022 (two figures are shown, neither is chosen) | Rule 37 as substituted states no day; the sentence quotes the old sub-rule (3) and cites a Delhi High Court judgment and a GST Council agenda that were read on 15-12-2026 and are not stored | Notification 19/2022-Central Tax (or rule 37 as it stood before), *Om Shankar Metal* (Delhi HC, 09-10-2026), the 47th meeting's agenda |
| Interest on a rule 37A credit not reversed, counted from 1 December | The proviso to rule 37A states no day; the sentence says so and calls the Council's record persuasive | The 48th GST Council meeting's agenda and minutes |
| The State half of the composition rate | Taken at the central rate of rule 7 | Each State's GST Rules |
| The State half of the tax an e-commerce operator collects (two sentences) | Taken at the central rate | Each State's notification under section 52(1) |
| Tax collected between two Union Territories without a legislature | Notification 13/2018-Union Territory Tax says one per cent and no 2024 change to it was found | CBIC's amendment history of 13/2018-Union Territory Tax |
| GSTR-4, the summary of outward supplies by rate (rows 7 to 12) | The offline tool's macros do not say what the rows mean | FORM GSTR-4 as notified |
| The IFF's "cumulative value" of fifty lakh rupees a month | Rule 59(2) does not define it; the invoice value is used and said to be a reading | No document found; a circular would |

Also noted and not a sentence on a screen: Notifications 15/2024-Central Tax, 01/2024-Integrated Tax and 01/2024-Union
Territory Tax are dated 10 July 2024 and come into force "from the date of its publication in official gazette"; the stored
copies do not print the Gazette date, and the product says "from 10 July 2024".
