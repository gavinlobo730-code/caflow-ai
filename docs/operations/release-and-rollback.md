# Releasing a change, and undoing one

Written 01-10-2026 for ops-29, from the workflows, `render.yaml` and `docs/deploy-migrations.md` as they are.

> **THIS HAS NOT BEEN TABLE-TOP TESTED.** No rollback described here has been performed by anyone other than
> its author, and the Render and Cloudflare steps have **never been run** against the real services. Their labels
> were read in each vendor's own documentation on 26-12-2026 (POST-C-022).
> `docs/operations/incident-runbook.md` §10 is the exercise that tests them, and its record is empty.

Blanks marked `[FILL IN: ...]` are facts about accounts that the repository cannot see. Nothing here contains a credential.

## 1. How a change reaches production

Three things happen when a pull request merges to `main`, **independently and in no guaranteed order**:

| what | how | where it is defined |
|---|---|---|
| **migrations are applied to the production database** | the `apply pending migrations — production` job runs `scripts/db/apply_migrations.py --only-schema` once the tests and the migration-apply check pass, and only for a push to `main` that touched backend files. **No person reviews it in between** | `.github/workflows/backend-ci.yml`, `docs/deploy-migrations.md` |
| **the API is built and deployed** | Render builds the Docker image from `apps/api` and replaces the running instance once `/health` answers. `render.yaml` sets no `autoDeploy` and no branch, so which branch is linked and whether a push deploys by itself is a setting in Render's dashboard: **branch `main`, Auto-Deploy "On Commit"** (read in the dashboard by the owner on 15-11-2026; the service header then showed `main` at `599b637`, Live, which was the head of `main`). So every merge to `main` deploys the API by itself; a Manual Deploy is needed only after a rollback or a failed build | `render.yaml` |
| **the two sites are built and published** | two Cloudflare Pages projects build `apps/web` and `apps/marketing` from this repository. The product project's build variables (`NEXT_PUBLIC_*`) are baked into the bundle at build time | `CLAUDE.md` (Deployment), `apps/web/wrangler.toml` |

The two **required** checks on `main` are `pytest — mock mode (Python 3.11)` and `migration apply — real Postgres 16`
(`.github/workflows/backend-ci.yml`). Everything else, the smoke runs, the screen walk, the image build, the
dependency audit, is informational.

**Because the order is not guaranteed, the database and the code are routinely out of step for a few minutes,
and the system is built to tolerate one direction of it:**

* **The database ahead of the code** (the migration landed, the deploy has not yet, or failed) is the ordinary,
  safe case. Migrations are additive, so older code runs against a newer schema. A failed Render deploy leaves the
  *previous* image serving while the migration job still applies that commit's migrations, so this can last until
  somebody deploys by hand (`apps/api/main.py`, the `_lifespan` docstring, records this happening for weeks).
* **The code ahead of the database** (the deploy landed, the migration is late or red) is the dangerous one.
  `/health` goes 503 `schema_drift` and says so, and the guard re-checks every two minutes so it clears by
  itself once the migration lands (`apps/api/core/schema_guard.py`). Tables and functions the code calls that the
  database lacks are named in `schema_objects` and, since 17-12-2026, turn `/health` red the same way.

## 2. Before merging something that can hurt

None of this is enforced; it is what to do on purpose.

1. **A migration**: read it as if it runs tonight against the live database, because it does. Additive and
   idempotent: `ADD COLUMN IF NOT EXISTS`, nullable or with a safe default, no data rewrite, no `DROP`, no policy
   removed. `python scripts/db/apply_migrations.py --dry-run --json` (from `apps/api`) shows how each pending file
   would run, and which would not be wrapped in a transaction (`not_atomic`, with its reason).
2. **A migration touching a hot table** (`journal_lines` and the like) holds its locks until it ends; keep it short
   and few in statements, or split it (`docs/deploy-migrations.md`, "What the wrapper costs").
3. **Say how it would be undone in the pull request.** If the honest answer is "it cannot be", say that, and
   say what the owner is accepting.
4. **Do not merge it on a deadline day** if it can wait: the 7th, the 11th and the 20th of the month, the
   advance-tax dates and 31 July are the days a CA is working in the product
   (`apps/api/domain/compliance_engine.py` is the authority for every date). A recommendation, not a rule.
5. **After it merges**, watch the migration job, then `/health` and `/ready`, then run the API smoke by hand
   (Actions, API smoke, Run workflow). The smoke run **skips green** when its secrets are not set, so check its
   log says it ran.

## 3. Rolling back the API

**First, the switches that are the rollback and need no new build.** Several behaviours are controlled by an
environment variable in Render's dashboard, and flipping one is faster and safer than reverting code: the service,
Environment in the left pane, change the value, then **Save and deploy** in the save menu, which restarts the
service on the build it already has. **Save only** changes nothing until the next deploy (Render's documentation,
read 26-12-2026). None of them needs a code change:

| to undo | set | effect | where it is written |
|---|---|---|---|
| per-user database access causing denials | `USE_USER_JWT=false` | the API queries as `service_role` again (RLS bypassed: this is a security downgrade, so it is a decision, and it logs an ERROR at boot) | `docs/PHASE_5_2_WS3_USE_USER_JWT_RUNBOOK.md`, `apps/api/core/security_posture.py` |
| MFA locking people out | `REQUIRE_MFA=false` | MFA no longer enforced; logs at ERROR at boot | `render.yaml`, `apps/api/core/security_posture.py` |
| a retired or failing AI model | `GROQ_TEXT_MODEL`, `GROQ_TEXT_MODEL_FALLBACK`, `GEMINI_VISION_MODEL`, `GEMINI_VISION_MODEL_FALLBACK` | the next call uses it, once the service has restarted (Save and deploy) | `apps/api/domain/ai/groq_text.py` |
| the practice's own mail misbehaving | `PRACTICE_MAIL_ENABLED` unset or `false` | nothing is sent, nothing is logged as sent; in-app notices continue | `render.yaml` |
| the filing walk-throughs | `ENABLE_FILING_SIMULATION=false` | the demo walk-throughs stop | `render.yaml` |
| multi-currency | `MULTI_CURRENCY_ENABLED` unset | everything is INR-only | `render.yaml` |
| the scheduler misfiring | `ENABLE_SCHEDULER=false` | the in-process jobs stop | `render.yaml` |

