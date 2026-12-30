#!/usr/bin/env python3
"""
Ordered, idempotent migration runner for the PracticeSync schema.

Background
----------
The repository has 150+ hand-numbered SQL migrations in apps/api/migrations/ but
NO runner and NO tracking table — migrations were applied by hand in MCP/psql
sessions, which is the documented root cause of repo-vs-live schema drift
(see docs/audits/2026-07-02-executive-product-audit.md, findings F5/F20/R2.6).

This script gives the migration set a real runner:
  * discovers migrations in a deterministic order (numeric prefix, then filename,
    so duplicate-numbered files order stably);
  * records every applied file + its sha256 in a `schema_migrations` tracking
    table, so re-runs are idempotent (already-applied, unchanged files skip);
  * optionally injects a Supabase-compatibility bootstrap so the Supabase-only
    constructs (auth/storage schemas, anon/authenticated/service_role roles,
    auth.uid()/auth.jwt()) resolve on a plain PostgreSQL (local dev / CI);
  * classifies pure data-seed migrations so a schema-only run can skip them.

It shells out to `psql` (like the existing migration tests) rather than adding a
Python driver dependency, and applies each file with ON_ERROR_STOP=1 so a broken
migration stops at its first error, and -- unless the file is one of the few that
cannot run inside a transaction, see "ATOMICITY" below -- inside ONE transaction, so
a file that fails on its third statement leaves nothing behind.

ATOMICITY
    A migration runs in a single transaction (`psql --single-transaction`, with its
    schema_migrations row inside it), EXCEPT where wrapping would be wrong:

      * the file carries its own BEGIN/COMMIT (109 of the files do) -- a second
        BEGIN is a warning and its COMMIT would end OUR transaction early, so it
        is left to manage itself exactly as before;
      * it holds a statement PostgreSQL refuses inside a transaction block
        (CREATE INDEX CONCURRENTLY, VACUUM, ALTER TYPE ... ADD VALUE, ...);
      * it opts out with a `-- migration: no-transaction` line, for the case
        the scanner cannot see.

    Which of the three applied to a file is reported (`not_atomic` in --json), so
    "ran without a wrapper" is a thing a person can see rather than assume.

A DATABASE BUILT FROM NOTHING (POST-B-307)
    Ten early files cannot run whole on an empty database: each names something that did not exist yet when its turn came, because
    production was made by hand before there was a runner. They are applied and recorded in production, so they can never be edited
    (see below). Until 29-12-2026 a new database ran each of them up to the statement that failed, reported ten failures, and was
    left without what only production had. Now:

      * STOPS_FROM_ZERO says where each of the ten stops on a database that has no record of it, and why. What comes before is
        run and recorded, which is exactly what a fresh database always got from it, so no later migration moves;
      * migration 999 brings what the ten would have added, and everything else production has and no file made, so the database
        ends where production is. tests/test_a_database_built_from_nothing_is_the_same_database_pg.py holds the two together;
      * the build starts from ONE set of default privileges (DEFAULTS_FROM_ZERO). A Supabase project's own have changed over the
        years, and the migrations are written against one of them.

    Nothing here touches a database that has a record: production has one for all ten.

What a migration can say about itself
-------------------------------------
    psql runs with client_min_messages=warning and a clean run's stderr is thrown away,
    so a `RAISE NOTICE` in a migration reaches nobody. A migration that has a fact to
    put in front of the person reading the run (how many rows it found and left alone)
    writes `RAISE WARNING 'migration NNN: ...'`: the runner keeps those lines, and only
    those, in the report (`messages` in --json, a `NOTE` line in the text report, a
    notice annotation under Actions).

Usage
-----
    python scripts/db/apply_migrations.py --dsn "postgresql://user@host:5432/db" \
        [--with-compat] [--only-schema] [--continue-on-error] [--dry-run] [--json]

If --dsn is omitted, psql's standard PG* environment variables are used.

Exit code is 0 only when every attempted migration applied (or was already
applied) AND no failure is still remembered from an earlier run (see run()'s
"WHY A FAILURE IS REMEMBERED"); non-zero if any failed (unless --continue-on-error,
which still exits non-zero but runs the whole set first so you get the full failure
list).

A FILE THAT CHANGED AFTER IT APPLIED IS NOT RUN AGAIN (POST-A-584)
    A file recorded in schema_migrations at ANOTHER checksum was edited after it applied. It used to be run again, the same
    way a fixed failure is retried, and a second run of old SQL over a database every later migration has changed puts back
    what the file defined and undoes each later change to the same object (run()'s docstring has what that did to production
    on 27-11-2026). It is now left alone, named in `changed_after_apply`, and the run is red until the file is put back or a
    person passes `--reapply-changed <file>` for that one file. A file that FAILED is unchanged: a new checksum runs again.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "migrations"
COMPAT_BOOTSTRAP = MIGRATIONS_DIR / "_supabase_compat_bootstrap.sql"

# Pure data-seed migrations: they INSERT rows that depend on a seeded firm /
# auth user rather than defining schema. A schema-only run (--only-schema) skips
# them; they are still applied in a full run once prerequisites exist.
SEED_MIGRATIONS = {
    "011_seed_chart_of_accounts.sql",
    "040_seed_owner_user.sql",
}

_NUM_PREFIX = re.compile(r"^(\d+)_")

@dataclass(frozen=True)
class Stop:
    """Where one of the ten early files stops on a database built from nothing."""
    before: str     # how the first line of the statement that cannot run begins, word for word
    why: str


# THE TEN EARLY FILES THAT CANNOT RUN WHOLE ON AN EMPTY DATABASE, and the statement each stops before. See the module docstring's
# "A DATABASE BUILT FROM NOTHING". A name is never added: a NEW file that cannot run on an empty database is a file to fix before it
# is merged (tests/test_migrations_apply.py builds one on every push and fails it). None of the ten is edited either; what is written
# here is about the files, and tests/test_the_migration_runner_is_atomic_and_remembers.py finds each line in its file exactly once.
STOPS_FROM_ZERO: dict[str, Stop] = {
    "008_linter_fixes.sql": Stop(
        "CREATE INDEX IF NOT EXISTS idx_team_members_user_id",
        "team_members never had a user_id in any file"),
    "045_assignment_rules.sql": Stop(
        "CREATE TABLE IF NOT EXISTS public.assignment_rules (",
        "it points at task_recurring_configs, which migration 063 makes"),
    "053_hardening.sql": Stop(
        'CREATE POLICY "firm_client_isolation" ON purchase_bill_lines',
        "purchase_bill_lines calls the column bill_id"),
    "054_v13_payroll_assets_banking.sql": Stop(
        "INSERT INTO public.chart_of_accounts",
        "it fills is_system, a column chart_of_accounts never had"),
    "055_v131_hardening.sql": Stop(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_bank_transactions_import",
        "bank_transactions has no bank_account_id yet: 054 stopped before it added one"),
    "068_workflow_engine.sql": Stop(
        "CREATE INDEX IF NOT EXISTS idx_wf_steps_template ",
        "workflow_steps is migration 002's older table, with no template_id yet"),
    "070_ai_memory.sql": Stop(
        "CREATE INDEX IF NOT EXISTS idx_cp_current ",
        "client_profiles is migration 059's older table, with no is_current yet"),
    "071_rls_policies.sql": Stop(
        "ALTER TABLE workflow_instances ENABLE ROW LEVEL SECURITY;",
        "068 stopped before it made workflow_instances"),
    "095_grant_reconciliation.sql": Stop(
        "GRANT SELECT, INSERT, UPDATE, DELETE ON ai_memory_triggers ",
        "070 stopped before it made ai_memory_triggers"),
    "144_security_search_path_and_rls.sql": Stop(
        "ALTER FUNCTION public.prevent_snapshot_mutation()",
        "no file made prevent_snapshot_mutation() before migration 999"),
}

# The default privileges the migrations were written against, put in place before the first of them runs on an empty database: nothing
# to the three API roles, and PostgreSQL's own EXECUTE for everybody on a new function. Until 2026 Supabase gave those roles
# everything on each new table and function of a project, and under that sixteen more files fail: some check that a signed-in user
# cannot run what they have just made, and the others need those. Migration 999 leaves the defaults production has.
DEFAULTS_FROM_ZERO = """
DO $$
BEGIN
  IF to_regclass('public.firms') IS NOT NULL OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
    RETURN;
  END IF;
  ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM anon, authenticated, service_role;
  ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON SEQUENCES FROM anon, authenticated, service_role;
  ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON FUNCTIONS FROM anon, authenticated, service_role;
  ALTER DEFAULT PRIVILEGES GRANT EXECUTE ON FUNCTIONS TO PUBLIC;
