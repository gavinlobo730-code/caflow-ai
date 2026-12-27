#!/usr/bin/env python3
"""
Hit the real API as a real user and fail on anything a page would fail on.

WHY THIS EXISTS
    Every other check in this repo is static. The column checker parses source
    and compares it to a schema replayed from migrations; the frontend ratchets
    parse the TypeScript AST. All of them passed, green, on a build where the
    client Overview page did not load at all.

    What actually found that bug was opening the app. The console showed a 400
    from PostgREST, five 403s from /api/identity/permissions, a 503 from
    /health, and a cash-flow request that took 57 seconds. Not one of those is
    expressible as a property of the source code — they are properties of a
    running system, and nothing in CI had ever run one.

    This is the missing check. It signs in, calls the endpoints the pages call,
    and fails on two things no static analysis can see:

        * a non-2xx response
        * a response that took longer than its budget

    The second matters as much as the first. The waterfall ratchet added earlier
    counts ROUND TRIPS, so a single request taking 57 seconds scores perfect on
    it. Wall-clock is the only measure that would have complained.

WHAT IT IS NOT
    Not a browser test. It makes no attempt to render pages, and it will not
    catch a PostgREST select naming a column that does not exist — the column
    checker already covers that exactly, against a real schema, without needing
    credentials. This covers the gap that one cannot: the FastAPI backend's
    availability and latency under real data volumes.

    Real data volumes are the point. The endpoint that took 57s was serving a
    client with 12,836 journal entries and 32,936 lines. No fixture reproduces
    that, which is why the budgets below are meant to be run against a real
    deployment rather than a seeded test database.

RUNNING IT
    SMOKE_BASE_URL=https://practicesync-api.onrender.com \
    SUPABASE_URL=https://<project>.supabase.co \
    SUPABASE_ANON_KEY=<anon key> \
    SMOKE_EMAIL=<user> SMOKE_PASSWORD=<password> \
    SMOKE_TOTP_SECRET=<the text key of an authenticator enrolled on that account> \
    SMOKE_CLIENT_ID=<a client uuid with a real ledger> \
        python3 scripts/smoke_api.py

    With SMOKE_TOTP_SECRET set, the password sign-in (aal1) is followed by the same
    challenge and verify the sign-in page makes, with a code this script computes from
    the key (step_up), so every check runs as a fully signed-in member (aal2). Without
    it the run is aal1 and says so on its own line.

    With SMOKE_TIMINGS_FILE=<path> it also keeps the run's per-endpoint timings as a
    small JSON file (ops-12; write_timings says what it holds and never holds).
    .github/workflows/smoke.yml uploads it every run, and scripts/smoke_timings_report.py
    turns a month of them into the table docs/operations/service-levels.md judges the
    targets by. A BUDGET (below) fails one run; a TARGET (Check.target_s) is judged over
    those runs and never fails anything.

    Exits non-zero if any check fails, and prints one line per endpoint so a
    regression says WHICH endpoint and by how much. With no credentials it
    exits 0 and says it was skipped — it is meant to be wired to a scheduled
    job with secrets, not to block every PR on a live deployment.

CREDENTIALS
    Read from the environment only. Nothing is written to disk, nothing is
    logged, and the password is never echoed — including in the failure output.
    The same holds for the authenticator key, the code made from it and every
    token: no line this script prints carries any of them.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import os
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import httpx


# core/auth.py::mfa_guard raises this verbatim. Duplicated as a literal because
# this script runs standalone in CI with only httpx installed and cannot import
# the app; tests/test_smoke_api_script.py asserts the two stay identical, so
# rewording the message breaks a test rather than silently making this check red
# forever.
MFA_REQUIRED_DETAIL = "Multi-factor authentication required for this action."


@dataclass(frozen=True)
class Check:
    name: str
    path: str
    # Seconds. Deliberately generous — this is a tripwire for "something is
    # badly wrong", not a performance benchmark. A budget tight enough to flap
    # is a budget that gets ignored, and an ignored check is worse than none.
    budget_s: float
    # True when main.py mounts this router behind _MFA_GUARD (assignments,
    # identity, practice, billing). See run_check for why it matters.
    mfa_guarded: bool = False
    # Seconds. The SERVICE-LEVEL TARGET: what the 95th percentile of this endpoint's
    # warm response time should stay under, read over 30 days of runs by
    # scripts/smoke_timings_report.py (docs/operations/service-levels.md is the table
    # and the reason). It is NOT a gate. A budget fails ONE run; a target is judged on
    # the history, reported and never fails anything, so nothing here can flap. None
    # means no target has been set for this check.
    target_s: Optional[float] = None


def checks(client_id: str, start: str, end: str) -> list[Check]:
    """The endpoints a CA's first two screens depend on.

    Ordered roughly by how early a page needs them, so the output reads like a
    page load. Budgets reflect what these SHOULD cost, not what they currently
    do: /api/accounting/cash-flow was measured at 53-57s in production, so at 20
    it fails loudly rather than being quietly accepted. Six were tightened on
    19-12-2026 from the 30-day table, by docs/operations/service-levels.md §5;
    cash flow was over its target, so its budget stays at 20 (POST-A-025)."""
    q = f"?client_id={client_id}"
    period = f"{q}&start_date={start}&end_date={end}"
    return [
        Check("health",                "/health",                                    2,
              target_s=1),
        Check("identity/permissions",  "/api/identity/permissions",                  4,
              mfa_guarded=True, target_s=2),
        Check("clients/obligations",   f"/api/compliance/obligations{q}",            6,
              target_s=3),
        Check("accounting/profit-loss", f"/api/accounting/profit-loss{period}",       6,
              target_s=3),
        Check("accounting/cash-flow",  f"/api/accounting/cash-flow{period}",        20,
              target_s=3),
        Check("accounting/trial-balance", f"/api/accounting/trial-balance{q}&as_of_date={end}", 6,
              target_s=3),
        Check("currencies/policy",     f"/api/currencies/policy{q}",                 4,
              target_s=2),
    ]


def wake(client: httpx.Client, base: str, attempts: int = 3) -> tuple[bool, float, str]:
    """Get the instance out of bed BEFORE anything is timed.

    WHY THIS EXISTS
        Render's free tier spins the instance down after ~15 minutes without
        traffic, and waking it takes the better part of a minute. This workflow
        runs every 6 hours, so it almost always arrives at a sleeping instance
        and the FIRST request pays the whole cold start. That was landing on the
        `health` check's 5s budget and failing it — 56.55s on 2026-09-06 — which
        made the workflow permanently red for a reason that has nothing to do
        with whether the API works.

        A check that is always red is a check nobody reads. The next time the
        API is genuinely broken it will look exactly like this, and get scrolled
        past.

    SO THE WAKE IS UNTIMED, AND REPORTED ANYWAY
        The cold start is a real fact about the deployment and the point is not
        to hide it — it is printed on its own line, with its own duration, and
        excluded from the budgets. What the budgets then measure is what they
        were always meant to measure: how long a WARM instance takes to answer.

    A FAILURE HERE IS A REAL FAILURE
        If the instance never answers, that is the API being down, and the
        caller stops rather than running seven checks that will each time out
        and print the same thing seven times.
    """
    started = time.monotonic()
    last = ""
    for attempt in range(1, attempts + 1):
        try:
            r = client.get(f"{base}/health")
            if r.status_code < 400:
                return True, time.monotonic() - started, f"HTTP {r.status_code}"
            last = f"HTTP {r.status_code}"
        except Exception as e:  # noqa: BLE001 — a cold instance refuses connections
            last = type(e).__name__
        if attempt < attempts:
            time.sleep(2 * attempt)
    return False, time.monotonic() - started, last


def sign_in(supabase_url: str, anon_key: str, email: str, password: str) -> str:
    """A real user's access token, via the same password grant the login page
    uses. Fails loudly: a smoke check that silently ran unauthenticated would
    report 401s as if they were the system being broken."""
    r = httpx.post(
        f"{supabase_url}/auth/v1/token",
        params={"grant_type": "password"},
        headers={"apikey": anon_key, "Content-Type": "application/json"},
        json={"email": email, "password": password},
        timeout=30,
    )
    if r.status_code != 200:
        # Deliberately does not echo the body — it can contain the submitted
        # address, and on some failures the payload as well.
        raise SystemExit(f"smoke: sign-in failed with HTTP {r.status_code}")
    token = r.json().get("access_token")
    if not token:
        raise SystemExit("smoke: sign-in returned no access_token")
    return token


# RFC 6238 as every authenticator app applies it, and as Supabase Auth checks it:
# HMAC-SHA1, a 30-second step, six digits.
TOTP_STEP_S = 30
TOTP_DIGITS = 6
# A code made in the last seconds of its step can reach the server after the step
# has turned. Rather than lean on how much drift the server forgives, the script
# waits for the next step to begin when fewer than this many seconds are left.
TOTP_MIN_SECONDS_LEFT = 3


def _totp_key(secret: str) -> bytes:
    """The bytes of an authenticator key as the enrolment screen shows it: base32,
    in any case, with or without spaces and padding. Refused in words, never echoed."""
    text = "".join(secret.split()).replace("-", "").upper().rstrip("=")
    try:
        key = base64.b32decode(text + "=" * (-len(text) % 8))
    except (binascii.Error, ValueError):
        raise SystemExit("smoke: SMOKE_TOTP_SECRET is not an authenticator key "
                         "(it is not the base32 text the enrolment screen shows)") from None
    if not key:
        raise SystemExit("smoke: SMOKE_TOTP_SECRET is empty")
    return key


def totp_code(secret: str, at: float) -> str:
    """The six-digit code an authenticator app shows for `secret` at unix time `at`."""
    counter = int(at // TOTP_STEP_S)
    mac = hmac.new(_totp_key(secret), counter.to_bytes(8, "big"), hashlib.sha1).digest()
    offset = mac[-1] & 0x0F
    value = int.from_bytes(mac[offset:offset + 4], "big") & 0x7FFFFFFF
    return str(value % 10 ** TOTP_DIGITS).zfill(TOTP_DIGITS)


def _claims(token: str) -> dict:
    """A Supabase access token's claims, read without verifying it: the API verifies.
    Never printed whole; `_assurance_level` and `stamps_of` take one named claim each."""
    try:
        payload = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except (IndexError, ValueError, binascii.Error):
        return {}
    return claims if isinstance(claims, dict) else {}


def _assurance_level(token: str) -> Optional[str]:
    """The `aal` claim: which kind of session the script is about to use."""
    aal = _claims(token).get("aal")
    return aal if isinstance(aal, str) else None


def _json_object(r: httpx.Response) -> dict:
    """A response's JSON object, or {} for anything else (no body, not JSON, not an object)."""
    try:
        body = r.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


