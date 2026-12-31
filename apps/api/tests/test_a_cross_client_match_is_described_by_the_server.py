"""A person at two clients is named, with the clients' names and what was decided (24-12-2026).

Three screens show these matches and each had its own idea of the row: they read `entity.full_name`, `client_a_name`, `status` and a confidence percentage, none of which the
API sent. So a CA saw an id where the name belongs, "undefined ↔ undefined", "undefined%", no Confirm on one screen and a Confirm that always failed on another (it sent
POST to a PATCH route). Found by opening the screens on a full local copy of the product with real rows in it.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from routers import relationships as rel

FIRM = "f0000000-0000-4000-8000-000000000001"
ITS_CLIENTS = {FIRM: ["c1", "c2"]}
PARTNER = {"firm_id": FIRM, "id": "u1", "auth_user_id": "a1", "role": "Partner", "email": "p@example.com"}
REPO = Path(__file__).resolve().parents[3]


def _db():
    from tests.e2e_harness import FakeDB
    db = FakeDB()
    db.seed("clients", {"id": "c1", "firm_id": FIRM, "client_name": "Anand Textiles"})
    db.seed("clients", {"id": "c2", "firm_id": FIRM, "client_name": "Rathod Logistics"})
    db.seed("entities", {"id": "e1", "firm_id": FIRM, "full_name": "Ashok Anand"})
    db.seed("entities", {"id": "e9", "firm_id": "another-firm", "full_name": "Not theirs"})
    for n, (reviewed, confirmed) in enumerate([(False, None), (True, True), (True, False)], 1):
        db.seed("cross_client_matches", {"id": f"m{n}", "firm_id": FIRM, "entity_id": "e1", "client_id_a": "c1", "client_id_b": "c2", "match_type": "pan",
                                         "match_value": "AJNPA4417L", "reviewed": reviewed, "is_confirmed": confirmed, "created_at": f"2026-12-0{n}T00:00:00+00:00"})
    return db


@pytest.fixture()
def db(monkeypatch):
    d = _db()
    monkeypatch.setattr(rel, "_db", lambda: d)
    monkeypatch.setattr(rel, "privileged_for", lambda _db: d)
    return d


def _listed(**asked):
    return rel.list_cross_client_matches(**{"entity_id": None, "reviewed": None, "every": False, "current_user": PARTNER, **asked})["data"]


def test_a_match_names_the_person_both_clients_and_what_was_decided(db):
    got = {m["id"]: m for m in _listed(every=True)}
    assert {k: (m["entity_name"], m["client_a_name"], m["client_b_name"], m["status"]) for k, m in got.items()} == {
        "m1": ("Ashok Anand", "Anand Textiles", "Rathod Logistics", "pending"),
        "m2": ("Ashok Anand", "Anand Textiles", "Rathod Logistics", "confirmed"),
        "m3": ("Ashok Anand", "Anand Textiles", "Rathod Logistics", "rejected")}


def test_without_every_the_list_is_what_is_still_to_review(db):
    assert [m["id"] for m in _listed()] == ["m1"]
    assert {m["id"] for m in _listed(reviewed=True)} == {"m2", "m3"}
    assert len(_listed(entity_id="e1")) == 3, "a person's own page shows every match they are in"


def test_a_name_that_is_not_the_firms_is_none_and_not_shown(db):
    db.seed("cross_client_matches", {"id": "m4", "firm_id": FIRM, "entity_id": "e9", "client_id_a": "c1", "client_id_b": "c2", "match_type": "pan", "match_value": "X",
                                     "reviewed": False, "is_confirmed": None, "created_at": "2026-12-09T00:00:00+00:00"})
    assert next(m for m in _listed() if m["id"] == "m4")["entity_name"] is None


def test_an_answer_comes_back_described(db):
    got = rel.review_cross_client_match(match_id="m1", data=rel.CrossMatchReviewIn(is_confirmed=False), current_user=PARTNER)["data"]
    assert (got["status"], got["client_b_name"]) == ("rejected", "Rathod Logistics")


# ── every request a screen writes a method on is one the server takes there ───────────────────────────────────────────────────────

_CALL = re.compile(r"[`\"'](?:\$\{API[A-Z_]*\})?(/api/[^`\"'\s]*)[`\"']\s*,\s*\{(?:[^{}]|\{[^{}]*\})*?method:\s*[\"'](\w+)[\"']")


def _asked(text: str):
    """(path, method) of each request whose path and method are both written out; a value put into the path is `X`."""
    for path, method in _CALL.findall(text):
        yield re.sub(r"\$\{[^}]*\}", "X", path).split("?")[0], method


def _screens():
    for folder in ("app", "components", "lib"):
        for f in sorted((REPO / "apps/web" / folder).rglob("*.ts*")):
            if ".test." not in f.name and "node_modules" not in f.parts:
                yield f


def test_a_method_a_screen_writes_is_one_the_route_takes():
    import main
    mounted = [(m, re.compile("^" + re.sub(r"\{[^}]+\}", "[^/]+", r.path) + "$")) for r in main.app.routes for m in getattr(r, "methods", None) or ()]
    asked, wrong = 0, []
    for f in _screens():
        for path, method in _asked(f.read_text(encoding="utf-8")):
            takes = {m for m, rx in mounted if rx.match(path)}
            if not takes:
                continue        # a path built from more than one piece; test_every_api_path_the_browser_calls_exists.py holds the paths
            asked += 1
            if method not in takes and not (path.endswith("XX") or path.endswith("/X")):
                wrong.append(f"{f.relative_to(REPO)}: {method} {path}, and the server takes {'/'.join(sorted(takes))}")
    assert asked > 300, "the scan no longer finds the requests"
    assert not wrong, "these can only answer 405, so the button does nothing:\n  " + "\n  ".join(wrong)


def test_the_scan_reads_the_request_it_was_written_for():
    text = "await apiFetch(\n  `/api/relationships/cross-client-matches/${id}/review`,\n  {\n    method: \"POST\",\n    body: JSON.stringify({ is_confirmed: confirmed }),\n  }\n);"
    assert list(_asked(text)) == [("/api/relationships/cross-client-matches/X/review", "POST")]


# ── a person's own page and the register name what they show ───────────────────────────────────────────────────────────────────────

def _with_links(db):
    db.seed("entities", {"id": "e2", "firm_id": FIRM, "full_name": "Gauri Gupta"})
    db.seed("entity_roles", {"id": "r1", "firm_id": FIRM, "entity_id": "e1", "client_id": "c1", "role": "Director", "ownership_percent": 40})
    db.seed("entity_roles", {"id": "r2", "firm_id": FIRM, "entity_id": "e1", "client_id": "c1", "role": "Shareholder", "ownership_percent": None})
    db.seed("entity_roles", {"id": "r3", "firm_id": FIRM, "entity_id": "e1", "client_id": "c2", "role": "Director", "ownership_percent": None})
    db.seed("entity_relationships", {"id": "l1", "firm_id": FIRM, "from_entity_id": "e1", "to_entity_id": "e2", "relationship_type": "Partner"})
    return db


def test_a_role_names_its_client_and_itself_and_a_link_names_whoever_is_at_the_other_end(db):
    _with_links(db)
    page = rel.get_entity(entity_id="e1", current_user=PARTNER)["data"]
    assert [(r["client_name"], r["role_type"], r["ownership_percent"]) for r in page["roles"]] == [
        ("Anand Textiles", "Director", 40), ("Anand Textiles", "Shareholder", None), ("Rathod Logistics", "Director", None)]
    assert [(x["related_entity_id"], x["related_entity_name"]) for x in page["relationships"]] == [("e2", "Gauri Gupta")]
    other_side = rel.get_entity(entity_id="e2", current_user=PARTNER)["data"]["relationships"]
    assert [(x["related_entity_id"], x["related_entity_name"]) for x in other_side] == [("e1", "Ashok Anand")]


def test_the_register_counts_roles_and_the_clients_they_are_at(db):
    _with_links(db)
    listed = rel.list_entities(entity_type=None, search=None, limit=50, offset=0, current_user=PARTNER)["data"]["entities"]
    assert {e["full_name"]: (e["roles_count"], e["linked_clients_count"]) for e in listed} == {"Ashok Anand": (3, 2), "Gauri Gupta": (0, 0)}


def test_somebody_just_added_is_on_nothing_and_the_register_is_told_so(db):
    """The screen puts the answer at the top of its register, whose two counts were blank for the new name until the page was opened again."""
    added = rel.create_entity(rel.EntityIn(full_name="Meera Shah", entity_type="Individual"), current_user=PARTNER)["data"]
    assert (added["full_name"], added["roles_count"], added["linked_clients_count"]) == ("Meera Shah", 0, 0)
    assert not {"roles_count", "linked_clients_count"} & set(next(e for e in db.rows("entities") if e["full_name"] == "Meera Shah"))
