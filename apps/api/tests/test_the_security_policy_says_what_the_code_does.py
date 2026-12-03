"""apps/api/SECURITY.md says what the code does (POST-B-018, its first half).

WHAT WAS WRONG
    `apps/api/SECURITY.md`, the only security file in a public repository, said the backend's production model was the privileged
    `service_role` key with row security bypassed, and that the per-user token cutover (`USE_USER_JWT`) was "deferred". Both had been
    false since the cutover: production resolves `USE_USER_JWT` ON when it is unset, and row security is enforced on the API path. There
    was no way to report a vulnerability privately. On 3-12-2026 the owner switched on GitHub's private vulnerability reporting and
    decided against a root SECURITY.md, because the repository goes private once the ledger is done; the API file names the button.

WHAT THIS HOLDS
    * The file does not say the cutover is deferred, not enforced or still to come, and it says production runs as the caller.
    * The statements the API file makes about the code are true of the code: both safety switches default ON in production, the posture
      route exists behind the authenticator check, the one token decode is the one named, and the caller check is the one named.
"""
from __future__ import annotations

import inspect
import re
from pathlib import Path

from core import security_config

REPO = Path(__file__).resolve().parents[3]
API = REPO / "apps" / "api"
API_MODEL = API / "SECURITY.md"


def _text(path: Path) -> str:
    assert path.is_file(), f"{path.relative_to(REPO)} is missing"
    return path.read_text(encoding="utf-8")


def test_the_file_does_not_say_the_user_token_cutover_is_deferred():
    for path in (API_MODEL,):
        text = _text(path).lower()
        for stale in ("deferred", "not yet enforced", "ready, not yet", "inert while", "the only enforced isolation boundary"):
            assert stale not in text, f"{path.relative_to(REPO)} still says {stale!r}, which stopped being true at the cutover"


def test_the_api_file_says_production_runs_as_the_caller():
    text = _text(API_MODEL)
    assert "USE_USER_JWT" in text and "row-level security is enforced on the API path" in text
    assert "In production an unset" in text and "means ON" in text


def test_what_the_api_file_says_about_the_two_switches_is_what_the_code_does():
    # Both default ON in production when unset: the file says so for each, and the code reads each with production_default=True.
    for fn in (security_config.use_user_jwt, security_config.require_mfa):
        assert "production_default=True" in inspect.getsource(fn), fn.__name__
    assert "`REQUIRE_MFA` is ON in production" in _text(API_MODEL)


def test_every_code_name_the_api_file_cites_exists():
    text = _text(API_MODEL)
    assert "GET /api/security/posture" in text
    posture = (API / "routers" / "security_policy.py").read_text(encoding="utf-8")
    assert re.search(r'@router\.get\("/posture", dependencies=\[Depends\(mfa_guard\)\]\)', posture), \
        "the posture route the file cites is gone or no longer behind the authenticator check"
    assert "def decode_supabase_jwt" in (API / "core" / "auth.py").read_text(encoding="utf-8")
    assert "def request_db" in (API / "core" / "db_provider.py").read_text(encoding="utf-8")
    assert "def service_db" in (API / "core" / "db_provider.py").read_text(encoding="utf-8")
    assert (API / "tests" / "fixtures" / "firm_scope_allowlist.txt").is_file()
    migrations = "\n".join(p.read_text(encoding="utf-8") for p in (API / "migrations").glob("*.sql"))
    assert "FUNCTION public.assert_caller_acts_for" in migrations


def test_the_api_file_sends_a_reporter_to_private_reporting_and_promises_no_page_that_will_not_come():
    """Private reporting was switched on 3-12-2026 (GitHub's API answered `enabled: true`; a test here cannot reach GitHub, so a later
    switch-off is not seen). The owner decided against a root SECURITY.md, so the file must not say one is coming."""
    text = _text(API_MODEL)
    assert "**Report a vulnerability**" in text and "**Security** tab" in text and "never a public issue" in text
    assert "will be in a root" not in text

