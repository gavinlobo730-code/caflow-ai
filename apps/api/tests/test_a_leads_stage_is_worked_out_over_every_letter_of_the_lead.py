"""A lead's stage and its signed letter are worked out over EVERY letter of the lead, not the letters the caller can see (POST-A-310).

WHAT WAS WRONG
    Two lifecycle routes work out a lead's standing from the lead's engagement letters: `revert_lead_after_engagement_closed`
    recomputes the stage from the most advanced live letter after one is rejected or deleted, and `convert_lead` picks the
    lead's most recently signed letter and refuses to convert without one. Both read the letters with the CALLER's own
    client. Since migration 529 a letter that names a client the caller is not assigned to (or the internal practice, for
    anyone but a Partner) is not in what the caller reads, so the signed letter could be "not found" (a 409, "a signed
    engagement letter is required") or the stage could fall back further than the evidence says. It is the defect of the
    letter number again (`engagement_letters._numbering_db`): a newest-or-most-advanced computation over rows the caller can
    only partly see. A Partner is unaffected, and so is the web form (it sends the lead only), which is why it was filed low.

WHAT THIS HOLDS
    * `_letters_db` hands the privileged client when there is one and the caller's own only where there is no other;
    * the stage revert, run with a caller who sees only one of two letters, does not downgrade a lead whose other letter is
      signed (the control: read as the caller, the same lead is downgraded and the stage is written);
    * the conversion's signed-letter lookup (`_signed_letters_of_lead`) finds a signed letter the caller's own sign-in cannot
      see, and the write that links it to the new client is deliberately not widened to match: a letter that already names a
      client the caller does not reach is left alone, and `_link_signed_letter` SAYS it was not linked instead of letting the
      conversion go on as though it were. The database used to refuse it, by hiding the row from the caller's own update; the
      letters are written by the server alone since POST-A-008, so the function asks;
    * every `.table("engagements")` in `routers/lifecycle.py` is either a SELECT on `_letters_db(...)` or the UPDATE of
      `_link_signed_letter`; a chain held in a variable, which the select rule could not see, fails.

Runs in the mock-mode job: no database is needed.
"""
from __future__ import annotations

import ast
import inspect

import routers.lifecycle as lc
from tests import stores
from tests import seams
from services import lead_stage_service


class _Query:
    def __init__(self, store, name):
        self._store, self._name, self._eqs, self._payload = store, name, [], None

    def select(self, *_a, **_k):
        return self

    def eq(self, column, value):
        self._eqs.append((column, value))
        return self

    def is_(self, column, _null):
        return self.eq(column, None)

    def limit(self, *_a, **_k):
        return self

    def update(self, payload):
        self._payload = payload
        return self

    def execute(self):
        rows = [r for r in self._store.rows.get(self._name, []) if all(r.get(c) == v for c, v in self._eqs)]
        if self._payload is not None:
            self._store.updates.append((self._name, dict(self._payload), list(self._eqs)))
            if self._store.fail_updates:
                raise RuntimeError("update refused")
        return type("R", (), {"data": rows})()


class _Db:
    """A database that holds `rows` per table and records the updates it was asked to make."""

    def __init__(self, rows, fail_updates=False):
        self.rows, self.updates, self.fail_updates = rows, [], fail_updates

    def table(self, name):
        return _Query(self, name)


LEAD = {"id": "L1", "firm_id": "F1", "stage": "Engagement Signed", "is_converted": False}
SIGNED_ON_AN_UNASSIGNED_CLIENT = {"id": "E1", "lead_id": "L1", "firm_id": "F1", "status": "Signed", "is_deleted": False}
SENT = {"id": "E2", "lead_id": "L1", "firm_id": "F1", "status": "Sent", "is_deleted": False}


