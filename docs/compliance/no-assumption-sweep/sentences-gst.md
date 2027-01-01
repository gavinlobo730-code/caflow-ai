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
| 6. The annual return (GSTR-9) and the reconciliation statement (GSTR-9C) | 117 | 85 | 23 | 1 | 8 |
| 7. The GSTR-2B reconciliation and the IMS worksheet, and the server's other GST sentences: advances, amendments, the filing record, rule 43, the GSTR-1 tie-out, the reversal register, registrations, CMP-08, GSTR-8 and the GSTR-3B's notes | 55 | 47 | 5 | 3 | 0 |
| 8. The GST screens' own sentences: the GSTR-1 and GSTR-3B review screens, the client's GST workspace, the reversal register, rules 37 to 43, the IFF, CMP-08, GSTR-4, GSTR-8, registrations, amendments and the GST choices on a bank line | 78 | 66 | 6 | 6 | 0 |
| 9. The GST sentences on the document screens: the invoice, bill, credit and debit note editors and their lists, the supply classification, the blocked-credit clauses and hints, delivery challans, receipts of advances, fixed assets, stock transfers and the bank rules | 106 | 89 | 15 | 0 | 2 |
| 10. The GST sentences the server says outside its GST modules: the invoice PDF, the refusals on documents and their models, the three-way match, stock and fixed assets, the ledger's narrations, the exchange-rate types, the practice digest and risk register, the assistants' briefs and built-in answers, and the GST engagement letter | 102 | 72 | 21 | 1 | 8 |
| **All ten areas** | **967** | **808** | **113** | **20** | **26** |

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
    carried the old expansion too; they were corrected the same day, with the nightly browser drive that finds them by
    that label.
35. **The annual return's due date for FY 2020-21**, which the GSTR-9 walk-through prints. See "Figures corrected".

### Area 6

First read by a read-only helper against the stored texts, then each finding checked again here before anything was changed.
The texts: Notifications 14/2022, 7/2023, 12/2024, 13/2025 and 05/2026-Central Tax, FORM GSTR-9C as CBIC serves it, GSTN's
GSTR-9 manual and FAQs, its advisory of 9 December 2024, the macros of its GSTR-9 and GSTR-9C offline utilities, and
section 20 of the IGST Act. Six figures were wrong in this area; they are under "Figures corrected" and are numbered here
only where a sentence changed with them.

36. **GSTR-9 row 5N.** "Total turnover (including advances)". The form's label carries the arithmetic: "Total Turnover
    (including advances) (4N + 5M - 4G above)" (Notification 12/2024-Central Tax, quoting the label it amends; the
    offline utility prints the same). The label now carries it, the figure follows it, and the row says that from
    FY 2023-24 the form also takes off 4G1, which is not modelled.
37. **GSTR-9 row 6H before FY 2024-25.** "Already inside 6A: ... the credit itself comes back through 4(A)(5)." True, and
    it left out what the form says next: 6H is "Amount of ITC reclaimed (other than B above)". The row now adds "It is
    left out of 6B above", and 6B says where the reclaim went.
38. **GSTR-9 row 6H from FY 2024-25.** "Amount of ITC reclaimed (other than B above)". Notification 13/2025-Central Tax:
    "the words, brackets and letter "(other than B above)" shall be omitted". Now "Amount of ITC reclaimed under the
    provisions of the Act", as the utility prints it.
39. **GSTR-9 row 6J.** "Difference (6A2 less I above)". The notified row: "J Difference (I-A2 above)". Label and figure
    are now I less 6A2.
40. **GSTR-9 row 6A1.** The label left out the form's last words: "other than ITC reclaimed under rule 37 and rule 37A".
    Added.
41. **GSTR-9 row 8A.** 'The form names "table 3(I)", which holds invoices and debit notes only'. GSTR-2B's Table 3,
    Part A, row I also holds e-commerce operator documents and the amendments of all three (the form in Notification
    12/2024-Central Tax). The sentence now lists them. What the row does with credit notes is unchanged and still said.
42. **GSTR-9 rows 8G and 8I (two sentences).** "Auto-populated by the portal from the customs (ICEGATE) data" and
    "Follows 8G, which the portal fills from customs data". GSTN's GSTR-9 manual, on Table 8: "Enter the Integrated Tax,
    Central Tax, State/UT Tax and Cess details in row C, E, F & G of the table"; only 8A is filled for the taxpayer. Both
    sentences now say the row is entered.
43. **A month not yet filed.** "The portal opens FORM GSTR-9 once every one of them is furnished (CGST Act s.44 with Rule
    80(1))". Neither the section nor the rule says it. GSTN's GSTR-9 FAQs do: "You cannot file return in Form GSTR-9
    without filing Form GSTR-1 and Form GSTR-3B for all applicable periods". The sentence now cites the FAQs.
44. **The annual return's due date, on the GSTR-9 screen.** "CGST Act §44 — the annual return is due 31 December". The
    date is rule 80(1)'s; section 44 leaves the time to be prescribed. Now "CGST Act §44 with rule 80(1)".
45. **GSTR-9 Table 18.** "its own requirement has moved by notification more than once and has not been read against the
    notifications". They are stored and read: Notification 14/2022-Central Tax ("For FY 2021-22, the registered person
    shall have an option to not fill Table 18") and 12/2024, 13/2025 and 05/2026-Central Tax, the last carrying the
    years named against Tables 17 and 18 to "2025-26 onwards". The sentence says so. The table is still not filled.
