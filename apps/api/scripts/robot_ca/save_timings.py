"""How long the product takes to SAVE something, from the robot's own night (POST-B-072).

The nightly smoke check only reads, because a posting or an invoice made to be timed would land in somebody's books. The robot CA already
saves real documents every night in the one company that is its own (POST-A-648), so it times its own requests and nothing extra is written.

WHAT IS TIMED. The six saves below, each from the request leaving to the answer arriving, as the smoke check times a read. Everything else
the robot sends is not kept. The robot's own waits (between requests, before a retry) are outside the clock.

WHAT A SAMPLE HOLDS. The save's name, the seconds, its target and whether it was answered. Never a path, an id or an amount: the file is an
artifact of a public repository.

A TARGET FAILS NOTHING. It is judged over thirty days by `scripts/smoke_timings_report.py`, in the table `docs/operations/service-levels.md`
section 2b states. There is no budget: the robot already stops at a refusal, and a slow night is a reading, not a refusal.
"""
from __future__ import annotations

import re
from typing import Optional

_ID = r"[^/?]+"

#: (name, method, the whole path, target at the 95th percentile in seconds). A starting position, set before any reading was held.
SAVES: tuple[tuple[str, str, re.Pattern, float], ...] = tuple(
    (name, method, re.compile(path), target) for name, method, path, target in (
        ("save/invoice draft", "POST", r"/api/sales-invoices/", 3.0),
        ("save/invoice issue", "POST", rf"/api/sales-invoices/{_ID}/issue", 5.0),
        ("save/bill draft", "POST", r"/api/purchase-bills/", 3.0),
        ("save/bill receive", "POST", rf"/api/purchase-bills/{_ID}/receive", 5.0),
        ("save/bank line settled", "POST", rf"/api/banking/transactions/{_ID}/match-multi", 5.0),
        ("save/bank line posted", "POST", rf"/api/banking/transactions/{_ID}/post", 5.0),
    ))


def named(method: str, path: str) -> Optional[tuple[str, float]]:
    """(the save's name, its target), or None for a request that is not one of the six."""
    bare = path.split("?", 1)[0]
    return next(((name, target) for name, how, pattern, target in SAVES if how == method and pattern.fullmatch(bare)), None)


def sample(method: str, path: str, elapsed_s: float, status: Optional[int]) -> Optional[dict]:
    """One reading in the shape the smoke check's file holds, so one report reads both. None where the request is not timed."""
    save = named(method, path)
    if save is None:
        return None
    answered = status is not None and 200 <= status < 300
    return {"name": save[0], "elapsed_s": round(elapsed_s, 3), "budget_s": None, "target_s": save[1], "status": status,
            "answered": answered, "ok": answered}
