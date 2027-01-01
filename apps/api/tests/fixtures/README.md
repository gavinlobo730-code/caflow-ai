# production_schema_2026-09-03.json

A point-in-time capture of the live database's `public` schema — every column,
its type, nullability and default — taken on 31 August 2026 with the query
`scripts/db/schema_snapshot.py` exports as `INTROSPECT_SQL`.

`test_schema_matches_production_pg.py` compares a database built from the
migrations against it, and fails if any column is REQUIRED in production while
the migrations call it optional. That is the direction that has caused real
damage: code written from the migrations omits the column, passes every check
here, and has every insert rejected there.

## It is a snapshot, and it goes stale

Deliberately. It records what production looked like on one day, so the check
runs in CI without production credentials. A column added to production
out-of-band after that date is invisible to it.

Refresh it by re-running the introspection against the live database and
replacing this file in a commit of its own, so the diff shows what moved in
production rather than burying it inside a feature change. `docs/schema-drift.md`
has the commands.

## Refreshed 31 August 2026, after migration 293

293 converged the seventeen columns whose TYPE differed between the migrations
and production. Ten of them changed on production's side, so this file went
stale the moment it applied.

It was refreshed WITHOUT a full re-capture, because this session had no direct
libpq route to production — only a SQL console. Editing a snapshot by hand is
normally the wrong thing to do, so the edit was made and then PROVED equivalent
to a re-capture rather than trusted:

    -- in production
    SELECT md5(string_agg(
             table_name||'|'||column_name||'|'||data_type||'|'||is_nullable
             ||'|'||COALESCE(column_default,''),
             E'\n' ORDER BY table_name, column_name))
    FROM information_schema.columns WHERE table_schema = 'public';

The same string was built from this file and hashed the same way. Both sides:
f8a3570e1c53c5f6772673509536cd39, over 3,606 columns in 249 tables. That covers
every column, not only the ten touched, so an unrelated change made in
production out-of-band would have shown up as a mismatch.

Prefer a real re-capture when a libpq DSN is available. Use this route only
where one is not, and only with the checksum shown — an unverified hand edit to
this file would silently weaken every assertion that reads it.

## Refreshed again, 31 August 2026, after migration 294

294 added the 31 columns the migrations declared and production did not have —
the drift category this file's own check had, wrongly, treated as harmless. Four
features were failing in production because of them; see
test_schema_matches_production_pg.py's docstring.

Same route as the 293 refresh and the same proof: the 31 entries were copied
from the migration-built template (294 made production match it), then the whole
file was hashed against production the same way. Both sides
28b0a6f294089a9c269c198cb053eedd, over 3,637 columns in 249 tables — 3,606 + 31.

columns_missing_from_live is now asserted, and went 32 -> 1. The survivor is
clients_external.is_test: clients_external is a VIEW on both sides whose two
definitions select different columns. The assertion excludes views by asking the
database which relations are views, never by naming them, so a table cannot fall
through it.

## Refreshed 9 September 2026 (01:20 IST), after migration 343

Twelve migrations had landed since the last capture (332, 333, 334, 335, 339,
340, 341, 342, 343 touch columns; 336, 337, 338 do not), and
`ADDED_AFTER_THE_SNAPSHOT` in `tests/production_types.py` had grown to 41
entries working around them — one over the cap its own guard sets, which is
what forced the refresh rather than another entry. It is back to 3, all of them
migration 344, which is genuinely in flight.

Same constraint as the 293/294 refreshes and the same proof. This session has
no libpq route to production — port 5432 is not reachable from the container,
only the SQL console is — so the file was rebuilt from a DELTA rather than a
full re-capture:

1. the local file was hashed with the format below and reproduced the recorded
   `c4ad4bb0377e158edfe042fc589b0fbb` exactly, which is what proves the local
   string format is the same question production is being asked;
2. production's table list was diffed against the file's — two new tables,
   `epfo_ecr_filings` (335) and `gstr2b_reconciliations` (341), and none
   missing;
3. the ten tables named by migrations 332-343 were re-read in full (278
   columns) and REPLACED wholesale, not merged column by column, so a column
   DROPPED from one of them would disappear here too;
4. the rebuilt file was hashed the same way and compared with production.

Both sides `dff5c56db004d43f0cd6c4dc3d193124`, over **3,999 columns in 270
tables** — 3,931 + 68. That covers every column, not only the ten tables
touched, so an unrelated out-of-band change anywhere in the schema would have
failed the comparison rather than passing silently. The script asserts the hash
before writing, so a mismatch leaves the old file in place.

    -- in production
    SELECT md5(string_agg(
             table_name||'|'||column_name||'|'||data_type||'|'||is_nullable
             ||'|'||COALESCE(column_default,''),
             E'\n' ORDER BY table_name, column_name))
    FROM information_schema.columns WHERE table_schema = 'public';

Prefer a real re-capture when a libpq DSN is available.

# production_guards_2026-09-03.json

The same idea for the OTHER half of a schema: every table's RLS switch, every
policy (kind, command, roles, and an md5 of its USING / WITH CHECK), and every
constraint (type and an md5 of its definition), captured from production at
02:15 IST on 3 September 2026 with `scripts/db/guard_snapshot.py`'s
`GUARD_SQL`. 257 tables, 597 policies, 1,116 constraints.

`test_guards_match_production_pg.py` compares a database built from the
migrations against it and fails on the four directions that break something:
RLS off in production, a RESTRICTIVE policy missing there, a table with declared
policies and none there, and a CHECK constraint admitting different values
there. The first run's findings, and what migration 316 did about them, are in
`docs/audits/2026-09-03-guard-drift-first-run.md`.

## It was assembled from six SQL-console slices, and proved equal to one capture

This session had no libpq route to production, so the rows were pulled through
the Supabase SQL console in six pieces (RLS; policies split at `m`; constraints
split at `f` and `p`) and normalised with the same `normalise()` the script
uses. That is a hand assembly, so it was proved rather than trusted: production
was asked for

    md5(string_agg(kind||'|'||tbl||'|'||name||'|'||detail||'|'||expr_md5,
                   E'\n' ORDER BY kind, tbl, name))

