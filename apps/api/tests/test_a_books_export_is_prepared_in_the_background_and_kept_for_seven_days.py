"""A books export is prepared in the background, for one client or the whole firm, and kept for seven days (POST-A-205, slice 5).

THE RULES HELD HERE
    * Asking queues one job with the tiers the person may read; a second while one is queued or running is refused in words.
    * The build stores the file under `{firm}/exports/{job}.zip`, records its size and SHA-256 and an expiry seven days on, and
      the build of one client is the synchronous export's own, given the stored tiers.
    * A whole-firm export holds each client's files under `clients/<name>-<id>/` with a firm manifest; a client its own build
      refused is named as left out, with the reason, and nothing of it is in the file.
    * A refused or failed build is marked failed in words, never left running.
    * A link exists only for a finished export whose seven days are not up.
    * The minute tick marks a job a vanished server left running as failed and removes a file whose seven days are up.
    * Only a Partner asks, lists or opens.
"""
from __future__ import annotations

import hashlib
import io
import zipfile
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException

from domain.reporting.export_document import ExportRefused
from services import client_books_export_service as books
from services import data_export_builders as builders
from jobs import data_export_job as runner
from services import data_export_job_service as jobs

FIRM = "firm-205"
ITS_ROWS = {"users": [{"id": "Partner-1", "firm_id": FIRM, "client_id": None}]}
USER = {"firm_id": FIRM, "id": "u-205", "auth_user_id": "a-205", "role": "Partner", "email": "p@f.test"}


class _Q:
    def __init__(self, db, table):
        self.db, self.table, self.filters, self.mode, self.payload, self.lim = db, table, [], "select", None, None

    def select(self, *_a, **_k): return self
    def eq(self, c, v): self.filters.append(("eq", c, v)); return self
    def lt(self, c, v): self.filters.append(("lt", c, v)); return self
    def in_(self, c, v): self.filters.append(("in", c, list(v))); return self
    def order(self, *_a, **_k): return self
    def limit(self, n): self.lim = n; return self
    def insert(self, row): self.mode, self.payload = "insert", row; return self
    def update(self, row): self.mode, self.payload = "update", row; return self

    def _match(self, r):
        for op, c, v in self.filters:
            if op == "eq" and r.get(c) != v:
                return False
            if op == "lt" and not (r.get(c) is not None and str(r.get(c)) < str(v)):
                return False
            if op == "in" and r.get(c) not in v:
                return False
        return True

    def execute(self):
        rows = self.db.tables.setdefault(self.table, [])
        if self.mode == "insert":
            if self.table == "data_export_jobs" and any(r["firm_id"] == self.payload["firm_id"] and r["status"] in ("queued", "running")
                                                        for r in rows):
                raise RuntimeError('duplicate key value violates unique constraint "uq_data_export_jobs_one_active_per_firm"')
            row = {"id": f"job-{len(rows) + 1}", "requested_at": datetime.now(timezone.utc).isoformat(), **self.payload}
            rows.append(row)
            return type("R", (), {"data": [dict(row)]})
        hit = [r for r in rows if self._match(r)]
        if self.mode == "update":
            for r in hit:
                r.update(self.payload)
            return type("R", (), {"data": [dict(r) for r in hit]})
        return type("R", (), {"data": [dict(r) for r in hit][: self.lim or None]})


class _DB:
    def __init__(self, **tables):
        self.tables = {k: list(v) for k, v in tables.items()}

    def table(self, name):
        return _Q(self, name)


class _Store:
    def __init__(self):
        self.files, self.removed = {}, []

    def upload(self, path, content, content_type, **_k):
        self.files[path] = content if isinstance(content, bytes) else content.read_bytes()
        return type("S", (), {"error": None})

    def create_signed_url(self, path, expires_in):
        return {"signedURL": f"https://storage.test/{path}?ttl={expires_in}"}

    def remove(self, paths):
        self.removed.extend(paths)
        for p in paths:
            self.files.pop(p, None)


