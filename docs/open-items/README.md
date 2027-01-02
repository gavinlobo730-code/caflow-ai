# Open items — the single ledger of everything still to do

**Snapshot: 2 October 2026 (IST), `main` at `03acde2a`** (checked again on 7 and 8 October: `main` had not moved apart from this ledger). This directory replaces the audit, finding, "what is left" and plan snapshots that used to answer "what is still open?". If a document and this ledger disagree about whether something is open, this ledger wins; if this ledger and CLAUDE.md (or the design record under `docs/design-record/`, which holds its long per-area write-ups) disagree about how something works, CLAUDE.md and the design record win.

## How to use it (for a new session, or after a compaction)

1. Read this file, then **only the section file for the work in hand**. The section files are large (about 900 KB in all) and are meant to be searched, not read end to end: `grep -n "POST-B-" docs/open-items/post-demo-B-ours.md`, or grep a theme name, a roadmap id such as `rm/ops-01`, a finding id such as `TDS-16`, or a word.
2. Before building an item, check it is still true: open the code it names. Every line was checked against `main` by its extractor on 2 Oct 2026, and **on 8 Oct 2026 sixty-four of the 788 were checked a second time by reading the code and the CI history yourself: all 39 before-demo items, all 17 high-priority after-demo items and 8 other after-demo items** (every item that pass corrected has since closed). The other 724 have not been re-checked since 2 Oct, so an item older than a few weeks is suspect.
3. Items marked **UNSURE** depend on a dashboard or production state the repository cannot show (Render, Supabase, Resend, Sentry, GitHub settings). Reading that state is part of the item.
   Items marked **waits on owner** are lettered A but cannot be built until the owner supplies a statutory reading or a document; the question is written in `owner-list.md` section 4 and the line stays lettered A because ids are never renumbered. Remove the marker in the commit that builds the item, and the counts block above says how many carry it.
