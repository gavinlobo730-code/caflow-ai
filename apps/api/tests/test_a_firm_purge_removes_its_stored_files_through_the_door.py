"""A purged firm's stored files are removed through the storage door, each under the folder its layout puts it in (POST-A-694).

`platform_purge_firm` names the firm's files (migration 817) and leaves them to the API, which removes them after the database purge
committed. What is held here:
  * each key is removed by the door bound to its own two-folder place, never the whole firm: a client's folder in the firm
    (`{firm}/{client}/...`), the firm's logo folder (`logos/{firm}/...`) and a client's shared reports
    (`shared_reports/{client}/...`), in batches of at most one hundred;
  * a key in none of those folders is not removed and is counted as left, because a guess at its folder could reach somebody else's;
  * a batch the storage service refuses is counted as left and logged, and nothing is reported as removed that was not;
  * the purge's answer carries the two counts and no list of keys, and a purge whose database step fails removes no file.
"""
from __future__ import annotations

import pytest

import routers.platform as platform

FIRM = "81700000-0000-0000-0000-00000000000a"
CLIENT = "81700000-0000-0000-0000-0000000000ca"


class _Doors:
    def __init__(self, refuse_bucket: str | None = None):
        self.calls: list[tuple[str, tuple, list]] = []
        self.refuse_bucket = refuse_bucket

    def __call__(self, bucket, *folder):
        doors = self

        class _Door:
            def remove(self, paths):
                paths = list(paths)
                if bucket == doors.refuse_bucket:
                    raise RuntimeError("storage refused")
                prefix = "/".join(folder) + "/"
                assert all(p.startswith(prefix) for p in paths), "a key was handed to a door that does not own it"
                doors.calls.append((bucket, folder, paths))
        return _Door()


@pytest.fixture
def doors(monkeypatch):
    import core.storage_door as storage_door
    d = _Doors()
    monkeypatch.setattr(storage_door, "storage_folder", d)
    return d


def _files(*pairs):
    return [{"bucket": b, "name": n} for b, n in pairs]


def test_each_key_goes_through_the_door_of_its_own_folder(doors):
    files = _files(("Documents", f"{FIRM}/{CLIENT}/bill.pdf"), ("year-end-exports", f"{FIRM}/{CLIENT}/2025-26/pack.pdf"),
                   ("firm-assets", f"logos/{FIRM}/logo.png"), ("shared-reports", f"shared_reports/{CLIENT}/r.pdf"))
    assert platform._remove_stored_files(FIRM, files) == (4, 0)
    assert sorted((b, f) for b, f, _ in doors.calls) == [
        ("Documents", (FIRM, CLIENT)), ("firm-assets", ("logos", FIRM)), ("shared-reports", ("shared_reports", CLIENT)),
        ("year-end-exports", (FIRM, CLIENT)),
    ]


def test_no_door_is_opened_on_the_whole_firm(doors):
    """A key straight under the firm's folder, with no client folder, fits no layout: left and counted, never a whole-firm door."""
    assert platform._remove_stored_files(FIRM, _files(("Documents", f"{FIRM}/loose.pdf"))) == (0, 1)
    assert doors.calls == []


def test_a_key_outside_the_known_folders_is_left_and_counted(doors):
    files = _files(("Documents", "someone-else/x.pdf"), ("Documents", f"{FIRM}/{CLIENT}/a.pdf"))
    assert platform._remove_stored_files(FIRM, files) == (1, 1)
    assert [p for _, _, ps in doors.calls for p in ps] == [f"{FIRM}/{CLIENT}/a.pdf"]


def test_keys_are_removed_a_hundred_at_a_time(doors):
    files = _files(*(("Documents", f"{FIRM}/{CLIENT}/{i}.pdf") for i in range(250)))
    assert platform._remove_stored_files(FIRM, files) == (250, 0)
    assert [len(ps) for _, _, ps in doors.calls] == [100, 100, 50]


def test_a_refused_batch_is_counted_as_left_and_not_as_removed(monkeypatch):
    import core.storage_door as storage_door
    d = _Doors(refuse_bucket="firm-assets")
    monkeypatch.setattr(storage_door, "storage_folder", d)
    files = _files(("Documents", f"{FIRM}/{CLIENT}/a.pdf"), ("firm-assets", f"logos/{FIRM}/logo.png"))
    assert platform._remove_stored_files(FIRM, files) == (1, 1)


class _Rpc:
    def __init__(self, data=None, fail=False):
        self.data, self.fail = data, fail

    def execute(self):
        if self.fail:
            raise RuntimeError("purge failed")
        return type("R", (), {"data": self.data})()


def _purge_world(monkeypatch, rpc):
    from tests.e2e_harness import FakeDB
    db = FakeDB()
    db.seed("firms", {"id": FIRM, "name": "Purged"})
    monkeypatch.setattr(db, "rpc", lambda name, args: rpc, raising=False)
    monkeypatch.setattr(platform, "_mark_closed_accounts", lambda db, firm_id: [])
    monkeypatch.setattr(platform, "_unmark_closed_accounts", lambda db, marked: None)
    monkeypatch.setattr(platform.platform_notice, "later", lambda *a, **k: None)
    return db


def test_the_purges_answer_carries_the_counts_and_no_keys(monkeypatch, doors):
    rpc = _Rpc({"done": True, "firm_id": FIRM, "clients_deleted": 1, "users_deleted": 1, "dependent_rows_deleted": 3,
                "files": _files(("Documents", f"{FIRM}/{CLIENT}/a.pdf"))})
    db = _purge_world(monkeypatch, rpc)
    out = platform._purge(db, FIRM, {"auth_user_id": "a", "email": "admin@t.in"}, "req-1")
    assert out["removed"]["files_removed"] == 1 and out["removed"]["files_not_removed"] == 0
    assert "files" not in out["removed"] and out["removed"]["dependent_rows_deleted"] == 3
    audit = db.rows("platform_audit")[-1]
    assert audit["metadata"]["files_removed"] == 1 and "files" not in audit["metadata"]


def test_a_purge_whose_database_step_fails_removes_no_file(monkeypatch, doors):
    db = _purge_world(monkeypatch, _Rpc(fail=True))
    with pytest.raises(platform.purge_requests.PurgeStopped):
        platform._purge(db, FIRM, {"auth_user_id": "a", "email": "admin@t.in"}, "req-1")
    assert doors.calls == []