END $$;
"""

# A line comment that opts one migration out of the wrapper, for the case the
# scanner below cannot see (a DO block that COMMITs, a procedure call). Write the
# reason after it. Never retrofit it into an EXISTING file: a migration's
# checksum is what production matches on, and editing one re-runs it there.
NO_TRANSACTION_MARKER = re.compile(r"^[ \t]*--[ \t]*migration:[ \t]*no-transaction\b", re.I | re.M)


def strip_sql(sql: str) -> str:
    """The SQL with everything that is not a statement taken out.

    Comments are removed (`--`, and `/* */` which Postgres lets nest), and the
    CONTENT of single-quoted strings (E'..' backslash escapes included),
    double-quoted identifiers and dollar-quoted bodies is blanked. What is left
    is what the server would parse as statements, which is the only text a
    question like "does this file begin a transaction" may be asked of: a
    plpgsql function body is full of `BEGIN ... END;` that is not transaction
    control, and a grep for the word finds every one of them.
    """
    out: list[str] = []
    i, n = 0, len(sql)
    while i < n:
        c = sql[i]
        if c == "-" and sql.startswith("--", i):
            j = sql.find("\n", i)
            i = n if j == -1 else j
            continue
        if c == "/" and sql.startswith("/*", i):
            i = _skip_block_comment(sql, i)
            out.append(" ")
            continue
        if c == "'":
            i = _skip_single_quoted(sql, i)
            out.append("''")
            continue
        if c == '"':
            i = _skip_double_quoted(sql, i)
            out.append('""')
            continue
        if c == "$":
            after = _skip_dollar_quoted(sql, i)
            if after is not None:
                i = after
                out.append("$$")
                continue
        out.append(c)
        i += 1
    return "".join(out)


# The four scanners below each take the text and the index of an opening delimiter and answer the index just
# past the construct, so `strip_sql` stays a dispatcher a reader can hold in their head (the lint ratchet caps a
# function's complexity, and a lexer folded into one loop is how this one reached nineteen).

def _skip_block_comment(sql: str, i: int) -> int:
    """Past a `/* ... */`, which Postgres lets nest."""
    n = len(sql)
    depth, i = 1, i + 2
    while i < n and depth:
        if sql.startswith("/*", i):
            depth, i = depth + 1, i + 2
        elif sql.startswith("*/", i):
            depth, i = depth - 1, i + 2
        else:
            i += 1
    return i


def _skip_single_quoted(sql: str, i: int) -> int:
    """Past a single-quoted string; an `E'..'` string also honours backslash escapes."""
    n = len(sql)
    before = sql[i - 1] if i else " "
    before2 = sql[i - 2] if i > 1 else " "
    backslash_escapes = before in "eE" and not (before2.isalnum() or before2 == "_")
    i += 1
    while i < n:
        if backslash_escapes and sql[i] == "\\":
            i += 2
            continue
        if sql[i] == "'":
            if sql.startswith("''", i):
                i += 2
                continue
            break
        i += 1
    return i + 1


def _skip_double_quoted(sql: str, i: int) -> int:
    """Past a double-quoted identifier."""
    n = len(sql)
    i += 1
    while i < n:
        if sql[i] == '"':
            if sql.startswith('""', i):
                i += 2
                continue
            break
        i += 1
    return i + 1


def _skip_dollar_quoted(sql: str, i: int) -> "int | None":
    """Past a dollar-quoted body, or None where this `$` does not open one (a `$1` parameter, or a `$`
    inside a word)."""
    prev = sql[i - 1] if i else " "
    if prev.isalnum() or prev in "_$":
        return None
    m = _DOLLAR_TAG.match(sql, i)
    if not m:
        return None
    tag = m.group(0)
    end = sql.find(tag, m.end())
    return len(sql) if end == -1 else end + len(tag)


# `$tag$`, where the tag may not start with a digit (`$1` is a parameter, not a quote).
_DOLLAR_TAG = re.compile(r"\$(?:[A-Za-z_\u0080-\U0010ffff][A-Za-z_0-9\u0080-\U0010ffff]*)?\$")

# A statement that is transaction control. END is COMMIT's synonym.
_OWN_TRANSACTION = re.compile(
    r"^(BEGIN|START\s+TRANSACTION|COMMIT|END|ROLLBACK|ABORT|PREPARE\s+TRANSACTION)\b", re.I)

# What PostgreSQL refuses, or quietly changes the meaning of, inside a transaction
# block. (pattern, True if it is matched against each STATEMENT's start and False
# if it is looked for anywhere in the code, reason).
_NOT_WRAPPABLE = (
    (re.compile(r"\bCONCURRENTLY\b", re.I), False,
     "it uses CONCURRENTLY, which cannot run inside a transaction block"),
    (re.compile(r"^(VACUUM|CLUSTER|CREATE\s+DATABASE|DROP\s+DATABASE|CREATE\s+TABLESPACE|"
                r"DROP\s+TABLESPACE|ALTER\s+SYSTEM|REINDEX\s+(DATABASE|SYSTEM))\b", re.I), True,
     "it runs a statement PostgreSQL refuses inside a transaction block"),
    (re.compile(r"^ALTER\s+TYPE\b.*?\bADD\s+VALUE\b", re.I | re.S), True,
     "ALTER TYPE ... ADD VALUE: the new value cannot be used until the transaction ends"),
)

# A SQL-standard function body (PostgreSQL 14+). Its `;`-separated statements end
# in a bare END, which is not transaction control; the scanner does not try to tell
# the two apart and the file is left unwrapped, with that reason.
_BEGIN_ATOMIC = re.compile(r"\bBEGIN\s+ATOMIC\b", re.I)


@dataclass(frozen=True)
class TransactionPlan:
    """Whether the runner wraps a file in one transaction, and if not, why not."""
    wrap: bool
    reason: str = ""


def sql_from_zero(name: str, sql: str) -> str:
    """What of one of the ten early files a database with no record of it runs: everything before the statement that cannot."""
    stop = STOPS_FROM_ZERO[name].before
    lines = sql.splitlines(keepends=True)
    at = [i for i, line in enumerate(lines) if line.startswith(stop)]
    if len(at) != 1:
        raise RuntimeError(f"{name} was to stop before a line that begins {stop!r}, and {len(at)} lines do.")
    return "".join(lines[:at[0]])


def transaction_plan(sql: str) -> TransactionPlan:
    """Decide how one migration is run. See the module docstring's ATOMICITY.

    The order is the order of cost-of-being-wrong: the explicit opt-out first, then the
    file's own transaction control, then the statements that cannot be wrapped.
    """
    if NO_TRANSACTION_MARKER.search(sql):
        return TransactionPlan(False, "it opts out with `-- migration: no-transaction`")
    code = strip_sql(sql)
    # First, because the END that closes a BEGIN ATOMIC body would otherwise be
    # read as a COMMIT and the file given the wrong reason.
    if _BEGIN_ATOMIC.search(code):
        return TransactionPlan(False, "it has a BEGIN ATOMIC body, which this scanner does not split safely")
    statements = [stmt.strip() for stmt in code.split(";")]
    if any(_OWN_TRANSACTION.match(stmt) for stmt in statements):
        return TransactionPlan(False, "it carries its own transaction control (BEGIN/COMMIT)")
    for pattern, per_statement, why in _NOT_WRAPPABLE:
        hit = (any(pattern.match(stmt) for stmt in statements) if per_statement
               else pattern.search(code))
        if hit:
            return TransactionPlan(False, why)
    return TransactionPlan(True)


@dataclass
class Migration:
    path: Path
    number: int
    is_seed: bool

    @property
    def name(self) -> str:
        return self.path.name

    def checksum(self) -> str:
        return hashlib.sha256(self.path.read_bytes()).hexdigest()


@dataclass
class RunReport:
    applied: list[str] = field(default_factory=list)
    skipped_already: list[str] = field(default_factory=list)
    skipped_seed: list[str] = field(default_factory=list)
    # Files that failed on an EARLIER run at this same checksum and were not
    # attempted again. See run()'s "WHY A FAILURE IS REMEMBERED".
    skipped_failed_before: list[str] = field(default_factory=list)
    # Files recorded as APPLIED at another checksum: edited after they applied. Not run again (see run()'s
    # "A FILE THAT CHANGED AFTER IT APPLIED IS NOT RUN AGAIN"), and the run is red while one is here.
    changed_after_apply: list[str] = field(default_factory=list)
    failed: list[dict] = field(default_factory=list)
    duplicate_numbers: dict[int, list[str]] = field(default_factory=dict)
    # Migrations this run APPLIED without a wrapping transaction, and the reason.
    # An applied file that is not here ran atomically.
    not_atomic: dict[str, str] = field(default_factory=dict)
    # Of the ten early files (STOPS_FROM_ZERO), the ones this run applied up to their stop, and why each stops.
    stopped_short: dict[str, str] = field(default_factory=dict)
    # What an APPLIED migration said about itself with `RAISE WARNING 'migration NNN: ...'`: the one way a migration
    # can put a fact (how many rows it found that it deliberately left alone) in front of the person reading the
    # run. psql runs with client_min_messages=warning, so a NOTICE never arrives, and a clean run's stderr is
    # otherwise discarded. Keyed by file name; only lines that open with "migration <number>:" are kept, so the
    # warnings Postgres raises on its own never reach this report.
    messages: dict[str, list[str]] = field(default_factory=dict)

    @property
    def unresolved_failures(self) -> list[str]:
        """Remembered failures somebody has not dealt with, which is every one of them: none is tolerated."""
        return list(self.skipped_failed_before)

    @property
    def ok(self) -> bool:
        # A failure remembered from an EARLIER run is still a failure. "Not
        # retried blindly" is right, and it used to mean "not reported" as well:
        # after one red run the next push skipped the broken file, applied what
        # it could and exited 0, with the change still unapplied in production.
        # And so is a file somebody edited after it applied: it was not run (rightly), and what is on disk is
        # no longer what the database holds, which a green pipeline would be claiming it is.
        return not self.failed and not self.unresolved_failures and not self.changed_after_apply


def discover_migrations(migrations_dir: Path = MIGRATIONS_DIR) -> list[Migration]:
    """Return migrations in apply order: numeric prefix, then filename.

    Excludes rollbacks (*_rollback.sql) and helper files starting with '_'.
    Duplicate numeric prefixes are ordered by filename for stability (and
    reported separately so the hygiene problem stays visible).
    """
    out: list[Migration] = []
    for p in sorted(migrations_dir.glob("*.sql")):
        if p.name.startswith("_") or "rollback" in p.name:
            continue
        m = _NUM_PREFIX.match(p.name)
        if not m:
            continue
        out.append(Migration(path=p, number=int(m.group(1)), is_seed=p.name in SEED_MIGRATIONS))
    out.sort(key=lambda mig: (mig.number, mig.name))
    return out


def duplicate_numbers(migrations: list[Migration]) -> dict[int, list[str]]:
    by_num: dict[int, list[str]] = {}
    for mig in migrations:
        by_num.setdefault(mig.number, []).append(mig.name)
    return {n: names for n, names in by_num.items() if len(names) > 1}


def _psql(dsn: str | None, args: list[str], input_sql: str | None = None) -> subprocess.CompletedProcess:
    cmd = ["psql"]
    if dsn:
        cmd.append(dsn)
    cmd += ["-v", "ON_ERROR_STOP=1", "-X", "-q"]
    cmd += args
    return subprocess.run(
        cmd, input=input_sql, capture_output=True, text=True,
        env={**os.environ, "PGOPTIONS": "-c client_min_messages=warning"},
    )


def ensure_tracking_table(dsn: str | None) -> None:
    sql = """
    CREATE TABLE IF NOT EXISTS schema_migrations (
        filename    text PRIMARY KEY,
        checksum    text NOT NULL,
        applied_at  timestamptz NOT NULL DEFAULT now()
    );
    CREATE TABLE IF NOT EXISTS schema_migration_failures (
        filename        text PRIMARY KEY,
        checksum        text NOT NULL,
        error           text,
        attempts        integer NOT NULL DEFAULT 1,
        first_failed_at timestamptz NOT NULL DEFAULT now(),
        last_failed_at  timestamptz NOT NULL DEFAULT now()
    );
    """
    r = _psql(dsn, ["-c", sql])
    if r.returncode != 0:
        raise RuntimeError(f"Failed to create tracking tables: {r.stderr.strip()}")


def failed_set(dsn: str | None) -> dict[str, str]:
    """filename -> checksum for migrations that failed on an earlier run.

    Keyed by checksum on purpose: EDITING a broken migration changes its
    checksum, which drops it out of this set and makes it run again. That is
    the intended way to retry one — fix it, or pass --retry-failed."""
    r = _psql(dsn, ["-tA", "-c", "SELECT filename, checksum FROM schema_migration_failures;"])
    if r.returncode != 0:
        return {}
    out: dict[str, str] = {}
    for line in r.stdout.splitlines():
        if "|" in line:
            fn, cs = line.split("|", 1)
            out[fn.strip()] = cs.strip()
    return out


def _record_failure(dsn: str | None, name: str, checksum: str, error: str) -> None:
    q = lambda v: "'" + str(v).replace("'", "''") + "'"          # noqa: E731
    _psql(dsn, ["-c", (
        "INSERT INTO schema_migration_failures(filename, checksum, error) "
        f"VALUES ({q(name)}, {q(checksum)}, {q(error[:2000])}) "
        "ON CONFLICT (filename) DO UPDATE SET checksum = EXCLUDED.checksum, "
        "error = EXCLUDED.error, attempts = schema_migration_failures.attempts + 1, "
        "last_failed_at = now();"
    )])


def _record_as_applied(dsn: str | None, name: str, checksum: str) -> None:
    """A file whose statements are already in, as a row that says so, and no failure of it left behind."""
    q = lambda v: "'" + str(v).replace("'", "''") + "'"          # noqa: E731
    _psql_or_raise(dsn, (
        f"INSERT INTO schema_migrations(filename, checksum) VALUES ({q(name)}, {q(checksum)}) ON CONFLICT (filename) DO NOTHING; "
        f"DELETE FROM schema_migration_failures WHERE filename = {q(name)};"), f"Could not record {name}")


def _psql_or_raise(dsn: str | None, sql: str, what: str) -> None:
    r = _psql(dsn, ["-c", sql])
    if r.returncode != 0:
        raise RuntimeError(f"{what}: {r.stderr.strip()}")


def _clear_failure(dsn: str | None, name: str) -> None:
    q = "'" + name.replace("'", "''") + "'"
    _psql(dsn, ["-c", f"DELETE FROM schema_migration_failures WHERE filename = {q};"])


def applied_set(dsn: str | None) -> dict[str, str]:
    r = _psql(dsn, ["-tA", "-c", "SELECT filename, checksum FROM schema_migrations;"])
    if r.returncode != 0:
        return {}
    out: dict[str, str] = {}
    for line in r.stdout.splitlines():
        if "|" in line:
            fn, cs = line.split("|", 1)
            out[fn.strip()] = cs.strip()
    return out


def apply_compat_bootstrap(dsn: str | None, dry_run: bool) -> None:
    if not COMPAT_BOOTSTRAP.exists():
        raise RuntimeError(f"Compat bootstrap not found: {COMPAT_BOOTSTRAP}")
    if dry_run:
        print(f"[dry-run] would apply compat bootstrap {COMPAT_BOOTSTRAP.name}", file=sys.stderr)
        return
    r = _psql(dsn, ["-f", str(COMPAT_BOOTSTRAP)])
    if r.returncode != 0:
        raise RuntimeError(f"Compat bootstrap failed: {r.stderr.strip()}")
    print(f"applied compat bootstrap {COMPAT_BOOTSTRAP.name}", file=sys.stderr)


@dataclass(frozen=True)
class Known:
    """What a database's two tracking tables say, each as filename -> checksum."""
    done: dict[str, str]
    remembered: dict[str, str]
    not_again: dict[str, str]     # the remembered failures this run leaves alone: all of them, or none under --retry-failed