def _world(monkeypatch, *, privileged: bool):
    """The caller sees the lead and the SENT letter; the SIGNED letter is of a client they are not assigned to."""
    as_the_caller = _Db({"leads": [dict(LEAD)], "engagements": [dict(SENT)]})
    as_the_server = _Db({"leads": [dict(LEAD)], "engagements": [dict(SIGNED_ON_AN_UNASSIGNED_CLIENT), dict(SENT)]})
    stores.serve(as_the_caller, monkeypatch)
    monkeypatch.setattr(lc.db_provider, "service_db_or_none", lambda: as_the_server if privileged else None)
    seams.put(monkeypatch, [lc], "_audit_lead_stage_revert", lambda *a, **k: None)
    return as_the_caller, as_the_server


def test_the_letters_are_read_with_the_privileged_client_when_there_is_one(monkeypatch):
    mine, theirs = _Db({}), _Db({})
    monkeypatch.setattr(lc.db_provider, "service_db_or_none", lambda: theirs)
    assert lc._letters_db(mine) is theirs


def test_the_callers_own_client_is_the_fallback_and_mock_mode_has_none(monkeypatch):
    mine = _Db({})
    monkeypatch.setattr(lc.db_provider, "service_db_or_none", lambda: None)
    assert lc._letters_db(mine) is mine
    monkeypatch.setattr(lc.db_provider, "service_db_or_none", lambda: _Db({}))
    assert lc._letters_db(None) is None, "mock mode must stay on the in-memory letters, not reach for a database"


def test_a_lead_with_a_signed_letter_the_caller_cannot_see_is_not_downgraded(monkeypatch):
    caller, server = _world(monkeypatch, privileged=True)
    changed = lead_stage_service.revert_lead_after_engagement_closed("L1", "F1")
    assert changed is False, "the stage was recomputed over the letters the caller can see"
    assert caller.updates == [] and server.updates == [], "a stage was written"


def test_read_as_the_caller_the_same_lead_is_downgraded_which_is_the_defect(monkeypatch):
    """The control: with no privileged client the caller's own view is all there is, and it reads one letter, Sent."""
    caller, _server = _world(monkeypatch, privileged=False)
    changed = lead_stage_service.revert_lead_after_engagement_closed("L1", "F1")
    assert changed is True
    assert caller.updates and caller.updates[0][1]["stage"] == "Engagement Sent"


def test_the_signed_letter_of_a_lead_is_found_though_it_names_a_client_the_caller_cannot_see(monkeypatch):
    caller, server = _world(monkeypatch, privileged=True)
    # the caller's own view holds a SENT letter and no signed one; the server holds the signed letter too
    letters = lc._signed_letters_of_lead(lc._db(), "L1", "F1")
    assert [l["id"] for l in letters] == ["E1"], "the signed letter the caller cannot see was not found"
    assert lc._pick_signed_engagement(letters)["id"] == "E1"


def test_read_as_the_caller_the_same_lead_has_no_signed_letter_which_is_the_409(monkeypatch):
    _world(monkeypatch, privileged=False)
    assert lc._signed_letters_of_lead(lc._db(), "L1", "F1") == [], "the control: the caller's own view holds no signed letter"


def test_a_signed_letter_of_another_lead_or_firm_is_not_found(monkeypatch):
    _world(monkeypatch, privileged=True)
    assert lc._signed_letters_of_lead(lc._db(), "L2", "F1") == []
    assert lc._signed_letters_of_lead(lc._db(), "L1", "F2") == []


WHEN = "2026-10-21T00:00:00+00:00"
MANAGER = {"id": "U1", "firm_id": "F1", "role": "Manager"}


def _link(monkeypatch, letters: list[dict], *, reaches: set, fail_updates: bool = False):
    """(what the CA is told, the server's own database) where the caller reaches these clients only."""
    server = _Db({"engagements": letters}, fail_updates=fail_updates)
    monkeypatch.setattr(lc.db_provider, "service_db_or_none", lambda: server)
    monkeypatch.setattr(lc, "can_reach_client", lambda user, client_id: not client_id or client_id in reaches)
    return lc._link_signed_letter(_Db({}), "E1", "C-NEW", "F1", WHEN, MANAGER), server


