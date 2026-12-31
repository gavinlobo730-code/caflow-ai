"""
Five defects the 12 September probe pass found that no finding had recorded.
They are unrelated in subject and identical in shape: a value nobody
maintained, or a rule that was right for one pass through and wrong for the
second.

  1. A purchase bill dated in ANY financial year before the registry starts is
     withheld at the LATEST year's thresholds. `tds_rates_for` substitutes
     `LATEST_VERIFIED_TDS_FY` for a year it does not hold — for a year BEFORE
     it as well as after — and Finance Act 2025 RAISED most thresholds, so an
     earlier year is measured against a bar its own law had not lifted. §194J
     at ₹40,000 in FY 2024-25 comes back nil where ₹4,000 was due, and nothing
     says so. §40(a)(ia) disallows 30% of the expenditure, at assessment.

  2. The SECOND reverse of a payroll run gave nothing back, reopening PAY-08
     one cycle later. `_undo_loan_recoveries` skipped any loan whose id
     appeared among the run's `reversed` rows, so after finalise → reverse →
     finalise there were two `recovered` rows and one `reversed` row, and both
     recoveries were skipped: written down twice, restored once.

  3. The Fixed Assets Register tab read `fixed_assets` over PostgREST with no
     `deleted_at` filter while every backend read excludes them — so a deleted
     asset stayed in the grid and its cost stayed in the Gross Block, and the
     Delete dialog's "the asset leaves the register" was false. (Guarded in
     apps/web; recorded here because the rule is the backend's.)

  4. A quantity typed to four decimals was accepted while the column keeps
     three, and the MONEY was computed from the unrounded value (INV-09).

  5. `asset.get('asset_code', default)` on a NULLABLE column: a default
     substitutes only when the KEY is absent, so a NULL produced the literal
     reference `FA-DEPN-None-{period}` — the same reference for every code-less
     asset of a client in that month, which the posting kernel dedupes on.
"""
import pytest


# ---------------------------------------------------------------------------
# 1. The resident TDS registry's fallback, and the gap that now names it.
# ---------------------------------------------------------------------------
from domain.tds.section_rates import (                            # noqa: E402
    LATEST_VERIFIED_TDS_FY, TDS_RATES_BY_FY, fy_rate_gap,
    rates_are_verified, tds_rates_for,
)
from domain.tds.tds_computer import TDSComputer                    # noqa: E402
from pydantic import ValidationError

resolve_tds = TDSComputer().resolve_tds


def test_a_year_the_registry_does_not_hold_is_not_verified():
    assert rates_are_verified("2019-20") is False
    assert rates_are_verified("2019-20") is False
    # FY 2023-24 and FY 2024-25 are held, each read against its own Acts, since 25-12-2026 (POST-A-721).
    assert rates_are_verified("2024-25") is True and rates_are_verified("2023-24") is True


def test_the_latest_verified_year_is_verified_and_carries_no_gap():
    assert rates_are_verified(LATEST_VERIFIED_TDS_FY) is True
    assert fy_rate_gap(LATEST_VERIFIED_TDS_FY) is None


def test_a_year_carried_forward_is_held_but_not_verified(monkeypatch):
    from tests._an_unverified_year import an_unverified_tds_2026_27
    an_unverified_tds_2026_27(monkeypatch)
    # FY 2026-27 shares FY 2025-26's table by design. That is a different
    # problem from a year nobody holds, and it gets a different sentence.
    assert "2026-27" in TDS_RATES_BY_FY
    assert rates_are_verified("2026-27") is False
    gap = fy_rate_gap("2026-27")
    assert gap and "carried forward" in gap


def test_a_PAST_year_says_the_substitution_may_have_UNDER_deducted():
    # The direction matters and the sentence has to carry it: for a future year
    # last year's figures are an estimate, for a past year they are the wrong
    # law, and Finance Act 2025 moved the thresholds UP.
    gap = fy_rate_gap("2019-20")
    assert gap and "UNDER-deducted" in gap and "2019-20" in gap
    assert fy_rate_gap("2024-25") is None, "a year the registry now holds has no substitution to name"


def test_the_substitution_itself_is_unchanged_and_still_answers():
    # Refusing outright would make a late-entered prior-year bill unbookable.
    # The engine still answers; the gap is how the caller learns it substituted.
    assert tds_rates_for("2019-20") is TDS_RATES_BY_FY[LATEST_VERIFIED_TDS_FY]
    out = resolve_tds("194J", 40_000_00, fy="2019-20")
    assert out is not None                     # it answers rather than raising


