"""How the robot speaks to the live product: signed in as a member, every answer checked, nothing secret ever printed (POST-A-648).

SIGN-IN IS THE SIX-HOURLY ROBOT'S OWN. `scripts/smoke_api.py` already signs in with the password and steps up to the two-step
level with a code made from the robot's authenticator key (`sign_in`, `step_up`), and every staff route with a client's data asks
for that level. This module calls those two functions and adds what a long night needs: a session lasts an hour, so the robot
signs in again after FORTY-FIVE MINUTES, and once more if a request is answered 401.

WHAT COUNTS AS A REFUSAL. Anything that is not a 2xx, and a 2xx whose body says `success: false`, which is how this product answers
some refusals. Either raises `Refused` with the method, the path, the status, the product's own words and what the robot was doing,
and the robot stops there: the rule of POST-A-648 is to stop at the first failure and report it, never to walk past it.

WHAT IS RETRIED, AND WHAT NEVER IS. A read is retried three times when the server is waking or restarting (a network error, 502,
503 or 504), because the free plan sleeps. A WRITE IS NOT RETRIED after a network error or a 5xx: it may have landed, and the next
night's run finds what is already there before it writes (every step looks before it writes). The one exception is a write the
product itself makes safe to repeat: the four document creates that accept an `Idempotency-Key` get one built from the robot's own
key for the document, and are retried once with the same key.

NOTHING SECRET IS PRINTED. Not the password, the authenticator key, a code, a token or a response body that could echo them; a
refusal carries at most the first 300 characters of the product's own message.
"""
from __future__ import annotations

import time
from typing import Any, Optional

import httpx

from scripts import smoke_api
from scripts.robot_ca import save_timings

RESIGN_AFTER_S = 45 * 60
READ_RETRIES = 3
RETRY_WAIT_S = (5, 15, 45)
WAKING = {502, 503, 504}


class Refused(Exception):
    """The product refused a request, or did not answer one. The robot stops on it."""

    def __init__(self, method: str, path: str, status: Optional[int], said: str, doing: str, detail: Any = None):
        self.method, self.path, self.status, self.said, self.doing = method, path, status, said, doing
        # The refusal's own body where it is a structure (a payroll release names its gaps under "gaps"), for a caller
        # that can act on it; None otherwise.
        self.detail = detail
        where = f"HTTP {status}" if status is not None else "no answer"
        super().__init__(f"while {doing}: {method} {path.split('?', 1)[0]} -> {where}: {said}")


class Auth:
    """A member's session at the two-step level, signed in again before it runs out."""

    def __init__(self, http: httpx.Client, supabase_url: str, anon_key: str, email: str, password: str,
                 totp_secret: Optional[str], clock=time.monotonic):
        self.http, self.supabase_url, self.anon_key = http, supabase_url, anon_key
        self.email, self.password, self.totp_secret = email, password, totp_secret
        self.clock = clock
        self._token: Optional[str] = None
        self._at = 0.0

    def token(self) -> str:
        if self._token is None or self.clock() - self._at > RESIGN_AFTER_S:
            self._sign_in()
        return self._token or ""

    def forget(self) -> None:
        self._token = None

    def _sign_in(self) -> None:
        token = smoke_api.sign_in(self.supabase_url, self.anon_key, self.email, self.password)
        if self.totp_secret:
            token = smoke_api.step_up(self.http, self.supabase_url, self.anon_key, token, self.totp_secret)
        self._token, self._at = token, self.clock()


def _detail(r: httpx.Response) -> Any:
    """The refusal's `detail` where it is a structure, else None."""
    try:
        body = r.json()
    except ValueError:
        return None
    detail = body.get("detail") if isinstance(body, dict) else None
    return detail if isinstance(detail, dict) else None


def _said(r: httpx.Response) -> str:
    """The product's own words for a refusal, shortened, from either of its two shapes ({detail} or {error})."""
    try:
        body = r.json()
    except ValueError:
        return f"(no readable body, {len(r.content)} bytes)"
    if isinstance(body, dict):
        said = body.get("error") or body.get("detail") or body.get("message")
        if isinstance(said, dict):
            said = said.get("message") or str(said)
        return str(said or "")[:300]
    return str(body)[:300]


