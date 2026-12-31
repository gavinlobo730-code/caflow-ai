"""
Client-assignment scope on the recurring-invoice router.

`recurring_invoices` imported no authz, so any member of a firm could read,
edit, pause, archive and RUN any client's recurring templates.

THE RUN OVER EVERY CLIENT (`POST /api/recurring-invoices/run`) had no screen and was deleted with POST-A-162: the nightly job
generates what is due, and a person runs one template. The same route on the bills' side has a button, and
`test_run_all_due_recurring_journals_runs_the_callers_clients_only.py` and the bills' own tests hold how far it reaches.
"""
import pytest
from fastapi import HTTPException

import routers.recurring_invoices as ri
import routers.recurring_purchase_bills as rb

FIRM = "firm-1"
MINE, ALSO_MINE, THEIRS = "client-mine", "client-also", "client-theirs"
USER = {"id": "u1", "firm_id": FIRM, "role": "executive"}

TEMPLATES = {
    "T-MINE": {"id": "T-MINE", "client_id": MINE, "frequency": "monthly"},
    "T-THEIRS": {"id": "T-THEIRS", "client_id": THEIRS, "frequency": "monthly"},
}


@pytest.fixture
def deny(monkeypatch):
    """Refuse one client, allow the rest — a real assignment boundary, and it
    catches a guard that resolves the wrong id."""
    seen = []

    def _check(user, client_id, *, detail="Not found"):
        seen.append(client_id)
        if client_id == THEIRS:
            raise HTTPException(status_code=404, detail=detail)

    monkeypatch.setattr(ri, "assert_client_access", _check)
    return seen


@pytest.fixture(autouse=True)
def templates(monkeypatch):
    monkeypatch.setattr(ri.recurring, "get_template",
                        lambda firm_id, tid, **_k: TEMPLATES.get(tid))


# ══════════════════════════════════════════════════════════════════════════════
# Templates
# ══════════════════════════════════════════════════════════════════════════════

def test_another_clients_template_is_refused(deny):
    with pytest.raises(HTTPException) as e:
        ri._assert_template_scope(USER, "T-THEIRS")
    assert e.value.status_code == 404
    assert deny == [THEIRS]


def test_your_own_template_resolves_to_its_client(deny):
    assert ri._assert_template_scope(USER, "T-MINE") == MINE


def test_an_unknown_template_is_the_same_404_as_a_forbidden_one(deny):
    with pytest.raises(HTTPException) as missing:
        ri._assert_template_scope(USER, "no-such-template")
    with pytest.raises(HTTPException) as hidden:
        ri._assert_template_scope(USER, "T-THEIRS")
    assert missing.value.status_code == hidden.value.status_code == 404


@pytest.mark.parametrize("fn,args", [
    ("get_recurring", ()),
    ("pause_recurring", ()),
    ("resume_recurring", ()),
    ("archive_recurring", ()),
    ("history_recurring", ()),
    ("run_one_recurring", ()),
])
def test_every_template_endpoint_refuses_before_it_acts(fn, args, deny, monkeypatch):
    """`/run` on a single template generates draft invoices into that client's
    books. A refusal afterwards is not a refusal."""
    reached = []
    for name in ("set_status", "template_history", "run_for_template"):
        monkeypatch.setattr(ri.recurring, name,
                            lambda *a, _name=name, **k: reached.append(_name) or {})
    with pytest.raises(HTTPException) as e:
        getattr(ri, fn)("T-THEIRS", *args, current_user=USER)
    assert e.value.status_code == 404
    assert reached == [], f"{fn} reached the service despite the refusal"


def test_creating_a_template_for_another_clients_books_is_refused(deny, monkeypatch):
    created = []
    monkeypatch.setattr(ri.recurring, "create_template",
                        lambda *a, **k: created.append(a) or {})

    class _Body:
        client_id = THEIRS
        lines = []
        def model_dump(self): return {"client_id": THEIRS}

    with pytest.raises(HTTPException):
        ri.create_recurring(_Body(), current_user=USER)
    assert created == []


def test_the_template_list_is_narrowed_when_no_client_is_named(deny, monkeypatch):
    monkeypatch.setattr(ri.recurring, "list_templates",
                        lambda *a, **k: list(TEMPLATES.values()))
    monkeypatch.setattr(ri, "filter_by_client",
                        lambda _u, rows: [r for r in rows if r["client_id"] == MINE])
    out = ri.list_recurring(client_id=None, status=None, current_user=USER)
    assert [t["id"] for t in out["data"]] == ["T-MINE"]


def test_naming_a_client_checks_it_instead_of_narrowing(deny, monkeypatch):
    monkeypatch.setattr(ri.recurring, "list_templates", lambda *a, **k: [])
    monkeypatch.setattr(ri, "filter_by_client",
                        lambda *_a: pytest.fail("should not narrow a named request"))
    with pytest.raises(HTTPException):
        ri.list_recurring(client_id=THEIRS, status=None, current_user=USER)
    assert deny == [THEIRS]


# ══════════════════════════════════════════════════════════════════════════════
# The firm-wide generation run — a WRITE, so the run is confined, not the output
# ══════════════════════════════════════════════════════════════════════════════

def test_access_is_asked_before_the_day_a_run_is_for_on_both_run_routes(deny, monkeypatch):
    """A caller with no access to the client is refused (404) whatever day they asked for: the day is judged after access, so a malformed one cannot tell them what a refusal would not
    (PRE-A-015, eighteenth slice: a first version judged the day first and broke the per-template route's order; the run-all route's order was held by nothing). The same caller with
    access, and a day that is not one, is a 422 naming the field, and nothing runs. The run-all route is the bills'; a template's own run is the invoices'."""
    monkeypatch.setattr(rb, "assert_client_access", ri.assert_client_access)
    monkeypatch.setattr(rb.recurring, "generate_due_recurring_bills", lambda *a, **k: pytest.fail("a run was started over a refused request"))
    with pytest.raises(HTTPException) as refused:
        rb.run_due_recurring_bills(client_id=THEIRS, as_of="soon", current_user=USER)
    assert refused.value.status_code == 404, f"the day was judged before the caller's access ({refused.value.status_code}: {refused.value.detail})"
    with pytest.raises(HTTPException) as bad_day:
        rb.run_due_recurring_bills(client_id=MINE, as_of="soon", current_user=USER)
    assert bad_day.value.status_code == 422 and "as_of must be a date written YYYY-MM-DD." in str(bad_day.value.detail)
    monkeypatch.setattr(ri.recurring, "run_for_template", lambda *a, **k: pytest.fail("a run was started over a refused request"))
    with pytest.raises(HTTPException) as theirs:
        ri.run_one_recurring("T-THEIRS", as_of="soon", current_user=USER)
    assert theirs.value.status_code == 404
    with pytest.raises(HTTPException) as mine:
        ri.run_one_recurring("T-MINE", as_of="soon", current_user=USER)
    assert mine.value.status_code == 422