over `GUARD_SQL`'s rows, and the same string was built from this file. Both
sides: `4815504f83ec550027c05bfd2b41cd2e` over 1,970 rows. The hash is recorded
in the `.meta.json` as `guards_md5` so the next refresh can be checked the same
way.

## The hash folds one rewrite out

Production carries `( SELECT auth.uid() AS uid)` in some policy expressions
where the migrations carry `auth.uid()` — the Supabase linter's initplan
rewrite, same predicate — and, since migration 525, every policy that asked who
is calling (`get_my_firm_id()`, `get_my_role()`, `get_my_user_id()`,
`my_internal_client_id()`, `my_permission(...)`, `my_role_at_least(...)`) carries
the same wrapper, and since migration 526 every call of `can_access_client((<column>)::text)`
is written as a set-based test that asks `my_assigned_client_ids()`. `GUARD_SQL` folds all of
them back before hashing (the wrapper to the bare call, the set-based test to the call), on both
sides, so a refresh taken with an older `GUARD_SQL` would NOT compare cleanly.
The 2026-09-03 snapshot predates the wider fold: `client_health_scores` and
`client_health_overrides` (`firm_isolation`, written wrapped by migration 046)
show as informational `policies_differ` lines until it is captured again.
Always capture with the query the script exports today.

## Refreshing

Same rules as the schema fixture: re-run `GUARD_SQL` against production
(`python3 scripts/db/guard_snapshot.py --dsn "$PRODUCTION_DSN"`, or the console
route above with its checksum), replace both files in a commit of their own,
and set `applied_through_migration` to production's `max(filename)` in
`schema_migrations` at that moment. The PG test excuses guards named by
migrations above that mark — and refuses to run if the repository is more than
ten migrations ahead of it, so a stale fixture cannot quietly excuse a
regression.


# Refreshed 3 September 2026, after migrations 316-321

Both fixtures were re-captured together once 321 had applied to production, and
both were renamed to the capture date. `test_schema_matches_production_pg.py`
now reads `production_schema_2026-09-03.json`; the 31 August pair is deleted
rather than kept, because two snapshots of the same database invite reading the
wrong one.

The route was the SQL console again, so both were PROVED equal to a real
capture rather than trusted — production computed the checksum over its own
rows and the same string was rebuilt from each file:

| Fixture | Rows | md5 |
|---|---|---|
| schema | 3,831 columns in 262 tables | `631a40fb659ae2bfef9681997dfa0a99` |
| guards | 2,005 (257 rls, 597 policies, 1,151 constraints) | `be61568f04f874451f52245b7cb5c3dd` |

`applied_through_migration` is 321 in both metas, which is also the repository's
highest migration — so the in-flight exclusion currently excuses nothing, which
is the state it should be refreshed back to.

## What the refresh showed

Most of what the checks had been reporting was staleness, and saying so with
numbers is the point of recording this:

| Category | Against the stale fixture | Against the fresh one |
|---|---|---|
| `constraints_missing_from_live` | 35 | **0** |
| `check_constraints_differ` | 3 | **0** |
| `unique_constraints_missing_from_live` | 2 | **0** |
| `columns_missing_from_live` | 39 | **1** |
| `tables_missing_from_live` (schema) | 20 | **7** |
| `policies_only_in_live` | 23 | 16 |
| `policies_missing_from_live` | 19 | 12 |

What survives is all known and documented:

* the single column is `clients_external.is_test`, on a VIEW, which the test
  excludes by asking the database which relations are views;
* the seven tables are migration 067's never-applied set, repointed away from
  by 252 and queried by no router;
* the 16 policies only production has are exactly the deliberate exclusions
  from migration 319 — seven duplicate `ai_*`, eight legacy `firm_iso_wf_*`
  keyed on a setting nothing sets, and `audit_log_own_firm`;
* the 12 the migrations declare and production lacks are the rename set the
  first-run audit describes — production guards those tables under different
  policy names, and no table is left without a policy (asserted).

## Both refreshed 4 September 2026, after migrations 322-331

The bank-entry work (322-324) and payroll v1 items 2-8 (325-331) all landed on
production between the 3 September capture and this one, and
`test_guards_match_production_pg.py::test_the_in_flight_exclusion_cannot_excuse_everything`
said so: the guards fixture had fallen ELEVEN migrations behind the repository,
one past the ten it allows. That assertion is the ratchet working — past ten,
the in-flight exclusion stops being a courtesy for the migration in the PR and
starts excusing real drift.

Same console route as the 293 and 294 refreshes, and the same proof, because
this session had no libpq DSN to production either. Both files were captured
through the Supabase MCP `execute_sql` tool in pages, reassembled locally, and
the reassembly HASHED against production before either file was written:

    -- guards, exactly as guard_snapshot.py's GUARD_SQL orders them
    md5(string_agg(kind||'|'||tbl||'|'||name||'|'||detail||'|'||expr_md5,
                   E'\n' ORDER BY kind, tbl, name))
    -- schema, exactly as schema_snapshot.py's INTROSPECT_SQL orders them
    md5(string_agg(table_name||'|'||column_name||'|'||data_type||'|'
                   ||is_nullable||'|'||COALESCE(column_default,''),
                   E'\n' ORDER BY table_name, column_name))

    guards  10a18316ae164d347b1c83d1212a6ff8   2,096 rows
    schema  c4ad4bb0377e158edfe042fc589b0fbb   3,931 columns in 268 tables

Both matched. That check is not decoration here: a console pages its results,
and a dropped or truncated page is exactly the failure this route invites. A
short capture cannot hash equal, so the hash is what makes the paging safe.

Everything moved in one direction. RLS tables 257 -> 263, policies 597 -> 619,
constraints 1,151 -> 1,214, columns 3,831 -> 3,931 in 262 -> 268 tables, and
NOTHING was dropped: no table, column, policy or constraint present on 3
September is absent now. That is what ten additive migrations should look like,
and it is worth stating, because a refresh that quietly lost a guard would read
in the diff as a smaller file rather than as a regression.

`applied_through_migration` moves 321 -> 331 in both metas. 332 is the migration
in flight in the PR that follows this one.

## Guards refreshed 10 September 2026, after migrations 342-351