class Api:
    """get / post / put / patch / upload against the live API, each returning the answer's `data`."""

    def __init__(self, base: str, auth: Auth, http: httpx.Client, *, pause_s: float = 0.0, sleep=time.sleep, clock=time.monotonic):
        self.base = base.rstrip("/")
        self.auth, self.http, self.pause_s, self.sleep, self.clock = auth, http, pause_s, sleep, clock
        # How long each of the six timed saves took tonight (save_timings.py).
        self.timings: list[dict] = []
        self.doing = "starting"
        self.calls = 0
        self.writes = 0

    def get(self, path: str, params: Optional[dict] = None) -> Any:
        return self._send("GET", path, params=params)

    def post(self, path: str, body: Optional[dict] = None, *, key: Optional[str] = None) -> Any:
        return self._send("POST", path, json=body if body is not None else {}, key=key)

    def put(self, path: str, body: dict) -> Any:
        return self._send("PUT", path, json=body)

    def patch(self, path: str, body: dict) -> Any:
        return self._send("PATCH", path, json=body)

    def upload(self, path: str, fields: dict, filename: str, content: bytes) -> Any:
        return self._send("POST", path, data={k: str(v) for k, v in fields.items() if v is not None},
                          files={"file": (filename, content, "text/csv")})

    def _time(self, method: str, path: str, asked: float, status: Optional[int]) -> None:
        reading = save_timings.sample(method, path, self.clock() - asked, status)
        if reading and status != 401:    # an expired session is signed in again and asked once more; it is not a slow save
            self.timings.append(reading)

    def _send(self, method: str, path: str, *, key: Optional[str] = None, **kw) -> Any:
        tries = READ_RETRIES if method == "GET" else (1 if key else 0)
        signed_again = False
        attempt = 0
        while True:
            headers = {"Authorization": f"Bearer {self.auth.token()}"}
            if key:
                headers["Idempotency-Key"] = key
            self.calls += 1
            if method != "GET":
                self.writes += 1
            if self.pause_s:
                self.sleep(self.pause_s)
            asked = self.clock()
            try:
                r = self.http.request(method, f"{self.base}{path}", headers=headers, **kw)
                self._time(method, path, asked, r.status_code)
            except httpx.TransportError as e:
                self._time(method, path, asked, None)
                if attempt < tries:
                    self.sleep(RETRY_WAIT_S[min(attempt, len(RETRY_WAIT_S) - 1)])
                    attempt += 1
                    continue
                raise Refused(method, path, None, type(e).__name__, self.doing) from None
            if r.status_code == 401 and not signed_again:
                self.auth.forget()
                signed_again = True
                continue
            if r.status_code in WAKING and attempt < tries:
                self.sleep(RETRY_WAIT_S[min(attempt, len(RETRY_WAIT_S) - 1)])
                attempt += 1
                continue
            if r.status_code >= 300:
                raise Refused(method, path, r.status_code, _said(r), self.doing, _detail(r))
            try:
                body = r.json()
            except ValueError:
                raise Refused(method, path, r.status_code, "the answer was not JSON", self.doing) from None
            if isinstance(body, dict) and body.get("success") is False:
                raise Refused(method, path, r.status_code, _said(r), self.doing)
            return body.get("data") if isinstance(body, dict) and "data" in body else body


def rows(data: Any, *keys: str) -> list:
    """A list out of an answer, whether the route answers a list or a dict holding one under a name."""
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for k in (*keys, "items", "rows", "data", "results"):
            if isinstance(data.get(k), list):
                return data[k]
    return []


def free_account_code(api: Any, wanted: str) -> str:
    """`wanted`, or the first number above it that no account anywhere in the firm's chart uses.

    Account codes are unique across the whole firm, not only one client (the chart's own refusal says so), so a code the
    robot's company would like may already be another client's. The live run of 7-12-2026 stopped on "1401" for exactly
    that. The firm's chart is read whole (no client named), and only for its codes: nothing in it is touched."""
    chart = rows(api.get("/api/accounting/accounts"), "accounts")
    used = {str(a.get("account_code") or a.get("code") or "") for a in chart}
    n = int(wanted)
    while str(n) in used:
        n += 1
    return str(n)


def id_of(data: Any) -> str:
    """The id out of a create's answer, whatever the route named the object. Raises rather than carrying an empty id forward."""
    if isinstance(data, dict):
        if data.get("id"):
            return str(data["id"])
        for value in data.values():
            if isinstance(value, dict) and value.get("id"):
                return str(value["id"])
    raise ValueError(f"no id in the answer (keys: {sorted(data) if isinstance(data, dict) else type(data).__name__})")
