"""A due date worked out on the spot is the date in force, a recorded extension included (POST-A-624).

A recorded extension (`domain/compliance/due_date_extensions`) moves every STORED obligation through the database
(`public.apply_due_date_extensions`, migration 803). The dates worked out on the spot (the GST and TDS workspaces, the late fee and
interest working, the compliance and income-tax routers, the payroll hand-off, the MCA workspace, the risk register and the filing
walk-throughs) read `compliance_engine`'s rule alone, so after an extension a late fee could still be counted from the rule's date.

THE RULES UNDER TEST
    * `in_force` is the database's rule: its own type, a period start inside the span, a state it names (an unknown state is not
      reached by a state-limited one), later than the rule's date, the latest wins;
    * a late fee's or an interest's clock moves only for an extension whose notification says so (`also_moves`), and the answer
      then says the figure is charged from the rule's date;
    * for EVERY obligation the calendar's generator writes, the on-the-spot date of the same kind keys the extension by the same
      type and period start, so an extension of that one obligation moves it and an extension of the period beside it does not;
    * each reader returns the moved date (or the rule's, for a clock the notification does not move);
    * nothing outside the named places calls a rule function of an obligation an extension can move.
"""
from __future__ import annotations

import ast
from datetime import date, timedelta
from pathlib import Path

import pytest

from domain import compliance_engine as ce
from domain.compliance import dates_in_force as D
from domain.compliance import due_date_extensions as R
from services import compliance_obligation_service as G

API = Path(__file__).resolve().parents[1]


def _ext(kind: str, start: date, until: date, *, to: date | None = None, states=None, moves=frozenset()) -> R.Extension:
    return R.Extension(obligation_type=kind, covers_from=start, covers_to=to or start, extended_due_date=until,
                       notification="Notification No. 99/2026-Central Tax", notification_date=date(2026, 11, 18),
                       source="docs/compliance/sources/x.txt", read_on=date(2026, 11, 19), also_moves=frozenset(moves),
                       state_codes=states)


def _extend(monkeypatch, *exts: R.Extension) -> None:
    monkeypatch.setattr(R, "EXTENSIONS", tuple(exts))


# ── the rule ─────────────────────────────────────────────────────────────────────────────────────────────────────────────

OCT = date(2026, 10, 1)
RULE = date(2026, 11, 20)


def test_in_force_is_the_databases_rule():
    e = _ext("GSTR3B", OCT, date(2026, 11, 30))
    assert R.in_force("GSTR3B", OCT, RULE, extensions=(e,)) == date(2026, 11, 30)
    assert R.in_force("GSTR1", OCT, RULE, extensions=(e,)) == RULE, "another type"
    assert R.in_force("GSTR3B", date(2026, 11, 1), RULE, extensions=(e,)) == RULE, "a period outside"
    assert R.in_force("GSTR3B", OCT, date(2026, 12, 5), extensions=(e,)) == date(2026, 12, 5), "never earlier than the rule"
    later = _ext("GSTR3B", date(2026, 9, 1), date(2026, 12, 5), to=OCT)
    assert R.in_force("GSTR3B", OCT, RULE, extensions=(e, later)) == date(2026, 12, 5), "the latest wins"
    ka = _ext("GSTR3B", OCT, date(2026, 11, 30), states=("29",))
    assert R.in_force("GSTR3B", OCT, RULE, "29", extensions=(ka,)) == date(2026, 11, 30)
    assert R.in_force("GSTR3B", OCT, RULE, "27", extensions=(ka,)) == RULE
    assert R.in_force("GSTR3B", OCT, RULE, None, extensions=(ka,)) == RULE, "an unknown state is not reached"


