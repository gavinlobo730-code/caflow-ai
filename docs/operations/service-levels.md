# Service levels — what we aim for, what is measured, and how a budget gets tighter

Written 01-10-2026 for ops-12. **The targets below are proposed, not ratified: a target is a product
decision and the owner confirms or changes each number.** **The first thirty-day reading was taken on 29-11-2026 (POST-A-025): every endpoint within its target except the cash-flow report, 3.62 s at the 95th percentile against 3 s, and 69 answered samples against the 100 section 5 asks for, so nothing was tightened.** The history
starts accumulating from the first scheduled run after `.github/workflows/smoke.yml` carries this change
to `main`, and the table in §4 will say how many days it covers until it covers thirty. **From 7-12-2026 the smoke runs once a night, as the first job of the robot CA (POST-A-648, `.github/workflows/robot-ca.yml`), and no longer every six hours, by the owner's decision of the night of 6 to 7 December 2026 (IST): about thirty answered samples of each endpoint in thirty days, so the hundred §5 asks for before a budget is tightened now take about a hundred days to gather. The rule is kept; it is the sampling that changed. Outages are watched every five minutes by the external monitor the runbook lists, not by the smoke.**

## 1. Two numbers that are not the same thing

| | what it is | where it lives | what it does |
|---|---|---|---|
| **budget** | the most one answer from one endpoint may take | `budget_s` on each `Check` in `apps/api/scripts/smoke_api.py` | **fails that run.** A tripwire for "something is badly wrong". Deliberately generous (5 to 20 s) so it does not flap |
| **target** | what the 95th percentile of an endpoint's answers should stay under, over 30 days | `target_s` on the same `Check`, and the table in §2 | **fails nothing.** It is judged on the history by `apps/api/scripts/smoke_timings_report.py` and reported |

A budget cannot see a slow drift: the P&L can go from 1.5 s to 6 s and never come near its 20 s budget.
A target cannot be a gate: a single unlucky sample would turn the build red, and a check that cries
wolf is one nobody reads (the cold-start history in `apps/api/scripts/smoke_api.py` is why `wake()` exists).
So each does the one job it can do.

## 2. The targets

The table is read by `apps/api/tests/test_the_smoke_timings_are_kept_and_the_targets_are_written.py`, which
fails if a row disagrees with the `Check` of the same name, if a check has no row, or if a budget is less than
twice its target. **Change the code and this table in one commit.**

| endpoint (smoke name) | target p95 (s) | budget (s) | the one reading on record |
|---|---:|---:|---|
| `health` | 1 | 2 | none recorded |
| `identity/permissions` | 2 | 4 | 0.89 s |
| `clients/obligations` | 3 | 6 | 1.01 s |
| `accounting/profit-loss` | 3 | 6 | 1.50 s |
| `accounting/cash-flow` | 3 | 20 | **10.41 s on 15-08-2026, before the SQL function; since then 3.62 s at the 95th percentile over 30 days to 29-11-2026: not met, though close** |
| `accounting/trial-balance` | 3 | 6 | 1.31 s |
| `currencies/policy` | 2 | 4 | 1.14 s |

**"The one reading on record" is a single sample, not a percentile.** It is the table in the header of
`render.yaml`, taken by hand on 15-08-2026 after the move to Singapore, with `USE_USER_JWT` on. Nothing
else in the repository records a response time, and the figure for cash flow predates the SQL function that
now computes it (`public.cash_flow_report`, migration 277): **no later reading is recorded**, so whether the
target is met today is unknown, not "met" and not "missed". The first thirty days of the history are what
answer it.

**Why these numbers.** 3 s for a report is the figure the audit that asked for this proposed; nothing in the
repository measures how long a CA will wait, and no screen has been timed with one. Lists and lookups get
2 s and `health` 1 s because they do the least. They are a starting position to be argued with, not a finding.

### 2b. The saves

The smoke check only reads. The robot CA (`.github/workflows/robot-ca.yml`) saves real documents every night in the
one made-up company that is its own, so it times six of its own saves and writes nothing extra (POST-B-072, from
26-12-2026; `apps/api/scripts/robot_ca/save_timings.py`). The same report reads them, under "How long the saves took"
in that run's summary.

| save | target p95 (s) |
|---|---:|
| `save/invoice draft` | 3 |
| `save/invoice issue` | 5 |
| `save/bill draft` | 3 |
| `save/bill receive` | 5 |
| `save/bank line settled` | 5 |
| `save/bank line posted` | 5 |

