"""Migration 828 on a real database: the notification type a mention on a task is written with (POST-A-199).

WHAT ONLY POSTGRES CAN PROVE: 'task_mention' is accepted, every type migration 765 allowed still is, an unknown one is refused by
notifications_type_check; the migration runs twice; its rollback removes the mention notices and the type, after which the
migration applies again.

Runs only when HARNESS_PG is set + psql on PATH; skips in the mock-mode job.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

API_ROOT = Path(__file__).resolve().parents[1]
MIGRATION = next(p for p in API_ROOT.glob("migrations/828_*.sql") if not p.name.endswith("_rollback.sql"))
ROLLBACK = next(API_ROOT.glob("migrations/828_*_rollback.sql"))
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

FIRM = "82800000-0000-0000-0000-000000000001"
USER, AUTH = "82800000-0000-0000-0000-00000000000a", "82800000-1111-0000-0000-000000000001"
OLDER = ("task_assigned", "risk_detected", "document_processed", "compliance_due", "ai_recommendation", "status_changed",
         "task_reassigned", "due_soon", "overdue", "task_overdue", "recurring_generated", "workflow", "portal_message", "second_device")


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    args = ["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q"] + (["-tA"] if tuples else [])
    return subprocess.run(args + ["-c", sql], capture_output=True, text=True)


def _run(dsn: str, path: Path) -> None:
    r = subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-f", str(path)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def _notice(dsn: str, kind: str) -> subprocess.CompletedProcess:
    return _psql(dsn, f"INSERT INTO notifications (firm_id, user_id, type, title, body, severity) "
                      f"VALUES ('{FIRM}', '{USER}', '{kind}', 't', 'b', 'info');")


@pytest.fixture()
def dsn(pg_template):
    admin = _ADMIN.strip()
    name = f"e828_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    d = f"{admin} dbname={name}"
    try:
        r = _psql(d, f"""
            INSERT INTO auth.users (id, email) VALUES ('{AUTH}', 'p@t.in');
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@t.in');
            INSERT INTO users (id, firm_id, auth_user_id, email, full_name, role, is_active)
                 VALUES ('{USER}', '{FIRM}', '{AUTH}', 'p@t.in', 'P', 'Partner', true);
        """)
        assert r.returncode == 0, r.stderr
        yield d
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def test_a_mention_notice_is_accepted_and_every_older_type_still_is(dsn):
    for kind in ("task_mention",) + OLDER:
        r = _notice(dsn, kind)
        assert r.returncode == 0, (kind, r.stderr)
    bad = _notice(dsn, "not_a_type")
    assert bad.returncode != 0 and "notifications_type_check" in bad.stderr


def test_it_runs_twice_and_its_rollback_takes_the_type_and_its_notices_away(dsn):
    _run(dsn, MIGRATION)
    assert _notice(dsn, "task_mention").returncode == 0
    _run(dsn, ROLLBACK)
    r = _psql(dsn, "SELECT count(*) FROM notifications WHERE type = 'task_mention';", tuples=True)
    assert r.stdout.strip() == "0"
    assert _notice(dsn, "task_mention").returncode != 0
    assert _notice(dsn, "second_device").returncode == 0
    _run(dsn, MIGRATION)
    assert _notice(dsn, "task_mention").returncode == 0
