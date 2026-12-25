# Income tax: the rule sentences, checked one by one (POST-A-732)

Started 24-12-2026 (IST), after the TDS pass (`sentences-tds.md`) closed. Made the same way, with the same four columns and the
same scoping decision about section numbers (read "How it is made" there). Every reading of the Income-tax Act 2025 is made with
`finance-act-2026-part-1.txt` beside it.

## The tally

| Area | Sentences that state a rule | Right | Corrected | Says it is unconfirmed | Waiting on a document |
|---|---|---|---|---|---|
| 1. The tax engine: rates and surcharge, minimum tax, presumptive income, the deductions of Chapter VI-A, who is charged and how, the choice of regime | 172 | 143 | 20 | 9 | 0 |
| 2. Capital gains, the reinvestment exemptions, house property, the salary schedule, losses of the year and brought forward | 157 | 141 | 12 | 3 | 1 |
| 3. The tax audit and its report, Form 3CD and Form No. 26, the new-employee deduction, the 45-day rule for small suppliers and its interest, depreciation, the books laid out as the return's schedules | 307 | 265 | 27 | 14 | 1 |
| 4. Interest on advance tax (sections 234A, 234B and 234C), self-assessment, the kinds of return, the filing's steps, the keying sheet and what each form has no box for, the annual information statement and the credit Form 26AS gives | 99 | 84 | 13 | 2 | 0 |
| 5. The income-tax routes and services: what a request may carry, the regime record, the loss records, the Form 3CD checklist's sources, the 45-day and depreciation services, the annual information statement | 173 | 166 | 2 | 4 | 1 |
| 6. The income-tax screens: the computation, capital gains and its reinvestment panel, the deductions planner, the salary and house-property workings, the tax audit, depreciation, the new-employee deduction, advance tax, the filing and tracking pages | 214 | 202 | 7 | 3 | 2 |
| **So far** | **1,122** | **1,001** | **81** | **35** | **5** |

One sentence of area 1 counted right on 24-12-2026 was corrected while area 2 was read (the house-property loss under the new regime).
Four figures of area 2 were corrected on 25-12-2026 after its sentences were tallied (the bond and pre-2001 indexation, the gain the
reinvestment sections exempt and the section 112 surcharge, under "Figures corrected"); they changed computations and are not counted
again as sentences. Area 3's 307 are 303 sentences of the server and four of the tax-audit screen. Area 4's 99 are 95 of the
server (two of them written new, to say what no text settles) and four of the advance-tax screen and the closing of the calendar.
One sentence of area 5 counted right was corrected while area 6 was read (a route's refusal named three of the four incomes of the
section 234C proviso), so its row moved from 167 right and 1 corrected to 166 and 2. Area 6 read 343 strings of the screens; 129 state
no rule (a message about how to type an amount, a label with no rule in it, a fragment of the program) and are not counted.

## Figures corrected

Nobody live is affected by any of these: production holds one saved computation (none above ₹1 crore, none presumptive, none with
these claims), read on 24 and 25-12-2026.

- **Interest on short advance tax was measured against the wrong tax** (25-12-2026). Four things, all in the stored Act and Rules.
  (1) Section 234C measures each instalment against "the tax due on the returned income", which its Explanation 1 makes the tax
  less the tax deducted or collected at source and the reliefs. The screen took one figure and sent it to the section 234A and
  234B working as the tax before that credit, and to the section 234C working with no credit: a client with ₹10,00,000 of tax and
  ₹5,00,000 deducted at source was asked for 15% of ₹10,00,000 by 15 June, and shown ₹50,500 of interest on a year where nothing
  was paid where the Act charges ₹25,250. (2) Section 234B asks whether the advance tax is under 90% of the assessed tax, which its
  Explanation 1 makes the tax less the same credits. The engine added the tax deducted at source to the advance tax and compared
  the sum with 90% of the tax before credits, so ₹10,00,000 of tax, ₹5,00,000 deducted and ₹4,20,000 of advance tax was called
  paid up, where the section charges 1% a month on ₹80,000; and a relief was not taken off at all. (3) Neither section asked whether
  advance tax was payable: section 208 makes it payable only at ₹10,000 or more, so a tax due of ₹8,000 was charged. (4) Rule
  119A(c) (rule 269(c) of the 2026 Rules) rounds the sum down to a multiple of ₹100 before the 1%; these three sections did not.
  Also: a return due on 30 November and furnished on 31 December was charged two months for one; a presumptive client's saved
  register reopened on the four-instalment schedule and showed interest on three instalments never due; and what was typed for
  one client (the estimate, the credit, the relief) stayed in the boxes for the next. Who it could have reached: any client with
  tax deducted at source whose CA used the advance-tax screen. Production holds one client's register (the demonstration company,
  with no tax deducted at source), read 25-12-2026. The credit is not kept with the register yet (POST-A-869).
