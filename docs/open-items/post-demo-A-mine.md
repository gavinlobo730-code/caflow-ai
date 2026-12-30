# After the demo — Mine (Claude can do these with no one's help; a line that waits on the owner is in the B file)

This file holds ONLY what Claude can do with no one's help. A line that waits on the owner for a document, a reading or a decision, or needs a live session, is in `post-demo-B-ours.md` under its last heading, still carrying its `POST-A` id; an item that needs the owner moves there, with its id, the day that becomes true.

IDs `POST-A-NNN` are stable: never renumber; add new items at the next free number; delete an item in the same commit that closes it (then `python3 scripts/open_items_counts.py`, and remove the ID from any list in `README.md` and `decisions-and-strategy.md`). Read `README.md` first for the conventions (priority, effort, UNSURE, id namespaces).

## Demo and onboarding


## Security, access and RLS


## Platform, operations, CI and deploy

- **POST-A-032** · `platform-ops-ci-deploy` · low · weeks — **Enforce domain/services/routers layering with an import contract.** DONE 28-11-2026 (the contract; tests only, no product code, no migration): `tests/test_the_layers_import_downward_only.py` reads every module of `domain/`, `services/` and `routers/` and forbids four things: domain importing services, domain importing routers, services importing routers and a router importing another router. It counts each import statement once wherever it sits (a lazy import inside a function is how an upward import hides) and resolves a relative import against the importer's own package. Today's exceptions are `tests/fixtures/upward_imports.txt`, 69 (importer, imported module) pairs (70 when written; one left the same day with dead code) with the number of statements, exact in both directions: a new upward import fails until it is written there, and a line whose import has gone fails until it is taken off. Measured on 28-11-2026: 21 pairs (40 statements in 15 files) of domain importing services (`domain/inventory_service.py` 15 statements, `domain/compliance_record_service.py` 11), 12 (18 statements in 10 files) of services importing routers (a document-creation function that lives in the router: billing, recurring invoices, recurring purchase bills, collections, late interest, time billing, book-to-tax, Form 3CD, the filing season) and 37 (48 statements in 22 files) of a router importing another router. LEFT: take the lines off by moving each function down into the layer that should own it (many are services living in `domain/`, or services reaching a router's mock stores); decide where `core/`, `repositories/` and `models/` sit in the order, and add them to the contract. To build: start with the 12 service-to-router imports, which are one function each. READ 29-11-2026, NOTHING MOVED, and the advice above is only half right: the pairs that reach the sales-invoice and purchase-bill routers (12 statements in six services) are two different things. Seven of the statements take the in-memory MOCK STORES (`MOCK_SALES_INVOICES`, `MOCK_PURCHASE_BILLS`, which billing, collections, recurring invoices and recurring bills read in mock mode), and the other five CALL THE ROUTE FUNCTION ITSELF as a function (`create_invoice` from billing, late interest, recurring invoices and time billing; `create_purchase_bill` from recurring bills), which is the 627-line invoice-creation core behind a route; 113 test files name `routers.sales_invoices`, so moving it down is a day or more and belongs with the function-splitting item (POST-A-031), not an hour. THE CHEAPEST BLOCK IS ANOTHER ONE: five of the domain-to-services pairs are `services.compliance_engine` (the data-protection retention rule, the correction window, the credit-note window, the GSTR-3B computer and the regime election). The engine is 488 lines of date arithmetic that imports only `models.compliance` and `core.ist_clock`, so it can live in `domain/`; but one test patches `itr_due_date` on the services module (a copy, or a shim that does not share the module object, would stop that patch reaching the code), one test reads its source by file name, CLAUDE.md names it eight times as the single source of every due date, and 34 modules and 23 test files import it by its present name. So it is a theme of its own: move it down, keep the old name pointing at the SAME module object, and move the path-naming test and the prose in the same change. DONE 29-11-2026 (no behaviour change, no migration): the engine is `domain/compliance_engine.py`; `services/compliance_engine` is a three-line alias that makes the old import name the SAME module object (a test proves a patch through either name reaches the code), the five domain modules import it from `domain`, five pairs left the upward-import list (69 to 64), and the path-naming test, CLAUDE.md and five live documents name the new home. Next by the same reading: the 12 service-to-router statements wait on POST-A-031 (the invoice-creation core), and `domain/inventory_service.py` and `domain/compliance_record_service.py` (26 statements) are services living in `domain/`. — _Sources:_ engineering-06 Enforce the layering rule with an import-linter contract and fix the upward imports — _Refs:_ rm/engineering-06
- **POST-A-039** · `platform-ops-ci-deploy` · low · months — **Move business logic out of the routers into services, payroll first.** Routers are the real service layer: routers/payroll.py is 8,330 lines (83 endpoints; _compute_slip, _compute_and_store_slips and compute_tds_projection live there and routers/portal_employee.py imports from it) and there are about 980 direct .table( calls in routers against about 964 in services. Other routers over 1,500 lines: sales_invoices 2,852, banking 2,808, income_tax 2,667, purchase_bills 2,602. Extract payroll's slip engine, run builder and TDS projection into services/payroll_* leaving thin parse-authorise-call-respond handlers, then do the same for sales_invoices, banking, income_tax, purchase_bills and gst_workspace, characterisation-test first (these paths are pinned by guard tests that name locations). Verify: routers/payroll.py under about 1,500 lines with no .table( call and byte-identical slip output on the existing fixtures and parity tests. — _Sources:_ engineering-07 Move business logic out of the routers into services, payroll first — _Refs:_ rm/engineering-07
- **POST-A-043** · `platform-ops-ci-deploy` · low · months — **Remove the parallel in-memory mock implementation from production handlers.** Handlers branch on `_USE_MOCK = not os.environ.get('SUPABASE_URL')` and carry a second implementation over MOCK_* dicts: 394 _USE_MOCK references in 48 router files and 924 across non-test Python at HEAD, so the fast suite exercises different code from production (the reorder report and hub tiles never ran against a database, and SALES-31's two branches read different fields). Replace with one data-access seam (repositories) and test doubles that live only in tests (see the faithful-test-double item); the local no-database demo could become a real local Postgres plus apps/api/scripts/seed_demo_firm.py. A misconfigured deploy already fails closed. Verify: grep -rw _USE_MOCK apps/api/routers returns nothing and uvicorn with no SUPABASE_URL and APP_ENV=production refuses requests. — _Sources:_ engineering-09 Remove the parallel in-memory mock implementation from production handlers — _Refs:_ rm/engineering-09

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

- **POST-A-162** · `frontend-ux` · low · months — **Work down the 218 mounted endpoints that reach no screen.** tests/test_every_mounted_endpoint_has_a_way_in.py is a ratchet: a per-prefix budget and TOTAL_BUDGET (218 as of 01-10-2026, down from 221 when three fake AI routes were deleted and 239 on 16-09-2026) that may only fall. Each unreached endpoint needs a screen wired or the route deleted; several are false positives no static scan can clear (a path suffix built from a variable). It found a real one on day one (fixed-assets register-integrity reached no screen). Rule: a figure the computer gets right and no screen shows is not a fixed bug. — _Sources:_ docs/audits/OPEN-QUESTIONS.md D3 (budget re-read 02-10-2026) — _Refs:_ D3

## Schema, data and migrations

## Dependencies

- **POST-A-213** · `dependencies` · low · weeks — **Plan the held-back major migrations: Next 16, Tailwind 4, TypeScript 6, Sentry 11.** Decided on 8 Oct 2026 (the owner approved the recommendation in POST-B-317, now closed): the Dependabot pull requests for these majors were closed and .github/dependabot.yml now ignores a major version of next, eslint-config-next, tailwindcss, typescript and @sentry/nextjs in apps/web and apps/marketing, so they stop returning until somebody plans them. Each is a real migration: Next 16 and Tailwind 4 fail the Cloudflare Pages build as they stand, and the redirect and _headers generation and the static export are Next-sensitive; TypeScript 6 changes the compiler; Sentry 11 changes the browser reporter that lib/monitoring wraps. Take each as its own pull request, driven through the smoke walk and the axe scan, and delete its ignore entry in the same change. Revisit after the 1 November demo, with the November sweep. _When: After the demo; no feature needs any of them._ — _Sources:_ owner's approval, 8 Oct 2026; former POST-B-317 — _Refs:_ POST-A-171, POST-A-172, POST-A-174

## Documentation hygiene


## Other


## Decided by the owner, ready to build (ids born `POST-B`, moved here on 30 November 2026)

These were lettered B, waiting for the owner's decision. The owner decided on 29 or 30 November 2026 to build them, and each needs nothing more from anyone, so they sit here. The id keeps the letter it was born with because ids are never renumbered. Each line says READY TO BUILD after its title.

- **POST-B-282** · `frontend-ux` · low · months — **Decide the interface-language posture: D8 extraction or regional languages.** READY TO BUILD (sorted 30-11-2026): the owner has decided and nothing more is needed from anyone. DECIDED BY THE OWNER 30-11-2026 (in chat): prepare only: every screen's wording collected in one place so translation is easy later; nothing is translated yet (a translator is a money item when it comes). DECISION: what to do about i18n. D8 is locked as 'extract strings, translate nothing' and lists translating anything as out of scope, yet apps/web has no i18n library, catalogue or extraction convention, layout.tsx is lang="en", and screens rebuilt in Tracks 1-3 were not extracted (the 16-09-2026 plan argued extraction from a screen being rewritten is nearly free, and from a settled one costs a second full pass). The roadmap item (frontend_ux-30) asks for a Hindi, Gujarati and Marathi interface for clerks and small-town practices, sized at months: string extraction across about 169 routes, a translation budget and a CA-reviewed statutory-terms glossary. Options: (a) extract only when a screen is next touched, with a string module location chosen; (b) one-off extraction sweep; (c) drop D8 as superseded; (d) reverse D8 and translate, which needs budget. Recommendation: keep D8, adopt (a), and start translation only when pilot firms ask, beginning with the ten most-used screens and a practising-CA-reviewed glossary. — _Sources:_ docs/plan/THE-PLAN.md - decision D8; docs/plan/2026-09-16-the-redesign-plan-revised.md - section 7 #8; roadmap frontend_ux-30: Regional-language interface for clerks and small-town practices — _Refs:_ D8, rm/frontend_ux-30
