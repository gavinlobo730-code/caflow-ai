"""How the robot CA speaks to the product: it stops at the first refusal, retries a read and never a write, and prints no secret
(POST-A-648, `scripts/robot_ca/api.py`).

A robot that walks past a refusal writes a hundred documents pointing at nothing; one that repeats a write it is not sure landed
makes the same invoice twice. So: any non-2xx, and any 2xx saying `success: false`, raises `Refused`, which stops the night; a GET
is retried while the server wakes; a write is retried only when the product makes it safe to (an `Idempotency-Key`), and only once.
"""
from __future__ import annotations

from datetime import date

import httpx
import pytest

from scripts.robot_ca import __main__ as night
from scripts.robot_ca.api import Api, Auth, Refused, id_of, rows

TOKEN = "eyJ.secret-token.sig"


class _Auth:
    def __init__(self):
        self.signed_in = 1

    def token(self):
        return TOKEN

    def forget(self):
        self.signed_in += 1


def _api(handler):
    http = httpx.Client(transport=httpx.MockTransport(handler))
    return Api("https://api.example.test", _Auth(), http, sleep=lambda s: None)


def test_a_refusal_in_either_shape_stops_the_robot_with_the_products_own_words():
    api = _api(lambda r: httpx.Response(422, json={"detail": "Invoice number already used"}))
    api.doing = "raising an invoice"
    with pytest.raises(Refused) as e:
        api.post("/api/sales-invoices/", {"client_id": "c"})
    assert "Invoice number already used" in str(e.value) and "raising an invoice" in str(e.value)
    api = _api(lambda r: httpx.Response(200, json={"success": False, "error": "Chart of accounts missing", "data": None}))
    with pytest.raises(Refused, match="Chart of accounts missing"):
        api.post("/api/sales-invoices/x/issue")


def test_a_read_is_retried_while_the_server_wakes():
    seen = []

    def handler(r):
        seen.append(r.method)
        return httpx.Response(503) if len(seen) < 3 else httpx.Response(200, json={"success": True, "data": [1]})
    assert _api(handler).get("/api/clients") == [1]
    assert seen == ["GET"] * 3


def test_a_write_is_never_repeated_after_a_failure_unless_the_product_makes_it_safe():
    seen = []

    def handler(r):
        seen.append(r.headers.get("Idempotency-Key"))
        return httpx.Response(503)
    with pytest.raises(Refused):
        _api(handler).post("/api/receipts/", {})
    assert seen == [None], "a write without a key is sent once"
    seen.clear()
    with pytest.raises(Refused):
        _api(handler).post("/api/sales-invoices/", {}, key="robot-ca:invoice:X")
    assert seen == ["robot-ca:invoice:X"] * 2, "a keyed write is sent twice, with the same key"


def test_an_expired_session_is_signed_in_again_once():
    calls = []

    def handler(r):
        calls.append(1)
        return httpx.Response(401) if len(calls) == 1 else httpx.Response(200, json={"success": True, "data": {"id": "a"}})
    api = _api(handler)
    assert api.post("/api/clients", {}) == {"id": "a"}
    assert api.auth.signed_in == 2
    api = _api(lambda r: httpx.Response(401, json={"detail": "expired"}))
    with pytest.raises(Refused):
        api.get("/api/clients")


def test_a_refusal_names_the_path_without_its_query_and_cuts_the_products_words_short():
    api = _api(lambda r: httpx.Response(400, json={"detail": "y" * 500}))
    with pytest.raises(Refused) as e:
        api.get("/api/clients?client_id=abc")
    assert len(e.value.said) == 300 and "client_id=abc" not in str(e.value) and TOKEN not in str(e.value)


def test_the_session_is_signed_in_again_before_it_runs_out(monkeypatch):
    from scripts import smoke_api
    signed = []
    monkeypatch.setattr(smoke_api, "sign_in", lambda *a: signed.append(1) or f"t{len(signed)}")
    now = [0.0]
    auth = Auth(httpx.Client(), "https://db.test", "anon", "a@b.test", "pw", None, clock=lambda: now[0])
    assert auth.token() == "t1" and auth.token() == "t1"
    now[0] = 46 * 60
    assert auth.token() == "t2"