def test_linking_a_leads_letter_says_nothing_and_names_that_it_had_no_client(monkeypatch):
    said, server = _link(monkeypatch, [dict(SIGNED_ON_AN_UNASSIGNED_CLIENT, client_id=None)], reaches=set())
    assert said is None and server.updates == [("engagements", {"client_id": "C-NEW", "updated_at": WHEN}, [("id", "E1"), ("firm_id", "F1"), ("client_id", None)])]


def test_a_letter_that_names_a_client_the_caller_does_not_reach_is_left_alone_and_said(monkeypatch):
    """Widening the read is the fix; widening the write would let a Manager move another client's letter."""
    said, server = _link(monkeypatch, [dict(SIGNED_ON_AN_UNASSIGNED_CLIENT, client_id="C-THEIRS")], reaches={"C-MINE"})
    assert said and "not linked" in said and "not assigned" in said, said
    assert server.updates == [], "another client's letter was moved"


def test_a_letter_of_a_client_the_caller_reaches_is_linked(monkeypatch):
    said, server = _link(monkeypatch, [dict(SIGNED_ON_AN_UNASSIGNED_CLIENT, client_id="C-MINE")], reaches={"C-MINE"})
    assert said is None and server.updates[0][2][-1] == ("client_id", "C-MINE")


def test_a_letter_that_is_not_there_is_said_to_be_unlinked(monkeypatch):
    said, server = _link(monkeypatch, [], reaches={"C-MINE"})
    assert said and "not linked" in said and server.updates == []


def test_a_link_the_database_refuses_with_an_error_still_says_so(monkeypatch):
    said, _server = _link(monkeypatch, [dict(SIGNED_ON_AN_UNASSIGNED_CLIENT)], reaches=set(), fail_updates=True)
    assert said and said.startswith("Client created, but linking the signed engagement to it failed")


def _engagement_chains():
    """Every `X.table("engagements")` call of the module, with the chain method that follows it (or None) and whether the
    call is held in a variable instead of being chained straight on."""
    tree = ast.parse(inspect.getsource(lc))
    parents = {child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}
    found = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "table"
                and node.args and isinstance(node.args[0], ast.Constant) and node.args[0].value == "engagements"):
            continue
        up = parents.get(node)
        follows = up.attr if isinstance(up, ast.Attribute) else None
        found.append((node.func.value, follows, not isinstance(up, ast.Attribute)))
    return found


def test_every_select_of_the_engagement_letters_goes_through_the_letters_client():
    chains = _engagement_chains()
    selects = [c for c in chains if c[1] == "select"]
    assert len(selects) >= 2, "the scan found fewer reads of the letters than the two the lifecycle makes"
    for receiver, _follows, _held in selects:
        assert isinstance(receiver, ast.Call) and getattr(receiver.func, "id", "") == "_letters_db", (
            "a select of `engagements` in the lifecycle router reads with the caller's client: " + ast.dump(receiver)[:160])


def test_no_chain_on_the_engagement_letters_is_held_in_a_variable_and_the_only_other_use_is_the_link():
    """A chain held in a variable (`eng = db.table("engagements")` then `eng.select(...)`) is invisible to the select rule, so
    none may exist; and the only chain that is not a select is the UPDATE inside `_link_signed_letter`."""
    chains = _engagement_chains()
    held = [c for c in chains if c[2]]
    assert not held, "a `.table(\"engagements\")` call is not chained straight on: the select rule cannot see where it goes"
    others = [c for c in chains if c[1] != "select"]
    assert [c[1] for c in others] == ["update"], [c[1] for c in others]
    owner = inspect.getsource(lc._link_signed_letter)
    assert 'table("engagements")' in owner and ".update(" in owner, "the one update left the link function"
