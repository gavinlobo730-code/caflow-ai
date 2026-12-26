"""The central list of due-date extensions (POST-B-324, migration 803): recorded on the platform pages from a notification that
was read, read by every firm, and applied to every obligation it covers, including the ones generated after it.

THE RULES UNDER TEST
    * an entry names an obligation the calendar keeps, periods in order, real state codes, a notification no later than today and
      what was read; each problem is said in words before anything is written;
    * every obligation type the generator writes can be extended;
    * an extension is recorded in the repository (domain/compliance/due_date_extensions.py, POST-A-653): each entry is one the
      calendar can apply and cites a stored notification that carries its number; the API writes the table into the list when it
      starts, withdraws what the table no longer holds, moves what changed, and does nothing twice; the platform only reads;
    * a firm reads the list (`compliance` `read`) and never writes it;
    * a client's newly generated obligations are given the live extensions' dates, and a failure to do so is named, not swallowed;
    * the database call names its firm and client where it has them, and mock mode moves nothing.
"""
from __future__ import annotations

import ast
import inspect
from datetime import date, timedelta
from pathlib import Path

import pytest

import routers.due_date_extensions as F
import routers.platform as P
import services.compliance_obligation_service as G
from core.ist_clock import ist_today
from services import due_date_extension_service as X

def _entry(**over) -> dict:
    """One entry, with every date relative to ONE reading of the Indian day. A value given as a function of that day is resolved
    against it here, so a run that is collected before midnight IST and run after it does not compare two different days."""
    today = ist_today()
    base = dict(obligation_type="GSTR3B", covers_from=date(2026, 10, 1), covers_to=date(2026, 10, 1), state_codes=None,
                extended_due_date=date(2026, 11, 30), notification="Notification No. 99/2026-Central Tax",
                notification_date=today - timedelta(days=2), read_from="the notification as published, read today",
                today=today)
    base.update({k: (v(today) if callable(v) else v) for k, v in over.items()})
    return base


@pytest.mark.parametrize("over, words", [
    (dict(obligation_type="GSTR-3B"), "not an obligation the calendar keeps"),
    (dict(covers_to=date(2026, 9, 1)), "cannot be before the first"),
    (dict(state_codes=[]), "Name at least one state"),
    (dict(state_codes=["27", "MH"]), "These are not state codes: MH"),
    (dict(notification_date=lambda today: today + timedelta(days=1)), "cannot be after today"),
    (dict(extended_due_date=date(2026, 9, 1)), "cannot be before the first period it covers begins"),
    (dict(notification="  "), "Cite the notification"),
    (dict(read_from=""), "Say what was read"),
])
def test_an_entry_that_cannot_be_applied_is_refused_in_words(over, words):
    assert words in (X.problem_with(**_entry(**over)) or "")


def test_a_good_entry_has_no_problem_and_a_state_limited_one_is_fine():
    assert X.problem_with(**_entry()) is None
    assert X.problem_with(**_entry(state_codes=["27", "29"])) is None


def test_every_obligation_type_the_generator_writes_can_be_extended():
    tree = ast.parse(Path(inspect.getsourcefile(G)).read_text(encoding="utf-8"))
    written = {n.args[0].value for n in ast.walk(tree)
               if isinstance(n, ast.Call) and getattr(n.func, "id", None) == "_spec" and n.args
               and isinstance(n.args[0], ast.Constant) and isinstance(n.args[0].value, str)}
    written |= set(G._PAYROLL_OBLIGATION_TYPE.values()) | set(G.RETURN_OBLIGATION_TYPES)
    assert len(written) >= 15, written
    assert written <= X.EXTENDABLE_OBLIGATION_TYPES, sorted(written - X.EXTENDABLE_OBLIGATION_TYPES)


# ── the repository is where an extension is recorded (POST-A-653) ──────────────────────────────────────────────────────────

from domain.compliance import due_date_extensions as R  # noqa: E402

SOURCES = Path(__file__).resolve().parents[3]


