"""Hand a signed-in session back the writes the closed list says it no longer holds, on the tables a test names, in a throwaway database.

POST-A-008's tranche migrations (595 onward) take INSERT, UPDATE and DELETE away from `authenticated` on the tables the API now writes
with its privileged client, and each table joins `tests/fixtures/tables_the_signed_in_role_cannot_write.txt` in the change whose migration
takes the write away. That privilege is the FIRST lock. The row policies and the triggers on those tables stay as the SECOND lock, and
several older test modules measure that second lock by writing as a signed-in role (a Manager assigned to the client, a portal client, a
member of another firm). With the first lock in place every such write is refused by the privilege before a policy or a trigger is asked,
so the module would measure nothing, or would read the privilege's refusal as the policy's.

Such a module calls `hand_back(dsn, tables)` on its throwaway copy, naming the tables it writes signed in. The helper grants back what each
tranche migration's rollback grants back (INSERT, UPDATE and DELETE to `authenticated`), on those of the named tables the closed list names,
and on nothing else: a table no migration has closed yet is left as it is, so the same call is right before and after the change that
closes it, and a module never needs a second edit when a later tranche closes another of its tables. It returns the tables it handed
back, so a module can assert it measured what it meant to. The first lock itself is measured by each migration's own file
(`test_595_...` onward) and by the general writer rule.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

_CLOSED_LIST = Path(__file__).resolve().parent / "fixtures" / "tables_the_signed_in_role_cannot_write.txt"


def closed_tables() -> frozenset[str]:
    """The tables the closed list names (comment lines and blanks skipped)."""
    return frozenset(ln.strip() for ln in _CLOSED_LIST.read_text(encoding="utf-8").splitlines()
                     if ln.strip() and not ln.lstrip().startswith("#"))


def hand_back(dsn: str, tables) -> list[str]:
    """Grant `authenticated` INSERT, UPDATE and DELETE on each of `tables` the closed list names; return those, sorted."""
    given = sorted(set(tables) & closed_tables())
    if given:
        sql = "".join(f"GRANT INSERT, UPDATE, DELETE ON public.{t} TO authenticated; " for t in given)
        done = subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-c", sql], capture_output=True, text=True)
        assert done.returncode == 0, done.stderr
    return given


#: 958, and every migration after it that takes a read away in the same words (1011).
_READS = sorted(p for p in (Path(__file__).resolve().parents[1] / "migrations").glob("[0-9]*_*.sql")
                if not p.name.endswith("_rollback.sql") and int(p.name.partition("_")[0]) >= 958)


def reads_taken() -> tuple[frozenset[str], frozenset[str]]:
    """(the tables migration 958 or a later one took SELECT on away from the signed-in role, the ones it reads only by a permission)."""
    sql = "\n".join(p.read_text(encoding="utf-8") for p in _READS)
    return (frozenset(re.findall(r"^REVOKE SELECT ON public\.([a-z0-9_]+)", sql, re.M)),
            frozenset(re.findall(r"^CREATE POLICY ([a-z0-9_]+)_read_tier ON", sql, re.M)))


def hand_back_reads(dsn: str, tables) -> list[str]:
    """The same for reading (POST-A-008, migration 958): give `authenticated` SELECT back on those of `tables` it was taken from, and drop the read tier of
    those that have one. For a module that measures an older rule by READING as a member no route shows the table to. What keeps them unread is
    `test_a_role_reads_only_what_a_route_of_theirs_reads_pg.py`. Returns the tables it changed, sorted."""
    revoked, tiered = reads_taken()
    sql = "".join(f"GRANT SELECT ON public.{t} TO authenticated; " for t in sorted(set(tables) & revoked))
    sql += "".join(f"DROP POLICY {t}_read_tier ON public.{t}; " for t in sorted(set(tables) & tiered))
    if sql:
        done = subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-c", sql], capture_output=True, text=True)
        assert done.returncode == 0, done.stderr
    return sorted(set(tables) & (revoked | tiered))
