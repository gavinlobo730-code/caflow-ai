"""POST-A-736, the sixth place: an appointment letter or a proof of identity is kept with an employee's record, where only the payroll tier reaches it.

THE FAULT. There was nowhere to keep one but the client's documents, which everyone who works on the client reads.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import routers.employee_papers as door
import services.employee_papers_service as svc
from core.permissions import PERMISSIONS, route_change_actions
from core.storage_door import FolderStorage
from domain.payroll import employee_papers as papers
from tests.e2e_harness import FakeDB

API = Path(__file__).resolve().parents[1]
FIRM, OTHER = "00000000-0000-4000-8000-000000000001", "00000000-0000-4000-8000-000000000002"
CLIENT, UNREACHED = "11111111-2222-3333-4444-555555555555", "99999999-2222-3333-4444-555555555555"
RAVI, FAR, THEIRS = "aaaaaaaa-0000-4000-8000-000000000001", "aaaaaaaa-0000-4000-8000-000000000002", "aaaaaaaa-0000-4000-8000-000000000003"
PDF = b"%PDF-1.4\n%a letter\n"


class Bucket:
    """Storage as the door calls it, holding what was stored."""
    def __init__(self):
        self.files, self.refuses = {}, False

    def upload(self, path, file, file_options):
        self.files[path] = file

    def remove(self, paths):
        if self.refuses:
            raise RuntimeError("storage is away")
        return [self.files.pop(p, None) for p in paths]

    def create_signed_url(self, path, expires_in):
        assert path in self.files
        return {"signedURL": f"https://store.example.com/{path}?token=t&for={expires_in}"}


@pytest.fixture
def world(monkeypatch, dev_header_auth):
    from main import app
    db, bucket = FakeDB(), Bucket()
    for i, firm, client in ((RAVI, FIRM, CLIENT), (FAR, FIRM, UNREACHED), (THEIRS, OTHER, CLIENT)):
        db.seed("payroll_employees", {"id": i, "firm_id": firm, "client_id": client, "name": "Ravi", "status": "active", "attachments": [], "attachments_changed_at": None})
    monkeypatch.setattr(door, "_db", lambda: db)
    monkeypatch.setattr(svc.db_provider, "privileged_for", lambda _db: db)
    monkeypatch.setattr(svc, "can_access_client", lambda user, client: client != UNREACHED)
    monkeypatch.setattr(FolderStorage, "_store", lambda self: bucket)
    audit, reads = [], []
    monkeypatch.setattr(svc, "log_event", lambda *a, **k: audit.append((a, k)))
    monkeypatch.setattr(door.personal_data_access, "record", lambda user, **k: reads.append(k))
    return type("W", (), {"db": db, "bucket": bucket, "client": TestClient(app, raise_server_exceptions=False), "audit": audit, "reads": reads})


def _h(role="Partner"):
    return {"X-User-Role": role, "X-Firm-Id": FIRM, "X-User-Id": f"{role}-1"}


def _url(employee=RAVI, tail=""):
    return f"/api/payroll/employee-papers/{employee}{tail}"


def _add(world, *, employee=RAVI, kind="identity_proof", name="", file=("Ravi PAN card.pdf", PDF, "application/pdf"), role="Partner"):
    return world.client.post(_url(employee), data={"kind": kind, "name": name}, files={"file": file}, headers=_h(role))


def _row(world, employee=RAVI):
    return next(r for r in world.db.rows("payroll_employees") if r["id"] == employee)


def test_a_paper_is_kept_in_the_employees_own_folder_opened_by_a_short_link_and_taken_off_with_its_file(world):
    assert world.client.get(_url(), headers=_h()).json()["data"]["papers"] == []
    kept = _add(world, name="PAN card")
    assert kept.status_code == 200, kept.text
    paper = kept.json()["data"]["papers"][0]
    assert (paper["kind_words"], paper["name"], paper["size"]) == ("Proof of identity", "PAN card", len(PDF))
    path = _row(world)["attachments"][0]["path"]
    assert re.fullmatch(f"{FIRM}/{CLIENT}/employee-papers/{RAVI}/{paper['id']}_.+\\.pdf", path) and list(world.bucket.files) == [path]
    assert "path" not in paper and path not in kept.text, "the key of the stored file left the server"

    link = world.client.get(_url(tail=f"/{paper['id']}/download-url"), headers=_h()).json()["data"]["download_url"]
    assert link.endswith("for=300")
    gone = world.client.post(_url(tail=f"/{paper['id']}/remove"), headers=_h())
    assert gone.json()["data"]["papers"] == [] and world.bucket.files == {} and _row(world)["attachments"] == []
    assert world.client.post(_url(tail=f"/{paper['id']}/remove"), headers=_h()).status_code == 200, "one already gone is what was asked for"


def test_it_is_not_a_document_of_the_client(world):
    """The one store everybody on the client reads must not learn of it."""
    _add(world)
    assert world.db.rows("client_documents") == []
    for module in ("services/employee_papers_service.py", "routers/employee_papers.py"):
        code = (API / module).read_text(encoding="utf-8")
        assert ".table(\"client_documents\")" not in code and "named_row_ownership.client_document" not in code


def test_only_the_payroll_tier_reaches_them_and_a_change_needs_its_write():
    for role in PERMISSIONS:
        may_read, may_write = "read" in PERMISSIONS[role].get("payroll", ()), "write" in PERMISSIONS[role].get("payroll", ())
        if getattr(role, "value", role) == "Executive":
            assert not may_read and not may_write
    from fastapi.routing import APIRoute
    for r in door.router.routes:
        assert isinstance(r, APIRoute)
        assert bool(route_change_actions(r)) is ("GET" not in r.methods), r.path


def test_an_executive_is_refused_at_every_door(world):
    paper = _add(world).json()["data"]["papers"][0]["id"]
    for verb, tail in (("GET", ""), ("GET", f"/{paper}/download-url"), ("POST", f"/{paper}/remove")):
        assert world.client.request(verb, _url(tail=tail), headers=_h("Executive")).status_code == 403
    assert _add(world, role="Executive").status_code == 403
    assert len(world.bucket.files) == 1


def test_an_employee_who_is_not_theirs_reads_as_one_who_is_not_there(world):
    for employee in (FAR, THEIRS, "aaaaaaaa-0000-4000-8000-000000000009"):
        for res in (world.client.get(_url(employee), headers=_h()), _add(world, employee=employee), world.client.get(_url(employee, "/x/download-url"), headers=_h()),
                    world.client.post(_url(employee, "/x/remove"), headers=_h())):
            assert res.status_code == 404 and res.json()["detail"] == svc.MISSING
    assert world.bucket.files == {}


def test_opening_one_and_seeing_the_list_are_each_recorded_and_no_name_reaches_the_log(world):
    paper = _add(world, name="Ravi Kumar PAN").json()["data"]["papers"][0]
    world.client.get(_url(), headers=_h())
    world.client.get(_url(tail=f"/{paper['id']}/download-url"), headers=_h())
    assert [(r["kind"], r["record_id"], r["client_id"]) for r in world.reads] == [("payroll", RAVI, CLIENT)] * 2
    assert "a paper kept with an employee: proof of identity" == world.reads[1]["what"]
    world.client.post(_url(tail=f"/{paper['id']}/remove"), headers=_h())
    assert [k["metadata"]["source"] for _a, k in world.audit] == ["employee_paper_added", "employee_paper_removed"]
    assert "Ravi" not in str(world.audit) and "Ravi" not in str(world.reads)


def test_a_file_whose_row_could_not_be_written_is_taken_out_again(world, monkeypatch):
    real = svc._save

    def moved_on(db, user, row, after, **k):
        _row(world)["attachments_changed_at"] = "2026-12-27T09:00:00+00:00"   # somebody else saved the employee since the list was read
        return real(db, user, row, after, **k)
    monkeypatch.setattr(svc, "_save", moved_on)
    res = _add(world)
    assert res.status_code == 409 and res.json()["detail"] == svc.CHANGED
    assert world.bucket.files == {} and _row(world)["attachments"] == [] and world.audit == []


def test_a_file_that_cannot_be_removed_keeps_its_entry(world):
    paper = _add(world).json()["data"]["papers"][0]["id"]
    world.bucket.refuses = True
    res = world.client.post(_url(tail=f"/{paper}/remove"), headers=_h())
    assert res.status_code == 502 and res.json()["detail"] == svc.NOT_REMOVED
    assert len(_row(world)["attachments"]) == 1, "the record forgot a file that is still stored"


def test_an_entry_that_names_another_employees_file_opens_nothing_and_removes_nothing(world):
    other = f"{FIRM}/{CLIENT}/employee-papers/{FAR}/x_pan.pdf"
    world.bucket.files[other] = PDF
    _row(world)["attachments"] = [{"id": "p-1", "kind": "other", "name": "x", "path": other}]
    assert world.client.get(_url(tail="/p-1/download-url"), headers=_h()).status_code == 404
    assert world.client.post(_url(tail="/p-1/remove"), headers=_h()).status_code == 200
    assert other in world.bucket.files and _row(world)["attachments"] == []


@pytest.mark.parametrize("change, status, words", [
    ({"kind": "passport"}, 422, "Say what this paper is"), ({"name": "../x"}, 422, "path"),
    ({"file": ("run.html", b"<script>", "text/html")}, 415, "cannot be uploaded here"),
    ({"file": ("letter.pdf", b"not a pdf", "application/pdf")}, 415, ""),
])
def test_what_cannot_be_kept_is_refused_in_words_and_stored_nowhere(world, change, status, words):
    res = _add(world, **change)
    assert res.status_code == status and words in res.json()["detail"], res.text
    assert world.bucket.files == {}


def test_twenty_is_the_most_and_an_unreadable_entry_is_not_lost(world):
    odd = {"name": "from before", "url": "https://a.in/x"}
    assert papers.stored([odd]) == [] and papers.without([odd, {"id": "p", "path": "x"}], "p") == [odd]
    _row(world)["attachments"] = [{"id": f"p-{i}", "path": f"{FIRM}/{CLIENT}/employee-papers/{RAVI}/{i}", "kind": "other", "name": "x"} for i in range(20)]
    res = _add(world)
    assert res.status_code == 422 and "at most 20" in res.json()["detail"] and world.bucket.files == {}


def test_the_employee_list_never_carries_where_a_paper_is_stored_and_an_employee_with_papers_is_not_deleted():
    import routers.payroll as payroll
    shown = payroll._with_full_month_gross({"id": RAVI, "basic_paise": 100, "attachments": [{"path": "a/b"}]})
    assert "attachments" not in shown
    code = (API / "routers/payroll.py").read_text(encoding="utf-8")
    body = code[code.index("def delete_employee("):]
    body = body[:body.index("\n@router")]
    assert body.index('emp.get("attachments")') < body.index(".delete()"), "the row goes while its papers stay in storage"