def _field(r: httpx.Response, name: str) -> Optional[str]:
    """One string field of a 200 answer, or None. Nothing else of the body is read."""
    if r.status_code != 200:
        return None
    value = _json_object(r).get(name)
    return value if isinstance(value, str) and value else None


def step_up(client: httpx.Client, supabase_url: str, anon_key: str, token: str,
            secret: str, now=time.time, sleep=time.sleep) -> str:
    """The access token of the session `step_up_session` makes."""
    return step_up_session(client, supabase_url, anon_key, token, secret, now=now, sleep=sleep)["access_token"]


def step_up_session(client: httpx.Client, supabase_url: str, anon_key: str, token: str,
                    secret: str, now=time.time, sleep=time.sleep) -> dict:
    """Turn a password session (aal1) into a full one (aal2) with an authenticator code:
    `{"access_token", "refresh_token"}`, the second None where the service gave none.

    WHY
        A password sign-in is aal1 by construction. The API's second-factor guard
        refuses aal1 on the routers it guards, and the owner's decisions of 29 November
        and 1 December 2026 put the code in front of every screen that shows client
        data and in the database for payroll and documents (POST-B-013, POST-B-023).
        A check that can only ever be aal1 would then see a refusal on every route.

    HOW
        The same three calls the sign-in page makes through supabase-js: read the
        account's verified authenticators, open a challenge on one, and verify it
        with the code. The robot's authenticator is one more factor on the account,
        enrolled from the Security settings page, so the person's own phone is
        untouched. The account may hold several and the key does not say which one it
        belongs to, so each verified authenticator is tried, newest first, until one
        accepts the code; one that does not is a single refused attempt and nothing
        else.

    FAILS LOUDLY
        A key that is set and does not work is a broken check, never a quiet fall
        back to aal1: every refusal names its cause in words, and none prints the
        key, the code, a token or a response body.
    """
    auth = {"apikey": anon_key, "Authorization": f"Bearer {token}",
            "Content-Type": "application/json"}
    _totp_key(secret)  # refuse a malformed key before anything is asked of the server
    r = client.get(f"{supabase_url}/auth/v1/user", headers=auth)
    if r.status_code != 200:
        raise SystemExit(f"smoke: the signed-in account could not be read (HTTP {r.status_code}), "
                         "so no authenticator code was tried")
    body = _json_object(r)
    factors = [f for f in (body.get("factors") or []) if isinstance(f, dict)
               and f.get("factor_type") == "totp" and f.get("status") == "verified" and f.get("id")]
    if not factors:
        raise SystemExit("smoke: SMOKE_TOTP_SECRET is set but the account has no verified "
                         "authenticator to use it with")
    factors.sort(key=lambda f: str(f.get("created_at") or ""), reverse=True)

    refused: list[str] = []
    for factor in factors:
        fid = factor["id"]
        c = client.post(f"{supabase_url}/auth/v1/factors/{fid}/challenge", headers=auth, json={})
        challenge_id = _field(c, "id")
        if not challenge_id:
            refused.append(f"a challenge was refused (HTTP {c.status_code})")
            continue
        left = TOTP_STEP_S - (now() % TOTP_STEP_S)
        if left < TOTP_MIN_SECONDS_LEFT:
            sleep(left + 0.5)
        v = client.post(f"{supabase_url}/auth/v1/factors/{fid}/verify", headers=auth,
                        json={"challenge_id": challenge_id, "code": totp_code(secret, now())})
        stepped = _field(v, "access_token")
        if not stepped:
            refused.append(f"the code was refused (HTTP {v.status_code})")
            continue
        if _assurance_level(stepped) != "aal2":
            raise SystemExit("smoke: the authenticator code was accepted but the session it "
                             "returned is not aal2")
        return {"access_token": stepped, "refresh_token": _field(v, "refresh_token")}
    raise SystemExit(f"smoke: no authenticator on the account accepted a code made from "
                     f"SMOKE_TOTP_SECRET ({len(factors)} tried: {'; '.join(refused)}); the key "
                     "may belong to another account or to an authenticator that was removed")


