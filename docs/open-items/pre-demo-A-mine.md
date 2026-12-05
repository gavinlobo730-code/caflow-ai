# Before the demo — Mine (Claude can do these with no one's help; a line that waits on the owner is in the B file)

This file holds ONLY what Claude can do with no one's help. A line that waits on the owner is in `pre-demo-B-ours.md` under its last heading, still carrying its `PRE-A` id.

IDs `PRE-A-NNN` are stable: never renumber; add new items at the next free number; delete an item in the same commit that closes it (then `python3 scripts/open_items_counts.py`, and remove the ID from any list in `README.md` and `decisions-and-strategy.md`). Read `README.md` first for the conventions (priority, effort, UNSURE, id namespaces).

## Demo and onboarding
- **PRE-B-004** · `demo-and-onboarding` · normal · hours · decided — **Decide which known gaps the demo fixes, shows or avoids.** READY TO BUILD 05-12-2026: the build was decided on 30-11-2026 and what it waited on arrived on 05-12-2026 (kept in docs/compliance/sources/, see its README), namely this year's Finance Act, which only the owner can fetch (weekend list, row 1). DECIDED BY THE OWNER 30-11-2026 (in chat, afternoon): the practising CA attending the demo is in Maharashtra, whose professional tax is already worked out. The FY 2026-27 rates are read from this year's Finance Act and updated because it is the right thing to do, not because of the demo (POST-C-072); until then the owner says in the demo that this year's rates are being checked. The law-required partial findings below are built under the owner's rule of 30-11-2026. Four things, decided together. (1) Verification D, first-hour gaps (docs/plan/2026-09-16-the-redesign-plan-revised.md section 9D). Each is correct behaviour and a poor first impression; decide per item: fix before the demo, or show and explain. (a) Payroll in the many professional-tax states not modelled reports a gap (statutory_gaps) instead of deducting: only Maharashtra, Tamil Nadu, Karnataka and West Bengal are modelled and LWF is modelled for no state. (b) s.89 relief does not work for arrears before FY 2025-26 (the rate registries hold only 2025-26 and 2026-27). (c) Nothing files, and the filing demo is honest about it, but a CA may read 'cannot file' as 'not finished'. The s.194I(a) and s.194J(a) gaps were on this list and are closed by TDS-22. The demo employees are in Mumbai (Maharashtra is modelled), so (a) will not show on the seeded firm. (2) Ask the demo CAs which states their payroll staff are in (D7 / question 2b, never answered): how many CAs are testing and whether the test is on the seeded data (Sharma & Associates, Mumbai). If any tester is outside the four states, name the state so its notification can be read (a human step, .gov.in is blocked in Claude's environment) and the table added or recorded before they see it. (3) Close or defer Track 1's remaining partial findings (THE-PLAN Track 4 gate 1: 'Every track above closed or explicitly deferred by you'; a precondition for booking the verification session): PAY-27 (partial: payslip email deferred and each bank's own file format), IT-11 (partial: 36 of 44 Form 3CD clauses manual-only), FA-11 (partial) and TDS-16 (open: blocked on the NSDL file layout). GST-25 has since been built (#622-#624); gate 1 also names section B's tax benchmarking (blocked, docs/plan/STUCK.md section 1). Per finding: 'defer past the demo' or 'build first'. Claude recommends deferring all four: none blocks a CA reading the product and each is named as a gap in the product. (4) Screens and claims to avoid or explain live. These are the known limits of items moved to post-demo; for each, choose 'avoid' or 'explain': anything dated FY 2026-27 (every income-tax, TDS and payroll-withholding figure and the assistant's statutory brief say 'carried forward / unverified', and every FY 2026-27 payroll run carries a statutory gap that needs a typed reason to finalise, by design; the seeded books are FY 2025-26, which is verified, so keep the demo on them); the PF wage base on payroll months ending on or after 21-11-2025 (the Code on Social Security s.2(88) reading, 50% cap with the excess deemed wages, is corroborated from secondary sources only; a CA computing on basic plus DA will see different figures, e.g. Rs 10,000 basic plus Rs 18,000 HRA gives wages 14,000 and employee PF 1,680 against 1,200, so say it is unverified); the ECR file (EPFO's own manual, read on 19-11-2026, gives Rs 1,800 / 1,250 / 550 for a Rs 15,000 wage and the product writes Rs 2,350 / 1,250 / 1,100, so its contribution columns are wrong until POST-A-517 is built: do not present it as portal-ready, its filing walk-through follows the order before the revamp until POST-A-518, and its PF ceilings are Rs 15,000 where the 2026 schemes follow the notified Rs 25,000 until POST-A-516); importing a real AIS (its key names were never checked against a real portal download); uploading a CA's real 26AS (the parser reads tab- or pipe-separated text only, has never run on a real TRACES file, which is caret-delimited in a password zip, and Form 168 is unsupported: a file pasted from a PDF is refused with a sentence naming the skipped lines, honest but a dead end); /practice/profitability on seeded data (no longer a thing to avoid since 12-11-2026: revenue is the fee before GST on issued invoices, a client with time and no invoice is listed, cost is the seeded member's cost rate times the hours, and the screen opens FY 2025-26; it has not been walked on the live deployment, and the seeded hours are not billable so realization reads a dash that says why); saying the GSTR-1 or GSTR-3B JSON has been accepted by the GSTN offline tool (the tests cite Returns Offline Tool V3.2.4 but no accepted-upload record exists); and the IMS, DSC and MCA-signatory sentences in the filing walk-throughs (being qualified by the two copy items; the underlying readings are post-demo). _When: Decide before the verification session so the demo script knows what to avoid or explain; gate 1 of THE-PLAN Track 4 is also a precondition for booking that session. The avoid-list below carries the known limits of items moved to post-demo._ — _Sources:_ docs/plan/2026-09-16-the-redesign-plan-revised.md - section 9D; docs/plan/THE-PLAN.md - Track 4 gate 1; Track 1 section C; docs/plan/2026-09-13-questions-for-the-owner.md section 2b — _Refs:_ Track4, PAY-27, IT-11, FA-11, TDS-16, Track4-gate1, 2b, D7


## Platform, operations, CI and deploy


## AI


## GST returns


## Income tax and ITR


## Sales and purchase documents


## Banking


## Filing, integrations and registrations


## Screens and ease of use

## Decided by the owner, ready to build (ids born `PRE-B`, moved here on 30 November 2026)

These were lettered B, waiting for the owner's decision. The owner decided on 29 or 30 November 2026 to build them, and each needs nothing more from anyone, so they sit here. The id keeps the letter it was born with because ids are never renumbered. Each line says READY TO BUILD after its title.

