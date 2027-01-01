"""The Rule 48(4) scope test, against the recorded cases — CGST Rule 48(4).

Until SALES-18 the browser held the only implementation of this rule, and until POST-A-998 it kept a second copy that took the strictest reading of
what it did not know. The server's is the only one; these are the cases it is held to, each with why it is in the file.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from domain.gst.irn_scope import assess

VECTORS = json.loads(
    (Path(__file__).resolve().parent / "fixtures" / "irn-vectors.json").read_text(encoding="utf-8")
)["vectors"]


@pytest.mark.parametrize("vec", VECTORS, ids=[v["label"] for v in VECTORS])
def test_the_recorded_cases(vec):
    got = assess(**vec["input"]).as_dict()
    want = vec["expected"]
    for key in ("verdict", "supply_in_scope", "threshold_paise",
                "turnover_exceeds", "turnover_unknown"):
        assert got[key] == want[key], (
            f"{vec['label']}: {key} — expected {want[key]!r}, got {got[key]!r}. "
            f"{vec['why']}")
    assert len(got["gaps"]) == want["gaps"], got["gaps"]


def test_the_vector_file_did_not_shrink():
    """A fixture whose vectors are deleted passes silently."""
    assert len(VECTORS) >= 24, f"the vector file shrank to {len(VECTORS)}"


def test_every_vector_input_is_a_real_keyword_of_assess():
    """The vectors are splatted into `assess`, so a renamed parameter would
    TypeError on every one — but a vector carrying an extra key nobody reads
    would pass forever while asserting nothing about it."""
    import inspect

    allowed = set(inspect.signature(assess).parameters)
    for vec in VECTORS:
        extra = set(vec["input"]) - allowed
        assert not extra, f"{vec['label']}: {extra} is not a parameter of assess()"
