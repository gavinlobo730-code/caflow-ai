"""
IT-21, IT-07, IT-29, IT-30, PAY-04 and FA-04 — from the 12 September probe pass.
(IT-34, the debounce, is frontend-only and is asserted in apps/web.)

Six defects, and four of them are latent-but-real: a wrong answer nothing
reaches yet, on a path that will be reached.

  IT-21  compute_amt had no regime parameter, so §115BAC's disapplication of
         Chapter XII-BA could not be expressed at all.
  IT-07  it surcharged every non-corporate assessee at the FIRM's single
         12%-above-₹1-crore bracket, including individuals whose ladder runs
         to 37%.
  IT-29  the CII fallback was invisible: a sale in an FY whose index is not
         yet notified was indexed at the newest known one and the figure was
         written into the register as if it were computed.
  IT-30  `POST /itr/snapshots/{id}/review` had no caller, so every snapshot
         was permanently "draft" — and the filing workflow never asked.
  PAY-04 two payroll_runs reads had no status predicate, so a DRAFT run
         counted as tax already deducted and as an ESI contribution made.
         (The ESI half was reversed on purpose by POST-B-146, 4-12-2026: ESI
         coverage asks about the period's WAGES, which an unreleased run
         records; the tax half stands.)
  FA-04  a first depreciation posting forecloses every earlier month and said
         nothing about it.
"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path

import pytest

from domain.income_tax import minimum_tax as mt
from domain.income_tax.capital_gains_engine import (
    CII_BY_FY, cii_for, cii_is_notified, compute_capital_gains,
)
from tests._split_screens import read_screen
from tests import stores
from tests import seams

WEB = Path("../web")


# ── IT-21: §115BAC disapplies Chapter XII-BA ─────────────────────────────────

def test_the_new_regime_disapplies_amt_for_an_individual():
    r = mt.compute_amt(adjusted_total_income_paise=5_00_00_000_00,
                       assessee="individual", claimed_specified_deduction=True,
                       fy="2025-26", regime="new")
    assert r.applies is False
    assert r.minimum_tax_paise == 0
    assert "§115BAC" in r.reasons[0]


@pytest.mark.parametrize("assessee", ["individual", "huf", "aop", "boi",
                                      "artificial_juridical_person"])
def test_every_assessee_115bac_reaches_is_covered(assessee):
    r = mt.compute_amt(adjusted_total_income_paise=5_00_00_000_00,
                       assessee=assessee, claimed_specified_deduction=True,
                       fy="2025-26", regime="new")
    assert r.applies is False


@pytest.mark.parametrize("assessee", ["firm", "llp"])
def test_a_firm_or_llp_is_outside_115bac_so_the_regime_cannot_waive_amt(assessee):
    """§115BAC(1A) reaches an individual, HUF, AOP, BOI or artificial juridical
    person. A firm and an LLP are taxed at a flat 30% with no regime to choose,
    so `regime="new"` on one is meaningless and must not waive the tax."""
    r = mt.compute_amt(adjusted_total_income_paise=5_00_00_000_00,
                       assessee=assessee, claimed_specified_deduction=True,
                       fy="2025-26", regime="new")
    assert r.applies is True
    assert r.minimum_tax_paise > 0


def test_the_old_regime_still_charges_amt():
    r = mt.compute_amt(adjusted_total_income_paise=5_00_00_000_00,
                       assessee="individual", claimed_specified_deduction=True,
                       fy="2025-26", regime="old")
    assert r.applies is True


def test_the_default_regime_is_the_one_in_which_amt_can_arise():
    """"old" is the parameter default and not a claim about which regime is
    more common — since AY 2024-25 §115BAC is the default. It is the default
    here because a caller that has not thought about the regime is asking the
    question that has an answer."""
    explicit = mt.compute_amt(adjusted_total_income_paise=5_00_00_000_00,
                              assessee="individual",
                              claimed_specified_deduction=True,
                              fy="2025-26", regime="old")
    implicit = mt.compute_amt(adjusted_total_income_paise=5_00_00_000_00,
                              assessee="individual",
                              claimed_specified_deduction=True, fy="2025-26")
    assert implicit == explicit


def test_the_itr_engine_passes_the_regime_it_already_knows():
    import inspect
    from domain.income_tax import itr_engine
    src = inspect.getsource(itr_engine)
    assert 'regime="new" if req.use_new_regime else "old"' in src


# ── IT-07: the surcharge ladder is the assessee's own ────────────────────────

def _amt_surcharge(assessee: str, income_paise: int) -> int:
    return mt.compute_amt(adjusted_total_income_paise=income_paise,
                          assessee=assessee, claimed_specified_deduction=True,
                          fy="2025-26", regime="old").surcharge_paise


def test_an_individual_is_not_surcharged_at_the_firms_rate():
    """At ₹6 crore the individual ladder is 37% and the firm's single bracket
    is 12% — 25 percentage points of the AMT, on a figure that decides whether
    the minimum tax or the ordinary tax is payable."""
    individual = _amt_surcharge("individual", 6_00_00_000_00)
    firm = _amt_surcharge("firm", 6_00_00_000_00)
    assert individual > firm
    # 18.5% of ₹6 crore is ₹1,11,00,000; 37% of that is ₹41,07,000.
    assert individual == 41_07_000_00
    assert firm == 13_32_000_00


def test_a_firm_keeps_its_own_single_bracket():
    """The 12%-above-₹1-crore bracket is right for a firm and stays."""
    assert _amt_surcharge("firm", 50_00_000_00) == 0
    assert _amt_surcharge("firm", 2_00_00_000_00) > 0


def test_an_llp_is_surcharged_like_a_firm_and_not_like_an_individual():
    assert _amt_surcharge("llp", 6_00_00_000_00) == _amt_surcharge("firm", 6_00_00_000_00)


# ── IT-29: an estimated index says so ────────────────────────────────────────

def test_a_notified_year_is_not_flagged():
    r = compute_capital_gains("property", date(2015, 5, 1), date(2025, 5, 1),
                              10_00_000_00, 30_00_000_00)
    assert r.indexation_is_estimated is False
    assert r.indexation_note == ""


def test_an_unnotified_sale_year_is_flagged_and_named():
    future = max(CII_BY_FY)
    beyond = f"{int(future[:4]) + 2}"
    r = compute_capital_gains("property", date(2015, 5, 1),
                              date(int(beyond), 5, 1), 10_00_000_00, 30_00_000_00)
    assert r.indexation_is_estimated is True
    assert "not notified" in r.indexation_note
    assert "overstates the gain" in r.indexation_note


def test_the_flag_is_a_different_fact_from_the_slab_estimate():
    """`is_slab_rate_estimate` is about the RATE. This is about the INDEX. A
    figure can be either, both or neither."""
    r = compute_capital_gains("property", date(2015, 5, 1), date(2025, 5, 1),
                              10_00_000_00, 30_00_000_00)
    assert r.is_slab_rate_estimate is False and r.indexation_is_estimated is False


def _with_2018_19_unread(monkeypatch):
    """Every year held has been read since 26-12-2026, so the rule is held on a year put back among the unread."""
    from domain.income_tax import capital_gains_engine as cg
    assert cg.CII_NOT_READ == frozenset() and cg.CII_READ_FROM_NOTIFICATION == frozenset(CII_BY_FY)
    monkeypatch.setattr(cg, "CII_READ_FROM_NOTIFICATION", cg.CII_READ_FROM_NOTIFICATION - {"2018-19"})


def test_an_index_held_but_not_read_off_its_notification_says_so(monkeypatch):
    """An answer indexed on a year entered before its own notification was read says which (POST-A-732). A held,
    read year says nothing; a not-yet-notified year keeps its own provisional note."""
    bought_in_2018_19 = ("property", date(2018, 5, 1), date(2025, 5, 1), 10_00_000_00, 30_00_000_00)
    assert compute_capital_gains(*bought_in_2018_19).index_source_note == ""
    _with_2018_19_unread(monkeypatch)
    unread = compute_capital_gains("property", date(2018, 5, 1), date(2025, 5, 1),
                                   10_00_000_00, 30_00_000_00)
    assert unread.index_source_note.startswith("The Cost Inflation Index for 2018-19 is in this")
    assert "not been read off its CBDT notification" in unread.index_source_note
    assert "Every other year's has been." in unread.index_source_note
    read = compute_capital_gains("property", date(2015, 5, 1), date(2025, 5, 1),
                                 10_00_000_00, 30_00_000_00)
    assert read.index_source_note == ""


def test_every_index_marked_read_is_the_figure_its_stored_notification_prints():
    """POST-A-767. The read set is exactly what the stored notifications print, each figure equal to the table's."""
    from pathlib import Path
    from domain.income_tax import capital_gains_engine as cg
    held = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "income-tax"
    printed: dict[str, set[int]] = {}
    for f in held.glob("cii-notification-*.txt"):
        for line in seams.text(f).splitlines():
            m = re.match(r"^\s*[“\"]?\d{1,2}\.?\s+(20\d\d-\d\d)\s+(\d{3})\b", line)
            if m:
                printed.setdefault(m.group(1), set()).add(int(m.group(2)))
    assert set(printed) == set(cg.CII_READ_FROM_NOTIFICATION)
    assert {fy: {cg.CII_BY_FY[fy]} for fy in printed} == printed
    assert not cg.CII_READ_FROM_NOTIFICATION & cg.CII_NOT_READ
    assert "(provisional)" in (held / "cii-notification-21-2023.txt").read_text()
    assert "(provisional)" not in (held / "cii-notification-39-2023.txt").read_text()