46. **GSTR-9C rows 5P and 7E (two sentences).** "5P is CA-entered because the addition/subtraction sign of each of 5B-5O
    is not confirmed from any primary source available here — see domain/gst/gstr9c.py" (a file name, shown to a
    person). The stored FORM GSTR-9C prints a sign against every row: B, C, D, F and J "(+)", E, G, H, I, K and L
    "(-)", M, N and O "(+/-)", and 7E as "(A-B-C-D)", "(A-B-C-D-D1)" from Notification 13/2025-Central Tax. Both
    sentences now give the form's arithmetic and say the figure is entered here and not worked out. Working the two out
    by those signs is a build of its own and goes to the ledger at the end (built 26-12-2026, POST-A-853).
47. **GSTR-9C rows 5R and 7G (two labels).** "(5P − 5Q)" and "(7E − 7F)". The form: "Un-Reconciled turnover (Q - P)" and
    "Unreconciled taxable turnover (F-E)". Labels and figures now run the form's way.
48. **GSTR-9C row 7F.** "from GSTR-9". The row read Table 4N alone; the form's instruction is "(4N – 4G) + (10-11)". The
    label now names 4N less 4G, and a new sentence says Tables 10 and 11 are not built (it covers 5Q too, whose
    instruction names 5N, 10 and 11). Built 26-12-2026 (POST-A-853): both rows carry them now.
49. **GSTR-9C Table 14.** "GSTR-9C's 26 expense-head categories". The stored form prints rows 14A to 14Q: fifteen named
    heads and "any other expense", called "only an indicative list". The number is gone.
50. **The annual return's late fee, which year sets the band.** "Which year's aggregate turnover sets the fee band
    (Notification 7/2023) is not read here ... so the lowest band was assumed". It is read: see "Figures corrected".
    The sentence is gone.
51. **GSTR-9C row 7D1.** The screen called it "7D(ecom)". Notification 13/2025-Central Tax inserts it as "D1". Now "7D1".
52. **GSTR-9C Table 15.** "reasons for the un-reconciled ITC (Table 16)". The form: Table 15 gives the reasons for the
    difference between 14R and 14S; Table 16 is the tax payable on it. Now "(Table 14)".
53. **Under the GSTR-9C thresholds.** "These figures have not been checked against a primary source." They were, on
    18 December 2026 (rule 80(3) and (3A), Notification 15/2025-Central Tax); the sentence stayed because the module
    was held unverified for the Table 5 signs, which are now read. It is no longer shown.
54. **GSTR-9C row 12E.** "The instruction was read in the consolidation of the forms to 18-05-2021 and GSTN's FAQ for
    FY 2024-25; check your copy of the form if it differs." Neither is a stored text. The stored form says it: "Net ITC
    available for utilization as declared in Table 7J of Annual Return (GSTR9) shall be declared here." The sentence now
    quotes that.
55. **GSTR-9C Table 17, integrated tax.** "whether a fee is charged for integrated tax is a reading this product does
    not hold". Section 20 of the IGST Act applies the CGST Act's provisions on "(viii) returns, other than late fee".
    The sentence now says so; the row is still not worked out and the CA records what the portal shows.

### Area 7

Read here, sentence by sentence, against the CGST Act (sections 12, 13, 16, 25, 29, 31, 37, 39, 44), the CGST Rules (37,
42, 43, 61, 63, 80, 88B), Notifications 66/2017, 78/2020, 14/2022 and 05/2026-Central Tax, Circular 170/02/2022-GST, FORM
GSTR-3B as CBIC serves it, GSTN's FAQs on GSTR-1, GSTR-3B, GSTR-9 and the Invoice Management System, and its advisory of
23 September 2025. Three readings the product acted on were wrong in this area; they are under "Figures corrected" and
are numbered here only where a sentence changed with them.

56. **The comparison of the GSTR-3B with the filed GSTR-1, on a client's own reverse-charge sales.** "this product's 3B
    does not declare them in 3.1(a) and whether the portal does could not be confirmed". GSTN's GSTR-3B FAQs list GSTR-1
    Table 4B among the tables the portal fills 3.1(a) from. The sentence now says so, and the figure moved with it.
57. **The IMS worksheet, a supplier's credit note.** It suggested "pending" and did not say for how long. GSTN's advisory
    of 23 September 2025: specified records, credit notes first among them, can be kept pending "for a limited time
    period", "one tax period" for a monthly and for a quarterly filer, from the October 2025 tax period. The reason now
    says a credit note can be kept pending for one tax period only. A debit note is not told this: the advisory names no
    such limit for it.
58. **The refusal of GSTR-4 for a registration that is not under composition.** "this one files GSTR-1 and GSTR-3B
    instead" was said to every other type, and is false of an Input Service Distributor, a section 51 deductor, a
    section 52 operator and a non-resident taxable person (sections 37(1) and 39(1) leave all four out). It now says
    that only of a registration that does file the pair, and "a different return" of the others.
59. **The refusal of CMP-08**, the same sentence and the same correction.
60. **"A return cannot have been filed on [a day], before the period it declares ended."** The words are unchanged (the
    nightly browser check speaks them); the rule behind them was applied without GSTN's exceptions and is corrected. See
    "Figures corrected".

### Area 8

The screens under GST that areas 4 and 6 did not read: the GSTR-1 and GSTR-3B review screens, the client's GST workspace,
the credit-reversal register, rules 37, 37A, 42 and 43, the IFF, CMP-08, GSTR-4, GSTR-8, registrations, amendments, the
GSTR-2B and IMS panels, the three-year limit, and the GST choices on a bank line. Most of what these screens say about
the law is the server's sentence, read in areas 1 to 7; counted here are the sentences the screens word themselves.

