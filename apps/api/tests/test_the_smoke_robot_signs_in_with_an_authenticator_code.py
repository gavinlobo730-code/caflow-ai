"""The smoke robot signs in with an authenticator code, as a member of staff does (3-12-2026).

A password sign-in is aal1 by construction, and the owner's decisions put the authenticator code in front of every screen
that shows client data (POST-B-013) and in the database for payroll and documents (POST-B-023). A robot that can only be
aal1 would then meet a refusal on every route it checks, so `scripts/smoke_api.step_up` follows the password sign-in with
the same challenge and verify the sign-in page makes, using a code it computes from the key in SMOKE_TOTP_SECRET.

What each case pins, with no network (an httpx MockTransport stands in for Supabase Auth):
  * the code is RFC 6238's, on the RFC's own SHA-1 vectors, and the key is read as the enrolment screen shows it;
  * a working key returns an aal2 session, trying the account's verified authenticators newest first and stopping at the
    first that accepts;
  * a key that does not work, an account with no authenticator, or a session that comes back short of aal2 stops the run
    in words, and no line carries the key, the code or a token;
  * a code is never made in the last seconds of its step;
  * main() steps up when the key is set and says which kind of sign-in it ran with either way;
  * the scheduled workflow hands the key to the smoke step;
  * the run renews the session once and enters a second code, and fails when the sign-in service no longer stamps a session
    the way `core/auth_time` reads it (POST-A-500), printing the kinds of stamp and their times and nothing else.
"""
from __future__ import annotations

import base64
import json
import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import smoke_api  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
WORKFLOW = ROOT / ".github" / "workflows" / "smoke.yml"

# RFC 6238 Appendix B's SHA-1 seed, "12345678901234567890", in the base32 an enrolment screen shows.
RFC_SECRET = base64.b32encode(b"12345678901234567890").decode()
ROBOT_SECRET = "JBSWY3DPEHPK3PXP"          # a made-up key standing for the robot's authenticator
PHONE_SECRET = "KRSXG5CTMVRXEZLU"          # a made-up key standing for the person's phone
SUPABASE = "http://auth.invalid"
AAL1 = "aal1-token"


def _jwt(aal: str) -> str:
    claims = base64.urlsafe_b64encode(json.dumps({"aal": aal, "sub": "u"}).encode()).decode().rstrip("=")
    return f"eyJhbGciOiJIUzI1NiJ9.{claims}.signature"


@pytest.mark.parametrize("at, code", [
    # RFC 6238 Appendix B, SHA-1 column, last six digits of each eight-digit value.
    (59, "287082"),
    (1111111109, "081804"),
    (1111111111, "050471"),
    (1234567890, "005924"),
    (2000000000, "279037"),
    (20000000000, "353130"),
])
def test_the_code_is_rfc_6238s(at, code):
    assert smoke_api.totp_code(RFC_SECRET, at) == code


def test_the_key_is_read_the_way_the_enrolment_screen_shows_it():
    spaced = " ".join(ROBOT_SECRET[i:i + 4] for i in range(0, len(ROBOT_SECRET), 4)).lower()
    assert smoke_api.totp_code(spaced, 1_700_000_000) == smoke_api.totp_code(ROBOT_SECRET, 1_700_000_000)
    assert smoke_api.totp_code(ROBOT_SECRET + "====", 1_700_000_000) == smoke_api.totp_code(ROBOT_SECRET, 1_700_000_000)


def test_a_key_that_is_not_base32_is_refused_in_words_and_never_echoed():
    with pytest.raises(SystemExit) as e:
        smoke_api.totp_code("not a key 1890!", 1_700_000_000)
    assert "not an authenticator key" in str(e.value)
    assert "1890" not in str(e.value)


