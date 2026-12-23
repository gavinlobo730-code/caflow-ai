"""A member who is not a Partner sees the leads assigned to them and the leads they added; a Partner sees every lead of the firm.

The owner's decision of 01-12-2026 (POST-B-035). `leads` has a firm and no client, so nothing narrowed it: every member of the firm read every
prospect, the fee expected of them and the letters and proposals made to them. The rule is one function, `core.authz.can_see_lead`, and the
database holds the same one (migration 877, `tests/test_877_..._pg.py`, which drives the routes under row security). `assigned_to` holds an AUTH
id and `created_by` an internal one, and the two are never compared with each other.
"""
import pytest
from fastapi import HTTPException

from core import authz

PARTNER = {"id": "u-p", "auth_user_id": "a-p", "firm_id": "f1", "role": "Partner"}
MANAGER = {"id": "u-m", "auth_user_id": "a-m", "firm_id": "f1", "role": "Manager"}
LEADS = [
    {"id": "L-assigned", "firm_id": "f1", "assigned_to": "a-m", "created_by": "u-x"},
    {"id": "L-created", "firm_id": "f1", "assigned_to": "a-x", "created_by": "u-m"},
    {"id": "L-nobody", "firm_id": "f1", "assigned_to": None, "created_by": None},
    {"id": "L-else", "firm_id": "f1", "assigned_to": "a-x", "created_by": "u-x"},
    # the ids the other way round: an internal id is not an assignee and an auth id is not a creator
    {"id": "L-swapped", "firm_id": "f1", "assigned_to": "u-m", "created_by": "a-m"},
]


class _Query:
    def __init__(self, rows):
        self.rows, self.asked = rows, []

    def select(self, *_a, **_k): return self
    def order(self, *_a, **_k): return self
    def limit(self, *_a): return self
    def or_(self, text): self.asked.append(text); return self

    def eq(self, column, value):
        self.rows = [r for r in self.rows if r.get(column) == value]; return self

    def in_(self, column, values):
        self.rows = [r for r in self.rows if r.get(column) in values]; return self

    def range(self, a, b):
        self.rows = self.rows[a:b + 1]; return self

    def execute(self): return type("R", (), {"data": list(self.rows)})()


class _Db:
    def table(self, name):
        assert name == "leads", name
        return _Query(list(LEADS))


@pytest.fixture(autouse=True)
def _enforced(monkeypatch):
    monkeypatch.setattr(authz, "_USE_MOCK", False)
    monkeypatch.setattr(authz, "assigned_client_ids", lambda _u: {"c-mine"})


def test_who_sees_a_lead():
    assert [r["id"] for r in LEADS if authz.can_see_lead(MANAGER, r)] == ["L-assigned", "L-created"]
    assert all(authz.can_see_lead(PARTNER, r) for r in LEADS)
    assert not authz.can_see_lead(MANAGER, None) and not authz.can_see_lead(PARTNER, None)


def test_a_caller_with_no_id_sees_nothing_and_never_the_leads_with_nobody_on_them():
    nobody = {"firm_id": "f1", "role": "Manager"}
    assert not any(authz.can_see_lead(nobody, r) for r in LEADS)
    q = authz.scope_query_to_leads(_Query([]), nobody)
    assert q.asked == ["assigned_to.eq.00000000-0000-0000-0000-000000000000,created_by.eq.00000000-0000-0000-0000-000000000000"]


def test_the_query_is_narrowed_for_everybody_but_a_partner():
    assert authz.scope_query_to_leads(_Query([]), PARTNER).asked == []
    assert authz.scope_query_to_leads(_Query([]), MANAGER).asked == ["assigned_to.eq.a-m,created_by.eq.u-m"]


def test_a_row_that_names_a_lead_and_no_client_follows_the_lead():
    rows = [
        {"id": "client-mine", "client_id": "c-mine", "lead_id": "L-else"},      # it names a client: the client decides
        {"id": "client-theirs", "client_id": "c-theirs", "lead_id": "L-assigned"},
        {"id": "lead-mine", "client_id": None, "lead_id": "L-assigned"},
        {"id": "lead-theirs", "client_id": None, "lead_id": "L-else"},
        {"id": "firm", "client_id": None, "lead_id": None},
    ]
    assert [r["id"] for r in authz.filter_by_client_or_lead(MANAGER, rows, _Db())] == ["client-mine", "lead-mine", "firm"]
    assert len(authz.filter_by_client_or_lead(PARTNER, rows, _Db())) == 5


def test_a_lead_that_may_not_be_seen_is_refused_in_the_words_of_one_that_does_not_exist():
    said = set()
    for lead in ("L-else", "L-nowhere"):
        with pytest.raises(HTTPException) as e:
            authz.assert_lead_access(MANAGER, lead, _Db())
        said.add((e.value.status_code, e.value.detail))
    assert said == {(404, "Lead not found")}
    authz.assert_lead_access(MANAGER, "L-created", _Db())
    authz.assert_lead_access(MANAGER, None, _Db())
    authz.assert_lead_access(PARTNER, "L-else", _Db())
