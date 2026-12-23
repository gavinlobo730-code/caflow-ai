"""D1's fifteen tiles, and the rule that keeps a tile from being a stub.

Phase 2.2's DONE WHEN is *every tile shows a real figure or a real count; none
is a stub.* `domain/hub/tiles.py` is where that is decided, and this is where
it is held — including the two tiles that honestly have no figure, because the
difference between "nothing is outstanding" and "nobody can tell" is the whole
reason this product writes `table_4a_gaps` and `movement_gaps` and
`statutory_gaps`.

The href test is the one worth reading twice: a hub tile pointing at a route
that does not exist is worse than a missing tile, because it reads as a
working destination. It is asserted from the PYTHON side against the real
`apps/web/app` tree, the same way
`test_the_browser_can_open_the_document_the_ledger_names.py` does — a guard in
`apps/web` would assert the route list against a copy of itself.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from domain.hub import worklist
from domain.hub.tiles import (
    BY_ID, LOWER_IS_BETTER, MODULES_WITH_NO_FIRM_SCREEN, TILES, Tile, Unit,
    describe, tiles_for_scope,
)

WEB_APP = Path(__file__).resolve().parents[3] / "apps" / "web" / "app"

#: D1, verbatim, in D1's order. Written out rather than derived, because the
#: decision is the authority and this is the only place the code is checked
#: against it — deriving it from TILES would assert the module against itself.
D1_ORDER = [
    "Compliance Calendar", "Insights", "GST", "Banking", "Accounting",
    "Sales", "Purchases", "TDS", "Payroll", "Income Tax",
    "Fixed Assets", "Inventory", "Year-End", "Reports", "Documents",
]


def test_the_hub_is_d1s_fifteen_in_d1s_order():
    assert [t.label for t in TILES] == D1_ORDER, (
        "the hub's tiles no longer match decision D1. D1 is locked — if the set "
        "or the order should change, that is an owner decision recorded in "
        "THE-PLAN.md, not an edit here."
    )
    assert len({t.id for t in TILES}) == len(TILES), "two tiles share an id"


def test_every_tile_with_a_figure_asks_what_is_OUTSTANDING():
    """The rule that makes fifteen numbers readable at a glance.

    Lower is better on every tile, so a CA never has to remember which way one
    reads. A tile asking for a total ("all invoices", "documents stored") would
    invert that silently — the number goes UP as the practice does well, next
    to fourteen that go down.
    """
    totals = re.compile(r"\b(total|all|every|stored|available|number of)\b", re.I)
    outstanding = re.compile(
        r"\b(not yet|outstanding|overdue|awaiting|still|at or below|not)\b", re.I)
    for t in TILES:
        if not t.answerable:
            continue
        assert not totals.search(t.question), (
            f"{t.id}'s question reads as a total: {t.question!r}. Every tile "
            f"counts what is still to be done — see LOWER_IS_BETTER.")
        assert outstanding.search(t.question), (
            f"{t.id}'s question does not name something outstanding: "
            f"{t.question!r}")
    assert "zero is the finished state" in LOWER_IS_BETTER


def test_a_tile_with_no_signal_says_why_and_cannot_be_given_a_number():
    """`insights` and `reports` are destinations, not queues; `documents` lost its figure when the second document store went
    (POST-B-303): the kept store has no review state, so nothing on it can be outstanding.

    The second half is the load-bearing one: `describe` FORCES the signal to
    None for an unanswerable tile, so a service that computed something for one
    by mistake cannot put a figure on it. A number under "Reports" would be the
    exact stub 2.2 forbids, and it would be indistinguishable from a real one.
    """
    unanswerable = [t for t in TILES if not t.answerable]
    assert {t.id for t in unanswerable} == {"insights", "reports", "documents"}, (
        f"the set of signal-less tiles changed: {[t.id for t in unanswerable]}. "
        f"Adding one is a claim that nobody can compute it — it belongs in a "
        f"review, not in a passing test.")
    for t in unanswerable:
        assert t.no_signal_because and len(t.no_signal_because) > 40, (
            f"{t.id} has no signal and no real reason")
        assert describe(t, 99)["signal"] is None, (
            f"{t.id} accepted a figure it is not supposed to have")


def test_the_payload_tells_the_three_states_apart():
    """Nothing outstanding / nobody can tell / this one failed.

    A frontend must be able to render these differently, so they cannot share
    a spelling. Zero is a real answer and must not be null; an unanswerable
    tile is null AND flagged; a failed fetch is null and NOT flagged, which is
    the service's to report.
    """
    gst = BY_ID["gst"]
    nothing_outstanding = describe(gst, 0)
    assert nothing_outstanding["signal"] == 0 and nothing_outstanding["answerable"] is True

    cannot_tell = describe(BY_ID["reports"], None)
    assert cannot_tell["signal"] is None and cannot_tell["answerable"] is False
    assert cannot_tell["no_signal_because"]

    fetch_failed = describe(gst, None)
    assert fetch_failed["signal"] is None and fetch_failed["answerable"] is True
    assert fetch_failed["no_signal_because"] is None

    # And the three are genuinely distinct as dicts — the property a screen
    # needs and the one a refactor would quietly break.
    assert len({tuple(sorted(d.items(), key=lambda kv: kv[0]))
                for d in (nothing_outstanding, cannot_tell, fetch_failed)}) == 3


def test_a_client_hub_drops_only_the_firm_level_questions():
    firm = tiles_for_scope(None)
    client = tiles_for_scope("11111111-2222-3333-4444-555555555555")
    assert firm == TILES
    dropped = {t.id for t in firm} - {t.id for t in client}
    assert dropped == {"insights", "reports"}, (
        f"a client hub dropped {sorted(dropped)}. A tile is dropped at client "
        f"scope only where its question is about the FIRM — showing a "
        f"firm-wide number beside one client's name reads as that client's.")
    # Compliance and documents exist at both scopes and must survive.
    assert {"compliance", "documents"} <= {t.id for t in client}


def _without_comments(src: str) -> str:
    """⚠️ A PAGE THAT REPLACED A TOMBSTONE SAYS SO, AND THIS GUARD READ THE
    EXPLANATION AS THE DEED.

    D22 put the fixed-asset WORKLIST at `/accounting/fixed-assets`, exactly
    where the tombstone had been, and its docstring records what it replaced
    and why — so a plain substring search found `MovedToClientWorkspace` in the
    prose and failed a page that renders nothing of the sort. The same hazard
    `apps/web/scripts/stripComments.ts` exists for, and the third instance of
    it found on 24-09: a guard a warning against the defect makes fail is a
    guard nobody can write the warning for.

    Deliberately not a parser — `/* */` and `//` are all these pages carry, and
    a page that RENDERS the component has to import and name it in code.
    """
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    return re.sub(r"(?m)^\s*//.*$", "", src)


@pytest.mark.parametrize("tile", TILES, ids=lambda t: t.id)
def test_every_firm_href_is_a_real_screen_and_not_a_tombstone(tile: Tile):
    """A tile linking nowhere useful is worse than no tile — it reads as working.

    Two failure modes, and the second is the one that needed measuring.
    A MISSING route 404s, which is at least obvious. A
    `MovedToClientWorkspace` page exists, renders, and says "this moved" —
    so a tile showing a real number and landing there looks like a working
    destination right up until the CA reads the page. `/accounting/
    fixed-assets` and `/accounting/invoices` are exactly that.

    This guard is what found the five in MODULES_WITH_NO_FIRM_SCREEN; before
    it, four of the hrefs in this module were plausible strings nobody had
    opened.
    """
    if not WEB_APP.exists():
        pytest.skip("apps/web is not present in this checkout")
    if tile.firm_href is None:
        assert tile.id in MODULES_WITH_NO_FIRM_SCREEN or not tile.client_scoped, (
            f"{tile.id} has no firm-level destination and is not recorded in "
            f"MODULES_WITH_NO_FIRM_SCREEN — an absence has to be a decision")
        return
    page = WEB_APP.joinpath(*[s for s in tile.firm_href.split("/") if s]) / "page.tsx"
    assert page.exists(), (
        f"{tile.id} links to {tile.firm_href}, which has no page.tsx")
    assert "MovedToClientWorkspace" not in _without_comments(page.read_text(encoding="utf-8")), (
        f"{tile.id} links to {tile.firm_href}, which is a tombstone — the whole "
        f"page says the feature moved to the client workspace")


@pytest.mark.parametrize("tile", [t for t in TILES if t.client_section], ids=lambda t: t.id)
def test_every_client_section_is_a_real_section(tile: Tile):
    """The client href is DERIVED from one segment, the same rule
    `switchClientPath` applies — so the segment has to be a real landing page,
    which is the premise
    `apps/web/scripts/a-client-switch-lands-on-the-same-section.test.ts` holds
    from the browser side."""
    if not WEB_APP.exists():
        pytest.skip("apps/web is not present in this checkout")
    page = WEB_APP / "clients" / "[id]" / tile.client_section / "page.tsx"
    assert page.exists(), (
        f"{tile.id} points at the client section {tile.client_section!r}, which "
        f"has no page under apps/web/app/clients/[id]/")


def test_the_firm_level_gap_is_recorded_and_honest():
    """A tile with no firm-level screen is RECORDED, with a reason somebody can
    read — that is the rule, and it does not name a number.

    ⚠️ IT USED TO ASSERT `len(...) == 5`, which was a SPELLING of the rule and
    not the rule: D22 gave four of the five a worklist and that assertion
    failed on a change that fixed the thing it cares about. The durable form is
    a two-way identity against `domain/hub/worklist.NO_WORKLIST_BECAUSE` — the
    module that holds the REASON is the same list as the module that holds the
    absence, so a tile cannot lose its destination without somebody having to
    write down why, and a reason cannot outlive the gap it explains.
    """
    assert set(MODULES_WITH_NO_FIRM_SCREEN) == set(worklist.NO_WORKLIST_BECAUSE), (
        f"the tiles with no firm screen {sorted(MODULES_WITH_NO_FIRM_SCREEN)} and "
        f"the tiles with a recorded reason {sorted(worklist.NO_WORKLIST_BECAUSE)} "
        f"are different sets — an absence has to carry its argument")
    for tile_id in MODULES_WITH_NO_FIRM_SCREEN:
        assert tile_id in BY_ID, f"{tile_id} is not a tile"
        assert BY_ID[tile_id].firm_href is None, (
            f"{tile_id} is listed as having no firm screen and carries "
            f"{BY_ID[tile_id].firm_href!r}")
        assert BY_ID[tile_id].client_section, (
            f"{tile_id} has neither a firm screen nor a client section — it "
            f"would be reachable from no hub at all")


def test_a_unit_is_declared_and_not_guessed():
    """Money and counts are formatted differently and must not be told apart
    by looking at the value — `lib/money/format.ts` groups paise the Indian way
    and a count must not go through it."""
    assert {t.unit for t in TILES} == {Unit.COUNT, Unit.PAISE}
    paise = {t.id for t in TILES if t.unit is Unit.PAISE}
    assert paise == {"sales", "purchases", "tds"}, (
        f"the money tiles changed: {sorted(paise)}. A tile's unit is part of "
        f"its question — the same tile cannot be money at one scope and a "
        f"count at another.")
    for t in TILES:
        assert describe(t, 1)["unit"] in ("count", "paise")


def test_these_guards_are_not_vacuous():
    assert len(TILES) == 15
    assert len(D1_ORDER) == 15
    assert sum(1 for t in TILES if t.answerable) == 12
    assert BY_ID["gst"].question == "Returns prepared and not yet filed"


def test_the_purchases_tile_label_matches_what_it_computes():
    """apex-sales-purchases-07 / sweep-accounting-hub-1-02: the label read
    "Overdue to suppliers" while `services/hub_service.py` sums EVERY live
    document's outstanding balance, due or not — that mismatch is an open
    owner decision the module's own comment declines to resolve (add a real
    due_date filter, or reword), so the safe fix is the relabel, not a filter.
    """
    assert BY_ID["purchases"].question == "Outstanding to suppliers"
    assert "overdue" not in BY_ID["purchases"].question.lower()


def test_a_tile_may_have_a_figure_for_a_client_and_none_for_the_firm():
    """Inventory is the one, and it is a THIRD reason to have no number.

    What is at or below its reorder level is on-hand stock against a per-item
    level, and on-hand is a sum of one client's `inventory_stock_ledger`
    deltas. There is no firm-wide aggregate, and computing one would be a read
    per client per item — the reporting rule's own definition of a query
    proportional to the ledger rather than to the answer.

    So the tile is answerable at CLIENT scope and not at firm scope, and the
    payload says which, with a sentence. The alternative — leaving its firm
    figure null on an "answerable" tile — would be indistinguishable from a
    fetch that failed, which is a state the service reports and the screen
    renders differently.
    """
    inv = BY_ID["inventory"]
    assert inv.answerable, "inventory has a figure; it is the SCOPE that limits it"
    assert inv.answerable_at("c1") is True
    assert inv.answerable_at(None) is False

    at_firm = describe(inv, 4, None)
    assert at_firm["signal"] is None and at_firm["answerable"] is False
    assert "open a client" in (at_firm["no_signal_because"] or "").lower()

    at_client = describe(inv, 4, "c1")
    assert at_client["signal"] == 4 and at_client["answerable"] is True
    assert at_client["no_signal_because"] is None

    # And it is the ONLY one — a second would be a claim worth reviewing.
    scoped = [t.id for t in TILES if t.no_firm_signal_because]
    assert scoped == ["inventory"], f"tiles with a client-only figure: {scoped}"


def test_the_two_destination_tiles_are_unanswerable_at_every_scope():
    """The distinction the test above rests on: `insights` and `reports` have
    no figure ANYWHERE, so they must not be confused with inventory's
    scope-limited one."""
    for tile_id in ("insights", "reports"):
        t = BY_ID[tile_id]
        assert t.answerable_at(None) is False and t.answerable_at("c1") is False
        assert t.no_firm_signal_because is None, (
            f"{tile_id} has no figure at all — a firm-scope reason would say "
            f"it has one for a client, which it does not")