def test_the_worked_example_that_makes_this_worth_a_gap():
    # FY 2025-26's §194J threshold is ₹50,000; before the Finance Act 2025 it was
    # ₹30,000. A ₹40,000 professional fee in an earlier year is below one and above
    # the other, so the substitution turns ₹4,000 of tax into nil — silently, until
    # the gap named it. FY 2019-20 is still substituted:
    out = resolve_tds("194J", 40_000_00, fy="2019-20")
    assert out.applies is False                # the wrong answer, still given
    assert fy_rate_gap("2019-20")              # and named
    # FY 2024-25, the year the finding met it in, is held since 25-12-2026
    # (POST-A-721) and gives the right answer with nothing to name.
    held = resolve_tds("194J", 40_000_00, fy="2024-25")
    assert held.applies is True and held.tds_paise == 4_000_00


# ---------------------------------------------------------------------------
# 2. The second reverse.
# ---------------------------------------------------------------------------
class _LoanRowsDB:
    """The one query `_undo_loan_recoveries` makes, answered from a list."""

    def __init__(self, rows):
        self._rows = rows

    def table(self, name):
        assert name == "payroll_loan_recoveries", name
        return self

    def select(self, *_a, **_k):
        return self

    def eq(self, *_a, **_k):
        return self

    def execute(self):
        class _R:
            data = self._rows
        return _R()


def _undo(monkeypatch, rows):
    """Run the undo over `rows` and return {loan_id: amount restored}."""
    from services.payroll import staff_loans
    restored: dict[str, int] = {}
    monkeypatch.setattr(
        staff_loans, "_restore_one_loan",
        lambda db, f, c, loan_id, amount, run_id, by: restored.__setitem__(
            loan_id, restored.get(loan_id, 0) + int(amount)))
    notes = staff_loans._undo_loan_recoveries(_LoanRowsDB(rows), "F", "C", "RUN-1")
    return restored, notes


def _row(loan, amount, kind):
    # `_record_loan_movement` signs from `kind`; these are what it would write.
    return {"loan_id": loan, "run_id": "RUN-1", "kind": kind,
            "amount_paise": amount if kind == "recovered" else -amount}


def test_one_cycle_gives_back_exactly_what_it_took(monkeypatch):
    restored, notes = _undo(monkeypatch, [_row("L1", 500000, "recovered")])
    assert restored == {"L1": 500000} and notes == []


def test_a_run_reversed_TWICE_without_re_finalising_gives_back_once(monkeypatch):
    # The case the first version got right, and it must stay right.
    restored, _ = _undo(monkeypatch, [
        _row("L1", 500000, "recovered"),
        _row("L1", 500000, "reversed"),
    ])
    assert restored == {}


def test_the_SECOND_correction_cycle_gives_back_the_second_recovery(monkeypatch):
    # finalise → reverse → finalise → reverse. Two recovered, one reversed.
    # The id-keyed skip saw "L1 has been reversed" and dropped BOTH recoveries,
    # leaving the loan written down 2x and restored 1x.
    restored, _ = _undo(monkeypatch, [
        _row("L1", 500000, "recovered"),
        _row("L1", 500000, "reversed"),
        _row("L1", 500000, "recovered"),
    ])
    assert restored == {"L1": 500000}


def test_a_third_cycle_stays_square(monkeypatch):
    restored, _ = _undo(monkeypatch, [
        _row("L1", 500000, "recovered"), _row("L1", 500000, "reversed"),
        _row("L1", 500000, "recovered"), _row("L1", 500000, "reversed"),
        _row("L1", 500000, "recovered"),
    ])
    assert restored == {"L1": 500000}


def test_two_loans_on_one_run_are_netted_separately(monkeypatch):
    restored, _ = _undo(monkeypatch, [
        _row("L1", 500000, "recovered"),
        _row("L2", 300000, "recovered"),
        _row("L1", 500000, "reversed"),
        _row("L1", 500000, "recovered"),
    ])
    assert restored == {"L1": 500000, "L2": 300000}


def test_a_partial_instalment_nets_rather_than_being_skipped(monkeypatch):
    # The apply path takes min(remaining, owed), so a second cycle can recover
    # a different amount from the first. A skip could not express that; a sum
    # does.
    restored, _ = _undo(monkeypatch, [
        _row("L1", 500000, "recovered"),
        _row("L1", 500000, "reversed"),
        _row("L1", 200000, "recovered"),
    ])
    assert restored == {"L1": 200000}


# ---------------------------------------------------------------------------
# 4. A quantity is stored to three decimals, so three is what may be typed.
# ---------------------------------------------------------------------------
from domain.quantity import QUANTITY_DECIMALS, quantity_violation   # noqa: E402
from models.inventory import StockAdjustmentIn                      # noqa: E402
from models.invoices import InvoiceLineIn, PurchaseBillLineIn       # noqa: E402


@pytest.mark.parametrize("q", [1, 1.5, 0.001, "1.234", 12345.678])
def test_three_decimals_or_fewer_is_accepted(q):
    assert quantity_violation(q) is None


