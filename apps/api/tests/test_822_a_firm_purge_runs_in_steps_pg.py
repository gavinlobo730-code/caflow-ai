"""A firm's permanent delete runs in steps that each finish inside the database's time limit (migration 822, POST-A-700).

WHAT WAS WRONG
    `platform_purge_firm` (migration 817) did the whole delete in one request, and on 9-12-2026 one confirmed delete met the 8-second
    limit on a single request during its broken-row check and was undone in full, the page saying only "Internal server error".

WHAT IS HELD (a real database)
    * run one step a call (a budget of nothing), the steps end with the same result 817's single call gave: the firm, its lines and
      payslips gone, every other firm's rows as they were, a row broken before the delete left alone, the firm's own files named;
    * every call records how far it got on the request, and a request that is not running is refused;
    * a step that fails undoes only itself, the steps before it stay done, and the next call carries on from there;
    * a request that stopped before deleting anything is planned afresh when it is confirmed again.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import uuid

import pytest

_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(
    not _ADMIN or shutil.which("psql") is None,
    reason="the stepped purge proof requires HARNESS_PG + psql",
)

FIRM, OTHER = "82200000-0000-0000-0000-00000000000a", "82200000-0000-0000-0000-00000000000b"
CLIENT, OTHER_CLIENT = "82200000-0000-0000-0000-0000000000ca", "82200000-0000-0000-0000-0000000000cb"
ACCOUNT, OTHER_ACCOUNT = "82200000-0000-0000-0000-0000000000aa", "82200000-0000-0000-0000-0000000000ab"
ENTRY, OTHER_ENTRY = "82200000-0000-0000-0000-0000000000ea", "82200000-0000-0000-0000-0000000000eb"
EMPLOYEE, OTHER_EMPLOYEE = "82200000-0000-0000-0000-0000000000fa", "82200000-0000-0000-0000-0000000000fb"
RUN, OTHER_RUN = "82200000-0000-0000-0000-0000000000da", "82200000-0000-0000-0000-0000000000db"
NO_SUCH_ENTRY = "82200000-0000-0000-0000-0000000000ee"
REQUEST = "82200000-0000-0000-0000-0000000000a1"
ADMIN_ID = "82200000-0000-0000-0000-0000000000a2"


def _psql(dsn: str, sql: str) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-c", sql], capture_output=True, text=True)


def _one(dsn: str, sql: str) -> str:
    r = subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-tA", "-c", sql], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _count(dsn: str, sql: str) -> int:
    return int(_one(dsn, sql))


SEED = f"""
SET session_replication_role = replica;   -- the rows only, without the posting rules' triggers
INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'Purged', 'p@t.in'), ('{OTHER}', 'Kept', 'k@t.in');
INSERT INTO clients (id, firm_id, client_name, entity_type)
     VALUES ('{CLIENT}', '{FIRM}', 'A', 'Proprietorship'), ('{OTHER_CLIENT}', '{OTHER}', 'B', 'Proprietorship');
INSERT INTO chart_of_accounts (id, firm_id, client_id, account_code, account_name, account_type)
     VALUES ('{ACCOUNT}', '{FIRM}', '{CLIENT}', '1000', 'Bank', 'Asset'), ('{OTHER_ACCOUNT}', '{OTHER}', '{OTHER_CLIENT}', '1000', 'Bank', 'Asset');
INSERT INTO journal_entries (id, firm_id, client_id, entry_date, narration, entry_type)
     VALUES ('{ENTRY}', '{FIRM}', '{CLIENT}', '2026-10-01', 'a', 'Journal'), ('{OTHER_ENTRY}', '{OTHER}', '{OTHER_CLIENT}', '2026-10-01', 'b', 'Journal');
INSERT INTO journal_lines (journal_entry_id, account_id)
     VALUES ('{ENTRY}', '{ACCOUNT}'), ('{ENTRY}', '{ACCOUNT}'), ('{OTHER_ENTRY}', '{OTHER_ACCOUNT}'), ('{OTHER_ENTRY}', '{OTHER_ACCOUNT}'),
            ('{NO_SUCH_ENTRY}', '{OTHER_ACCOUNT}');      -- broken before the purge, and not the purged firm's to remove
INSERT INTO payroll_employees (id, firm_id, client_id, name)
     VALUES ('{EMPLOYEE}', '{FIRM}', '{CLIENT}', 'E'), ('{OTHER_EMPLOYEE}', '{OTHER}', '{OTHER_CLIENT}', 'F');
