"""The server runs on Supabase's older keys and on the publishable and secret keys that replace them (POST-A-893).

WHAT WAS WRONG
    Supabase deprecates the `anon` and `service_role` keys in early 2027. The library the server is locked to refuses a key that is not in
    the shape of a signed token, and sends the key it is given as a bearer token, which Supabase refuses for the new kind. So the day
    the old keys were switched off, or the day somebody pasted a new one into the server's settings, every request would have failed.

WHAT IS HELD, AGAINST A REAL SOCKET
    With either kind, PostgREST, Storage and the sign-in service's admin calls carry the key in `apikey`; an older key is also sent as the
    bearer token, as before, and a new one never is. A signed-in person's client carries the PERSON's token on PostgREST and Storage with
    either kind. A public key in the server's setting is refused in words rather than reading an empty database.

No key here is real. The new-style ones are put together at run time so that no scanner reads one in this file.
"""
from __future__ import annotations

import base64
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from core import readiness, supabase_keys
from core import security_posture
from core import supabase_client as sc


def _token(role: str) -> str:
    def part(d):
        return base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")
    return f"{part({'alg': 'HS256', 'typ': 'JWT'})}.{part({'role': role, 'iss': 'supabase'})}.c2lnbmF0dXJl"


SECRET, PUBLISHABLE = "sb_" + "secret_" + "a1" * 11 + "_12345678", "sb_" + "publishable_" + "b2" * 11 + "_12345678"
OLD_SERVER, OLD_PUBLIC = _token("service_role"), _token("anon")
PERSON = _token("authenticated")


@pytest.fixture
def server(monkeypatch):
    seen: list[tuple[str, dict]] = []

    class Handler(BaseHTTPRequestHandler):
        def _answer(self):
            seen.append((self.path, {k.lower(): v for k, v in self.headers.items()}))
            body = b"{}" if "/auth/" in self.path else b"[]"
            self.rfile.read(int(self.headers.get("content-length") or 0))
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        do_GET = do_POST = do_DELETE = _answer

        def log_message(self, *_args):
            """Quiet: the test reads `seen`."""

    httpd = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    monkeypatch.setenv("SUPABASE_URL", f"http://127.0.0.1:{httpd.server_port}")
    monkeypatch.setattr(sc, "_client", None)
    sc._user_clients.clear()
    yield seen
    sc._user_clients.clear()
    httpd.shutdown()
    httpd.server_close()


def _use_every_service(client) -> None:
    client.table("firms").select("id").execute()
    client.rpc("anything", {}).execute()
    client.storage.list_buckets()


@pytest.mark.parametrize("key, bearer", [(OLD_SERVER, f"Bearer {OLD_SERVER}"), (SECRET, None)])
def test_the_servers_own_client(server, monkeypatch, key, bearer):
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", key)
    client = sc.get_service_supabase()
    _use_every_service(client)
    client.auth.admin._request("GET", "admin/users/u1/factors", xform=lambda r: r)
    assert [p.split("?")[0] for p, _ in server] == ["/rest/v1/firms", "/rest/v1/rpc/anything", "/storage/v1/bucket", "/auth/v1/admin/users/u1/factors"]
    for path, headers in server:
        assert (headers["apikey"], headers.get("authorization")) == (key, bearer), path
        assert "not.a.key" not in json.dumps(headers), "the stand-in the library is built with left the process"


@pytest.mark.parametrize("key", [OLD_PUBLIC, PUBLISHABLE])
def test_a_signed_in_persons_client_carries_the_person(server, monkeypatch, key):
    monkeypatch.setenv("SUPABASE_ANON_KEY", key)
    _use_every_service(sc.get_user_supabase(PERSON))
    assert len(server) == 3
    for path, headers in server:
        assert (headers["apikey"], headers["authorization"]) == (key, f"Bearer {PERSON}"), path


@pytest.mark.parametrize("key, bearer", [(OLD_SERVER, f"Bearer {OLD_SERVER}"), (SECRET, None)])
def test_the_readiness_probe(server, monkeypatch, key, bearer):
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", key)
    assert readiness.check_now().ready
    assert (server[0][1]["apikey"], server[0][1].get("authorization")) == (key, bearer)


@pytest.mark.parametrize("key", [OLD_PUBLIC, PUBLISHABLE])
def test_a_public_key_in_the_servers_setting_is_refused_and_not_run_on(server, monkeypatch, key):
    """Row security answers a public key with nothing, and nothing would have been shown as if it were the books."""
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", key)
    with pytest.raises(RuntimeError, match="holds the PUBLIC key"):
        sc.get_service_supabase()
    assert server == []


@pytest.mark.parametrize("key, said", [(OLD_SERVER, True), (SECRET, True), (OLD_PUBLIC, False), (PUBLISHABLE, False), ("placeholder", False)])
def test_a_server_key_in_the_public_setting_is_said_at_boot(monkeypatch, key, said):
    for name, value in {"APP_ENV": "production", "SUPABASE_ANON_KEY": key}.items():
        monkeypatch.setenv(name, value)
    codes = {p["code"] for p in security_posture.validate_security_posture()["problems"]}
    assert ("anon_key_is_a_server_key" in codes) is said
    assert key not in json.dumps(security_posture.validate_security_posture()), "the answer names the setting and never the key"


def test_the_two_kinds_are_told_apart():
    assert [supabase_keys.reach_of(k) for k in (OLD_SERVER, SECRET, OLD_PUBLIC, PUBLISHABLE)] == ["server", "server", "public", "public"]
    assert [supabase_keys.reach_of(k) for k in ("", "placeholder", "a.b.c", "a.bm90IGpzb24.c", _token("authenticated"))] == [None] * 5
    assert supabase_keys.request_headers(SECRET) == {"apikey": SECRET}


def test_the_library_still_needs_the_help():
    """The day this fails, the locked library takes the new keys by itself and `_connect` may go."""
    from supabase import create_client
    with pytest.raises(Exception, match="Invalid API key"):
        create_client("https://example.supabase.co", SECRET)


def test_nothing_else_sends_a_key_of_the_projects_as_a_bearer_token():
    """The smoke run, the robot, the seeder and the administration site send the public key in `apikey` and a person's token as the bearer,
    which both kinds take. A new sender of `Bearer <key>` would work today and stop with the old keys."""
    root = Path(__file__).resolve().parents[3]
    files = [p for sub in ("apps/api/scripts", "apps/api/core", "apps/api/services", "apps/api/routers", "apps/platform-admin")
             for p in sorted((root / sub).rglob("*")) if p.suffix in (".py", ".js", ".mjs") and "node_modules" not in p.parts]
    assert len(files) > 100
    sent = [str(p.relative_to(root)) for p in files if p.name != "supabase_keys.py"
            and re.search(r"Bearer (?:\$?\{[^}]*(?:key|anon|service)[^}]*\})", p.read_text(encoding="utf-8"), re.I)]
    assert sent == ["apps/api/services/email_service.py"], "that one is the mail service's own key"