61. **GSTR-3B Table 3.1(b), a zero-rated supply on payment of tax.** "On payment of tax — CGST s.16(3)(b). Refundable
    under s.54." The provision is the IGST Act's section 16, and since 1 October 2023 its sub-section (3) is the supply
    WITHOUT payment under bond or LUT; the supply "on payment of integrated tax" with "refund of the tax so paid" is
    sub-section (4). Now "IGST Act s.16(4). Refundable under CGST s.54."
62. **GSTR-3B Table 3.1, its caption.** "Net of credit notes. CGST Act Section 37." Section 37 is GSTR-1's. The netting
    is the form's own first instruction ("Value of Taxable Supplies = Value of invoices + value of Debit Notes – value of
    credit notes ..."), and the caption now says so.
63. **GSTR-3B Table 3.2.** "The portal checks it against 3.1(a) and against GSTR-1." No stored text says the portal
    checks it. GSTN's advisory of 5 December 2025 says the portal fills it from GSTR-1, GSTR-1A and the IFF and that from
    the November 2025 period it cannot be edited. The sentence now says that.
64. **The GSTR-4 panel.** "CGST Act s.44, Rule 80(3)". Rule 80(3) is the reconciliation statement GSTR-9C, and rule
    80(1) gives a composition dealer GSTR-9A under section 44. FORM GSTR-4 is the return of section 39(2), by rule
    62(1)(ii). Now cited so, on the screen and in the comments that repeated it.
65. **The GSTR-8 panel.** "Unregistered sellers, Rule 12(1A) Enrolment ID (Table 3.1)". Rule 12(1A) is about a
    deductor's or a collector's own registration in a State where it has no place of business. The form's Table 3.1
    (Notification 38/2023-Central Tax) says "Enrolment no. of the supplier". Now "by Enrolment number". The migration
    that created the table carries the same citation in a comment and is not edited (an applied migration never is).
66. **The Amendments tab.** "A correction is declared in a later return's amendment tables". It left out FORM GSTR-1A,
    which the proviso to rule 59(1) opens until the same period's GSTR-3B is filed (the server's two sentences were
    corrected in area 2; the screen's own was not). It now says so, and that GSTR-1A is not prepared here.

Noted and not changed: comments in the code still call the zero-rated routes "s.16(3)(a)" and "s.16(3)(b)", the
sub-section as it stood before 1 October 2023; no sentence a person reads does. The two "ARN (Acknowledgment Reference
Number)" labels on the firm's GSTR-1 and GSTR-3B screens now read "ARN (Application Reference Number)", GSTN's own name;
the nightly browser check finds those boxes by that label and was changed with them.

### Area 9

The GST sentences on the screens where documents are made: the invoice, bill and note editors and their lists, the
choice of supply type and invoice type, the clauses of section 17(5) a CA picks from and the hints that suggest one,
delivery challans, a receipt of an advance, fixed assets, stock transfers and the bank's rules. The e-invoice and e-way
panels of these screens were read in area 4.

67. **The blocked-credit hint for a motor vehicle.** "ITC on motor vehicles for transporting persons is blocked under
    §17(5)(a) unless ..." left out the limit that makes the clause apply: "approved seating capacity of not more than
    thirteen persons (including the driver)". Added.
68. **The blocked-credit hint and the picker's entry for life and health insurance.** Both cited "§17(5)(b)(iii)", the
    clause as it stood before 1 February 2019. As substituted, life and health insurance are in sub-clause (i), whose own
    proviso allows the credit where the inward supply is used for "an outward taxable supply of the same category". The
    hint also said "unless notified as obligatory for employees"; the proviso's words are "obligatory for an employer to
    provide the same to its employees under any law for the time being in force", and it stands after sub-clause (iii),
    at the end of clause (b). Both sentences now cite (b)(i), give its own exception, and say where that proviso stands
    without saying how far it reaches (see "What is waiting on a document").
69. **The blocked-credit hint and the picker's entry for travel benefits.** Both cited "§17(5)(b)(iv)". It is
    sub-clause (iii), and the proviso about what a law obliges an employer to provide follows it directly. Corrected,
    and the hint now names that exception.
