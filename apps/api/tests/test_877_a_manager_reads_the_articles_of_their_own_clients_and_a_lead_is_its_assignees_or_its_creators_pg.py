"""Migration 877 against a real database, with the routes themselves run under row security (POST-B-029, POST-B-035).

Two halves, and each is asked of the DATABASE (a signed-in read that filters nothing) and of the ROUTE (the handler, unchanged, over a client that
runs as `authenticated` with the member's own token): a Manager reads the knowledge-base articles and the standing instructions of the clients
assigned to them, and a member who is not a Partner reads the leads assigned to them or added by them, with the letters and proposals made to them.
"""
import json
import os
import subprocess
import uuid
from pathlib import Path

import pytest
from fastapi import HTTPException

from tests._signed_in_postgrest import SignedInDb

_ADMIN = os.environ.get("HARNESS_PG", "")
pytestmark = pytest.mark.skipif(not _ADMIN, reason="needs HARNESS_PG (a real Postgres)")

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
FIRM = "87700000-0000-0000-0000-000000000001"
CLIENT_A, CLIENT_B = (f"8770000{i}-0000-0000-0000-0000000000c1" for i in (1, 2))
WHO = ("partner", "manager", "executive")
AUTH = {n: f"8771000{i}-0000-0000-0000-000000000001" for i, n in enumerate(WHO, 1)}
USER = {n: f"8772000{i}-0000-0000-0000-000000000001" for i, n in enumerate(WHO, 1)}
ROLE = {"partner": "Partner", "manager": "Manager", "executive": "Executive"}
LEAD = {n: f"8773000{i}-0000-0000-0000-000000000001" for i, n in enumerate(("assigned", "created", "audited", "nobody", "partners"), 1)}
LETTER = {n: f"8774000{i}-0000-0000-0000-000000000001" for i, n in enumerate(("mine", "theirs", "client_b"), 1)}
PROPOSAL = {n: f"8775000{i}-0000-0000-0000-000000000001" for i, n in enumerate(("mine", "theirs"), 1)}


def _psql(dsn: str, sql: str) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-tA", "-f", "-"], input=sql, capture_output=True, text=True)


