# After the demo — Mine (Claude can do these with no one's help; a line that waits on the owner is in the B file)

This file holds ONLY what Claude can do with no one's help. A line that waits on the owner for a document, a reading or a decision, or needs a live session, is in `post-demo-B-ours.md` under its last heading, still carrying its `POST-A` id; an item that needs the owner moves there, with its id, the day that becomes true.

IDs `POST-A-NNN` are stable: never renumber; add new items at the next free number; delete an item in the same commit that closes it (then `python3 scripts/open_items_counts.py`, and remove the ID from any list in `README.md` and `decisions-and-strategy.md`). Read `README.md` first for the conventions (priority, effort, UNSURE, id namespaces).

## Demo and onboarding


## Security, access and RLS


## Platform, operations, CI and deploy


## AI


## GST returns

## GST e-invoice and e-way bill

## Income tax and ITR

## TDS and TCS



## Payroll and its statutory returns


## Accounting, ledger and reporting
- **POST-B-191** · `accounting-gl-reporting` · low · months · decided — **Decide whether to build multi-currency Capability B (translation, consolidation).** RECEIVED 14-12-2026 (IST): AS 11 (paragraphs 17 to 32, foreign operations) and AS 21, read from ICAI's Compendium of Accounting Standards (as on 1 July 2019), cited in docs/compliance/sources/icai/README.md and not reproduced (ICAI's copyright, a public repository); nothing else is needed, so the build is Claude's alone. WAS WAITING ON: the accounting standards' own text on translation and consolidation. DECIDED BY THE OWNER 30-11-2026 (in chat): build both, translation and consolidation, after the commoner items; the accounting standards are read from their text first. Multi-currency is Capability A only: INR-functional books transacting in foreign currency (Phases 1-5, migrations 146-150). Capability B (presentation-currency translation where functional is not presentation, FCTR/OCI in equity, and consolidation) was deliberately deferred as a separate track; domain/currency/policy.py (lines ~53-56) refuses a non-INR functional currency, PUT /api/currencies/policy refuses to turn such a client ON (ACC-19), and there is no reporting_currency on the client. A client keeping books in a foreign functional currency cannot use multi-currency at all. DECISION QUESTION: is that client segment in scope? Options: build, or retire the plan and keep the refusal. Recommendation: do nothing until a real client reports a non-INR functional currency; then scope it as its own track. — _Sources:_ /home/user/caflow-ai/CLAUDE.md lines 4573-4594 (ACC-19); docs/architecture/06-multi-currency-phase0.md 'Scope decision', Roadmap 'Future'; docs/architecture/06e-multi-currency-phase5-implementation.md 'Known limitations'; docs/releases/2026-07-01-multi-currency-phases-1-5.md ('Multi-Currency (Capability A) Phases 1-5'); docs/architecture/06-multi-currency-phase0.md; 06e-multi-currency-phase5-implementation.md (+1 more) — _Refs:_ ACC-19

## Sales and purchase documents

## Inventory and fixed assets

## Banking

## Filing, integrations and registrations


## Marketing, commercial and legal

## Screens and ease of use


## Schema, data and migrations

## Dependencies


## Documentation hygiene


## Other


## Decided by the owner, ready to build (ids born `POST-B`, moved here on 30 November 2026)

These were lettered B, waiting for the owner's decision. The owner decided on 29 or 30 November 2026 to build them, and each needs nothing more from anyone, so they sit here. The id keeps the letter it was born with because ids are never renumbered. Each line says READY TO BUILD after its title.

