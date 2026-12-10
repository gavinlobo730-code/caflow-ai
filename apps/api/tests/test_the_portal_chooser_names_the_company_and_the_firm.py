"""POST-A-702: the client portal's chooser names the COMPANY and the FIRM that keeps its books, never the contact.

A login that is a portal contact of several clients (one owner with two companies kept by two firms) is asked to choose
one. Each choice was labelled with `client_portal_users.name`, the contact's own name as the firm typed it, so the person
saw their own name twice, or a long code where a firm left the name blank. `GET /api/portal/memberships` now answers with
`company` (the client's legal name, or its name in the practice) and `firm` (the firm's own name) for each membership,
read only for the clients and firms the login's own memberships name, each client by its firm and id together.
"""
import ast
from pathlib import Path

import pytest

import services.portal_access_service as pa
from mock_data import CLIENT_INDEX

API = Path(__file__).resolve().parents[1]


class _Q:
    def __init__(self, db, table):
        self.db, self.table, self.filters = db, table, []

    def select(self, *_a):
        return self

    def in_(self, k, v):
        self.filters.append(("in", k, tuple(v))); return self

    def execute(self):
        self.db.asked.append((self.table, self.filters))
        rows = self.db.rows[self.table]
        for _op, k, v in self.filters:
            rows = [r for r in rows if r.get(k) in v]
        return type("R", (), {"data": rows})()


class _DB:
    def __init__(self, rows):
        self.rows, self.asked = rows, []

    def table(self, name):
        return _Q(self, name)


def test_each_choice_is_the_company_and_its_firm_read_by_firm_and_client(monkeypatch):
    monkeypatch.setattr(pa, "_USE_MOCK", False)
    db = _DB({
        "clients": [
            {"id": "K1", "firm_id": "F1", "client_name": "Sharma Textiles", "legal_name": "Sharma Textiles Pvt Ltd"},
            # no legal name recorded: the name in the practice
            {"id": "K2", "firm_id": "F2", "client_name": "Sharma Exports", "legal_name": None},
            # the same id in another firm is not this membership's client
            {"id": "K3", "firm_id": "F9", "client_name": "Someone Else", "legal_name": "Someone Else Ltd"},
        ],
        "firms": [{"id": "F1", "name": "Mehta & Co"}, {"id": "F2", "name": "  "}],
    })
    memberships = [
        {"client_id": "K1", "firm_id": "F1", "name": "Ravi Sharma"},
        {"client_id": "K2", "firm_id": "F2", "name": "Ravi Sharma"},
        {"client_id": "K3", "firm_id": "F1", "name": None},
    ]
    assert pa.membership_labels(memberships, db=db) == [
        {"client_id": "K1", "company": "Sharma Textiles Pvt Ltd", "firm": "Mehta & Co"},
        {"client_id": "K2", "company": "Sharma Exports", "firm": None},
        {"client_id": "K3", "company": None, "firm": "Mehta & Co"},
    ]
    clients = [f for t, f in db.asked if t == "clients"]
    assert clients and ("in", "firm_id", ("F1", "F2")) in clients[0] and ("in", "id", ("K1", "K2", "K3")) in clients[0]
    assert [t for t, _ in db.asked] == ["clients", "firms"], "one read of each, for the memberships' own rows"


def test_no_membership_asks_nothing(monkeypatch):
    monkeypatch.setattr(pa, "_USE_MOCK", False)
    db = _DB({"clients": [], "firms": []})
    assert pa.membership_labels([], db=db) == []
    assert db.asked == []


def test_mock_mode_names_the_company_from_the_mock_client():
    CLIENT_INDEX["CL-LBL"] = {"id": "CL-LBL", "firm_id": "F-LBL", "client_name": "Label Co"}
    try:
        assert pa.membership_labels([{"client_id": "CL-LBL", "firm_id": "F-LBL", "name": "A Person"}]) == [
            {"client_id": "CL-LBL", "company": "Label Co", "firm": None}]
    finally:
        CLIENT_INDEX.pop("CL-LBL", None)


def test_the_route_answers_with_the_labels_and_never_the_contacts_name():
    src = (API / "routers" / "portal_self.py").read_text(encoding="utf-8")
    fn = next(n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.FunctionDef) and n.name == "portal_memberships")
    body = ast.unparse(fn)
    assert "portal_access_service.membership_labels(ms)" in body
    assert "'name'" not in body and '"name"' not in body, "the contact's own name is not a choice's label"


@pytest.mark.parametrize("label", ["company", "firm"])
def test_the_labels_carry_both_names(label):
    assert label in ast.unparse(next(n for n in ast.walk(ast.parse(
        (API / "services" / "portal_access_service.py").read_text(encoding="utf-8")))
        if isinstance(n, ast.FunctionDef) and n.name == "membership_labels"))