def _ok(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _as(who: str, dsn: str, sql: str) -> subprocess.CompletedProcess:
    claims = json.dumps({"sub": AUTH[who], "role": "authenticated"})
    return _psql(dsn, f"SET request.jwt.claims = '{claims}'; SET ROLE authenticated; {sql}")


def _reads(who: str, dsn: str, table: str, column: str = "id") -> set[str]:
    r = _as(who, dsn, f"SELECT {column} FROM public.{table};")
    assert r.returncode == 0, r.stderr
    return set(r.stdout.split())


def _leads_seen(who: str, dsn: str) -> set[str]:
    seen = _reads(who, dsn, "leads")
    return {n for n, i in LEAD.items() if i in seen}


@pytest.fixture(scope="module")
def db(pg_template):
    name = f"m877_{uuid.uuid4().hex[:8]}"
    admin = f"{_ADMIN.strip()} dbname=postgres"
    if _psql(admin, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create a throwaway database")
    dsn = f"{_ADMIN.strip()} dbname={name}"
    try:
        people = ",".join(f"('{AUTH[n]}','{n}@m877.test')" for n in WHO)
        users = ",".join(f"('{USER[n]}','{FIRM}','{AUTH[n]}','{n}@m877.test','{n}','{ROLE[n]}',true)" for n in WHO)
        _ok(dsn, f"""
          INSERT INTO auth.users (id, email) VALUES {people};
          INSERT INTO firms (id, name, email) VALUES ('{FIRM}','M877','m877@test.in');
          INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{CLIENT_A}','{FIRM}','A','Private Limited'),
            ('{CLIENT_B}','{FIRM}','B','Private Limited');
          INSERT INTO users (id, firm_id, auth_user_id, email, full_name, role, is_active) VALUES {users};
          INSERT INTO user_client_assignments (firm_id, user_id, client_id) VALUES ('{FIRM}','{USER['manager']}','{CLIENT_A}'),
            ('{FIRM}','{USER['executive']}','{CLIENT_A}');
          INSERT INTO knowledge_articles (firm_id, scope, client_id, title) VALUES ('{FIRM}','firm',NULL,'firm'),
            ('{FIRM}','client','{CLIENT_A}','a'), ('{FIRM}','client','{CLIENT_B}','b');
          INSERT INTO client_instructions (firm_id, client_id, title, body) VALUES ('{FIRM}','{CLIENT_A}','a','x'), ('{FIRM}','{CLIENT_B}','b','x');
          INSERT INTO leads (id, firm_id, company_name, assigned_to, created_by) VALUES
            ('{LEAD['assigned']}','{FIRM}','Assigned Co','{AUTH['manager']}','{USER['partner']}'),
            ('{LEAD['created']}','{FIRM}','Created Co',NULL,'{USER['manager']}'),
            ('{LEAD['audited']}','{FIRM}','Audited Co',NULL,NULL),
            ('{LEAD['nobody']}','{FIRM}','Nobody Co',NULL,NULL),
            ('{LEAD['partners']}','{FIRM}','Partner Co','{AUTH['partner']}','{USER['partner']}');
          INSERT INTO audit_log (firm_id, actor_id, entity_type, entity_id, action) VALUES
            ('{FIRM}','{AUTH['manager']}','lead','{LEAD['audited']}','create'), ('{FIRM}','{AUTH['executive']}','lead','{LEAD['audited']}','update');
          INSERT INTO engagements (id, firm_id, lead_id, client_id, engagement_number, title, status) VALUES
            ('{LETTER['mine']}','{FIRM}','{LEAD['created']}',NULL,'EL-1','To mine','Draft'),
            ('{LETTER['theirs']}','{FIRM}','{LEAD['partners']}',NULL,'EL-2','To theirs','Draft'),
            ('{LETTER['client_b']}','{FIRM}',NULL,'{CLIENT_B}','EL-3','To B','Draft');
          INSERT INTO proposals (id, firm_id, lead_id, client_id, proposal_no, title) VALUES
            ('{PROPOSAL['mine']}','{FIRM}','{LEAD['assigned']}',NULL,'PROP-1','To mine'),
            ('{PROPOSAL['theirs']}','{FIRM}','{LEAD['partners']}',NULL,'PROP-2','To theirs');
        """)
        # The template holds 877 already, applied to an empty table: run it again over the rows, which is also its own claim to be re-runnable.
        path = next(MIGRATIONS.glob("877_*creators.sql"))
        _ok(dsn, path.read_text())
        yield dsn
    finally:
        _psql(admin, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


@pytest.fixture()
def signed_in(db, monkeypatch):
    """The routes over the member's own sign-in, with a server client beside it, as in production."""
    from core import authz, db_provider
    import routers.engagement_letters as letters
    import routers.lifecycle as pipeline
    server = SignedInDb(db, role="service_role")
    monkeypatch.setattr(authz, "_USE_MOCK", False)
    monkeypatch.setattr(authz, "_db", lambda: server)
    monkeypatch.setattr(db_provider, "service_db_or_none", lambda: server)
    monkeypatch.setattr(authz, "assigned_client_ids", lambda _u: {CLIENT_A})
    for module in (pipeline, letters):
        monkeypatch.setattr(module, "privileged_for", lambda _db: server)

    def be(who):
        mine = SignedInDb(db, auth_user_id=AUTH[who])
        monkeypatch.setattr(pipeline, "_db", lambda: mine)
        monkeypatch.setattr(letters, "_db", lambda: mine)
        return {"id": USER[who], "auth_user_id": AUTH[who], "firm_id": FIRM, "role": ROLE[who], "email": f"{who}@m877.test"}
    return be


# ── the knowledge base ────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("who, articles, instructions", [
    ("partner", {"firm", "a", "b"}, {"a", "b"}), ("manager", {"firm", "a"}, {"a"}), ("executive", {"firm", "a"}, {"a"})])
def test_an_article_and_an_instruction_are_read_by_the_people_on_the_client(db, who, articles, instructions):
    assert _reads(who, db, "knowledge_articles", "title") == articles
    assert _reads(who, db, "client_instructions", "title") == instructions


def test_a_manager_cannot_write_an_article_for_a_client_they_are_not_on(db):
    ok = _as("manager", db, f"INSERT INTO knowledge_articles (firm_id, scope, client_id, title) VALUES ('{FIRM}','client','{CLIENT_A}','new'); "
                            "DELETE FROM knowledge_articles WHERE title = 'new';")
    assert ok.returncode == 0, ok.stderr
    no = _as("manager", db, f"INSERT INTO knowledge_articles (firm_id, scope, client_id, title) VALUES ('{FIRM}','client','{CLIENT_B}','new');")
    assert no.returncode != 0 and "row-level security" in no.stderr


# ── leads, in the database ────────────────────────────────────────────────────────────────────────────────────────────

def test_who_added_a_lead_is_filled_from_the_audit_log_and_left_unknown_where_it_does_not_say(db):
    assert _ok(db, f"SELECT created_by FROM leads WHERE id = '{LEAD['audited']}'") == USER["manager"], "the CREATE decides, not a later edit"
    assert _ok(db, f"SELECT created_by IS NULL FROM leads WHERE id = '{LEAD['nobody']}'") == "t"


def test_a_lead_is_read_by_its_assignee_its_creator_and_a_partner(db):
    assert _leads_seen("partner", db) == set(LEAD)
    assert _leads_seen("manager", db) == {"assigned", "created", "audited"}
    assert _leads_seen("executive", db) == set()


def test_a_letter_and_a_proposal_to_a_lead_follow_the_lead(db):
    assert _reads("manager", db, "engagements") == {LETTER["mine"]}
    assert _reads("manager", db, "proposals") == {PROPOSAL["mine"]}
    assert _reads("executive", db, "engagements") == set() == _reads("executive", db, "proposals")
    assert _reads("partner", db, "engagements") == set(LETTER.values())


# ── leads, through the routes ─────────────────────────────────────────────────────────────────────────────────────────

def _listed(route, user):
    return {r["id"] for r in route(stage=None, assigned_to=None, limit=50, offset=0, current_user=user)["data"]["leads"]}


def test_the_pipeline_lists_the_callers_leads(signed_in):
    import routers.lifecycle as pipeline
    assert _listed(pipeline.list_leads, signed_in("partner")) == set(LEAD.values())
    assert _listed(pipeline.list_leads, signed_in("manager")) == {LEAD[n] for n in ("assigned", "created", "audited")}
    assert _listed(pipeline.list_leads, signed_in("executive")) == set()


def test_a_lead_is_edited_only_by_somebody_who_sees_it_and_a_hidden_one_reads_as_missing(db, signed_in):
    import routers.lifecycle as pipeline
    manager = signed_in("manager")
    pipeline.update_lead(LEAD["created"], pipeline.LeadUpdateIn(notes="rang them"), manager)
    assert _ok(db, f"SELECT notes FROM leads WHERE id = '{LEAD['created']}'") == "rang them"
    said = set()
    for lead in (LEAD["partners"], str(uuid.uuid4())):
        with pytest.raises(HTTPException) as e:
            pipeline.update_lead(lead, pipeline.LeadUpdateIn(notes="mine now"), manager)
        said.add((e.value.status_code, e.value.detail))
        with pytest.raises(HTTPException) as e:
            pipeline.convert_lead(lead, pipeline.LeadConvertIn(name="X"), manager, manager)
        said.add((e.value.status_code, e.value.detail))
    assert said == {(404, "Lead not found")}
    assert _ok(db, f"SELECT notes IS NULL FROM leads WHERE id = '{LEAD['partners']}'") == "t"


def test_a_lead_a_member_adds_is_theirs_to_see(signed_in):
    import routers.lifecycle as pipeline
    executive = signed_in("executive")
    made = pipeline.create_lead(pipeline.LeadIn(company_name="New Co"), executive)["data"]
    assert made["created_by"] == USER["executive"]
    assert _listed(pipeline.list_leads, executive) == {made["id"]}
    assert made["id"] not in _listed(pipeline.list_leads, signed_in("manager"))


def test_the_letters_and_proposals_listed_are_the_ones_whose_lead_the_caller_sees(signed_in):
    import routers.engagement_letters as letters
    import routers.lifecycle as pipeline
    manager = signed_in("manager")
    got = letters.list_engagements(status=None, lead_id=None, client_id=None, current_user=manager)["data"]["engagements"]
    assert {e["id"] for e in got} == {LETTER["mine"]}
    got = pipeline.list_proposals(lead_id=None, client_id=None, status=None, limit=50, offset=0, current_user=manager)["data"]
    assert {p["id"] for p in got} == {PROPOSAL["mine"]}
    for refused in (lambda: letters._assert_engagement_scope(letters._db(), manager, LETTER["theirs"]),
                    lambda: pipeline.update_proposal_status(PROPOSAL["theirs"], pipeline.ProposalStatusIn(status="Sent"), manager),
                    lambda: pipeline.create_proposal(pipeline.ProposalIn(lead_id=LEAD["partners"], title="T"), manager)):
        with pytest.raises(HTTPException) as e:
            refused()
        assert e.value.status_code == 404


# ── the application layer alone, for a caller whose client bypasses row security ─────────────────────────────────────────

def test_the_routes_narrow_by_themselves_when_the_database_would_not(db, signed_in, monkeypatch):
    import routers.engagement_letters as letters
    import routers.lifecycle as pipeline
    manager = signed_in("manager")
    server = SignedInDb(db, role="service_role")
    monkeypatch.setattr(pipeline, "_db", lambda: server)
    monkeypatch.setattr(letters, "_db", lambda: server)
    assert LEAD["partners"] not in _listed(pipeline.list_leads, manager) and LEAD["nobody"] not in _listed(pipeline.list_leads, manager)
    got = letters.list_engagements(status=None, lead_id=None, client_id=None, current_user=manager)["data"]["engagements"]
    assert {e["id"] for e in got} == {LETTER["mine"]}
    with pytest.raises(HTTPException) as e:
        pipeline.update_lead(LEAD["partners"], pipeline.LeadUpdateIn(notes="x"), manager)
    assert e.value.status_code == 404


def test_the_rollback_puts_back_what_was_there_and_the_migration_runs_again(db):
    up, down = (next(MIGRATIONS.glob(f"877_*creators{x}.sql")).read_text() for x in ("", "_rollback"))
    _ok(db, down)
    try:
        assert _reads("manager", db, "knowledge_articles", "title") == {"firm", "a", "b"}
        assert set(LEAD) <= _leads_seen("executive", db)
    finally:
        _ok(db, up)
    assert _leads_seen("manager", db) == {"assigned", "created", "audited"}
