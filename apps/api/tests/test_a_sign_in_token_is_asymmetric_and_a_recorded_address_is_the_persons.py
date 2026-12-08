"""A sign-in token signed with a shared secret is refused, and the address a sign-in is recorded from is the person's (POST-A-675,
POST-A-676, 8-12-2026 IST).

WHAT WAS WRONG
  * `core/auth._JWT_ALGORITHMS` accepted HS256 beside ES256 and RS256. The project signs with an ECC key (the owner read it on
    7-12-2026; the published key set holds one EC key; a live sign-in's token on 8-12-2026 named ES256 and that key's id), so HS256
    was never used, and a token minted with a leaked or guessed copy of the old shared secret was one key lookup from acceptance.
  * Every sign-in was recorded from 10.24.x, Render's own network: with one trusted hop the chain's last entry is Render's. On
    Render every public request passes through Cloudflare, which writes `CF-Connecting-IP` and refuses a request that brings its
    own (tried against this API on 8-12-2026: 403 "error code: 1000" with the header, 200 without).

WHAT THIS HOLDS
  * an HS256 token is refused even where the key lookup hands back a secret that would verify it; an ES256 token still verifies;
  * on Render the address is Cloudflare's header; off Render the header is never read (nothing there vouches for it) and the hop
    rule answers; a header that is not an address falls back to the hop rule;
  * a recorded private address (the host's network) is shown as not known on the device list, the login history and the
    second-device notice, and a public one is shown as it is.
"""
from __future__ import annotations

import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec

import core.auth as auth
from core import client_ip as cip
from domain.identity import devices

SUPABASE_URL = "https://abcdefghijklmnop.supabase.co"
CLAIMS = {"aud": "authenticated", "iss": f"{SUPABASE_URL}/auth/v1", "sub": "u-1"}


def _claims() -> dict:
    now = int(time.time())
    return {**CLAIMS, "iat": now, "exp": now + 600}


@pytest.fixture
def jwks(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", SUPABASE_URL)
    monkeypatch.delenv("SUPABASE_JWT_ISSUER", raising=False)
    held = {}

    class _Key:
        def __init__(self, key):
            self.key = key

    class _Jwks:
        def get_signing_key_from_jwt(self, _token):
            return _Key(held["key"])

    monkeypatch.setattr(auth, "_get_jwks_client", lambda: _Jwks())
    return held


def test_an_hs256_token_signed_with_the_shared_secret_is_refused(jwks):
    secret = "the-old-shared-secret-of-the-project-0123456789"
    jwks["key"] = secret                         # the worst case: a key lookup that hands back the secret itself
    token = jwt.encode(_claims(), secret, algorithm="HS256")
    with pytest.raises(jwt.InvalidAlgorithmError):
        auth.decode_supabase_jwt(token)
    assert "HS256" not in auth._JWT_ALGORITHMS


def test_an_es256_token_from_the_projects_key_still_verifies(jwks):
    private = ec.generate_private_key(ec.SECP256R1())
    jwks["key"] = private.public_key()
    assert auth.decode_supabase_jwt(jwt.encode(_claims(), private, algorithm="ES256"))["sub"] == "u-1"


class _Request:
    def __init__(self, headers: dict, peer: str = "10.24.0.5"):
        self.headers = {k.lower(): v for k, v in headers.items()}
        self.client = type("C", (), {"host": peer})()


def test_on_render_the_address_is_cloudflares_header(monkeypatch):
    monkeypatch.setenv("RENDER_GIT_COMMIT", "abc123")
    monkeypatch.delenv("TRUSTED_PROXY_HOPS", raising=False)
    r = _Request({"CF-Connecting-IP": "203.0.113.20", "X-Forwarded-For": "203.0.113.9, 203.0.113.20, 10.24.3.4"})
    assert cip.client_ip(r) == "203.0.113.20"


def test_off_render_the_header_is_never_read(monkeypatch):
    monkeypatch.delenv("RENDER_GIT_COMMIT", raising=False)
    monkeypatch.delenv("TRUSTED_PROXY_HOPS", raising=False)
    r = _Request({"CF-Connecting-IP": "198.51.100.7", "X-Forwarded-For": "203.0.113.9, 203.0.113.20"})
    assert cip.client_ip(r) == "203.0.113.20", "a header nothing vouches for chose the address"


def test_a_header_that_is_not_an_address_falls_back_to_the_hop_rule(monkeypatch):
    monkeypatch.setenv("RENDER_GIT_COMMIT", "abc123")
    monkeypatch.delenv("TRUSTED_PROXY_HOPS", raising=False)
    assert cip.client_ip(_Request({"CF-Connecting-IP": "not an address", "X-Forwarded-For": "203.0.113.20"})) == "203.0.113.20"


@pytest.mark.parametrize("stored,shown", [("10.24.7.9", None), ("192.168.1.4", None), ("127.0.0.1", None), ("", None),
                                          (None, None), ("garbage", None), ("203.0.113.20", "203.0.113.20"),
                                          ("2001:db8::1", "2001:db8::1"), ("fd12::1", None), ("100.64.1.1", None)])
def test_an_address_of_the_hosts_own_network_is_not_shown_as_the_persons(stored, shown):
    assert devices.public_address(stored) == shown
    row = devices.present({"id": "r", "ip": stored, "user_agent": None})
    assert row["address"] == shown
    assert row["address_not_known"] == (bool(stored) and shown is None)


def test_the_partners_are_not_told_a_sign_in_came_from_the_hosts_address():
    _, body = devices.second_device_notice("Asha", "Chrome on Windows", "10.24.7.9", 1)
    assert "10.24" not in body and "from address" not in body
    _, body = devices.second_device_notice("Asha", "Chrome on Windows", "203.0.113.20", 1)
    assert "from address 203.0.113.20" in body


def test_the_login_history_does_not_show_the_hosts_address():
    from routers.identity import _with_browser
    assert _with_browser({"id": "e", "ip": "10.24.7.9", "session_id": "s"}) == {
        "id": "e", "ip": None, "ip_not_known": True, "browser": None}
    assert _with_browser({"id": "e", "ip": "203.0.113.20"})["ip"] == "203.0.113.20"
