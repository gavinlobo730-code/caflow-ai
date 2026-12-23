"""Migration 880 on real Postgres (POST-B-334, POST-B-332).

    * a recurring task that existed before is measured from the due date it held, and a frequency the engine does not know is refused;
    * an engagement whose notes name a signed letter's number is linked to it where the letter is of the same firm and client, and to nothing else;
    * a letter of another client or firm is refused on both tables, on an insert, on the link and on moving the row to another client;
    * the rollback takes all of it away and the migration goes on again.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
FORWARD = next(p for p in MIGRATIONS.glob("880_*.sql") if "rollback" not in p.name)
BACK = next(MIGRATIONS.glob("880_*_rollback.sql"))
_ADMIN = os.environ.get("HARNESS_PG")
pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

FIRM, OTHER = "88000000-0000-0000-0000-0000000000f1", "88000000-0000-0000-0000-0000000000f2"
MINE, THEIRS, FOREIGN = (f"88000000-0000-0000-0000-0000000000c{i}" for i in (1, 2, 3))
L_MINE, L_THEIRS, L_FOREIGN, L_LEAD, L_SENT = (f"88000000-0000-0000-0000-0000000000e{i}" for i in (1, 2, 3, 4, 5))
SERVICE = "88000000-0000-0000-0000-0000000000d1"


def _run(dsn: str, *args: str, sql: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-tA", *args], input=sql, capture_output=True, text=True)


def _val(dsn: str, sql: str) -> str:
    r = _run(dsn, "-c", sql)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _refusal(dsn: str, sql: str) -> str:
    r = _run(dsn, "-c", sql)
    assert r.returncode != 0, "the database accepted it"
    return r.stderr


SEED = f"""
INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@t.in'), ('{OTHER}', 'G', 'g@t.in');
INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{MINE}', '{FIRM}', 'Mine', 'Proprietorship'),
  ('{THEIRS}', '{FIRM}', 'Theirs', 'Proprietorship'), ('{FOREIGN}', '{OTHER}', 'Foreign', 'Proprietorship');
INSERT INTO engagements (id, firm_id, client_id, engagement_number, title, status, fee_amount_paise) VALUES
  ('{L_MINE}', '{FIRM}', '{MINE}', 'EL-2026-0001', 'A', 'Signed', 2500000), ('{L_THEIRS}', '{FIRM}', '{THEIRS}', 'EL-2026-0002', 'B', 'Signed', 1),
  ('{L_FOREIGN}', '{OTHER}', '{FOREIGN}', 'EL-2026-0001', 'C', 'Signed', 1), ('{L_LEAD}', '{FIRM}', NULL, 'EL-2026-0003', 'D', 'Signed', 1),
  ('{L_SENT}', '{FIRM}', '{MINE}', 'EL-2026-0004', 'E', 'Sent', 1);
