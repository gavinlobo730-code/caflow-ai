"""The whole product on one machine: a database built from every migration, PostgREST, a stand-in sign-in service, the real API, and a seeded firm.

WHY IT EXISTS (POST-A-036, POST-A-672)
    The nightly browser walk opens every client screen against a stub that answers every list with nothing, so a screen that breaks only when it
    has rows was never seen. A stub taught a row per list would be a hand-written copy of what the API says, true on the day it was written. This
    runs the API itself over a real database, as a signed-in member with row security on, and the rows are the demo firm's, written through the
    API's own doors by `scripts/seed_demo_firm.py`. The browser robot is tried here too, before it is let near the live site.

        cd apps/api && python3 -m scripts.local_stack --postgrest /path/to/postgrest --seed --ready-file /tmp/stack.json

    It needs a Postgres it may create a database in (HARNESS_PG, the tests' own variable) and the PostgREST program (one file from the project's
    release or its container image). It runs until it is stopped, and drops nothing but the database it names (`--db`, made afresh each time
    unless `--keep`). `--ready-file` is written when everything answers: the addresses, the member's sign-in and the seeded clients' ids.

A PRACTICE HAS MORE THAN A PARTNER IN IT (POST-A-447)
    `--team` adds a Manager, an Executive and a Reviewer, each assigned to the first two of the firm's clients and to no other, so a walk can see what each of
    them is shown and that nothing on it is about a client they do not have. They are written straight into the database: an invitation needs mail.

IT IS NOT A WAY TO RUN THE PRODUCT
    The sign-in service here knows the people written below, and signs its tokens with a key made when it starts. It speaks only the calls the
    browser and the two robots make (password sign-in, refresh, the authenticator challenge, sign out, the key set) and answers 501 to the rest, so
    nothing is taken for working that was not run. Files are kept in memory. Mail and AI are off: their keys are taken out of the environment.
"""
from __future__ import annotations

import argparse
import atexit
import base64
import http.client
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

API = Path(__file__).resolve().parents[1]
FACTOR = "10ca1000-0000-4000-8000-0000000000c1"
#: An older app on the same account, listed first, which takes no code made here: the live robot's account is like that, and the sign-in page then asks which app.
OTHER_FACTOR = "10ca1000-0000-4000-8000-0000000000c0"
#: role -> (the id the sign-in service knows the person by, their address, their name)
PEOPLE = {
    "Partner": ("10ca1000-0000-4000-8000-0000000000b1", "partner@local-stack.example.com", "Local Partner"),
    "Manager": ("10ca1000-0000-4000-8000-0000000000b2", "manager@local-stack.example.com", "Local Manager"),
    "Executive": ("10ca1000-0000-4000-8000-0000000000b3", "executive@local-stack.example.com", "Local Executive"),
    "Reviewer": ("10ca1000-0000-4000-8000-0000000000b4", "reviewer@local-stack.example.com", "Local Reviewer"),
}
AUTH_USER, EMAIL, _ = PEOPLE["Partner"]
PASSWORD = "local-stack-password"
BY_EMAIL = {email: who for who, email, _name in PEOPLE.values()}
BY_ID = {who: email for who, email, _name in PEOPLE.values()}
#: How many clients each member of the team is assigned to, from the first.
ASSIGNED = 2
#: A client no member of the team is assigned to: its name on a screen one of them opens is a leak.
NOT_THEIRS = "Malabar Unassigned Traders"
#: A made-up authenticator key (base32). It opens nothing but this process.
TOTP_SECRET = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"
HOP = {"connection", "keep-alive", "transfer-encoding", "te", "trailer", "upgrade", "proxy-authorization", "proxy-authenticate", "host", "content-length"}