The same ratchet fired again, for the same reason and at the same threshold:
adding migration 352 put the repository ELEVEN migrations ahead of the guards
fixture's mark of 341, and
`test_guards_match_production_pg.py::test_the_in_flight_exclusion_cannot_excuse_everything`
refused it. Past ten, the in-flight exclusion stops being a courtesy for the
migration in the PR and starts excusing real drift.

**Only the guards file moved.** The schema fixture's mark is 343 and its test
carries no ten-migration gate, so refreshing it here would have been an
unrelated change riding along in a feature commit. It is left for a commit of
its own.

Route and proof as before — the Supabase MCP `execute_sql` console, no libpq
DSN — but done as a DIFF rather than a full re-capture, because the whole
snapshot is 322 KB of JSON and paging that through a console is exactly the
route the hash exists to make safe:

1. per-TABLE digests were taken from production (265 rows, ~13 KB) and computed
   locally from the fixture the same way;
2. they agreed on 251 of 265 tables, so only the other **14** were fetched in
   full — `fixed_assets`, `fixed_deposits`, `loans`, `purchase_credit_notes`,
   `purchase_payments`, `receipts`, `sales_debit_notes`, `tds_certificates`,
   `tds_challans`, `tds_deductions`, `tds_returns`, `vendors`,
   `year_end_engagements`, `year_end_review_events`;
3. those tables' entries were replaced wholesale and the WHOLE file was then
   hashed the way the meta records:

    md5(string_agg(kind||'|'||tbl||'|'||name||'|'||detail||'|'||expr_md5,
                   E'\n' ORDER BY kind, tbl, name))

    rebuilt    f650e3579b016c5b263b91db5585007a   2,150 rows
    production f650e3579b016c5b263b91db5585007a   2,150 rows

The hash covers all 2,150 rows, not the 181 that were replaced, so an unrelated
change made in production out-of-band would have shown up as a mismatch. The
same reconstruction against the OLD file reproduced its recorded
`5c8cbdffbeb9e741f7888eea0cd72fbf` first, which is what makes the method itself
trustworthy rather than merely self-consistent.

Policies 623 -> 641 and constraints 1,234 -> 1,244; RLS unchanged at 265 tables.

Three entries moved in a direction worth naming, because a refresh that quietly
LOST a guard would read in the diff as a smaller file rather than as a
regression, and two guards did disappear here:

* `purchase_credit_notes_firm_id_credit_note_no_key` and
  `sales_debit_notes_firm_id_debit_note_no_key` were REPLACED, not dropped —
  migration 350 widened both unique keys from (firm, number) to
  (firm, client, number) so a second client can raise a note with a number the
  first has used. Both `..._firm_client_..._key` successors are in the new file.
* `year_end_review_events_event_type_check` changed definition, with
  `year_end_engagements_reopened_by_fkey` added beside it — migration 349's
  reopen path.

The eighteen new policies are the role-aware write guards of 342-348 on the
TDS, loan and fixed-deposit tables. Nothing else moved.

`applied_through_migration` moves 341 -> 351 in the guards meta. 352 is the
migration in flight in the PR that carries this refresh.

## Refreshed 10 September 2026, after migration 358

Fifteen migrations had landed since the 343 snapshot and `production_types.
ADDED_AFTER_THE_SNAPSHOT` had grown to NINE — one past its own cap, which is the
cap doing exactly what it is for. The alternative on offer was raising the cap,
which is the thing that check exists to prevent.

Same route as the 293 and 294 refreshes, and the same proof, because this
session still has no libpq DSN to production — only the Supabase MCP console.
Rather than editing by hand, the thirteen tables that migrations 344-358 touch
were RE-CAPTURED whole with `INTROSPECT_SQL` restricted to those tables, and
their entries replaced wholesale. Four of the thirteen were tables the snapshot
had never seen at all: `ais_records`, `ais_reconciliations`, `ais_uploads` and
`income_tax_asset_blocks`.

The proof is the same global checksum, over EVERY column and not only the ones
touched — so a change made in production out-of-band, or a table the
migration-file scan missed, would have shown as a mismatch:

    -- in production
    SELECT md5(string_agg(
             table_name||'|'||column_name||'|'||data_type||'|'||is_nullable
             ||'|'||COALESCE(column_default,''),
             E'\n' ORDER BY table_name, column_name))
    FROM information_schema.columns WHERE table_schema = 'public';

Both sides: `032ab2c4faf8496eefc6ff2fae0148a1`, over 4,081 columns in 274
tables. The rule was validated first by rebuilding the OLD fixture's string the
same way and reproducing its recorded `dff5c56db004d43f0cd6c4dc3d193124` — so
the checksum is comparing the two databases and not two spellings of one.

The FILENAME still says 2026-09-03. `production_types.py` picks the newest
`production_schema_*.json` by glob, and renaming this one would silently orphan
`production_guards_2026-09-03.json`, which is a separate capture on its own
cycle. The capture date is in the `.meta.json`.

## Guards refreshed 11 September 2026, after migration 361

The guards fixture was eleven migrations behind — 351 against a repository at
362 — and `test_the_in_flight_exclusion_cannot_excuse_everything` refused to run
past ten, which is the ratchet doing what it is for. The in-flight exclusion
excuses any guard a migration ABOVE the mark names, so a fixture eleven
migrations back was excusing eleven migrations' worth of policies and
constraints, including ones that had long since applied. Widening the cap would
have bought a green test and kept the blind spot.

Same console route as the 293, 294 and 343 refreshes, and the same proof, since
this session still has no libpq DSN to production. `GUARD_SQL` was run
unmodified and paged — four overlapping pages of 560-920 rows, ordered
`kind, tbl, name` — and the pages reassembled locally into `normalise()` shape.
Overlapping rows were asserted identical across pages rather than
last-one-wins, so a page boundary cannot hide a row.

The proof is production's own checksum over `GUARD_SQL`'s rows:

    md5(string_agg(kind||'|'||tbl||'|'||name||'|'||detail||'|'||expr_md5,
                   E'\n' ORDER BY kind, tbl, name))

Both sides: `b24c31c3a5d62a18405c37be11d20700`, over 2,220 rows — 270 RLS
switches, 661 policies, 1,289 constraints (was 265 / 641 / 1,244).

