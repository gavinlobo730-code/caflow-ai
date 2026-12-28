"""Migration 951 on a real database: an accepted proposal leads to one letter, and its billing terms are the server's alone (POST-A-201).

WHAT ONLY POSTGRES CAN PROVE: one live letter for a proposal (a second is refused, one after a deleted draft is not), an offer has its shape, a signed-in session neither
reads nor writes how a proposal is billed whoever it is, the terms' rate and code are bounded, and the migration runs twice and its rollback takes everything away.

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
MIGRATION = next(p for p in API_ROOT.glob("migrations/951_*.sql") if not p.name.endswith("_rollback.sql"))
ROLLBACK = next(API_ROOT.glob("migrations/951_*_rollback.sql"))
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

FIRM = "95100000-0000-0000-0000-000000000001"
CLIENT = "95100000-0000-0000-0000-0000000000c1"
SERVICE = "95100000-0000-0000-0000-0000000000e1"
PROPOSAL = "95100000-0000-0000-0000-0000000000d1"
PARTNER, PARTNER_AUTH = "95100000-0000-0000-0000-00000000000a", "95100000-1111-0000-0000-000000000001"
ASHA, ASHA_AUTH = "95100000-0000-0000-0000-00000000000b", "95100000-1111-0000-0000-000000000002"


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    args = ["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q"] + (["-tA"] if tuples else [])
    return subprocess.run(args + ["-c", sql], capture_output=True, text=True)


def _run(dsn: str, path: Path) -> None:
    r = subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-f", str(path)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


@pytest.fixture()
def dsn(pg_template):
    admin = _ADMIN.strip()
    name = f"e951_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    d = f"{admin} dbname={name}"
    try:
        r = _psql(d, f"""
            INSERT INTO auth.users (id, email) VALUES ('{PARTNER_AUTH}', 'p@t.in'), ('{ASHA_AUTH}', 'a@t.in');
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@t.in');
            INSERT INTO users (id, firm_id, auth_user_id, email, full_name, role, is_active)
                 VALUES ('{PARTNER}', '{FIRM}', '{PARTNER_AUTH}', 'p@t.in', 'P', 'Partner', true),
                        ('{ASHA}', '{FIRM}', '{ASHA_AUTH}', 'a@t.in', 'Asha', 'Executive', true);
            INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{CLIENT}', '{FIRM}', 'Client', 'Private Limited');
            INSERT INTO service_catalogue (id, firm_id, client_id, name) VALUES ('{SERVICE}', '{FIRM}', '{CLIENT}', 'Returns');
        """)
        assert r.returncode == 0, r.stderr
        yield d
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _refused(dsn: str, sql: str, why: str) -> None:
    r = _psql(dsn, sql)
    assert r.returncode != 0 and why in r.stderr, r.stderr or "it was accepted"


def _done(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql, tuples=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _a_proposal(columns: str = "", values: str = "") -> str:
    return (f"INSERT INTO proposals (id, firm_id, client_id, proposal_no, title{columns}) VALUES ('{PROPOSAL}', '{FIRM}', '{CLIENT}', 'PROP-1', 'GST'{values});")


def _a_letter(number: str) -> str:
    return (f"INSERT INTO engagements (firm_id, client_id, engagement_number, title, content, status, proposal_id) "
            f"VALUES ('{FIRM}', '{CLIENT}', '{number}', 'GST', 'x', 'Draft', '{PROPOSAL}');")


def test_a_proposal_has_one_live_letter(dsn):
    _done(dsn, _a_proposal() + _a_letter("EL-1"))
    _refused(dsn, _a_letter("EL-2"), "uq_engagements_one_letter_for_a_proposal")
    _done(dsn, "UPDATE engagements SET is_deleted = true;")
    _done(dsn, _a_letter("EL-2"))


@pytest.mark.parametrize("columns, values", [
    (", options", ", '{}'::jsonb"), (", how_often", ", 'weekly'"), (", accepted_option", ", '[]'::jsonb"),
    (", options", ", (SELECT jsonb_agg(n) FROM generate_series(1, 7) n)")])
def test_an_offer_has_its_shape(dsn, columns, values):
    _refused(dsn, _a_proposal(columns, values), "proposals_offer_is_well_formed")


TERMS = f"INSERT INTO proposal_billing_terms (proposal_id, firm_id, service_id, sac_code, gst_rate, set_by) VALUES ('{PROPOSAL}', '{FIRM}', '{SERVICE}', "


@pytest.mark.parametrize("auth", [PARTNER_AUTH, ASHA_AUTH])
def test_nobody_signed_in_reads_or_writes_how_a_proposal_is_billed(dsn, auth):
    _done(dsn, _a_proposal() + f"{TERMS} '998221', 18, '{PARTNER_AUTH}');")
    signed_in = f"SET ROLE authenticated; SELECT set_config('request.jwt.claims', '{{\"sub\": \"{auth}\", \"role\": \"authenticated\"}}', false);"
    for sql in ("SELECT * FROM proposal_billing_terms;", "UPDATE proposal_billing_terms SET gst_rate = 0;", "DELETE FROM proposal_billing_terms;",
                f"{TERMS} '998221', 18, '{PARTNER_AUTH}');"):
        _refused(dsn, signed_in + sql, "permission denied")


def test_the_terms_have_a_code_and_a_rate_that_can_be_one_and_go_with_the_proposal(dsn):
    _done(dsn, _a_proposal())
    _refused(dsn, f"{TERMS} '4901', 18, NULL);", "sac_code")
    _refused(dsn, f"{TERMS} '998221', 101, NULL);", "gst_rate")
    _done(dsn, f"{TERMS} '998221', 18, NULL); DELETE FROM proposals;")
    assert _done(dsn, "SELECT count(*) FROM proposal_billing_terms;") == "0"


def test_it_runs_twice_and_its_rollback_takes_everything_away(dsn):
    _run(dsn, MIGRATION)
    _run(dsn, ROLLBACK)
    left = _done(dsn, "SELECT count(*) FROM information_schema.columns WHERE (table_name = 'proposals' AND column_name IN ('options','how_often','accepted_option',"
                      "'letter_template_id','link_emailed_to','link_emailed_at')) OR (table_name = 'engagements' AND column_name = 'proposal_id') OR table_name = 'proposal_billing_terms';")
    assert left == "0"
    _run(dsn, MIGRATION)
