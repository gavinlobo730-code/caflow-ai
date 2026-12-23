#!/usr/bin/env python3
"""Who may do what, table by table and function by function, as one comparable snapshot (POST-B-302).

WHY THIS EXISTS BESIDE schema_snapshot.py AND guard_snapshot.py
    Those two compare the columns and the guards. Neither sees a GRANT, and a grant is what failed: on 1 September 2026 the server's own role had no
    INSERT, UPDATE or DELETE on five money tables in production, so every receipt and purchase bill was refused with SQLSTATE 42501 while the whole suite
    passed, because every test's database is built from the migrations. `test_the_service_role_reaches_every_table_the_app_uses_pg.py` holds the shape over
    that built database; it cannot know what production really grants.

WHAT IT CAPTURES
    For `anon`, `authenticated` and `service_role`: the four row privileges of every table in `public` (r read, a insert, w update, d delete), grouped so a
    diff can be read, and the functions each may run. Functions an extension owns are left out: a local Postgres keeps pg_trgm in `public` and Supabase
    does not. Column grants are the guard list's business (`tests/fixtures/tables_a_signed_in_session_reaches_outside_the_matrix.txt`).

USAGE
    python scripts/db/privilege_snapshot.py --dsn "postgresql://..." > live_privileges.json
    PRIVILEGE_SQL is exported so the same question can be asked through a SQL console; `md5_of` hashes a snapshot the way MD5_SQL hashes the database, so one
    assembled any other way can be proved equal to a real capture. docs/schema-drift.md has the steps.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys

ROLES = ("anon", "authenticated", "service_role")
_ROLE_VALUES = ", ".join(f"('{r}')" for r in ROLES)

_TABLES = f"""SELECT c.relname::text AS tbl, r.rolname AS role, string_agg(p.letter, '' ORDER BY p.letter) AS may
    FROM pg_class c CROSS JOIN (VALUES {_ROLE_VALUES}) r(rolname)
    CROSS JOIN (VALUES ('SELECT', 'r'), ('INSERT', 'a'), ('UPDATE', 'w'), ('DELETE', 'd')) p(priv, letter)
   WHERE c.relnamespace = 'public'::regnamespace AND c.relkind IN ('r', 'p') AND has_table_privilege(r.rolname, c.oid, p.priv)
   GROUP BY 1, 2"""
_FUNCTIONS = f"""SELECT f.oid::regprocedure::text AS fn, r.rolname AS role
    FROM pg_proc f CROSS JOIN (VALUES {_ROLE_VALUES}) r(rolname)
   WHERE f.pronamespace = 'public'::regnamespace AND has_function_privilege(r.rolname, f.oid, 'EXECUTE')
     AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.classid = 'pg_proc'::regclass AND d.objid = f.oid AND d.deptype = 'e')"""

PRIVILEGE_SQL = f"""SELECT json_build_object(
  'tables', (SELECT json_agg(json_build_array(tbl, role, may) ORDER BY tbl, role) FROM ({_TABLES}) t),
  'functions', (SELECT json_agg(json_build_array(fn, role) ORDER BY fn, role) FROM ({_FUNCTIONS}) f));"""

MD5_SQL = f"""SELECT
  (SELECT md5(string_agg(tbl || ':' || role || ':' || may, E'\\n' ORDER BY tbl COLLATE "C", role COLLATE "C")) FROM ({_TABLES}) t) AS tables_md5,
  (SELECT md5(string_agg(fn || ':' || role, E'\\n' ORDER BY fn COLLATE "C", role COLLATE "C")) FROM ({_FUNCTIONS}) f) AS functions_md5;"""


def grouped(raw: dict) -> dict:
    """The readable form the fixture keeps: role, then what it may do, then the names."""
    out: dict = {"tables": {}, "functions": {}}
    for tbl, role, may in raw["tables"]:
        out["tables"].setdefault(role, {}).setdefault(may, []).append(tbl)
    for fn, role in raw["functions"]:
        out["functions"].setdefault(role, []).append(fn)
    for by_may in out["tables"].values():
        for names in by_may.values():
            names.sort()
    for names in out["functions"].values():
        names.sort()
    return {"tables": {r: dict(sorted(out["tables"][r].items())) for r in sorted(out["tables"])},
            "functions": {r: out["functions"][r] for r in sorted(out["functions"])}}


def md5_of(snapshot: dict) -> dict:
    """MD5_SQL's two figures, worked out from the grouped form."""
    tables = sorted((t, role, may) for role, by_may in snapshot["tables"].items() for may, names in by_may.items() for t in names)
    functions = sorted((f, role) for role, names in snapshot["functions"].items() for f in names)
    return {"tables_md5": hashlib.md5("\n".join(":".join(x) for x in tables).encode()).hexdigest(),
            "functions_md5": hashlib.md5("\n".join(":".join(x) for x in functions).encode()).hexdigest()}


def _grants(snapshot: dict) -> set[tuple[str, str, str]]:
    """(role, object, letter); a function's letter is x."""
    return ({(role, t, letter) for role, by_may in snapshot["tables"].items() for may, names in by_may.items() for t in names for letter in may}
            | {(role, f, "x") for role, names in snapshot["functions"].items() for f in names})


def compare(declared: dict, live: dict) -> dict[str, list[str]]:
    """What production lacks and what it gives beyond the migrations, each finding as `role letter object`. `anon` is compared only for what it has
    beyond them: a privilege the public key lacks in production is not a thing the product needs."""
    want, have = _grants(declared), _grants(live)
    say = lambda found: sorted(f"{role} {letter} {name}" for role, name, letter in found)  # noqa: E731
    return {"missing_from_production": say(g for g in want - have if g[0] != "anon"),
            "beyond_the_migrations": say(g for g in have - want if g[0] != "service_role")}


def capture(dsn: str) -> dict:
    r = subprocess.run(["psql", dsn, "-X", "-q", "-tA", "-v", "ON_ERROR_STOP=1", "-c", PRIVILEGE_SQL], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip())
    return grouped(json.loads(r.stdout))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dsn", required=True)
    json.dump(capture(ap.parse_args().dsn), sys.stdout, indent=1)
    print()
