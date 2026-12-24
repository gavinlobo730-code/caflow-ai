# TDS: the rule sentences, checked one by one (POST-A-732)

Started 24-12-2026 (IST), after the GST pass (`sentences-gst.md`) closed. This file is the full pass for tax deducted at
source: every sentence a TDS module can show a person, each read against a text stored under `docs/compliance/sources/`,
area by area.

## How it is made

- The candidates are every string a TDS module can put on a screen, in an answer or in a refusal: the literals of
  `apps/api/domain/tds/`, the TDS services and routers, the TDS screens of `apps/web`, and the TDS sentences the server
  says outside its TDS modules (docstrings and comments are not candidates; nobody is shown them).
- A candidate that states no rule (a plain message such as "TAN must be 10 characters", a column list, a format string) is
  set aside and not counted.
- Each sentence that states a section, rule, form or table, a figure, a rate, a date or a number of days is read against
  the stored text and put in exactly one column, as in the GST pass:
  - **right**: the stored text confirms every point in it. A point that rests on a ruling or a circular is right where
    the reading is on record with its paragraph (`docs/compliance/readings-2026-12-15.md`: the tribunals' 30-day month,
    the no-PAN rate bearing no surcharge or cess, Circular 7/2007 as the Delhi High Court reproduced it, the Kerala High
    Court on the exemption limit), and waiting where it is not;
  - **corrected**: the text contradicts it, or it named only the 1961 Act's form or provision for a tax year the 2025 Act
    governs where the NAME a person must use has changed; the correction is listed below, with a test;
  - **says it is unconfirmed**: the sentence itself tells the reader the point is not settled or is a reading;
  - **waiting on a document**: the sentence states a point that no stored text or recorded reading reaches and does not
    say so. It is left as it stands until the document is read, because nothing in it has been shown wrong.
- A count is of sentences as written in the code; a sentence built from parts counts once.
- **One scoping decision, stated so it is not mistaken for an omission.** A sentence that cites a section NUMBER of the
  1961 Act for a rule the 2025 Act carries unchanged (for example "a TDS statement is filed under a TAN (s.203A)", "the
  Rule 30(2) due date") is counted right: the rule is as stated, and the year's own number is a follow-up listed at the
  end of this file. Where the 2025 Act or the 2026 Rules changed what a person must DO or NAME on the portal (a form
  number, a list of sections, who must supply what), the sentence is corrected in this pass.

## The tally

| Area | Sentences that state a rule | Right | Corrected | Says it is unconfirmed | Waiting on a document |
|---|---|---|---|---|---|
| 1. The TDS engine: sections, rates and limits, the resident and non-resident lists, section 195 and its rates, lower-deduction certificates, interest and the late fee, the no-deduction declarations, the statement pack, payment codes, the deposit worksheet and the purchase-return note | 209 | 169 | 24 | 13 | 3 |
| 2. The TDS services and routes: withholding on a bill or an advance, the register, the statements built from the books, challans and the obligations they close, certificates, the treaty rates and the Form 26AS upload, with one tick-box on the treaty-rates screen | 58 | 37 | 14 | 5 | 2 |

## What was corrected

### Area 1

Section 194J's 2% limb (the bare section's sentence for FY 2025-26, the year the call-centre case is read from, the
assistant's two-limb facts, the payment-code sentence and the clause descriptions shown beside a non-resident refusal):

- The FY 2025-26 sentence said 194J(a) was technical services alone, put every royalty in 194J(b) at 10% and called the
  call-centre proviso "not modelled". Section 194J(1) of the 1961 Act charges 2% "in case of fees for technical services
  (not being a professional services), or royalty where such royalty is in the nature of consideration for sale,
  distribution or exhibition of cinematographic films", and its last proviso reads 2% for 10% "in the case of a payee,
  engaged only in the business of operation of call centre"; Protean's 26Q file format reports the three under one code,
  4JA, "Applicable from FY 2020-21 onwards". See "Figures corrected".

The resident and non-resident lists:

- **Section 194G was listed as charging a resident only**, with the citation "'to any person ...' read with the resident
  limitation". There is no such limitation: s.194G(1) reads "to any person, who is or has been stocking, distributing,
  purchasing or selling lottery tickets", and the 2025 Act keeps the entry in the table FOR PAYMENTS TO ANY PERSON
  (s.393(3), Sl. No. 4). The section is still refused against a non-resident supplier, now for the true reasons: s.195
  also reaches the payment at a higher figure, and Form 27Q's own list of sections (Annexure 2 of the file format) has
  no code for s.194G while Form 26Q's has (94G). A typed 194G deduction that names no supplier is now flagged, as a
  194B or 194T one is, because the register does not know the payee's residence.
- The disallowance named beside the two unsettled sections (194T, 194G) is s.40(a)(i), and s.35(b)(ii) of the 2025 Act
  from FY 2026-27.

Section 195, the no-PAN rate and the forms of a foreign remittance:

- **Dividend is one of the five natures the relief from the no-PAN rate names**, and the engine held four. See "Figures
  corrected".
- The no-PAN sentence on a bill cited s.206AA and Rule 37BC for every year. From tax year 2026-27 it is s.397(2)(b)(i)
  of the 2025 Act and rule 217 of the 2026 Rules; each year now cites its own. For interest under the concessional
  s.194LC nature the sentence now also says that interest on a long-term bond is outside the no-PAN rate altogether
  (s.206AA(7)(i); s.397(2)(c)(i)), which the product does not model.
- The treaty sentences cited s.90(2), Form 10F and Rule 21AB for every year. From tax year 2026-27 they are s.159(4) of
  the 2025 Act, Form No. 41 and rule 75 of the 2026 Rules.
- **The missing-remittance-form sentence named only Form 15CA and Rule 37BB.** From tax year 2026-27 the form is Form
  No. 145 under rule 220 (s.397(3)(d)), with the accountant's certificate in Form No. 146. It also told the reader that
  Part D "covers a remittance that is not taxable" without the rule's own exception: no information is furnished for a
  sum not chargeable where the remittance is one on the rule's list, which includes a payment for imports (Rule 37BB(3);
  rule 220(3)). The bill editor's heading and the two sentences on the supplier form name both years' forms.