def test_the_provisional_note_says_a_first_notification_can_be_provisional_too():
    from domain.income_tax import capital_gains_engine as cg
    beyond = str(int(max(cg.CII_BY_FY)[:4]) + 1)
    note = compute_capital_gains("property", date(2015, 5, 1), date(int(beyond), 5, 1), 10_00_000_00, 30_00_000_00).indexation_note
    assert "can itself be provisional" in note and "use the final one" in note


def test_the_api_answer_carries_the_unread_index_sentence(monkeypatch):
    import routers.income_tax as it
    from models import income_tax_requests
    _with_2018_19_unread(monkeypatch)
    data = it.compute_capital_gains_endpoint(income_tax_requests.ComputeCapitalGainsRequest(
        asset_type="property", purchase_date=date(2018, 5, 1), sale_date=date(2025, 5, 1),
        purchase_cost_paise=10_00_000_00, sale_value_paise=30_00_000_00),
        {"firm_id": "f", "id": "u"})["data"]
    assert "2018-19" in data["index_source_note"]


def test_cii_is_notified_answers_what_cii_for_cannot():
    """`cii_for` returns an int either way — a missing year is not an error,
    it is a confidently wrong number."""
    assert cii_is_notified("2025-26") is True
    assert cii_is_notified("2099-00") is False
    assert cii_for("2099-00") == CII_BY_FY[max(CII_BY_FY)]