- **A home-loan loss was left off the two simple returns' keying sheet** (25-12-2026). ITR-2, 3, 5 and 6 show a head at nil where it
  is a loss and take the loss off on a line of its own; ITR-1 and ITR-4 have no such line, and their House Property box takes the
  loss itself as a minus figure (the Department's schemas held here: no minimum on that box, "minimum": 0 on the others'). The
  sheet treated all alike, so a salaried client's ITR-1 showed House Property nil and the loss on a line the form does not have,
  under a sentence saying the form is "for income without one". Rule 12(1)(a)(ii) of the 1962 Rules lets the form carry the loss
  where none is brought forward or to be carried forward. The sheet now shows the minus figure, and names what is left with the
  rule. Who it could have reached: any salaried client on the old regime with interest on a home loan, keyed from the sheet.
- **Surcharge just above a limit** (24-12-2026). The relief at ₹50 lakh, ₹1, 2, 5 or 10 crore left out the surcharge already due AT
  the limit, so a client just above one was charged too little: a company at ₹10.10 crore was shown ₹7 lakh of surcharge and owes
  ₹28 lakh; an individual at ₹1.01 crore was shown ₹70,000 and owes ₹3,28,000. The marginal-relief provisos say the total payable
  as "income-tax and surcharge" at the limit (Finance Act 2025, First Schedule Part I; Finance Act 2026, s.3 and Part I-A).
- **A large capital gain lifted the surcharge on other income** (24-12-2026). The 25% and 37% steps are reached by income other than
  dividend and gains under sections 111A, 112 and 112A, so a gain no longer carries the other income over them. Dividend is not
  recorded apart, so the answer warns (POST-A-860).
- **A higher income declared under a presumptive scheme was shown and not taxed.** The screen said the declared figure "will be
  taken as the business income" and sent the lower deemed one. s.44AD(1): "or, as the case may be, a sum higher than the aforesaid
  sum claimed to have been earned". Affected: anyone declaring more than 6%, 8% or 50%.
- **From tax year 2026-27 no loss is allowed against a presumptive income.** s.58(4) of the 2025 Act: "Any loss, allowance or
  deduction allowable under the provisions of this Act, shall not be allowed against the income computed in the manner specified in
  sub-section (2)". s.44AD(2) said that of sections 30 to 38 alone, and the engine still set a business loss, a house-property loss or
  one from other sources off against it. Under the 1961 Act nothing changes.
- **Eleven lorries listed, ten owned at once.** Section 44AE is for one "who owns not more than ten goods carriages at any time
  during the previous year", so a transporter who replaced a vehicle was refused wrongly. The screen now asks the most owned
  together where more than ten are listed.
- **Section 80DDB, the refund from the insurer.** It was taken off the spend before the ₹40,000 or ₹1,00,000 ceiling. The second
  proviso (and s.128(3) of the 2025 Act) reduces "the deduction". ₹1,50,000 spent and ₹20,000 refunded was allowed ₹40,000 and is
  ₹20,000. Affected: a claim whose spend passed the ceiling and was partly refunded; it over-allowed.
- **Section 80D, an uninsured parent beside an insured one.** The first proviso asks that no premium was paid "on the health of
  such person"; a premium for the other parent does not shut the claim out, and the two share ₹50,000. It under-allowed. No screen
  sends the figure yet (POST-A-862).
- **An unlisted bond or debenture sold on or after 23-07-2024** (25-12-2026). It was charged 12.5% after twenty-four months. Section
  50AA(b), put in by s.21 of the Finance (No. 2) Act 2024 (s.76(2)(b) of the 2025 Act), makes the gain short-term "notwithstanding
  anything contained in clause (42A) of section 2", so it is taxed at the slab rate however long the bond was held. On a gain of ₹20
  lakh the answer was ₹2.5 lakh and is ₹6 lakh at the 30% slab. The register holds no entry in production, so nobody live is affected.
- **An unlisted share sold before 23-07-2024 after twenty-four to thirty-six months** was called short-term. The Finance Act 2016,
  s.3(e), gave a share of a company not listed in India twenty-four months from AY 2017-18. It over-stated the tax.