INSERT INTO payroll_runs (id, firm_id, client_id, month)
     VALUES ('{RUN}', '{FIRM}', '{CLIENT}', '2026-10'), ('{OTHER_RUN}', '{OTHER}', '{OTHER_CLIENT}', '2026-10');
INSERT INTO payroll_slips (run_id, employee_id, gross_paise, net_paise)
     VALUES ('{RUN}', '{EMPLOYEE}', 5000000, 4500000), ('{OTHER_RUN}', '{OTHER_EMPLOYEE}', 6000000, 5400000);
INSERT INTO storage.buckets (id, name) VALUES ('Documents', 'Documents'), ('firm-assets', 'firm-assets'), ('shared-reports', 'shared-reports')
     ON CONFLICT (id) DO NOTHING;
INSERT INTO storage.objects (bucket_id, name) VALUES
     ('Documents', '{FIRM}/{CLIENT}/bill.pdf'), ('Documents', '{OTHER}/{OTHER_CLIENT}/bill.pdf'),
     ('firm-assets', 'logos/{FIRM}/logo.png'), ('firm-assets', 'logos/{OTHER}/logo.png'),
     ('shared-reports', 'shared_reports/{CLIENT}/r.pdf'), ('shared-reports', 'shared_reports/{OTHER_CLIENT}/r.pdf');
INSERT INTO platform_purge_requests (id, target_firm_id, firm_name, requested_by_auth_id, requested_at, wipe_after, status,
                                     confirmed_by_auth_id, confirmed_at)
     VALUES ('{REQUEST}', '{FIRM}', 'Purged', '{ADMIN_ID}', now() - interval '2 days', now() - interval '1 day', 'running',
             '{ADMIN_ID}', now() - interval '1 hour');
