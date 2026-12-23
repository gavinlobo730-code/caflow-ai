"""Migration 878 on real PostgreSQL (POST-B-086, POST-B-329, POST-B-313): AI limits for one person or one feature, the notice claimed once a month, the
fingerprint of a stored file, and the ninety-day rule on old client profiles.

WHAT IS PROVEN HERE
    * a limit is on one person or one feature and never both or neither, says a figure, and one stands per person and per feature of a firm; the person
      is a member of that firm;
    * no signed-in session holds a privilege on the limits or runs the totals: the API's own client is the one door;
    * the database's totals per person and feature are the firm's own, of that window, with work nobody asked for on a row of its own;
    * the month a notice is raised for is claimed once, by the statement the gate itself runs, however many servers cross the line;
    * a notice of the new type is taken and an unknown one still is not;
    * a fingerprint is a SHA-256 or nothing, and the store names a live copy of the same client and no other;
    * the nightly step deletes superseded profiles past ninety days with their snapshots, keeps the current one however old, and stays in its firm;
    * the migration runs twice, rolls back twice and applies again.

Runs only when HARNESS_PG is set and psql is on PATH, like every *_pg test.
"""
from __future__ import annotations

import json
import datetime as _dt
import hashlib

import pytest

import domain.ai.budget_gate as gate
from domain.ai import budget
import services.client_document_store as store
import services.client_profile_retention_service as retention
from tests._signed_in_postgrest import SignedInDb
from tests.test_591_an_assets_place_and_keeper_have_a_dated_history_pg import (  # noqa: F401  (dsn is the fixture)
    API_ROOT, CLIENT_A, CLIENT_B, FIRM, _ok, _psql, _run, _val, dsn, pytestmark)

MIGRATION = next(p for p in API_ROOT.glob("migrations/878_*.sql") if "rollback" not in p.name)
ROLLBACK = next(API_ROOT.glob("migrations/878_*_rollback.sql"))
OTHER_FIRM, PERSON, STRANGER, LIMIT, CURRENT, OLD, RECENT, THEIRS = (f"87800000-0000-0000-0000-00000000000{n}" for n in range(1, 9))
DIGEST = hashlib.sha256(b"a file").hexdigest()


@pytest.fixture
def world(dsn):  # noqa: F811
    _ok(dsn, f"""INSERT INTO firms (id, name, email) VALUES ('{OTHER_FIRM}', 'Other 878', 'other878@test.in');
        SET session_replication_role = replica;
        INSERT INTO users (id, firm_id, email, full_name, role, is_active) VALUES
            ('{PERSON}', '{FIRM}', 'p878@test.in', 'P', 'Executive', true), ('{STRANGER}', '{OTHER_FIRM}', 's878@test.in', 'S', 'Executive', true);""")
    return dsn


def _refused(r, words):
    assert r.returncode != 0 and words in r.stderr, r.stderr or "it was accepted"


def _limit(d, user="NULL", feature="NULL", tokens="1000", pages="NULL", firm=FIRM):
    return _psql(d, f"INSERT INTO ai_usage_limits (firm_id, user_id, feature, monthly_token_limit, monthly_page_limit) "
                    f"VALUES ('{firm}', {user}, {feature}, {tokens}, {pages});")


def test_a_limit_is_on_one_member_or_one_feature_and_says_a_figure(world):
    assert _limit(world, user=f"'{PERSON}'").returncode == 0
    assert _limit(world, feature="'chat'", tokens="NULL", pages="40").returncode == 0
    _refused(_limit(world, user=f"'{PERSON}'", tokens="5"), "uq_ai_usage_limits_firm_user")
    _refused(_limit(world, feature="'chat'", tokens="5"), "uq_ai_usage_limits_firm_feature")
    _refused(_limit(world), "is_on_one_person_or_one_feature")
    _refused(_limit(world, user=f"'{PERSON}'", feature="'chat'"), "is_on_one_person_or_one_feature")
    _refused(_limit(world, feature="'  '"), "feature_present")
    _refused(_limit(world, feature="'notes'", tokens="NULL"), "says_a_limit")
    _refused(_limit(world, feature="'notes'", tokens="0"), "token_limit_is_positive")
    assert _limit(world, user=f"'{STRANGER}'").returncode != 0, "a limit names a member of another firm"