def test_a_charged_clock_moves_only_where_the_notification_says_so():
    silent = _ext("GSTR3B", OCT, date(2026, 11, 30))
    fee_too = _ext("GSTR3B", OCT, date(2026, 11, 30), moves={R.CLOCK_LATE_FEE})
    assert R.in_force("GSTR3B", OCT, RULE, extensions=(silent,), clock=R.CLOCK_LATE_FEE) == RULE
    assert R.in_force("GSTR3B", OCT, RULE, extensions=(silent,), clock=R.CLOCK_INTEREST) == RULE
    assert R.in_force("GSTR3B", OCT, RULE, extensions=(fee_too,), clock=R.CLOCK_LATE_FEE) == date(2026, 11, 30)
    assert R.in_force("GSTR3B", OCT, RULE, extensions=(fee_too,), clock=R.CLOCK_INTEREST) == RULE
    with pytest.raises(ValueError):
        R.in_force("GSTR3B", OCT, RULE, extensions=(), clock="penalty")
    note = D.charged_from_note("late fee", date(2026, 11, 30), RULE)
    assert note and "30 Nov 2026" in note and "20 Nov 2026" in note and "does not say" in note
    assert D.charged_from_note("late fee", RULE, RULE) is None


# ── the generator and the on-the-spot dates key an obligation the same way ──────────────────────────────────────────────

FY = "2026-27"
FYE = 2027


def _on_the_spot(spec: dict, *, frequency: str, state: str | None, agm: date):
    """The on-the-spot date of the same kind of obligation as one the generator wrote."""
    kind, start = spec["obligation_type"], date.fromisoformat(spec["period_start"])
    end = date.fromisoformat(spec["period_end"])
    quarter = {4: "Q1", 7: "Q2", 10: "Q3", 1: "Q4"}.get(start.month)
    if kind == "GSTR1":
        return D.gstr1(end.year, end.month, frequency, state)
    if kind == "GSTR3B":
        return D.gstr3b(end.year, end.month, frequency, state)
    if kind == "PMT06":
        return D.pmt06(start.year, start.month, state)
    if kind == "GSTR9":
        return D.gstr9(FYE, state)
    if kind in D.TDS_RETURN_TYPES:
        return D.tds_return(quarter, FYE, kind, state)
    if kind in ("TDS_NON_SALARY_DEPOSIT", "TDS_SALARY_DEPOSIT"):
        return D.tds_deposit(start.year, start.month, kind, state)
    if kind == "EPF_DEPOSIT":
        return D.epf_deposit(start.year, start.month, state)
    if kind == "ESI_DEPOSIT":
        return D.esi_deposit(start.year, start.month, state)
    if kind == "ITR":
        return D.itr(FYE, is_audit=True, state_code=state)
    if kind == "TAX_AUDIT":
        return D.tax_audit_report(FYE, state)
    if kind == "ADVANCE_TAX":
        # each instalment's period start is its own rule date, as the generator writes it
        rules, in_force = ce.advance_tax_due_dates(FYE), D.advance_tax_due_dates(FYE, state)
        return next(date.fromisoformat(m["due_date"]) for r, m in zip(rules, in_force, strict=True) if r["due_date"] == start.isoformat())
    if kind.startswith("MCA_"):
        return D.mca_for_agm(agm, {"MCA_ADT1": "ADT-1", "MCA_AOC4": "AOC-4", "MCA_MGT7": "MGT-7"}[kind], state)
    raise AssertionError(f"no on-the-spot date for {kind}")


def _specs(frequency: str, state: str, agm: date) -> list[dict]:
    services = ("GST", "TDS", "Advance Tax", "ITR and Tax Audit", "ROC", "Payroll")
    out: list[dict] = []
    for s in services:
        out += G.obligations_for_service(s, FY, agm_date=agm.isoformat(), gst_frequency=frequency, gst_state_code=state,
                                         client_has_non_resident_vendors=True, entity_type="Private Limited")
    return out