**The diff is 280 insertions and ZERO deletions.** Every guard the 351 capture
held is still in production, with the same permissive/restrictive flag, the
same command, the same roles and the same expression hash. Nothing drifted and
nothing was dropped; the fixture was only short of what migrations 352-361
added.

`applied_through_migration` moves 351 -> 361. 362 is the migration in flight in
the PR that carries this refresh.

## Guards refreshed 13 September 2026, after migration 371

Eleven behind again — 361 against a repository at 372 — and the same ratchet
refused, for the same reason it exists. Migration 372 (`fixed_assets.rule_43_use`)
is the one in flight in the PR that carries this refresh.

**A DIFFERENT ROUTE FROM THE FOUR REFRESHES ABOVE, and it is worth recording
because it is cheaper and the proof is identical.** Those paged `GUARD_SQL` and
reassembled every row. This one did not move 2,265 rows at all:

1. Production's own `guards_md5` and per-kind counts were read first — 272 RLS
   switches, 674 policies, 1,319 constraints, `ffe6cb9b930d73618ee66fcbd42d12f8`.
2. The thirteen tables migrations 362-371 touch were read in full and their
   `(kind, table)` groups REPLACED wholesale in the fixture — a replace and not
   a merge, so a constraint production has dropped disappears here too.
3. The result was hashed the same way and compared to (1).

That third step is what makes the shortcut safe: the checksum covers all 2,265
rows, so a change in any table the patch did NOT touch would have failed it.
It did fail once, and usefully — the first attempt sorted the JOINED row
strings rather than the `(kind, tbl, name)` TUPLE, which orders
`x|a_b|…` against `x|a|…` differently because `|` sorts after a letter. The
per-`(kind, initial)` comparison that located it found zero content
differences, which is how the mismatch was identified as ordering rather than
drift. **Sort the tuple, not the string.**

`applied_through_migration` moves 361 -> 371. The counts move 270/661/1,289 ->
272/674/1,319: two new tables (`statutory_remittances`,
`payroll_loan_recoveries`), thirteen new policies (three on the first, four on
the second, and migration 370's six assignment-scope policies), thirty new
constraints. Zero deletions again, and no expression hash changed anywhere.

The COLUMN snapshot is deliberately NOT refreshed here. It sits at 358 and its
own test has no ten-migration cap, because the columns added since are declared
one by one in `production_types.ADDED_AFTER_THE_SNAPSHOT` — a list somebody
must edit, which is its own ratchet. Refreshing it is a separate capture on its
own cycle, as the note in its `.meta.json` says.

## Refreshed 13 September 2026 (16:40 IST), after migration 373

`ADDED_AFTER_THE_SNAPSHOT` had reached NINE migrations — one over the cap its
own guard sets — and five of them (359, 364, 368, 372, 373) were not "in
flight" at all: they were merged, applied, and only the snapshot was stale.
That is the cap working exactly as written, for the second time: it says
refresh, not add a tenth entry.

Route again: no libpq to production, only the SQL console. So the twelve tables
that had moved were taken from a MIGRATION-BUILT template and then PROVED equal
to production rather than trusted:

1. the local file was hashed with the format below and reproduced the recorded
   `032ab2c4faf8496eefc6ff2fae0148a1` exactly, which is what proves the local
   string format is the same question production is being asked;
2. production's PER-TABLE digest (`count(*)` and an md5 of each table's own
   columns) was pulled for all 277 tables and diffed against the file. Three
   tables were new — `payroll_loan_recoveries`, `statutory_remittances`,
   `tds_lower_deduction_certificates` — nine differed, and none were missing.
   Asking per table rather than per migration is what makes step 3 exhaustive:
   a table nobody remembered a migration touching would still show up here;
3. a scratch database was built from migrations 001-373 (`--with-compat
   --only-schema --continue-on-error`, the same shape CI builds), and its
   per-table digest for those twelve **matched production's byte for byte**.
   So the twelve were taken from it and REPLACED wholesale, not merged column
   by column — a column DROPPED from one of them would disappear here too;
4. the rebuilt file was hashed the same way and compared with production.

Both sides `337e17e6246ef4b49d129934d61219cb`, over **4,137 columns in 277
tables** — 4,081 + 56. That covers every column, not only the twelve tables
touched, so an unrelated out-of-band change anywhere in the schema would have
failed the comparison rather than passing silently. The rebuild asserts the
hash BEFORE writing, so a mismatch leaves the old file in place.

    -- in production
    SELECT md5(string_agg(
             table_name||'|'||column_name||'|'||data_type||'|'||is_nullable
             ||'|'||COALESCE(column_default,''),
             E'\n' ORDER BY table_name, column_name))
    FROM information_schema.columns WHERE table_schema = 'public';

The diff is 286 insertions and NO deletions, which is the second check on step
3: every table that moved gained columns and none lost any.

`production_guards_2026-09-03.json` is NOT refreshed with it. It was captured
separately earlier the same day at migration 371, and its own in-flight
exclusion covers 372 and 373. The two run on their own cycles — which is why
the capture date lives in each `.meta.json` rather than in the filename.

## Both refreshed again, 13 September 2026 (21:20 IST), after migrations 374-381

Twice in one day, and the second time is the interesting one. The schema
fixture had been refreshed that afternoon to production's mark of **373**,
which was right at the time; PR #523 then merged and the production job
applied **374-381** within the hour. By evening the guards fixture — untouched
since 11:27, at mark **371** — had fallen ELEVEN migrations behind the
repository, and
`test_guards_match_production_pg.py::test_the_in_flight_exclusion_cannot_excuse_everything`
said so. That is the ratchet working exactly as the 4 September note describes:
past ten, the in-flight exclusion stops being a courtesy for the migration in
the PR and starts excusing real drift.

`ADDED_AFTER_THE_SNAPSHOT` was saying the same thing from the other side —
nineteen entries over six migrations, working around columns production had
had for hours.

Same console route as every refresh since 293, and the same proof. This
session has no libpq DSN to production, so each file was rebuilt from a DELTA
and the reassembly HASHED against production BEFORE anything was written (the
scripts raise on a mismatch, leaving the old file in place):