4. When you close an item, **delete its line in the same commit** as the work, say which ID in the commit message, and remove the ID from the lists in this README and in `decisions-and-strategy.md` (the test fails on a dangling ID). If closing it creates follow-up work, add a new line at the next free number **in `new-findings.md`**. Never renumber: IDs are quoted in commits and conversations. **Since 6 November 2026 anything new that is found is written in `new-findings.md` and never in a section file** (the owner's rule of 7 November: the backlog's number then shows progress on its own, and the new findings are a second list that is worked once the backlog's Claude-alone items are done; a defect in the change in flight is fixed in it, and a security gap or a wrong figure on a screen is not deferred). The test fails on a line in a section file whose id was not in the ledger on the evening of 5 November.
5. `apps/api/tests/test_the_open_items_ledger_is_well_formed.py` enforces the format (unique IDs, one line per item, an allowed theme and priority on every line, no dangling ID in the lists below, counts true, and that the backlog does not grow). After closing or adding an item run `python3 scripts/open_items_counts.py` to refresh the counts block, and add the day's row to `progress.md` (the backlog and the new findings are counted apart there too).
6. `coming-soon.md` is the register of everything the product tells a person is not there yet (planned, coming, not built, not switched on): one `COMING-NNN` row per statement with where it appears, its exact words, the gate, who acts and the ledger id. It is not a ledger and its rows are not counted. Add, edit or delete its row in the same commit as the wording, the feature or the switch; `apps/api/tests/test_the_coming_soon_register_is_well_formed.py` holds every row to the code and to this ledger.
7. `checkpoint-2026-10-09.md` is a snapshot of where a long run of pull requests stopped: what landed (#711 to #726), the build waves not started and their order, the owner decisions still owed and the human steps. It is not a ledger and goes stale; the ledger is this file and the six section files.
   `checkpoint-2026-10-15.md` is the next one, written when the owner asked for a checkpoint: what landed in #727 to #750 (the security and truthfulness run of 14 and 15 October, migrations 483 to 498), what was staged but not yet pushed (the payroll signed-in write revoke, which landed on 17 October as migration 499), what this run created or narrowed, what is owed, and what was and was not verified. Same rule: a snapshot, not a ledger.
   `checkpoint-2026-11-18.md` is the third, written when the owner's weekly usage limit ran out and he said to merge no half-finished work: what Train 6 (#1148) landed, the known gaps in it (two held-dialog items, since closed), the five wave-2 batches that were built and are NOT merged (their branches, heads, what each aims at and what is unfinished), the owner-list rows still to be written, and what to do first on resuming. Read it before touching wave 2 or the dialog sweep.
   `plan-2026-11-19-thursday-friday.md` is the plan for the two days after it: the live sign-up and sign-out fixes and the eight Claude-alone before-demo items landed overnight, the forty-nine that need the owner worked through with him, then the deck for the CAs, with the message to paste into the next chat.
8. `plan-going-faster-2026-10-09.md` is the plan the owner agreed on 9 October 2026 for working through this ledger faster (decision sheets, themed batches, a parked list). Its Step 0 (the decisions) was taken on 14 October 2026 and is recorded in the next two files; the rest follows.
9. `decisions-taken-2026-10-14.md` records every decision Claude took on 14 October 2026 under the owner's standing instructions, with a one-line reason: what to build, what waits until someone asks, what stays as it is, and what is decided but blocked. **A line listed there as "build" is Claude-alone work whatever its id letter says**; a "keep as it is" decision closed its line (a line something else cites stays until that citation changes). Ids are not renumbered.
10. `owner-list.md` is the owner's list in one place: the money decisions with a recommendation, the tasks only the owner can do, the statutory and legal points Claude will not assume (the exact question, the document needed, who can supply it, what stays unbuilt), the wait-until-asked items the goal probably needs, and two open questions. Refresh it, do not scatter it.
11. `post-demo-parked.md` is retired. It held 150 after-demo items that were kept out of the open count (the owner's rule of 9 October 2026 and Claude's decisions of 14 October 2026); on 18 November 2026 the owner withdrew the parking and all 150 were moved, unchanged and not re-triaged, into the section file for their letter, keeping their ids. Nothing is parked, so the counts block counts everything. A pre-demo item was never parked.

12. `depends-on-something.md` lists the Claude-alone items that cannot start today because they wait their turn: time, another item of Claude's own, or half of an item that needs a registration (one row each, with what lifts it). The answer to "what can Claude start now, with no help?" is the ledger's Claude-alone count minus those rows; the count block below says it as a number. Delete a row when its item closes or its dependency lifts; the ledger test fails a row whose id is gone. The counts block below reads its ids and says how many of the "need no help" items are listed there, so "can be started today" is a number and not a subtraction to do by hand.

13. `documents-to-receive.md` is the owner's documents group (14-12-2026, IST): every item, of any letter and phase, that waits on a text, a form, a file format or a real file the owner fetches or supplies, in two sections. Its lines keep their ids and ARE counted in the open numbers, as their own column. When a document arrives Claude stores it under `docs/compliance/sources/` and moves the line back: to the A file, with its id unchanged whatever letter it was born with (a line born C too, since the owner's re-check of 24-12-2026), or, where the document settles it outright, closed.
14. `needs-a-login.md` is the owner's official-login group (27-12-2026, IST): every item, of any letter and phase, that needs somebody signed in to a government portal to download a file, read a page or try an upload. No such login is available today, so nobody is asked for one until a pilot firm (or anyone) has it. Its lines keep their ids and ARE counted in the open numbers, as their own column; when the file or the answer arrives the line moves to the A file or closes.
15. **Before answering "what is left", run `python3 scripts/scheduled_checks.py`.** Nothing waits on a scheduled job, so a red one stops nobody: the weekly browser drive failed from 29 November 2026 and the nightly walk from 5 December, and it was found on 21 December by accident. It says which scheduled check last failed, since when and in which step (`--why` prints the lines that say what); one that is failing becomes a line in `new-findings.md` the same day.

## The two axes

**When — before or after the demo.** The demo is showing practising CAs the seeded demo firm on the live deployment. `docs/plan/THE-PLAN.md` says it has no fixed date (D16; **the owner set 1 November 2026 on 8 Oct and then moved the demo later on 9 Oct, so there is no fixed date and D16 stands again; on 19 Nov 2026 at 19:41 IST the owner postponed the demo by one more week and has not yet fixed a date**), that the owner decided on 15 Sep to show CAs only once, after a verification session with five gates (Track 4), and that the commercial registrations (GSP, ERI, NIC, Third Party Software Utility; Track 5) start after it. **The pre/post split is a judgement, not a fact:** an item is *before* only if leaving it open could break, embarrass or mislead in front of a practising CA (sign-up and invites, mail, AI answering, a visible wrong number or false claim, a screen that fails, the cold start on the first load, portal behaviour) or it is a cheap check with a large risk reduction. Everything else is *after*. The first pre-demo item now asks for the new date and who attends; the agreed order is to build every item first, so nothing has been cut or frozen for a date. **Re-triaged on 18 November 2026 (the owner's request, so that Thursday starts with the before-demo items):** the test above was applied again to every open item, and an item that passed it but carries a `POST-` id or a new-finding id has the header token `· before demo`, because ids are never renumbered; the 15 triaged on 2 October keep their `PRE-` ids. Being important is not enough: a statutory reading that only a pilot firm will need, a feature, a refactor and a registration stay after. This is a judgement and is reversible one line at a time: delete the token to move an item back, add it to move one forward, and rerun the counts script.

**Who — three buckets.**
- **A — Mine** (`…-A-…`): Claude can do it alone, **with no one's help**: code, tests, docs, CI, a migration under the standing merge convention. No decision, credential, outside document, working session or spend is needed. This is the only bucket Claude counts as its own; the owner's rule of 30 November 2026 is that an A file holds nothing else, so the count of A items is the true number of what Claude can do alone. **A line born B is here too once the owner has decided to build it and nothing more is needed from anyone** (it says READY TO BUILD after its title and keeps its B id); until then it is in the B file.
- **B — Ours** (`…-B-…`): the owner decides (or approves a spend, or supplies a document or a statutory reading) first and Claude builds afterwards; or it needs a live session together (rehearsals, single-use email links). The decision question, the options and Claude's recommendation are in the item. **A line born `…-A-…` that waits on any of those is here too**, in the last section of the B file of its phase, still carrying its A id because ids are never renumbered; the header tokens `waits on owner`, `live session` and `held` say which. When an item needs the owner, move its line to the B file in the same commit; when the owner's part is done, move it back to the A file. **Sorted on 30-11-2026:** the owner's build decisions of 29 and 30 November were read one by one: 69 are ready and sit in the A files (four of them in the new findings, which is one list, carry the `decided` token instead), 43 still wait on something named on the line (a text, a registration, counsel, money or a key; they carry `decided` and `waits on owner`), 6 are the owner's own "later" or money calls and stay as they are, and 2 were closed because there was nothing to build. The few that were mixed, a buildable part and a part that waits, stay in the B file until the waiting part is done.
- **C — Yours alone** (`…-C-…`): only the owner or someone outside this container can do it: dashboards, accounts, secrets, payments, registrations, statutory documents a person has to fetch or read (this container's egress to `.gov.in` is blocked), per-client facts.

Line format: `ID · theme · priority · effort [· UNSURE] [· live session] [· waits on owner] [· decided] [· before demo] — **Title.** Detail. _When: reason._ — _Sources:_ where it came from — _Refs:_ ids`. Priority is `high` (wrong number, false claim, security or legal exposure, data loss, or gates many items), `normal` or `low`. Effort is Claude's estimate: hours, days, weeks, months.

**Id namespaces — they collide, so read carefully.** Lowercase `area-NN` ids (`gst-18`, `ops-08`) belong to the 30 Sep 2026 roadmap and are written `rm/gst-18` here. UPPERCASE ids (`GST-18`, `TDS-16`, `PAY-27`) belong to the earlier September audit and its status file. `D<n>` are decisions in `docs/plan/THE-PLAN.md`. `COMING-NNN` are rows of the coming-soon register, a fifth namespace; a row cites the ledger ids that hold its work. The same number means different things in the two audit namespaces: `rm/gst-18` is not `GST-18`.

## What is in here

<!-- counts:start -->

| file | items | what it holds |
|---|---|---|
| [pre-demo-A-mine.md](pre-demo-A-mine.md) | 0 | before the demo: Claude can do alone, with no one's help |
| [pre-demo-B-ours.md](pre-demo-B-ours.md) | 7 | before the demo: owner decides first, or supplies something, or a live session; includes Claude's own builds that wait on the owner |
| [pre-demo-C-yours.md](pre-demo-C-yours.md) | 2 | before the demo: only the owner can do |
| [post-demo-A-mine.md](post-demo-A-mine.md) | 1 | after the demo: Claude can do alone, with no one's help |
| [post-demo-B-ours.md](post-demo-B-ours.md) | 36 | after the demo: owner decides first, or supplies something, or a live session, then Claude builds; includes Claude's own builds that wait on the owner |
| [post-demo-C-yours.md](post-demo-C-yours.md) | 29 | after the demo: only the owner or outsiders can do |
| [new-findings.md](new-findings.md) | 38 | everything found from 6 November 2026 on, kept apart from the backlog above; worked after the backlog's Claude-alone items (the rule is at its head); NOT counted in the backlog's total |
| [documents-to-receive.md](documents-to-receive.md) | 24 | documents and files the owner sends: every item that waits on a text, a form, a file format or a real file the owner fetches or supplies; counted in the open numbers as its own column |
| [needs-a-login.md](needs-a-login.md) | 15 | official logins: every item that needs somebody signed in to a government portal (a deductor, an employer, a GST-registered business, a company or a taxpayer); nobody is asked until a login exists; counted in the open numbers as its own column |
| [money-later.md](money-later.md) | 24 | SET ASIDE: every item that is a spend, for later, when the owner says; NOT counted in the open numbers |
| [marketing-website-later.md](marketing-website-later.md) | 19 | SET ASIDE: everything about the public website and marketing, for later, when the owner says; NOT counted in the open numbers |
| [lawyer-later.md](lawyer-later.md) | 20 | SET ASIDE: every item that waits on a lawyer's reading or drafting, for later, when the owner engages one; NOT counted in the open numbers |
| [insta-ideas.md](insta-ideas.md) | 4 | SET ASIDE: ideas from Instagram for the future that have no line elsewhere, and a table answering every tip so far; NOT counted in the open numbers |
| [post-demo-parked.md](post-demo-parked.md) | 0 | retired on 18 November 2026: every item that was parked is now an ordinary item in its own letter file |
| [decisions-and-strategy.md](decisions-and-strategy.md) | — | the 15 owner decisions with the items each gates, what was parked until after the demo (now ordinary items), the 30 Sep strategy and staged roadmap |
| [checked-closed.md](checked-closed.md) | — | what the sweep tested and found already done, answered or moot, with evidence, so nobody reopens it |
| [deletion-plan.md](deletion-plan.md) | — | which audit and plan documents can be deleted, which must stay and why, and what must be done first |
| [progress.md](progress.md) | — | the day by day numbers: the backlog open and closed, the new findings found and fixed (IST days) |
| [coming-soon.md](coming-soon.md) | — | the register of every statement a person is shown that something is planned, coming or not switched on: where, its exact words, what gates it, who acts and the ledger id |

**THE BACKLOG: 75 open items** (17 before the demo, 58 after); 1 after-demo items are `high` priority; 1 are UNSURE. Nothing is parked. The owner's four groups, kept apart and shown below, are for later and are not in these active numbers.

**WHAT CLAUDE CAN DO ALONE, WITH NO ONE'S HELP: 15 of the 152 open items** (1 in the backlog, 14 in the new findings). Only these are in the A files: a line that waits on anyone is not there. 15 can be started today and 0 wait their turn behind something else (listed in [depends-on-something.md](depends-on-something.md)). **The other 137 need the owner**: 24 wait on a document or a file the owner sends (all in [documents-to-receive.md](documents-to-receive.md)), 15 need somebody signed in to a government portal (all in [needs-a-login.md](needs-a-login.md), and nobody is asked until a login exists), 57 are Claude's own builds that start the moment the owner supplies a working session, a setting, a decision or a registration (the questions are in [owner-list.md](owner-list.md)), 4 wait for the owner to decide or approve a spend first, and 37 only the owner or someone outside this container can do.

| open items | Claude alone | Claude's own, waiting on the owner | documents and files the owner sends | an official login | the owner decides first | only the owner | all |
|---|---:|---:|---:|---:|---:|---:|---:|
| backlog | 1 | 39 | 0 | 0 | 4 | 31 | 75 |
| new findings | 14 | 18 | 0 | 0 | 0 | 6 | 38 |
| documents group | 0 | 0 | 24 | 0 | 0 | 0 | 24 |
| official logins | 0 | 0 | 0 | 15 | 0 | 0 | 15 |
| **all** | 15 | 57 | 24 | 15 | 4 | 37 | 152 |

| set aside by the owner, for later, when he says | items |
|---|---:|
| Money | 24 |
| Marketing and website | 19 |
| With a lawyer | 20 |
| Ideas from Instagram | 4 |
| **all four groups** | 67 |

**All together the ledger holds 219 items**: 152 active (the table above) and 67 set aside in the four groups.

**NEW FINDINGS: 38 open** (4 before the demo, 34 after; 4 `high` priority; 0 UNSURE), counted apart from the backlog and worked after the backlog's Claude-alone items. The day by day numbers are in [progress.md](progress.md).

**BEFORE THE DEMO (the list to start from).** 22 open items are before the demo (17 of the backlog, 4 of the new findings, 1 in the documents and login groups; the 15 triaged on 2 October 2026 carry a `PRE-` id and every item moved before the demo since carries the header token `before demo`, because ids are never renumbered). Of these, **0 Claude can do alone**, 16 are Claude's own builds waiting on the owner for a reading or a working session, 0 wait on a document the owner sends, 1 need an official login, 0 need the owner to decide first and 5 only the owner or someone outside this container can do. To list them: every line of the three `pre-demo-` files, and `grep -n "· before demo" docs/open-items/post-demo-*.md docs/open-items/new-findings.md docs/open-items/documents-to-receive.md docs/open-items/needs-a-login.md`.

<!-- counts:end -->

## Before the demo, in the order to do them

Pre-demo items by suggested order. The first is the date; Render and Supabase dashboard checks and the fixes Claude can make come next, then the seeded-firm work, then the rehearsals, then the day-of wake-up.

1. **PRE-C-001** (you) — Tell Claude the demo date once you set one, and who attends (the demo was moved later on 9 Oct, and by one more week on 19 Nov; build everything first)
11. **PRE-C-006** (you) — Check the website's onboarding promise is staffed (set aside with the marketing and website group, 30-11-2026)
29. **PRE-B-006** (live) — Rehearse sign-up and first Partner sign-in as a stranger would
34. **PRE-B-008** (live) — Rehearse the critical spine on the seeded firm with the console open
35. **PRE-B-007** (live) — Rehearse the core UAT scenarios on the demo firm
36. **PRE-B-009** (live) — Test the client and employee portals end to end
37. **PRE-B-010** (live) — Verification A: check six outputs against one real client's filed figures
38. **PRE-B-011** (live) — Verification B: print the outgoing documents and read them on paper
39. **PRE-A-002** (Claude) — Fix whatever the rehearsals and walks turn up
40. **PRE-C-005** (you) — Wake the API two minutes before the demo; keep a tab open

## Four groups set aside until the owner says: money, marketing and website, a lawyer's, and ideas from Instagram

On 30 November 2026 the owner asked for two groups to be kept apart from the platform's open numbers, each taken up only when he says, on 8 December 2026 a third, and on 1 January 2027 a fourth.

- **Money** (`money-later.md`): every item that is a spend: a paid service or plan, a fee, a subscription, a test or a licence. His own list of money decisions, each with a recommendation and all marked 'later', is section 2 of `owner-list.md`. Money that only touches a larger feature (a store fee inside the phone app, a paid scanner inside the upload policy) stays with that feature and is named on its line.
- **Marketing and website** (`marketing-website-later.md`): everything about the public site, its claims, pricing and positioning. The things the law requires are NOT in it: the data-principal rights process is built under the owner's rule of 30 November 2026, and the privacy notice, the terms and the consent path wait on a lawyer, in the third group (8-12-2026).
- **With a lawyer** (`lawyer-later.md`, 8-12-2026): every item that waits on a lawyer's reading or drafting: the privacy notice and terms, the lawful basis and consent path, the processor agreement, the record of accepting the terms, the breach procedure, keeping security logs in India, payroll feeding an employee's own return, tagging records with consent and retention, removing a deleted document for good, the consent records among the extra features, the two standing questions to counsel, and engaging the lawyer itself (a money decision). What needs no lawyer stays active: the data-principal rights process, the whole-firm export, the published retention position and the Rule 15 watch.
- **Ideas from Instagram** (`insta-ideas.md`, 1-1-2027): what the owner sends from videos. A tip for the future with no line elsewhere is an item there, and a table answers every tip so far, so the same one is not worked out twice.

Each group holds lines of any letter, with their ids unchanged. Nothing in them is worked or asked about until the owner says; they are counted on their own, in the table of the count block, and not in the active numbers. To bring an item back, move its line to the file of its letter in the same commit and run `python3 scripts/open_items_counts.py`. When an item is about both money and the website (the pricing page), it sits in marketing and website.

## The after-demo items marked high priority

- **POST-B-247** (owner-decides) — After the CA demo: reverse 'no registrations' decision and start wave 0

Two more were on this list until 8 December 2026 and are in the lawyer's group now: the privacy notice and terms (POST-B-259) and engaging the lawyer (POST-C-193). Opening the government sites to Claude was on it until 14 December 2026, when the owner agreed to close it: Claude fetches from the sites that answer and the rest comes through the documents group.

## Counts by theme

| theme | pre | post |
|---|---|---|
| demo-and-onboarding | 16 | 8 |
| security-access-rls | 0 | 68 |
| platform-ops-ci-deploy | 6 | 71 |
| ai | 3 | 23 |
| gst-returns | 2 | 66 |
| gst-einvoice-eway | 0 | 19 |
| income-tax-itr | 1 | 58 |
| tds-tcs | 0 | 31 |
| payroll-statutory | 0 | 63 |
| accounting-gl-reporting | 0 | 37 |
| sales-purchase-docs | 2 | 32 |
| inventory-fixed-assets | 0 | 24 |
| banking | 1 | 30 |
| filing-integrations-registrations | 2 | 38 |
| marketing-commercial-legal | 2 | 29 |
| frontend-ux | 4 | 56 |
| schema-data-migrations | 0 | 31 |
| dependencies | 0 | 7 |
| docs-hygiene | 0 | 27 |
| other | 0 | 31 |

## Things in the repository that are known to be stale or wrong (so nobody trusts them)

Each has its own line in the ledger (search `docs-hygiene`) or is a fact the earlier sweeps recorded; this is the short list. `docs/schema-drift.md`'s tally and the production-guards snapshot (migration 381, against 479 in the repo) are out of date. `apps/api/domain/tds/vocabulary.py` holds payment codes 1001–1067 where docs/compliance/07 and 08 report that research found 1001–1092 (both now say it is unverified either way). The Protean file-format spreadsheets and the Form 3CD source that the code cites as primary sources are committed in `docs/compliance/sources/` since 19-12-2026, with the CBIC notifications the late fees and interest rest on; ESIC's manual is asked under its own items. The CLAUDE.md, architecture and compliance documents were brought in step with the code on 8 October 2026 (the GST, income-tax, payroll, reporting, bank and multi-currency design records, the late-fee and IFF sentences, the smoke-walk paragraphs); a new stale sentence is found by the guards each of those documents now has, or by reading.

## How this ledger was built, and what it cannot tell you

Twenty-eight read-only passes extracted every still-open item from CLAUDE.md (read in four parts), every file under `docs/audits/`, `docs/plan/`, `docs/compliance/`, `docs/operations/` and `docs/architecture/`, the top-level `docs/*.md`, the code's own markers and render.yaml, and the 337-point improvement roadmap of 30 Sep 2026 — which existed only in session data and is now captured here (195 points were Claude's alone and are mostly built; the other 142 need the owner or someone outside, and the roughly 60 of the 195 still unbuilt are included). That gave 1,306 raw items; fourteen group passes and two cross-group passes merged them to 788 with every raw item accounted for by a script. Each reader re-checked its items against the code on 2 Oct 2026 and recorded what it found already done in `checked-closed.md`.

**Second pass, 8 October 2026.** After the ledger was committed, the before-demo items and the high-priority after-demo items were each re-read against the code (files, functions, columns, routes, env vars, the matrix classes, the Actions API for CI state, the repository's own grep results) by one session and no sub-agents. 64 items were checked; 5 needed their text corrected (the fixes are in the lines), the rest held, and the who/when buckets of all 64 stood. Two facts for planning that this pass produced: the nightly smoke walk was red only because axe-baseline entries no longer fired (the baseline was shrunk on 8 October 2026 and the walk dispatched green), and the documents-upload defect was real (closed by migration 479 on 8 October 2026).

Limits: **nothing was exercised against production** except one read-only query (it confirmed the documents-upload defect); dashboard state is unreadable from here, hence UNSURE; nothing was clicked in a browser; about 30 statutory readings are graded `[S]` (a search summary, not the primary text) and need a person with a browser; the pre-demo list is Claude's judgement of the demo's needs; and effort figures are estimates. Source references point at documents that were deleted on 8 October 2026 — recover them with `git show 315e6a19:<path>` (see `deletion-plan.md`).