**No reading is held yet, so these are a starting position and not a finding.** Issuing, receiving and passing a bank
line write the ledger as well as the document, which is why they get more. A save has no budget: the robot stops at a
refusal, and a slow night is a reading. A bank line is saved once a week, so that row needs longer than the others
to reach the twenty answers a verdict asks for. A posting that takes a client's whole year (a payroll run, a year's
depreciation) is not timed: the robot does each once a month or once a year.

### The conditions a number is measured under

* **A warm instance.** The wake is untimed and reported on its own line (`wake()`); on the free tier a cold
  start was measured at 56.55 s on 2026-09-06. A target says how fast the service answers when it is up,
  not how long it takes to get out of bed.
* **A client with a real ledger.** The targets assume the client named by the `SMOKE_CLIENT_ID` secret holds
  about 12,000 entries, the volume the 57-second incident was measured on. **The repository cannot see which
  client the secret names.** On 25-12-2026 (IST) the live database was asked instead: one client had any ledger at
  all, with 3,235 entries, about a quarter of that volume. So whichever live client is named, every number is
  flattering until a client of the assumed size is loaded.
* **From a GitHub-hosted runner.** Its region is not chosen by this repository, so a figure includes the
  network distance from wherever that runner is to Render in Singapore, and says nothing exact about what a
  CA in Mumbai sees.
* **As the API actually runs.** Whatever `USE_USER_JWT` is in production is what is measured. Hold it fixed
  when comparing anything: `render.yaml` records a 4.8x "win" that was a deployment doing less work.

## 3. What has no target, and why

* **Availability.** No target. The smoke run is one sample a night (four a day until 7-12-2026) and no uptime monitor is attached to
  `/ready` anywhere the repository can see, so a percentage would be a number with no instrument behind it.
  The public site's "SLA & account manager" bullet is already in the claims ledger as unproven
  (`apps/api/tests/_marketing_claims.py`, id `sla-and-account-manager`); writing an availability figure here
  would be the first step towards that claim without the means to keep it. The history does record a run in
  which the API never answered `/health`, and the table counts them.
* **Writes made once a month or once a year.** The six saves with a target are in §2b. A payroll run, a return or a
  year end is made too seldom for a 95th percentile to mean anything.
* **The ten most-used endpoints.** The audit asked for them. There is no usage telemetry (no analytics, an
  owner decision), so "most used" cannot be derived. The seven above are the ones the first two screens call.
  To add one: a `Check` with a budget and a target in `smoke_api.py`, and a row in §2.
* **Rendering in the browser.** The nightly smoke walk (`.github/workflows/smoke-walk.yml`) records how long
  each screen took to settle, against a local stub rather than the real API. That is useful for noticing a
  screen that became ten times slower to draw; it is not a service level.

## 4. Where the history is, and how to read it

Every smoke run that measured anything uploads `smoke-timings-live-<run id>-<attempt>`, one small JSON file,
kept 90 days. What it holds: each endpoint's name, response time, budget, target and status, the wake time,
the commit and the run id. **What it never holds:** a URL, a path, a client id, an address or a credential
(the artifact is public: so is the repository). A manual run aimed at a candidate deployment is named
`smoke-timings-candidate-…` and is left out of the live history.

The last step of each run reads the live artifacts of the last 30 days back and writes this table to the
run's summary page (Actions, API smoke, the run, Summary):

| column | meaning |
|---|---|
| answered | samples where the endpoint did its job (a 2xx, or the MFA guard refusing a password-grant token, which is the policy working). Percentiles are taken over these only: a 503 that returns in 50 ms is not a fast answer |
| p50, p95, max | nearest-rank percentiles of those samples |
| over budget | answered samples slower than the budget (each of which also failed its own run) |
| failed | samples where it did not answer properly |
| verdict | `within target`, `OVER target`, `not enough samples` (fewer than 20 answered samples: with n of 5 the p95 is simply the maximum), or `no target` |

Under it, the p95 week by week, so a creep shows before the 30-day figure moves. **The table says how many
days it covers.** Until the artifacts span thirty days it says so and does not call a week a month.

To look further back than the summary does, download the artifacts and run
`python3 apps/api/scripts/smoke_timings_report.py <folder> --days 90`.

## 5. Tightening a budget

A budget is tightened when the history supports it, one endpoint at a time:

