"""The ESI / professional-tax remittance record, above the database.

Migration 365 states every rule as a CHECK constraint, and
test_365_statutory_remittances_pg.py proves the SQL enforces them. This file is
about the layer above: that a CA gets a SENTENCE rather than a constraint name,
and that the two rules the service adds on top — the contribution period and
the update-in-place — behave.
"""
from __future__ import annotations

import pytest

from domain.payroll.statutory import esi_contribution_period
from services import statutory_remittance_service as svc

FIRM, CLIENT = "f1", "c1"


class _Table:
    """The smallest PostgREST stand-in these calls need."""

    def __init__(self, store: list[dict]):
        self.store, self._filters, self._payload, self._op = store, [], None, None

    def select(self, _cols):
        self._op = "select"
        return self

    def insert(self, row):
        self._op, self._payload = "insert", row
        return self

    def update(self, row):
        self._op, self._payload = "update", row
        return self

    def eq(self, col, val):
        self._filters.append((col, val))
        return self

    def is_(self, col, _null):
        self._filters.append((col, None))
        return self

    def limit(self, _n):
        return self

    def _matches(self, row) -> bool:
        return all(row.get(c) == v for c, v in self._filters)

    def execute(self):
        if self._op == "insert":
            row = dict(self._payload)
            row.setdefault("id", f"r{len(self.store) + 1}")
            row.setdefault("deleted_at", None)
            self.store.append(row)
            return type("R", (), {"data": [row]})
        if self._op == "update":
            hit = [r for r in self.store if self._matches(r)]
            for r in hit:
                r.update(self._payload)
            return type("R", (), {"data": hit})
        return type("R", (), {"data": [r for r in self.store if self._matches(r)]})


class _DB:
    def __init__(self):
        self.rows: list[dict] = []
        self.entries: list[dict] = []

    def table(self, name):
        assert name in ("statutory_remittances", "journal_entries"), name
        return _Table(self.rows if name == "statutory_remittances" else self.entries)


@pytest.fixture()
def db():
    return _DB()


def _record(db, **over):
    args = dict(firm_id=FIRM, client_id=CLIENT, scheme=svc.ESIC,
                wage_month="2026-09", submitted_on="2026-10-14")
    args.update(over)
    return svc.record(db, **args)


# ── the contribution period is derived, and derived from ONE place ───────────

@pytest.mark.parametrize("month", [f"{y}-{m:02d}" for y in (2025, 2026, 2027)
                                   for m in range(1, 13)])
def test_the_contribution_period_matches_the_domain_rule(month):
    """DELEGATION, asserted. The rule lives in domain/payroll/statutory and ESI
    Rule 50's ceiling continuation depends on it; a second copy here would be a
    second thing to get wrong about October-to-March spanning a year boundary."""
    assert svc.contribution_period_for(month) == esi_contribution_period(month)


def test_january_belongs_to_the_period_that_began_last_october():
    """The case a naive implementation gets wrong: H2 spans the year end, so a
    January wage month is filed under the PREVIOUS year's H2."""
    assert svc.contribution_period_for("2027-01") == "2026-H2"


def test_an_esi_remittance_carries_the_period_without_being_told(db):
    row = _record(db, wage_month="2027-01")
    assert row["contribution_period"] == "2026-H2"


def test_a_pt_remittance_carries_no_period(db):
    row = _record(db, scheme=svc.PROFESSIONAL_TAX, state="Maharashtra")
    assert "contribution_period" not in row


@pytest.mark.parametrize("bad", ["2026-13", "26-09", "September", ""])
def test_a_malformed_month_is_refused_with_a_sentence(bad):
    with pytest.raises(svc.RemittanceError) as e:
        svc.contribution_period_for(bad)
    assert "YYYY-MM" in str(e.value)


# ── the refusals a CA should be able to read ─────────────────────────────────

def test_pt_without_a_state_says_why(db):
    with pytest.raises(svc.RemittanceError) as e:
        _record(db, scheme=svc.PROFESSIONAL_TAX)
    assert "STATE" in str(e.value)