- **An improvement cost taken off a crypto sale.** s.115BBH(2)(a) allows "no deduction in respect of any expenditure (other than cost of
  acquisition, if any)". It under-stated the tax.
- **A second house under section 54 or 54F was exempted with no test.** s.54(1) and s.54F(1) speak of "one residential house in India";
  s.54's first proviso allows two only where the gain "does not exceed two crore rupees", once ever. A second house above that gain, a
  third at any gain, and a second under s.54F are refused now. It over-allowed.
- **A bond sold before 23-07-2024 was given indexation.** A proviso to s.48 says the indexing proviso "shall not apply" to "a bond or
  debenture other than" the Government's capital indexed bonds and Sovereign Gold Bonds. ₹10 lakh in 2015 to ₹30 lakh in 2023 was
  taxed ₹3,25,984 unlisted and is ₹4 lakh; a listed one was given the lower of two figures and pays 10% of the gain as it stands.
- **An asset bought before 1 April 2001 got no indexation at all.** Explanation (iii) to s.48 divides by the index of the year of purchase
  or of 2001-02, "whichever is later"; the engine divided by the newest index. It over-stated the tax on property, gold and unlisted
  shares. The answer now also says the fair market value on 1 April 2001 may be taken as the cost (s.55(2)(b)(i)), and that an
  improvement was added without its own index, because no entry records the year it was spent in.
- **The gain a new house or bond exempts.** The exemption working and the register's list subtracted the costs as typed. They take
  s.48's gain now: on the 31-01-2018 value of a share bought before February 2018, and on the indexed cost of a sale before 23-07-2024.
- **The surcharge on a section 112 gain in the advance-tax interest offer.** For land, gold, unlisted shares and the like sold from
  23-07-2024 the offer carried none, and called the gain a slab-rate one. It takes the 15% ceiling now, so the interest under s.234C
  was over-stated for a client whose total income passed ₹50 lakh.

## What was corrected

### Area 1

- **Declaring less than a presumptive figure.** The answer said books and an audit always follow. s.44AD(5) asks both that the scheme
  was used in one of the five years before (sub-section (4)) and that total income exceeds the exemption limit; s.44ADA(4) asks the
  second; s.44AE(7) asks books and an audit of anyone. From 2026-27 it is s.58(3), with s.58(7) and (8) for the five years. For goods
  carriages in 2026-27 the answer says s.58(3) and s.58(10) disagree, as the tax-audit answer already does.
- **The ₹3 crore ceiling** was put on "the proviso to §44AD(1)", which is the 6% rate; it is a proviso inside the section's Explanation.
- **Who a presumptive scheme leaves out** now names a client who claims a deduction under s.10AA or Part C of Chapter VI-A (Chapter
  VIII-C from 2026-27), and the goods-carriage answer says a firm's partners' salary and interest come off and are not taken off
  here (the proviso to s.44AE(3); s.58(5)).
- The computation screen cited "§44ADA(3) and §44AE(6)" for the deductions deemed allowed: they are s.44ADA(2) and s.44AE(3).
- **Minimum tax "applies to a firm whatever it does".** s.115JEE(1) applies the Chapter only to a person who claimed one of the named
  deductions.
- **The donation limit** was said to spare "a fund listed in Section 80G(1)(i)". That list also holds s.80G(2)(a)(vii) and (c), which
  s.80G(4) limits. The answer and the two screens now say the limit is for the donees s.80G(4) names.
- **A trust "at the maximum marginal rate under §164".** s.164(2) charges a charitable trust's taxable income as an association of
  persons', and at the maximum rate only where s.13(1)(c) or (d) took the exemption away.
- **Taxing a company's gain at its flat rate "would more than double the tax".** Not at 22% or 25% against 12.5%; it "would overcharge".
- **A retired partner's share of a loss**: s.78(1) shuts out only what exceeds that partner's share of the year's profit.
- **A client without business income who files late** is now told the old regime cannot be chosen in that return: s.115BAC(6)(ii) and
  s.202(4)(b) tie the choice to the return furnished under s.139(1) (s.263(1)).
- **The education loan's eight years** run from the first INTEREST paid (s.80E(3)(d)), not from the first repayment.
- **The disability certificate** is Form 10-IA for autism, cerebral palsy or multiple disability only (rule 11A(2)), goes with the
  return, and is Form 30 from 2026-27; the rent declaration is Form 31 (rules 61 and 65 of the 2026 Rules). Rent paid is also shut
  out by a house owned elsewhere and taxed as self-occupied (the proviso to s.80GG).
