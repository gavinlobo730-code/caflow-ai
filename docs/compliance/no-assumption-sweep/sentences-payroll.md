# Payroll: the rule sentences, checked one by one (POST-A-732)

Started 25-12-2026 (IST), after the income-tax pass (`sentences-income-tax.md`) closed. Made the same way, with the same four
columns (read "How it is made" in `sentences-tds.md`). The texts are the labour codes, schemes, notifications and Ministry and
EPFO answers under `sources/labour-codes/`, the two state Acts under `sources/state-professional-tax/`, SBI's page under
`sources/sbi/` and the income-tax Acts and Rules. The ESI sentences and the employee form were left on 24-12-2026 for the chat
that was changing them, and read on 26-12-2026 once the owner said they could be (areas 4 and 5).

## The tally

| Area | Sentences that state a rule | Right | Corrected | Says it is unconfirmed | Waiting on a document |
|---|---|---|---|---|---|
| 1. The payroll engine: gratuity, the wage definition, provident fund and its election, the pension age, the ECR and its order, bonus, perquisites, declarations, one-time earnings, arrears relief, leave encashment, the settlement, the salary statement and its annexure, professional tax and the welfare fund | 147 | 112 | 7 | 17 | 11 |
| 2. The payroll routes and services: the run and its release, the projection, the settlement, the bonus register's service, the ECR filing record, the salary challan that closes a month's deposit | 18 | 12 | 2 | 3 | 1 |
| 3. The payroll screens: the firm's payroll pages (the month, people, attendance and one-time earnings, declarations, the statutory summary, reports), the client's payroll workspace, the employee drawer's leaver, revision, loan, perquisite and arrears sections, the bonus register, the portal hand-off, the employee portal | 42 | 37 | 3 | 1 | 1 |
| 4. ESI: the contribution file, the mapped insured persons, the hand-off, the wage definition's ESI side, the disability relief and limit, the calendars, the run's one-off gap | 31 | 14 | 12 | 5 | 0 |
| 5. The employee form | 14 | 11 | 2 | 1 | 0 |
| **All** | **252** | **186** | **26** | **27** | **13** |