def test_esi_with_a_state_says_why(db):
    with pytest.raises(svc.RemittanceError) as e:
        _record(db, state="Maharashtra")
    assert "central levy" in str(e.value)


def test_an_epf_entry_is_the_payment_and_the_return_keeps_its_own_record(db):
    with pytest.raises(svc.RemittanceError) as e:
        _record(db, scheme="epf")
    assert "Return File ID" in str(e.value) and "the money has gone" in str(e.value)


def test_paid_before_filed_is_refused(db):
    with pytest.raises(svc.RemittanceError):
        _record(db, status=svc.PAID, submitted_on="2026-10-14", paid_on="2026-10-01")


def test_a_negative_amount_is_refused(db):
    with pytest.raises(svc.RemittanceError) as e:
        _record(db, amount_paise=-1)
    assert "left the bank" in str(e.value)


# ── filing then paying is ONE remittance, not two ────────────────────────────

def test_recording_the_payment_updates_the_filing_in_place(db):
    first = _record(db)
    second = _record(db, status=svc.PAID, paid_on="2026-10-20",
                     challan_number="CH-1", amount_paise=45_00_00)
    assert second["id"] == first["id"], (
        "filing the return and paying the challan are two entries about ONE "
        "remittance; a second row would hit the unique index")
    assert len(db.rows) == 1
    assert db.rows[0]["status"] == svc.PAID
    assert db.rows[0]["challan_number"] == "CH-1"


def test_two_states_in_one_month_are_two_remittances(db):
    a = _record(db, scheme=svc.PROFESSIONAL_TAX, state="Maharashtra")
    b = _record(db, scheme=svc.PROFESSIONAL_TAX, state="Karnataka")
    assert a["id"] != b["id"], (
        "two authorities, two due dates, two challans — not a duplicate")
    assert len(db.rows) == 2


def test_esi_and_pt_for_one_month_do_not_collide(db):
    _record(db)
    _record(db, scheme=svc.PROFESSIONAL_TAX, state="Maharashtra")
    assert len(db.rows) == 2


def test_paid_without_a_date_defaults_to_the_filing_date(db):
    """ESIC generates the challan straight after the contribution is submitted,
    so one sitting is the common case — and the CHECK would otherwise refuse the
    row with nothing useful to say."""
    row = _record(db, status=svc.PAID, submitted_on="2026-10-14")
    assert row["paid_on"] == "2026-10-14"


# ── the link, and the question it answers ────────────────────────────────────

def test_a_paid_remittance_with_no_entry_is_reported_as_unlinked(db):
    _record(db, status=svc.PAID, paid_on="2026-10-20")
    assert [r["wage_month"] for r in
            svc.unlinked(db, firm_id=FIRM, client_id=CLIENT)] == ["2026-09"]


def test_linking_the_payment_clears_it_from_that_list(db):
    row = _record(db, status=svc.PAID, paid_on="2026-10-20")
    db.entries.append({"id": "je-1", "firm_id": FIRM, "client_id": CLIENT})
    assert svc.link_payment(db, firm_id=FIRM, client_id=CLIENT, remittance_id=row["id"],
                            journal_entry_id="je-1")
    assert svc.unlinked(db, firm_id=FIRM, client_id=CLIENT) == []


def test_a_remittance_of_another_client_is_neither_linked_nor_retracted(db):
    """The routes assert the client the caller NAMED; the service must act only on that client's remittance."""
    row = _record(db, status=svc.PAID, paid_on="2026-10-20")
    db.entries.append({"id": "je-1", "firm_id": FIRM, "client_id": "someone-else"})
    db.entries.append({"id": "je-2", "firm_id": FIRM, "client_id": "someone-else"})
    # the remittance is c1's; naming another client finds nothing
    assert not svc.link_payment(db, firm_id=FIRM, client_id="someone-else", remittance_id=row["id"],
                                journal_entry_id="je-2")
    assert not svc.retract(db, firm_id=FIRM, client_id="someone-else", remittance_id=row["id"])
    assert db.rows[0].get("journal_entry_id") is None and not db.rows[0].get("deleted_at")


