"""Production grants what the migrations say it grants (POST-B-302).

WHY
    Every other test's database is built from the migrations, so a grant only production lacks is invisible to all of them: on 1 September 2026 the
    server's own role could not write five money tables there, every receipt and purchase bill failed with SQLSTATE 42501, and the suite was green. The
    columns and the guards have been compared with a snapshot of production since; the grants were not.

WHAT IS HELD
    * nothing the migrations grant the server (`service_role`) or a signed-in member (`authenticated`) is missing in production;
    * what production grants the public key (`anon`) or a signed-in member beyond the migrations is on the reviewed list below, each with why it is
      harmless and what ends it, and the list only shrinks;
    * the snapshot is the one its meta file describes, so an edit by hand is caught.
The first comparison, on 24 December 2026, found NOTHING missing. What it found beyond is the list.

A table or function that a migration above the snapshot's high-water mark creates, grants, revokes or drops is in flight and excused: production has not
applied it yet, and a pull request that adds a table would otherwise fail its own check. docs/schema-drift.md says how to refresh the snapshot.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
_FIXTURE = _ROOT / "tests" / "fixtures" / "production_privileges.json"
_META = json.loads(_FIXTURE.with_suffix(".meta.json").read_text(encoding="utf-8"))
_ADMIN = os.environ.get("HARNESS_PG")
_NEEDS_PG = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="needs HARNESS_PG and psql")

_spec = importlib.util.spec_from_file_location("privilege_snapshot", _ROOT / "scripts" / "db" / "privilege_snapshot.py")
ps = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ps)

_NOT_BUILT = ("a table whose migration ({}) stops part-way on a database built from scratch (POST-B-307), so the build has no grant to compare; production's "
              "own policies {}")
_FIRM_AND_CLIENT = "keep a member to their firm and to the clients assigned to them"
_NO_POLICY = "are none with row security on, so a signed-in read returns nothing"
_TRIGGER = ("a trigger function migration 144 found in production and no migration creates; it takes no argument and answers only as a trigger, so calling it "
            "by hand is refused by Postgres itself")
#: What production grants beyond the migrations, reviewed on 24 December 2026. It may only shrink.
BEYOND: dict[str, str] = {
    "anon x prevent_itr_version_mutation()": _TRIGGER,
    "anon x prevent_snapshot_mutation()": _TRIGGER,
    "authenticated x prevent_itr_version_mutation()": _TRIGGER,
    "authenticated x prevent_snapshot_mutation()": _TRIGGER,
    "authenticated r ai_memory_triggers": _NOT_BUILT.format("070", _FIRM_AND_CLIENT),
    "authenticated r assignment_rules": _NOT_BUILT.format("045", "keep a member to their firm"),
    "authenticated r pattern_anomalies": _NOT_BUILT.format("070", _FIRM_AND_CLIENT),
    "authenticated r workflow_conditions": _NOT_BUILT.format("068", _NO_POLICY),
    "authenticated r workflow_triggers": _NOT_BUILT.format("068", _NO_POLICY),
    "authenticated r year_end_reports": _NOT_BUILT.format("070", _FIRM_AND_CLIENT),
}

_IN_FLIGHT = re.compile(
    r"(?:create\s+table\s+(?:if\s+not\s+exists\s+)?|drop\s+table\s+(?:if\s+exists\s+)?|create\s+(?:or\s+replace\s+)?function\s+|drop\s+function\s+(?:if\s+exists\s+)?"
    r"|(?:grant|revoke)\s+[a-z ,]+?\s+on\s+(?:table\s+|function\s+)?)(?:public\.)?([a-z_][a-z0-9_]*)")


def in_flight(through: int, migrations: Path = _ROOT / "migrations") -> set[str]:
    names: set[str] = set()
    for sql in migrations.glob("*.sql"):
        number = sql.name.split("_", 1)[0]
        if number.isdigit() and int(number) > through and "rollback" not in sql.name:
            names |= set(_IN_FLIGHT.findall(sql.read_text(encoding="utf-8").lower()))
    return names


def _settled(found: list[str], names: set[str]) -> list[str]:
    return [f for f in found if f.split(" ", 2)[2].split("(")[0] not in names]


# ── the comparison itself, over two small maps (runs without a database) ────────────────────────────────────────────

def _snap(tables=(), functions=()):
    return ps.grouped({"tables": list(tables), "functions": list(functions)})


def test_a_grant_production_lacks_is_found_whichever_letter_it_is():
    declared = _snap([("receipts", "service_role", "adrw"), ("tasks", "authenticated", "r")], [("f()", "service_role")])
    live = _snap([("receipts", "service_role", "r")])
    assert ps.compare(declared, live)["missing_from_production"] == [
        "authenticated r tasks", "service_role a receipts", "service_role d receipts", "service_role w receipts", "service_role x f()"]


def test_what_the_public_key_lacks_is_not_a_fault_and_what_it_has_beyond_is():
    declared, live = _snap([], [("g()", "anon")]), _snap([("leads", "anon", "r")])
    assert ps.compare(declared, live) == {"missing_from_production": [], "beyond_the_migrations": ["anon r leads"]}


def test_an_object_a_later_migration_touches_is_in_flight_and_one_it_only_mentions_is_not(tmp_path):
    (tmp_path / "900_a.sql").write_text("-- receipts are mentioned here\nCREATE TABLE IF NOT EXISTS public.new_one (id uuid);\nREVOKE INSERT, UPDATE ON public.tasks FROM authenticated;\n")
    (tmp_path / "899_b.sql").write_text("CREATE TABLE old_one (id uuid);")
    names = in_flight(899, tmp_path)
    assert names == {"new_one", "tasks"}
    assert _settled(["service_role a new_one", "authenticated w tasks", "service_role a receipts"], names) == ["service_role a receipts"]


def test_the_snapshot_is_the_one_its_meta_file_describes():
    live = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    assert ps.md5_of(live) == {"tables_md5": _META["tables_md5"], "functions_md5": _META["functions_md5"]}
    assert sum(len(may) * len(names) for by in live["tables"].values() for may, names in by.items()) == _META["table_privileges"] > 1900
    assert sum(map(len, live["functions"].values())) == _META["function_privileges"]


# ── production against the migrations ───────────────────────────────────────────────────────────────────────────────

def _trigger_functions(dsn: str) -> set[str]:
    """The functions that answer only as a trigger. Migration 933 took EXECUTE on every one of them from everybody signed in, by rule and not by name, so
    the in-flight reading of the migrations' text cannot see which; and Postgres refuses such a call by itself, so production holding it is harmless."""
    import subprocess
    out = subprocess.run(["psql", dsn, "-X", "-q", "-tA", "-c", "SELECT p.oid::regprocedure FROM pg_proc p WHERE p.pronamespace = 'public'::regnamespace "
                          "AND p.prorettype = 'trigger'::regtype"], capture_output=True, text=True).stdout
    return {line.removeprefix("public.") for line in out.splitlines() if line}