70. **"(CGST Act §8)" beside the choice between CGST with SGST and IGST, on five screens** (the bill editor and the four
    note editors). Section 8 of the CGST Act is the tax on composite and mixed supplies. Whether a supply is inter-State
    or intra-State is sections 7 and 8 of the IGST Act (the server's sentence was corrected on 18-12-2026). Now
    "(IGST Act §7 and §8)".
71. **The bill editor's reverse-charge hint.** "CGST Act §9(3)/(4) — GTA, import of services, ...". An import of
    services is taxed in the recipient's hands by section 5(3) of the IGST Act. The hint now names it.
72. **The invoice editor's note for a zero-rated supply.** "Export or SEZ supply — CGST §16(1)(a)." Zero rating is
    section 16 of the IGST Act, and sub-section (1) names both. Now "IGST §16(1)".
73. **Its note for an SEZ supply on payment of tax.** "CGST §16(3)". It is IGST section 16(4). Corrected.
74. **Its note for an SEZ supply without payment of tax.** "CGST §16(3)". It is IGST section 16(3). Corrected.
75. **Its note for a deemed export.** "Notified deemed export. Declared zero-rated." A deemed export is not a zero-rated
    supply: IGST section 16(1) names an export and an SEZ supply only, CGST section 147 says of a deemed export that the
    goods "do not leave India", and GSTN's GSTR-3B FAQs carry GSTR-1 Table 6C to Table 3.1(a). The note now says so. A
    figure followed from the old reading (see "Figures corrected").

Noted and not changed: comments in the code still say "(CGST Act §8)" in four places and one test's title does; no
sentence a person reads does.

### Area 10

The GST sentences the server says outside its GST modules and GST routes: what the invoice PDF says it does not hold,
the refusals a document's route or model gives, the three-way match, stock and fixed assets, the narrations the ledger
is posted with, the meanings served for the four exchange-rate types, the practice digest and risk register, the two
assistants' briefs and the answer given when no model is configured, and the GST engagement letter the product seeds.
Income-tax and TDS sentences in the same files are left for the TDS pass.

76. **The invoice PDF, a supplier with no GSTIN.** "Supplier GSTIN — Rule 46(b). An unregistered supplier may not issue
    a tax invoice at all (CGST §31(3)(c) read with Rule 49: a bill of supply)." Clause (b) of rule 46 is the serial
    number; the supplier's name, address and GSTIN are clause (a). And section 31(3)(c) is the bill of supply of a
    REGISTERED person who supplies exempt goods or pays under section 10; what keeps a person with no registration from
    a tax invoice is section 31(1) and (2), which give one to "a registered person". Now "Rule 46(a). A tax invoice is
    issued by a registered person (CGST §31(1) and (2))."
77. **The invoice PDF, a supplier with no address.** "Rule 46(b)". Now rule 46(a).
78. **The invoice PDF's refusal when the supplier's record is missing.** "(Rule 46(b))". Now rule 46(a).
79. **The three-way match, "bill to ship to".** "The first proviso to CGST s.16(2) deems the recipient to have
    received goods delivered to a third party on their direction". The first proviso is goods received in lots. The
    deeming is the Explanation to clause (b). Corrected.
80. **The note on an invoice template that prints no signature.** "the FIRST PROVISO to Rule 46 dispenses with it only
    where the invoice is issued in accordance with the Information Technology Act 2000 with a digital signature. Choose
    this only if your invoices are digitally signed." The first proviso is the HSN digits. The one meant says the
    signature or digital signature "shall not be required in the case of issuance of an electronic invoice in
    accordance with the provisions of the Information Technology Act, 2000"; it does not ask for a digital signature.
    Now "a proviso to Rule 46 dispenses with it only in the case of an electronic invoice issued in accordance with the
    Information Technology Act 2000. Choose this only if your invoices are issued that way."
81. **The meaning served for the "GST notified" exchange rate.** "CGST Rule 34: the rate of exchange for GST is the one
    notified under s.14 of the Customs Act, not the day's market rate." That is sub-rule (1), for goods. Sub-rule (2)
    gives services the rate "determined as per the generally accepted accounting principles for the date of time of
    supply". The sentence now says both. Nothing the product computes changed: no figure reads this rate type.
82. **The assistant's brief, GSTR-3B.** "20th of the following month (Section 39); 22nd/24th for small taxpayers". The
    22nd and 24th are a QUARTERLY filer's dates, of the month after the quarter, by State (the Table to rule
    61(1)(ii)); a small taxpayer who files monthly owes it on the 20th. The words came from the old rule 61(6), which
    gave those dates to taxpayers up to Rs 5 crore for October 2020 to March 2021 only. And section 39(1) leaves the
    time to be prescribed; rule 61 prescribes it. Now "(Section 39 with Rule 61); QRMP filers 22nd/24th of the month
    after the quarter, by State".
83. **The assistant's brief, GSTR-1.** "11th of the following month (Section 37)". Section 37(1) says the tenth day;
    the eleventh is Notification 83/2020-Central Tax. Now "(Section 37 with Notification 83/2020-Central Tax)".
84. **The assistant's brief, GSTR-9.** "31st December (Section 44)". Section 44 leaves the time to be prescribed and
    rule 80(1) prescribes it (the reading of area 6). Now "(Section 44 with Rule 80)".
85. **The practice copilot's brief, GSTR-1 and GSTR-9.** The same two citations, corrected the same way (two lines).
    Its GSTR-3B line, "(Rule 61 CGST Rules)", was right.
86. **The answer given to a GST question when no model is configured.** The same two citations (two sentences).
87. **The GST engagement letter the product seeds for a practice.** "by the 11th of each month — CGST Act Section 37",
    "by the 20th of each month — CGST Act Section 39", "by 31st December — CGST Act Section 44" (three lines). Each
    now names what fixes the date. A practice that already has its letters keeps the wording it has; the correction
    reaches a practice whose letters are seeded from now on.
88. **The refusal of a place of supply that is not a State code, on an order, a quotation, a challan and a goods
    receipt (two models).** "(CGST s.25 and the IGST Act's own list)". Section 25 is the procedure for registration and
    the IGST Act lists no codes. The State code is the two characters rule 10(1) puts first in a GSTIN, and the IRP's
    validations give 96 to a direct export. Now "(the State's code that begins a GSTIN, CGST Rule 10(1); 96 is a place
    outside India)". The nightly drive's copy of the sentence is changed with it.
89. **The refusal to issue an invoice with no place of supply.** "CGST Rule 46(n) requires it on a tax invoice, and
    GSTR-1 is rejected without a valid 2-digit state code." Clause (n) asks for it "in the case of a supply in the
    course of inter-State trade or commerce", and no stored text says GSTR-1 is rejected; GSTN's manual says each
    invoice is entered with a POS, a State code. Now "requires it on an inter-State tax invoice, and GSTR-1 enters
    each invoice under a place of supply, a 2-digit state code". The refusal itself is unchanged.
90. **Two ledger narrations for integrated tax.** "IGST payable under reverse charge — CGST Act §9(3)/(4)" and "Output
    IGST on asset disposal (CGST Act s.9)". Integrated tax is levied by section 5 of the IGST Act and its reverse charge
    is section 5(3) and (4). The integrated-tax line now cites them. Entries already posted keep the narration they
    were posted with.

