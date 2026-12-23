"""A limit on one person or one feature, and a notice before the firm's own is spent (POST-B-086, migration 878).

WHAT WAS WRONG. A firm could cap its month as a whole (migration 476). One person or one feature could spend all of it, and the first anybody heard was a
refused call.

THE RULES. The firm's limit is asked first, then the person's, then the feature's; whichever is spent refuses, so a finer limit can only be the tighter one.
A nightly job is nobody's, so no person's limit stops it. The Partners are told once in a month, from the call that crosses the level the firm set, off the
thread that is answering. No figure and no level is a default. No database needed."""
from __future__ import annotations

import datetime as dt

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core.auth import get_current_user
from domain.ai import budget, budget_gate, gateway
from services import ai_usage_service

FIRM = "firm-finer"
OCT = budget.month_of(dt.date(2026, 10, 15))


@pytest.fixture(autouse=True)
def _october(monkeypatch):
    for where in ("domain.ai.budget_gate.ist_today", "services.ai_usage_service.ist_today", "routers.ai_status.ist_today"):
        monkeypatch.setattr(where, lambda: dt.date(2026, 10, 15))
    yield
    budget_gate.set_finer_fetcher(None)
    budget_gate.set_teller(None)
    budget_gate.reset()


def _held(finer: budget.Finer, limits=None, used=None):
    told: list = []
    budget_gate.set_fetcher(lambda firm, month: (limits or budget.Limits(), used or budget.Used()))
    budget_gate.set_finer_fetcher(lambda firm, month, own: finer)
    budget_gate.set_teller(lambda firm, month, sentence: told.append((firm, month.key, sentence)))
    budget_gate.reset()
    return told


def _call(tokens=0, pages=0, *, user="u1", feature="assistant"):
    budget_gate.note(gateway.UsageEvent(provider="groq", model="m", feature=feature, outcome="ok", firm_id=FIRM, user_id=user,
                                        call_id="c", attempt=1, latency_ms=1, total_tokens=tokens, input_units=pages))


def _refused(feature="assistant", pages=0, user="u1") -> str:
    with pytest.raises(gateway.ProviderFailed) as e:
        budget_gate.enforce(FIRM, feature, pages, user_id=user)
    assert e.value.kind == gateway.BUDGET
    return e.value.sentence


# ── one person, one feature ──────────────────────────────────────────────────

def test_a_person_who_has_spent_their_limit_is_refused_and_nobody_else_is():
    _held(budget.Finer(people={"u1": budget.Limits(1000, None)}, people_used={"u1": budget.Used(1000, 0)}))
    said = _refused()
    assert said.startswith("You have reached the AI allowance a Partner set for you for October 2026 (1,000 of 1,000 tokens")
    budget_gate.enforce(FIRM, "assistant", user_id="u2")
    budget_gate.enforce(FIRM, "assistant", user_id=None)


def test_a_feature_that_has_spent_its_limit_is_refused_for_everybody_by_its_name_on_the_screen():
    feature = sorted(budget.FEATURE_LABELS)[0]
    _held(budget.Finer(features={feature: budget.Limits(500, None)}, features_used={feature: budget.Used(501, 0)}))
    assert budget.FEATURE_LABELS[feature] in _refused(feature)
    assert budget.FEATURE_LABELS[feature] in _refused(feature, user=None)
    budget_gate.enforce(FIRM, "some_other_feature", user_id="u1")


def test_a_document_that_would_pass_a_persons_page_limit_is_refused_whole():
    _held(budget.Finer(people={"u1": budget.Limits(None, 10)}, people_used={"u1": budget.Used(0, 8)}))
    assert "3-page document" in _refused(pages=3)
    budget_gate.enforce(FIRM, "assistant", 2, user_id="u1")


def test_the_firms_own_limit_is_asked_first_and_a_finer_one_never_raises_it():
    _held(budget.Finer(people={"u1": budget.Limits(10**9, None)}), limits=budget.Limits(100, None), used=budget.Used(100, 0))
    assert "Your firm" in _refused()