@pytest.fixture(scope="module")
def found(pg_template):
    dsn = f"{_ADMIN.strip()} dbname={pg_template.name}"
    names, triggers = in_flight(int(_META["applied_through_migration"])), _trigger_functions(dsn)
    out = {k: _settled(v, names) for k, v in ps.compare(ps.capture(dsn), json.loads(_FIXTURE.read_text(encoding="utf-8"))).items()}
    out["beyond_the_migrations"] = [g for g in out["beyond_the_migrations"] if not (g.split()[1] == "x" and g.split()[2] in triggers)]
    return out


@_NEEDS_PG
def test_production_lacks_no_grant_the_server_or_a_member_needs(found):
    assert not found["missing_from_production"], (
        "Production does not grant what the migrations say it does, so these calls are refused there (SQLSTATE 42501) and pass here. Write a migration "
        "that grants them:\n  " + "\n  ".join(found["missing_from_production"]))


@_NEEDS_PG
def test_what_production_grants_beyond_the_migrations_is_reviewed_and_only_shrinks(found):
    beyond = set(found["beyond_the_migrations"])
    assert not beyond - set(BEYOND), "production is looser than the migrations here, and nobody has reviewed it:\n  " + "\n  ".join(sorted(beyond - set(BEYOND)))
    assert not set(BEYOND) - beyond, f"no longer granted beyond the migrations, take off the list: {sorted(set(BEYOND) - beyond)}"


@_NEEDS_PG
def test_the_two_ways_of_hashing_a_database_agree(pg_template):
    """MD5_SQL is what a refresh through a SQL console proves itself with, so it has to answer what the file's own hash answers."""
    import subprocess
    dsn = f"{_ADMIN.strip()} dbname={pg_template.name}"
    out = subprocess.run(["psql", dsn, "-X", "-q", "-tA", "-F", " ", "-c", ps.MD5_SQL], capture_output=True, text=True).stdout.split()
    assert out == list(ps.md5_of(ps.capture(dsn)).values())
