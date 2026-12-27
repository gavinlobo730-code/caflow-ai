# Database review log

One entry per monthly review, newest first, as `docs/operations/database-monitoring.md` §1 describes.
An entry says **when**, **what was read**, **what was found** and **what was decided** — including
"nothing, because…". A month with no entry is a month nobody can show the review was held.

**Findings recorded here must not name a table, policy or function the advisors flagged as a security
weakness**: this repository is public. Record the count and the decision ("3 security findings, all
intentional, see BETA_OPERATIONS §3"), and keep the detail in the private tracker.

## Entries

### 27-12-2026 (IST) — the first review, held by Claude through the Supabase connection (read-only)

- **Advisors.** Security: 110 rows in five kinds, none urgent. 22 are tables with row security on and no policy, which is a refusal of everybody but the
  API, on purpose. 71 are functions that run as their owner and that a visitor or a signed-in person can execute (some are counted twice, once
  for each): the guard test holds that one that takes arguments asks who is calling, and the rest answer about the caller alone or are trigger
  functions, which cannot be called by themselves at all. 16 are functions with no fixed search
  path, none of which runs as its owner. 1 is leaked-password protection, which needs the paid plan (POST-B-347). Performance: 1,117 rows. 521 foreign keys
  with no index of their own and 242 unused indexes: not now, on a database of 139 MB. 353 rows for tables with two permissive policies: about half are the
  staff's rule beside the portal's, on purpose, and the others are two copies of one rule, which cost a little and change nothing. 1 table with no
  primary key. Decided: the copies, the search paths and the callable trigger functions are tidied in one migration (done the same day, migration 933).
- **Size:** 139 MB, about 28% of the free plan's 500 MB. The largest by far is the edit log, 64 MB for 54,192 rows; the ledger is 4 MB.
- **Connections:** 10 of 60, none idle in a transaction, none open for over a minute.
- **Slow statements.** `pg_stat_statements` is installed, in `extensions`. Its totals run from 1 June 2026, and the top of the list is reads of the
  ledger and of invoice lines at 0.5 to 4.5 seconds. Those are the months before row security asked who is calling once per query: every statement first
  seen since 10 December averages under 0.12 seconds. Read the list by `stats_since` next month, not by its totals.
- **Indexes:** none broken. 294 unread since May, 3 MB together: left, because they cost nothing here and the year-end screens have not had a year end.
- **Dead rows:** the edit log only, 4%. **Cache:** 100% for tables and for indexes. No large table is read mostly by scanning it.
- **Not read:** the dashboard's CPU, memory and disk graphs, and its alerts, which this connection does not reach (`database-monitoring.md` §3).

<!--
Template

### DD-MM-YYYY — reviewed by <name>

- Advisors: security <n> findings (<n> new), performance <n> (<n> new). Decisions: ...
- Size: <x> GB of <allowance> (<pct>%), <+/-pct> on last month. Largest: ...
- Connections: peak <n> of <max>. Idle in transaction: <n>.
- Slow statements: top by total time ...; any mean above a second ...
- Indexes: unused candidates ...; broken: none.
- Cache: table <pct>%, index <pct>%.
- Dashboard alerts in place: CPU / disk / connections / memory (which the plan allowed).
- Decided: ...
-->
