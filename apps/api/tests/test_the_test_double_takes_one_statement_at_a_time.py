"""Two threads of a test cannot both take what the database gives to one.

A unique key and a compare-and-set are settled by Postgres whatever arrives together. The double the fast suite runs on checked and then wrote, in two
steps, so once in a while two of eight overlapping requests for one address were both told their link was sent, and the check named a fault the product
does not have. The switch interval is set to almost nothing here, so an unguarded double fails this every time and not once in a while.
"""
import sys
import threading

import pytest

from tests.e2e_harness import FakeDB

THREADS, ROUNDS = 8, 60
DAY = "2026-11-20T09:00:00+00:00"


def _link(email: str, token: str) -> dict:
    return {"email": email, "firm_name": "Sharma & Associates", "full_name": "Ravi Sharma", "token_hash": token, "expires_at": DAY, "sent_at": DAY, "window_started_at": DAY}


@pytest.fixture()
def switching_often():
    before = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    yield
    sys.setswitchinterval(before)


def _together(work) -> list:
    """What each thread got: its answer, or the name of what it was refused with."""
    gate, got = threading.Barrier(THREADS), []

    def go(n: int) -> None:
        gate.wait(timeout=10)
        try:
            got.append(work(n))
        except Exception as refused:  # noqa: BLE001 — what a thread was told is the answer
            got.append(type(refused).__name__)
    threads = [threading.Thread(target=go, args=(n,)) for n in range(THREADS)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=20)
    return got


def _inserts_of_one_key(db: FakeDB, address: str) -> list:
    return _together(lambda n: db.table("signup_links").insert(_link(address, f"{n:064x}")).execute().data[0]["email"])


def _changes_of_one_value(db: FakeDB, address: str) -> list:
    return _together(lambda n: len(db.table("signup_links").update({"token_hash": f"{n:064x}"}).eq("email", address).eq("token_hash", "first").execute().data))


def test_one_of_many_inserts_of_the_same_key_is_kept(switching_often):
    for r in range(ROUNDS):
        db, address = FakeDB(), f"ravi{r}@sharma-co.in"
        got = _inserts_of_one_key(db, address)
        assert got.count(address) == 1, got
        assert len(db.rows("signup_links")) == 1


def test_one_of_many_compare_and_sets_of_the_same_value_wins(switching_often):
    for r in range(ROUNDS):
        db, address = FakeDB(), f"ravi{r}@sharma-co.in"
        db.seed("signup_links", _link(address, "first"))
        got = _changes_of_one_value(db, address)
        assert sorted(got) == [0] * (THREADS - 1) + [1], got