def test_the_register_stores_nothing_rather_than_a_provisional_index():
    src = seams.text("routers/income_tax.py")
    assert '"indexed_cost_paise": (None if result.indexation_is_estimated' in src, (
        "nothing recomputes a stored row, so an index written from an "
        "unnotified year is wrong the moment the notification lands — and "
        "wrong in the direction that overstates the gain")


def test_the_response_carries_the_flag_so_the_screen_can_say_so():
    src = seams.text("routers/income_tax.py")
    assert '"indexation_is_estimated": r.indexation_is_estimated' in src
    assert '"indexation_note": r.indexation_note' in src


# ── IT-30: the review endpoint is reachable, and the filing asks ─────────────

def test_the_computation_screen_marks_a_snapshot_reviewed():
    page = read_screen("app/clients/[id]/tax/computation/page.tsx")
    assert "/api/itr/snapshots/${snapshotId}/review" in page, (
        "the endpoint had no caller at all, so every snapshot's status was "
        "permanently 'draft' while this very panel rendered a green tick for "
        "'reviewed' — a state it had no way to reach")
    assert "Mark reviewed" in page


def test_a_filing_cannot_leave_draft_on_an_unreviewed_computation():
    from domain.income_tax import itr_workflow as wf
    stores.TAX_COMPUTATION_SNAPSHOTS["snap-1"] = {"id": "snap-1", "firm_id": "F", "status": "draft"}
    stores.ITR_FILINGS["fil-1"] = {
        "id": "fil-1", "firm_id": "F", "status": "draft",
        "computation_snapshot_id": "snap-1"}
    try:
        with pytest.raises(ValueError) as exc:
            wf.transition_itr_status("F", "fil-1", "review", "u1")
        assert "still 'draft'" in str(exc.value)
    finally:
        stores.TAX_COMPUTATION_SNAPSHOTS.pop("snap-1", None)
        stores.ITR_FILINGS.pop("fil-1", None)


def test_a_reviewed_computation_lets_the_filing_move():
    from domain.income_tax import itr_workflow as wf
    stores.TAX_COMPUTATION_SNAPSHOTS["snap-2"] = {"id": "snap-2", "firm_id": "F", "status": "reviewed"}
    stores.ITR_FILINGS["fil-2"] = {
        "id": "fil-2", "firm_id": "F", "status": "draft",
        "computation_snapshot_id": "snap-2"}
    try:
        out = wf.transition_itr_status("F", "fil-2", "review", "u1")
        assert out["status"] == "review"
    finally:
        stores.TAX_COMPUTATION_SNAPSHOTS.pop("snap-2", None)
        stores.ITR_FILINGS.pop("fil-2", None)