Area 1 read 319 strings of the engine. 148 state no rule (how to type a month or an amount, a count of days that does not add
up, a label, a fragment of the program, a statement of what the product did). 24 are ESI's and were left for area 4. Two sentences were
written new, to say what no text held settles (the house valuation of a year before 1 September 2023). Area 2 read 166 strings
of the routes and services; 147 state no rule (an audit line, a file name, a column list, a message about a month's format) and
one is ESI's. Area 3 read 237 strings of the screens; 170 state no rule, 20 are the employee form's and 5 are ESI's, read later as areas 4 and 5.
Two screen sentences corrected with area 1 (the gratuity note, the arrears hint) are counted there and not again.

## What was corrected

### Area 1

- **Relief on salary arrears: the reason given for holding it back was not the Act's** (`arrears.py`, the route's own note and
  the worksheet's hint). The sentence said "the proviso to §89, read with Rule 21AA, bars relief unless Form 10E has been filed
  on the e-filing portal BEFORE the return" and that a return without one "draws a §143(1) intimation disallowing the relief in
  full"; the engine's note said the proviso was inserted by the Finance Act 2021. The stored section 89 has one proviso, about
  voluntary retirement, and neither statement is in a text held. What the texts say: section 192(2A), the employee "may furnish"
  the prescribed particulars to the employer, "and thereupon" the employer computes the relief and takes it into account; Rule
  21AA names the form, Form No. 10E. From tax year 2026-27: section 157(1) of the 2025 Act, section 392(4)(a)(ii), and rule 73
  of the Income-tax Rules 2026, whose sub-rule (3) reads "To claim relief under section 157(1), the assessee shall furnish the
  particulars specified in Form No. 39 on or before the due date specified under section 263(1)(c)". The behaviour is unchanged
  (the relief is worked out and not applied until an acknowledgement is recorded); the sentence now gives the year's own
  reason, names Form No. 39 from 2026-27, and says that no text held states what follows where a return of an earlier year
  claims the relief with no form filed. No figure changed.
- **A house-property loss under the new regime** (`declarations.py`): cited to section 115BAC(2)(i); the bar on setting it
  against another head is sub-clause (ii)(b).
- **The two debits of payroll cost** (`department_cost.py`): cited to "Schedule III Division I Part II (a) and (b)". Salaries and
  wages, and contribution to provident and other funds, are items (i) and (ii) of paragraph 5(i)(a) of the general instructions
  to Part II.
- **What the Code's wages are, for gratuity** (`gratuity.py` and the statutory page): "everything paid except house rent
  allowance and travel concession" read as the Code's own list, and section 2(88) has nine more exclusions. It is the
  product's working on the monthly pay it records, and says so now.
- **What the Ministry said about incentives** (`one_time_earnings.py`): the answer of 30-12-2025 (question 3) names
  "Performance based incentives, Employee Stock Option Plans (ESOPs), variable part of the component or reimbursement-based
  payments"; the sentence said "one-time payments".
- **The house valuation of the year the Table changed** (`perquisites.py`): named "Notification 65/2023", which nobody had
  read. The stored rule's own footnote names the Income-tax (Eighteenth Amendment) Rules, 2023, with effect from 1 September
  2023, and the sentence names those.

### Area 2

- **The route's note on arrears relief** (`routers/payroll.py`): "Form 10E must be filed on the e-filing portal before the return";
  corrected with the engine's sentence, to the form the employee furnishes (Form No. 39 from tax year 2026-27).
- **Which establishments owe a bonus** (`bonus_register_service.py`): "The Act reaches an establishment employing twenty or more
  persons (§1(3))" named the 1965 Act's section for every year. Section 41(2) of the Code on Wages: "the provisions of this
  Chapter shall apply to such establishment in which twenty or more persons are employed or were employed on any day during an
  accounting year". The sentence names the Code, and the 1965 Act's section for the time before 21-11-2025.

### Area 3

- **Two notices said a chartered accountant must authorise or submit the returns** (the firm's payroll page and the statutory
  summary): "All statutory returns must be authorised by a qualified Chartered Accountant" and "PF and ESIC challans must be
  reviewed and submitted by a qualified Chartered Accountant". No text held makes a chartered accountant the person who must
  authorise an employer's PF, ESI or salary-TDS return or submit its challan. The notices keep "CA Review Required" and now say
  what the product does: nothing is sent or submitted from the screen.
- **The bonus a dismissal forfeits** (the leaver's section of the employee drawer): "§9 of the Bonus Act" named the repealed Act
  alone. Section 29 of the Code on Wages, with the 1965 Act's section for the time before 21-11-2025 (the rule POST-A-655 set for
  the server's bonus sentences).

### Area 4, ESI, and area 5, the employee form (26-12-2026)

Texts fetched for it from India Code and stored under `sources/labour-codes/`: the ESI Act 1948, the ESI (Central) Rules 1950
and the EPF Act 1952. The ESI (General) Regulations 1950 were already held.

- **The half-yearly ESI return was dated 11 May, and it is 12 May** (both payroll calendars, which built it in the browser).
  Regulation 26(1)(a): the return reaches ESIC "within 42 days of the termination of contribution period to which it relates";
  regulation 4 ends the periods on 30 September and 31 March, so 11 November and 12 May. The date is the engine's now and both
  calendars read it. In April and May the calendar had shown the return due in November and not the one due in May. The reports
  page also said "no regulation or ESIC notice held here says this half-yearly return is still owed, or on this date": the
  regulation says both. What no text says is whether ESIC still takes it now that each month is filed on its portal, and every
  row says that.
- **An employee's own ESI share on a very low wage, for a month before 8 May 2026** (`statutory.py`, the run). Section 42(1) of
  the ESI Act with rule 52 of the ESI (Central) Rules 1950: no employee's contribution where the average daily wage is at or
  below the prescribed figure, Rs 176 by ESIC's Contribution page (reviewed 04-04-2025). The run deducted 0.75%. Rule 2(1-B)
  takes the average for a monthly wage as the full month's wage divided by 26. The Social Security (Central) Rules 2026
  superseded those Rules on 8 May 2026 and hold no such exemption, so a later month is charged. Reaches nobody whose full
  month pays more than Rs 4,576.
- **Cover to the end of the contribution period** (the statutory page): it cited rule 50, which was superseded with the rest of
  the 1950 Rules on 8 May 2026. It rests now on the Ministry's FAQs of 25-10-2026, question 124.
- **What ESIC's portal does** (the hand-off's three warnings, the four sentences of the mapped-persons check and the reason-code
  sentence): stated as fact, and all of it is ESIC's filing manual, read once and not stored, its age unknown. Each names the
  manual now, as the template sentence already did. The manual is asked for as item (69).
- **The employee form**: gratuity reaches "every factory, mine, oilfield, plantation, port and railway company" and not
  factories alone beside shops (First Schedule to the Code); pension membership ends at 58 by paragraph 7(1) of the Employees'
  Pension Scheme 2026, with section 2(82) fixing the age.
- **Three sentences of area 1 that waited on section 2(b) of the EPF Act 1952** (item (60)) are read: two are right, and the
  arrears sentence now cites section 6 for dearness allowance, which section 2(b) leaves out of basic wages.

## What says it is unconfirmed

Seventeen sentences already say what no text settles, and stay: a wage that crosses Rs 21,000 inside a bonus year; which law
governs the bonus of 2025-26; the month a member turns 58, and a member born on 29 February; whether March's salary tax paid in
April was due on 30 April or the seventh; the form a joint option above the wage ceiling takes; the month a wage ceiling
changes in; the contribution rates of a year not held; the 1952 Scheme's administrative charge after the 2026 Scheme; the
Rs 15,000 ceiling as carried by S.O. 2702(E), from secondary reports; a state's professional tax slabs and due date, and its
welfare fund, where no notification is held; SBI's rates for a year not held; a year the rate registry does not hold, in
arrears relief.

Area 2: the rates a year's salary tax is withheld at where the year is not verified; one-off pay left out of wages for a bonus
month before 21-11-2025; whether March's salary tax paid in April was due on 30 April or the seventh (the challan side). Area 3:
the due dates of a state's professional tax.

**Written new on 25-12-2026.** The stored rule 3(1) is the Table substituted from 1 September 2023 (10%, 7.5% and 5% of salary
by the 2011 census; a leased house at the lower of the rent and 10%). The Table before it is not held, and the engine values an
earlier year at 15%, 10% and 7.5% by the 2001 census, and a leased house at 10%, from memory. A valuation of a year before
2024-25 now says that its rate was not read from a text held.

## Waiting on a document

Thirteen sentences rest on a text that is not stored. Asked for under POST-A-743 (the first five groups are area 1's eleven;
item (60) still asks for rule 3(1) of the 1962 Rules as it stood before 1 September 2023):

- **S.O. 5109(E) of 17-09-2026**, the Rs 25,000 wage ceiling (three sentences; item (34), read on 19-11-2026 and not stored).
- **Which certificates TRACES generates**, and Form 16 Part B (three sentences of the salary annexure; items (53) and (54)).
- **The notification fixing Rs 20,00,000 under section 10(10)(iii)** of the 1961 Act, the income-tax limit on gratuity outside
  the Gratuity Act (one sentence; item (57)).
- **CBDT Circular 04/2023**, on the regime an employee intimates to the employer (one sentence; item (58)).
- **EPFO's Unified Portal User Manual**, the Active Member List, the upload form's contribution rate and when the TRRN is issued
  (three sentences; read on 19-11-2026 and not stored; item (59)).
- **The Payment of Bonus Act 1965, section 2(21)**, what counted as salary or wage for a bonus year before 21-11-2025 (one
  sentence of area 2; item (61)).
- Area 3: the certificate files "downloaded from TRACES" (one sentence; items (53) and (54)).
