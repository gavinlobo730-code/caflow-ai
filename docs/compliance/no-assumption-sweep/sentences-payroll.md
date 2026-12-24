# Payroll: the rule sentences, checked one by one (POST-A-732)

Started 25-12-2026 (IST), after the income-tax pass (`sentences-income-tax.md`) closed. Made the same way, with the same four
columns (read "How it is made" in `sentences-tds.md`). The texts are the labour codes, schemes, notifications and Ministry and
EPFO answers under `sources/labour-codes/`, the two state Acts under `sources/state-professional-tax/`, SBI's page under
`sources/sbi/` and the income-tax Acts and Rules. **The ESI sentences and the employee form are not read here**: the owner set
them aside on 24-12-2026 for the chat that was changing them, and they are listed as left, not as right.

## The tally

| Area | Sentences that state a rule | Right | Corrected | Says it is unconfirmed | Waiting on a document |
|---|---|---|---|---|---|
| 1. The payroll engine: gratuity, the wage definition, provident fund and its election, the pension age, the ECR and its order, bonus, perquisites, declarations, one-time earnings, arrears relief, leave encashment, the settlement, the salary statement and its annexure, professional tax and the welfare fund | 147 | 110 | 6 | 17 | 14 |
| **So far** | **147** | **110** | **6** | **17** | **14** |

Area 1 read 319 strings of the engine. 148 state no rule (how to type a month or an amount, a count of days that does not add
up, a label, a fragment of the program, a statement of what the product did). 24 are ESI's and were left. Two sentences were
written new, to say what no text held settles (the house valuation of a year before 1 September 2023).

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

## What says it is unconfirmed

Seventeen sentences already say what no text settles, and stay: a wage that crosses Rs 21,000 inside a bonus year; which law
governs the bonus of 2025-26; the month a member turns 58, and a member born on 29 February; whether March's salary tax paid in
April was due on 30 April or the seventh; the form a joint option above the wage ceiling takes; the month a wage ceiling
changes in; the contribution rates of a year not held; the 1952 Scheme's administrative charge after the 2026 Scheme; the
Rs 15,000 ceiling as carried by S.O. 2702(E), from secondary reports; a state's professional tax slabs and due date, and its
welfare fund, where no notification is held; SBI's rates for a year not held; a year the rate registry does not hold, in
arrears relief.

**Written new on 25-12-2026.** The stored rule 3(1) is the Table substituted from 1 September 2023 (10%, 7.5% and 5% of salary
by the 2011 census; a leased house at the lower of the rent and 10%). The Table before it is not held, and the engine values an
earlier year at 15%, 10% and 7.5% by the 2001 census, and a leased house at 10%, from memory. A valuation of a year before
2024-25 now says that its rate was not read from a text held.

## Waiting on a document

Fourteen sentences rest on a text that is not stored. Asked for under POST-A-743:

- **S.O. 5109(E) of 17-09-2026**, the Rs 25,000 wage ceiling (three sentences; item (34), read on 19-11-2026 and not stored).
- **Which certificates TRACES generates**, and Form 16 Part B (three sentences of the salary annexure; items (53) and (54)).
- **The notification fixing Rs 20,00,000 under section 10(10)(iii)** of the 1961 Act, the income-tax limit on gratuity outside
  the Gratuity Act (one sentence; item (57)).
- **CBDT Circular 04/2023**, on the regime an employee intimates to the employer (one sentence; item (58)).
- **EPFO's Unified Portal User Manual**, the Active Member List, the upload form's contribution rate and when the TRRN is issued
  (three sentences; read on 19-11-2026 and not stored; item (59)).
- **The Employees' Provident Funds and Miscellaneous Provisions Act 1952, section 2(b)**, for a one-time payment of a month
  before 21-11-2025 (three sentences; item (60)). The same item asks for rule 3(1) of the 1962 Rules as it stood before
  1 September 2023.

## Left, by the owner's instruction

Twenty-four ESI sentences of the engine (the contribution file, the mapped insured persons, the disability exemption, the
portal's rounding, ESI wages before the Code) were not read.