Noted and not changed: the same two narrations on a State tax line still cite the CGST Act; State tax is each State's
own Act, none of which is stored (see "What is waiting on a document"). And a sentence in a TDS module that calls the
supplier's section 34(3) document "a supplier credit note" is left for the TDS pass.

## Figures corrected

- **The due date of the annual return (GSTR-9) and the reconciliation statement (GSTR-9C) for FY 2020-21.** Rule
  80(1A), in the rule itself: "Notwithstanding anything contained in sub-rule (1), for the financial year 2020-2021 the
  said annual return shall be furnished on or before the twenty-eighth day of February, 2022"; rule 80(3A) says the same
  of the GSTR-9C. The product gave 31 December 2021 for that year, two months early. What it reached: the number of
  days a FY 2020-21 annual return is shown as late (59 too many; no rupee figure moved, because the product works out no
  annual-return fee for a year before FY 2022-23 except the Rs 10,000-an-Act ceiling of the 2023 amnesty, which is
  reached under either date; this line said "up to Rs 200 a day" until it was checked against the fee's own code on
  24-12-2026); the GSTR-9 walk-through's "due" date and the calendar's obligation for that year; and the day the
  product says GST records of FY 2020-21 may be released (72 months from the annual return's due date, CGST Act s.36),
  which read 31 December 2027 where the rule gives 28 February 2028, so it would have allowed those records to be
  released two months early. Who it could have reached: a client whose FY 2020-21 annual return is being priced or
  whose FY 2020-21 GST records are being considered for erasure; nobody else, and no other year. An obligation row
  already stored for that year keeps the date it was stored with until the calendar is generated again. Other years'
  dates moved by a notification outside the Rules (FY 2017-18 to 2019-20 are reported to have been) are not held: their
  notifications are not stored, and the product still gives 31 December for them.
  Test: `test_fy_2020_21_runs_from_the_date_rule_80_1a_gives_its_annual_return`, which also holds the rule's words.
  (Thirteen of that change's tests fail against the code before it; its commit message says eleven, counted before the
  ARN label was added.)

- **GSTR-9 row 5N, total turnover, and with it GSTR-9C row 5Q.** The form: "Total Turnover (including advances) (4N + 5M
  - 4G above)" (Notification 12/2024-Central Tax; GSTN's GSTR-9 offline utility). The product added 5M to 4H. That left
  in the client's turnover the value of its own reverse-charge PURCHASES (4G, inward supplies on which it pays the tax)
  and did not take off the year's credit notes or add its debit notes (4I and 4J). Who it could have reached: any client
  with reverse-charge purchases or credit notes in the year; its annual return's total turnover row was too high by
  those two, and GSTR-9C's "turnover as declared in the Annual Return" and the un-reconciled turnover carried the same
  error. No tax figure was affected. From FY 2023-24 the form also takes off 4G1 (supplies on which an e-commerce
  operator pays the tax under section 9(5)); that row is not modelled and the row says so.
  Test: `test_5N_is_4N_plus_5M_less_4G_as_the_form_prints_it`.

- **GSTR-9 rows 6B and 8B for a year before FY 2024-25.** The earlier form's 6H is "Amount of ITC reclaimed (other than
  B above)", its 6B instruction ends "This is to be declared separately under 6(H) below" and its 8B is "ITC as per sum
  total of 6(B) and 6(H) above"; GSTN's advisory of 9 December 2024: "information declared in Table 6H is exclusive of
  Table 6B. Therefore, information of such input tax credit is to be declared in one of the rows only". The product
  took the reclaim out of 6B only from FY 2024-25. For an earlier year it left the whole of GSTR-3B Table 4(A)(5) in
  6B, reclaim included, and showed the reclaim again in 6H, so 8B counted it twice and the difference in 8D was too
  low by the reclaim. Who it could have reached: a client preparing an annual return for FY 2022-23 or 2023-24 whose
  GSTR-3Bs disclose a reclaim in Table 4(D)(1) (credit reversed under rule 37 or 37A and taken again). 6A and 6O were
  right. Test: `test_before_2024_25_a_reclaim_is_in_6H_and_not_in_6B_so_8B_counts_it_once`.

- **GSTR-9 row 6J, from FY 2024-25.** "J Difference (I-A2 above)" (Notification 13/2025-Central Tax). The product showed
  A2 less I: the right size with the opposite sign. Who: any annual return for FY 2024-25 onwards where the two differ.
  Test: `test_6a1_is_the_cas_input_and_6a2_and_6j_follow_it`.

- **GSTR-9C row 7F, taxable turnover as declared in the annual return.** The form's instruction: "Taxable turnover as
  declared in Table (4N – 4G) + (10-11) of the Annual Return (GSTR9)". The product read 4N alone, so the client's
  reverse-charge purchases were in its declared taxable turnover and the un-reconciled figure 7G was out by them. Who: a
  client above five crore rupees (the only ones that furnish GSTR-9C) with reverse-charge purchases. Tables 10 and 11
  of GSTR-9 are not built, so that part of the instruction is said and left to the CA.
  Test: `test_table7_declared_is_gstr9s_own_4n_less_4g`.

- **GSTR-9C rows 5R and 7G, which way the difference runs.** The form: "Un-Reconciled turnover (Q - P)" and
  "Unreconciled taxable turnover (F-E)", the annual return less the books. The product showed the books less the return.
  Who: every GSTR-9C working; the size was right and the sign was the opposite of the form's.
  Tests: `test_table5_unreconciled_is_a_plain_subtraction_once_5p_is_recorded` and its Table 7 twin.

