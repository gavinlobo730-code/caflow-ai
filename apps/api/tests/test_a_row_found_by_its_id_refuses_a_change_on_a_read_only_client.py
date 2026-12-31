"""A member a Partner has made read-only on a client is refused every change to it, however the route finds the client (POST-A-880).

WHAT WAS WRONG. The refusal stood in `assert_client_access` and in the router guard, and the guard sees only a client the REQUEST names. A
route that takes a row's id (`PATCH /api/customers/{customer_id}`) names none, and most of them ask the boolean `can_access_client` of the row
they loaded, so 116 changing handlers in 36 routers let the member through.

THE RULES UNDER TEST
    * `can_access_client`, asked while the caller is changing something, raises the 403 in words; a client that is not theirs is still
      False and never the 403, so the sentence tells nobody that a client they cannot reach exists.
    * Real routes that find their client from a row refuse the change and leave the row as it was; the look beside each still opens.
    * A bulk import or upload answers per row: the read-only client's rows say so, the others go in, and each client is asked about once.
    * A GET is a look whatever pair guards it: a working paper read under the pair that prepares it still opens.
    * A function that answers only "is this client theirs to REACH" is called by a named few, each of which asks about changing too.
    * No broad `except` in a router or a service turns the refusal into "please try again".
"""
from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import Annotated, Optional

import pytest
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query
from fastapi.testclient import TestClient

import core.authz as authz
import core.permissions as perms
from core.auth import get_current_user
from services.internal_client_service import require_client_access
from tests import stores
from tests import seams

API = Path(__file__).resolve().parents[1]
FIRM = "firm-ro"
CLIENT, OTHER = "00000000-0000-4000-8000-00000000c0a1", "00000000-0000-4000-8000-00000000c0a2"
ITS_CLIENTS = {FIRM: [CLIENT, OTHER]}
ITS_MEMBERS = {FIRM: ["exec-1"]}
EXEC = {"id": "exec-1", "auth_user_id": "a-exec", "firm_id": FIRM, "role": "Executive", "email": "e@ro.in"}
MANAGER = {**EXEC, "id": "mgr-1", "role": "Manager"}
CHANGING = {**EXEC, perms.ACTING_TO_CHANGE: "accounting:write"}


@pytest.fixture
def read_only(monkeypatch):
    """Read-only on CLIENT and nothing else (the database's answer, stood in for); returns the list of times it was asked."""
    asked = []

    def _ids(user):
        asked.append(user.get("id"))
        return set() if user.get("role") == "Partner" else {CLIENT}
    monkeypatch.setattr(authz, "read_only_client_ids", _ids)
    return asked


# ═══ the one check ═══════════════════════════════════════════════════════════════════════════════════════════════════════════════════

def test_the_boolean_check_raises_for_a_change_to_a_client_the_member_may_only_read(read_only):
    with pytest.raises(HTTPException) as e:
        authz.can_access_client(CHANGING, CLIENT)
    assert e.value.status_code == 403 and e.value.detail == authz.READ_ONLY_REFUSAL
    assert authz.can_access_client(EXEC, CLIENT) is True, "a look is never refused"
    assert authz.can_access_client(CHANGING, OTHER) is True and authz.can_access_client(CHANGING, None) is True


def test_a_client_that_is_not_theirs_is_false_and_never_the_sentence(read_only, monkeypatch):
    monkeypatch.setattr(authz, "can_reach_client", lambda user, cid: False)
    assert authz.can_access_client(CHANGING, CLIENT) is False
    with pytest.raises(HTTPException) as e:
        authz.assert_client_access(CHANGING, CLIENT, detail="Customer x not found")
    assert (e.value.status_code, e.value.detail) == (404, "Customer x not found")


def test_the_question_a_bulk_door_asks_of_each_row_is_asked_once_per_client(read_only, monkeypatch):
    monkeypatch.setattr(authz, "can_reach_client", lambda user, cid: cid != "gone")
    refusal = authz.row_refusals(CHANGING, not_reached="Client not found for this firm.")
    assert [refusal(c) for c in (CLIENT, OTHER, CLIENT, "gone", OTHER)] == [
        authz.READ_ONLY_REFUSAL, None, authz.READ_ONLY_REFUSAL, "Client not found for this firm.", None]
    assert len(read_only) == 2, "one question for each client the member reaches, however many rows name it"


# ═══ real routes that find the client from a row ═════════════════════════════════════════════════════════════════════════════════════

def _app(user: dict, *routers) -> TestClient:
    app = FastAPI()
    for r in routers:
        app.include_router(r, dependencies=[Depends(require_client_access)])
    app.dependency_overrides[get_current_user] = lambda: dict(user)
    return TestClient(app)


