"""A signed-in session keeps one database client, never another session's, and only so many are kept (7-12-2026).

The API ran out of memory on Render's 512 MB instance at 11:18 IST on 7 December 2026 under the nightly robot's load: every call for
the request's database client built a new one, with its own connection pools and TLS settings, and a request asks several times.
`core.supabase_client.get_user_supabase` now keeps one client per access token. These hold:
  * the same token gets the same client, built once;
  * a different token never gets that client, and each client carries its own token, on PostgREST and on Storage;
  * no more than `USER_CLIENTS_KEPT` are kept, the least recently used dropped first;
  * many threads asking for one token at once build one client.
"""
from __future__ import annotations

import threading
import time

import pytest

import core.supabase_client as sc


@pytest.fixture
def built(monkeypatch):
    """Clients are built by a stand-in that records each build, so no network and no real library is needed."""
    monkeypatch.setattr(sc, "_user_clients", type(sc._user_clients)())
    made: list[str] = []

    class _Client:
        def __init__(self, token):
            self.token = token

    def _build(token):
        made.append(token)
        return _Client(token)

    monkeypatch.setattr(sc, "_build_user_supabase", _build)
    return made


def test_the_same_token_gets_the_same_client_built_once(built):
    first = sc.get_user_supabase("token-a")
    assert sc.get_user_supabase("token-a") is first
    assert built == ["token-a"]


def test_another_token_never_gets_that_client(built):
    a, b = sc.get_user_supabase("token-a"), sc.get_user_supabase("token-b")
    assert a is not b and (a.token, b.token) == ("token-a", "token-b")


def test_only_so_many_are_kept_and_the_least_recently_used_goes_first(built, monkeypatch):
    monkeypatch.setattr(sc, "USER_CLIENTS_KEPT", 2)
    a = sc.get_user_supabase("a")
    sc.get_user_supabase("b")
    sc.get_user_supabase("a")            # a is now the most recently used
    sc.get_user_supabase("c")            # so b is dropped
    assert len(sc._user_clients) == 2
    assert sc.get_user_supabase("a") is a
    sc.get_user_supabase("b")            # b is built again
    assert built == ["a", "b", "c", "b"]


def test_many_threads_asking_at_once_build_one_client(built, monkeypatch):
    """The first requests of a session arrive together; building outside the lock let each build its own (the burst)."""
    original = sc._build_user_supabase

    def _slow(token):
        time.sleep(0.05)
        return original(token)

    monkeypatch.setattr(sc, "_build_user_supabase", _slow)
    start = threading.Barrier(8)
    got: list = []

    def ask():
        start.wait(timeout=5)
        got.append(sc.get_user_supabase("same"))

    threads = [threading.Thread(target=ask) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)
    assert len(got) == 8 and all(c is got[0] for c in got)
    assert built == ["same"]


def test_a_real_client_carries_its_own_token_on_postgrest_and_storage(monkeypatch):
    monkeypatch.setattr(sc, "_user_clients", type(sc._user_clients)())
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "anon.key.value")
    a, b = sc.get_user_supabase("token-a"), sc.get_user_supabase("token-b")
    assert sc.get_user_supabase("token-a") is a
    assert a.postgrest.session.headers["authorization"] == "Bearer token-a"
    assert b.postgrest.session.headers["authorization"] == "Bearer token-b"
    assert a.options.headers["Authorization"] == "Bearer token-a"
    assert b.options.headers["Authorization"] == "Bearer token-b"