1. the local file was hashed with the format recorded in its own `.meta.json`
   and reproduced it exactly — which is what proves the local string is the
   same question production is being asked;
2. every table migrations 372-381 touch was re-read IN FULL and replaced
   wholesale, not merged row by row, so a column or constraint DROPPED from
   one of them disappears here too;
3. the rebuilt file was hashed the same way and compared with production.

| Fixture | Delta re-read | Rows | md5 |
|---|---|---|---|
| schema | 15 tables, 359 columns | 4,237 columns in 284 tables | `e764f1bd44aa5cafe1c2e4eaa1fd8dda` |
| guards | 16 tables, 203 rows | 2,356 (279 rls, 693 policies, 1,384 constraints) | `111977fa54589d4f31096fd92a2223ee` |

Both hashes cover EVERY row, not only the tables touched, so an unrelated
out-of-band change anywhere would have failed the comparison rather than
passing silently.

`applied_through_migration` is 381 in both metas, which is production's
`max(filename)` in `schema_migrations` at the moment of capture.
`ADDED_AFTER_THE_SNAPSHOT` is back to the migrations this branch has not
merged yet.


# Schema fixture refreshed 1 October 2026 (23:33 IST), after migration 470

`ADDED_AFTER_THE_SNAPSHOT` in `tests/production_types.py` had grown to 49 entries
over twenty-two migrations (382-461) — nine over the cap its own guard sets
(`test_the_post_snapshot_list_stays_short_and_names_its_migrations`), which is
what forced a refresh rather than another entry. Production had by then applied
through `470_only_a_partner_may_write_a_manual_exchange_rate.sql`.

Only `production_schema_2026-09-03.json` and its `.meta.json` were refreshed; the
**guards fixture was deliberately left at 381**. Its own test measures staleness
by what the in-flight exclusion SHIELDS (at most eight of production's own
tables), not by how far behind the mark is, and it passes; refreshing it is a
separate capture on its own cycle.

Same constraint as the earlier refreshes (no libpq route, only the SQL console)
and the same proof, with one change worth knowing: the checksum is taken with
`ORDER BY table_name COLLATE "C", column_name COLLATE "C"` on production's side,
so it does not depend on the database's default collation (under en_US an
underscore sorts differently from Python's code-point order and the two would
not agree):

1. production's per-table `(column count, md5)` was compared with the same
   fingerprint computed from the old file — 47 new tables, 23 changed ones and
   none removed;
2. those 70 tables (1,456 columns) were re-read in full, in five slices, and
   REPLACED wholesale, so a column dropped from one of them would disappear here
   too;
3. every one of the 331 tables in the rebuilt file was compared with production's
   own fingerprint (no mismatch, none extra), and the whole file was hashed.

Both sides `9bc498d0c90ca0ff8a946641eebb58b2`, over **5,108 columns in 331
tables**. The query, run in production:

    SELECT md5(string_agg(
             table_name||'|'||column_name||'|'||data_type||'|'||is_nullable
             ||'|'||COALESCE(column_default,''),
             E'\n' ORDER BY table_name COLLATE "C", column_name COLLATE "C"))
    FROM information_schema.columns WHERE table_schema = 'public';

Every entry at or below the new mark was deleted from `ADDED_AFTER_THE_SNAPSHOT`;
what remains is migration 474's ten `gstr3b_returns` columns, which is genuinely
in flight.

# Schema fixture refreshed 28 October 2026 (22:40 IST), after migration 557

`ADDED_AFTER_THE_SNAPSHOT` in `tests/production_types.py` held thirteen entries over nine migrations (474 to 557) and the snapshot sat
at production's mark of 470. Migrations 556 and 557 reached production between 22:25 and 22:40 IST (not applied at 22:25, applied at 22:39) and the ledger line that asked for this
(POST-A-351) was waiting for them, so the file was refreshed to **557**. `production_guards_2026-09-03.json` is NOT refreshed with it:
it runs on its own cycle, and its in-flight exclusion is judged against its own mark.

Same constraint as every refresh since 293: no libpq route to production, only the SQL console. So the file was rebuilt from a DELTA and
the reassembly was hashed against production BEFORE anything was written to the repository:

1. production's PER-TABLE digest (an md5 of each table's own columns, ordered by column name in C collation) was pulled for all 337
   tables and diffed against the file. Six tables were new (`ai_firm_budgets`, `email_outbox`, `email_suppressions`, `firm_lock_pins`,
   `gst_credit_ledger_openings`, `scheduler_claims`), thirteen differed (`ai_messages`, `ai_recommendations`, `ai_summaries`,
   `billing_schedules`, `fixed_assets`, `fixed_deposits`, `gstr3b_returns`, `income_tax_asset_blocks`, `payroll_employees`,
   `payroll_runs`, `payroll_slips`, `tasks`, `workflow_templates`) and none were missing. Asking per table rather than per migration is what
   makes the delta exhaustive: a table nobody remembered a migration touching would still have shown up;
2. those nineteen tables were re-read IN FULL and replaced wholesale, not merged column by column, so a column dropped from one of them
   disappears here too; the result matched production's whole-schema md5 `9cd82bf62f4ef6708afaab29fffd11d9` over 5,198 columns in 337
   tables exactly, at a moment when 556 and 557 had not yet applied;
3. once they had, the three tables they touch (`clients`, its view `clients_external`, `users`) were re-read in full and replaced, and
   the whole file was hashed again.

Both sides `b164e362b13a15648f57a55b872dd5b1`, over **5,197 columns in 337 tables** (5,198, less `clients.health_score` and the same column
on the view, plus `users.first_run_dismissed_at`). That covers every column, not only the tables touched, so an unrelated out-of-band change
anywhere in the schema would have failed the comparison rather than passing silently. The query, run in production:

    SELECT md5(string_agg(
             table_name||'|'||column_name||'|'||data_type||'|'||is_nullable
             ||'|'||COALESCE(column_default,''),
             E'\n' ORDER BY table_name COLLATE "C", column_name COLLATE "C"))
    FROM information_schema.columns WHERE table_schema = 'public';