def stamps_of(token: str) -> list[tuple[str, int]]:
    """The token's `amr` stamps as (method, unix time), oldest first: how the person proved who they are, and when."""
    amr = _claims(token).get("amr")
    out = [(str(e.get("method")), int(e["timestamp"])) for e in (amr if isinstance(amr, list) else [])
           if isinstance(e, dict) and isinstance(e.get("timestamp"), (int, float)) and not isinstance(e.get("timestamp"), bool)]
    return sorted(out, key=lambda s: (s[1], s[0]))


def _stamps_text(stamps: list[tuple[str, int]]) -> str:
    """The kinds and times alone, which is all this check ever prints of a token."""
    return ", ".join(f"{m} {datetime.fromtimestamp(t, timezone.utc):%H:%M:%S}" for m, t in stamps) or "none"


def session_stamps(client: httpx.Client, supabase_url: str, anon_key: str, session: dict,
                   secret: str, now=time.time, sleep=time.sleep) -> tuple[bool, list[str]]:
    """Whether the sign-in service still stamps a session the way `core/auth_time` reads it (POST-A-500).

    TWO SECURITY FEATURES REST ON WHAT THE SERVICE WRITES IN `amr`, and nothing had looked:
      * a person whose sessions were ended is kept out because a RENEWED token carries the stamps of the
        session it renews. If renewal wrote new ones, renewing would let them back in;
      * a destructive platform action asks for a code entered in the last five minutes, so entering a code
        AGAIN on the same session has to write a newer `totp` stamp. If it did not, every such action would be
        refused for a code that changes nothing. And the session's first stamp has to stay where it was, or a
        second code would make an ended session look like a new sign-in.

    One renewal and one more code on the robot's own session, read from the tokens. PRINTS THE KINDS OF STAMP AND THEIR
    TIMES AND NOTHING ELSE: no token, code or key. A service that changed fails the run, because both features would be wrong."""
    first = stamps_of(session["access_token"])
    lines = [f"after the code: {_stamps_text(first)}"]
    if not session.get("refresh_token") or not first:
        return False, lines + ["the sign-in service gave no renewal token or no stamps, so nothing could be compared"]
    r = client.post(f"{supabase_url}/auth/v1/token", params={"grant_type": "refresh_token"},
                    headers={"apikey": anon_key, "Content-Type": "application/json"},
                    json={"refresh_token": session["refresh_token"]})
    renewed = _field(r, "access_token")
    if not renewed:
        return False, lines + [f"the session could not be renewed (HTTP {r.status_code})"]
    second = stamps_of(renewed)
    lines.append(f"after a renewal: {_stamps_text(second)}")
    # A code of a later step, so the second one is a new code and its stamp a later second.
    sleep(TOTP_STEP_S - (now() % TOTP_STEP_S) + 0.5)
    try:
        again = step_up_session(client, supabase_url, anon_key, renewed, secret, now=now, sleep=sleep)
    except SystemExit as refused:  # its words name the cause and carry no secret; the checks above still stand
        return False, lines + [f"a second code was not taken: {refused}"]
    third = stamps_of(again["access_token"])
    lines.append(f"after a second code: {_stamps_text(third)}")
    problems = []
    if second != first:
        problems.append("a renewed token does not carry the stamps of the session it renews")
    codes = [[t for m, t in s if m == "totp"] for s in (first, third)]
    if not codes[0] or not codes[1] or max(codes[1]) <= max(codes[0]):
        problems.append("a second authenticator code did not write a newer totp stamp")
    if not third or third[0][1] != first[0][1]:
        problems.append("a second authenticator code moved the session's first stamp")
    return not problems, lines + [f"{p}: core/auth_time.py rests on this, so read it before anything else" for p in problems]