def _check(entry) -> None:
    """What every entry must be: one the calendar can apply, citing a stored notification that carries its own number, and saying
    which charged clocks the notification also moves (POST-A-624)."""
    assert isinstance(entry.also_moves, frozenset) and entry.also_moves <= R.CHARGED_CLOCKS, f"also_moves: {entry.also_moves}"
    assert X.problem_with(obligation_type=entry.obligation_type, covers_from=entry.covers_from, covers_to=entry.covers_to,
                          state_codes=list(entry.state_codes) if entry.state_codes else None,
                          extended_due_date=entry.extended_due_date, notification=entry.notification,
                          notification_date=entry.notification_date, read_from=entry.source, today=ist_today()) is None
    source = SOURCES / entry.source
    assert entry.source.startswith("docs/compliance/sources/") and source.is_file(), entry.source
    number = entry.notification.split(",")[0].split("dated")[0].strip()
    # CBIC prints the head in several shapes: "NOTIFICATION No. 26/2024–Central Tax", "Notification No.06/2020 – Central Tax", "No. 80 /2020".
    flat = lambda s: "".join(s.replace("–", "-").split()).lower()                                        # noqa: E731
    assert flat(number) in flat(source.read_text(encoding="utf-8")), (
        f"the stored text does not carry the notification's own number: {number!r}")


@pytest.mark.parametrize("entry", R.EXTENSIONS, ids=lambda e: f"{e.obligation_type}-{e.covers_from}")
def test_every_entry_the_repository_holds_is_one_the_calendar_can_apply_and_cites_a_stored_notification(entry):
    _check(entry)


def test_the_table_holds_what_was_read_and_the_entry_check_refuses_an_entry_with_no_stored_notification():
    """The table held nothing until CBDT Circular No. 07/2026 was read (POST-A-718): the AY 2026-27 return of the persons in Sl. No. 2
    of the Table in Explanation 2 to s.139(1), 31-10-2026 -> 21-11-2026, and the s.44AB audit report with it, 30-09-2026 ->
    21-10-2026. Each names the date it extends FROM, so a 31 July or 31 August return is not moved. Then the monthly GSTR-1 of April and
    May 2021, to the 26th (POST-A-763), from the monthly 11th only; and the monthly GSTR-3B of October 2024 for Maharashtra, 20-11-2024 ->
    21-11-2024 (POST-A-882); and the annual returns of FY 2017-18 (by State), 2018-19 and 2019-20 (POST-A-888); and September 2026's
    provident fund, 15-10-2026 -> 31-10-2026 (POST-A-906). The check above is real."""
    held = {(e.obligation_type, e.covers_from, e.extends_from, e.extended_due_date, e.also_moves) for e in R.EXTENSIONS}
    assert held == {("GSTR1", date(2021, 4, 1), date(2021, 5, 11), date(2021, 5, 26), frozenset({R.CLOCK_LATE_FEE})),
                    ("GSTR1", date(2021, 5, 1), date(2021, 6, 11), date(2021, 6, 26), frozenset({R.CLOCK_LATE_FEE})),
                    ("GSTR9", date(2017, 4, 1), date(2020, 1, 31), date(2020, 2, 5), frozenset({R.CLOCK_LATE_FEE})),
                    ("GSTR9", date(2017, 4, 1), date(2020, 1, 31), date(2020, 2, 7), frozenset({R.CLOCK_LATE_FEE})),
                    ("GSTR9", date(2018, 4, 1), date(2020, 3, 31), date(2020, 12, 31), frozenset({R.CLOCK_LATE_FEE})),
                    ("GSTR9", date(2019, 4, 1), date(2020, 12, 31), date(2021, 3, 31), frozenset({R.CLOCK_LATE_FEE})),
                    ("GSTR3B", date(2024, 10, 1), date(2024, 11, 20), date(2024, 11, 21), frozenset({R.CLOCK_LATE_FEE, R.CLOCK_INTEREST})),
                    ("EPF_DEPOSIT", date(2026, 9, 1), date(2026, 10, 15), date(2026, 10, 31), frozenset()),
                    ("ITR", date(2025, 4, 1), date(2026, 10, 31), date(2026, 11, 21), frozenset()),
                    ("TAX_AUDIT", date(2025, 4, 1), date(2026, 9, 30), date(2026, 10, 21), frozenset())}, held
    with pytest.raises(AssertionError):
        _check(_ext(source="docs/compliance/sources/no-such-notification.txt"))
    with pytest.raises(AssertionError):
        _check(_ext(obligation_type="GSTR-3B"))
    with pytest.raises(AssertionError, match="penalty"):
        _check(_ext(also_moves=frozenset({"penalty"})))