def test_rows_and_ids_are_read_from_either_shape():
    assert rows([1, 2]) == [1, 2] and rows({"invoices": [3]}, "invoices") == [3] and rows(None) == []
    assert id_of({"id": "a"}) == "a" and id_of({"client": {"id": "b"}}) == "b"
    with pytest.raises(ValueError):
        id_of({"nothing": 1})


def test_with_no_secrets_the_night_is_skipped_and_says_so(monkeypatch, capsys):
    for k in night.NEEDED:
        monkeypatch.delenv(k, raising=False)
    assert night.main([]) == 0
    assert "skipped" in capsys.readouterr().out


def test_every_stage_exists_so_the_live_robot_works_to_yesterday_a_night_at_a_time():
    """It kept to October 2025 while its stages were built; with the year end in, the limit is the day given (yesterday in
    India) and the nights the catch-up takes."""
    assert night.WORKS_UP_TO is None
    assert night._range(None, date(2026, 12, 6), 45) == (date(2025, 10, 1), date(2025, 11, 14))
    assert night._range(date(2026, 11, 1), date(2026, 12, 6), 45) == (date(2026, 11, 1), date(2026, 12, 6))

def test_the_robot_needs_nothing_installed_but_an_http_client():
    """The nightly job installs httpx alone (.github/workflows/robot-ca.yml), so the robot may import nothing of the app's own
    dependencies: a new import of one would pass here in the full test environment and fail at night. A fresh interpreter
    imports the robot and lists what came with it."""
    import subprocess
    import sys
    from pathlib import Path
    api_dir = Path(__file__).resolve().parents[1]
    out = subprocess.run(
        [sys.executable, "-c", "import sys; import scripts.robot_ca.__main__; "
         "print(sorted({m.split('.')[0] for m in sys.modules}))"],
        cwd=api_dir, capture_output=True, text=True, check=True).stdout
    loaded = set(eval(out))  # noqa: S307 - our own subprocess's printed list
    heavy = {"fastapi", "pydantic", "starlette", "supabase", "postgrest", "reportlab", "openpyxl", "pandas", "jwt"}
    assert not loaded & heavy, sorted(loaded & heavy)


def test_a_payroll_release_that_names_gaps_prints_each_and_is_released_with_a_reason():
    """The product refuses a release with gaps outstanding until a reason is recorded. The robot prints every gap the
    product named, then releases with a reason that says so; a refusal of any other kind still stops it."""
    from scripts.robot_ca.api import Refused
    from scripts.robot_ca.payroll import Payroll
    from models.payroll import ReleaseIn
    said, sent = [], []

    class _Api:
        doing = ""
        def post(self, path, body=None):
            sent.append(body)
            if not body:
                raise Refused("POST", path, 409, "This run has 2 thing(s) it could not establish", self.doing,
                              {"message": "...", "gaps": ["Rahul: no attendance entered", "LWF is not modelled"]})
            return {"id": "r1", "status": "finalized"}
    p = Payroll(_Api(), say=said.append)
    assert p._finalise("2025-10", "r1") == {"id": "r1", "status": "finalized"}
    assert [m for m in said if "names a gap" in m] == [
        "robot: 2025-10's payroll names a gap: Rahul: no attendance entered",
        "robot: 2025-10's payroll names a gap: LWF is not modelled"]
    assert len(sent) == 2 and len(sent[1]["override_reason"]) >= 20
    ReleaseIn.model_validate(sent[1])

    class _Other(_Api):
        def post(self, path, body=None):
            raise Refused("POST", path, 409, "Run already finalized", self.doing, None)
    import pytest
    with pytest.raises(Refused):
        Payroll(_Other(), say=said.append)._finalise("2025-10", "r1")