class Auth:
    """Supabase Auth's three MFA calls, with the account's factors and which key each was enrolled with."""

    def __init__(self, factors: list[tuple[str, str, str]], *, now: float = 1_700_000_005.0,
                 stepped: str | None = None, user_status: int = 200):
        self.factors = factors            # (id, created_at, secret)
        self.now = now
        self.stepped = stepped or _jwt("aal2")
        self.user_status = user_status
        self.challenged: list[str] = []
        self.verified: list[str] = []
        self.codes_seen: list[str] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["apikey"] == "anon"
        assert request.headers["Authorization"] == f"Bearer {AAL1}", "every MFA call is made as the password session"
        path = request.url.path
        if path == "/auth/v1/user":
            if self.user_status != 200:
                return httpx.Response(self.user_status, json={"msg": "no"})
            return httpx.Response(200, json={"id": "u", "factors": [
                {"id": fid, "factor_type": "totp", "status": "verified", "created_at": created}
                for fid, created, _s in self.factors] + [
                {"id": "half-done", "factor_type": "totp", "status": "unverified", "created_at": "2099-01-01T00:00:00Z"},
                {"id": "a-phone-number", "factor_type": "phone", "status": "verified", "created_at": "2099-01-01T00:00:00Z"},
            ]})
        fid = path.split("/")[4]
        if path.endswith("/challenge"):
            assert fid in {f[0] for f in self.factors}, "only a verified authenticator app is challenged"
            self.challenged.append(fid)
            return httpx.Response(200, json={"id": f"ch-{fid}", "type": "totp"})
        if path.endswith("/verify"):
            body = json.loads(request.content)
            assert body["challenge_id"] == f"ch-{fid}"
            self.verified.append(fid)
            self.codes_seen.append(body["code"])
            secret = next(s for f, _c, s in self.factors if f == fid)
            if body["code"] == smoke_api.totp_code(secret, self.now):
                return httpx.Response(200, json={"access_token": self.stepped, "token_type": "bearer"})
            return httpx.Response(422, json={"code": "mfa_verification_failed", "msg": "Invalid TOTP code entered"})
        raise AssertionError(f"unexpected call {path}")

    def step_up(self, secret: str = ROBOT_SECRET, sleep=None) -> str:
        slept: list[float] = []

        def _sleep(s: float) -> None:
            slept.append(s)
            self.now += s

        with httpx.Client(transport=httpx.MockTransport(self.handler)) as client:
            token = smoke_api.step_up(client, SUPABASE, "anon", AAL1, secret,
                                      now=lambda: self.now, sleep=sleep or _sleep)
        self.slept = slept
        return token


def test_a_working_key_returns_an_aal2_session_from_the_newest_authenticator_first():
    auth = Auth([("phone", "2026-10-01T09:00:00Z", PHONE_SECRET), ("robot", "2026-12-03T08:40:00Z", ROBOT_SECRET)])
    token = auth.step_up()
    assert smoke_api._assurance_level(token) == "aal2"
    assert auth.challenged == ["robot"], "the person's phone is not asked anything when the newest authenticator answers"


def test_an_older_robot_authenticator_is_still_found_after_one_refused_attempt():
    auth = Auth([("robot", "2026-12-03T08:40:00Z", ROBOT_SECRET), ("new-phone", "2027-01-05T10:00:00Z", PHONE_SECRET)])
    token = auth.step_up()
    assert smoke_api._assurance_level(token) == "aal2"
    assert auth.verified == ["new-phone", "robot"]


def test_a_key_no_authenticator_accepts_stops_the_run_and_prints_no_secret():
    auth = Auth([("phone", "2026-10-01T09:00:00Z", PHONE_SECRET)])
    with pytest.raises(SystemExit) as e:
        auth.step_up(secret=ROBOT_SECRET)
    message = str(e.value)
    assert "no authenticator on the account accepted" in message and "1 tried" in message
    assert "HTTP 422" in message
    for secret_thing in [ROBOT_SECRET, AAL1, *auth.codes_seen]:
        assert secret_thing not in message


def test_an_account_with_no_authenticator_stops_the_run_in_words():
    auth = Auth([])
    with pytest.raises(SystemExit) as e:
        auth.step_up()
    assert "no verified authenticator" in str(e.value)


def test_an_account_that_cannot_be_read_stops_before_any_code_is_tried():
    auth = Auth([("robot", "2026-12-03T08:40:00Z", ROBOT_SECRET)], user_status=401)
    with pytest.raises(SystemExit) as e:
        auth.step_up()
    assert "HTTP 401" in str(e.value)
    assert auth.challenged == []


def test_a_malformed_key_is_refused_before_the_server_is_asked_anything():
    auth = Auth([("robot", "2026-12-03T08:40:00Z", ROBOT_SECRET)])
    with pytest.raises(SystemExit):
        auth.step_up(secret="0189!")
    assert auth.challenged == []