class _Table:
    def __init__(self, rows):
        self.rows, self.inserted, self.updated, self._q = rows, [], [], {}

    def select(self, *_a):
        return self

    def is_(self, *_a):
        return self

    def limit(self, *_a):
        return self

    def eq(self, k, v):
        self._q[k] = v
        return self

    def insert(self, row):
        self.inserted.append(row)
        return self

    def update(self, row):
        self.updated.append(row)
        return self

    def execute(self):
        return type("R", (), {"data": [r for r in self.rows if not r.get("withdrawn_at")]})()


class _Db:
    def __init__(self, rows):
        self.t = _Table(rows)

    def table(self, name):
        assert name == "due_date_extensions"
        return self.t


def _ext(**over):
    base = dict(obligation_type="GSTR3B", covers_from=date(2026, 10, 1), covers_to=date(2026, 10, 1),
                extended_due_date=date(2026, 11, 30), notification="Notification No. 99/2026-Central Tax",
                notification_date=date(2026, 11, 18), source="docs/compliance/sources/x.txt", read_on=date(2026, 11, 19),
                also_moves=frozenset())
    base.update(over)
    return R.Extension(**base)


def test_the_sync_records_what_the_repository_holds_and_withdraws_what_it_no_longer_holds(monkeypatch):
    stale = {"id": "old-1", "obligation_type": "GSTR1", "covers_from": "2026-09-01", "covers_to": "2026-09-01",
             "state_codes": None, "extended_due_date": "2026-10-20", "notification": "Notification No. 1/2026-Central Tax"}
    db = _Db([stale])
    moved = []
    monkeypatch.setattr(X, "_db", lambda: db)
    monkeypatch.setattr(X, "apply", lambda t=None, **k: moved.append(t) or 3)
    monkeypatch.setattr(R, "EXTENSIONS", (_ext(),))
    out = X.sync_from_repository("2026-12-07T10:00:00+05:30")
    assert out == {"recorded": 1, "withdrawn": 1, "moved": 6}
    (row,), (gone,) = db.t.inserted, db.t.updated
    assert row["recorded_by_email"] == R.RECORDED_BY and row["read_from"].startswith("docs/compliance/sources/x.txt")
    assert gone["withdrawn_by_email"] == R.RECORDED_BY and "repository" in gone["withdrawn_reason"]
    assert sorted(moved) == ["GSTR1", "GSTR3B"]


def test_the_sync_writes_the_date_an_extension_extends_from_and_treats_a_different_one_as_a_different_entry(monkeypatch):
    e = _ext(obligation_type="ITR", covers_from=date(2025, 4, 1), covers_to=date(2025, 4, 1),
             extended_due_date=date(2026, 11, 21), extends_from=date(2026, 10, 31))
    same_but_unqualified = {"id": "e-0", "obligation_type": "ITR", "covers_from": "2025-04-01", "covers_to": "2025-04-01",
                            "state_codes": None, "extended_due_date": "2026-11-21", "notification": e.notification,
                            "extends_from": None}
    db = _Db([same_but_unqualified])
    monkeypatch.setattr(X, "_db", lambda: db)
    monkeypatch.setattr(X, "apply", lambda *a, **k: 0)
    monkeypatch.setattr(R, "EXTENSIONS", (e,))
    assert X.sync_from_repository("now") == {"recorded": 1, "withdrawn": 1, "moved": 0}
    (row,) = db.t.inserted
    assert row["extends_from"] == "2026-10-31"


def test_the_on_the_spot_rule_moves_only_the_date_an_extension_extends_from():
    """Circular 07/2026 as held: the 31 October return of AY 2026-27 moves, a 31 July, 31 August or 30 November one does not, and
    neither does the next year's; the audit report's 30 September moves to 21 October."""
    fy = date(2025, 4, 1)
    assert R.in_force("ITR", fy, date(2026, 10, 31)) == date(2026, 11, 21)
    for rule in (date(2026, 7, 31), date(2026, 8, 31), date(2026, 11, 30)):
        assert R.in_force("ITR", fy, rule) == rule, rule
    assert R.in_force("ITR", date(2026, 4, 1), date(2027, 10, 31)) == date(2027, 10, 31)
    assert R.in_force("TAX_AUDIT", fy, date(2026, 9, 30)) == date(2026, 10, 21)
    for clock in (R.CLOCK_LATE_FEE, R.CLOCK_INTEREST):
        assert R.in_force("ITR", fy, date(2026, 10, 31), clock=clock) == date(2026, 10, 31), "the circular moves no charge"


