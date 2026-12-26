# Post-mortems — what has gone wrong before, and where it is written down

Written 01-10-2026 for ops-29. Until now these accounts lived only as prose: comments in `render.yaml`,
docstrings, workflow headers and long paragraphs of `CLAUDE.md`, so "has this happened before?" meant
remembering which file to search. This is the index, and the place the next one is written.

**What was checked and what was not.** Each row was compiled from the source it names, read on 01-10-2026.
Dates are **as that source states them**; a row whose source gives none says so, and none was reconstructed from git
history. Nothing in a row was independently confirmed beyond that, except that every file named here exists
(`apps/api/tests/test_the_runbooks_say_what_has_not_been_done.py` checks the paths). **No entry here is a
blameless review held with the people involved**: they are written records. **Each guard was tried on 26-12-2026**
by undoing the fix in a scratch copy and running it (§1b); a row added since is not in that table until it is tried.

## 1. The index

| # | when | what happened | where it is written | what guards it now |
|---|---|---|---|---|
| 1 | 2026-08-15 | **The move to Singapore took the product down.** The service was recreated and `USE_USER_JWT` and `REQUIRE_MFA` were left unset. With the first unset, the API queried as `service_role`, and 57 tables that live code reads had been granted only to `authenticated`, so reads raised and a bare 500 came back; the Bank page died on exactly that. The same move produced a false "4.8x win" for cash flow, measured while the service was running as `service_role` with RLS bypassed | `render.yaml` ("Security flags", and the region header with the measurements) | production now defaults both switches ON (`apps/api/core/security_config.py`); the running service reports what it resolved (`apps/api/core/security_posture.py`, `GET /api/security/posture`); `/ready` says `config` when the environment is empty (`apps/api/core/readiness.py`) |
| 2 | not dated in the source; "every deploy for weeks" | **Every Render deploy timed out on its health check** ("Timed out after waiting for internal health check…") because three cross-region database round trips ran at import time. A failed deploy left the *previous* image serving while the migration job still applied that commit's migrations, so the database ran ahead of the code until someone deployed by hand | `apps/api/main.py` (the `_lifespan` docstring) | `apps/api/tests/test_health_answers_before_the_slow_boot.py`; the slow half of startup runs on a thread and `/health` answers 200 while the check is outstanding |
| 3 | not dated; migrations 233 to 241 sat "up to 6 days" | **Migrations were committed and green in CI but unapplied to the real database**, while code that depended on them was live and failing quietly behind broad `try/except` | `docs/deploy-migrations.md` | the `deploy-migrations` job (`.github/workflows/backend-ci.yml`); `apps/api/core/schema_guard.py`, which now also re-checks on a timer and covers tables and functions |
| 4 | not dated | **A migration failed partway and kept what ran before the failure** (migration 055 is the named case). Because a failure is remembered and never retried, the half-applied change stayed on the live database; the next push could skip the broken file and go green with the change still missing | `apps/api/scripts/db/apply_migrations.py` (module docstring), `docs/deploy-migrations.md` | each file now runs in one transaction; a remembered failure keeps the run red (`apps/api/tests/test_the_migration_runner_is_atomic_and_remembers.py`) |
| 5 | not dated | **Scheduled jobs never ran on a sleeping instance.** The scheduler runs inside the API process, and a free-tier instance that has spun down cannot fire a timer at 06:00 IST | `.github/workflows/wake-before-scheduler.yml` (header) | that workflow, and the start-up catch-up `run_catchup_if_stale` in `apps/api/jobs/scheduler.py` |
| 6 | 2026-09-06 | **The API smoke check was permanently red** because the first request paid the free-tier cold start, 56.55 s against a 5 s budget on `health`. A check that is always red is one nobody reads | `apps/api/scripts/smoke_api.py` (`wake()`) | the wake is untimed and printed on its own line; `apps/api/tests/test_the_operational_notes_say_what_was_measured.py` stops a note stating a cold start shorter than the measured one |
| 7 | 2026-09-09 | **A required check failed on a pull request that touches neither Chrome nor apt**: Google's Chrome apt repository served a package index that did not match its own release file, and `apt-get update` exits 100 if any source is inconsistent. It failed the same way twenty minutes later | `.github/workflows/backend-ci.yml` (the comment above "Install psql client") | third-party apt sources are dropped before `apt-get update`, in both jobs, and in `.github/workflows/smoke-walk.yml` |
| 8 | 2026-09-29 | **Groq retired the model the product defaulted to** (`llama-3.3-70b-versatile`); a live call returned `model_not_found`, 404 | `apps/api/domain/ai/groq_text.py` ("What happened next") | the default moved, and the retired name cannot be the default again (`apps/api/tests/test_claude_md_states_the_facts_the_code_holds.py`); a fallback model can be set with no deploy and no name is built in (`apps/api/tests/test_the_ai_gateway_retries_falls_back_and_says_why.py`) |
| 9 | 2026-09-30 | **Cloudflare dropped redirect rules past its cap, silently.** The product's `_redirects` file is a budget of 100 dynamic rules and Cloudflare counts every rule after the first dynamic one as dynamic, so rules 109 to 138 were ignored. A reload or a shared link into `/clients/<id>/<section>/` returned 404 in production while clicking around the app looked fine | the redirect generator's header (retired with the file), `CLAUDE.md` (Deployment) | literal rules are emitted first and the count is measured the way Cloudflare counts (in the generator's test, retired with it); `.github/workflows/live-redirects.yml` asks the live site about every rule. The file itself was retired on 19-12-2026 (POST-A-652): three Pages Functions pick the page in code, with no cap, and the live check asks every page. |
| 10 | 2026-09-30 | **The error monitoring could not have worked.** The alert rule on `posting_operation` matched nothing, because the log record's untagged event went out first and Sentry's de-duplication dropped the tagged one; the browser reported nothing because its Sentry config had no importer; and request bodies and local variables were being sent | `docs/operations/error-tracking.md` (§2) | `apps/api/tests/test_the_posting_failure_alert_has_its_tags.py` starts the real client with a capturing transport and reads the event that would have left |
| 11 | 2026-12-26, 02:39 to the merge that fixed it (IST) | **A merge went through with every check green and nothing was deployed.** The required test check had been made to wait for a job that is skipped on every backend change, and a job with no status function of its own is skipped when anything up its chain was: the job that applies migrations and the one that deploys the API both answered "skipped". The live server stayed one merge behind; no migration was waiting. Found by the wait for the new build, not by an alert | `.github/workflows/backend-ci.yml` (the comment above `deploy-migrations`) | `apps/api/tests/test_a_job_after_a_skipped_one_still_runs.py`, over every workflow file |

## 1b. The guards, tried

On 26-12-2026 each fix below was taken out of a scratch copy and the tests beside it were run (POST-C-201). "Red"
means a test failed, which is what a guard is for. **What this does not show**: that a live service behaves. The
live checks (the wake-up, the smoke check, the page check) were tried through their own tests, not against the site.

| row | what was put back | answer |
|---|---|---|
| 1 | either switch off when production leaves it unset | red |
| 2 | the slow half of startup run before the server answers | **green, now red**: the test asked whether the work ran and not on which thread |
| 3 | no job applies migrations; the schema check asked once only | red |
| 3 | the job that applies migrations printing the command instead of running it | **green, now red**: the test looked for the script's name anywhere in the job |
| 4 | a migration not run as one transaction; a remembered failure answering green | red |
| 5 | the wake-up workflow deleted; no catch-up at startup | red |
| 6 | the smoke check timing the cold start | red |
| 7 | the third-party source left in one job (`apps/api/tests/test_a_required_check_survives_a_third_party_apt_repo.py`) | red |
| 8 | the retired model as the default; the fallback models not read | red (the first in another test than the one this row named, corrected above) |
| 9 | one section with no page function (`apps/web/scripts/check-live-redirects.test.ts`) | red |
| 10 | the untagged event going out first; the tag lost | red |
| 11 | the migrations job no longer saying when it runs | red |

## 2. Where the rest are

* **Defects found by audits** are not incidents, and their long accounts are the bold-headed paragraphs of
  `CLAUDE.md`. Each ends with what was deliberately not done, and most name the test that now holds the rule.
* **What is open** is `docs/open-items/README.md`, the only status record kept up to date. The dated audit
  documents that used to sit beside it were snapshots, were never amended and were deleted on 8 October 2026
  (recoverable at merge commit `315e6a19`, see `docs/audits/README.md`).
* **What was measured and what could not be** for the monitoring work is in `docs/operations/error-tracking.md`
  and `docs/operations/database-monitoring.md`.

## 3. How to add one

Add a row to §1 in the same pull request that fixes it, and fill the five columns:

* **when**: the date it began, in IST, and when it was resolved if that was a different day.
* **what happened**: one or two sentences in plain words, including **how it was noticed** and **who was
  affected**. Say how long it lasted. Do not say what was not checked.
* **where it is written**: the file where the long account lives. If there is none, write it there first; a
  row that points at nothing is the thing this file replaces.
* **what guards it now**: **a test or a check that fails if it recurs**, by path. "Be more careful" is not a
  guard. The repository's habit is a test that states the rule rather than one that pins today's spelling of it,
  because a guard that names a location breaks on a move that does not break the rule.
* **Try the guard before the row is merged**: undo the fix in a scratch copy, run the test, and add the answer to §1b.
* If something was found that was **not** fixed, say so in the account and as a line in `docs/open-items/`.

The incident itself is handled with `docs/operations/incident-runbook.md`, and undone with
`docs/operations/release-and-rollback.md`.