- **The extra housing-loan interest** now names the conditions no record holds: ₹35 lakh and ₹50 lakh for s.80EE, ₹45 lakh stamp value
  for s.80EEA, and no other house on the date of sanction.
- The AI's brief said a surcharge rate above 15% is reached by any income; it is reached by income other than dividend and those gains.

- **For tax year 2026-27 the tax-audit answer named the wrong report** (25-12-2026). It said Form 3CA or 3CB with 3CD for every year.
  Rule 47 of the Income-tax Rules 2026 makes the report Part A of Form No. 26 where another law requires the accounts audited, Part B
  otherwise, with the particulars in Parts C and D. Affected: every client whose audit is for FY 2026-27 onwards.
- **A missed audit from tax year 2026-27 is a fee, not the section 271B penalty.** The Finance Act 2026 (s.96) substitutes s.428 of the
  2025 Act: ₹75,000 for a delay up to one month and ₹1,50,000 after; its s.101 replaces s.446, which had carried the old half-per-cent
  penalty. The answer named s.271B for every year.
- **"Form 3CB" was said of every assessee that is not a company.** Rule 6G gives Form 3CA to anyone "required by or under any other law
  to get his accounts audited" (an LLP above its limits, a co-operative society), and the answer now says when the other applies.
- **The Form 3CD register had no clause 29A or 29B.** The stored form prints both (an advance forfeited, s.56(2)(ix); receipts without
  consideration, s.56(2)(x)); the register said clause 29 covered them, and clauses 28 and 29 were omitted by the rules of 2025. A CA
  working from the register was not asked two questions the form asks.
- **Interest owed to a small supplier leaves out the days after the last whole month, and said the Act charges nothing for them.**
  MSMED s.16 runs compound interest "with monthly rests ... from the appointed day" and has no word for part of a month. A bill paid
  29 days late shows no interest; 59 days shows one month's. The figure is NOT changed: each row and a caveat now say those days are
  left out and that the figure is the least the charge could be. Affected: any client who pays a micro or small supplier late.
  Settled by: a practising CA's or counsel's reading, or a ruling (POST-A-865).

### Area 2

- **The unused part of a Capital Gains Accounts Scheme deposit** was said to be charged "in the year the window closes". Under s.54(2) and
  s.54F(4) it is the year in which three years from the transfer end, though a purchase window closes at two; under s.54B(2), two.
- **A deposit counts** only if made before the return was furnished AND by the s.139(1) due date; the answer gave the second alone.
- **Selling the new house or land early.** The answer said s.54 and s.54B "withdraw" the exemption. They take the exempted gain off the
  new asset's cost; s.54EC and s.54F are the two that charge it back.
- **Section 54F's later houses** are now said: another house bought within one year or built within three shuts the claim out, and one
  bought within two years charges the gain later. No claim records it, so the CA is told to ask.
- **The bonds of section 54EC** were named as "NHAI / REC / PFC / IRFC or notified". The Act names the first two and leaves the rest to a
  notification, which is not held.
- **The date section 54EC was narrowed to land or building** now rests on the Finance Act 2018, s.21, stored since 19-12-2026.
- **A house-property loss needs a return filed on time.** It does not: s.80 names sections 72, 73, 73A, 74 and 74A and not 71B, and s.139(3)
  speaks of business and capital-gains losses (s.121 of the 2025 Act leaves out its section 110 in the same way).
- **A house-property loss under the new regime** "gives no relief this year". s.115BAC(3) deems it used, so it is not carried forward
  either, and the answer says so.
- **A debt fund** is reached if bought "on or after" 1 April 2023, not "after", is short-term and not only taxed at the slab rate, and the
  answer now says which fund the section means in the year of sale (the test changed for a transfer from 01-04-2025).
- **A long-term answer on a bond** now says a market linked debenture is short-term under s.50AA.
- One answer named a part of the program ("see compliance_obligation_service…") to the CA.
- On the capital-gains screen: "Debt MF / Bonds" is a debt mutual fund only; the register's "Equity Shares" and "Mutual Funds" are taxed as
  listed shares and equity funds, and now say so; the hints on listing and on zero coupon bonds name s.50AA.

### Area 3