def failure_reason(r: httpx.Response) -> str:
    """The API's own explanation for a non-2xx, or "" when there isn't one.

    "HTTP 403 (expected 2xx)" names a symptom and leaves the cause to guesswork —
    /api/identity/permissions can 403 for at least four unrelated reasons (no user
    row, disabled account, suspended firm, MFA not satisfied) and the status code
    cannot tell them apart. The server already writes which one it is; not
    printing it was the difference between a diagnosis and an afternoon.

    Reads ONLY the two known string fields — this repo's {success, data, error}
    contract and FastAPI's HTTPException {"detail": ...} — never the whole body,
    which on a 200 would be a client's ledger. Truncated, and 2xx bodies are
    never touched at all.
    """
    try:
        body = r.json()
    except Exception:  # noqa: BLE001 — a non-JSON error page is not a reason to crash
        return ""
    if not isinstance(body, dict):
        return ""
    for field in ("error", "detail"):
        value = body.get(field)
        if isinstance(value, str) and value.strip():
            return value.strip()[:200]
    return ""


def run_check(client: httpx.Client, base: str, c: Check, token: str,
              record: Optional[list] = None) -> tuple[bool, str]:
    """Run one check. Returns (ok, the line to print).

    `record`, when given, is a list the measurement is APPENDED to (see `_noted`) so
    main() can keep a run's timings (ops-12). The return value is unchanged, because a
    dozen tests and the printed output read it.
    """
    started = time.monotonic()
    try:
        r = client.get(f"{base}{c.path}", headers={"Authorization": f"Bearer {token}"})
        elapsed = time.monotonic() - started
        status: Optional[int] = r.status_code
    except httpx.HTTPError as e:
        elapsed = time.monotonic() - started
        return _noted(record, c, False, False, elapsed, None,
                      f"{c.name:28s} {elapsed:7.2f}s  TRANSPORT ERROR  {type(e).__name__}")

    ok, answered, line = _judge(c, r, status, elapsed)
    return _noted(record, c, ok, answered, elapsed, status, line)