The diff removes thirteen lines and every one is explained: the two `health_score` entries (migration 556 dropped the column and recreated
the view) and the `llama-3.3-70b-versatile` default on `ai_messages.model_used`, `ai_recommendations.model_used` and
`ai_summaries.model_used` (migration 516). Everything else is an insertion. `ADDED_AFTER_THE_SNAPSHOT` is empty: migration 558 adds no
column.


---

# rls_expected_access.json

NOT a snapshot of production. It is what the product INTENDS each of ten actors
to be able to select, insert, update and delete in each of the 89 tables the
browser reaches (plus the Storage buckets), one line per (table, actor), and it
is read by `test_rls_role_by_table_matrix_pg.py`, which observes the same cells
in a real Postgres and fails on any difference in either direction.

The cells where the database does something the product does not intend are
deliberately NOT in this file: it holds the intended value and
`DEVIATION_CLASSES` in that module holds the observed one and the reason.

Refresh it when a policy, a grant or a screen's table list changes on purpose:

    HARNESS_PG="host=127.0.0.1 port=5432 user=postgres password=postgres" \
      RLS_MATRIX_REGENERATE=1 pytest tests/test_rls_role_by_table_matrix_pg.py

That rewrites the file from observation (known deviations replaced by their
intended value) and skips. Then read `git diff` cell by cell: the file only means
something if each changed cell was judged, not copied. `test_the_expectation_
obeys_the_five_rules` refuses a file that waives one of the module's five rules.

## Refreshed 19 November 2026 (22:15 IST), after migration 766

`ADDED_AFTER_THE_SNAPSHOT` in `tests/production_types.py` had reached 39 entries for migrations 568-695 and its guard allows 40; migration 769 (the
provident fund pull request) took it to the cap and migration 770 (gratuity under the Code, which adds two columns) was one past it. That is the
signal the guard exists to give, so the schema fixture was refreshed to production's mark of 766 rather than the cap raised. All 39 entries went;
only 770's two remain, and 769's will join them when its pull request lands.

It is a real re-capture in effect, made through the Supabase console because this container has no libpq route to production, and the delta
route was proved against the whole schema rather than trusted:

    -- per table, in production, both sides ordered by C collation
    SELECT table_name, md5(string_agg(column_name||'|'||data_type||'|'||is_nullable||'|'||COALESCE(column_default,''),
                                       E'\n' ORDER BY column_name COLLATE "C")) FROM information_schema.columns
     WHERE table_schema = 'public' GROUP BY table_name;

The 348 per-table hashes were aligned against the same hash of every table in the old file (a sequence match, so a table added or dropped in
the middle shifts nothing), which named the tables that moved: 13 created (compliance_effort_estimates, the two e-commerce operator
amendment tables, the three fixed-asset verification and movement tables, the two GSTR-2B bulk-drop tables, journal_narration_templates,
login_sessions, nightly_exception_results, payroll_opening_positions and stock_effect_settlements), 2 dropped (compliance_entries and
compliance_tasks), and 23 altered. For the altered ones the same alignment ran per column, and only the 57 columns that differed were fetched
(new columns, and nine whose type, nullability or default moved: `brought_forward_losses.original_amount_paise` and `remaining_amount_paise`,
`eway_bill_records.taxable_value_paise` and three text columns, `itr_filing_versions.json_payload`, `tax_deduction_claims.claimed_amount_paise`
and `tax_disallowances.amount_paise`). The new tables were fetched whole.