def test_a_payment_cannot_be_linked_to_an_entry_of_another_client(db):
    row = _record(db, status=svc.PAID, paid_on="2026-10-20")
    db.entries.append({"id": "je-9", "firm_id": FIRM, "client_id": "someone-else"})
    with pytest.raises(svc.RemittanceError):
        svc.link_payment(db, firm_id=FIRM, client_id=CLIENT, remittance_id=row["id"], journal_entry_id="je-9")
    assert db.rows[0].get("journal_entry_id") is None


def test_a_remittance_only_filed_is_not_reported_as_unlinked(db):
    """Unlinked means PAID with no entry. A return that is merely filed has no
    payment to match yet, and reporting it would bury the real ones."""
    _record(db)
    assert svc.unlinked(db, firm_id=FIRM, client_id=CLIENT) == []


def test_retracting_is_a_soft_delete(db):
    row = _record(db)
    assert svc.retract(db, firm_id=FIRM, client_id=CLIENT, remittance_id=row["id"])
    assert db.rows, "the row must survive — the challan number is held nowhere else"
    assert db.rows[0]["deleted_at"]


# ── the write payload is checked against real Postgres, indirectly ───────────
#
# `record()` assembles its payload in Python — only the fields the CA actually
# supplied — so tests/_backend_query_parser.py cannot read it, and it counts as
# two of the unreadable references test_backend_columns_exist_pg.py budgets.
#
# The alternative was worse. Making the write literal means spelling the same
# fifteen-column dict at BOTH the insert and the update call, and two copies of
# a column list is the defect this codebase spends most of its guards on.
#
# So the blind spot is closed from the other end. `read()` names every column
# of this table in one literal select, which the pg check DOES verify against
# the real schema — and the test below asserts that every key `record()` can
# write appears in that list. Payload keys are a subset of the select list, and
# the select list is checked against Postgres; the chain is closed without
# duplicating anything.

def _payload_keys(db) -> set:
    """Every column name `record()` writes, across the branches that differ."""
    seen: set = set()

    class _Capturing(_Table):
        def insert(self, row):
            seen.update(row)
            return super().insert(row)

        def update(self, row):
            seen.update(row)
            return super().update(row)

    db.table = lambda name: _Capturing(db.rows)  # type: ignore[method-assign]

    # ESI, new: carries a contribution period and no state.
    svc.record(db, firm_id=FIRM, client_id=CLIENT, scheme=svc.ESIC,
               wage_month="2026-09", submitted_on="2026-10-14")
    # ESI, the same remittance paid: the UPDATE branch, with every evidence
    # field supplied.
    svc.record(db, firm_id=FIRM, client_id=CLIENT, scheme=svc.ESIC,
               wage_month="2026-09", submitted_on="2026-10-14",
               status=svc.PAID, paid_on="2026-10-20", challan_number="CH-1",
               challan_date="2026-10-20", amount_paise=45_00_00,
               run_id="run-1", notes="via net banking", recorded_by="u1")
    # PT: carries a state and no contribution period.
    svc.record(db, firm_id=FIRM, client_id=CLIENT,
               scheme=svc.PROFESSIONAL_TAX, wage_month="2026-09",
               state="Maharashtra", submitted_on="2026-10-14")
    return seen


def test_every_column_record_writes_is_one_the_reader_names(db):
    """The unreadable write payload, checked through the readable select.

    If this fails, a column was added to `record()` and not to `read()` — which
    would mean the pg column check never sees it, and a name that Postgres does
    not have would reach production as a silent PostgREST error.
    """
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).parent))
    from _backend_query_parser import scan_file  # noqa: E402

    module = (Path(__file__).parent.parent / "services"
              / "statutory_remittance_service.py")
    readable = {col for _f, rel, col in scan_file(module)[0]
                if rel == "statutory_remittances"}
    assert readable, "the parser found no readable columns — it has stopped working"

    unchecked = sorted(_payload_keys(db) - readable)
    assert not unchecked, (
        f"record() writes {unchecked}, which read() does not name — so the "
        f"pg column check never verifies them. Add them to read()'s select.")