- **The annual return's late fee: which year's turnover sets the daily rate.** Notification 7/2023-Central Tax waives the
  fee "in respect of the return to be furnished under section 44 ... for the financial year 2022-23 onwards" above Rs 25
  a day (central tax) for "an aggregate turnover of up to five crore rupees in the relevant financial year" and Rs 50 a
  day above that up to twenty crore rupees. The only financial year the notification speaks of is the one the return is
  for, so that year's turnover sets the rate. The product treated this as unread: it used a rate only where this year
  and the year before fell in the same band, and otherwise worked the fee at the lowest rate with a warning that it
  might be understated. Who it could have reached: a client whose turnover crossed five or twenty crore rupees between
  the two years, or whose earlier year's turnover is not recorded; the fee shown (GSTR-9 Table 19 and GSTR-9C Table 17)
  was half or a quarter of the notified one, with the warning beside it. The fee now takes the return's own year, and
  where that year's turnover is not recorded it still takes the lowest rate and says so.
  Test: `test_the_band_is_set_by_the_turnover_of_the_returns_own_year`.

  Also in this area, not a figure on the return: the running total of the adjustments typed in Table 5 (kept for a
  screen that does not show it yet) added every line; it now takes each with the sign the form prints.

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

- **GSTR-3B Table 3.1(a): the value of a client's own sales on which the customer pays the tax.** FORM GSTR-3B's row
  (a) is "Outward taxable supplies (other than zero rated, nil rated and exempted)", and GSTN's GSTR-3B FAQs (question
  6, the table of what the portal fills each row from) give for 3.1(a) the GSTR-1 tables "4A, 4B, 4C, 5A, 5B, 6C ...",
  where Table 4B is "Supplies attracting tax on reverse charge basis". The product left such a sale out of every row of
  Table 3.1: its value was in 3.1(a), (b), (c) and (e) nowhere, and the comparison with the filed GSTR-1 said that
  whether the portal shows it "could not be confirmed". The value is now in 3.1(a), with no tax (the supplier owes none,
  and none is added even where a tax was typed on the invoice); Table 3.2 is unchanged, because the same FAQ fills it
  from other GSTR-1 tables. Who it could have reached: a client that itself makes supplies taxed in the customer's hands
  (a goods transport agency, an advocate, a sponsor), whose prepared 3.1(a) taxable value was lower than the portal's
  by exactly those sales. No tax payable, credit, turnover for rules 42 and 43 or CMP-08 figure moved (turnover already
  counted them, POST-A-055). A GSTR-3B already saved for such a client will show as differing from the books until it is
  built again. Tests: `test_an_outward_supply_the_recipient_pays_tax_on_is_in_3_1_a_by_value_and_bears_no_tax` (which
  holds the FAQ's and the form's words), `test_a_tax_typed_on_a_reverse_charge_sale_is_still_not_the_suppliers_and_its_credit_note_takes_the_value_back`
  and `test_the_gstr1_tie_out_still_holds_them_out_of_both_sides`.

- **The day a final return is recorded as filed.** GSTN's GSTR-1 FAQs, question 41: "A taxpayer cannot file Form GSTR-1
  before the end of the current tax period. However, following are the exceptions to this rule: a. Casual Taxpayers
  after the closure of their business can file Form GSTR-1 before the end of the current tax period b. A taxpayer who
  has applied for cancellation of registration will be allowed to file Form GSTR-1 after confirmation of receipt of the
  application before the end of the current tax period." Its GSTR-3B FAQs, on cancellation: a quarterly filer whose
  registration is cancelled in October files "Form GSTR-3B for October in November itself". The product refused every
  filing date before the end of the period, on both GST return screens and on the compliance calendar, so the true date
  of such a filing could not be recorded; the only way through was a false date, and that date is the one the period
  lock quotes and the correction window is measured from. Now a GSTR-1 of a registration recorded as a casual taxable
  person's, or whose recorded end date falls inside the period, is accepted from the first day of the period; a GSTR-3B
  of a registration that ended inside its period is accepted from the end of the month it ended in (which changes
  nothing for a monthly filer and lets a quarterly one record November for a registration cancelled in October). Every
  other case is refused as before, in the same words. Who it could have reached: a client whose registration was
  cancelled or surrendered part-way through a period, or a casual taxable person, when the CA recorded the final return.
  Two limits, said plainly: the end date can be recorded only on a client's additional registrations (the first one, held
  on the client itself, has no end date yet), and the refusal still does not tell the CA about the exception, because
  its words are held by the nightly browser check and by the other work in progress; both go to the ledger at the end.
  Whether the portal takes a GSTR-3B before its period ends in any other case is in no stored text, and the refusal
  stays. Tests: `test_a_final_return_of_a_registration_that_ended_may_be_filed_before_the_period_ends.py` (32).

- **Which return a non-resident taxable person files.** CGST section 37(1) and section 39(1) each begin "Every registered
  person, other than an Input Service Distributor", "a non-resident taxable person" and a person paying under section
  10, 51 or 52; section 39(5) gives the non-resident a return of its own, and rule 63 names it: "Every registered
  non-resident taxable person shall furnish a return in FORM GSTR-5". The product listed a non-resident taxable person
  with the registrations that file GSTR-1 and GSTR-3B, so it would have prepared and offered both for one. It is now
  with the registrations that file another return, and the refusal names GSTR-5. Who it could have reached: a client
  whose registration is recorded as a non-resident taxable person's; none is known in production.