@pytest.mark.parametrize("frequency, state", [(ce.MONTHLY, "27"), (ce.QUARTERLY, "27"), (ce.QUARTERLY, "09")])
def test_every_obligation_the_generator_writes_is_moved_by_its_own_extension_and_not_by_the_periods_beside_it(
        monkeypatch, frequency, state):
    agm = date(2027, 9, 28)
    specs = _specs(frequency, state, agm)
    kinds = {s["obligation_type"] for s in specs}
    assert {"GSTR1", "GSTR3B", "GSTR9", "TDS24Q", "TDS26Q", "TDS27Q", "TDS_NON_SALARY_DEPOSIT", "ITR", "TAX_AUDIT", "ADVANCE_TAX",
            "MCA_AOC4", "MCA_MGT7", "EPF_DEPOSIT", "ESI_DEPOSIT", "TDS_SALARY_DEPOSIT"} <= kinds, sorted(kinds)
    if frequency == ce.QUARTERLY:
        assert "PMT06" in kinds
    for spec in specs:
        kind, start, rule = spec["obligation_type"], date.fromisoformat(spec["period_start"]), date.fromisoformat(spec["due_date"])
        _extend(monkeypatch)
        assert _on_the_spot(spec, frequency=frequency, state=state, agm=agm) == rule, (kind, start, "the rule's date, nothing recorded")
        moved = rule + timedelta(days=9)
        _extend(monkeypatch, _ext(kind, start, moved, states=(state,)))
        assert _on_the_spot(spec, frequency=frequency, state=state, agm=agm) == moved, (kind, start)
        _extend(monkeypatch, _ext(kind, start - timedelta(days=1), moved), _ext(kind, start + timedelta(days=1), moved,
                                                                              to=start + timedelta(days=40)))
        assert _on_the_spot(spec, frequency=frequency, state=state, agm=agm) == rule, (kind, start, "the periods beside it")


def test_the_mca_year_is_the_calendars_own_rule_for_an_agm(monkeypatch):
    _extend(monkeypatch, _ext("MCA_AOC4", date(2026, 4, 1), date(2028, 6, 30)))
    for month in range(1, 13):
        agm = date(2027, month, 15)
        named = G.financial_year_of_agm(agm)
        if named is None:
            assert month < 4 and D.mca_for_agm(agm, "AOC-4") == ce.mca_due_date(agm, "AOC-4"), agm
        else:
            assert named == "2026-27" and D.mca_for_agm(agm, "AOC-4") == date(2028, 6, 30), agm


# ── each reader ──────────────────────────────────────────────────────────────────────────────────────────────────────────

NOV, MOVED = date(2026, 11, 1), date(2026, 12, 31)


def test_the_gst_workspace_shows_the_dates_in_force(monkeypatch):
    from services.gst_workspace import return_desk
    _extend(monkeypatch, _ext("GSTR1", NOV, MOVED), _ext("GSTR3B", NOV, MOVED))
    assert return_desk._gstr1_due_date("112026") == MOVED.isoformat()
    assert return_desk._gstr3b_due_date("112026") == MOVED.isoformat()
    assert return_desk._gstr1_due_date("122026") == "2027-01-11", "a period no extension covers keeps the rule's date"


class _Result:
    set_off_is_known = True
    cash_payable_igst = 10_000_00
    cash_payable_cgst = cash_payable_sgst = cash_payable_cess = 0
    outward_taxable_cgst = rcm_cgst = operator_cash_cgst = 0


def test_the_3b_interest_and_late_fee_run_from_their_own_clocks(monkeypatch):
    from services import gst_return_service as S
    from domain.gst import gstr3b_computer as C
    filed = date(2026, 12, 30)                      # after the rule's 20 December, before the extended 31 December
    _extend(monkeypatch, _ext("GSTR3B", NOV, MOVED))
    block = S.late_filing_block(_Result(), "112026", filed, frequency="monthly", state_code="27")
    assert block["due_date"] == MOVED.isoformat() and block["days_late"] == 0, "the date shown is the one in force"
    assert block["interest_total_paise"] > 0, "the notification does not move the interest, so it runs from 20 December"
    assert any("does not say it moves the interest" in c for c in block["caveats"])
    assert any("does not say it moves the late fee" in c for c in block["caveats"])
    assert C._interest_5_1(_Result(), "112026", filed)["iamt"] > 0
    _extend(monkeypatch, _ext("GSTR3B", NOV, MOVED, moves={R.CLOCK_INTEREST, R.CLOCK_LATE_FEE}))
    block = S.late_filing_block(_Result(), "112026", filed, frequency="monthly", state_code="27")
    assert block["interest_total_paise"] == 0 and not any("does not say" in c for c in block["caveats"])
    assert C._interest_5_1(_Result(), "112026", filed)["iamt"] == 0