def _dealt_with_already(dsn: str | None, mig: Migration, checksum: str, known: Known, report: RunReport,
                        reapply_changed: frozenset[str]) -> bool:
    """Whether a file is not to be run now, with why put in the report. See run()'s docstring for each case."""
    if known.done.get(mig.name) == checksum:
        report.skipped_already.append(mig.name)
        return True
    if mig.name in known.done and mig.name not in reapply_changed:
        # Applied once, at other bytes. Asked BEFORE the remembered-failure test: a file that applied, was edited
        # and then failed its second run (442 and 443 on 27-11-2026) is this case, not a failure to retry.
        report.changed_after_apply.append(mig.name)
        print(f"NOT running {mig.name} again — it is recorded as applied at another checksum, so it was "
              "edited after it applied. An applied migration is never edited: put the file back. If a second "
              f"run is really what you mean, pass --reapply-changed {mig.name}. Until then this run FAILS",
              file=sys.stderr)
        return True
    if mig.name in STOPS_FROM_ZERO and known.remembered.get(mig.name) == checksum:
        _record_as_applied(dsn, mig.name, checksum)
        report.skipped_already.append(mig.name)
        return True
    if known.not_again.get(mig.name) == checksum:
        report.skipped_failed_before.append(mig.name)
        print(f"skipping {mig.name} — it failed at this checksum on an earlier "
              "run; edit it or pass --retry-failed. Until then this run FAILS: a change "
              "that is not applied is not a green pipeline", file=sys.stderr)
        return True
    return False