The proof: the whole-schema hash of the rebuilt file, `4bea0b9b98513994a4b8f1f818a1545c`, equals production's over 5,376 columns in 348 tables
(old file: 5,197 in 337), with both sides ordered by C collation, and every one of the 348 per-table hashes matched production's before it was
written. The meta file records the mark (766, read from production's `schema_migrations`), the capture time and that hash.

The guards fixture (`production_guards_2026-09-03.json`, mark 381) is a separate capture on its own cycle and was not touched.

## Both refreshed 6 December 2026 (07:40 IST), after migration 809 (POST-B-299)

The guards fixture had stood at production's mark of 381 since 13 September, so the policies and constraints of 428 migrations were excused
rather than compared, and the schema fixture at 766 was 43 migrations behind. Both were refreshed together once 809 had applied to
production (checked there: `max(filename)` in `schema_migrations` is 809, the three scratch tables are gone, and all twelve format rules are
validated).

Same console route, and the same rule: assemble, then prove the whole file against production before writing it. This time the baseline was
a database built locally from every migration (`apply_migrations.py --with-compat --only-schema --continue-on-error`, the tests' own build),
so only what production holds differently had to be read from it:

1. production returned a short hash per table (the guard rows with `GUARD_SQL`'s folds, and the columns with `INTROSPECT_SQL`'s fields),
   ordered by C collation; the same hashes were taken from the local build, and production was handed the local list and asked which
   tables differ;
2. guards: 4,195 rows came from the local build unchanged. Twelve permissive `*_own_firm` / `firm_isolation` policies the migrations
   declare and production does not hold were removed, row security on `schema_migrations` and `schema_migration_failures` was set on (as it
   is in production), and the 37 rows of the seven tables only production has (`ai_memory_triggers`, `assignment_rules`,
   `pattern_anomalies`, `workflow_conditions`, `workflow_triggers`, `xbrl_tag_mappings`, `year_end_reports`) were read from production;
3. schema: the columns came from the local build, except the 24 tables whose columns differ in production and the seven tables only
   production has, which were taken from the previous (19 November, proved) capture of this file; the three tables only the migrations
   declare (`notes_to_accounts`, `year_end_checklists`, `year_end_reviews`) were left out, as production has none of them.

The proof, both sides ordered by C collation:

| Fixture | Rows | md5 |
|---|---|---|
| guards | 4,220 (350 rls, 1,796 policies, 2,074 constraints) | `35696593ce4af284e59b2ac5d1c7f325` |
| schema | 5,483 columns in 354 tables | `9b0a96cdd92b152445c4e33a69efa2a1` |

Production computed each over its own rows and the assembled file hashed equal before either was written. Since 19 November the schema lost
four tables (`compliance_calendar`, dropped by 804, and the three scratch tables 808 dropped) and gained ten. `ADDED_AFTER_THE_SNAPSHOT` in
`tests/production_types.py` is empty again: its thirteen entries for 769, 770, 776, 793 and 794 are in the snapshot now. Both metas record
the mark (809), the capture time and the hash; the `guards_md5` is now taken with C collation, like the schema's, so the next refresh asks the
same question.

## Both refreshed 17 December 2026 (12:45 IST), after migration 842 (POST-B-308, POST-A-379)

A full capture this time, not an assembly. Production was at 842 (checked there: `max(filename)` in `schema_migrations` is
`842_four_retired_tables_are_dropped.sql`), and both `INTROSPECT_SQL` and `GUARD_SQL` were run whole through the SQL console, read-only.
Each result was normalised with the snapshot script's own `normalise` and written with the same layout as before.

The proof, both sides ordered by C collation, production computing each hash over its own rows:

| Fixture | Rows | md5 |
|---|---|---|
| guards | 4,388 (359 rls, 1,827 policies, 2,202 constraints) | `0fd0250727385aa8fa82857229192837` |
| schema | 5,617 columns in 363 tables | `f0a163ef6ca8f77ffd2597884c082b6a` |

Since 6 December the schema lost five tables (`invoice_sequences`, and the four retired tables 842 dropped: `suppliers`,
`tds_section_limits`, `msme_payments`, `msme_vendors`) and gained fourteen. `ADDED_AFTER_THE_SNAPSHOT` in `tests/production_types.py` is
empty again: its twenty-five entries for 824, 825, 826, 829, 832, 834, 837, 839 and 840 are in the snapshot now. Two tests that read
the old snapshot's particulars were restated, not loosened: the one that read the chart of accounts' keys before 819 now reads them after
it (the firm-wide keys gone, the per-client key kept), and the probe that a column only a later migration declares is accepted, which
has no real column to try once production holds every migration's tables, now takes migration 840's column out of the snapshot and asks
again. The drift report run on the same day is in `docs/schema-drift.md` ("What is still drifted").

## Both refreshed 23 December 2026 (10:23 IST), after migration 865

`ADDED_AFTER_THE_SNAPSHOT` held 38 entries and the next migration adds three, one over the forty its own guard allows, which forced this. Assembled rather than
captured whole, then proved against production, the rule of the 6 December refresh:

1. a database was built locally from every migration on `main` (`apply_migrations.py --with-compat --only-schema --continue-on-error`, the
   tests' own build) and both snapshot scripts were run on it;
2. schema: the 84 columns the build has and the 17 December capture did not were added (three tables among them: `client_business_turnover`,
   `data_rights_notices`, `no_deduction_declarations`), and `epfo_ecr_filings.submitted_on`, which migration 861 made nullable, was taken from the
   build. Everything else stayed as production was captured, so what production holds differently is untouched;
3. guards: every constraint of the build was taken (60 new, 8 redefined), and the policies and row security of the three new tables. The
   twelve policies the migrations declare and production does not hold stayed out.

The proof, both sides ordered by C collation, production computing each hash over its own rows (read-only, through the SQL console):

| Fixture | Rows | md5 |
|---|---|---|
| guards | 4,464 (362 rls, 1,840 policies, 2,262 constraints) | `ddfac18c2d7c49ea995b680f6ea41aac` |
| schema | 5,701 columns in 366 tables | `ae7c9678370e3983dc4972cd203ce816` |

The same assembly less migration 865's one column also hashed equal to production while it was still at 864, before 865 had applied. Because
only what the migrations changed was added, the drift recorded in `docs/schema-drift.md` on 17 December stands as it was.
`ADDED_AFTER_THE_SNAPSHOT` is empty again, and so is the list of clearable columns the snapshot could not vouch for.

## Both refreshed 24 December 2026 (08:46 IST), after migration 881

`ADDED_AFTER_THE_SNAPSHOT` had reached 39 and migration 882 adds three. Assembled the way the refresh of the day before was, with one difference: what was put into
the captured files is the DIFFERENCE between two builds, one of every migration to 865 and one of every migration to 881 (142 columns added, one redefined and 107
taken away; 177 guards added, eight redefined and 96 taken away), so a dropped table leaves as a new one arrives. No key the later migrations touched stood
differently in the captured files.

The proof, both sides ordered by C collation, production computing each hash over its own rows (read-only, through the SQL console):

| Fixture | Rows | md5 |
|---|---|---|
| guards | 4,546 (363 rls, 1,851 policies, 2,332 constraints) | `eb03ffae5f77d07263b3e0f31f171b83` |
| schema | 5,735 columns in 367 tables | `87430ea0d1fd14861e2fb9b7678383f9` |

The guards were equal at the first attempt. The schema was one column over: `brought_forward_losses.max_carry_forward_years`, which only production ever had, so it is in
neither build and the difference could not see migration 871 drop it (`DROP COLUMN IF EXISTS`). It was taken out by hand and the hashes then agreed. **A refresh made from
two builds misses a drop of something only production holds**; the hash is what says so. Eight tables left (migration 879) and nine arrived. `ADDED_AFTER_THE_SNAPSHOT`
holds migration 882's three columns, which are not merged yet.

## Both refreshed 26 December 2026 (23:48 IST), after migration 918

`ADDED_AFTER_THE_SNAPSHOT` held 31 entries and migration 919 adds ten, one over the forty its own guard allows. Assembled the way the refresh of 24 December was, from the
difference between two builds, one of every migration to 881 and one of every migration to 918 (105 columns added and 5 redefined; 106 guards added and 4 redefined; none taken away). No key the later
migrations touched stood differently in the captured files, and nothing had to be corrected by hand.

The proof, both sides ordered by C collation, production computing each hash over its own rows (read-only, through the SQL console):

| Fixture | Rows | md5 |
|---|---|---|
| guards | 4,652 (368 rls, 1,881 policies, 2,403 constraints) | `1d74467c6d8e475c26017e37296c935b` |
| schema | 5,840 columns in 372 tables | `934e36bee409e0cef47b0b822bc75f58` |

Both were equal at the first attempt. `ADDED_AFTER_THE_SNAPSHOT` holds migration 919's ten columns, which are not merged yet.

## Both refreshed 27 December 2026 (23:36 IST), after migration 934

`ADDED_AFTER_THE_SNAPSHOT` held 36 entries and the migrations waiting to merge would have taken it over the forty its own guard allows. Assembled as before, from the
difference between a build of every migration to 918 and one of every migration to 934. One table had to be taken out by hand: `xbrl_tag_mappings`, which only production
had and migration 933 dropped, so it is in neither build and no difference between them says so. Comparing production's own hash of each table with the same made from
these files found it at once: every other table was equal.

The proof, both sides ordered by C collation, production computing each hash over its own rows (read-only, through the SQL console):

| Fixture | Rows | md5 |
|---|---|---|
| guards | 4,696 (371 rls, 1,859 policies, 2,466 constraints) | `4255b9638aadd3403f5834db4d04a2c8` |
| schema | 5,909 columns in 375 tables | `67907b9180e65ddccb537a701b3797a3` |

## Both refreshed 28 December 2026 (10:50 IST), after migration 948

`ADDED_AFTER_THE_SNAPSHOT` held 25 entries on `main` and the migrations waiting behind it would have taken it to 43, over the forty its own guard allows. Assembled as
before, from the difference between a build of every migration to 934 and one of every migration to 948 (65 columns; nothing stood differently in the captured files and
nothing was corrected by hand).

The proof, both sides ordered by C collation, production computing each hash over its own rows (read-only, through the SQL console):

| Fixture | Rows | md5 |
|---|---|---|
| guards | 4,758 (374 rls, 1,877 policies, 2,507 constraints) | `4ec57588e2659256e8e6038e617e311e` |
| schema | 5,974 columns in 378 tables | `5ec1f5c0e434039de0de456294a9abbf` |

**Set the search path first** (`set search_path = "$user", public, extensions;`). A column's default and a policy's expression are written with the schema of a function that is
not on the path, so the view-only connection, whose path is another, hashed the same columns differently until it was set.

## Both refreshed 28 December 2026 (21:45 IST), after migration 958

`ADDED_AFTER_THE_SNAPSHOT` would have reached 45 entries with migration 969, over the forty its own guard allows. Assembled as before, from the difference between a build of
every migration to 948 and one of every migration to 958 (76 columns; nothing stood differently in the captured files and nothing was corrected by hand).

The proof, by the queries and the search path of the refresh above:

| Fixture | Rows | md5 |
|---|---|---|
| guards | 4,879 (377 rls, 1,956 policies, 2,546 constraints) | `b127b96ec8b9aa9a0a01edc9c7841ce4` |
| schema | 6,050 columns in 381 tables | `c0a91f91cbf34a510fef3b867bfacc70` |

## Both refreshed 29 December 2026 (16:39 IST), after migration 977

`ADDED_AFTER_THE_SNAPSHOT` stood at its forty, so no migration waiting behind it could add a column to a table that exists. Assembled as before, from the difference between a
build of every migration to 958 and one of every migration to 977 (228 columns; nothing stood differently in the captured files and nothing was corrected by hand). The
twenty-eight entries of migrations 959 to 977 left the list; the twelve that remain are of migrations 978 to 983, which are not merged yet.

The proof, by the queries and the search path of the refresh above, both equal at the first attempt:

| Fixture | Rows | md5 |
|---|---|---|
| guards | 5,090 (389 rls, 2,017 policies, 2,684 constraints) | `5578df3e77bf274fb005df5a8bbe5f62` |
| schema | 6,278 columns in 393 tables | `1d401ba403b4838bf5f85d0aac1bcf3a` |

## Both refreshed 1 January 2027 (13:38 IST), after migration 1017

`ADDED_AFTER_THE_SNAPSHOT` named twelve migrations, its most, and the next one adds columns to tables that exist. Migration 999 has run in production since the refresh
before this one, and it was written so that a database built from the files and production would be the same. They are: the files are a build of every migration to 1017,
taken whole, with nothing kept from the capture before and nothing corrected by hand, and production's own md5 equals it, by the queries and the search path of the
refreshes above.

| Fixture | Rows | md5 |
|---|---|---|
| guards | 5,950 (429 rls, 2,285 policies, 3,236 constraints) | `7beeec5c01f3933b8e85760f13ee4768` |
| schema | 6,976 columns in 434 tables | `a3f25f4bc928fe46f3ec26339305ff6e` |

`ADDED_AFTER_THE_SNAPSHOT` and `_MAY_BE_EMPTY_SINCE` in `tests/production_types.py` are empty. `production_privileges.json` and `production_shape.json` were taken the same way
and proved the same way, in the same minute.

# production_privileges.json (1 January 2027, 13:38 IST, through migration 1017)

Who may read, insert, update and delete each table, and run each function, in production: 2,047 table privileges and 244 function privileges of the
three API roles, each side proved equal by production's own md5. `test_the_grants_match_production_pg.py` reads it; `docs/schema-drift.md` says how to
refresh it.

# production_shape.json (1 January 2027, 13:38 IST, through migration 1017)

Production's answer to the one query of `scripts/db/shape_snapshot.py`: 434 tables and 266 functions, each as a line of short fingerprints, with the
enums, the sequences, the rights a new object starts with, the storage buckets, the rules on stored files and the tables that are broadcast.
`test_a_database_built_from_nothing_is_the_same_database_pg.py` holds a database built from the migrations to it, and
`python scripts/db/shape_snapshot.py --dsn "$NEW" --against-production` compares any other one.

**To take it again:**

1. print the query with `python scripts/db/shape_snapshot.py --sql` and run it through the SQL console, or whatever reaches production; it reads
   the catalogue and nothing else, and it sets the search path itself;
2. save the answer (the object, or the row that holds it under `shape`) to a file;
3. `python scripts/db/shape_snapshot.py --keep that-file.json`, and change the date and the migration in the heading above.

**Without carrying the whole answer out of the console:** ask production for the md5 of its `tables` and of its `functions` (`md5(value::text)` over `jsonb_each` of the
answer) and for the rest in full, and compare them with a build's. On 1 January 2027 everything was equal but for the one function Supabase makes for itself. It is taken when
the other three are, or whenever somebody has changed
production by hand. Nothing expires in it: a migration later than its `applied_through` explains only the tables and functions that it names.