1. The last 30 days hold at least 25 answered samples of that endpoint and its verdict is `within target`.
   (It said 100 until 19-12-2026. The check ran every six hours then, and GitHub skipped enough runs that thirty
   days never held 100. Since the owner's decision of the night of 6 to 7 December 2026 it runs once a night, as the
   robot CA's first job, so thirty days hold about thirty samples and 100 could never be reached. 25 is what a
   nightly schedule delivers with a few nights missed, and stays above the 20 below which the table says
   `not enough samples`.)
2. The new budget is **no less than twice the target and no less than 1.5 times the largest answered
   sample in that window**, rounded up to a whole second. (Every budget above is already at least twice its
   target, so the second condition is the one that will bind first.)
3. Each endpoint has its own line in the change's message, naming it and quoting the table's row (a pull
   request is squash-merged here, so a line per endpoint is what survives, where a commit per endpoint would
   not). The change touches `budget_s`, the table in §2 and this section's record, and nothing else.

**Tightened on 19-12-2026 (POST-A-025)**, from the table written by the nightly run of 19-12-2026 (58 runs,
19-11-2026 to 19-12-2026, 29.7 days). Each new budget is the larger of twice the target and 1.5 times the largest
answered sample, rounded up:

| endpoint | answered | p95 s | max s | target s | verdict | budget s, before → after |
|---|---:|---:|---:|---:|---|---|
| `health` | 57 | 0.70 | 0.73 | 1 | within target | 5 → 2 |
| `identity/permissions` | 57 | 1.61 | 1.72 | 2 | within target | 8 → 4 |
| `clients/obligations` | 47 | 1.73 | 1.79 | 3 | within target | 15 → 6 |
| `accounting/profit-loss` | 47 | 2.01 | 2.47 | 3 | within target | 20 → 6 |
| `accounting/trial-balance` | 47 | 1.92 | 1.99 | 3 | within target | 20 → 6 |
| `currencies/policy` | 47 | 1.64 | 1.74 | 2 | within target | 8 → 4 |
| `accounting/cash-flow` | 47 | 3.27 | 3.31 | 3 | **OVER target** | 20, unchanged |

In every row twice the target is what binds, not the largest sample. **Cash flow was not tightened**: its 95th
percentile is over its 3 s target, so the rule does not apply, and whether that target stays is the owner's to
revisit (the targets were accepted on 1-12-2026 as internal targets to be revisited after thirty days of
measurements, POST-B-078). The owner kept the 3 s target on 19-12-2026.

**Why cash flow was over, and what changed (POST-A-758, 22-12-2026).** The time was in the database function and not on
the network: it read every ledger line of the period four times. Migration 858 reads them once and gives the same
statement: on a copy with 12,840 entries, about 110 ms where it took about 165 ms. What it saves on the live
database is read off this table once the nightly check has run for a few weeks
on it; what is left of the variation is how busy the small shared database is. Both versions take over 25 s where the
database holds no statistics for the ledger tables, so run `ANALYZE` after restoring a backup.

**A caveat on the window.** Since 8 December 2026 the client the check names (`SMOKE_CLIENT_ID`) was one of the
clients deleted that day, so the client-scoped endpoints have answered for a client with no ledger: the table's
last week reads 1.08 s for cash flow against 3.17 to 3.31 s in the weeks before. Those nights are flattering. The
new budgets do not rest on them: each is twice its target, and the largest sample of every client-scoped endpoint
came from the weeks before (`health` and `identity/permissions` name no client, so the caveat does not reach them).

A budget is **raised** only for a reason that is written in the commit and is not "the run was red": a
budget raised to silence a failure is exactly how a tripwire stops being one.

When a target is exceeded, look at the endpoint. Do not move the target to meet the number; changing a
target is the owner's decision.

## 6. What was verified, and what was not

* Verified here: the timings file is written for a passing run, a failing one and a run in which the API
  never answered, and holds none of the secrets the run was given; the report's percentiles, windows,
  weekly table and "not enough samples" rule; that a target never changes an exit status; that the
  workflow's last step builds its table from a fake `gh` and a zipped timings file; that this table equals the code.
* **Not verified: any of it on GitHub.** No workflow can run from here. The artifact upload, the listing and
  download through the API with the run's token, and the summary page are first exercised by the first
  scheduled run after merge. If the last step fails it is `continue-on-error` and the run's own result is
  unaffected, so the signal is a missing table, not a red run: look for it on the first run.
* **Verified on 25-12-2026 (IST): no live client has a ledger of the size the targets assume** (§2).