- **The headings of nine clauses of Form 3CD** said things the stored form does not: clause 8A now names s.115BAE and asks nothing of an
  earlier year; 16 and 21 list the form's own limbs; 19 drops the four sections omitted on 1-4-2025; 22 names section 23 of the MSMED
  Act (it said 16) and the amounts under its s.15; 26 keeps s.43B(h) apart; 31 gave ₹20,000 for s.269ST, whose limit is ₹2 lakh, and now
  speaks of each section's own limit; 36 says which rules omitted it (2021); 41 no longer calls the Wealth-tax Act repealed. Four
  reasons for a clause the CA fills in were corrected with them.
- **Form No. 26's two items 20 and 21** are numbered one way where Part D asks and the other way in the schedule where the particulars
  are entered. The register uses the schedule's numbers and now says so; clauses 29A and 29B are mapped to them.
- **The 15 days with no written agreement** were described as the appointed day being "15 days from acceptance". s.15 asks for payment
  "before the appointed day", which s.2(b) makes the day after the fifteen days. The limit computed was right.
- **Section 23 of the MSMED Act** was quoted with words it does not have; the quotation is the Act's now, and a test holds it.
- **Section 22's disclosure** is of "any buyer ... required to get his annual accounts audited under any law", not of every buyer.
- **The preceding year's ratios in clause 40**: the Guidance Note (paragraph 78.9) also allows figures restated to compare.
- **The profit-to-tax bridge** said nothing in the product works out the Act's depreciation. It does; the figure is withheld where the
  block register is incomplete, and the sentence says that.
- **Two rows of the return's balance sheet were misquoted**: "Unsecured loans (including deposits)", and "Deposits, loans and advances
  to corporates and others" on ITR-3, which ITR-5 prints as "corporate". A test now holds every quoted row to the printed form.
- On the tax-audit screen: the two choices of report, the due-date line and the heading name Form No. 26 from FY 2026-27.

### Area 4

- **The interest sentences** follow the figures corrected above: the four instalments are cited to section 211(1)(a) (they said 208)
  and the presumptive client's one to 211(1)(b) (they said "the proviso to section 211(1)", which is about a payment made by 31
  March); the section 234B answer speaks of advance tax against 90% of the assessed tax, which it now defines, where it spoke of
  "advance tax and TDS"; the section 234A answer names the rounded sum. The same citations were corrected on the advance-tax screen
  and in the sentence that closes the calendar's earlier instalments.
- **What ITR-1 and ITR-4 have no box for.** "A capital gain at all (beyond §112A long-term gains within the exemption, which go in
  Schedule 112A)" named a schedule those forms do not have: the Department's form takes a long-term gain under section 112A of up
  to ₹1,25,000 in a block of its own, and the stored rule 12 does not show that limb at all (asked for: POST-A-743, item 55). "ITR-1
  and ITR-4 are for income without one", of a loss of the year, was wrong for a house-property loss (above).
- **Tax collected at source** was cited to Chapter XVII-B; it is Chapter XVII-BB.

### Area 5

- **A loss carried to the following year** was cited to sections 71B, 72, 73 and 74 of the 1961 Act and "sections 110 to 112" of
  the 2025 Act; the speculation loss is the 2025 Act's section 113, so the range is 110 to 113.
- **The refusal of an income the section 234C proviso does not name** listed capital gains, winnings and dividend. Clause (c) of the
  proviso is business or profession income arising under that head for the first time, which the working has always taken.

### Area 6

- **House rent allowance: what "salary" is.** The hint said Rule 2A reads salary as basic plus dearness allowance. Rule 2A takes the
  word from rule 2(h) of Part A of the Fourth Schedule, which counts dearness allowance only "if the terms of employment so provide".
- **Unused basic exemption against a capital gain** was said to be a resident individual's. The provisos to ss.111A(1), 112(1)(a) and
  112A(2) each say "an individual or a Hindu undivided family, being a resident"; the box is shown for a HUF too.
- **What the new regime leaves of Chapter VI-A.** The screen said s.115BAC(2) leaves s.80CCD(2) and withdraws the rest. It leaves
  three: s.80CCD(2), s.80CCH(2) and s.80JJAA.
- **A company's 25% rate** was said to need a turnover "under" ₹400 crore. Paragraph E says "does not exceed", so ₹400 crore exactly
  has it (the working has always compared that way).
- **The reinvestment panel's note** still said every figure on it was "written from knowledge and has not been read against the Act
  itself". Sections 54, 54B, 54EC and 54F were read on 24-12-2026 and the 2025 Act's ss.82, 83, 85 and 86 on 25-12-2026, so the note
  now states the limits and names the sections, and a test holds each to the Act's words.