def test_a_session_that_comes_back_short_of_aal2_stops_the_run():
    auth = Auth([("robot", "2026-12-03T08:40:00Z", ROBOT_SECRET)], stepped=_jwt("aal1"))
    with pytest.raises(SystemExit) as e:
        auth.step_up()
    assert "not aal2" in str(e.value)


def test_a_code_is_never_made_in_the_last_seconds_of_its_step():
    # 1_700_000_009 is 29 seconds into its 30-second step.
    auth = Auth([("robot", "2026-12-03T08:40:00Z", ROBOT_SECRET)], now=1_700_000_009.0)
    token = auth.step_up()
    assert auth.slept and auth.slept[0] >= 1, "it waited for the next step"
    assert int(auth.now // 30) == int(1_700_000_009 // 30) + 1
    assert smoke_api._assurance_level(token) == "aal2"


def test_a_code_made_early_in_its_step_does_not_wait():
    auth = Auth([("robot", "2026-12-03T08:40:00Z", ROBOT_SECRET)], now=1_700_000_005.0)
    auth.step_up()
    assert auth.slept == []


class StampingAuth:
    """Supabase Auth as this check meets it: one authenticator, and a session whose stamps the test decides."""

    def __init__(self, *, renewed=None, after_code=None, renew_status=200, take_a_second_code=True):
        self.now = 1_700_000_005.0
        self.began, self.first_code = 1_700_000_000, 1_700_000_004
        self.renewed, self.after_code = renewed, after_code
        self.renew_status, self.take_a_second_code = renew_status, take_a_second_code
        self.codes: list[str] = []

    def token(self, stamps) -> str:
        body = {"aal": "aal2", "amr": [{"method": m, "timestamp": t} for m, t in stamps]}
        return "h." + base64.urlsafe_b64encode(json.dumps(body).encode()).decode().rstrip("=") + ".s"

    def first(self) -> list:
        return [("totp", self.first_code), ("password", self.began)]

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/auth/v1/token":
            assert request.url.params["grant_type"] == "refresh_token" and json.loads(request.content) == {"refresh_token": "renewal"}
            return httpx.Response(self.renew_status, json={"access_token": self.token(self.renewed or self.first())})
        if path == "/auth/v1/user":
            return httpx.Response(200, json={"factors": [{"id": "f", "factor_type": "totp", "status": "verified"}]})
        if path.endswith("/challenge"):
            return httpx.Response(200, json={"id": "ch"})
        self.codes.append(json.loads(request.content)["code"])
        if not self.take_a_second_code:
            return httpx.Response(422, json={"msg": "Invalid TOTP code entered"})
        return httpx.Response(200, json={"access_token": self.token(
            self.after_code or [("password", self.began), ("totp", int(self.now))]), "refresh_token": "next"})

    def read(self) -> tuple[bool, str]:
        def _sleep(s: float) -> None:
            self.now += s
        with httpx.Client(transport=httpx.MockTransport(self.handler)) as client:
            ok, lines = smoke_api.session_stamps(client, SUPABASE, "anon", {"access_token": self.token(self.first()),
                                                 "refresh_token": "renewal"}, ROBOT_SECRET, now=lambda: self.now, sleep=_sleep)
        return ok, "\n".join(lines)


def test_a_service_that_stamps_as_the_product_reads_passes_and_prints_only_kinds_and_times():
    auth = StampingAuth()
    ok, said = auth.read()
    assert ok, said
    assert auth.codes == [smoke_api.totp_code(ROBOT_SECRET, auth.now)] and auth.now > 1_700_000_010, "a code of a later step"
    assert "after the code: password 22:13:20, totp 22:13:24" in said and "after a renewal: password 22:13:20, totp 22:13:24" in said
    for secret in (ROBOT_SECRET, "renewal", "h.", auth.codes[0]):
        assert secret not in said.replace("after a renewal", "")
    from core.auth_time import last_authenticator_code_epoch, session_began_epoch
    claims = smoke_api._claims(auth.token(auth.first()))
    assert session_began_epoch(claims) == smoke_api.stamps_of(auth.token(auth.first()))[0][1], "one reading of the oldest stamp"
    assert last_authenticator_code_epoch(claims) == auth.first_code


@pytest.mark.parametrize("changed, said", [
    (dict(renewed=[("password", 1_700_000_005), ("totp", 1_700_000_005)]), "does not carry the stamps of the session it renews"),
    (dict(after_code=[("password", 1_700_000_000), ("totp", 1_700_000_004)]), "did not write a newer totp stamp"),
    (dict(after_code=[("totp", 1_700_000_040)]), "moved the session's first stamp"),
    (dict(renew_status=400), "could not be renewed (HTTP 400)"),
    (dict(take_a_second_code=False), "a second code was not taken"),
])
def test_a_service_that_stamps_otherwise_fails_and_says_which(changed, said):
    ok, lines = StampingAuth(**changed).read()
    assert ok is False and said in lines and ROBOT_SECRET not in lines


def _configured(monkeypatch) -> None:
    for var, val in (("SMOKE_BASE_URL", "http://x"), ("SUPABASE_URL", "http://s"),
                     ("SUPABASE_ANON_KEY", "k"), ("SMOKE_EMAIL", "e"),
                     ("SMOKE_PASSWORD", "p"), ("SMOKE_CLIENT_ID", "c")):
        monkeypatch.setenv(var, val)
    monkeypatch.delenv("SMOKE_TIMINGS_FILE", raising=False)
    monkeypatch.setattr(smoke_api, "wake", lambda *a, **k: (True, 1.0, "HTTP 200"))
    monkeypatch.setattr(smoke_api, "sign_in", lambda *a, **k: AAL1)


def test_with_the_key_set_every_check_runs_with_the_stepped_up_session(monkeypatch, capsys):
    _configured(monkeypatch)
    monkeypatch.setenv("SMOKE_TOTP_SECRET", ROBOT_SECRET)
    asked: list[tuple] = []
    monkeypatch.setattr(smoke_api, "step_up_session", lambda client, url, anon, token, secret: (
        asked.append((url, anon, token, secret)) or {"access_token": "aal2-token", "refresh_token": "renewal-token"}))
    monkeypatch.setattr(smoke_api, "session_stamps", lambda client, url, anon, session, secret: (
        (session["refresh_token"] == "renewal-token", ["after the code: totp 08:40:00"])))
    used: list[str] = []
    monkeypatch.setattr(smoke_api, "run_check", lambda client, base, c, token, record=None: (
        used.append(token) or (True, "fine")))
    assert smoke_api.main() == 0
    assert asked == [("http://s", "k", AAL1, ROBOT_SECRET)]
    assert used and set(used) == {"aal2-token"}
    out = capsys.readouterr().out
    assert "authenticator code (aal2)" in out and "PASS  session stamps, after the code: totp 08:40:00" in out
    assert ROBOT_SECRET not in out and "aal2-token" not in out and "renewal-token" not in out


def test_a_changed_stamp_fails_the_run(monkeypatch, capsys):
    _configured(monkeypatch)
    monkeypatch.setenv("SMOKE_TOTP_SECRET", ROBOT_SECRET)
    monkeypatch.setattr(smoke_api, "step_up_session", lambda *a, **k: {"access_token": "t", "refresh_token": "r"})
    monkeypatch.setattr(smoke_api, "run_check", lambda *a, **k: (True, "fine"))
    monkeypatch.setattr(smoke_api, "session_stamps", lambda *a, **k: (False, ["a", "a renewed token does not carry them"]))
    assert smoke_api.main() == 1
    assert "FAIL  session stamps, a renewed token does not carry them" in capsys.readouterr().out


def test_without_the_key_the_run_says_it_is_aal1_and_asks_for_no_code(monkeypatch, capsys):
    _configured(monkeypatch)
    monkeypatch.delenv("SMOKE_TOTP_SECRET", raising=False)

    def must_not_be_called(*a, **k):  # pragma: no cover — the point is it is not
        raise AssertionError("stepped up with no key")

    monkeypatch.setattr(smoke_api, "step_up_session", must_not_be_called)
    monkeypatch.setattr(smoke_api, "session_stamps", must_not_be_called)
    monkeypatch.setattr(smoke_api, "run_check", lambda *a, **k: (True, "fine"))
    assert smoke_api.main() == 0
    assert "password only (aal1)" in capsys.readouterr().out


def test_the_scheduled_workflow_hands_the_key_to_the_smoke_step():
    text = WORKFLOW.read_text(encoding="utf-8")
    step = text.split("- name: Smoke the API", 1)[1].split("\n      - ", 1)[0]
    assert "SMOKE_TOTP_SECRET: ${{ secrets.SMOKE_TOTP_SECRET }}" in step