- **The deadlines the calendar generates for a registration that files another return.** Sections 37(1), 39(1) and 44
  and rule 80(1), as above; section 44 also leaves out "a casual taxable person". The calendar generated twelve GSTR-1s,
  twelve GSTR-3Bs and a GSTR-9 for every registration type but composition. A client whose first registration is
  recorded as an Input Service Distributor's, a section 51 deductor's, a section 52 operator's or a non-resident
  taxable person's is now given none of them, and a casual taxable person no GSTR-9; the generation says what is not on
  the calendar and why, and that the return such a registration does file (GSTR-5, 6, 7 or 8) has no date held here.
  Rows already generated for such a client stay until they are removed by hand. Who it could have reached: a client of
  one of those five types, shown about twenty-five deadlines it does not owe. Tests:
  `test_a_registration_that_files_another_return_owes_no_gstr1_gstr3b_or_gstr9.py` (22, with the Act's and the rules'
  words held).

- **The row of GSTR-3B Table 3.1 a deemed export, an SEZ supply and an export are declared in.** GSTN's GSTR-3B FAQs
  list the GSTR-1 tables the portal fills each row from: 3.1(a) from Tables 4A, 4B, 5, 6C ("Deemed exports") and 7, and
  3.1(b) from 6A ("Exports") and 6B ("Supplies made to SEZ unit or SEZ developer"). The product chose the GSTR-1 table
  from the invoice's supply type, its invoice type and its place of supply, and the GSTR-3B row from the supply type
  alone, so the two returns of one month could disagree about one document, two ways. (1) A deemed export that the CA
  also marked "Zero-rated", as the editor's own note invited, went to 3.1(b), a row that here declares a value and
  integrated tax only: a deemed export inside the supplier's own State lost its central and State tax from the return,
  so the return under-declared output tax by that amount (the ledger still held it, and the return's own comparison
  with the ledger would have shown the difference). (2) An invoice marked as an SEZ supply, or one whose place of supply
  is outside India, with the supply type left at the default "Taxable", went to 3.1(a) while GSTR-1 declared it in 6B or
  6A; the tax was the same and the row was wrong. The row now follows the GSTR-1 table, for invoices and for the credit
  and debit notes that adjust them. One thing is not moved: a document typed "Taxable" that carries central tax, State
  tax or cess stays in 3.1(a), because the zero-rated row here has no place for those and moving it would drop tax the
  return declares today. Who it could have reached: a client with deemed exports marked zero-rated (tax missing from
  the return), and any client with SEZ supplies or exports whose supply type was left at "Taxable" (the split between
  the two rows; the total was right). A GSTR-3B already saved for such a month shows as differing from the books until
  it is rebuilt. Tests: `test_the_gstr3b_row_of_a_document_follows_its_gstr1_table.py` (171, of which 160 compare every
  combination the editor can save with the table the GSTR-1 classifier chooses).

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

### Area 6

| Sentence | What it states | The document that would settle it |
|---|---|---|
| GSTR-9 row 7J: "Net ITC available for utilisation (6O less 7I)" | The row's arithmetic. The stored GSTR-9C names the row ("Table 7J of Annual Return") and not its formula | FORM GSTR-9 as notified (the base form is not stored; only the notifications that amend it are) |
| GSTR-9 row 8D: "Difference (8A − 8B)" | The row's arithmetic; the form may also take off 8C | The same |
| GSTR-9 row 8G: "IGST paid on import of goods (including supplies from SEZ)" | The row's label | The same |
| GSTR-9C Table 12, its title on the screen | The table's title | A complete copy of FORM GSTR-9C: the stored copy has the instructions to Table 12 and not the table |
| GSTR-9C row 12D, worked as 12A + 12B − 12C | The signs. The stored instruction says only that 12D is "derived from values declared in Table 12A, 12B and 12C" | The same |
| GSTR-9C row 12F, the un-reconciled credit, shown as 12D − 12E | Which way the difference runs | The same |
| GSTR-9C row 14T, shown as 14R − 14S | Which way the difference runs | The same |
| GSTR-9C row 9R, the un-reconciled payment, shown as 9P − 9Q | Which way the difference runs | The same |

Not re-read in this pass, and said so: the GSTR-3B walk-through's sentence that none of GSTN's advisories 536 to 694 (to
1 December 2026) locks the auto-populated credit of Table 4 rests on the reading of 19 December 2026 (POST-A-729). Advisory
694 was fetched again on 24-12-2026 and is about amending a principal place of business; the range between was not read
again.

### Area 9

| Sentence | What it states | The document that would settle it |
|---|---|---|
| The bank's rules tab: "18% is usual on bank charges." | A rate. The CA chooses the rate on each rule and nothing is chosen for them; the sentence is a hint | RECEIVED 25-12-2026 (IST): Notification 11/2017-Central Tax (Rate), heading 9971(v), 9 per cent central tax, so 18 per cent with the State half, as issued; later amendments of the heading are not checked. The sentence stays, a hint |
| The blocked-credit picker: "Tax paid on a demand under §74, §129 or §130" | Clause (i) of section 17(5) as the stored Act has it. The Finance (No. 2) Act 2024 changes the clause | RECEIVED 25-12-2026 (IST): Notification 17/2024-Central Tax, from 1-11-2024. The words are corrected with POST-A-886 |

Waiting on a document, and not a sentence: how far the proviso that closes section 17(5)(b) reaches (SETTLED 25-12-2026 IST: Circular
172/04/2022-GST says the whole of clause (b); the words are widened with POST-A-886). And the cess on a
zero-rated supply made on payment of tax: the zero-rated row of GSTR-3B is built with a value and integrated tax only,
the form has a cess column on every row, and neither the GST (Compensation to States) Act nor a text saying which cells
the portal opens is stored, so that is not changed.

### Area 10