class SignIn:
    """The members' sign-in, in the shape of the real service: ES256 tokens, an authenticator factor, and sessions that can be renewed."""

    def __init__(self, issuer: str):
        from cryptography.hazmat.primitives.asymmetric import ec
        self.key, self.issuer, self.refresh = ec.generate_private_key(ec.SECP256R1()), issuer, {}
        #: What each token it handed out says. Every token this service is asked about is its own, so it looks one up: `core.auth` is the one place a token is DECODED.
        self.issued: dict[str, dict] = {}

    def jwks(self) -> dict:
        def b64(n: int) -> str:
            return base64.urlsafe_b64encode(n.to_bytes(32, "big")).rstrip(b"=").decode()
        p = self.key.public_key().public_numbers()
        return {"keys": [{"kty": "EC", "crv": "P-256", "alg": "ES256", "use": "sig", "kid": "local-stack", "x": b64(p.x), "y": b64(p.y)}]}

    def user(self, who: str = AUTH_USER) -> dict:
        at = "2026-01-01T00:00:00Z"
        return {"id": who, "aud": "authenticated", "role": "authenticated", "email": BY_ID[who], "email_confirmed_at": at, "created_at": at,
                "updated_at": at, "app_metadata": {"provider": "email"}, "user_metadata": {}, "identities": [],
                "factors": [{"id": f, "factor_type": "totp", "status": "verified", "friendly_name": name, "created_at": at, "updated_at": at}
                            for f, name in ((OTHER_FACTOR, "Old phone"), (FACTOR, "Phone"))]}

    def token(self, role: str = "authenticated", **claims) -> str:
        import jwt
        now = int(time.time())
        body = {"iss": self.issuer, "iat": now, "exp": now + 6 * 3600, "role": role, **claims}
        return jwt.encode(body, self.key, algorithm="ES256", headers={"kid": "local-stack"})

    def session(self, session_id: str, amr: list[dict], who: str = AUTH_USER) -> dict:
        aal = "aal2" if any(m["method"] == "totp" for m in amr) else "aal1"
        token = self.token(sub=who, aud="authenticated", email=BY_ID[who], aal=aal, amr=amr, session_id=session_id, is_anonymous=False)
        self.issued[token] = {"session_id": session_id, "amr": amr, "sub": who}
        renew = uuid.uuid4().hex
        self.refresh[renew] = (session_id, amr, who)
        return {"access_token": token, "token_type": "bearer", "expires_in": 6 * 3600, "expires_at": int(time.time()) + 6 * 3600,
                "refresh_token": renew, "user": self.user(who)}

    def answer(self, method: str, path: str, query: dict, body: dict, bearer: str) -> tuple[int, dict]:
        from scripts.smoke_api import totp_code
        if path == "/.well-known/jwks.json":
            return 200, self.jwks()
        if path == "/token" and method == "POST":
            if query.get("grant_type") == ["refresh_token"]:
                held = self.refresh.pop(body.get("refresh_token", ""), None)
                return (200, self.session(*held)) if held else (400, {"error_code": "refresh_token_not_found", "msg": "Invalid Refresh Token"})
            who = BY_EMAIL.get(body.get("email"))
            if who and body.get("password") == PASSWORD:
                return 200, self.session(str(uuid.uuid4()), [{"method": "password", "timestamp": int(time.time())}], who)
            return 400, {"error_code": "invalid_credentials", "msg": "Invalid login credentials"}
        claims = self.issued.get(bearer)
        if claims is None:
            return 401, {"error_code": "bad_jwt", "msg": "invalid JWT"}
        if path == "/user" and method == "GET":
            return 200, self.user(claims["sub"])
        if path == "/logout":
            return 200, {}
        if path in (f"/factors/{FACTOR}/challenge", f"/factors/{OTHER_FACTOR}/challenge"):
            return 200, {"id": str(uuid.uuid4()), "type": "totp", "expires_at": int(time.time()) + 300}
        if path == f"/factors/{OTHER_FACTOR}/verify":
            return 422, {"error_code": "mfa_verification_failed", "msg": "Invalid TOTP code entered"}
        if path == f"/factors/{FACTOR}/verify":
            if body.get("code") not in {totp_code(TOTP_SECRET, time.time() + drift) for drift in (-30, 0, 30)}:
                return 422, {"error_code": "mfa_verification_failed", "msg": "Invalid TOTP code entered"}
            amr = [{"method": "totp", "timestamp": int(time.time())}, *[m for m in claims["amr"] if m["method"] != "totp"]]
            return 200, self.session(claims["session_id"], amr, claims["sub"])
        return 501, {"msg": f"the local stack's sign-in service does not do {method} {path}"}