Form 27Q and Form 26Q validation:

- **Form 27Q's validation asked every payee without a PAN for a tax identification number**, and its errors stop the
  statement being approved. See "Figures corrected". The gap sentence on a bill says the same as the validation now.
- Form 26Q's no-PAN error cited "IT Act Section 206AA" for every year; a tax year from 2026-27 cites s.397(2)(b)(i) of
  the 2025 Act, and the 27Q errors name Form 144 for those years.

Interest:

- **A deduction never made**: the sentence said "the first proviso to s.201(1) runs the clock to the date the payee
  furnished their return", which "Form 26AS does not show". The first proviso to s.201(1) is the one that excuses the
  payer from being in default (on an accountant's certificate, which is Form 26A, not Form 26AS); the clock is the
  proviso to s.201(1A): "the interest under clause (i) shall be payable from the date on which such tax was deductible
  to the date of furnishing of return of income by such payee".

Lower-deduction certificates:

- **The list of sections a certificate reaches was not the Act's.** See "Figures corrected". Salary (s.192), which
  s.197(1) names, and tax collected at source, which has a certificate of its own, are each refused in their own words
  in place of "does not reach".
- The no-PAN refusal on a certificate cites s.397(2)(f)(ii) for a tax year from 2026-27 (s.206AA(4) before).

Two citations:

- "{amount} has since been added by a supplier credit note (CGST Act s.34(3))": s.34(3) is the supplier's DEBIT note.
  The sentence now reads "by a credit note recorded against the bill (the supplier's debit note, CGST Act s.34(3))".
- "...the next payment or bill to this payee, which credits what was withheld (s.200)": s.200 is the duty to pay the tax
  over and says nothing of the credit; the citation is removed.

Tests: `apps/api/tests/test_the_tds_rules_say_what_the_stored_texts_say.py` (30),
`test_a_call_centre_operator_is_in_the_2_percent_limb_of_194j.py`, and the existing certificate, residency and section
195 tests restated where they pinned the old reading.

### Area 2

No amount of tax was wrong here. What was wrong is what the product said about the amount.

The sentence beside a deduction ("why this figure"):

- **A payee with no PAN under section 194Q** was deducted at 5%, which is right (the second proviso to s.206AA(1);
  s.397(2)(b)(i)(C) of the 2025 Act), and the sentence said "Floored at 20%". It states the row's own rate now, and from FY
  2026-27 it names the 2025 Act's provision.
- **A purchase of goods past Rs 50 lakh** was said to be charged "on the year's aggregate" or on the whole document. Section
  194Q(1) charges "such sum exceeding fifty lakh rupees", and that is what was computed; the sentence gives the part above
  the limit now, so its rate and its base multiply out to its tax. Two sentences.
- **A landlord whose PAN is recorded as inoperative** was told there was "no PAN on file". Two sentences (the rent path and the
  others say the same thing now).
- "less ... already withheld (s.200)", on the year's total and on a rent month: s.200 is the duty to pay the tax over. The
  citation is removed from both.
- "(s.194: credit or payment, whichever is earlier)", twice: s.194 is dividends, and it says "before making any payment". The
  sentence says what the rule is and names no section, because each charging section says it for itself.
- A lower-deduction certificate held for a foreign payee: the note named s.90(2) for every year. It names the provision of the
  payment's own year now (s.159 of the 2025 Act from FY 2026-27).

The statements, the register and the uploads:

- **A payment to a non-resident left off the residents' statement** was sent to "Form 27Q under Rule 31A(1)(b)(i)" in every year.
  From tax year 2026-27 the form is 144 and the rule 219(1).
- **"Several treaties, including the UAE and Singapore, have no article on fees for technical services"**, on the server's
  description of the field and on the tick-box a CA ticks to withhold nothing. No treaty text is stored here. A search
  engine's extract of CBDT Notification 185/2005, which amends the agreement with Singapore, shows an Article 12 headed
  "Royalties and Fees for Technical Services" (grade [S]: the Department's own page refuses this container). No country is
  named now, and the box says to read the agreement and its protocols first. Nobody was affected: read on the live database
  on 24-12-2026, one treaty rate is stored (a test firm's, 10% on a royalty, without the tick) and no supplier is recorded as
  non-resident.
- "'16D' is not a TDS certificate": rule 31(3C) of the 1962 Rules prescribes Form No. 16D. The refusal says which certificates
  this register holds.
- Form 26AS "is parsed from the TAB- or PIPE-separated text file TRACES exports": no such file has been read here. The
  sentence says what the reader accepts and that it has not been checked against a downloaded file.

Tests: `apps/api/tests/test_the_tds_services_say_what_the_stored_texts_say.py` (12; 11 of them fail on the code before).

## Figures corrected

Each entry says what was wrong, who it could have reached, and the text that settles it.

- **Film royalties and call-centre operators in FY 2025-26 (and back to FY 2020-21).** The product told a CA that only
  technical services were in the 2% limb of s.194J for FY 2025-26, that every royalty was 10%, and that the call-centre
  rate was not held. The text: s.194J(1) of the 1961 Act and its last proviso (quoted above), and code 4JA of Protean's
  26Q file format. What the engine computed did not change (194J(a) was already 2%); what changed is which limb the
  product tells a CA to record, so a CA who followed the old sentence recorded such a supplier under 194J(b) and
  withheld 10% where the Act says 2%. Who: a client paying a film distributor or exhibitor a royalty, or paying a
  business that only runs a call centre, in FY 2025-26. The direction is over-deduction: the payee's money, recoverable
  through the payee's own return, and no interest or default for the client.
- **A dividend paid to a non-resident with no PAN.** Rule 37BC(1) of the 1962 Rules relieves "payments in the nature of
  interest, royalty, fees for technical services, dividend and payments on transfer of any capital asset" from s.206AA
  where the payee furnishes its particulars ("dividend" inserted with effect from 1-10-2020); rule 217(1) of the 2026
  Rules says the same of s.397(2)(b)(i). The engine left dividend out, so such a dividend was deducted at 20% where the
  treaty or the Act gives less (a treaty rate of 10%, say). Who: a client company paying dividend to a foreign
  shareholder that has no PAN and has supplied its name, contact, address, tax residency certificate and tax
  identification number. Over-deduction again; nobody was under-deducted.
- **Form 27Q: who must supply a tax identification number, and the country.** The Department's file format for Form 27Q
  (version 7.5, field 42) makes the number "mandatory only in case" the rate is below 20%, the remark is C, there is no
  PAN and the remittance is one of the listed natures; field 38 makes the country mandatory for every deductee from FY
  2013-14 (Form 144's format says the same). The product refused to approve a statement where ANY payee without a PAN
  had no number, including one deducted at the full 20%, and asked the country only of a payee without a PAN. Who: a
  client with a foreign payee who has no PAN and was deducted at 20%, whose statement could not be approved here until
  a number it does not need was typed; and a statement with a PAN-holding foreign payee whose country was blank, which
  was approved here and would have been rejected by the validation utility.
- **Which deductions a lower-deduction certificate reaches.** Section 197(1) of the 1961 Act names sections 192, 193,
  194, 194A, 194C, 194D, 194G, 194H, 194-I, 194J, 194K, 194LA, 194LBA, 194LBB, 194LBC, 194M, 194-O, 194Q and 195 (194Q
  "Ins. by Act No. 15 of 2024, w.e.f. 1-10-2024"). The product's list had 194DA, which is not there, and lacked 192,
  194LBA and 194Q. From tax year 2026-27 s.395(1) of the 2025 Act reads "Where tax is required to be deducted on any
  income or sum under this Chapter" and names no list, and rule 213 of the 2026 Rules adds none. Two things followed:
  1. a certificate recorded against a CLAUSE of a section (194J(a), 194I(b): the list offers them) was refused when the
     bill was worked out, with "s.197(1) does not reach that section", and a certificate recorded against the section
     was not found for a supplier recorded under the clause. In both cases tax was deducted at the full rate in spite of
     a valid certificate. Who: any supplier with a certificate under s.194I or s.194J whose section was recorded by
     clause, which is what the product's own rate advice asks for. Over-deduction against an order of the Assessing
     Officer; the certificate number was also left off the deductee row.
  2. a certificate for a FY 2026-27 deduction under a section outside the old list (winnings, a partner's remuneration)
     was refused as "not reached". It is taken now.
  Section 194Q is reached by both Acts and the product does not APPLY a certificate to it, in words on the screen: see
  the question below.

No figure changed for s.194G: the refusal against a non-resident stays, with a true reason.

## A question for a practising CA (to go on the owner's list)

- **How does a lower-deduction certificate's amount count for s.194Q?** Section 194Q taxes only "the sum exceeding fifty
  lakh rupees" of a year's purchases from a seller, and a certificate is valid "to the extent of the amount specified in
  the certificate". No text read says whether that amount is measured on the whole purchase value or on the part the
  section taxes, and the two give different tax once the certificate's amount is passed. Meanwhile a certificate cannot
  be recorded against s.194Q, the screen says why, and tax is deducted at the section's rate, which cannot under-deduct.
  Needed: the wording of an actual s.194Q certificate, a CBDT instruction on it, or a practising CA's reading.
- **Does a payment to a non-resident on which nothing was withheld, because it is not chargeable, go on Form 27Q at
  all?** The product puts such a row on the statement with a sentence for the reason, and tells the CA that "Form 27Q
  reports a nil remittance with its basis". Rule 31A(4) and the file format's reason codes (Annexure 6) list no code for
  a sum that is simply not chargeable (business profits with no permanent establishment). Needed: a practising CA's
  reading, or the Department's FAQ on the point. The sentence is counted as waiting on a document.
- **A tax residency certificate where the payee's country issues none.** Rule 37BC(2)(iii) asks for the certificate "if
  the law of that country ... provides for issuance of such certificate"; the product asks for one always before it
  relieves the no-PAN rate. Not a wrong figure (it can only over-deduct), and recorded for a decision.
- **A partner who is not resident (s.194T).** Form 27Q's own list of sections carries a code for s.194T (94T, "Applicable
  for statements pertains FY 2025-26 Q1"), which is evidence that a deduction under s.194T for a non-resident partner is
  reported there. The product still refuses s.194T against a non-resident and sends the CA to s.195, because neither Act
  says which rate governs. The code is new evidence for whoever settles it.

## What is waiting on a document

### Area 1

| Sentence | What it states | The document that would settle it |
|---|---|---|
| The citation shown for a payment that is not chargeable: "GE India Technology Centre (P) Ltd v. CIT (2010) 327 ITR 456 — s.195 reaches only a sum CHARGEABLE under the Act, and business profits of a non-resident with no permanent establishment in India are not chargeable here" | The words "chargeable under the provisions of this Act" are in s.195(1) as stored. The ruling, and the proposition about business profits, are not on record as read | The Supreme Court's judgment, and the relevant treaty's Article 7 |
| The refusal where the nature is business profits and no declaration is held: "Withholding nil on business profits rests on the payee having no permanent establishment in India (GE India Technology Centre v. CIT). Record a no-PE declaration against the vendor, or record a different nature of income." | The same proposition, resting on the same ruling | The same |
| "{name}: nothing was withheld and no reason is recorded — Form 27Q reports a nil remittance with its basis" | That a remittance on which nothing was withheld belongs on the statement with a reason | See the second question above |

### Area 2

| Sentence | What it states | The document that would settle it |
|---|---|---|
| "A correction is a correction statement on TRACES, not a status change", said in two places when a filed statement's status is changed | That a correction is a statement of its own is in rule 31A and in Protean's correction file formats. That it is MADE on TRACES is not in any text stored here | A TRACES page or user guide on filing a correction statement, or the income-tax portal's TDS user manual |

## What says it is unconfirmed, and the document that would settle it

### Area 1

- Whether the Central Government has notified the client as not a buyer under s.194Q: "no such notification is held
  here, so check the client is not one". Settled by: the notifications under the Explanation to s.194Q(1).
- Interest paid to a co-operative bank from tax year 2026-27 (two sentences): the 2025 Act's row names a banking company
  and not a co-operative society carrying on banking. Settled by: a CBDT clarification or a practising CA's reading.
- A certificate against s.194Q: reached and not applied (the first question above).
- The format of the identification number of a declaration in Form 15G, 15H or 121: "That format is not held here".
  Settled by: the Director General (Systems)' notification of the format.
- An exemption limit for a year the registry does not hold, and which regime's limit the test in s.197A(1B) means (the
  Kerala High Court's ruling is on record; "no source says which regime's").
- The payment code of a royalty other than a film's under the 2025 Act (two sentences): "Ask TRACES which code it takes".
- Section 393(1) Table Sl. No. 6(iii)'s Rs 50,000: one limit for the four heads or one each; added together meanwhile.
- The statement pack: who may furnish on paper for a quarter from April 2026 ("the 2026 Rules' counterpart ... is not in
  the pages read here": rule 219 as stored has no such sub-rule), and the portal steps some guides describe.
- The refund of an excess deposit: the residents' circular (2/2011) and the time limit under rule 219(6) "not read here".
- The TCS payment codes: "a separate block ... has not read"; a section with no confirmed payment code.

### Area 2

- The list of years beside the section 195 rates: "A year that is not was NOT read: confirm it before relying on it."
- A quarter or a month with no tax deducted owes no statement "on the texts read" (s.200(3) of the 1961 Act, s.397(3)(b) of the
  2025 Act, rule 29C(5)). Settled by: a CBDT instruction or a practising CA's reading.
- The day from which an inoperative PAN is charged at the higher rate (rule 114AAA(4): "a date the Board specifies, which is not
  held here"). Settled by: item (29) of the documents line.
- March salary paid after March: due by 30 April under rule 30(2)(a) or seven days after the month it was paid in under (b). The
  screen states both. Settled by: a practising CA's reading.
- A section with no code recorded under the 2025 Act: "check it against the notified correspondence before filing".

## A follow-up this pass does not do

Sentences that cite only the 1961 Act's number for a rule the 2025 Act carries unchanged are counted right (see "How it
is made"). The ones met in area 1, for a later change that makes each year cite its own Act: the TAN (s.203A; s.397(1)
from 2026-27), "the Rule 30(2) due date" and "the Rule 31A due date" in the interest and fee reasons (rules 218 and 219
of the 2026 Rules), the resident-only citations (each quotes the 1961 section; from 2026-27 the same payments are the
table FOR PAYMENTS TO RESIDENT under s.393(1), which a test now holds), and "s.201(1)" beside an undated no-PE
declaration (s.398 from 2026-27).

Met in area 2, for the same later change: "a section 197 certificate" (s.395(1) from FY 2026-27), "withheld under section 195"
(s.393(2)), "section 206AA(6)" (s.397(2)(a)) and "Rule 30(2)" (rule 218(2) of the 2026 Rules).