| Sentence | What it states | The document that would settle it |
|---|---|---|
| An invoice's port code: "An ICEGATE port code is 6 characters, e.g. INMAA1 (GSTR-1 Table 6A sbpcode)." Any other length is refused | The length of a port code | GSTN's GSTR-1 JSON schema for Table 6A, or the ICEGATE port-code directory. GSTN's manual says only "enter the port code" |
| Seven ledger narrations for compensation cess: "Compensation cess payable — Compensation Act s.8", "input credit", "reversed", and "under reverse charge — Compensation Act s.8 with s.11(2)" | That the cess is levied by section 8 of the GST (Compensation to States) Act and its credit and reverse charge follow section 11(2) | The GST (Compensation to States) Act 2017 (already listed) |

Waiting on a document, and not a sentence: the State tax line of a reverse-charge purchase and of an asset sale is
narrated "CGST Act §9". State tax is charged by each State's own Act, none of which is stored (the State halves are
already listed under area 1).

## What says it is unconfirmed, and the document that would settle it

### Area 1

| Sentence | What is not settled | What would settle it |
|---|---|---|
| The day interest starts on a rule 37 reversal made from 1 October 2022 (two figures are shown, neither is chosen) | Rule 37 as substituted states no day; the sentence quotes the old sub-rule (3) and cites a Delhi High Court judgment and a GST Council agenda that were read on 15-12-2026 and are not stored | Notification 19/2022-Central Tax (or rule 37 as it stood before), *Om Shankar Metal* (Delhi HC, 09-10-2026), the 47th meeting's agenda |
| Interest on a rule 37A credit not reversed, counted from 1 December | The proviso to rule 37A states no day; the sentence says so and calls the Council's record persuasive | The 48th GST Council meeting's agenda and minutes |
| The State half of the composition rate | READ 1-1-2027 (POST-A-997): the Board's FAQ, the GST Council's two decisions and GSTN's GSTR-4 tool, for every State | Nothing |
| The State half of the tax an e-commerce operator collects (two sentences) | READ 1-1-2027 (POST-A-997): the GST Council's decision of 22 June 2024 and GSTN's GSTR-8 tool, for every State | Nothing |
| Tax collected between two Union Territories without a legislature | Notification 13/2018-Union Territory Tax says one per cent and no 2024 change to it was found | SEEN 25-12-2026 (IST): CBIC's list shows nothing in the History column of 13/2018, so CBIC records no amendment to it. The panel's sentence is corrected with POST-A-882 |
| GSTR-4, the summary of outward supplies by rate (rows 7 to 12) | The offline tool's macros do not say what the rows mean | FORM GSTR-4 as notified |
| The IFF's "cumulative value" of fifty lakh rupees a month | Rule 59(2) does not define it; the invoice value is used and said to be a reading | No document found; a circular would |

Also noted and not a sentence on a screen: Notifications 15/2024-Central Tax, 01/2024-Integrated Tax and 01/2024-Union
Territory Tax are dated 10 July 2024 and come into force "from the date of its publication in official gazette"; the stored
copies do not print the Gazette date, and the product says "from 10 July 2024".

### Area 6

| Sentence | What is not settled | What would settle it |
|---|---|---|
| GSTR-9 row 8A: credit notes are taken off, and the figure without them is given beside it | The form says the row is the credit "as per GSTR-2B (table 3 thereof)" and does not say whether credit notes come off | GSTN's own statement of how the portal fills 8A (its GSTR-9 FAQs and manual, as stored, do not say) |

### Area 7

| Sentence | What is not settled | What would settle it |
|---|---|---|
| Rule 43 for a quarterly filer: "no source read settles whether a quarterly filer works the exempt fraction month by month or over the quarter. Both are shown" | Rule 43(1) speaks of "a tax period" and of a credit's life in sixtieths of months; neither is chosen | A CBIC circular or GSTN's statement on rule 43 for a QRMP filer |
| CMP-08, a composition dealer's own sales on which the customer pays the tax | Neither section 10 nor rule 7 says whether composition tax is due on them; FORM GST CMP-08 from 1 November 2026 takes none on a service supplied through an operator who pays under section 9(5) and is silent on reverse charge. The sentence says so and leaves the figure to the CA | A CBIC circular |
| GSTR-3B Table 5, a cell where goods returned exceed the purchases of the same kind: "Nothing we have read says whether the portal takes a negative value here" | Whether Table 5 takes a negative figure | GSTN's GSTR-3B manual or an advisory saying so (the stored FAQs speak of negative values in Tables 3.1 and 4 only) |

### Area 8

Each of these is the screen's own telling of a point already listed above; the document that would settle it is the same.

| Sentence | What is not settled |
|---|---|
| The GSTR-3B screen, interest on a rule 37 reversal: two boxes, "From the invoice date, as officers have charged it" and "From the day after this return's due date" | The day interest starts (area 1) |
| The rule 37 report, the same two figures as two columns | The same |
| The GSTR-3B screen, "Rule 43 for a quarterly filer", both workings shown | Month by month or over the quarter (area 7) |
| The CMP-08 panel: "the State half is not held here and is taken at the same rate" | The State half of the composition rate (area 1) |
| The registrations tab, the same sentence beside the composition rates | The same |
| The GSTR-8 panel: "The State half of the s.52 TCS rate is set by each State's own notification, which is not held here" | The State half of the tax an operator collects (area 1) |

Waiting on a document, and not a sentence: the provision that gives an unregistered seller its enrolment number
(Notification 34/2023-Central Tax is not stored; the form's own words are used meanwhile).

### Area 10

| Sentence | What is not settled | What would settle it |
|---|---|---|
| The assistant's brief on GST registration: "the turnover limit depends on whether the supplier deals in goods or services and on the State, and it moves by notification. This application holds no register of those limits, so give the section, name the notification, do NOT state a figure as current" | The registration limits in force by State | The notifications under section 22 and section 23 (10/2019-Central Tax and those for the special category States) |
