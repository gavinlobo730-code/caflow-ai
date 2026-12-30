"""
GSTR-3B: a row that is nil because nothing here can derive it SAYS SO.

THE TWO NILS
    On a filed return, 0.00 means "this client had none". Rows of this
    product's GSTR-3B have meant something else — "this product cannot see it" —
    and on the form the two are indistinguishable. No row does today without
    something missing that the CA can record, so the list below is empty and what
    follows is held for the next row that would.

    4(A)(4) LEFT THIS LIST (POST-B-102): what an Input Service Distributor
    passed on is in the books, and the row is named only when some is on its way
    and the distributor's GSTR-6 is not recorded as filed, which
    tests/test_credit_a_distributor_sends_is_in_the_return_of_the_registration_that_receives_it.py
    holds on a return built from the books.

    3.1.1(i) AND 3.1.1(ii) LEFT THIS LIST (POST-B-094): an invoice says it was
    supplied through an e-commerce operator and who pays its tax, and
    tests/test_a_supply_through_an_ecommerce_operator_is_on_its_own_rows.py holds
    both rows on a return built from the books.

    ROWS 5 AND 4(D)(2) LEFT THIS LIST (POST-A-059, POST-A-064): a purchase bill's
    0% line says why it bears no GST, and the GSTR-2B says which credit is not
    available. Each is named only when something is missing from it, which
    tests/test_a_purchase_that_bears_no_gst_says_why_and_reaches_table_5.py holds
    on a return built from the books.

    Each already carried its reason — in a SOURCE COMMENT, beside the literal
    zero. That is the right place for the next programmer and no place at all
    for the CA about to file.

AND THE ONE THAT WAS ALREADY NAMED REACHED NOBODY
    `table_4a_gaps` has been in the response since GST-24 and no screen ever
    rendered it, so the 4(A)(4) ISD sentence was written, served and never
    seen. `_undeclarable_rows` is the superset that one panel renders.

WHAT THIS DOES NOT DO
    It changes no figure. Every row stays exactly as computed — nil — because
    the fix for an underivable row is a document this product does not model,
    not a number written from memory. The sentence travels BESIDE the payload,
    since a GSTN payload has nowhere to carry one: the same shape as
    `payload_gaps` on the GSTR-1 side and `cess_gaps`.
"""
from __future__ import annotations

import ast
import pathlib

import pytest

API = pathlib.Path(__file__).resolve().parents[1]

from services.gst_return_service import _table_4a_gaps, _undeclarable_rows  # noqa: E402

EXPECTED_ROWS: list[str] = []


def test_every_underivable_row_is_named():
    assert [g["row"] for g in _undeclarable_rows()] == EXPECTED_ROWS


def test_the_4a_list_stays_the_authority_for_its_own_rows():
    """A superset by CONSTRUCTION, not by coincidence: _undeclarable_rows calls
    _table_4a_gaps rather than restating it, so PUR-18 removing IMPG from one
    cannot leave the other declaring a gap that no longer exists."""
    rows = _undeclarable_rows()
    for gap in _table_4a_gaps():
        assert gap in rows, f"{gap['row']} is in the 4(A) list and not in the superset"
    assert rows[:len(_table_4a_gaps())] == _table_4a_gaps()


@pytest.mark.parametrize("gap", _undeclarable_rows(), ids=lambda g: g["row"])
def test_each_gap_says_something(gap):
    assert gap["label"].strip()
    # Long enough to be a REASON rather than a restatement of the label. A
    # one-liner like "not modelled" is what this whole file argues against.
    assert len(gap["reason"]) > 80, f"{gap['row']}'s reason is too thin to act on"
    assert gap["reason"].strip().endswith("."), "a sentence, not a fragment"


def test_no_two_rows_share_a_reason():
    """Two rows a CA has different work to do about never share a sentence."""
    reasons = [g["reason"] for g in _undeclarable_rows()]
    assert len(set(reasons)) == len(reasons)


def test_no_figure_is_asserted():
    """The reasons explain a nil; they must never state a rate, a threshold or
    an amount, because every one of these rows is underivable precisely
    because the document behind it is not modelled."""
    import re
    for gap in _undeclarable_rows():
        assert not re.search(r"\d+(\.\d+)?\s*(%|per cent)", gap["reason"]), (
            f"{gap['row']}'s reason states a rate")
        assert "₹" not in gap["reason"] and "Rs." not in gap["reason"], (
            f"{gap['row']}'s reason states an amount")


def test_a_row_that_is_derived_now_is_not_named_as_one_nobody_can_derive():
    """Table 3.1.1 was a structural nil until POST-B-094. The computer writes it from the return's own operator figures, so naming it here would
    tell a CA to distrust a figure that is right."""
    src = (API / "domain/gst/gstr3b_computer.py").read_text()
    assert "eco_zero" not in src and "r(self.operator_value)" in src and "r(self.through_operator_value)" in src
    assert not any(g["row"].startswith("3.1.1") for g in _undeclarable_rows())


def test_the_two_rows_that_are_derived_now_are_silent_when_nothing_is_missing():
    from domain.gst.inward_untaxed import Table5
    assert _undeclarable_rows(Table5(gst_intra_paise=500), (), 0) == _undeclarable_rows()


def test_the_computers_comments_point_at_the_authority():
    """Each zero carries its reason in a comment AND names where the CA-facing
    sentence lives, so an edit to either one finds the other. Without this the
    two drift and the screen keeps explaining a nil that has been fixed."""
    src = (API / "domain/gst/gstr3b_computer.py").read_text()
    assert src.count("_undeclarable_rows") >= 3, (
        "a structurally-nil block no longer points at the gap authority")


def test_the_response_serves_the_superset_and_not_only_the_4a_slice():
    """The key the screen reads. Asserted on the SOURCE rather than by building
    a return, because compute_gstr3b needs a whole client's books; what matters
    here is that the key exists and is wired to the superset."""
    src = (API / "services/gst_return_service.py").read_text()
    tree = ast.parse(src)
    keys = {
        k.value for node in ast.walk(tree) if isinstance(node, ast.Dict)
        for k in node.keys if isinstance(k, ast.Constant) and isinstance(k.value, str)
    }
    assert "undeclarable_rows" in keys, "the response no longer serves the superset"
    assert '"undeclarable_rows": _undeclarable_rows(' in src, (
        "the key is served from something other than the authority")