@pytest.mark.parametrize("q", [1.2345, 0.0001, "1.23456"])
def test_a_fourth_decimal_is_refused_rather_than_rounded(q):
    problem = quantity_violation(q)
    assert problem and str(QUANTITY_DECIMALS) in problem


def test_something_that_is_not_a_number_is_refused_as_such():
    assert quantity_violation("x") == "Quantity must be a number."
    assert quantity_violation(float("nan")) == "Quantity must be a number."


def test_every_quantity_field_in_the_product_carries_the_rule():
    # One rule, three fields — the stock adjustment and both line models.
    for build in (
        lambda q: StockAdjustmentIn(client_id="C", adjustment_date="2026-04-10",
                                    quantity=q, direction="decrease", reason="damage"),
        lambda q: InvoiceLineIn(description="x", rate_paise=100, quantity=q,
                                service_catalogue_id="S1"),
        lambda q: PurchaseBillLineIn(description="x", rate_paise=100, quantity=q,
                                     service_catalogue_id="S1"),
    ):
        build(1.234)                                   # accepted
        with pytest.raises(ValidationError):
            build(1.2345)                              # refused


# ---------------------------------------------------------------------------
# 5. A nullable column and dict.get's default.
# ---------------------------------------------------------------------------
def test_a_null_asset_code_falls_back_to_the_id_not_to_the_string_None():
    # `dict.get(key, default)` substitutes only when the KEY IS ABSENT. Every
    # asset row HAS an `asset_code` key; a legacy one has it set to None. So
    # the default never fired and the reference read "FA-DEPN-None-2026-04" —
    # identical for every code-less asset of that client in that month, and the
    # posting kernel dedupes on (client_id, reference_no, entry_date).
    asset = {"id": "abcdef1234567890", "asset_code": None}
    assert (asset.get("asset_code", asset["id"][:8])) is None        # the bug
    assert (asset.get("asset_code") or asset["id"][:8]) == "abcdef12"  # the fix


# ---------------------------------------------------------------------------
# 6. PAY-05 — professional tax ticked with no state withheld nil, forever,
#    and raised no gap.
#
#    `classify_state("")` says "no state set, nothing withheld, NOT a gap", and
#    that is the right answer to a question about a state code: PT is withheld
#    only where somebody has said which state's law applies, and most employees
#    in the product have no PT at all.
#
#    It is the wrong answer once the CA has ticked `pt_applicable`. That tick
#    says this employee owes professional tax; leaving the state blank then
#    withholds ₹0 every month with no gap, no exception row, and nothing on the
#    payslip — and Article 276 leaves the EMPLOYER liable for what was not
#    deducted. The same blank field silenced the LWF gap beside it.
#
#    Fixed as a SECOND function rather than by changing the first: the
#    state-level answer is relied on elsewhere and pinned by
#    tests/test_pt_lwf_state_coverage.py, and the two questions genuinely have
#    different answers.
# ---------------------------------------------------------------------------
from domain.payroll.professional_tax import (                      # noqa: E402
    classify_for_employee, classify_state,
)


def test_a_blank_state_is_still_not_a_gap_as_a_question_about_a_STATE():
    # Unchanged, and it must stay unchanged — this is what the other callers
    # and the existing coverage test rely on.
    assert classify_state("").is_gap is False
    assert classify_state(None).is_gap is False


def test_a_blank_state_IS_a_gap_once_the_ca_has_ticked_pt():
    result = classify_for_employee(True, "")
    assert result.is_gap is True
    assert result.amount_paise == 0
    # The note says what happened and where the answer lies (the state), and cites no provision nobody has read (POST-A-539).
    assert "no state is recorded" in result.note and "set by each STATE" in result.note


def test_an_employee_with_no_pt_is_never_a_gap_whatever_the_state_says():
    for state in ("", None, "GJ", "MH"):
        assert classify_for_employee(False, state).is_gap is False


def test_a_modelled_state_is_computed_and_a_non_levying_one_is_a_real_zero():
    assert classify_for_employee(True, "MH").is_gap is False   # computed
    assert classify_for_employee(True, "DL").is_gap is False   # nothing due
    assert "does not levy" in classify_for_employee(True, "DL").note


def test_an_unmodelled_levying_state_is_still_the_gap_it_always_was():
    gujarat = classify_for_employee(True, "GJ")
    assert gujarat.is_gap is True and "Gujarat" in gujarat.note


def test_the_run_reports_the_blank_state_per_employee():
    from services.payroll import slip_gaps
    gaps = slip_gaps._statutory_gaps({"id": "E1", "name": "Asha",
                               "pt_applicable": True, "pt_state": ""})
    assert any("Asha" in g and "no state is recorded" in g for g in gaps)