def test_no_signed_in_session_reads_a_limit_or_runs_the_totals(world):
    assert _val(world, """SELECT count(*) FROM information_schema.role_table_grants
                           WHERE table_name = 'ai_usage_limits' AND grantee IN ('anon', 'authenticated', 'PUBLIC')""") == "0"
    assert _val(world, "SELECT relrowsecurity FROM pg_class WHERE oid = 'public.ai_usage_limits'::regclass") == "t"
    fn = "public.ai_usage_by_person_and_feature(uuid, timestamptz, timestamptz)"
    assert _val(world, f"SELECT has_function_privilege('authenticated', '{fn}', 'EXECUTE') OR has_function_privilege('anon', '{fn}', 'EXECUTE')") == "f"
    assert _val(world, f"SELECT has_function_privilege('service_role', '{fn}', 'EXECUTE')") == "t"


def test_the_totals_are_the_firms_own_of_that_window_and_work_nobody_asked_for_is_a_row_of_its_own(world):
    row = lambda firm, user, feature, tokens, units, at: (  # noqa: E731
        f"('{firm}', {user}, '{feature}', 'groq', 'm', 'ok', {tokens}, {units}, '{at}', gen_random_uuid(), 1, 5)")
    _ok(world, "SET session_replication_role = replica; INSERT INTO ai_usage_events (firm_id, user_id, feature, provider, model, outcome, total_tokens, input_units, created_at, call_id, attempt, latency_ms) VALUES "
        + ", ".join([row(FIRM, f"'{PERSON}'", "chat", 100, 0, "2026-12-02T00:00:00Z"), row(FIRM, f"'{PERSON}'", "chat", 50, 2, "2026-12-03T00:00:00Z"),
                     row(FIRM, "NULL", "digest", 7, 0, "2026-12-03T00:00:00Z"), row(FIRM, f"'{PERSON}'", "chat", 9, 0, "2026-11-30T00:00:00Z"),
                     row(OTHER_FIRM, f"'{STRANGER}'", "chat", 999, 0, "2026-12-03T00:00:00Z")]) + ";")
    got = json.loads(_val(world, f"""SET ROLE service_role;
        SELECT json_agg(t) FROM public.ai_usage_by_person_and_feature('{FIRM}', '2026-12-01T00:00:00Z', '2027-01-01T00:00:00Z') t;"""))
    assert sorted((r["user_id"], r["feature"], r["tokens"], r["pages"]) for r in got if r["user_id"]) == [(PERSON, "chat", 150, 2)]
    assert [(r["feature"], r["tokens"]) for r in got if not r["user_id"]] == [("digest", 7)]


def test_every_partner_is_told_once_a_month_however_often_the_line_is_crossed(world, monkeypatch):
    """The gate's own function, unchanged, against the database: the second call of a month finds it claimed and writes nothing."""
    import core.supabase_client as sc
    monkeypatch.setattr(sc, "get_service_supabase", lambda: SignedInDb(world, role="service_role"))
    _ok(world, f"""INSERT INTO ai_firm_budgets (firm_id, monthly_token_limit, alert_percent) VALUES ('{FIRM}', 1000, 80);
        SET session_replication_role = replica;
        INSERT INTO users (id, firm_id, email, full_name, role, is_active) VALUES ('{LIMIT}', '{FIRM}', 'partner878@test.in', 'Q', 'Partner', true);""")
    partners = int(_val(world, f"SELECT count(*) FROM users WHERE firm_id = '{FIRM}' AND role = 'Partner' AND is_active AND deleted_at IS NULL"))
    told = lambda: int(_val(world, "SELECT count(*) FROM notifications WHERE type = 'ai_allowance'"))  # noqa: E731
    december, january = (budget.month_of(_dt.date(y, m, 15)) for y, m in ((2026, 12), (2027, 1)))
    gate.default_tell(FIRM, december, "80 per cent of the month's tokens are used.")
    assert told() == partners >= 1
    gate.default_tell(FIRM, december, "again")
    assert told() == partners
    gate.default_tell(FIRM, january, "a new month")
    assert told() == 2 * partners
    _refused(_psql(world, f"UPDATE ai_firm_budgets SET alert_percent = 100 WHERE firm_id = '{FIRM}';"), "alert_percent_is_a_share")
    _refused(_psql(world, f"UPDATE ai_firm_budgets SET alerted_month = '2026-13' WHERE firm_id = '{FIRM}';"), "alerted_month_is_a_month")


def test_the_new_notice_is_taken_and_an_unknown_one_is_not(world):
    put = lambda kind: _psql(world, f"INSERT INTO notifications (firm_id, user_id, type, title, body) VALUES ('{FIRM}', '{PERSON}', '{kind}', 'T', 'B');")  # noqa: E731
    assert put("ai_allowance").returncode == 0 and put("task_mention").returncode == 0
    _refused(put("ai_party"), "notifications_type_check")