def test_a_filing_that_pins_no_snapshot_is_allowed_through():
    """`computation_snapshot_id` is nullable and always has been. A CA who
    computed outside this product and is recording the return here has no
    snapshot to pin, and refusing them would make the pin mandatory by
    accident."""
    from domain.income_tax import itr_workflow as wf
    stores.ITR_FILINGS["fil-3"] = {"id": "fil-3", "firm_id": "F", "status": "draft"}
    try:
        assert wf.transition_itr_status("F", "fil-3", "review", "u1")["status"] == "review"
    finally:
        stores.ITR_FILINGS.pop("fil-3", None)


def test_the_check_runs_only_on_the_way_out_of_draft():
    """Re-asking it in review would block the review → draft step a reviewer
    uses to send a return back."""
    from domain.income_tax import itr_workflow as wf
    stores.TAX_COMPUTATION_SNAPSHOTS["snap-4"] = {"id": "snap-4", "firm_id": "F", "status": "draft"}
    stores.ITR_FILINGS["fil-4"] = {
        "id": "fil-4", "firm_id": "F", "status": "review",
        "computation_snapshot_id": "snap-4"}
    try:
        assert wf.transition_itr_status("F", "fil-4", "draft", "u1")["status"] == "draft"
    finally:
        stores.TAX_COMPUTATION_SNAPSHOTS.pop("snap-4", None)
        stores.ITR_FILINGS.pop("fil-4", None)


# ── PAY-04: a draft run has deducted nothing ─────────────────────────────────

class _RunsDB:
    """The narrowest double that answers one question: which payroll_runs rows
    does the caller ask for? Not a general FakeDB — the point is the PREDICATE,
    and a double that ignores it could not show the defect."""

    def __init__(self, rows):
        self._rows = rows
        self._filters: dict = {}
        self._in: dict = {}
        #: The run ids the caller went on to fetch slips for. Empty means the
        #: run was filtered out — which is the whole assertion.
        self.slips_asked_for: list = []

    def table(self, name):
        assert name in ("payroll_runs", "payroll_slips", "payroll_opening_positions")
        self._name = name
        return self

    def select(self, *_a, **_k):
        return self

    def eq(self, col, val):
        self._filters[col] = val
        return self

    def in_(self, col, vals):
        self._in[col] = list(vals)
        return self

    def execute(self):
        if self._name == "payroll_opening_positions":
            # POST-A-082: the coverage read also asks for opening positions; none here.
            self._filters, self._in = {}, {}
            return type("R", (), {"data": []})()
        if self._name == "payroll_slips":
            self.slips_asked_for.extend(self._in.get("run_id", []))
            self._filters, self._in = {}, {}
            return type("R", (), {"data": []})()
        out = [r for r in self._rows
               if all(r.get(k) == v for k, v in self._filters.items())
               and all(r.get(k) in v for k, v in self._in.items())]
        self._filters, self._in = {}, {}
        return type("R", (), {"data": out})()


def _runs(*statuses):
    return [{"id": f"run-{i}", "firm_id": "F", "client_id": "C",
             "month": "2026-08", "status": st}
            for i, st in enumerate(statuses)]


def test_the_esi_continuation_read_reaches_an_unreleased_run():
    """POST-B-146 (the owner's decision of 1-12-2026). ESI Rule 50's continuation asks whether the employee was covered when the
    period began, which is a fact about their WAGES in the period, and a draft or a run in review records them. Read from released
    runs only (PAY-04), an employee covered in an earlier month whose run was not yet released dropped out of the continuation the
    month their wages crossed the ceiling, and ESI was under-deducted. Nothing is refused for the unreleased month."""
    from services.payroll import contributions
    for unreleased in ("draft", "review"):
        db = _RunsDB(_runs(unreleased))
        contributions._members_contributing_earlier_this_period(db, "F", "C", "2026-09")
        assert db.slips_asked_for == ["run-0"], f"a {unreleased!r} run must reach the slips read"


def test_the_esi_continuation_read_sees_a_released_one():
    """The counterpart, and the reason the double records what it was asked
    for: an empty ANSWER proves nothing on its own — the function returns the
    empty set both when it filtered the run out and when the run had no
    contributing slips. What separates them is whether the slips were fetched
    at all."""
    from services.payroll import attendance_sheet, contributions
    for released in attendance_sheet._PAYROLL_RELEASED:
        db = _RunsDB(_runs(released))
        contributions._members_contributing_earlier_this_period(db, "F", "C", "2026-09")
        assert db.slips_asked_for == ["run-0"], (
            f"a {released!r} run must reach the slips read")


