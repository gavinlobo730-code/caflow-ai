"""The product's own database client over a real PostgREST and a real Postgres (POST-A-040).

WHY
    The in-memory double (`tests/e2e_harness.FakeDB`) answers as PostgREST does wherever somebody thought to make it, and the 180 or so files that run on
    a real Postgres speak SQL to it, not the client the product speaks. Between the two sits what production is made of and nothing ran: the filters as
    they travel in an address, a table embedded in another, the thousand rows a read stops at, row security under a signed-in token, and a function called
    with JSON. This is that, for a test: PostgREST in front of a database built from the migrations, behind the two things Supabase's gateway does, the
    `/rest/v1` prefix and the exchange of an API key for a role.

WHAT IT IS NOT
    Supabase. There is no Storage, no sign-in service and no pooler, and the version is the one pinned below, which is not known to be the one production
    runs (its answers carry the `Proxy-Status` header that came with version 13).

USE
    A test takes the fixture `rest` (a `Rest`): `rest.service()` is the client the server writes with, `rest.signed_in(auth_user_id)` one as a person, and
    `rest.sql(...)` seeds and looks. `HARNESS_POSTGREST` is the path of the program; the database job of CI sets it. Where Postgres is there and the
    program is not, the tests FAIL and do not skip, so that CI cannot stop running them without anybody seeing. `scripts/ci/fetch_postgrest.py` fetches it; set
    `HARNESS_POSTGREST=none` to leave these tests out on a computer that has a Postgres and no PostgREST.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import http.client
import json
import os
import re
import shutil
import socket
import subprocess
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Iterator, Optional
from urllib.parse import quote

import pytest

from scripts.ci.fetch_postgrest import VERSION

#: The rows one answer may hold: Supabase's own setting for this project, and the figure `core/db_paging` is written against.
MAX_ROWS = 1000
SECRET_KEY, PUBLIC_KEY = "sb_secret_harness", "sb_publishable_harness"
_JWT_SECRET = "a secret that is long enough for the tests and is nobody's"


def _token(**claims: Any) -> str:
    def part(value: bytes) -> str:
        return base64.urlsafe_b64encode(value).rstrip(b"=").decode()
    head = part(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    body = part(json.dumps({"exp": int(time.time()) + 3600, **claims}).encode())
    return f"{head}.{body}." + part(hmac.new(_JWT_SECRET.encode(), f"{head}.{body}".encode(), hashlib.sha256).digest())


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _gateway(port: int, upstream: int) -> ThreadingHTTPServer:
    """`/rest/v1/x` to PostgREST's `/x`. The secret key is the service role; the public key is whoever the bearer token says, or nobody."""
    service = _token(role="service_role")

    class Door(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *_: Any) -> None:
            return None

        def _pass(self) -> None:
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            headers = {k: v for k, v in self.headers.items() if k.lower() not in ("host", "apikey", "connection", "accept-encoding", "authorization")}
            key, bearer = self.headers.get("apikey"), self.headers.get("Authorization")
            if key == SECRET_KEY:
                headers["Authorization"] = f"Bearer {service}"
            elif key != PUBLIC_KEY:
                return self._answer(401, [], b'{"message":"No API key found in request"}')
            elif bearer:
                headers["Authorization"] = bearer
            if not self.path.startswith("/rest/v1/"):
                return self._answer(404, [], b'{"message":"no Route matched with those values"}')
            to = http.client.HTTPConnection("127.0.0.1", upstream, timeout=60)
            to.request(self.command, self.path[len("/rest/v1"):], body=body or None, headers=headers)
            said = to.getresponse()
            self._answer(said.status, said.getheaders(), said.read())
            to.close()

        def _answer(self, status: int, headers: list[tuple[str, str]], body: bytes) -> None:
            self.send_response(status)
            for k, v in headers:
                if k.lower() not in ("transfer-encoding", "content-length", "connection", "date", "server"):
                    self.send_header(k, v)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        do_GET = do_POST = do_PATCH = do_DELETE = do_PUT = do_HEAD = _pass

    return ThreadingHTTPServer(("127.0.0.1", port), Door)