def test_the_tds_deposit_dates_are_in_force_and_the_interest_keeps_its_own_clock(monkeypatch):
    from services import tds_deposit_state_service as St
    from services import tds_deposit_worksheet_service as Ws
    from domain.tds import deposit_due
    oct_ = date(2026, 10, 1)
    _extend(monkeypatch, _ext("TDS_NON_SALARY_DEPOSIT", oct_, date(2026, 11, 20)))
    assert St._due_date_of(date(2026, 10, 9)) == date(2026, 11, 20)
    window = Ws.month_window(2026, 10)
    assert window["due"] == date(2026, 11, 20) and window["interest_due"] == date(2026, 11, 7)
    row = {"section": "194J", "transaction_date": "2026-10-10", "tds_paise": 1_000_00,
           "payment_amount_paise": 10_000_00, "challan_date": "2026-11-15", "status": "deposited"}
    sheet = deposit_due.build([row], month="2026-10", due_date=window["due"], as_at=date(2026, 12, 1),
                              interest_due_date=window["interest_due"], interest_note="said")
    assert sheet.totals["interest_paise"] > 0 and sheet.as_dict()["interest_note"] == "said"
    sheet = deposit_due.build([row], month="2026-10", due_date=window["due"], as_at=date(2026, 12, 1))
    assert sheet.totals["interest_paise"] == 0, "where the interest's clock is the date in force, a deposit before it is on time"


def _user():
    return {"id": "u-1", "firm_id": "f-1", "role": "Partner", "auth_user_id": "a-1"}


def test_the_compliance_calculators_give_the_dates_in_force(monkeypatch):
    from routers import compliance as Cr
    apr = date(2026, 4, 1)
    _extend(monkeypatch, _ext("GSTR1", NOV, MOVED), _ext("GSTR9", apr, date(2028, 1, 31)), _ext("ITR", apr, date(2027, 9, 15)),
            _ext("TAX_AUDIT", apr, date(2027, 10, 15)), _ext("EPF_DEPOSIT", NOV, MOVED), _ext("TDS26Q", date(2026, 10, 1),
                                                                                             date(2027, 2, 28)),
            _ext("TDS24Q", date(2026, 10, 1), date(2027, 2, 28)), _ext("TDS27Q", date(2026, 10, 1), date(2027, 2, 28)),
            _ext("TDS27EQ", date(2026, 10, 1), date(2027, 2, 28)), _ext("ADVANCE_TAX", date(2026, 12, 15), date(2026, 12, 31)))
    out = Cr.calculate_due_dates(2026, 11, current_user=_user())["data"]
    assert out["gstr1_due_date"] == MOVED.isoformat() and out["gstr9_due_date"] == "2028-01-31"
    assert out["itr_due_date"] == "2027-09-15" and out["itr_due_date_basis"].endswith("by a recorded notification.")
    assert [i["due_date"] for i in out["advance_tax_schedule"]][2] == "2026-12-31"
    audit = Cr.tax_audit_due_dates(financial_year="2026-27", current_user=_user())["data"]
    assert audit["report_due_date"] == "2027-10-15"
    month = Cr.payroll_deposit_due_dates(2026, 11, current_user=_user())["data"]
    assert {d["label"]: d["due_date"] for d in month["deposits"]}["EPF contribution"] == MOVED.isoformat()
    assert {r["quarter"]: r["due_date"] for r in month["returns"]}["Q3"] == "2027-02-28"
    _extend(monkeypatch, _ext("TDS26Q", date(2026, 10, 1), date(2027, 2, 28)))
    month = Cr.payroll_deposit_due_dates(2026, 11, current_user=_user())["data"]
    assert {r["quarter"]: r["due_date"] for r in month["returns"]}["Q3"] == "2027-01-31", (
        "a list that names no form shows the earliest date in force, not the one form's extension")


def test_section_234a_runs_from_the_interests_own_clock():
    resolved = {"due_date": "2027-07-31", "basis": "Explanation 2(b)."}
    e = _ext("ITR", date(2026, 4, 1), date(2027, 9, 15))
    old = R.EXTENSIONS
    try:
        R.EXTENSIONS = (e,)
        assert D.itr_resolved(resolved, 2027)["due_date"] == "2027-09-15"
        assert D.itr_resolved(resolved, 2027)["rule_due_date"] == "2027-07-31"
        assert D.itr_resolved(resolved, 2027, clock=R.CLOCK_INTEREST) is resolved
    finally:
        R.EXTENSIONS = old
    assert D.itr_resolved(resolved, 2027) is resolved, "nothing recorded: the answer unchanged"