def test_the_esi_continuation_read_leaves_out_runs_of_another_period_and_this_month():
    """Reading unreleased runs widens WHICH runs count, not WHEN: a run of the previous contribution period (March, for a
    September month) and this month's own run are still not earlier months of this period."""
    from services.payroll import contributions
    rows = [{"id": "march", "firm_id": "F", "client_id": "C", "month": "2026-03", "status": "draft"},
            {"id": "this-month", "firm_id": "F", "client_id": "C", "month": "2026-09", "status": "draft"}]
    db = _RunsDB(rows)
    contributions._members_contributing_earlier_this_period(db, "F", "C", "2026-09")
    assert db.slips_asked_for == []


def test_the_released_statuses_are_the_shared_pair():
    """Not a third spelling of the same idea: tds_return_service names the same
    pair _PAYROLL_POSTED, and migration 323 made RLS agree."""
    from services.payroll import attendance_sheet
    assert set(attendance_sheet._PAYROLL_RELEASED) == {"finalized", "paid"}


# ── FA-04: a first posting says what it forecloses ───────────────────────────

def test_the_first_posting_warns_about_the_months_it_forecloses():
    src = Path("routers/fixed_assets.py").read_text()
    assert "foreclosed_months" in src
    assert "foreclosure_notice" in src


def test_it_is_a_warning_and_not_a_refusal():
    """`test_the_first_ever_posting_may_start_at_any_month` pins the other
    half, correctly: an asset brought over from Tally mid-life already carries
    its accumulated depreciation and its first posting here is whatever month
    the CA takes over in. Refusing the skip would refuse every migrated asset,
    so this is the Rule 46(b) shape — warn, and say what it costs."""
    src = Path("routers/fixed_assets.py").read_text()
    start = src.index("foreclosed: list[str] = []")
    block = src[start:src.index("\n\n", start)]
    assert "raise HTTPException" not in block
    assert "_months_missing_before(purchase_month, period)" in block


def test_the_screen_renders_the_notice_as_a_warning_not_an_error():
    """A foreclosed month needs the CA's ATTENTION; it is not a failure.

    ── THIS ASSERTION NAMED A SPELLING AND WENT STALE ──────────────────────
    It required the literal `text-amber-700`. On 24-09-2026 the token pass
    renamed 1,291 byte-identical status utilities onto `state.*`, so the notice
    now reads `text-state-attention` — the SAME colour, rgb(180 83 9), verified
    in the built stylesheet — and this failed on a change that did not touch
    what it cares about.

    It survived that PR's CI only because the PR was frontend-only and the
    backend `scope` job short-circuited pytest, so it would have fired on the
    next unrelated change to `apps/api`. Which is how it was found.

    What the test is FOR is in its own name: attention, not problem. So it
    asserts that, in both vocabularies — the token is the destination and the
    raw shade is what the judgement half of the rename has not reached yet."""
    page = read_screen("components/fixed-assets/FixedAssetsWorkspace.tsx")
    assert "foreclosure_notice" in page
    assert "notices[r.asset_id]" in page
    near = page[page.index("notices[r.asset_id]") - 200:
                page.index("notices[r.asset_id]") + 200]
    assert ("text-state-attention" in near or "text-amber-700" in near), (
        "the foreclosure notice is not rendered in the attention colour: " + near[-120:]
    )
    assert "text-state-problem" not in near and "text-red-" not in near, (
        "the notice is rendered as a PROBLEM. Starting depreciation late is "
        "right and test-pinned — an asset brought over from Tally mid-life does "
        "exactly that — so the months it forecloses are a warning, not a failure."
    )


def test_an_employee_covered_in_an_unreleased_earlier_month_stays_covered_and_one_never_covered_does_not():
    """POST-B-146, end to end through the reads: August's run is still a draft. Asha contributed in it, so September keeps her in
    the scheme though her wages crossed the ceiling; Ravi's August slip carried no ESI (he joined above the ceiling), so nothing
    keeps him in. Before this change both read as not covered."""
    from services.payroll import contributions
    from tests.test_bank_matching import FakeDB
    db = FakeDB()
    db.store["payroll_opening_positions"] = []
    db.store["payroll_runs"] = [{"id": "aug", "firm_id": "F", "client_id": "C", "month": "2026-08", "status": "draft"}]
    db.store["payroll_slips"] = [{"id": "s1", "run_id": "aug", "employee_id": "asha", "esi_employee_paise": 15_000},
                                 {"id": "s2", "run_id": "aug", "employee_id": "ravi", "esi_employee_paise": 0}]
    assert contributions._members_contributing_earlier_this_period(db, "F", "C", "2026-09") == {"asha"}