class Rest:
    """One database, with PostgREST in front of it."""

    def __init__(self, dsn: str, url: str):
        self.dsn, self.url = dsn, url
        self._service: Any = None

    def sql(self, text: str) -> str:
        done = subprocess.run(["psql", self.dsn, "-X", "-q", "-t", "-A", "-v", "ON_ERROR_STOP=1"], input=text, capture_output=True, text=True)
        assert done.returncode == 0, done.stderr
        return done.stdout.strip()

    def service(self) -> Any:
        if self._service is None:
            from core import supabase_client
            self._service = supabase_client._force_http1(supabase_client._connect(self.url, SECRET_KEY))
        return self._service

    def signed_in(self, auth_user_id: str) -> Any:
        """A client carrying the public key and this person's token, as the server builds one for a request."""
        from core import supabase_client
        client = supabase_client._force_http1(supabase_client._connect(self.url, PUBLIC_KEY))
        client.postgrest.auth(_token(role="authenticated", sub=auth_user_id, aud="authenticated"))
        return client


def _program() -> str:
    said = os.environ.get("HARNESS_POSTGREST", "").strip()
    if said == "none":
        pytest.skip("HARNESS_POSTGREST=none: this computer has no PostgREST")
    path = said or shutil.which("postgrest") or ""
    assert path and os.access(path, os.X_OK), (
        f"these tests need PostgREST {VERSION}: run scripts/ci/fetch_postgrest.py and set HARNESS_POSTGREST to the path it prints, or to `none` to leave them out on this computer")
    return path


def _uri(admin: str, name: str) -> str:
    """The harness's `host=… user=…` words as an address, which is how PostgREST takes a database."""
    of = dict(re.findall(r"(\w+)=(\S+)", admin))
    who = quote(of.get("user", "postgres")) + (f":{quote(of['password'])}" if of.get("password") else "")
    return f"postgres://{who}@{of.get('host', '127.0.0.1')}:{of.get('port', '5432')}/{name}"


@pytest.fixture(scope="module")
def rest(pg_template: Any, request: pytest.FixtureRequest) -> Iterator[Rest]:
    """A database built from the migrations, with PostgREST in front of it, for the tests of one file. PostgREST reads the schema once, as it starts, so a
    file that wants a table of its own names the SQL in `BEFORE_POSTGREST`."""
    program, admin = _program(), os.environ["HARNESS_PG"].strip()
    name = f"rest_{uuid.uuid4().hex[:12]}"
    psql = lambda text: subprocess.run(["psql", f"{admin} dbname=postgres", "-X", "-q", "-c", text], capture_output=True, text=True)  # noqa: E731
    made = psql(f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";')
    assert made.returncode == 0, made.stderr
    before = getattr(request.module, "BEFORE_POSTGREST", "")
    if before:
        Rest(f"{admin} dbname={name}", "").sql(before)
    inner, outer = _free_port(), _free_port()
    server: Optional[subprocess.Popen] = None
    door: Optional[ThreadingHTTPServer] = None
    try:
        server = subprocess.Popen([program], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env={
            "PATH": os.environ.get("PATH", ""), "PGRST_DB_URI": _uri(admin, name), "PGRST_DB_SCHEMAS": "public", "PGRST_DB_ANON_ROLE": "anon",
            "PGRST_JWT_SECRET": _JWT_SECRET, "PGRST_DB_MAX_ROWS": str(MAX_ROWS), "PGRST_SERVER_HOST": "127.0.0.1", "PGRST_SERVER_PORT": str(inner),
            "PGRST_DB_POOL": "4", "PGRST_LOG_LEVEL": "crit", "PGRST_DB_CHANNEL_ENABLED": "false"})
        door = _gateway(outer, inner)
        threading.Thread(target=door.serve_forever, daemon=True).start()
        it = Rest(f"{admin} dbname={name}", f"http://127.0.0.1:{outer}")
        for _ in range(240):                                     # the schema of 350 tables is read first; it answers 503 until it has been
            assert server.poll() is None, f"PostgREST stopped: {server.stdout.read() if server.stdout else ''}"
            try:
                it.service().table("currencies").select("code").limit(1).execute()
                break
            except Exception:                                    # noqa: BLE001 - not up yet
                time.sleep(0.25)
        else:
            raise AssertionError("PostgREST did not answer in a minute")
        yield it
    finally:
        if door is not None:
            door.shutdown()
            door.server_close()
        if server is not None:
            server.kill()
            server.wait()
        psql(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')