def test_the_exception_list_blocks_professional_tax_on_it():
    from domain.payroll.exceptions import for_employee
    rows = for_employee({"id": "E1", "name": "Asha", "pt_applicable": True,
                         "pt_state": ""})
    pt = [r for r in rows if r["kind"] == "pt_state"]
    assert pt and pt[0]["blocks"] == "Professional tax"


# ---------------------------------------------------------------------------
# 7. IT-33 — the Income Tax hub's §211 calendar was four hardcoded strings.
#
#    The panel read "Advance Tax Installments — FY 2025-26" over "15 Jun 2025",
#    "15 Sep 2025", "15 Dec 2025" and "15 Mar 2026". Every one of those dates
#    had elapsed by the time this was written, and nothing on the page said so:
#    the four rows all showed "Due passed", which is the same thing the panel
#    shows in March of a year it IS right about. §211's dates have always been
#    derived from the FY by `compliance_engine.advance_tax_due_dates`; nothing
#    called it from the hub.
#
#    The dates are served beside `current_fy`, which the same endpoint already
#    returned, rather than computed in the browser: `current_fy` is IST, and a
#    browser west of India flips the financial year a day early on 31 March.
# ---------------------------------------------------------------------------
from datetime import date as _date                                 # noqa: E402

from domain.income_tax.statutory_rates import current_fy           # noqa: E402
from services.compliance_engine import advance_tax_due_dates       # noqa: E402


def _financial_years_payload():
    from routers.income_tax import supported_financial_years
    return supported_financial_years(current_user={"role": "Partner"})["data"]


def test_the_endpoint_serves_the_instalment_calendar():
    payload = _financial_years_payload()
    assert "current_fy_advance_tax" in payload, (
        "The hub has no other source for §211's dates; without this it falls "
        "back to a literal, which is what IT-33 is.")
    assert len(payload["current_fy_advance_tax"]) == 4


def test_the_calendar_is_for_the_year_the_same_response_names():
    payload = _financial_years_payload()
    fy = payload["current_fy"]                       # e.g. "2026-27"
    start_year = int(fy[:4])
    dates = [_date.fromisoformat(i["due_date"]) for i in payload["current_fy_advance_tax"]]
    # §211(1): 15 Jun, 15 Sep and 15 Dec of the FY, then 15 Mar of the next
    # calendar year — which is still the same financial year.
    assert dates == [
        _date(start_year, 6, 15), _date(start_year, 9, 15),
        _date(start_year, 12, 15), _date(start_year + 1, 3, 15),
    ]


def test_it_is_the_engine_s_own_answer_and_not_a_second_derivation():
    payload = _financial_years_payload()
    assert payload["current_fy_advance_tax"] == advance_tax_due_dates(
        int(current_fy()[:4]) + 1)


def test_the_cumulative_percentages_are_211_s_and_are_cumulative():
    payload = _financial_years_payload()
    assert [i["cumulative_percentage"] for i in payload["current_fy_advance_tax"]] \
        == [15, 45, 75, 100]


def test_the_per_instalment_step_the_screen_derives_is_15_30_30_25():
    # The screen renders the STEP, not the cumulative figure — the fourth
    # instalment is 25% of the estimate, not 100% of it. Derived from the
    # cumulative column so the two cannot disagree; pinned here because the
    # derivation is arithmetic the screen does and the input is ours.
    cumulative = [i["cumulative_percentage"] for i in _financial_years_payload()
                  ["current_fy_advance_tax"]]
    steps = [c - (0 if i == 0 else cumulative[i - 1]) for i, c in enumerate(cumulative)]
    assert steps == [15, 30, 30, 25]
    assert sum(steps) == 100


def test_no_date_in_the_calendar_is_hardcoded_anywhere_in_the_hub():
    """The literals IT-33 removed, by their exact spelling.

    A guard on the SPELLING rather than the rule, deliberately: the rule
    ("the hub must not hold a date") is unenforceable from here because the
    page is TypeScript, and these four strings are what actually shipped.

    Comments are stripped first, because the file explains what it removed by
    quoting it — the same trap as `_strip_comments` in
    test_direct_write_tables_are_role_guarded.py. Prose about a literal is not
    the literal.
    """
    import re
    from pathlib import Path
    page = (Path(__file__).resolve().parents[3] / "apps" / "web" / "app"
            / "income-tax" / "page.tsx")
    assert page.exists(), page
    text = page.read_text(encoding="utf-8")
    text = re.sub(r"/\*[\s\S]*?\*/", "", text)
    text = re.sub(r"^\s*//.*$", "", text, flags=re.M)
    for literal in ("15 Jun 2025", "15 Sep 2025", "15 Dec 2025", "15 Mar 2026",
                    "ADVANCE_TAX_INSTALLMENTS", "FY 2025-26"):
        assert literal not in text, (
            f"{literal!r} is back in the Income Tax hub. §211's dates and the "
            "financial year both come from the server (IT-33).")
