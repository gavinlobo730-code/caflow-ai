"""Every migration applies to an empty database, in order, and none fails (POST-B-307).

WHAT THIS HOLDS
    A new database can be built from the files in `migrations/` and nothing else. Until 29-12-2026 ten early files failed on one, this module held a list of
    the ten, and a database built here was short of what they add. Now a file that fails is a defect to correct before it is merged, whatever its number: there
    is no list to put its name on. What the ten do instead is `STOPS_FROM_ZERO` in the runner, and whether the result is production's database is
    `test_a_database_built_from_nothing_is_the_same_database_pg.py`.

Runs only where a Postgres is available (HARNESS_PG set to a keyword DSN without a dbname, and `psql` on PATH), which is the `migration apply` job in CI.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

import pytest

API_ROOT = Path(__file__).resolve().parents[1]
RUNNER = API_ROOT / "scripts" / "db" / "apply_migrations.py"
sys.path.insert(0, str(RUNNER.parent))
import apply_migrations as am  # noqa: E402

_ADMIN = os.environ.get("HARNESS_PG")
pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="needs HARNESS_PG and psql")


def _psql(dsn: str, sql: str) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-tA", "-c", sql], capture_output=True, text=True)


def _run(dsn: str, *more: str) -> tuple[dict, int]:
    """The runner's own report and its exit code. stdout is the JSON and nothing else; what it says as it goes is on stderr."""
    proc = subprocess.run([sys.executable, str(RUNNER), "--dsn", dsn, "--only-schema", "--json", *more], capture_output=True, text=True, cwd=str(API_ROOT))
    return json.loads(proc.stdout), proc.returncode


@pytest.fixture()
def built(pg_template):
    """A database of this test's own, from the session's build."""
    admin = _ADMIN.strip()
    name = f"harness_{uuid.uuid4().hex[:12]}"
    if _psql(f"{admin} dbname=postgres", f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode:
        pytest.skip("could not clone the migrated template")
    try:
        yield f"{admin} dbname={name}"
    finally:
        _psql(f"{admin} dbname=postgres", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def test_every_migration_applies_to_an_empty_database(pg_template):
    report = pg_template.report
    assert not report["failed"], ("these migrations do not apply to a new database. Correct each file; there is no list of failures to add it to:\n"
                                  + "\n".join(f"  {f['file']}: {f['error']}" for f in report["failed"]))
    files = [m.name for m in am.discover_migrations() if not m.is_seed]
    assert len(files) > 800, "the runner found almost nothing, so this would pass over an empty set"
    assert report["applied"] == files and report["ok"]


def test_the_ten_early_files_are_applied_up_to_their_stop_and_say_so(pg_template):
    assert pg_template.report["stopped_short"] == {name: stop.why for name, stop in am.STOPS_FROM_ZERO.items()}


def test_a_second_run_has_nothing_to_do(built, pg_template):
    report, code = _run(built)
    assert code == 0 and report["applied"] == [] and report["failed"] == [] and report["stopped_short"] == {}
    assert report["skipped_already"] == pg_template.report["applied"]


def test_a_database_the_older_runner_built_is_taken_as_it_is(built):
    """It remembers the ten as failures, and holds what each left behind, which is what this runner runs of them. They are recorded as applied and not run
    again, even when a retry is asked for: a second run of 055 puts back a guard migration 213 replaced, and a posted entry could not be reversed."""
    ten = ", ".join(f"'{name}'" for name in am.STOPS_FROM_ZERO)
    moved = _psql(built, f"INSERT INTO schema_migration_failures (filename, checksum, error) SELECT filename, checksum, 'as the older runner left it' "
                         f"FROM schema_migrations WHERE filename IN ({ten}); DELETE FROM schema_migrations WHERE filename IN ({ten});")
    assert moved.returncode == 0, moved.stderr
    guard = "SELECT md5(prosrc) FROM pg_proc WHERE proname = 'prevent_posted_journal_modification';"
    before = _psql(built, guard).stdout
    assert before.strip()
    report, code = _run(built, "--retry-failed")
    assert code == 0 and report["applied"] == [] and report["unresolved_failures"] == []
    assert _psql(built, f"SELECT count(*) FROM schema_migrations WHERE filename IN ({ten});").stdout.strip() == "10"
    assert _psql(built, "SELECT count(*) FROM schema_migration_failures;").stdout.strip() == "0"
    assert _psql(built, guard).stdout == before


def test_the_numbers_used_twice_are_reported(pg_template):
    """Six numbers were each given to two files before a check stopped it (`test_migration_numbering.py`); the runner orders a pair by name and says so."""
    assert {int(k) for k in pg_template.report["duplicate_numbers"]} == {45, 46, 94, 95, 96, 97}