def _noted(record: Optional[list], c: Check, ok: bool, answered: bool, elapsed: float,
           status: Optional[int], line: str) -> tuple[bool, str]:
    """Append the measurement to `record` and hand back what run_check returns.

    Only the endpoint's NAME is kept, never its path: the path carries the client
    id the smoke account reads, and the file this feeds is uploaded from a public
    repository.

    `ok` is the verdict (a budget overrun is a failure); `answered` is a different
    fact, whether the endpoint did what it exists to do (a 2xx, or the MFA guard
    refusing an aal1 token, which is the policy working). The history's latency
    figures are taken over ANSWERED samples only, because a 503 that comes back in
    50 ms is not a fast response and would flatter the 95th percentile; an
    over-budget answer is the most important latency sample there is and stays in.
    `target_s` is copied onto the sample so a later change to a target does not
    re-judge an old run.
    """
    if record is not None:
        record.append({
            "name": c.name,
            "elapsed_s": round(elapsed, 3),
            "budget_s": c.budget_s,
            "target_s": c.target_s,
            "status": status,
            "answered": answered,
            "ok": ok,
        })
    return ok, line


def _judge(c: Check, r: httpx.Response, status: Optional[int],
           elapsed: float) -> tuple[bool, bool, str]:
    """(ok, answered, the line to print). See `_noted` for the difference."""
    over = elapsed > c.budget_s
    bad = status is None or not (200 <= status < 300)

    if bad:
        why = failure_reason(r)
        # An MFA-guarded route refusing an aal1 token is the POLICY WORKING, not
        # an outage. This script signs in with a password grant, which yields
        # aal1 by construction and can never satisfy an aal2 requirement — so
        # once REQUIRE_MFA is on for the smoke account's role, that 403 is
        # permanent and correct. Failing on it would leave a red check nobody
        # can ever make green, which is precisely the state /health was in for
        # weeks and the reason nobody could see real drift behind it.
        #
        # What it still proves: the route is mounted, the token was accepted,
        # and the guard ran. What it CANNOT prove is the authorised response —
        # so it is reported distinctly rather than as a plain pass, and only for
        # this exact status and reason. A 403 for any other reason (no user row,
        # disabled account, suspended firm) still fails, as does a 500.
        #
        # To cover the authorised path instead, set SMOKE_TOTP_SECRET to the key
        # of an authenticator enrolled on the smoke account: the run is then aal2
        # (step_up) and the endpoint answers 200 and is checked normally. The
        # scheduled workflow does exactly that since 3-12-2026, so this branch is
        # reached only by a run made without the key.
        if c.mfa_guarded and status == 403 and why == MFA_REQUIRED_DETAIL:
            if over:
                return False, True, f"{c.name:28s} {elapsed:7.2f}s  OVER BUDGET of {c.budget_s:.0f}s"
            return True, True, (f"{c.name:28s} {elapsed:7.2f}s  ok (MFA-guarded: policy "
                                f"enforced; authorised response not covered)")
        return False, False, (f"{c.name:28s} {elapsed:7.2f}s  HTTP {status}  (expected 2xx)"
                              + (f"  — {why}" if why else ""))
    if over:
        return False, True, f"{c.name:28s} {elapsed:7.2f}s  OVER BUDGET of {c.budget_s:.0f}s"
    return True, True, f"{c.name:28s} {elapsed:7.2f}s  ok"


