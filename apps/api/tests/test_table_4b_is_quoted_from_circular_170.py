"""GSTR-3B Table 4(B)'s two halves are quoted from Circular 170/02/2022-GST itself (POST-A-598).

WHAT WAS WRONG
    `domain/gst/gstr3b_computer.ITCReversal` quoted the circular from secondary sources, because CBIC's sites did not answer,
    and gave Table 4(B)(2) a sentence ("ITC that is to be reclaimed or may be reclaimed on a future date") the circular does not
    contain. Read on 8-12-2026 from the GST Council's copy, stored in docs/compliance/sources/gst-notifications: para 4.3 B and C
    state the test (absolute and not reclaimable, against not permanent and reclaimable) with "such as" lists.

WHAT THIS HOLDS
    every quotation in the module's account of Table 4(B) is in the stored circular, word for word; the sentence the circular does
    not contain is gone from the code.
"""
from __future__ import annotations

import re
from pathlib import Path

from domain.gst import gstr3b_computer

ROOT = Path(__file__).resolve().parents[3]
CIRCULAR = " ".join((ROOT / "docs" / "compliance" / "sources" / "gst-notifications"
                     / "circular-170-02-2022-gst.txt").read_text(encoding="utf-8").split())


def _quotes(text: str) -> list[str]:
    flat = " ".join(text.split())
    # Quotation marks pair in order, so a short quotation ("such as") is consumed and not paired with the next one.
    return [q for q in re.findall(r'"([^"]*)"', flat) if len(q) >= 25]


def test_every_quotation_of_table_4b_is_the_circulars_own_words():
    quotes = _quotes(gstr3b_computer.ITCReversal.__doc__ or "")
    assert len(quotes) >= 3, quotes
    for q in quotes:
        for part in (p.strip(" .,") for p in q.split("...")):
            if part:
                assert part in CIRCULAR, f"not in Circular 170/02/2022-GST: {part!r}"


def test_the_sentence_the_circular_does_not_contain_is_gone():
    assert "reclaimed on a future date" not in CIRCULAR
    for path in (ROOT / "apps" / "api").rglob("*.py"):
        if "tests" in path.parts:
            continue
        assert "may be reclaimed on a future" not in path.read_text(encoding="utf-8"), path
