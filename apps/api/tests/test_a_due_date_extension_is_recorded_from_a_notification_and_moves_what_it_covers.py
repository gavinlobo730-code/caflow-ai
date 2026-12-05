"""The central list of due-date extensions (POST-B-324, migration 803): recorded on the platform pages from a notification that
was read, read by every firm, and applied to every obligation it covers, including the ones generated after it.

THE RULES UNDER TEST
    * an entry names an obligation the calendar keeps, periods in order, real state codes, a notification no later than today and
      what was read; each problem is said in words before anything is written;
    * every obligation type the generator writes can be extended;
    * recording and withdrawing are the product administrators' with a fresh authenticator code, move the obligations in every
      firm, say how many, and leave a platform audit row; a withdrawal says why and an unknown one is not found;
    * a firm reads the list (`compliance` `read`) and never writes it;
    * a client's newly generated obligations are given the live extensions' dates, and a failure to do so is named, not swallowed;
    * the database call names its firm and client where it has them, and mock mode moves nothing.
"""
from __future__ import annotations

import ast
import inspect
from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi import HTTPException

import routers.due_date_extensions as F
import routers.platform as P
import services.compliance_obligation_service as G
from core.ist_clock import ist_today
from services import due_date_extension_service as X

ADMIN = {"auth_user_id": "a-1", "email": "owner@practicesync.test"}


def _entry(**over) -> dict:
    base = dict(obligation_type="GSTR3B", covers_from=date(2026, 10, 1), covers_to=date(2026, 10, 1), state_codes=None,
                extended_due_date=date(2026, 11, 30), notification="Notification No. 99/2026-Central Tax",
                notification_date=ist_today() - timedelta(days=2), read_from="the notification as published, read today",
                today=ist_today())
    base.update(over)
    return base


@pytest.mark.parametrize("over, words", [
    (dict(obligation_type="GSTR-3B"), "not an obligation the calendar keeps"),
    (dict(covers_to=date(2026, 9, 1)), "cannot be before the first"),
    (dict(state_codes=[]), "Name at least one state"),
    (dict(state_codes=["27", "MH"]), "These are not state codes: MH"),
    (dict(notification_date=ist_today() + timedelta(days=1)), "cannot be after today"),
    (dict(extended_due_date=date(2026, 9, 1)), "cannot be before the first period it covers begins"),
    (dict(notification="  "), "Cite the notification"),
    (dict(read_from=""), "Say what was read"),
])
def test_an_entry_that_cannot_be_applied_is_refused_in_words(over, words):
    assert words in (X.problem_with(**_entry(**over)) or "")


def test_a_good_entry_has_no_problem_and_a_state_limited_one_is_fine():
    assert X.problem_with(**_entry()) is None
    assert X.problem_with(**_entry(state_codes=["27", "29"])) is None


def test_every_obligation_type_the_generator_writes_can_be_extended():
    tree = ast.parse(Path(inspect.getsourcefile(G)).read_text(encoding="utf-8"))
    written = {n.args[0].value for n in ast.walk(tree)
               if isinstance(n, ast.Call) and getattr(n.func, "id", None) == "_spec" and n.args
               and isinstance(n.args[0], ast.Constant) and isinstance(n.args[0].value, str)}
    written |= set(G._PAYROLL_OBLIGATION_TYPE.values()) | set(G.RETURN_OBLIGATION_TYPES)
    assert len(written) >= 15, written
    assert written <= X.EXTENDABLE_OBLIGATION_TYPES, sorted(written - X.EXTENDABLE_OBLIGATION_TYPES)


def test_recording_is_refused_in_words_before_anything_is_written(monkeypatch):
    monkeypatch.setattr(X, "record", lambda *a, **k: pytest.fail("nothing is written for a refused entry"))
    body = P.ExtensionBody(**{k: v for k, v in _entry(obligation_type="NOPE").items() if k != "today"})
    with pytest.raises(HTTPException) as e:
        P.record_extension(body, admin=ADMIN)
    assert e.value.status_code == 422 and "not an obligation the calendar keeps" in e.value.detail


def test_recording_moves_the_obligations_says_how_many_and_leaves_a_platform_row(monkeypatch):
    seen, rows = {}, []
    monkeypatch.setattr(X, "record", lambda admin, entry: (seen.update(entry) or {"id": "e-1", **entry}, 42))
    monkeypatch.setattr(P, "_platform_row", lambda admin, action, metadata: rows.append((action, metadata)))
    body = P.ExtensionBody(**{k: v for k, v in _entry(state_codes=[" 27 "]).items() if k != "today"})
    out = P.record_extension(body, admin=ADMIN)["data"]
    assert out["obligations_moved"] == 42 and seen["state_codes"] == ["27"] and seen["covers_from"] == "2026-10-01"
    assert rows == [("platform_due_date_extension_recorded", {"extension_id": "e-1", "obligation_type": "GSTR3B", "moved": 42,
                                                             "notification": "Notification No. 99/2026-Central Tax"})]