- **ITR-4** was described as for ss.44AD and 44ADA. Rule 12(1)(ca) names s.44AE with them.
- **The section 234C proviso on the advance-tax screen** named three incomes; it now names first-time business income as well.

## What says it is unconfirmed

- In area 5, four sentences already say what is not settled and were left as they are: the two depreciation questions and the
  section 54F question above, in the services' own words, and the Form 26AS reader, which says it "has not yet been checked
  against a file downloaded from TRACES".
- **Whether a section 234B period that ends on the first of a month counts that day as a further month.** The section runs "from the
  1st day of April ... to the date of determination", for "every month or part of a month". The figure is unchanged (the day is
  counted) and the answer says the words do not settle it. Settled by: a practising CA's reading or a ruling.
- **Whether a client is the resident individual of sixty or more with no business income whom section 207(2) frees of advance tax.**
  Nothing recorded says; an individual's answer takes the client to be liable and says so.

- **Whether a person declaring under section 44AD was outside section 44AB before FY 2023-24.** The Finance Act 2017 (s.20, read
  25-12-2026 and stored) put that proviso in, for turnover up to ₹2 crore, and did not name s.44ADA. The Finance Acts of 2018, 2019
  (No. 2), 2020, 2021 and 2022 do not touch it. The Finance Act 2019 (7 of 2019) and the Taxation Laws Acts of 2019 to 2021 are not
  held, so the answer states the 2017 wording and does not apply it. Waiting on: those Acts, or section 44AB as it stood for
  AY 2020-21 to AY 2023-24 (POST-A-866).
- **How MSMED s.16 charges the days short of a monthly rest** (above; POST-A-865).
- In the new-employee deduction: which of the qualifying employees "increase the number", whether "per month" is read month by month,
  how far the nil rule for emoluments paid in cash reaches, the first-year proviso read with the exclusions, and whether a year under
  the 1961 Act carries into the three years of the 2025 Act. Each is put to the CA with both figures.
- In depreciation: what becomes of the carried half of additional depreciation when the block closes or its written-down value runs
  out. In the book schedules: whether an exchange difference in finance costs is interest, which row of ITR-3 and ITR-5 takes an
  intangible asset under development, and which row of ITR-6 takes a lease liability.

- **Whether section 54F reaches a gain charged under section 115BBH.** s.115BBH(1) charges a crypto gain "notwithstanding anything
  contained in any other provision of this Act" and (2)(a) allows no "deduction ... or allowance"; s.54F(1)(a) says the gain "shall not
  be charged under section 45". The working is given and the question is put to the CA. Settled by: a practising CA's reading or a ruling.
- The cost inflation index of a year not notified in this build, and the tax on a register entry of a year whose rates are not held.
- Whether depreciation carried forward survives a year taxed on a presumptive basis: the Act does not say.

- The rates of a year not held, or held and not read, in four answers. Settled by: that year's Finance Act (POST-A-721).
- A minimum tax credit from before 2026-27 for a company that has not taken the option, and how the 10% donation limit is shared
  between the 100% and 50% donations: the Act does not say.
- Whether s.167B's maximum rate displaces the special rates on an association's capital gains.
- **Whether s.58(4) also shuts out the deductions of Chapter VIII** (the 1961 Act's Chapter VI-A) for a presumptive client from tax year
  2026-27. Its words, "any ... deduction allowable under the provisions of this Act", can be read so; the deductions are still allowed
  and the answer names the amount. Settled by: the return form for tax year 2026-27, or a practising CA's reading (POST-A-861).

- In area 6, three sentences already say what is not settled and were left as they are: the filing page's notice that a form's
  field paths are not verified for a year, and the new-employee screen's "The Act leaves this open; the CA decides" (twice).

## Waiting on a document

- Area 2: the cost inflation index notifications of 2018-19 to 2021-22 (POST-A-743).
- Area 3: how the first proviso to section 44AB stood for FY 2019-20 to FY 2022-23 (POST-A-866).
- Area 5: Challan No. ITNS 280, for its minor heads (100 advance tax, 300 self-assessment tax, 400 tax on regular assessment),
  which a refusal on the self-assessment challan names. The major heads (0020 a company, 0021 anyone else) are in Protean's
  stored notes for deductors (POST-A-743, item 56).
- Area 6: the same challan, where the advance-tax screen heads its self-assessment block "Challan 280" (POST-A-743, item 56); and
  which Part of Form 26AS holds what, where the reconciliation screen names Parts C, D and F (a Form 26AS downloaded from the portal,
  POST-C-080, as in the TDS pass).
