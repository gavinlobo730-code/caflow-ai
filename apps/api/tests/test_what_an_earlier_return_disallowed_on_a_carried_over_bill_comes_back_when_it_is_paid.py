"""s.43B(h) ON A BILL BROUGHT OVER FROM ANOTHER SYSTEM (POST-B-124).

Its expense was claimed in a year whose return was prepared elsewhere, so nothing is disallowed on it here. What that return DISALLOWED comes
back "in computing the income ... of that previous year in which such sum is actually paid". The CA states the amount on the bill; the books
hold the payments.
"""
from __future__ import annotations

from datetime import date

import pytest
from fastapi import HTTPException

import services.msme_43bh_service as svc
from domain.income_tax.section_43b_h import Payment, carried_over_release
from domain.reporting.export_builders import msme_43bh_document
from tests.test_the_43b_h_working_reads_the_purchase_ledger import CLIENT, FIRM, _DB, _Q

FY = "2025-26"


class _Writes(_Q):
    def update(self, row): self.row = row; return self

    def execute(self):
        row = getattr(self, "row", None)
        self.calls = self.calls or [{}]
        out = super().execute()
        for r in out.data if row is not None else []:
            r.update(row)
        out.data = [dict(r) for r in out.data]
        return out


class _Books(_DB):
    def table(self, name): return _Writes(self.store, name, self.calls)


def bill(bid="o1", day="2025-01-10", total=1_18_000, disallowed=None, **over):
    return {"id": bid, "firm_id": FIRM, "client_id": CLIENT, "vendor_id": "v1", "bill_no": f"OLD/{bid}", "bill_date": day, "status": "received",
            "total_paise": total, "taxable_amount_paise": total, "tds_paise": 0, "is_opening": True, "deleted_at": None,
            "disallowed_43b_h_paise": disallowed, **over}


def books(*bills, paid=(), status="micro"):
    return _Books({
        "vendors": [{"id": "v1", "firm_id": FIRM, "client_id": CLIENT, "name": "Acme Tools", "msme_status": status, "msmed_agreement_days": None}],
        "purchase_bills": list(bills),
        "purchase_payments": [{"id": f"p{i}", "firm_id": FIRM, "purchase_bill_id": b, "payment_date": d, "amount_paise": n, "is_reversed": False}
                              for i, (b, d, n) in enumerate(paid)],
        "purchase_payment_allocations": [], "fixed_assets": []})


def working(db, fy=FY):
    return svc.for_financial_year(db, FIRM, CLIENT, fy)


def test_a_stated_disallowance_comes_back_by_the_share_that_is_paid():
    db = books(bill(disallowed=1_00_000), paid=[("o1", "2025-06-01", 59_000), ("o1", "2026-05-01", 59_000)])
    this, following = working(db), working(db, "2026-27")
    assert (this["allowed_on_payment_paise"], this["carried_over_allowed_paise"], this["disallowed_paise"]) == (50_000, 50_000, 0)
    assert this["carried_over_bills"][0]["left_paise"] == 50_000
    assert following["allowed_on_payment_paise"] == 50_000 and following["carried_over_bills"][0]["allowed_before_paise"] == 50_000


def test_the_years_add_up_to_the_whole_and_never_to_a_paisa_more():
    pays = [Payment(date(2025, 5, 1), 33), Payment(date(2026, 5, 1), 33), Payment(date(2027, 5, 1), 34)]
    parts = [carried_over_release(disallowed_paise=1_000, owed_paise=100, bill_date=date(2025, 1, 1), payments=pays, financial_year=fy)
             for fy in ("2025-26", "2026-27", "2027-28")]
    assert [p["allowed_this_year_paise"] for p in parts] == [330, 330, 340] and parts[-1]["left_paise"] == 0


def test_the_year_that_disallowed_it_gives_nothing_back():
    out = carried_over_release(disallowed_paise=1_000, owed_paise=100, bill_date=date(2025, 1, 1), payments=[Payment(date(2025, 3, 1), 100)],
                               financial_year="2024-25")
    assert out["allowed_this_year_paise"] == 0


def test_a_bill_that_says_nothing_is_named_and_zero_is_an_answer():
    silent, none = working(books(bill())), working(books(bill(disallowed=0)))
    assert any("1 bill(s) carried over" in g for g in silent["gaps"])
    assert not any("carried" in g for g in none["gaps"])
    assert none["carried_over_bills"][0]["disallowed_paise"] == 0


def test_only_a_bill_the_clause_can_reach_is_asked_about():
    assert "carried_over_bills" not in working(books(bill(day="2023-03-31"))), "before FY 2023-24 there was no clause (h)"
    assert "carried_over_bills" not in working(books(bill(), status="medium"))
    assert "carried_over_bills" not in working(books(bill(deleted_at="2025-06-01")))
    assert working(books(bill(), status=None))["carried_over_bills"], "an unclassified supplier may be one it reaches"


def test_a_carried_over_bill_dated_in_the_year_itself_is_left_to_the_ca_in_words():
    gaps = working(books(bill(day="2025-05-01")))["gaps"]
    assert any("dated in FY 2025-26 itself" in g for g in gaps) and not any("do not say whether" in g for g in gaps)


def test_the_file_shows_the_bills_behind_the_figure():
    doc = msme_43bh_document(working(books(bill(disallowed=1_00_000), paid=[("o1", "2025-06-01", 59_000)])))
    table = next(t for t in doc.tables if "carried over from another system" in t.heading)
    assert table.rows[0].cells[-3:] == (0, 50_000, 50_000)


# ── the door ─────────────────────────────────────────────────────────────────

@pytest.fixture
def state(monkeypatch):
    def go(db, amount, bid="o1"):
        monkeypatch.setattr(svc, "privileged_for", lambda d: d)
        return svc.record_earlier_disallowance(db, firm_id=FIRM, client_id=CLIENT, bill_id=bid, disallowed_paise=amount)
    return go


def test_the_amount_is_stated_changed_and_taken_back(state):
    db = books(bill())
    assert state(db, 1_00_000)["disallowed_43b_h_paise"] is None
    assert db.store["purchase_bills"][0]["disallowed_43b_h_paise"] == 1_00_000
    assert state(db, None)["disallowed_43b_h_paise"] == 1_00_000
    assert db.store["purchase_bills"][0]["disallowed_43b_h_paise"] is None


@pytest.mark.parametrize("held,amount,code,said", [
    (bill(is_opening=False), 5, 422, "worked out from its own dates"),
    (bill(day="2023-03-31"), 5, 422, "begins with FY 2023-24"),
    (bill(), 1_18_001, 422, "₹1,180.00"),
    (bill(client_id="another"), 5, 404, "Bill not found"),
])
def test_what_cannot_be_true_is_refused_in_words(state, held, amount, code, said):
    with pytest.raises(HTTPException) as e:
        state(books(held), amount)
    assert e.value.status_code == code and said in e.value.detail