def test_a_withdrawal_says_why_and_an_unknown_one_is_not_found(monkeypatch):
    monkeypatch.setattr(P, "_platform_row", lambda *a, **k: None)
    with pytest.raises(HTTPException) as e:
        P.withdraw_extension("e-1", P.WithdrawBody(reason=" "), admin=ADMIN)
    assert e.value.status_code == 422

    def missing(*a, **k):
        raise LookupError("e-9")
    monkeypatch.setattr(X, "withdraw", missing)
    with pytest.raises(HTTPException) as e:
        P.withdraw_extension("e-9", P.WithdrawBody(reason="recorded twice"), admin=ADMIN)
    assert e.value.status_code == 404
    monkeypatch.setattr(X, "withdraw", lambda admin, eid, reason, at: ({"id": eid, "obligation_type": "GSTR3B"}, 7))
    assert P.withdraw_extension("e-1", P.WithdrawBody(reason="recorded twice"), admin=ADMIN)["data"]["obligations_moved"] == 7


def test_recording_and_withdrawing_need_a_fresh_authenticator_code_and_reading_needs_an_administrator():
    for fn in (P.record_extension, P.withdraw_extension):
        assert "require_platform_admin_mfa" in inspect.getsource(fn), fn.__name__
    assert "require_platform_admin)" in inspect.getsource(P.list_extensions)


def test_a_firm_reads_the_list_and_has_no_way_to_write_it(monkeypatch):
    asked = []
    monkeypatch.setattr(X, "listing", lambda *, include_withdrawn: asked.append(include_withdrawn) or [{"id": "e-1"}])
    out = F.list_due_date_extensions(include_withdrawn=False, current_user={"firm_id": "f", "role": "Executive"})["data"]
    assert out == {"rows": [{"id": "e-1"}], "total": 1} and asked == [False]
    assert 'rbac("compliance", "read")' in inspect.getsource(F.list_due_date_extensions)
    assert [r.methods for r in F.router.routes] == [{"GET"}], "the firm's router only reads"


def test_a_clients_new_obligations_take_the_live_extensions_and_a_failure_is_named(monkeypatch):
    called = []
    monkeypatch.setattr(X, "apply_for_client", lambda firm, client: called.append((firm, client)) or 3)
    assert G._apply_extensions("f-1", "c-1") is None and called == [("f-1", "c-1")]

    def broken(firm, client):
        raise RuntimeError("database away")
    monkeypatch.setattr(X, "apply_for_client", broken)
    monkeypatch.setattr(G, "capture_soft_failure", lambda *a, **k: called.append("reported"))
    assert G._apply_extensions("f-1", "c-1") == G.EXTENSION_NOT_APPLIED and called[-1] == "reported"
    out = {"generated": 1, "statutory_gaps": ["an earlier gap"]}
    G._note_extension_gap(out, G.EXTENSION_NOT_APPLIED)
    assert out["statutory_gaps"] == sorted(["an earlier gap", G.EXTENSION_NOT_APPLIED])


def test_each_generator_applies_the_extensions_last_and_only_when_it_made_something():
    for fn in (G.generate_for_engagement, G.generate_default_for_client, G.generate_for_the_practice):
        src = inspect.getsource(fn)
        assert "_note_extension_gap(out, _apply_extensions(" in src and "if generated else None)" in src, fn.__name__
        assert src.index("_note_extension_gap(out") > src.rindex('out["statutory_gaps"]') if 'out["statutory_gaps"]' in src \
            else True, f"{fn.__name__}: the extension gap is written before the list it joins and would be overwritten"


def test_the_database_call_names_its_firm_and_client_and_mock_mode_moves_nothing(monkeypatch):
    calls = []

    class _Db:
        def rpc(self, name, params):
            calls.append((name, params))
            return type("Q", (), {"execute": lambda self_: type("R", (), {"data": 5})()})()
    monkeypatch.setattr(X, "_db", lambda: _Db())
    assert X.apply_for_client("f-1", "c-1") == 5
    assert calls == [("apply_due_date_extensions", {"p_obligation_type": None, "p_firm_id": "f-1", "p_client_id": "c-1"})]
    monkeypatch.setattr(X, "_db", lambda: None)
    assert X.apply("GSTR3B") == 0 and X.listing(include_withdrawn=True) == []