@pytest.fixture
def party_rows(monkeypatch):
    import routers.customers as C
    import routers.vendors as V
    row = {"firm_id": FIRM, "name": "Old Name", "is_active": True}
    stores.CUSTOMERS.hold([{**row, "id": "r-ro", "client_id": CLIENT}, {**row, "id": "r-full", "client_id": OTHER}])
    stores.VENDORS.hold([{**row, "id": "r-ro", "client_id": CLIENT}, {**row, "id": "r-full", "client_id": OTHER}])
    return {"customers": (C, stores.CUSTOMERS), "vendors": (V, stores.VENDORS)}


@pytest.mark.parametrize("kind", ["customers", "vendors"])
def test_editing_a_customer_or_supplier_of_a_read_only_client_is_refused_and_changes_nothing(kind, party_rows, read_only):
    module, rows = party_rows[kind]
    base = module.router.prefix
    c = _app(EXEC, module.router)
    refused = c.patch(f"{base}/r-ro", json={"name": "New Name"})
    assert refused.status_code == 403 and refused.json()["detail"] == authz.READ_ONLY_REFUSAL
    assert rows[0]["name"] == "Old Name"
    assert c.get(f"{base}/r-ro").status_code == 200, "the member still reads it"
    assert c.patch(f"{base}/r-full", json={"name": "New Name"}).status_code == 200 and rows[1]["name"] == "New Name"


@pytest.mark.parametrize("method, path, body", [("patch", "status", {"status": "closed"}), ("post", "approve", None)])
def test_a_notice_of_a_read_only_client_is_refused_in_words_and_not_as_a_failure_to_process(method, path, body, read_only, monkeypatch):
    import routers.document_intelligence_v2 as D
    stores.GOVERNMENT_NOTICES.hold({"n-1": {"id": "n-1", "firm_id": FIRM, "client_id": CLIENT, "status": "open"}})
    c = _app(EXEC, D.router)
    refused = getattr(c, method)(f"{D.router.prefix}/notices/n-1/{path}", **({"json": body} if body else {}))
    assert refused.status_code == 403 and refused.json()["detail"] == authz.READ_ONLY_REFUSAL
    kept = stores.GOVERNMENT_NOTICES["n-1"]
    assert kept["status"] == "open" and not kept.get("approved_at") and not kept.get("ca_approved")


def test_a_clients_knowledge_article_found_by_its_id_is_read_and_not_edited(read_only, monkeypatch):
    from services import knowledge_service as kb
    monkeypatch.setattr(kb, "is_internal_client", lambda cid, firm: False)
    monkeypatch.setattr(kb, "is_assigned", lambda firm, user, cid: True)
    kb._assert_client_access(MANAGER, CLIENT, write=False, hide_as="Article not found")
    with pytest.raises(HTTPException) as e:
        kb._assert_client_access({**MANAGER, perms.ACTING_TO_CHANGE: "knowledge:write"}, CLIENT, write=True, hide_as="Article not found")
    assert e.value.status_code == 403 and e.value.detail == authz.READ_ONLY_REFUSAL
    kb._assert_client_access({**MANAGER, perms.ACTING_TO_CHANGE: "knowledge:write"}, OTHER, write=True)


_PREPARES = perms.rbac("income_tax", "compute")


def test_a_paper_read_under_the_pair_that_prepares_it_still_opens_and_preparing_it_is_refused(read_only):
    """Fifteen or so papers (the section 32 blocks, GSTR-9 before it is saved, Part A off the books) are GETs under `compute` or `write`."""
    router = APIRouter()

    @router.get("/papers/{paper_id}")
    @router.head("/papers/{paper_id}")
    @router.post("/papers/{paper_id}")
    def paper(paper_id: str, client_id: Annotated[Optional[str], Query()] = None,
              current_user: dict = Depends(_PREPARES)):
        authz.assert_client_access(current_user, client_id or CLIENT)         # the paper's row names the client
        return {"ok": True}

    c = _app(EXEC, router)
    for named in ({}, {"client_id": CLIENT}):                                 # found by the row, and named in the address for the router guard
        assert c.get("/papers/p-1", params=named).status_code == 200 and c.head("/papers/p-1", params=named).status_code == 200
        refused = c.post("/papers/p-1", params=named)
        assert refused.status_code == 403 and refused.json()["detail"] == authz.READ_ONLY_REFUSAL