class Gateway(BaseHTTPRequestHandler):
    """One address in the shape of a Supabase project: /auth/v1, /rest/v1 (passed to PostgREST) and /storage/v1 (kept in memory).

    `gateway` below makes the class a server serves, with these three set."""
    protocol_version = "HTTP/1.1"
    rest_port: int
    sign_in: "SignIn"
    files: dict[str, tuple[str, bytes]]

    def log_message(self, *args):  # the API's own log is the one worth reading
        pass

    def _send(self, status: int, body, headers=()):
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        for k, v in headers or [("Content-Type", "application/json")]:
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(raw)

    def _any(self):
        url = urlsplit(self.path)
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if url.path.startswith("/auth/v1/"):
            return self._auth(url, raw)
        if url.path.startswith("/rest/v1"):
            return self._rest(url, raw)
        if url.path.startswith("/storage/v1/object/"):
            return self._file(unquote(url.path[len("/storage/v1/object/"):]), raw)
        return self._send(501, {"message": f"the local stack does not do {self.command} {url.path}"})

    def _auth(self, url, raw):
        try:
            body = json.loads(raw or b"{}")
        except ValueError:
            body = {}
        bearer = (self.headers.get("Authorization") or "").removeprefix("Bearer ").strip()
        return self._send(*self.sign_in.answer(self.command, url.path[len("/auth/v1"):], parse_qs(url.query), body, bearer))

    def _rest(self, url, raw):
        conn = http.client.HTTPConnection("127.0.0.1", self.rest_port, timeout=120)
        try:
            sent = {k: v for k, v in self.headers.items() if k.lower() not in HOP and k.lower() != "accept-encoding"}
            conn.request(self.command, (url.path[len("/rest/v1"):] or "/") + (f"?{url.query}" if url.query else ""), raw or None, sent)
            r = conn.getresponse()
            body = r.read()
            self._send(r.status, body, [(k, v) for k, v in r.getheaders() if k.lower() not in HOP])
        finally:
            conn.close()

    def _file(self, path: str, raw: bytes):
        verb, _, rest = path.partition("/")
        if verb == "sign" and self.command == "POST":
            return self._send(200, {"signedURL": f"/object/public/{rest}"})
        name = rest if verb in ("public", "authenticated", "sign", "upload") else path
        if self.command in ("POST", "PUT"):
            self.files[name] = (self.headers.get("Content-Type") or "application/octet-stream", raw)
            return self._send(200, {"Key": name, "Id": str(uuid.uuid4())})
        if self.command == "DELETE":
            names = [f"{path}/{p}" for p in json.loads(raw or b"{}").get("prefixes", [])] or [name]
            return self._send(200, [{} for n in names if self.files.pop(n, None)])
        if name not in self.files:
            return self._send(404, {"error": "not_found", "message": "Object not found"})
        return self._send(200, self.files[name][1], [("Content-Type", self.files[name][0])])

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_HEAD = _any


def gateway(port: int, rest_port: int, sign_in: SignIn) -> ThreadingHTTPServer:
    """The stand-in Supabase address, serving on a thread of its own."""
    server = ThreadingHTTPServer(("127.0.0.1", port), type("LocalGateway", (Gateway,), {"rest_port": rest_port, "sign_in": sign_in, "files": {}}))
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def _psql(dsn: str, sql: str) -> str:
    r = subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-tA", "-f", "-"], input=sql, capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(f"local stack: the database refused: {r.stderr.strip()[:800]}")
    return r.stdout.strip()


def _tables_only_production_has() -> str:
    """The four tables the API calls that a database built from the migrations alone does not get: production has them, and the early migration that creates each
    stops before it does on a database built from scratch (POST-B-307). Without them the API reports itself unhealthy, and rightly. Each is made by its own
    migration's words, read by a signed-in member of the firm and written by the server alone, as in production."""
    out = []
    for table in ("assignment_rules", "ai_memory_triggers", "pattern_anomalies", "year_end_reports"):
        found = [m[0] for f in sorted((API / "migrations").glob("*.sql")) if (m := re.search(
            rf"CREATE TABLE (?:IF NOT EXISTS )?(?:public\.)?{table}\s*\(.*?^\);", f.read_text(encoding="utf-8"), re.S | re.M | re.I))]
        if not found:
            raise SystemExit(f"local stack: no migration creates {table} any more; take it off this list")
        out.append(re.sub(r"^CREATE TABLE (IF NOT EXISTS )?", "CREATE TABLE IF NOT EXISTS ", found[0], flags=re.I)
                   + f"\nALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY; REVOKE ALL ON public.{table} FROM anon, authenticated; "
                     f"GRANT ALL ON public.{table} TO service_role; GRANT SELECT ON public.{table} TO authenticated; "
                     f"CREATE POLICY local_stack_firm_reads ON public.{table} FOR SELECT TO authenticated USING (firm_id::text = public.get_my_firm_id()::text);")
    return "\n".join(out)