def run(
    dsn: str | None,
    *,
    with_compat: bool = False,
    only_schema: bool = False,
    continue_on_error: bool = False,
    dry_run: bool = False,
    retry_failed: bool = False,
    migrations_dir: Path = MIGRATIONS_DIR,
    reapply_changed: frozenset[str] = frozenset(),
) -> RunReport:
    """
    WHY A FAILURE IS REMEMBERED

    A migration that fails never reaches its INSERT into schema_migrations, so
    before this it was retried on every single run — forever, for a file that
    can never apply. That is not merely wasted work, because psql runs with
    ON_ERROR_STOP but WITHOUT --single-transaction: the statements BEFORE the
    failing one commit. A permanently-broken migration therefore re-applies its
    partial effects on every run, silently overwriting whatever later
    migrations did to the same objects.

    That is not hypothetical. 055_v131_hardening.sql fails partway and one of
    the statements before its failure is a CREATE OR REPLACE of
    prevent_posted_journal_modification() carrying the ORIGINAL body. Migration
    213 later replaces that function with one permitting exactly the
    is_reversed FALSE->TRUE flip that reverse_entry() must make. Run the set
    twice against one database and 055 re-runs while 213 is skipped as already
    applied — so the guard reverts and REVERSING A POSTED JOURNAL ENTRY becomes
    impossible, which is the only sanctioned correction there is.

    Production escaped it by accident: 055 is recorded there from the
    hand-applied era, so it is skipped before it can re-run. Any database the
    runner is pointed at more than once — a long-lived staging box — did not.

    So a failure is now recorded, and a file that failed at THIS checksum is
    not attempted again. (055 itself is one of STOPS_FROM_ZERO since 29-12-2026: on
    a database built from nothing it is applied up to its stop and recorded, once.)

    To retry one: fix it (the checksum changes, so it runs), or pass
    --retry-failed to attempt every remembered failure once more.

    DO NOT "FIX" THIS BY EDITING 055. Its checksum is what production matches
    on to skip it; change the file and it re-runs there on the next deploy and
    reverts the guard on the live database.

    A DATABASE THE OLDER RUNNER BUILT remembers the ten as failures. What each left behind is
    what this one would run, so they are recorded as applied and not run a second time, even
    under --retry-failed: 055's second run is the story above.

    A REMEMBERED FAILURE KEEPS THE RUN RED, AND THAT IS THE OTHER HALF

    "Not attempted again" used to mean "not reported again". The first push after
    a failure exited non-zero; the NEXT push skipped the broken file with one line
    on stderr, applied whatever else was pending and exited 0, so a pipeline that
    had been red for the one commit that mattered went green with that change
    still unapplied in production. `RunReport.ok` now counts every remembered failure,
    so the pipeline stays red until somebody fixes the file or retries it. The run still CONTINUES past the remembered
    file (it applies what is pending, as before): stopping would hold every later
    migration hostage to one broken file, which is a different and larger
    decision than reporting it.

    AND THE FIRST HALF OF THE SAME PARAGRAPH IS NOW TRUE OF NOTHING NEW. Written
    when psql ran WITHOUT --single-transaction, so the statements before a
    failing one committed; a file that fails now rolls back whole (see the module
    docstring's ATOMICITY), which is what makes "remembered, not retried" safe on
    the live database: the broken file left nothing behind to be re-applied.

    A FILE THAT CHANGED AFTER IT APPLIED IS NOT RUN AGAIN (POST-A-584)

    "A new checksum runs again" is right for a file that FAILED and was wrong for a
    file that APPLIED, and the runner did not tell them apart: anything whose
    checksum was not the recorded one was fed to psql. On 27-11-2026 a rename sweep
    rewrote test names in the COMMENTS of eight migrations production had applied
    weeks or months before. The next push ran six of them a second time. Migration
    274 re-created post_journal_atomic with its September body, so the wrapper four
    later migrations had built (who is calling, the closure check, the audit actor)
    was gone and 274's own GRANT handed EXECUTE back to the signed-in role; 440 put
    back a function and four policies two later migrations had rewritten. Nothing
    failed, so nothing was reported; migration 786 is the repair.

    So a file recorded in schema_migrations at another checksum is NOT run. It is
    named in `changed_after_apply`, on stderr and (under Actions) in an error
    annotation, and `ok` is false while one is there: the remedy is almost always to
    put the file back, and a green run would say the disk and the database agree.
    The run CONTINUES past it, as it does past a remembered failure. To run one
    again on purpose, name it: `reapply_changed` (`--reapply-changed <file>`), one
    file at a time, never a blanket switch. tests/test_an_applied_migration_is_
    never_edited.py is the first lock (the edit does not merge); this is the second.
    """
    migrations = discover_migrations(migrations_dir)
    report = RunReport(duplicate_numbers=duplicate_numbers(migrations))

    if not dry_run:
        ensure_tracking_table(dsn)
    if with_compat:
        apply_compat_bootstrap(dsn, dry_run)

    done = {} if dry_run else applied_set(dsn)
    remembered = {} if dry_run else failed_set(dsn)
    known = Known(done=done, remembered=remembered, not_again={} if retry_failed else remembered)
    if not dry_run and not done and not remembered:
        _psql_or_raise(dsn, DEFAULTS_FROM_ZERO, "Default privileges for a new database failed")

    for mig in migrations:
        if only_schema and mig.is_seed:
            report.skipped_seed.append(mig.name)
            continue
        checksum = mig.checksum()
        if _dealt_with_already(dsn, mig, checksum, known, report, reapply_changed):
            continue
        sql = mig.path.read_text(encoding="utf-8")
        if mig.name in STOPS_FROM_ZERO:
            sql = sql_from_zero(mig.name, sql)
            report.stopped_short[mig.name] = STOPS_FROM_ZERO[mig.name].why
        plan = transaction_plan(sql)
        if dry_run:
            report.applied.append(mig.name)
            # A dry run says how each file WOULD run, so an author sees that a
            # new migration is going to be wrapped (or why it is not) before merge.
            if not plan.wrap:
                report.not_atomic[mig.name] = plan.reason
            continue

        # ONE psql per migration, not two.
        #
        # The migration and its schema_migrations row used to be separate psql
        # invocations. Each spawn costs a process, a TCP connection and an auth
        # handshake — measured at 54ms — and at 309 migrations that was 618 of
        # them: ~33 seconds of a 74-second schema build spent saying hello. The
        # SQL itself was never the slow part.
        #
        # ON_ERROR_STOP=1 is what makes combining them SAFE rather than merely
        # faster: psql stops at the first error, so a migration that fails can
        # never reach the INSERT that would mark it applied, and the exit code
        # is still non-zero. Same guarantee as before, one round trip.
        #
        # It also closes a real hole. The old INSERT's return code was never
        # checked, so a migration could apply while its tracking row silently
        # failed to write — leaving it to run again on the next pass.
        #
        # Fed on stdin rather than -f: no migration uses a psql meta-command
        # (\i, \copy — checked across all of them), so the two are equivalent,
        # and _first_error greps for "ERROR:" without caring about the filename.
        #
        # ATOMIC UNLESS THERE IS A REASON NOT TO BE (see transaction_plan). Without
        # --single-transaction a file that fails on its third statement has already
        # COMMITTED the first two, so a half-applied change to the live database
        # stays there and — because a failure is remembered and not retried — stays
        # there for good. Inside one transaction the file's statements and its
        # schema_migrations row stand or fall together.
        safe_name = mig.name.replace("'", "''")  # filenames are repo-controlled; escape defensively
        r = _psql(dsn, ["-f", "-"] + (["--single-transaction"] if plan.wrap else []), input_sql=(
            sql
            + "\n\nINSERT INTO schema_migrations(filename, checksum) VALUES "
            + f"('{safe_name}', '{checksum}') "
            + "ON CONFLICT (filename) DO UPDATE SET checksum = EXCLUDED.checksum, applied_at = now();\n"
        ))
        if r.returncode != 0:
            err = _first_error(r.stderr)
            report.failed.append({"file": mig.name, "error": err})
            _record_failure(dsn, mig.name, checksum, err)
            if not continue_on_error:
                return report
            continue

        # Applied cleanly — drop any remembered failure so a fixed migration
        # leaves no trace that would confuse the next run.
        if mig.name in known.not_again:
            _clear_failure(dsn, mig.name)
        report.applied.append(mig.name)
        said = migration_messages(r.stderr)
        if said:
            report.messages[mig.name] = said
        if not plan.wrap:
            report.not_atomic[mig.name] = plan.reason

    return report


