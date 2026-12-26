"""The product's saves are timed every night in the robot CA's own company, and each has a target (POST-B-072, 26-12-2026).

THE GAP. The smoke check times seven reads and no save, because an invoice made to be timed would land in somebody's books. The robot already
saves real documents every night in a company that is nobody's.

THE RULES
    * What is timed is the request, from leaving to answered: not the robot's waits, and not the first answer of an expired session.
    * The file holds no path, no id and no amount: it is an artifact of a public repository.
    * A save that was refused is a reading that was not answered, and the file is written for a night that stopped.
    * Every timed save is a route of the app and one the robot sends; the document's table is the code's table.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import httpx
import pytest

import scripts.robot_ca.__main__ as night
from scripts import smoke_api, smoke_timings_report as report
from scripts.robot_ca import save_timings as st
from scripts.robot_ca.api import Api, Refused

REPO = Path(__file__).resolve().parents[3]


class _Auth:
    def token(self):
        return "t"

    def forget(self):
        pass


def _api(answers, seconds):
    """An Api whose server gives these statuses in turn, each taking its own number of seconds on a pretend clock."""
    now, queue = [0.0], list(zip(answers, seconds, strict=False))

    def handler(_request):
        status, took = queue.pop(0)
        now[0] += took
        if status is None:
            raise httpx.ConnectError("gone")
        return httpx.Response(status, json={"success": status < 300, "data": {"id": "x"}, "error": None if status < 300 else "no"})

    def sleep(s):
        now[0] += s
    return Api("https://api", _Auth(), httpx.Client(transport=httpx.MockTransport(handler)), pause_s=7, sleep=sleep, clock=lambda: now[0])


def test_a_save_is_timed_without_the_robots_own_waits():
    api = _api([200, 200], [1.25, 2.5])
    api.post("/api/sales-invoices/", {"a": 1})
    api.post("/api/sales-invoices/3f1c/issue", {})
    assert [(t["name"], t["elapsed_s"], t["target_s"], t["answered"]) for t in api.timings] == [
        ("save/invoice draft", 1.25, 3.0, True), ("save/invoice issue", 2.5, 5.0, True)]


def test_a_read_and_an_untimed_save_leave_nothing():
    api = _api([200, 200, 200], [1, 1, 1])
    api.get("/api/sales-invoices/", {"client_id": "C"})
    api.post("/api/customers/", {})
    api.patch("/api/sales-invoices/3f1c", {})
    assert api.timings == []


@pytest.mark.parametrize("status", [409, None])
def test_a_refused_save_is_a_reading_that_was_not_answered(status):
    api = _api([status], [0.5])
    with pytest.raises(Refused):
        api.post("/api/purchase-bills/9/receive", {})
    assert [(t["name"], t["answered"], t["status"]) for t in api.timings] == [("save/bill receive", False, status)]


def test_an_expired_session_is_not_a_slow_or_a_failed_save():
    api = _api([401, 200], [0.2, 1.0])
    api.post("/api/sales-invoices/", {})
    assert [(t["elapsed_s"], t["answered"]) for t in api.timings] == [(1.0, True)]


def test_the_file_is_written_for_a_night_that_stopped_and_holds_no_id(tmp_path, monkeypatch):
    kept = tmp_path / "timings" / "save-timings.json"

    def stops(books, *_a, **_k):
        books.api.timings.append(st.sample("POST", "/api/sales-invoices/a-client-row/issue", 4.0, 200))
        raise Refused("POST", "/api/x", 409, "no", "issuing")

    monkeypatch.setattr(night, "run_the_night", stops)
    monkeypatch.setattr(smoke_api, "wake", lambda *_a, **_k: (True, 0.5, "HTTP 200"))
    for name in night.NEEDED:
        monkeypatch.setenv(name, "https://secret.example")
    assert night.main(["--keep-timings", str(kept)]) == 1
    text = kept.read_text(encoding="utf-8")
    assert "a-client-row" not in text and "secret.example" not in text and "/api/" not in text
    runs, unreadable = report.load([tmp_path])
    assert unreadable == [] and [c["name"] for c in json.loads(text)["checks"]] == ["save/invoice issue"]
    shown = report.render(report.summarise(runs), "How long the saves took")
    assert shown.startswith("### How long the saves took, last 30 days") and "| save/invoice issue | 1 | 4.00 |" in shown


def test_every_timed_save_is_a_route_of_the_app_and_one_the_robot_sends():
    import main
    routes = {(m, re.sub(r"\{[^}]+\}", "X", r.path)) for r in main.app.routes for m in (getattr(r, "methods", None) or ())}
    robot = "\n".join(p.read_text(encoding="utf-8") for p in (REPO / "apps/api/scripts/robot_ca").glob("*.py") if p.name != "save_timings.py")
    sent = {re.sub(r"\{[^}]+\}", "X", path) for path in re.findall(r'\.post\(f?"(/api/[^"?]+)', robot)}
    for name, method, pattern, _target in st.SAVES:
        assert any(m == method and pattern.fullmatch(path) for m, path in routes), f"{name} is no route of the app"
        assert any(pattern.fullmatch(path) for path in sent), f"the robot never sends {name}"


def test_the_documents_table_is_the_codes_table():
    text = (REPO / "docs/operations/service-levels.md").read_text(encoding="utf-8")
    assert dict((n, float(t)) for n, t in re.findall(r"^\| `(save/[^`]+)` \| (\d+(?:\.\d+)?) \|$", text, re.M)) == {n: t for n, _m, _p, t in st.SAVES}


def test_the_nightly_run_keeps_the_timings_and_reads_only_its_own_kind_back():
    flow = (REPO / ".github/workflows/robot-ca.yml").read_text(encoding="utf-8")
    assert "--keep-timings timings/save-timings.json" in flow and "path: apps/api/timings/save-timings.json" in flow
    assert 'startswith(\\"save-timings-live-\\")' in flow and "name: save-timings-live-${{ github.run_id }}" in flow
    step = flow[flow.index("- name: Summarise the last 30 days of saves"):].split("- name: Hand the share")[0]
    assert "continue-on-error: true" in step and "if: always()" in step