# What counts as a cold start in the timings file. The wake is never timed against a
# budget; it is recorded so the history can say how often the instance was asleep.
COLD_START_FLAG_S = 5.0

# The version of the file write_timings() writes. scripts/smoke_timings_report.py reads
# only this one and counts any other as unreadable, so a change of shape is a change of
# number rather than a silent misreading of last month's runs.
TIMINGS_SCHEMA = 1


def write_timings(path: str, *, awake: bool, wake_s: float, wake_detail: str,
                  samples: list, now: Optional[datetime] = None) -> bool:
    """Keep this run's measurements as a small JSON file (ops-12). Returns whether it was written.

    WHAT THE FILE HOLDS, AND WHAT IT MUST NEVER HOLD
        The endpoint NAME, how long it took, its budget and target, its status code, the
        wake time, the commit and the run id. Never a URL, a path, a client id, an
        address or a credential: the workflow uploads it as an artifact of a PUBLIC
        repository, and a path carries the client id this script reads. `wake_detail` is
        an exception class name or a status, never a message.

    IT IS WRITTEN FOR A RUN THAT FAILED AS WELL
        A budget overrun is the sample worth keeping. A run where the API never
        answered is kept too, as an `awake: false` record with no checks, because
        "nothing answered at 02:15" is also a reading.

    IT NEVER FAILS THE RUN
        The timings are telemetry about the check, not part of it. A disk that will not
        take the file is reported on one line and the exit status is the checks' alone,
        so a full runner cannot turn a green API red.
    """
    moment = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    body = {
        "schema": TIMINGS_SCHEMA,
        "generated_at": moment.isoformat(),
        # Which deployment was measured. A manual run aimed at a candidate (the
        # workflow's `base_url` input) is not the live service's history.
        "deployment": os.environ.get("SMOKE_DEPLOYMENT", "live"),
        "commit": os.environ.get("GITHUB_SHA") or None,
        "run_id": os.environ.get("GITHUB_RUN_ID") or None,
        "event": os.environ.get("GITHUB_EVENT_NAME") or None,
        "awake": awake,
        "wake_s": round(wake_s, 3),
        "wake_detail": wake_detail,
        "cold_start": wake_s > COLD_START_FLAG_S,
        "checks": samples,
        "all_passed": bool(awake and samples and all(s["ok"] for s in samples)),
    }
    try:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(body, indent=2) + "\n", encoding="utf-8")
    except OSError as e:
        print(f"smoke: could not write the timings file ({type(e).__name__}); "
              f"the checks' result is unaffected")
        return False
    return True


