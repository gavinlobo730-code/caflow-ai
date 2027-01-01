# Worked examples the government published, and what they check

An engine and its test are usually written by the same hand, so both can hold the same misreading of a rule. A worked example printed by the
publisher of the rule cannot. This page lists every such example found in the texts stored under `sources/`, the test that holds an engine to it,
and the rules for which none was found. The tests are in `test_the_engines_give_the_figures_the_government_published.py` unless a row names
another file. (POST-C-012, 27-12-2026 IST.)

**A disagreement is a finding, never a changed expectation.** The first run found one: a house the employer takes on lease was valued at 10 per
cent. of salary for a year before 1 September 2023, where CBDT's own Example 5 takes 15. It is corrected. No payroll of such a year is on the live
database, and the figure is right for every year since.

## Held to a published example

| Rule | Where the example is printed | What it settles | Test |
|---|---|---|---|
| The order in which GST credit is used (section 49, rule 88A) | CBIC Circular 98/17/2019, paragraph 5, `gst-notifications/circular-98-17-2019-gst.txt` | integrated tax credit is used up first; nothing to pay in cash; 100 of credit left | `test_the_credit_pays_the_liability_as_circular_98_works_it` |
| Table 4 of GSTR-3B | CBIC Circular 170/02/2022, Annexure, `gst-notifications/circular-170-02-2022-gst.txt` | each row of 4(A), 4(B), 4(C) and 4(D), the credit from an input service distributor among them | `test_table_4_is_filled_as_circular_170_fills_it` |
| What a distributor has to share, where one tax comes back below nil (FORM GSTR-6, Table 4) | GSTN's answers, question 18, and its manual, `gstn-faqs/gstr-6-faqs.txt` and `gstn-faqs/gstr-6-manual.txt` | Rs 21,600 and Rs 5,10,600: the heads are added together, a negative one too | in `test_an_input_service_distributor_shares_credit_as_rule_39_says.py` |
| Useful life left in capital goods (rule 44(1)(b)) | the rule's own illustration, `gst-notifications/cgst-rules-consolidated-to-2022-12-26-part-1.txt` | a part month is ignored in what is left | `test_four_years_six_months_and_fifteen_days_leave_five_months` |
| Cash flow statement (AS 3) | Illustration I, `accounting-standards/as-3-15-18-23-from-the-2021-rules.txt` | operating 1,870, investing 30, financing (1,150), tax paid 860, the exchange difference apart, from the ledger entries of that year | `test_the_cash_flow_statement_is_the_standards_own` |
| Group accounts (AS 21): goodwill or capital reserve, the minority interest, a loss beyond it, preference shares held outside, a whole balance sheet, a profit still in stock, the statement of profit and loss | The Institute's study material, Advanced Accounting, chapter 10 unit 1, Illustrations 1, 2, 4, 8, 13, 14 and 15 (cited, not stored: `icai/README.md`) | seven illustrations, all as the Institute works them; the revaluation of Illustration 13 is made in the subsidiary's own statement first | in `test_a_group_is_added_up_as_the_institutes_examples_are.py` |
| An associate by the equity method (AS 23): goodwill, a dividend, losses beyond what it cost, more shares bought in the year | The same study material, chapter 10 unit 2, Illustrations 1 and 2 and its case of 25 and then 5 per cent. (cited, not stored) | three, all as the Institute works them | in the same file |
| A jointly controlled company at the client's share of every line (AS 27) | The same study material, chapter 10 unit 3, Illustration 4 (cited, not stored) | both venturers' balance sheets | in the same file |
| An integral foreign operation (AS 11, paragraphs 21 to 23) | The same, chapter 15, question 17 and Illustration 15 | a branch in Washington: a loss of Rs 47,000 on exchange and a profit of Rs 4,90,240; a branch of a New York office: a loss of $2,000 and a profit of $17,500 | in `test_a_group_is_added_up_as_the_institutes_examples_are.py` |
| Earnings per share after a bonus issue (AS 20) | Illustration III, `accounting-standards/as-20-from-the-2021-rules.txt` | Re 1.00, and Re 0.30 for the year before restated | `test_a_bonus_issue_restates_the_year_before_as_illustration_iii_does` |
| Earnings per share after a rights issue (AS 20) | Illustration IV | Rs 2.20, 2.10 and 2.55 | `test_a_rights_issue_is_illustration_ivs_three_figures` |
| Diluted earnings per share (AS 20) | Illustrations V, VI and VII | Rs 1.81, 2.29 and 3.06 | `test_the_diluted_figure_is_the_standards` |
| Shares that would raise the figure are ignored (AS 20) | Illustration VII | the preference shares are anti-dilutive | `test_the_preference_shares_of_illustration_vii_are_found_anti_dilutive` |
| House rent allowance (section 10(13A), rule 2A) | CBDT Circular 17/2014, Examples 4 and 6, `income-tax/cbdt-circular-17-2014-salary-tds.txt` | Rs 89,000 and Rs 70,000 exempt | `test_the_rent_allowance_exempt_is_the_circulars` |
| A house the employer leases (rule 3(1), before 01-09-2023) | the same circular, Example 5 | 15 per cent. of ten months' salary, less the rent recovered | `test_a_leased_flat_is_valued_as_example_5_values_it` |
| Income tax on a salary under the old regime: the three age slabs, the section 87A rebate, surcharge at 10 and 15 per cent. and the cess | CBDT Circular 24/2022, Annexure I, Examples 1, 5, 7 and 8, `income-tax/cbdt-circular-24-2022-salary-tds.txt` | twelve salaries from Rs 2,50,000 to Rs 1,10,50,000, each asked of every year held (the circular is for 2022-23; the old regime's figures have not moved since) | `test_the_tax_on_a_salary_is_the_circulars` |
| The whole computation of a salary: rent allowance, a home loan's interest, section 80C and the rebate | the same circular, Examples 4 and 9 | Rs 15,288 on Rs 5,11,000; nil on Rs 3,30,600 | `test_the_circulars_salary_with_rent_allowance_and_a_home_loan` |
| The new regime's slabs and its rebate up to the limit | the Finance Minister's speech of 01-02-2025, annexure, `income-tax/budget-speech-2025-26-annexure-personal-tax.txt` | nine incomes from Rs 8,00,000 to Rs 50,00,000, at the rates of 2024-25 and of 2025-26 | `test_the_new_regimes_tax_is_the_budget_speechs` |
| Provident fund shares from October 2026 | EPFO's answers, question 13, `labour-codes/epfo-faqs-wage-ceiling-25000-2026-09.txt` | five columns at Rs 10,000, 20,000, 25,000 and 35,000 | `test_the_provident_fund_shares_are_epfos_table` |
| Provident fund for September 2026, in two parts | the same answers, questions 7 to 9 | 16 days at one limit and 14 at the other | in `test_pf_follows_the_notified_wage_ceiling_by_wage_month.py` |
| Wages under the labour codes (the one-half test) | the Labour Ministry's answers of 25-10-2026, question 9, `labour-codes/mole-compilation-of-faqs-four-labour-codes-and-central-rules-2026-10-25.txt` | Rs 10,000 added back, wages Rs 30,000 | `test_ten_thousand_is_added_back_to_wages_as_the_ministry_works_it` |
| Which Act governs a TDS deduction; the deposit for March | the Income Tax Department's answers, `income-tax/efiling-tds-compliance-faqs.txt` | the earlier of credit and payment; 30 April; 1.5 per cent. a month from the deduction | `test_the_departments_answers_on_the_change_of_act_and_on_march` |
| Maharashtra's professional tax return | rule 11(3), Illustration, `state-professional-tax/maharashtra-pt-rules-1975-india-code.txt` | April's salary is on May's return | `test_aprils_salary_is_on_the_return_for_may` |

## Published, and nothing here to hold to it

- **The 20, 10 and 5 per cent. limits on credit a supplier had not reported** (CBIC Circulars 123/42/2019 and 142/12/2020,
  `gst-notifications/circular-123-42-2019-gst.txt` and `gst-notifications/circular-142-12-2020-gst.txt`): the limits ended on 1 January 2022, and
  this product asks each document whether it was reported. It does not work out a month before that date by the old limits.
- **Compensation cess on the retail price** (Notification 2/2023-Compensation Cess (Rate), `gst-notifications/02-2023-compensation-cess-rate.txt`,
  0.32 of a retail price of Rs 10 is Rs 3.20 a pouch): the rate is typed on the line here, as an amount for each unit, and is not worked out from
  a retail price.
- **The weighted average number of shares** (AS 20, Illustrations I and II): the CA states it, and it is never worked out from the ledger.
- **A hotel stay (24 per cent. of salary) and furniture (10 per cent. of its cost)** (CBDT Circular 17/2014, Example 5): neither perquisite is
  valued here.
- **Tax, cess, surcharge and rebate in the eight examples of CBDT Circular 17/2014**: they are at the rates of 2014-15, a year the product holds
  no rates for.
- **Example 2 of the same circular** deducts the Rs 60,000 paid for a dependant with a disability; section 80DD, and the circular's own paragraph 5.5.5,
  give Rs 75,000 whatever was spent, and that is what the product gives. The tax is nil on either.
- **30 per cent. of a sum paid without deducting tax** (the Income Tax Department's answers, question 17): the CA enters the disallowance.
- **The Labour Ministry's first answers (30-12-2025), question 7**, count Rs 16,000 of gratuity and retrenchment compensation in all remuneration,
  which lifts the half and leaves Rs 2,000 to add back. A month's payroll here carries no gratuity, so its total never has one. The Ministry's
  later compilation gives the example without it, and that is the one above.
- **The arm's length range** (income-tax rule 10CA): transfer pricing is not worked out here.

## Rules with no published example

Each of these was looked for in the texts stored here and none was found. Nothing outside this repository has checked these engines: they rest on
the reading of the rule's words, which the `no-assumption-sweep/` pages record.

| Rule | What was looked at |
|---|---|
| In the new regime: the slabs of 2023-24, the rebate's marginal relief (just above Rs 7 lakh or Rs 12 lakh) and surcharge; in the old regime: surcharge above Rs 2 crore; marginal relief on surcharge in both | the Finance Acts and section 87A; the Department's ITR-2 workbooks show how they fill the rebate and give no example. CBDT Circular 24/2022 works the old regime only and Circular 3/2025 works nothing. Newspapers print an example of marginal relief from CBDT's answers on the Budget of 2025 (Rs 12,10,000 pays Rs 10,000, as this engine has it); the Department's own paper was not found |
| Capital gains, indexed cost and the two rates of 2024-25 | the Act, the index notifications |
| Minimum alternate tax and alternate minimum tax | sections 115JB and 115JC |
| Presumptive income (sections 44AD, 44ADA, 44AE) and the audit limits (section 44AB) | the sections and the Finance Acts |
| Interest under sections 234A, 234B and 234C | the sections, rule 119A |
| Set-off and carry forward of losses | the Act |
| Depreciation under the Income-tax Rules and additional depreciation | Appendix I (its one example is of extra shift working, which is not worked out) |
| TDS rates, yearly limits and the tax on a payment to a non-resident | the sections, the Finance Acts, the treaties |
| Late fee and interest on a GST return (sections 47 and 50(1)) | the notifications, the portal's manuals |
| Common credit under rules 42 and 43, and the reversal under rule 37 | the CGST Rules, Circular 170/02/2022 (it states the amounts and not how they come) |
| Composition tax and Form GSTR-4 | the rules and the portal's manuals |
| How long an e-way bill is valid | rule 138(10) |
| Stock valued at cost (AS 2), foreign exchange (AS 11) on a document and at a year end | the standards |
| A group's cash flow statement (AS 3, paragraphs 20, 25 to 27 and 36 to 42; AS 21, paragraph 6) | the standards; the Institute's chapters on AS 21, AS 23 and AS 27, which work none |
| Some of a subsidiary's shares sold while control goes on | AS 21 has no words for it; the part sold is treated as paragraph 22 treats the whole, and the statements say so |
| A non-integral foreign operation: the translation reserve and goodwill at the closing rate (AS 11, paragraphs 24 to 32) | the standard; the Institute's chapters on AS 11, AS 21 and foreign branches, which state the rule and work no case of it |
| Ageing of receivables and payables (Schedule III) | the Schedule |
| Depreciation under Schedule II of the Companies Act | the Schedule |
| Gratuity, statutory bonus and leave encashment | the Codes, the central rules, the Labour Ministry's answers |
| Employees' State Insurance contributions | the regulations, ESIC's pages |
| Professional tax slabs of Maharashtra, Karnataka and West Bengal | the schedules |