def _zip(members: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return out.getvalue()


@pytest.fixture
def world(monkeypatch):
    db = _DB(clients=[{"id": "c-aaaaaaaa-1", "firm_id": FIRM, "client_name": "Acme Traders"},
                      {"id": "c-bbbbbbbb-2", "firm_id": FIRM, "client_name": "Big Ledger LLP"}],
             users=[{"id": "u-205", "firm_id": FIRM, "auth_user_id": "a-205"}], data_export_jobs=[])
    store = _Store()
    events = []
    built = []
    monkeypatch.setattr(jobs, "_folder", lambda firm_id: store)
    monkeypatch.setattr(jobs.audit_service, "log_event", lambda *a, **k: events.append((a, k)))
    monkeypatch.setattr(runner, "start_soon", lambda: None)

    def fake_build(db_, firm_id, client_id, *, exported_by=None, readable_tiers=None, deadline_seconds=None, **_k):
        assert _k["max_entries"] > books.MAX_JOURNAL_ENTRIES and _k["max_rows"] > books.MAX_ROWS
        built.append({"client_id": client_id, "tiers": readable_tiers, "deadline": deadline_seconds, "by": exported_by})
        if client_id == "c-bbbbbbbb-2":
            raise ExportRefused("This client has more than 25,000 journal entries, so its books are not read in one export.")
        return books.ExportResult(content=_zip({"manifest.json": b'{"files": [{"rows": 3}]}', "journal_entries.csv": b"id\n1\n"}),
                                  filename="books.zip", manifest={"files": [{"file": "journal_entries.csv", "rows": 3}]}, problems=[])
    monkeypatch.setattr(books, "build", fake_build)
    return type("W", (), {"db": db, "store": store, "events": events, "built": built})


def test_asking_queues_one_job_with_the_tiers_and_a_second_is_refused_in_words(world):
    job = jobs.request(world.db, USER, "c-aaaaaaaa-1", frozenset({"accounting", "gst"}))
    assert job["status"] == "queued" and job["scope"] == "client" and job["client_name"] == "Acme Traders"
    assert world.db.tables["data_export_jobs"][0]["readable_tiers"] == ["accounting", "gst"]
    with pytest.raises(HTTPException) as caught:
        jobs.request(world.db, USER, None, frozenset({"accounting"}))
    assert caught.value.status_code == 409 and "already being prepared" in caught.value.detail


def test_a_client_export_is_built_with_the_stored_tiers_stored_and_kept_for_seven_days(world):
    jobs.request(world.db, USER, "c-aaaaaaaa-1", frozenset({"accounting"}))
    assert runner.run_next(world.db) == "job-1"
    [row] = world.db.tables["data_export_jobs"]
    assert row["status"] == "done" and row["file_path"] == f"{FIRM}/exports/job-1.zip"
    content = world.store.files[row["file_path"]]
    assert row["file_sha256"] == hashlib.sha256(content).hexdigest() and row["file_bytes"] == len(content)
    kept = datetime.fromisoformat(row["expires_at"]) - datetime.fromisoformat(row["finished_at"])
    assert kept == timedelta(days=7)
    assert world.built == [{"client_id": "c-aaaaaaaa-1", "tiers": frozenset({"accounting"}),
                            "deadline": builders.DEADLINE_SECONDS, "by": "a-205"}]
    assert runner.run_next(world.db) is None                      # nothing else queued


def test_a_whole_firm_export_holds_each_clients_files_and_names_a_client_left_out(world):
    jobs.request(world.db, USER, None, frozenset({"accounting"}))
    runner.run_next(world.db)
    [row] = world.db.tables["data_export_jobs"]
    with zipfile.ZipFile(io.BytesIO(world.store.files[row["file_path"]])) as zf:
        names = set(zf.namelist())
        manifest = zf.read("manifest.json").decode()
    assert "clients/acme-traders-c-aaaaaa/journal_entries.csv" in names and "manifest.json" in names and "README.txt" in names
    assert not any(n.startswith("clients/big-ledger") for n in names)
    by_name = {c["client_name"]: c for c in row["summary"]["clients"]}
    assert by_name["Acme Traders"]["status"] == "written" and by_name["Acme Traders"]["rows"] == 3
    assert by_name["Big Ledger LLP"]["status"] == "left out" and "25,000 journal entries" in by_name["Big Ledger LLP"]["reason"]
    assert "Big Ledger LLP" in manifest


def test_a_refused_or_failed_build_is_marked_failed_in_words(world, monkeypatch):
    jobs.request(world.db, USER, "c-bbbbbbbb-2", frozenset({"accounting"}))
    runner.run_next(world.db)
    row = world.db.tables["data_export_jobs"][0]
    assert row["status"] == "failed" and "25,000 journal entries" in row["error"]
    monkeypatch.setattr(books, "build", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    jobs.request(world.db, USER, "c-aaaaaaaa-1", frozenset({"accounting"}))
    runner.run_next(world.db)
    row = world.db.tables["data_export_jobs"][1]
    assert row["status"] == "failed" and row["error"].startswith("The export failed while it was being prepared")
    assert [e[0][3] for e in world.events] == ["export_failed", "export_failed"]


def test_a_link_exists_only_for_a_finished_export_whose_days_are_not_up(world):
    jobs.request(world.db, USER, "c-aaaaaaaa-1", frozenset({"accounting"}))
    with pytest.raises(HTTPException) as caught:
        jobs.link(world.db, FIRM, "job-1")
    assert caught.value.detail == "This export has not started yet."
    runner.run_next(world.db)
    job, url = jobs.link(world.db, FIRM, "job-1")
    assert url == f"https://storage.test/{FIRM}/exports/job-1.zip?ttl={jobs.LINK_SECONDS}"
    world.db.tables["data_export_jobs"][0]["expires_at"] = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    with pytest.raises(HTTPException) as caught:
        jobs.link(world.db, FIRM, "job-1")
    assert "seven days are up" in caught.value.detail
    with pytest.raises(HTTPException) as caught:
        jobs.link(world.db, "another-firm", "job-1")
    assert caught.value.status_code == 404


def test_the_tick_fails_an_abandoned_job_and_removes_an_expired_file(world):
    old = (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat()
    past = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    world.store.files[f"{FIRM}/exports/job-2.zip"] = b"zip"
    world.db.tables["data_export_jobs"] = [
        {"id": "job-1", "firm_id": FIRM, "status": "running", "started_at": old},
        {"id": "job-2", "firm_id": FIRM, "status": "done", "file_path": f"{FIRM}/exports/job-2.zip", "expires_at": past},
    ]
    assert runner.tick(world.db) == {"abandoned": 1, "expired": 1}
    j1, j2 = world.db.tables["data_export_jobs"]
    assert j1["status"] == "failed" and "restarted" in j1["error"]
    assert j2["status"] == "expired" and j2["file_path"] is None and world.store.removed == [f"{FIRM}/exports/job-2.zip"]


@pytest.mark.parametrize("role, status", [("Partner", 200), ("Manager", 403), ("Executive", 403)])
def test_only_a_partner_asks_for_an_export(dev_header_auth, role, status):
    from fastapi.testclient import TestClient
    from main import app
    client = TestClient(app, raise_server_exceptions=False)
    h = {"X-User-Role": role, "X-Firm-Id": FIRM, "X-User-Id": f"{role}-1"}
    r = client.post("/api/data-export/jobs", json={}, headers=h)
    assert r.status_code == status, r.text
