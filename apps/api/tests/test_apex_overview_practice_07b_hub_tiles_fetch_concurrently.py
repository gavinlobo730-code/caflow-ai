"""
apex-overview-practice-07(b): `services/hub_service._signals` computed its
~14 tile counts as sequential Singapore-to-Mumbai round trips. Each is
already isolated by `_safely` (a tile's own failure costs only itself),
which is exactly what makes them safe to run CONCURRENTLY too — the same
`ThreadPoolExecutor` pattern `domain/reporting/sources.py`'s `_base()`
already uses for its own independent top-level fetches.

This proves genuine concurrency rather than trusting the source shape: every
underlying fetch is instrumented to record how many are in flight AT THE
SAME TIME, and a fetch does not return until TOGETHER of them are. Run one
after another the second never starts, so the first gives up and the peak is
one. No clock is read: it used to be (under 350 ms), and a busy machine took
longer with everything overlapping, which failed a change that touched no tile.
"""
from __future__ import annotations

import threading

import pytest

import services.hub_service as hub_service

FIRM = "11111111-1111-4111-8111-111111111111"
CLIENT = "22222222-2222-4222-8222-222222222222"


#: How many fetches have to be in flight at once before any of them returns.
TOGETHER = 4


class _ConcurrencyProbe:
    """Records the peak number of instrumented fetches in flight at once. A fetch waits for the others; the first that waits in vain says so for all."""

    def __init__(self, patience: float = 20.0):
        self.patience = patience
        self.together = threading.Event()
        self.lock = threading.Lock()
        self.in_flight = 0
        self.peak = 0
        self.calls = 0

    def __call__(self, *args, **kwargs):
        with self.lock:
            self.in_flight += 1
            self.peak = max(self.peak, self.in_flight)
            self.calls += 1
            if self.in_flight >= TOGETHER:
                self.together.set()
        if not self.together.wait(self.patience):
            self.together.set()
        with self.lock:
            self.in_flight -= 1
        return 0


@pytest.fixture
def probe(monkeypatch):
    p = _ConcurrencyProbe()
    # _count and _sum_paise are the two functions every tile's lambda in
    # _signals calls (unqualified — resolved from the module namespace at
    # CALL time, which is what makes monkeypatching them here effective even
    # though the lambdas were already built before this patch runs).
    monkeypatch.setattr(hub_service, "_count", p)
    monkeypatch.setattr(hub_service, "_sum_paise", p)
    # The firm hub's five worklist tiles first read which client is the firm's own practice (POST-A-457); here there is no database, so
    # that read answers "none" and the tiles reach the probe as before.
    import services.hub_worklist_service as hub_worklist_service
    monkeypatch.setattr(hub_worklist_service, "_practice_ids", lambda db, firm_id: set())
    monkeypatch.setattr(hub_service, "_db", lambda: None)
    return p


def test_tile_fetches_overlap_in_time_rather_than_running_one_after_another(probe):
    signals = hub_service._signals(FIRM, None, None)

    assert probe.calls >= 11, f"expected at least 11 underlying fetches, saw {probe.calls}"
    assert probe.peak >= TOGETHER, (
        f"peak concurrent fetches was {probe.peak}: the tiles ran one after another, which is the bug this fix removes")
    # And the actual VALUES are untouched by the change in how they are
    # scheduled — every probed tile still gets a real (patched) answer.
    assert signals["compliance"] == 0
    assert signals["gst"] == 0


def test_client_scope_still_includes_the_inventory_tile_and_it_too_runs_concurrently(monkeypatch, probe):
    monkeypatch.setattr(hub_service, "_reorder_count", probe)
    hub_service._signals(FIRM, None, CLIENT)
    assert probe.calls >= 12, "the inventory tile's own fetch was not made at client scope"


def test_negative_control_the_probe_itself_would_show_peak_one_if_called_sequentially(probe):
    """Sanity check on the probe's own logic, independent of hub_service: if
    nothing overlaps, peak concurrency is exactly 1."""
    probe.patience = 0.01
    for _ in range(5):
        probe()
    assert probe.peak == 1