"""
FEE = "INSERT INTO fee_engagements (firm_id, client_id, service_type, fee_paise, notes{col}) VALUES ('{firm}', '{client}', 'GST', 1, {notes}{val})"


def _engagement(client: str, notes: str) -> str:
    return FEE.format(col="", val="", firm=FIRM, client=client, notes=f"'{notes}'")


@pytest.fixture()
def dsn(pg_template):
    name, admin = f"e880_{uuid.uuid4().hex[:12]}", f"{_ADMIN.strip()} dbname=postgres"
    if _run(admin, "-c", f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}"').returncode != 0:
        pytest.skip("could not create throwaway db")
    d = f"{_ADMIN.strip()} dbname={name}"
    try:
        r = _run(d, "-f", "-", sql=SEED)
        assert r.returncode == 0, r.stderr
        yield d
    finally:
        _run(admin, "-c", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def _apply(dsn: str, path: Path) -> None:
    r = _run(dsn, "-f", str(path))
    assert r.returncode == 0, r.stderr


def test_what_existed_is_carried_over_and_nothing_is_guessed(dsn):
    _apply(dsn, BACK)
    _apply(dsn, BACK)
    r = _run(dsn, "-f", "-", sql=";\n".join([
        f"INSERT INTO task_recurring_configs (firm_id, title, frequency, next_due_date) VALUES ('{FIRM}', 'T', 'monthly', '2026-02-28')",
        _engagement(MINE, "Auto-created from signed engagement EL-2026-0001 — A"),
        _engagement(MINE, "Auto-created from signed engagement EL-2026-0002"),      # another client's letter
        _engagement(MINE, "Auto-created from signed engagement EL-2026-0004"),      # a letter nobody signed
        _engagement(MINE, "See Auto-created from signed engagement EL-2026-0001"),  # somebody's own sentence
        _engagement(MINE, "Agreed on the phone")]) + ";")
    assert r.returncode == 0, r.stderr
    _apply(dsn, FORWARD)
    _apply(dsn, FORWARD)
    assert _val(dsn, "SELECT anchor_date FROM task_recurring_configs") == "2026-02-28"
    assert _val(dsn, "SELECT string_agg(notes, '|') FROM fee_engagements WHERE engagement_letter_id IS NOT NULL") == \
        "Auto-created from signed engagement EL-2026-0001 — A"
    assert _val(dsn, "SELECT engagement_letter_id FROM fee_engagements WHERE engagement_letter_id IS NOT NULL") == L_MINE


def test_a_frequency_the_engine_does_not_know_is_refused(dsn):
    said = _refusal(dsn, f"INSERT INTO task_recurring_configs (firm_id, title, frequency, next_due_date) VALUES ('{FIRM}', 'T', 'fortnightly', '2026-02-28')")
    assert "task_recurring_configs_frequency_is_known" in said


def test_a_row_that_already_holds_another_word_does_not_stop_the_deploy(dsn):
    _apply(dsn, BACK)
    _val(dsn, f"INSERT INTO task_recurring_configs (firm_id, title, frequency, next_due_date) VALUES ('{FIRM}', 'T', 'fortnightly', '2026-02-28')")
    _apply(dsn, FORWARD)
    assert _val(dsn, "SELECT convalidated FROM pg_constraint WHERE conname = 'task_recurring_configs_frequency_is_known'") == "f"


def _fee(letter: str, client: str = MINE) -> str:
    return FEE.format(col=", engagement_letter_id", val=f", '{letter}'", firm=FIRM, client=client, notes="NULL")


def _schedule(letter: str, client: str = MINE) -> str:
    return ("INSERT INTO billing_schedules (firm_id, client_id, arrangement, service_id, cadence, engagement_letter_id) "
            f"VALUES ('{FIRM}', '{client}', 'retainer', '{SERVICE}', 'monthly', '{letter}')")


@pytest.fixture()
def with_service(dsn):
    cols = _val(dsn, "SELECT string_agg(column_name, ',') FROM information_schema.columns WHERE table_name = 'service_catalogue' "
                     "AND table_schema = 'public' AND is_nullable = 'NO' AND column_default IS NULL")
    values = {"id": f"'{SERVICE}'", "firm_id": f"'{FIRM}'", "client_id": f"'{MINE}'"}
    names = ["id"] + [c for c in cols.split(",") if c and c != "id"]
    _val(dsn, f"INSERT INTO service_catalogue ({', '.join(names)}) VALUES ({', '.join(values.get(n, chr(39) + 'GST' + chr(39)) for n in names)})")
    return dsn


@pytest.mark.parametrize("table, row", [("fee_engagements", _fee), ("billing_schedules", _schedule)])
def test_a_letter_of_another_client_or_firm_is_refused_at_every_write(with_service, table, row):
    dsn = with_service
    for letter in (L_THEIRS, L_FOREIGN, L_LEAD):
        assert "engagement letter belongs to another client or firm" in _refusal(dsn, row(letter))
    _val(dsn, row(L_MINE))
    assert "engagement letter belongs to another" in _refusal(dsn, f"UPDATE {table} SET engagement_letter_id = '{L_THEIRS}'")
    assert "engagement letter belongs to another" in _refusal(dsn, f"UPDATE {table} SET client_id = '{THEIRS}'")
    _val(dsn, f"UPDATE {table} SET client_id = '{THEIRS}', engagement_letter_id = NULL")
    assert _val(dsn, f"SELECT count(*) FROM {table} WHERE client_id = '{THEIRS}'") == "1"


def test_a_letter_that_is_removed_leaves_the_fee_standing(with_service):
    dsn = with_service
    _val(dsn, _schedule(L_MINE))
    _val(dsn, f"DELETE FROM engagements WHERE id = '{L_MINE}'")
    assert _val(dsn, "SELECT count(*), count(engagement_letter_id) FROM billing_schedules") == "1|0"


def test_no_signed_in_role_may_run_the_check_by_itself(dsn):
    for role in ("anon", "authenticated"):
        assert _val(dsn, f"SELECT has_function_privilege('{role}', 'public.assert_row_names_an_engagement_letter_of_its_client()', 'EXECUTE')") == "f"