def targets_line(samples: list) -> str:
    """One line on how this run's samples sit against the targets. Informational only.

    A single sample is not a 95th percentile, so this says "over" and never "failed":
    the verdict on a target is the history's (scripts/smoke_timings_report.py).
    """
    judged = [s for s in samples if s.get("target_s") is not None and s.get("answered")]
    if not judged:
        return "smoke: no endpoint answered with a target to compare against"
    over = [s for s in judged if s["elapsed_s"] > s["target_s"]]
    if not over:
        return f"smoke: {len(judged)} of {len(judged)} answered endpoints were within their target this run"
    named = ", ".join(f"{s['name']} {s['elapsed_s']:.2f}s > {s['target_s']:g}s" for s in over)
    return (f"smoke: {len(judged) - len(over)} of {len(judged)} answered endpoints were within their "
            f"target this run; over: {named} (a target is judged over 30 days, not on one run)")


def main() -> int:
    base = os.environ.get("SMOKE_BASE_URL", "").rstrip("/")
    # Server spellings only. The NEXT_PUBLIC_* names are the frontend's, and
    # accepting them here would add a second name for one value in a script
    # whose whole job is to be unambiguous about what it talked to.
    supabase_url = os.environ.get("SUPABASE_URL", "").rstrip("/")
    anon = os.environ.get("SUPABASE_ANON_KEY")
    email = os.environ.get("SMOKE_EMAIL")
    password = os.environ.get("SMOKE_PASSWORD")
    client_id = os.environ.get("SMOKE_CLIENT_ID")

    missing = [n for n, v in [
        ("SMOKE_BASE_URL", base), ("SUPABASE_URL", supabase_url),
        ("SUPABASE_ANON_KEY", anon), ("SMOKE_EMAIL", email),
        ("SMOKE_PASSWORD", password), ("SMOKE_CLIENT_ID", client_id),
    ] if not v]
    if missing:
        print(f"smoke: skipped — not configured ({', '.join(missing)})")
        return 0

    # Where to keep this run's timings (ops-12). Unset, nothing is written, which is
    # what a developer's own run and the test suite want. The workflow sets it and
    # uploads the file; see write_timings for what it holds and never holds.
    timings_path = os.environ.get("SMOKE_TIMINGS_FILE", "").strip()

    # A financial year's worth of data, which is what the dashboard asks for.
    start = os.environ.get("SMOKE_START_DATE", "2026-04-01")
    end = os.environ.get("SMOKE_END_DATE", "2027-03-31")

    # Longer than the largest budget, so a slow endpoint is reported as slow
    # rather than as a transport error — the distinction the frontend's own
    # 45s abort blurred, turning every over-budget call into a retry.
    failures = []
    with httpx.Client(timeout=120) as client:
        print(f"smoke: {base}")

        # Untimed, and always printed. See wake().
        awake, wake_s, detail = wake(client, base)
        print(f"  WAKE  {'instance ready':28s} {wake_s:7.2f}s  {detail}"
              f"{'  (cold start — not counted against any budget)' if wake_s > 5 else ''}")
        if not awake:
            print(f"\nsmoke: the API never answered /health ({detail}) — "
                  f"not running the remaining checks")
            if timings_path:
                write_timings(timings_path, awake=False, wake_s=wake_s, wake_detail=detail,
                              samples=[])
            return 1

        token = sign_in(supabase_url, anon, email, password)
        totp_secret = os.environ.get("SMOKE_TOTP_SECRET", "").strip()
        session = None
        if totp_secret:
            session = step_up_session(client, supabase_url, anon, token, totp_secret)
            token = session["access_token"]
            print("  SIGN-IN  with the password and an authenticator code (aal2)")
        else:
            print("  SIGN-IN  with the password only (aal1): a route that asks for the "
                  "authenticator code will refuse; set SMOKE_TOTP_SECRET to cover it")
        samples: list = []
        for c in checks(client_id, start, end):
            ok, line = run_check(client, base, c, token, record=samples)
            print(("  PASS  " if ok else "  FAIL  ") + line)
            if not ok:
                failures.append(line)

        # Last, so a renewal cannot touch the token the checks above used.
        if session is not None:
            ok, lines = session_stamps(client, supabase_url, anon, session, totp_secret)
            for line in lines:
                print(f"  {'PASS' if ok else 'FAIL'}  session stamps, {line}")
            if not ok:
                failures.append(lines[-1])

    print(targets_line(samples))
    if timings_path:
        if write_timings(timings_path, awake=True, wake_s=wake_s, wake_detail=detail,
                         samples=samples):
            print(f"smoke: timings written to {timings_path}")

    if failures:
        print(f"\nsmoke: {len(failures)} check(s) failed")
        return 1
    print("\nsmoke: all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