def test_the_mca_workspace_shows_the_dates_in_force(monkeypatch):
    from routers import mca_workspace as M
    monkeypatch.setattr(M, "assert_client_access", lambda *a, **k: None)
    _extend(monkeypatch, _ext("MCA_AOC4", date(2026, 4, 1), date(2027, 12, 31)))
    out = M.mca_calendar(client_id="c-1", agm_date="2027-09-28", current_user=_user())["data"]
    rows = {f["form_type"]: f["due_date"] for f in out["calendar"]}
    assert rows["AOC-4"] == "2027-12-31" and rows["MGT-7"] == "2027-11-27"


# ── nothing outside the named places goes back to the rule's date ─────────────────────────────────────────────────────────

#: The engine's rule functions for an obligation an extension can move.
RULES = {"gstr1_due_date", "gstr3b_due_date", "pmt06_due_date", "gstr9_due_date", "itr_due_date", "tax_audit_report_due_date",
         "tds_return_due_date", "tds_return_due_dates_for_fy", "tds_deposit_due_date", "epf_deposit_due_date",
         "esi_deposit_due_date", "payroll_deposit_due_dates", "advance_tax_due_dates", "mca_due_date", "professional_tax_dates",
         "professional_tax_date_for_month"}

#: Where a rule's date is read on purpose, and why.
KEEPS_THE_RULE = {
    "domain/compliance_engine.py": "the rules themselves",
    "services/compliance_engine.py": "the rules, re-exported",
    "domain/compliance/dates_in_force.py": "asks the rule, then the extensions",
    "services/compliance_obligation_service.py": "the generator stores the rule's date and the database moves it (migration 803)",
    "scripts/seed_demo_firm.py": "writes the calendar's stored rows, which the database moves",
    "domain/income_tax/regime_election.py": "Form 10-IEA's date: whether an extension moves it is a reading of each notification",
}


def _rule_calls(tree: ast.AST) -> set[str]:
    found = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom) and (n.module or "").endswith("compliance_engine"):
            found |= {a.name for a in n.names if a.name in RULES}
        elif isinstance(n, ast.Call):
            f = n.func
            name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", None)
            if name in RULES and not (isinstance(f, ast.Attribute) and getattr(f.value, "id", None) in ("D", "dates_in_force")):
                found.add(name)
    return found


def test_no_reader_outside_the_named_places_takes_the_rules_date():
    offenders, seen = {}, set()
    for path in sorted(API.rglob("*.py")):
        rel = path.relative_to(API).as_posix()
        if rel.startswith(("tests/", "migrations/")) or "/node_modules/" in rel:
            continue
        calls = _rule_calls(ast.parse(path.read_text(encoding="utf-8")))
        if calls:
            seen.add(rel)
            if rel not in KEEPS_THE_RULE:
                offenders[rel] = sorted(calls)
    assert not offenders, f"read the date in force through domain/compliance/dates_in_force instead: {offenders}"
    assert set(KEEPS_THE_RULE) <= seen | {"services/compliance_engine.py"}, sorted(set(KEEPS_THE_RULE) - seen)


def test_every_date_in_force_passes_its_clock_on():
    """A helper that asked `in_force` without its `clock` would answer the deadline for a late fee: found while writing this."""
    tree = ast.parse((API / "domain/compliance/dates_in_force.py").read_text(encoding="utf-8"))
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "id", None) == "in_force"]
    assert len(calls) >= 12, len(calls)
    assert all(any(k.arg == "clock" for k in n.keywords) for n in calls), [n.lineno for n in calls
                                                                         if not any(k.arg == "clock" for k in n.keywords)]


def test_the_guard_sees_each_spelling():
    for src in ("from services.compliance_engine import gstr3b_due_date",
                "from domain.compliance_engine import itr_due_date as x",
                "ce.tds_deposit_due_date(2026, 10)", "compliance_engine.mca_due_date(a, 'AOC-4')"):
        assert _rule_calls(ast.parse(src)), src
    assert not _rule_calls(ast.parse("dates_in_force.gstr3b(2026, 11)\nD.payroll_deposit_due_dates(2026, 11)"))