# ═══ the bulk doors ══════════════════════════════════════════════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("kind", ["customers", "vendors"])
def test_a_bulk_import_says_it_on_the_read_only_clients_rows_and_takes_the_rest(kind, party_rows, read_only, monkeypatch):
    module, rows = party_rows[kind]
    rows.clear()
    sent = [{"client_id": CLIENT, "name": "A Traders"}, {"client_id": OTHER, "name": "B Traders"}, {"client_id": CLIENT, "name": "C Traders"}]
    out = _app(EXEC, module.router).post(f"{module.router.prefix}/bulk", json={kind: sent})
    assert out.status_code == 200, out.text
    data = out.json()["data"]
    assert [(e["index"], e["error"]) for e in data["errors"]] == [(0, authz.READ_ONLY_REFUSAL), (2, authz.READ_ONLY_REFUSAL)]
    assert [r["name"] for r in rows] == ["B Traders"]


# ═══ the rules, over the source ══════════════════════════════════════════════════════════════════════════════════════════════════════

#: Who may ask a question that answers REACH alone, and why that is not the gap again. Anything else asks `can_access_client`.
ASKS_REACH_ONLY = {
    "routers/lifecycle.py": "linking a lead's signed letter to the client just made: a letter of another client is left alone and said, never a 404",
    "routers/gst_workspace.py": "the bulk GSTR-2B upload's own door, which hands the question on to the desk below",
    "services/gst_workspace/portal_credit.py": "the bulk GSTR-2B upload: each file's row says the member may only read the client",
    "services/knowledge_service.py": "the knowledge base's own role rules; it asks about changing after them",
    "services/trusted_rule_authority.py": "whether the person who trusted a bank rule still reaches the client; no request is being made",
    "services/consolidation/records.py": "a subsidiary named in its parent's group: the parent's record is changed, and its door asks that; the subsidiary's books are only read",
}
#: Those that change nothing of the client they ask about.
CHANGES_NOTHING_OF_IT = {"services/trusted_rule_authority.py", "services/consolidation/records.py"}
#: The words that ask about changing.
ASKS_CHANGE = re.compile(r"\b(change_refusal|assert_may_change_client|row_refusals)\b")


def _sources():
    for folder in ("routers", "services", "domain", "jobs"):
        for path in sorted((API / folder).rglob("*.py")):
            yield path.relative_to(API).as_posix(), seams.text(path)


def test_only_a_named_few_ask_whether_a_client_is_reached_without_asking_whether_it_may_be_changed():
    asks = {name: src for name, src in _sources() if re.search(r"\b(can_reach_client|is_client_assigned)\(", src)}
    assert set(asks) == set(ASKS_REACH_ONLY), "a new caller asks `can_access_client`, or says here how it asks about changing"
    for name, src in asks.items():
        if name not in CHANGES_NOTHING_OF_IT:
            assert ASKS_CHANGE.search(src), f"{name} asks whether the client is reached and never whether it may be changed"


def _swallowed(source: str) -> list[int]:
    """Lines where `can_access_client`, or a function of the same file that calls it, sits in a `try` whose broad handler would catch the
    403 before a handler that names HTTPException does."""
    tree = ast.parse(source)
    parent = {c: n for n in ast.walk(tree) for c in ast.iter_child_nodes(n)}

    def calls(node, names):
        return [n for n in ast.walk(node) if isinstance(n, ast.Call) and getattr(n.func, "id", None) in names]
    asks = {f.name for f in ast.walk(tree) if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)) and calls(f, {"can_access_client"})}
    lines = []
    for call in calls(tree, asks | {"can_access_client"}):
        child, node = call, parent.get(call)
        while node is not None and not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            if isinstance(node, ast.Try) and child in node.body:
                caught = [ast.unparse(h.type) if h.type else "Exception" for h in node.handlers]
                broad = next((i for i, c in enumerate(caught) if c in ("Exception", "BaseException")), None)
                named = next((i for i, c in enumerate(caught) if "HTTPException" in c), None)
                if broad is not None and (named is None or named > broad):
                    lines.append(call.lineno)
                    break
            child, node = node, parent.get(node)
    return lines


def test_no_broad_handler_turns_the_refusal_into_please_try_again():
    found = {f"{name}:{line}" for name, src in _sources() if "can_access_client" in src for line in _swallowed(src)}
    assert found == set(), "add `except HTTPException: raise` above the broad handler"


def test_the_scan_sees_the_shape_it_forbids_and_passes_the_one_it_asks_for():
    bad = "def g(u, r):\n    return can_access_client(u, r)\ndef h(u, r):\n    try:\n        g(u, r)\n    except Exception:\n        return None\n"
    assert _swallowed(bad) == [5]
    assert _swallowed(bad.replace("    except Exception:", "    except HTTPException:\n        raise\n    except Exception:")) == []