def test_an_identical_live_document_of_the_same_client_is_named_and_no_other(world, monkeypatch):
    monkeypatch.setattr(store, "privileged_for", lambda db: db)
    doc = lambda i, client, digest, deleted="NULL": (  # noqa: E731
        f"('8780000{i}-0000-0000-0000-0000000000d0', '{FIRM}', '{client}', 'f{i}.pdf', 'x', {digest}, {deleted}, '2026-12-0{i}T00:00:00Z')")
    _ok(world, "SET session_replication_role = replica; INSERT INTO client_documents (id, firm_id, client_id, file_name, file_path, content_sha256, deleted_at, created_at) VALUES "
        + ", ".join([doc(1, CLIENT_A, f"'{DIGEST}'"), doc(2, CLIENT_A, f"'{DIGEST}'"), doc(3, CLIENT_B, f"'{DIGEST}'"), doc(4, CLIENT_A, f"'{DIGEST}'", "now()"),
                     doc(5, CLIENT_A, "NULL")]) + ";")
    db = SignedInDb(world, role="service_role")
    assert [r["file_name"] for r in store.same_content(db, FIRM, CLIENT_A, DIGEST)] == ["f2.pdf", "f1.pdf"]
    assert store.live_count(db, FIRM, CLIENT_A) >= 1
    assert {r["client_id"] for r in store.for_clients(db, FIRM, None, without=CLIENT_B)} == {CLIENT_A}
    _refused(_psql(world, f"UPDATE client_documents SET content_sha256 = 'ABC' WHERE client_id = '{CLIENT_A}';"), "content_sha256_is_a_digest")


class _Deleting(SignedInDb):
    """The API asks for the count and not the rows; the double returns the rows, so the count is theirs."""

    def table(self, name):
        q = super().table(name)
        plain, run = q.delete, q.execute
        q.delete = lambda **asked: plain() if asked == {"count": "exact", "returning": "minimal"} else pytest.fail(f"asked {asked}")

        def execute():
            r = run()
            r.count = len(r.data)
            return r
        q.execute = execute
        return q


def test_superseded_profiles_past_ninety_days_go_with_their_snapshots_and_a_current_one_stays(world, monkeypatch):
    now = _dt.datetime.now(_dt.timezone.utc)
    day = lambda n: (now - _dt.timedelta(days=n)).isoformat()  # noqa: E731
    prof = lambda i, firm, client, version, current, age: f"('{i}', '{firm}', '{client}', {version}, {current}, '{day(age)}')"  # noqa: E731
    _ok(world, "SET session_replication_role = replica; INSERT INTO client_profiles (id, firm_id, client_id, profile_version, is_current, created_at) VALUES "
        + ", ".join([prof(CURRENT, FIRM, CLIENT_A, 3, "true", 400), prof(OLD, FIRM, CLIENT_A, 1, "false", 91), prof(RECENT, FIRM, CLIENT_A, 2, "false", 89),
                     prof(THEIRS, OTHER_FIRM, CLIENT_B, 1, "false", 400)]) + ";"
        + "INSERT INTO client_profile_history (firm_id, client_id, profile_id, profile_version, snapshot) VALUES "
        + f"('{FIRM}', '{CLIENT_A}', '{OLD}', 1, '{{}}'), ('{FIRM}', '{CLIENT_A}', '{RECENT}', 2, '{{}}');")
    monkeypatch.setattr(retention, "_USE_MOCK", False)
    monkeypatch.setattr(retention, "_get_db", lambda: _Deleting(world, role="service_role"))
    assert retention.forget_old_versions(FIRM)["deleted"] == 1
    assert set(_val(world, "SELECT string_agg(id::text, ',') FROM client_profiles").split(",")) == {CURRENT, RECENT, THEIRS}
    assert _val(world, "SELECT string_agg(profile_id::text, ',') FROM client_profile_history") == RECENT
    assert retention.forget_old_versions(FIRM)["deleted"] == 0


def test_the_migration_runs_twice_and_the_rollback_leaves_nothing_of_it(world):
    _run(world, MIGRATION)
    _run(world, ROLLBACK)
    _run(world, ROLLBACK)
    assert _val(world, """SELECT count(*) FROM information_schema.columns WHERE table_schema = 'public'
        AND column_name IN ('alert_percent', 'alerted_month', 'content_sha256')""") == "0"
    assert _val(world, "SELECT to_regclass('public.ai_usage_limits') IS NULL AND to_regprocedure('public.ai_usage_by_person_and_feature(uuid, timestamptz, timestamptz)') IS NULL") == "t"
    _run(world, MIGRATION)
    assert _limit(world, feature="'chat'").returncode == 0