def test_the_gstr3b_of_october_2024_is_a_day_later_for_a_monthly_filer_in_maharashtra_and_nobody_else():
    from domain import compliance_engine as ce
    from domain.compliance import dates_in_force as D
    for clock in (R.CLOCK_DEADLINE, R.CLOCK_LATE_FEE, R.CLOCK_INTEREST):
        assert D.gstr3b(2024, 10, ce.MONTHLY, "27", clock=clock) == date(2024, 11, 21), clock
    for state in ("20", "29", None):                       # Jharkhand's own half is not held; Karnataka; a State nobody recorded
        assert D.gstr3b(2024, 10, ce.MONTHLY, state) == date(2024, 11, 20), state
    assert D.gstr3b(2024, 9, ce.MONTHLY, "27") == date(2024, 10, 20) and D.gstr3b(2024, 11, ce.MONTHLY, "27") == date(2024, 12, 20)
    assert D.gstr3b(2024, 10, ce.QUARTERLY, "27") == ce.gstr3b_due_date(2024, 10, ce.QUARTERLY, "27"), "a quarterly filer keeps its own date"


def test_the_annual_returns_of_the_first_three_years_have_the_dates_their_notifications_ended_with():
    """06/2020 sets FY 2017-18's by State, 80/2020 FY 2018-19's and 04/2021 FY 2019-20's, each from the date the law gave before it."""
    from domain import compliance_engine as ce
    from domain.compliance import dates_in_force as D
    assert [ce.gstr9_due_date(y) for y in (2018, 2019, 2020, 2021)] == [date(2020, 1, 31), date(2020, 3, 31), date(2020, 12, 31), date(2022, 2, 28)]
    for clock in (R.CLOCK_DEADLINE, R.CLOCK_LATE_FEE):
        assert (D.gstr9(2018, "07", clock=clock), D.gstr9(2018, "27", clock=clock)) == (date(2020, 2, 5), date(2020, 2, 7))
        assert (D.gstr9(2019, clock=clock), D.gstr9(2020, clock=clock)) == (date(2020, 12, 31), date(2021, 3, 31))
    assert D.gstr9(2018) == date(2020, 1, 31), "a State nobody recorded keeps the section's own date"
    assert [D.gstr9_latest(y) for y in (2018, 2019, 2020, 2021, 2022)] == [
        date(2020, 2, 7), date(2020, 12, 31), date(2021, 3, 31), date(2022, 2, 28), date(2022, 12, 31)]


def test_every_state_and_union_territory_is_in_one_row_of_notification_06_2020_and_only_one():
    from core.validators import _VALID_STATE_CODES
    rows = [set(e.state_codes) for e in R.EXTENSIONS if e.obligation_type == "GSTR9" and e.state_codes]
    assert len(rows) == 2 and not rows[0] & rows[1]
    # 96 and 99 are no State: a foreign place of supply and the Centre's own jurisdiction.
    assert set(_VALID_STATE_CODES) - (rows[0] | rows[1]) <= {"96", "99"}, sorted(set(_VALID_STATE_CODES) - (rows[0] | rows[1]))


def test_a_reader_that_keeps_the_rules_date_says_the_return_date_was_extended():
    note = R.return_date_extended_note(2026, date(2026, 10, 31), "the date for Form 10-IEA")
    assert note and "Circular No. 07/2026" in note and "21 Nov 2026" in note and "31 Oct 2026 is used here" in note
    assert R.return_date_extended_note(2026, date(2026, 8, 31), "the date for Form 10-IEA") is None
    assert R.return_date_extended_note(2027, date(2027, 10, 31), "the date for Form 10-IEA") is None


def test_form_10iea_and_the_capital_gains_deposit_keep_the_rules_date_and_say_why():
    from domain.income_tax.regime_election import evaluate_election
    late = evaluate_election(wants_old_regime=True, has_business_income=True, financial_year_end=2026,
                             form_10iea_filed_on=date(2026, 11, 10), is_audit=True)
    assert late.due_date == date(2026, 10, 31) and late.election_is_available is False
    assert any("does not say whether the date for Form 10-IEA moves with it" in r for r in late.reasons), late.reasons
    unaudited = evaluate_election(wants_old_regime=True, has_business_income=True, financial_year_end=2026,
                                  form_10iea_filed_on=date(2026, 8, 1))
    assert not any("Circular" in r for r in unaudited.reasons)
    src = inspect.getsource(__import__("services.capital_gain_exemption_service", fromlist=["x"]).exemption_for_entry)
    assert "return_date_extended_note(" in src and "gaps=[*result.gaps, note]" in src