_MIGRATION_MESSAGE = re.compile(r"WARNING:\s+(migration \d+:.*)$")


def migration_messages(stderr: str) -> list[str]:
    """The `RAISE WARNING 'migration NNN: ...'` lines of a successful run's stderr, without psql's prefix."""
    found = []
    for line in stderr.splitlines():
        m = _MIGRATION_MESSAGE.search(line.strip())
        if m:
            found.append(m.group(1).strip())
    return found


def _first_error(stderr: str) -> str:
    for line in stderr.splitlines():
        if "ERROR:" in line:
            return line.strip()
    return (stderr.strip().splitlines() or ["unknown error"])[-1]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dsn", help="libpq connection string/URI. Falls back to PG* env vars.")
    ap.add_argument("--with-compat", action="store_true", help="Inject the Supabase-compat bootstrap first (for plain Postgres).")
    ap.add_argument("--only-schema", action="store_true", help="Skip pure data-seed migrations.")
    ap.add_argument("--continue-on-error", action="store_true", help="Attempt every migration; report all failures.")
    ap.add_argument("--dry-run", action="store_true", help="List what would be applied without touching the DB.")
    ap.add_argument("--json", action="store_true", help="Emit the run report as JSON.")
    ap.add_argument("--migrations-dir",
                    help="Apply from this directory instead of apps/api/migrations. For "
                         "tests that need a migration set of their own — writing a probe "
                         "file into the real directory would leak into any other test "
                         "that builds a schema from it.")
    ap.add_argument("--retry-failed", action="store_true",
                    help="Attempt migrations that failed on an earlier run at the same "
                         "checksum. Without this they are skipped — see run()'s docstring.")
    ap.add_argument("--reapply-changed", action="append", default=[], metavar="FILE",
                    help="Run this ONE migration again although it is recorded as applied at another "
                         "checksum. Without it an applied file that changed is not run and the run fails "
                         "— see run()'s docstring. Repeat the flag for more than one file.")
    args = ap.parse_args(argv)

    report = run(
        args.dsn,
        with_compat=args.with_compat,
        only_schema=args.only_schema,
        continue_on_error=args.continue_on_error,
        dry_run=args.dry_run,
        retry_failed=args.retry_failed,
        migrations_dir=Path(args.migrations_dir) if args.migrations_dir else MIGRATIONS_DIR,
        reapply_changed=frozenset(args.reapply_changed),
    )

    if args.json:
        print(json.dumps({
            "applied": report.applied,
            "skipped_already": report.skipped_already,
            "skipped_seed": report.skipped_seed,
            "skipped_failed_before": report.skipped_failed_before,
            "unresolved_failures": report.unresolved_failures,
            "changed_after_apply": report.changed_after_apply,
            "failed": report.failed,
            "duplicate_numbers": report.duplicate_numbers,
            "not_atomic": report.not_atomic,
            "stopped_short": report.stopped_short,
            "messages": report.messages,
            "ok": report.ok,
        }, indent=2))
    else:
        print(f"applied={len(report.applied)} already={len(report.skipped_already)} "
              f"seed_skipped={len(report.skipped_seed)} "
              f"failed_before={len(report.skipped_failed_before)} "
              f"failed={len(report.failed)}")
        if report.duplicate_numbers:
            print(f"WARNING duplicate migration numbers: {report.duplicate_numbers}")
        for f in report.failed:
            print(f"  FAIL {f['file']}: {f['error']}")
        for name in report.unresolved_failures:
            print(f"  FAILED EARLIER, STILL UNAPPLIED {name}")
        for name in report.changed_after_apply:
            print(f"  EDITED AFTER IT APPLIED, NOT RUN AGAIN {name}")
        for name, said in report.messages.items():
            for line in said:
                print(f"  NOTE {name}: {line}")

    annotate(report)
    return 0 if report.ok else 1