def test_the_firms_own_limit_holds_when_only_the_finer_ones_cannot_be_read(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(budget_gate, "_clock", lambda: now[0])
    _held(budget.Finer(), limits=budget.Limits(100, None), used=budget.Used(100, 0))
    asked: list = []

    def broken(firm, month, own):
        asked.append(firm)
        raise RuntimeError("the table is not there yet")
    budget_gate.set_finer_fetcher(broken)
    assert "Your firm has used its AI allowance" in _refused()
    _refused()
    assert len(asked) == 1, "a failed read is not repeated on every call"
    now[0] += budget_gate.UNREADABLE_TTL_S + 1
    _refused()
    assert len(asked) == 2, "and it is asked for again soon"


def test_a_call_is_counted_against_its_person_and_its_feature_at_once():
    _held(budget.Finer(people={"u1": budget.Limits(100, None)}))
    budget_gate.enforce(FIRM, "assistant", user_id="u1")
    _call(60)
    budget_gate.enforce(FIRM, "assistant", user_id="u1")
    _call(60, user="u2")
    budget_gate.enforce(FIRM, "assistant", user_id="u1")
    _call(40)
    assert "You have reached" in _refused()


def test_the_gateway_says_who_is_asking(monkeypatch):
    seen: list = []
    monkeypatch.setattr(budget_gate, "enforce", lambda *a, **k: seen.append((a, k)))
    gateway.enforce_budget(provider="groq", model="m", firm_id=FIRM, user_id="u9", feature="assistant")
    assert seen == [((FIRM, "assistant", 0), {"user_id": "u9"})]


# ── being told ───────────────────────────────────────────────────────────────

def test_the_partners_are_told_once_by_the_call_that_crosses_the_level():
    told = _held(budget.Finer(alert_percent=80), limits=budget.Limits(1000, None), used=budget.Used(700, 0))
    budget_gate.enforce(FIRM, "assistant", user_id="u1")
    _call(99)
    assert told == []
    _call(1)
    _call(50)
    assert [(f, m) for f, m, _ in told] == [(FIRM, "2026-10")]
    assert "80%" in told[0][2] and "(800 of 1,000)" in told[0][2] and "the AI stops for the firm" in told[0][2]


def test_a_month_already_told_is_not_told_again_and_no_level_is_no_notice():
    for finer in (budget.Finer(alert_percent=80, told=True), budget.Finer()):
        told = _held(finer, limits=budget.Limits(1000, None), used=budget.Used(900, 0))
        budget_gate.enforce(FIRM, "assistant")
        _call(50)
        assert told == []


def test_one_call_from_below_the_level_past_the_whole_limit_is_told_as_that():
    told = _held(budget.Finer(alert_percent=80), limits=budget.Limits(None, 10), used=budget.Used(0, 2))
    budget_gate.enforce(FIRM, "assistant")
    _call(pages=8)
    (_, _, said), = told
    assert "used all of its AI page allowance" in said and "No more pictures or scans" in said and "The AI has stopped" not in said


@pytest.mark.parametrize("value", [0, 100, -1, 1.5, True, "80"])
def test_a_level_is_a_whole_number_from_1_to_99(value):
    with pytest.raises(budget.BudgetError):
        budget.validate_percent(value)
    assert budget.validate_percent(None) is None and budget.validate_percent(80) == 80


class _Notices:
    """The three statements the notice makes; `claims` is what the claim on the month answers."""
    def __init__(self, claims):
        self.claims, self.written, self.filters = claims, [], []

    def table(self, name):
        db = self

        class Q:
            op = None
            def update(self, row): self.op = ("update", row); return self
            def insert(self, row): db.written.append((name, row)); return self
            def select(self, *_a): return self
            def eq(self, k, v): db.filters.append((name, k, v)); return self
            def is_(self, *_a): return self
            def or_(self, text): db.filters.append((name, "or", text)); return self
            def execute(self):
                data = db.claims if self.op else ([{"id": "p1"}, {"id": "p2"}] if name == "users" else [])
                return type("R", (), {"data": data})()
        return Q()


def test_the_month_is_claimed_before_anything_is_written_and_a_lost_claim_says_nothing(monkeypatch):
    for claims, expected in (([{"firm_id": FIRM}], ["p1", "p2"]), ([], [])):
        db = _Notices(claims)
        monkeypatch.setattr("core.supabase_client.get_service_supabase", lambda db=db: db)
        budget_gate.default_tell(FIRM, OCT, "the sentence")
        assert [row["user_id"] for _, row in db.written] == expected
        assert ("ai_firm_budgets", "firm_id", FIRM) in db.filters
        assert all(row["firm_id"] == FIRM and row["type"] == "ai_allowance" and row["body"] == "the sentence" for _, row in db.written)


def test_a_notice_that_fails_is_reported_and_never_raised(monkeypatch):
    reported: list = []
    monkeypatch.setattr(budget_gate, "capture_soft_failure", lambda exc, **k: reported.append(k["operation"]))

    def down():
        raise RuntimeError("down")
    monkeypatch.setattr("core.supabase_client.get_service_supabase", down)
    budget_gate.default_tell(FIRM, OCT, "x")
    assert reported == ["ai_allowance.notice"]


# ── the reads, the writes and the routes ─────────────────────────────────────

class _Store:
    """A small in-memory client: the tables the limits are read from and written to."""
    def __init__(self, **tables):
        self.t = {"ai_usage_limits": [], "ai_firm_budgets": [], "users": [], "ai_usage_events": [], **tables}
        self.rpcs, self.spent = [], []

    def rpc(self, fn, params):
        self.rpcs.append((fn, params))
        rows = self.spent if fn == "ai_usage_by_person_and_feature" else []
        return type("X", (), {"execute": lambda s: type("R", (), {"data": rows})()})()

    def table(self, name):
        rows = self.t[name]

        class Q:
            def __init__(q): q.where, q.op = [], ("select", None)
            def select(q, *_a): return q
            def order(q, *_a, **_k): return q
            def limit(q, *_a): return q
            def is_(q, *_a): return q
            def eq(q, k, v): q.where.append((k, v)); return q
            def insert(q, row): q.op = ("insert", row); return q
            def update(q, row): q.op = ("update", row); return q
            def delete(q): q.op = ("delete", None); return q
            def upsert(q, row, **_k): q.op = ("upsert", row); return q
            def execute(q):
                hit = [r for r in rows if all(r.get(k) == v for k, v in q.where)]
                kind, row = q.op
                if kind == "insert":
                    rows.append({"id": f"l{len(rows)}", **row})
                elif kind == "update":
                    for r in hit:
                        r.update(row)
                elif kind == "delete":
                    for r in hit:
                        rows.remove(r)
                elif kind == "upsert":
                    rows[:] = [r for r in rows if r.get("firm_id") != row["firm_id"]] + [dict(row)]
                return type("R", (), {"data": [dict(r) for r in hit]})()
        return Q()


def _store():
    return _Store(users=[{"id": "u1", "firm_id": FIRM, "full_name": "Asha", "email": "a@x.test", "is_active": True},
                         {"id": "u2", "firm_id": FIRM, "full_name": None, "email": "b@x.test", "is_active": True},
                         {"id": "u3", "firm_id": FIRM, "full_name": "Gone quiet", "email": "c@x.test", "is_active": False},
                         {"id": "s1", "firm_id": "another-firm", "full_name": "Stranger", "email": "s@x.test", "is_active": True}])


@pytest.fixture
def screen(monkeypatch):
    import routers.ai_status as mod
    db, audit = _store(), []
    monkeypatch.setattr(mod, "_db", lambda: db)
    monkeypatch.setattr(mod, "log_event", lambda *a, **k: audit.append((a, k)))
    monkeypatch.setattr("services.named_row_ownership.privileged_for", lambda d: d)
    app = FastAPI()
    app.include_router(mod.router)
    who = {"role": "Partner"}
    app.dependency_overrides[get_current_user] = lambda: {"id": "u1", "firm_id": FIRM, "role": who["role"], "email": "a@x.test", "auth_user_id": "auth-u1"}
    return type("S", (), {"db": db, "audit": audit, "who": who, "http": TestClient(app, raise_server_exceptions=False)})


def _put(screen, **body):
    return screen.http.put("/api/ai-status/limits", json={"monthly_token_limit": None, "monthly_page_limit": None, **body})


def test_a_partner_sets_changes_and_removes_one_persons_limit(screen):
    out = _put(screen, member_id="u2", monthly_token_limit=5000).json()["data"]["allowance"]["people"]
    assert [(p["label"], p["limits"]["monthly_tokens"]) for p in out] == [("Asha", None), ("b@x.test", 5000)], "a suspended member with nothing to show is left out"
    _put(screen, member_id="u2", monthly_page_limit=7)
    row, = screen.db.t["ai_usage_limits"]
    assert (row["firm_id"], row["user_id"], row["feature"], row["monthly_token_limit"], row["monthly_page_limit"], row["set_by"]) == (
        FIRM, "u2", None, None, 7, "u1")
    assert _put(screen, member_id="u2").status_code == 200 and screen.db.t["ai_usage_limits"] == []
    assert [k["new_data"] for _, k in screen.audit] == [{"monthly_tokens": 5000, "monthly_pages": None}, {"monthly_tokens": None, "monthly_pages": 7},
                                                        {"monthly_tokens": None, "monthly_pages": None}]
    assert all(k["actor_id"] == "auth-u1" for _, k in screen.audit)


def test_a_feature_is_limited_by_a_name_the_screen_offers_and_no_other(screen):
    feature = sorted(set(budget.FEATURE_LABELS) - budget.EXEMPT_FEATURES)[0]
    out = _put(screen, feature=feature, monthly_token_limit=10).json()["data"]["allowance"]["features"]
    assert next(f for f in out if f["key"] == feature)["limits"]["monthly_tokens"] == 10
    assert _put(screen, feature="anything", monthly_token_limit=10).status_code == 422
    screen.db.spent = [{"user_id": None, "feature": "anything", "tokens": 3, "pages": 0}]
    assert _put(screen, feature="anything", monthly_token_limit=10).status_code == 200, "a feature this firm has used is offered, so it can be limited"


@pytest.mark.parametrize("body,status", [({"member_id": "s1", "monthly_token_limit": 5}, 404), ({"monthly_token_limit": 5}, 422),
                                         ({"member_id": "u1", "feature": "assistant", "monthly_token_limit": 5}, 422),
                                         ({"member_id": "u1", "monthly_token_limit": 0}, 422), ({"member_id": "u1", "monthly_token_limit": "5"}, 422)])
def test_a_limit_on_a_stranger_on_nobody_or_of_nothing_is_refused_and_nothing_is_written(body, status, screen):
    assert _put(screen, **body).status_code == status
    assert screen.db.t["ai_usage_limits"] == [] and screen.audit == []


@pytest.mark.parametrize("role", ["Manager", "Executive", "Reviewer"])
def test_only_a_partner_sets_one(role, screen):
    screen.who["role"] = role
    assert _put(screen, member_id="u1", monthly_token_limit=5).status_code == 403


def test_the_level_is_kept_when_an_older_screen_leaves_it_out_and_changing_a_limit_lets_the_firm_be_told_again(screen):
    screen.db.t["ai_firm_budgets"] = [{"firm_id": FIRM, "monthly_token_limit": 100, "monthly_page_limit": None, "alert_percent": 70, "alerted_month": "2026-10"}]
    put = lambda **b: screen.http.put("/api/ai-status/budget", json={"monthly_token_limit": 200, "monthly_page_limit": None, **b})  # noqa: E731
    assert put().json()["data"]["allowance"]["alert_percent"] == 70
    assert screen.db.t["ai_firm_budgets"][0]["alerted_month"] is None
    assert put(alert_percent=None).json()["data"]["allowance"]["alert_percent"] is None
    assert put(alert_percent=100).status_code == 422


def test_the_default_read_reads_no_use_until_there_is_a_limit_to_measure_against(monkeypatch):
    db = _store()
    monkeypatch.setattr("core.supabase_client.get_service_supabase", lambda: db)
    assert budget_gate.default_finer_fetch(FIRM, OCT, budget.Limits()) == budget.Finer() and db.rpcs == []
    db.t["ai_usage_limits"] = [{"id": "l", "firm_id": FIRM, "user_id": "u1", "feature": None, "monthly_token_limit": 9, "monthly_page_limit": None}]
    db.t["ai_firm_budgets"] = [{"firm_id": FIRM, "alert_percent": 60, "alerted_month": "2026-10"}]
    db.spent = [{"user_id": "u1", "feature": "assistant", "tokens": 4, "pages": 0}, {"user_id": "u1", "feature": "ocr", "tokens": 1, "pages": 2},
                {"user_id": None, "feature": "assistant", "tokens": 5, "pages": 0}]
    got = budget_gate.default_finer_fetch(FIRM, OCT, budget.Limits(100, None))
    assert got.people == {"u1": budget.Limits(9, None)} and got.people_used == {"u1": budget.Used(5, 2)}
    assert got.features_used == {"assistant": budget.Used(9, 0), "ocr": budget.Used(1, 2)}
    assert got.alert_percent == 60 and got.told
    assert db.rpcs == [("ai_usage_by_person_and_feature", {"p_firm": FIRM, "p_from": OCT.start_utc, "p_to": OCT.end_utc})]


def test_the_usage_answer_measures_each_person_and_feature_against_its_own_limit():
    db = _store()
    db.t["ai_usage_limits"] = [{"id": "l", "firm_id": FIRM, "user_id": "u3", "feature": None, "monthly_token_limit": 4, "monthly_page_limit": None}]
    db.spent = [{"user_id": "u3", "feature": "assistant", "tokens": 4, "pages": 0}]
    out = ai_usage_service.usage(db, FIRM, OCT)["allowance"]
    assert [(p["label"], p["reached"]) for p in out["people"]] == [("Asha", False), ("b@x.test", False), ("Gone quiet", True)]
    assert next(f for f in out["features"] if f["key"] == "assistant")["tokens"]["used"] == 4
    assert not {f["key"] for f in out["features"]} & budget.EXEMPT_FEATURES