def test_a_second_sync_changes_nothing_and_mock_mode_does_nothing(monkeypatch):
    e = _ext()
    live = {"id": "e-1", "obligation_type": e.obligation_type, "covers_from": "2026-10-01", "covers_to": "2026-10-01",
            "state_codes": None, "extended_due_date": "2026-11-30", "notification": e.notification, "extends_from": None}
    db = _Db([live])
    monkeypatch.setattr(X, "_db", lambda: db)
    monkeypatch.setattr(X, "apply", lambda *a, **k: pytest.fail("nothing to move"))
    monkeypatch.setattr(R, "EXTENSIONS", (e,))
    assert X.sync_from_repository("now") == {"recorded": 0, "withdrawn": 0, "moved": 0}
    monkeypatch.setattr(X, "_db", lambda: None)
    assert X.sync_from_repository("now") == {"recorded": 0, "withdrawn": 0, "moved": 0}


def test_the_api_syncs_when_it_starts_and_the_platform_has_no_door_to_the_list():
    import main
    assert "sync_from_repository(" in inspect.getsource(main._boot_background)
    # The platform's own read of the list went with the product's platform page, its only reader (POST-B-351): an extension is recorded in
    # the repository from its notification, and every firm reads the list on its own route.
    assert not [r.path for r in P.router.routes if "due-date-extensions" in getattr(r, "path", "")]
    assert not hasattr(X, "record") and not hasattr(X, "withdraw"), "a second way in to the list"


def test_a_firm_reads_the_list_and_has_no_way_to_write_it(monkeypatch):
    asked = []
    monkeypatch.setattr(X, "listing", lambda *, include_withdrawn: asked.append(include_withdrawn) or [{"id": "e-1"}])
    out = F.list_due_date_extensions(include_withdrawn=False, current_user={"firm_id": "f", "role": "Executive"})["data"]
    assert out == {"rows": [{"id": "e-1"}], "total": 1} and asked == [False]
    assert 'rbac("compliance", "read")' in inspect.getsource(F.list_due_date_extensions)
    assert [r.methods for r in F.router.routes] == [{"GET"}], "the firm's router only reads"


def test_a_clients_new_obligations_take_the_live_extensions_and_a_failure_is_named(monkeypatch):
    called = []
    monkeypatch.setattr(X, "apply_for_client", lambda firm, client: called.append((firm, client)) or 3)
    assert G._apply_extensions("f-1", "c-1") is None and called == [("f-1", "c-1")]

    def broken(firm, client):
        raise RuntimeError("database away")
    monkeypatch.setattr(X, "apply_for_client", broken)
    monkeypatch.setattr(G, "capture_soft_failure", lambda *a, **k: called.append("reported"))
    assert G._apply_extensions("f-1", "c-1") == G.EXTENSION_NOT_APPLIED and called[-1] == "reported"
    out = {"generated": 1, "statutory_gaps": ["an earlier gap"]}
    G._note_extension_gap(out, G.EXTENSION_NOT_APPLIED)
    assert out["statutory_gaps"] == sorted(["an earlier gap", G.EXTENSION_NOT_APPLIED])


def test_each_generator_applies_the_extensions_last_and_only_when_it_made_something():
    for fn in (G.generate_for_engagement, G.generate_default_for_client, G.generate_for_the_practice):
        src = inspect.getsource(fn)
        assert "_note_extension_gap(out, _apply_extensions(" in src and "if generated else None)" in src, fn.__name__
        assert src.index("_note_extension_gap(out") > src.rindex('out["statutory_gaps"]') if 'out["statutory_gaps"]' in src \
            else True, f"{fn.__name__}: the extension gap is written before the list it joins and would be overwritten"


def test_the_database_call_names_its_firm_and_client_and_mock_mode_moves_nothing(monkeypatch):
    calls = []

    class _Db:
        def rpc(self, name, params):
            calls.append((name, params))
            return type("Q", (), {"execute": lambda self_: type("R", (), {"data": 5})()})()
    monkeypatch.setattr(X, "_db", lambda: _Db())
    assert X.apply_for_client("f-1", "c-1") == 5
    assert calls == [("apply_due_date_extensions", {"p_obligation_type": None, "p_firm_id": "f-1", "p_client_id": "c-1"})]
    monkeypatch.setattr(X, "_db", lambda: None)
    assert X.apply("GSTR3B") == 0 and X.listing(include_withdrawn=True) == []