**Rolling back a deploy** (Render; its documentation read 26-12-2026, the steps never run):

1. Open the service `practicesync-api`, then its **Deploys** page. Find the **last deploy that was
   healthy**, the one before the change that broke it.
2. Click its **Rollback** button, then **Rollback to this deploy** on the page that opens. A greyed or missing button
   means the build is no longer kept: the workspace plan keeps the last few (5 on Hobby), and a free service's old
   build is deleted 7 days after it was made. Then the way back is step 6.
3. Wait for it to report live. `/health` must answer 200; then `/ready` must answer 200.
4. **The rollback switches Render's automatic deploys off, even if it fails.** That does not hold back this
   repository's own deploys: `backend-ci.yml` asks Render to deploy through a deploy hook after each merge's
   migrations, and Render documents no stop on a hook. So **the next backend merge puts the newest `main` back live**,
   breakage included, unless step 6 is done first. If automatic deploys were on, turn them back on when the fix is
   live: the service, Settings, Auto-Deploy.
5. Run the API smoke by hand and read that its log says it ran.
6. **Make the rollback durable in git**, before any other backend merge: `git revert` the
   offending commit on a branch and merge it. A revert is a new commit and is itself a release (§1).

**What a rollback of the API does not undo:**

* **Any migration the bad release carried.** It stays applied. The older code now runs against a newer schema,
  which is the safe direction (§1). If the *migration* is what is wrong, see §4.
* **Anything the bad release wrote.** A wrongly posted journal is corrected by an append-only reversal through the
  normal screen, never edited or deleted by hand.
* **Environment changes, for good.** The rolled-back deploy runs with the environment variables it had when it was
  made, and the saved ones are untouched, so the next ordinary deploy brings today's values back.

## 4. A migration that is red, or wrong

* **Red.** Each file runs in one transaction with its tracking row, so a failure leaves nothing behind (except the
  ten baseline files and any file reported `not_atomic`). The failure is **remembered** and keeps the pipeline red
  until it is cleared: fix the file in a new commit, or `--retry-failed` if the cause was the environment, or
  record a hand-applied migration. `docs/deploy-migrations.md` has the three paths and the SQL.
* **Applied and wrong.** **Never edit an applied migration**: production matches on its checksum, so an edit is a
  different file and re-runs. Write a **new** migration that corrects it, derived from the one that last defined
  the thing, found by number (`CLAUDE.md`, Migrations: `CREATE OR REPLACE FUNCTION` replaces the whole body).
* **`*_rollback.sql`.** Some migrations have one beside them. **Nothing applies them**: the runner excludes them
  and they are read by tests (`apps/api/tests/test_migration_numbering.py` and the real-Postgres tests). Running
  one against production is a deliberate hand action, and is as risky as the migration it undoes.
* **Data was damaged.** That is a restore question, and the answer to "is there a backup" is
  `docs/operations/incident-runbook.md` §6, which says nothing has been confirmed.

## 5. Rolling back a site (Cloudflare Pages)

`apps/web` and `apps/marketing` are separate Pages projects and are rolled back **separately**.

1. Cloudflare dashboard, Workers & Pages, the project (`practicesync-ai` for the product), Deployments.
2. In All deployments, find the last good **Production** one, open its three-dot menu, choose **Rollback to this
   deployment** and confirm (Cloudflare's documentation, read 26-12-2026). Deployments older than 30 days are deleted,
   except the 100 most recent and the current one, and a deleted one cannot be rolled back to.
3. Verify with the `Live pages` workflow (Actions, Live pages, Run workflow, leave the URL blank for production):
   it asks the live site for every page under a client, health or relationships address.

**What it does and does not do:**

* **The whole earlier build comes back**, including the `NEXT_PUBLIC_*` values baked into it. Changing a build
  variable needs a **new build**; a rollback cannot do it, and a variable edited since is not part of the old bundle.
* It restores that build's Pages Functions, which answer every page under `/clients/<id>/…` (`CLAUDE.md`,
  Deployment). A build from before 19-12-2026 also carries the retired `_redirects` file, whose 100-rule budget
  failed silently (`docs/operations/post-mortems.md` row 9). Either way, after any rollback request a deep link
  under `/clients/<id>/…` and **reload** it.
* **Front end and API are deployed independently**, so a rolled-back site may be talking to a newer API, or a
  newer site to a rolled-back API. The browser's list and object guards (`lib/api/shape.ts`) exist because the
  front end is routinely live before the backend that serves its new fields. If you roll back one side, look at
  the other.

## 6. What was verified, and what was not

* Checked against the repository: the pipeline in §1, the switches in §3, the migration behaviour in §4, and that
  every file named here exists (a test reads this document's paths).
* Read in the vendors' own documentation on 26-12-2026 (POST-C-022): Render's Deploys page, Rollback, its effect on
  automatic deploys, the save menu of an environment edit and the deploy hook; Cloudflare Pages' Deployments and
  Rollback.
* **Not verified: any of these steps on our own services.** None has been run.
* **Not verified: that a rollback works end to end.** The table-top in `docs/operations/incident-runbook.md` §10
  is where that is found out.