SET session_replication_role = DEFAULT;
"""


@pytest.fixture()
def world(pg_template):
    admin = _ADMIN.strip()
    name = f"e822_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        seed = _psql(dsn, SEED)
        assert seed.returncode == 0, seed.stderr
        yield dsn
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


_AS_SERVICE = "SET request.jwt.claims = '{\"role\": \"service_role\"}'; SET ROLE service_role; "


def _step(dsn: str, budget_ms: int = 0) -> dict:
    out = _one(dsn, _AS_SERVICE + f"SELECT public.platform_purge_firm_step('{REQUEST}', {budget_ms})::text;")
    return json.loads(out.splitlines()[-1])


def _run_to_the_end(dsn: str, budget_ms: int = 0) -> tuple[dict, int]:
    calls, answer = 0, {"done": False}
    while not answer["done"]:
        answer = _step(dsn, budget_ms)
        calls += 1
        assert calls < 5000, "the steps never ended"
    return answer, calls


def _lines(dsn: str, entry: str) -> int:
    return _count(dsn, f"SELECT count(*) FROM journal_lines WHERE journal_entry_id = '{entry}'")


def _slips(dsn: str, run: str) -> int:
    return _count(dsn, f"SELECT count(*) FROM payroll_slips WHERE run_id = '{run}'")


def test_one_step_a_call_ends_where_817s_single_call_ended(world):
    first = _step(world)
    assert first["done"] is False and first["steps_done"] == 0 and first["deleted_any"] is False, "the first call only plans"
    assert _count(world, f"SELECT count(*) FROM firms WHERE id = '{FIRM}'") == 1, "planning deleted something"

    answer, calls = _run_to_the_end(world)

    assert calls > 10, "a budget of nothing should take one step a call"
    assert _count(world, f"SELECT count(*) FROM firms WHERE id = '{FIRM}'") == 0
    assert _count(world, f"SELECT count(*) FROM clients WHERE firm_id = '{FIRM}'") == 0
    assert (_lines(world, ENTRY), _slips(world, RUN)) == (0, 0), "a line or a payslip of the purged firm survived it"
    assert answer["dependent_rows_deleted"] == 3 and answer["clients_deleted"] == 1
    assert (_lines(world, OTHER_ENTRY), _slips(world, OTHER_RUN)) == (2, 1), "the purge reached another firm"
    assert _lines(world, NO_SUCH_ENTRY) == 1, "a row broken before the purge is not the purge's to remove"
    assert sorted((f["bucket"], f["name"]) for f in answer["files"]) == [
        ("Documents", f"{FIRM}/{CLIENT}/bill.pdf"),
        ("firm-assets", f"logos/{FIRM}/logo.png"),
        ("shared-reports", f"shared_reports/{CLIENT}/r.pdf"),
    ]
    assert _count(world, "SELECT count(*) FROM storage.objects") == 6
    assert answer["steps_done"] == answer["steps_total"]


def test_a_generous_budget_takes_many_steps_a_call(world):
    _step(world)                                       # the plan
    answer, calls = _run_to_the_end(world, budget_ms=60000)
    assert calls == 1 and answer["done"] is True
    assert _count(world, f"SELECT count(*) FROM firms WHERE id = '{FIRM}'") == 0


def test_every_call_records_how_far_it_got(world):
    _step(world)
    _step(world)
    progress = json.loads(_one(world, f"SELECT progress::text FROM platform_purge_requests WHERE id = '{REQUEST}'"))
    assert progress["steps_done"] == 1 and progress["steps_total"] > 10 and progress["clients"] == 1
    assert _one(world, f"SELECT last_step_at IS NOT NULL FROM platform_purge_requests WHERE id = '{REQUEST}'") == "t"


def test_a_request_that_is_not_running_is_refused(world):
    assert _psql(world, f"UPDATE platform_purge_requests SET status = 'failed' WHERE id = '{REQUEST}'").returncode == 0
    r = subprocess.run(["psql", world, "-v", "ON_ERROR_STOP=1", "-X", "-tA", "-c",
                        _AS_SERVICE + f"SELECT public.platform_purge_firm_step('{REQUEST}', 0);"], capture_output=True, text=True)
    assert r.returncode != 0 and "not running" in r.stderr


def test_a_failed_step_undoes_only_itself_and_the_next_call_carries_on(world):
    _step(world)
    for _ in range(40):                                # past the broken-row checks and into the deletes
        if _step(world)["deleted_any"]:
            break
    done_before = _count(world, f"SELECT count(*) FROM platform_purge_steps WHERE request_id = '{REQUEST}' AND done")
    nxt = _one(world, f"SELECT seq FROM platform_purge_steps WHERE request_id = '{REQUEST}' AND NOT done ORDER BY seq LIMIT 1")
    saved = _one(world, f"SELECT target FROM platform_purge_steps WHERE request_id = '{REQUEST}' AND seq = {nxt}")
    assert _psql(world, f"UPDATE platform_purge_steps SET target = 'no_such_table' WHERE request_id = '{REQUEST}' AND seq = {nxt}"
                 ).returncode == 0
    r = subprocess.run(["psql", world, "-v", "ON_ERROR_STOP=1", "-X", "-tA", "-c",
                        _AS_SERVICE + f"SELECT public.platform_purge_firm_step('{REQUEST}', 0);"], capture_output=True, text=True)
    assert r.returncode != 0
    assert _count(world, f"SELECT count(*) FROM platform_purge_steps WHERE request_id = '{REQUEST}' AND done") == done_before
    assert _psql(world, f"UPDATE platform_purge_steps SET target = '{saved}' WHERE request_id = '{REQUEST}' AND seq = {nxt}"
                 ).returncode == 0
    answer, _ = _run_to_the_end(world)
    assert answer["done"] and _count(world, f"SELECT count(*) FROM firms WHERE id = '{FIRM}'") == 0


def test_a_request_that_deleted_nothing_is_planned_afresh_when_confirmed_again(world):
    _step(world)
    _step(world)                                       # one broken-row check: nothing deleted
    assert _psql(world, f"UPDATE platform_purge_steps SET target = 'changed' WHERE request_id = '{REQUEST}' AND seq = 1"
                 ).returncode == 0
    assert _psql(world, f"UPDATE platform_purge_requests SET confirmed_at = now() WHERE id = '{REQUEST}'").returncode == 0
    first = _step(world)
    assert first["steps_done"] == 0, "a newer confirmation over an attempt that deleted nothing plans again"
    assert _one(world, f"SELECT target <> 'changed' FROM platform_purge_steps WHERE request_id = '{REQUEST}' AND seq = 1") == "t"


def test_a_signed_in_session_may_not_run_a_step(world):
    assert _one(world, "SELECT has_function_privilege('authenticated', 'public.platform_purge_firm_step(uuid, integer)', 'EXECUTE')"
                ) == "f"