def build_database(admin: str, name: str) -> None:
    """The database, from every migration, the way the tests build theirs."""
    _psql(f"{admin} dbname=postgres", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')
    _psql(f"{admin} dbname=postgres", f'CREATE DATABASE "{name}";')
    subprocess.run([sys.executable, str(API / "scripts" / "db" / "apply_migrations.py"), "--dsn", f"{admin} dbname={name}", "--with-compat",
                    "--only-schema", "--continue-on-error", "--json"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=API, check=False)
    _psql(f"{admin} dbname={name}", _tables_only_production_has())
    _psql(f"{admin} dbname={name}", f"INSERT INTO auth.users (id, email) VALUES ('{AUTH_USER}', '{EMAIL}');")


def _open_the_practice(api_port: int, token: str) -> None:
    """The firm, by the sign-up wizard's own two requests, so it has the chart, the practice client and everything else a new firm gets."""
    for path, body in (("/api/onboarding/firm", {"firm_name": "Local Stack and Co", "firm_email": EMAIL, "partner_name": "Local Partner",
                                                 "pan": "AAAFL1234K", "state": "Maharashtra", "entity_type": "Partnership"}),
                       ("/api/onboarding/seed-coa", {})):
        c = http.client.HTTPConnection("127.0.0.1", api_port, timeout=120)
        c.request("POST", path, json.dumps(body), {"Content-Type": "application/json", "Authorization": f"Bearer {token}"})
        r = c.getresponse()
        said = r.read().decode()
        if r.status >= 300 or not json.loads(said).get("success"):
            raise SystemExit(f"local stack: {path} answered {r.status}: {said[:400]}")


#: The record a screen's address names, by the name of the segment in apps/web/app: one of the client's own, a draft where there is one, since that is what
#: an edit screen opens for. A reversal is never the journal chosen.
RECORDS = {
    "entryId": "journal_entries t WHERE t.client_id = c.id AND t.source_type = 'manual' ORDER BY (t.status = 'draft') DESC, t.created_at",
    "invoiceId": "client_sales_invoices t WHERE t.client_id = c.id ORDER BY (t.status = 'draft') DESC, t.created_at",
    "cnId": "credit_notes t WHERE t.client_id = c.id ORDER BY (t.status = 'draft') DESC, t.created_at",
    "sdnId": "sales_debit_notes t WHERE t.client_id = c.id ORDER BY (t.status = 'draft') DESC, t.created_at",
    "billId": "purchase_bills t WHERE t.client_id = c.id ORDER BY (t.status = 'draft') DESC, t.created_at",
    "dnId": "debit_notes t WHERE t.client_id = c.id ORDER BY (t.status = 'draft') DESC, t.created_at",
    "pcnId": "purchase_credit_notes t WHERE t.client_id = c.id ORDER BY (t.status = 'draft') DESC, t.created_at",
    "engagementId": "year_end_engagements t WHERE t.client_id = c.id ORDER BY t.created_at",
    "entity_id": "entities t WHERE t.firm_id = c.firm_id ORDER BY t.created_at",
}


def _clients(dsn: str) -> list[dict]:
    """Each client with a record of each kind it has: what a browser needs to open a screen that is about one record."""
    found = ", ".join(f"'{segment}', (SELECT t.id FROM {source} LIMIT 1)" for segment, source in RECORDS.items())
    return json.loads(_psql(dsn, f"""SELECT COALESCE(json_agg(json_build_object('id', c.id, 'name', c.client_name,
        'records', json_strip_nulls(json_build_object({found}))) ORDER BY c.created_at), '[]') FROM clients c WHERE NOT COALESCE(c.is_internal, false);"""))


def _add_the_team(dsn: str) -> None:
    """A Manager, an Executive and a Reviewer of the firm, each assigned to its first clients and to no other. Again on a copy that has them changes nothing."""
    for role, (who, email, name) in PEOPLE.items():
        if role == "Partner":
            continue
        _psql(dsn, f"""
            INSERT INTO auth.users (id, email) VALUES ('{who}', '{email}') ON CONFLICT (id) DO NOTHING;
            INSERT INTO public.users (firm_id, auth_user_id, email, full_name, role, status)
                SELECT firm_id, '{who}', '{email}', '{name}', '{role}', 'active' FROM public.users WHERE auth_user_id = '{AUTH_USER}'
                   AND NOT EXISTS (SELECT 1 FROM public.users WHERE auth_user_id = '{who}');
            INSERT INTO public.user_client_assignments (user_id, client_id, firm_id)
                SELECT u.id, c.id, c.firm_id FROM public.users u
                  JOIN LATERAL (SELECT id, firm_id FROM public.clients WHERE firm_id = u.firm_id AND NOT COALESCE(is_internal, false)
                                 ORDER BY created_at LIMIT {ASSIGNED}) c ON true
                 WHERE u.auth_user_id = '{who}'
                   AND NOT EXISTS (SELECT 1 FROM public.user_client_assignments a WHERE a.user_id = u.id AND a.client_id = c.id);""")


def _add_a_client_nobody_on_the_team_has(dsn: str) -> None:
    """One more client, which only the Partner may open, with an overdue return so that it is on the firm's lists: a walk as one of the team looks for its name
    on every screen. Again on a copy that has it changes nothing."""
    _psql(dsn, f"""
        INSERT INTO public.clients (firm_id, client_name, entity_type)
            SELECT firm_id, '{NOT_THEIRS}', 'Partnership' FROM public.users WHERE auth_user_id = '{AUTH_USER}'
               AND NOT EXISTS (SELECT 1 FROM public.clients WHERE client_name = '{NOT_THEIRS}');
        INSERT INTO public.compliance_records (firm_id, client_id, compliance_type, period_label, period_start, period_end, due_date)
            SELECT c.firm_id, c.id, 'GST', 'the month before last', CURRENT_DATE - 75, CURRENT_DATE - 46, CURRENT_DATE - 26 FROM public.clients c
             WHERE c.client_name = '{NOT_THEIRS}' AND NOT EXISTS (SELECT 1 FROM public.compliance_records r WHERE r.client_id = c.id);""")


def _company_of_the_week() -> str:
    """One company of the demo firm, the next in its list each week: writing all of them takes over an hour and one about ten minutes, and in as many weeks as
    there are companies each has been opened once."""
    from core.ist_clock import ist_today
    from domain.demo import fixture
    companies = [c.name for c in fixture.build("2025-26").clients]
    return companies[ist_today().toordinal() // 7 % len(companies)]


def _seed(api_port: int, token: str, only: str | None) -> bool:
    """Whether the firm was written whole. The seeder answers 2 when everything else was written and a return, an obligation or a health score was not: the copy is
    worth opening, and whoever opens it is told. Any other failure stops here."""
    done = subprocess.run([sys.executable, "scripts/seed_demo_firm.py", "--api-url", f"http://127.0.0.1:{api_port}", "--token", token, "--confirm",
                           *(["--only", only] if only else [])], cwd=API)
    if done.returncode not in (0, 2):
        raise SystemExit(f"local stack: the demo firm was not written (the seeder answered {done.returncode})")
    return done.returncode == 0


def _wait_for(port: int, path: str, what: str, proc: subprocess.Popen, seconds: int = 180) -> None:
    for _ in range(seconds * 2):
        if proc.poll() is not None:
            raise SystemExit(f"local stack: {what} stopped with code {proc.returncode}")
        try:
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            c.request("GET", path)
            if c.getresponse().status < 500:
                return
        except OSError:
            pass
        time.sleep(0.5)
    raise SystemExit(f"local stack: {what} did not answer in {seconds} seconds")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="local_stack")
    ap.add_argument("--postgrest", required=True, help="the PostgREST program")
    ap.add_argument("--admin", default=os.environ.get("HARNESS_PG"), help="a libpq address that may create a database (default: HARNESS_PG)")
    ap.add_argument("--db", default="local_stack")
    ap.add_argument("--port", type=int, default=4320, help="the stand-in Supabase address; PostgREST takes the next one")
    ap.add_argument("--api-port", type=int, default=4330)
    ap.add_argument("--keep", action="store_true", help="use the database as it stands")
    ap.add_argument("--seed", action="store_true", help="write the demo firm through the API")
    ap.add_argument("--team", action="store_true", help="add a Manager, an Executive and a Reviewer assigned to the first two clients")
    ap.add_argument("--one-company", action="store_true", help="of the demo firm, write one company: the next in its list each week")
    ap.add_argument("--ready-file", type=Path)
    a = ap.parse_args(argv)
    if not a.admin:
        ap.error("--admin or HARNESS_PG is needed")
    if not a.keep:
        build_database(a.admin, a.db)

    base = f"http://127.0.0.1:{a.port}"
    sign_in = SignIn(f"{base}/auth/v1")
    children: list[subprocess.Popen] = []

    # Whatever ends this, a refusal, a signal or the API stopping, takes the two programs it started with it.
    atexit.register(lambda: [c.terminate() for c in children])
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: sys.exit(0))

    # PostgREST as production runs it: signed in as nobody until a token says who, one thousand rows a request.
    parts = dict(p.split("=", 1) for p in a.admin.split() if "=" in p)
    uri = f"postgres://{parts.get('user', 'postgres')}:{parts.get('password', '')}@{parts.get('host', '127.0.0.1')}:{parts.get('port', '5432')}/{a.db}"
    children.append(subprocess.Popen([a.postgrest], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env={
        "PGRST_DB_URI": uri, "PGRST_DB_SCHEMAS": "public", "PGRST_DB_ANON_ROLE": "anon", "PGRST_DB_MAX_ROWS": "1000", "PGRST_DB_POOL": "20",
        "PGRST_JWT_SECRET": json.dumps(sign_in.jwks()), "PGRST_SERVER_HOST": "127.0.0.1", "PGRST_SERVER_PORT": str(a.port + 1)}))
    _wait_for(a.port + 1, "/", "PostgREST", children[-1])
    gateway(a.port, a.port + 1, sign_in)

    quiet = {k: v for k, v in os.environ.items() if k not in ("RESEND_API_KEY", "GROQ_API_KEY", "GEMINI_API_KEY", "SENTRY_DSN", "HARNESS_PG")}
    children.append(subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(a.api_port), "--log-level", "warning"], cwd=API,
        env={**quiet, "APP_ENV": "development", "SUPABASE_URL": base, "SUPABASE_ANON_KEY": sign_in.token("anon"),
             "SUPABASE_SERVICE_ROLE_KEY": sign_in.token("service_role"), "ENABLE_SCHEDULER": "false", "USE_USER_JWT": "true", "REQUIRE_MFA": "true",
             "ENABLE_FILING_SIMULATION": "true"}))
    _wait_for(a.api_port, "/health", "the API", children[-1])

    session = sign_in.session(str(uuid.uuid4()), [{"method": m, "timestamp": int(time.time())} for m in ("totp", "password")])
    if not a.keep:
        _open_the_practice(a.api_port, session["access_token"])
    seeded_whole = _seed(a.api_port, session["access_token"], _company_of_the_week() if a.one_company else None) if a.seed else True
    if a.team:
        _add_the_team(f"{a.admin} dbname={a.db}")
        _add_a_client_nobody_on_the_team_has(f"{a.admin} dbname={a.db}")
    clients = _clients(f"{a.admin} dbname={a.db}")
    signed_in = [{"method": m, "timestamp": int(time.time())} for m in ("totp", "password")]
    team = {role: {"email": email, "session": sign_in.session(str(uuid.uuid4()), signed_in, who), "clients": [c["id"] for c in clients[:ASSIGNED]]}
            for role, (who, email, _name) in PEOPLE.items() if role != "Partner"} if a.team else {}
    if a.ready_file:
        a.ready_file.write_text(json.dumps({
            "supabase_url": base, "anon_key": sign_in.token("anon"), "api_url": f"http://127.0.0.1:{a.api_port}", "email": EMAIL, "password": PASSWORD,
            "totp_secret": TOTP_SECRET, "session": session, "team": team, "clients": clients, "seeded_whole": seeded_whole}, indent=1), encoding="utf-8")
    print(f"local stack: ready. API {a.api_port}, project {base}, {len(clients)} clients", flush=True)
    children[-1].wait()
    return children[-1].returncode


if __name__ == "__main__":
    sys.exit(main())
