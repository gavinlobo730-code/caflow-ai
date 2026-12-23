"""
R3.3 — proves migration 166's grant hardening of fixed_assets on real PostgreSQL.

apps/web/app/accounting/fixed-assets/page.tsx was reachable only by typing the URL and wrote directly to `fixed_assets` from the
browser, past the backend's depreciation and journal logic. Against a real Postgres with every migration applied: a signed-in
member can still SELECT their own firm's assets, INSERT, UPDATE and DELETE are refused with "permission denied", and the
service-role path the API uses is unaffected. (166 did the same to `sales_invoices`, an orphan copy of `client_sales_invoices`;
migration 879 dropped that table, empty, so nothing of it is left to hold here.)

Simulates a signed-in PostgREST session the way test_164_capital_gains_is_locked_down_pg.py does: `SET request.jwt.claims` and
`SET ROLE authenticated` in one psql session. Runs only when HARNESS_PG is set and psql is on PATH.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

API_ROOT = Path(__file__).resolve().parents[1]
RUNNER = API_ROOT / "scripts" / "db" / "apply_migrations.py"
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(
    not _ADMIN or shutil.which("psql") is None or not RUNNER.exists(),
    reason="the fixed-asset lock-down proof requires HARNESS_PG + psql",
)


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    args = ["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q"]
    if tuples:
        args += ["-tA"]
    args += ["-c", sql]
    return subprocess.run(args, capture_output=True, text=True)


@pytest.fixture()
def migrated_db(pg_template):
    admin = _ADMIN.strip()
    dbname = f"r33_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{dbname}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={dbname}"
    try:
        # Schema comes from the session-scoped template (conftest.pg_template),
        # applied once instead of once per test. `failed` is that run's report.
        failed = pg_template.failed
        assert "025_fixed_assets.sql" not in failed
        assert "166_harden_legacy_invoice_and_fixed_asset_rls.sql" not in failed
        yield dsn
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{dbname}" WITH (FORCE);')


@pytest.fixture()
def seeded(migrated_db):
    # fixed_assets (migration 025) predates migration 084 (assignment-scoped
    # RLS, Module 9.0/M5) and has a client_id column, so it ALSO carries an
    # "AS RESTRICTIVE" can_access_client() policy requiring Partner (firm-wide) or an
    # explicit user_client_assignments row -- same subtlety documented in
    # test_164_capital_gains_is_locked_down_pg.py. Using role='Partner' keeps this
    # test focused on R3.3's actual fix (SELECT allowed, writes denied).
    dsn = migrated_db
    firm1 = str(uuid.uuid4())
    client1 = str(uuid.uuid4())
    staff_auth_id = str(uuid.uuid4())
    asset = str(uuid.uuid4())
    seed = _psql(dsn, f"""
        INSERT INTO auth.users (id, email) VALUES ('{staff_auth_id}', 'staff1@test.in');
        INSERT INTO firms (id, name, email) VALUES ('{firm1}','R3.3 Firm','r33@test.in');
        INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES
          ('{client1}','{firm1}','R3.3 Client','Private Limited');
        INSERT INTO users (id, firm_id, auth_user_id, full_name, email, role) VALUES
          (gen_random_uuid(), '{firm1}', '{staff_auth_id}', 'Staff One', 'staff1@test.in', 'Partner');
        INSERT INTO fixed_assets (id, firm_id, client_id, asset_name, asset_category,
          purchase_date, purchase_cost_paise, depreciation_method, useful_life_years)
          VALUES ('{asset}','{firm1}','{client1}','Legacy laptop','Computers',
                  '2024-01-01',10000000,'WDV',3);
    """)
    assert seed.returncode == 0, seed.stderr
    return {"dsn": dsn, "firm1": firm1, "client1": client1,
            "staff_auth_id": staff_auth_id, "asset": asset}


def _as_authenticated(auth_user_id: str) -> str:
    return (
        f"SET request.jwt.claims = '{{\"sub\": \"{auth_user_id}\"}}'; "
        f"SET ROLE authenticated; "
    )


def test_own_firm_staff_can_still_select_the_register(seeded):
    dsn = seeded["dsn"]
    r = _psql(dsn, _as_authenticated(seeded["staff_auth_id"]) +
              f"SELECT asset_name FROM fixed_assets WHERE id = '{seeded['asset']}';", tuples=True)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "Legacy laptop"


def test_authenticated_insert_is_denied(seeded):
    dsn = seeded["dsn"]
    new_asset = str(uuid.uuid4())
    r = _psql(dsn, _as_authenticated(seeded["staff_auth_id"]) +
              f"INSERT INTO fixed_assets (id, firm_id, client_id, asset_name, asset_category, "
              f"purchase_date, purchase_cost_paise, depreciation_method, useful_life_years) "
              f"VALUES ('{new_asset}','{seeded['firm1']}','{seeded['client1']}','Hacked asset','Computers', "
              f"'2024-01-01',1,'WDV',3);")
    assert r.returncode != 0
    assert "permission denied" in r.stderr.lower()


def test_authenticated_update_is_denied(seeded):
    dsn = seeded["dsn"]
    r = _psql(dsn, _as_authenticated(seeded["staff_auth_id"]) +
              f"UPDATE fixed_assets SET purchase_cost_paise = 1 WHERE id = '{seeded['asset']}';")
    assert r.returncode != 0 and "permission denied" in r.stderr.lower()


def test_authenticated_delete_is_denied(seeded):
    dsn = seeded["dsn"]
    r = _psql(dsn, _as_authenticated(seeded["staff_auth_id"]) +
              f"DELETE FROM fixed_assets WHERE id = '{seeded['asset']}';")
    assert r.returncode != 0 and "permission denied" in r.stderr.lower()


def test_service_role_can_still_do_everything(seeded):
    dsn = seeded["dsn"]
    new_asset = str(uuid.uuid4())
    r = _psql(dsn,
              f"SET ROLE service_role; "
              f"INSERT INTO fixed_assets (id, firm_id, client_id, asset_name, asset_category, "
              f"purchase_date, purchase_cost_paise, depreciation_method, useful_life_years) "
              f"VALUES ('{new_asset}','{seeded['firm1']}','{seeded['client1']}','Backend asset','Computers', "
              f"'2024-01-01',10000000,'WDV',3); "
              f"UPDATE fixed_assets SET purchase_cost_paise = 20000000 WHERE id = '{new_asset}'; "
              f"DELETE FROM fixed_assets WHERE id = '{new_asset}';")
    assert r.returncode == 0, r.stderr