def annotate(report: RunReport, stream=None) -> None:
    """One GitHub error annotation per failure, per remembered failure and per file edited after it applied, and one notice per message a
    migration said about itself (`RAISE WARNING 'migration NNN: ...'`).

    The job log of a run that exits 1 says so in a red line at the bottom; an
    annotation puts the FILE NAME on the run's summary page, where the person
    who has to act looks first. Written to STDERR on purpose: stdout is the
    --json document, and the real-Postgres harness parses it from a process that
    inherits GITHUB_ACTIONS, so a workflow command on stdout would make that
    JSON unreadable. Only under Actions; elsewhere the text report is the story.
    """
    if os.environ.get("GITHUB_ACTIONS") != "true":
        return
    stream = stream or sys.stderr
    for name, said in report.messages.items():
        for line in said:
            print("::notice title=Migration message::" + _annotation_text(f"{name}: {line}"), file=stream)
    for f in report.failed:
        print("::error title=Migration failed::"
              + _annotation_text(f"{f['file']}: {f['error']}"), file=stream)
    for name in report.unresolved_failures:
        print("::error title=Migration failed earlier and is still unapplied::"
              + _annotation_text(
                  f"{name} failed on an earlier run at this checksum and has not been retried. "
                  "Fix it (a new checksum runs again) or re-run with --retry-failed; "
                  "see docs/deploy-migrations.md"), file=stream)
    for name in report.changed_after_apply:
        print("::error title=An applied migration was edited and was NOT run again::"
              + _annotation_text(
                  f"{name} is recorded as applied at another checksum. Put the file back; "
                  f"only if a second run is meant, run with --reapply-changed {name}. "
                  "See docs/deploy-migrations.md"), file=stream)


def _annotation_text(text: str) -> str:
    """A workflow command ends at the newline, and % and CR are its escapes."""
    return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")[:500]


if __name__ == "__main__":
    raise SystemExit(main())
