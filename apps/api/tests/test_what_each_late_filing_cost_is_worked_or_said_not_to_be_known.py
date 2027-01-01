"""Each late filing on a member's clients is given what the delay cost in fee and interest, or why it cannot be told (POST-B-344, its last measure).

The screen named the measure and said it was not worked out. The figures are the product's own engines', so what is tested here is which engine a filing takes,
from which saved facts, and that a missing fact is never a nil.
"""
from __future__ import annotations

from datetime import date

import pytest

import routers.team as T
import services.late_filing_cost_service as service
from domain.compliance_names import OBLIGATION_NAMES
from domain.income_tax import late_return_fee as itr_fee
from domain.practice import late_cost
from tests.e2e_harness import FakeDB

FIRM, ASHA, RAVI = "f1", "u-asha", "u-ravi"
GSTIN = "27AABCU9603R1ZN"


class _Db(FakeDB):
    """The in-memory database, with the one function the list comes from."""
    late: list[dict] = []

    def rpc(self, name, args):
        assert name == "team_late_filings" and args["p_firm_id"] == FIRM
        self.asked = args
        rows = self.late
        return type("Q", (), {"execute": lambda _self: type("R", (), {"data": rows})()})()


def _row(kind, start, end, due, filed, client="c1", entity="Private Limited", members=(ASHA,), **more):
    return {"id": f"{kind}-{start}-{client}", "client_id": client, "client_name": client.upper(), "entity_type": entity, "obligation_type": kind, "period_label": None,
            "period_start": start, "period_end": end, "due_date": due, "filed_date": filed, "closing_tds_challan_ids": None, "members": list(members), **more}


def _costs(db, *rows):
    db.late = list(rows)
    return [f["cost"] for f in service.late_filings(db, FIRM, "2026-04-01", "2027-03-31", None)]


JUNE_1 = _row("GSTR1", "2026-06-01", "2026-06-30", "2026-07-11", "2026-07-21")
JUNE_3B = _row("GSTR3B", "2026-06-01", "2026-06-30", "2026-07-20", "2026-07-30")


def _gstr1(db, taxable=10_00_000, gstin=GSTIN, status="submitted", **more):
    db.seed("gstr1_returns", {"id": f"g1-{gstin}", "firm_id": FIRM, "client_id": "c1", "gstin": gstin, "period": "062026", "return_type": "gstr1", "financial_year": "2026-27",
                              "total_taxable_paise": taxable, "total_tax_paise": taxable // 5, "status": status, **more})


def _gstr3b(db, cash=100_000_00, cgst=60_000_00):
    db.seed("gstr3b_returns", {"id": "g3", "firm_id": FIRM, "client_id": "c1", "gstin": GSTIN, "period": "062026", "status": "submitted", "cash_payable_paise": cash,
                               "summary_json": {"payment_by_head": {"payable": {"cgst": cgst}, "cash": {"igst": cash}}}})


def test_a_late_gstr_1_bears_fifty_rupees_a_day_and_a_nil_one_twenty():
    db = _Db()
    _gstr1(db)
    assert _costs(db, JUNE_1)[0]["fee_paise"] == 10 * 50_00
    db = _Db()
    _gstr1(db, taxable=0)
    assert _costs(db, JUNE_1)[0]["fee_paise"] == 10 * 20_00


def test_a_late_gstr_3b_bears_its_fee_and_interest_on_the_cash_part():
    db = _Db()
    _gstr3b(db)
    (cost,) = _costs(db, JUNE_3B)
    assert cost["fee_paise"] == 10 * 50_00
    assert cost["interest_paise"] == pytest.approx(100_000_00 * 18 * 10 / 36500, abs=1)
    assert cost["total_paise"] == cost["fee_paise"] + cost["interest_paise"]


def test_a_quarters_return_is_found_under_its_own_month_and_runs_from_the_quarters_date():
    db = _Db()
    _gstr3b(db)
    (cost,) = _costs(db, _row("GSTR3B", "2026-04-01", "2026-06-30", "2026-07-22", "2026-07-30"))
    assert cost["fee_paise"] == 8 * 50_00, "the 22nd, not the 20th"


def test_no_saved_return_and_two_registrations_have_no_figure_and_say_why():
    db = _Db()
    _gstr1(db, status="draft")
    (cost,) = _costs(db, JUNE_1)
    assert cost["total_paise"] is None and "No filed return is saved" in cost["why"]
    db = _Db()
    _gstr1(db)
    _gstr1(db, gstin="29AABCU9603R1ZJ")
    assert "more than one registration" in _costs(db, JUNE_1)[0]["why"]


def test_a_large_fee_with_no_turnover_recorded_is_not_known_and_a_recorded_one_is():
    late = {**JUNE_1, "filed_date": "2027-03-01"}
    db = _Db()
    _gstr1(db)
    (cost,) = _costs(db, late)
    assert cost["fee_paise"] is None and "between ₹2,000 and ₹10,000" in cost["why"] and "not recorded" in cost["why"]
    db.seed("client_gst_turnover", {"id": "t", "firm_id": FIRM, "client_id": "c1", "financial_year": "2025-26", "aggregate_turnover_paise": 3_00_00_000_00})
    (cost,) = _costs(db, late)
    assert cost["fee_paise"] == 5_000_00 and cost["why"] is None


def test_a_tds_statement_bears_two_hundred_a_day_up_to_its_tax():
    late = _row("TDS26Q", "2026-07-01", "2026-09-30", "2026-10-31", "2026-11-10")
    db = _Db()
    db.seed("tds_returns", {"id": "r", "firm_id": FIRM, "client_id": "c1", "return_type": "26Q", "financial_year": "2026-27", "quarter": "Q2", "status": "filed", "total_deductions_paise": 50_000_00})
    assert _costs(db, late)[0]["fee_paise"] == 10 * 200_00
    db.rows("tds_returns")[0]["total_deductions_paise"] = 1_500_00
    assert _costs(db, late)[0]["fee_paise"] == 1_500_00
    db.rows("tds_returns")[0]["quarter"] = "Q1"
    assert _costs(db, late)[0]["total_paise"] is None


def test_a_late_tds_deposit_costs_the_interest_its_challans_record_and_a_nil_there_is_not_nothing():
    late = _row("TDS_NON_SALARY_DEPOSIT", "2026-06-01", "2026-06-30", "2026-07-07", "2026-07-20", closing_tds_challan_ids=["ch1", "ch2"])
    db = _Db()
    for challan, interest in (("ch1", 900_00), ("ch2", 0), ("other", 5)):
        db.seed("tds_challans", {"id": challan, "firm_id": FIRM, "client_id": "c1", "interest_paise": interest})
    assert _costs(db, late)[0]["interest_paise"] == 900_00
    db.rows("tds_challans")[0]["interest_paise"] = 0
    (cost,) = _costs(db, late)
    assert cost["total_paise"] is None and "interest is charged for it" in cost["why"]


def test_a_payers_own_tax_statement_costs_what_was_worked_when_it_was_recorded():
    late = _row("TDS_CHALLAN_STATEMENT", "2026-06-01", "2026-06-30", "2026-07-30", "2026-08-10")
    db = _Db()
    assert "No filed return is saved" in _costs(db, late)[0]["why"]
    for i, (deducted, event, fee, interest) in enumerate((("2026-06-10", "2026-06-10", 2_200_00, 900_00), (None, "2026-06-20", 1_000_00, 0), ("2026-07-02", "2026-06-20", 7, 7))):
        db.seed("tds_challan_statements", {"id": f"s{i}", "firm_id": FIRM, "client_id": "c1", "status": "filed", "event_on": event, "deducted_on": deducted,
                                           "figures": {"prepared": {"late": {"fee_paise": fee, "interest_paise": interest}}}})
    cost = _costs(db, late)[0]
    assert (cost["fee_paise"], cost["interest_paise"]) == (3_200_00, 900_00), "the one deducted in July is July's"


@pytest.mark.parametrize("entity, income, fee", [
    ("Private Limited", 4_00_000_00, 1_000_00), ("Private Limited", 5_00_000_01, 5_000_00), ("LLP", 0, 1_000_00),
    ("Proprietorship", 9_00_000_00, 5_000_00), ("Proprietorship", 4_50_000_00, 1_000_00), ("Proprietorship", 2_00_000_00, None),
])
def test_an_income_tax_return_bears_the_fee_of_its_income_where_it_had_to_be_filed(entity, income, fee):
    late = _row("ITR", "2025-04-01", "2026-03-31", "2026-07-31", "2026-09-15", entity=entity)
    db = _Db()
    db.seed("itr_filings", {"id": "i", "firm_id": FIRM, "client_id": "c1", "financial_year": "2025-26", "return_type": "original", "status": "filed", "computation_snapshot_id": "s"})
    db.seed("tax_computation_snapshots", {"id": "s", "firm_id": FIRM, "client_id": "c1", "taxable_income_paise": income, "tax_liability_paise": 50_000_00, "tds_deducted_paise": 10_000_00, "advance_tax_paid_paise": 20_000_00})
    (cost,) = _costs(db, late)
    assert cost["fee_paise"] == fee and cost["interest_paise"] == 2 * 200_00, "1% a month or part on the Rs 20,000 still unpaid, two months"
    assert (cost["why"] is None) is (fee is not None)


def test_a_return_with_no_computation_attached_has_no_figure():
    db = _Db()
    db.seed("itr_filings", {"id": "i", "firm_id": FIRM, "client_id": "c1", "financial_year": "2025-26", "return_type": "original", "status": "filed", "computation_snapshot_id": None})
    (cost,) = _costs(db, _row("ITR", "2025-04-01", "2026-03-31", "2026-07-31", "2026-09-15"))
    assert cost["total_paise"] is None and "no computation is attached" in cost["why"]


def test_the_fee_reads_the_act_of_the_year_and_an_unread_year_has_none():
    ask = dict(always_files=True, exempt_up_to_paise=0)
    assert itr_fee.late_return_fee("2025-26", 1, **ask) == (1_000_00, "section 234F")
    assert itr_fee.late_return_fee("2026-27", 9_99_999_00, **ask) == (5_000_00, "section 428 of the Income-tax Act 2025")
    assert itr_fee.late_return_fee("2019-20", 1, **ask)[0] is None
    due = date(2027, 9, 30)
    assert [itr_fee.late_audit_report_fee("2026-27", due, d)[0] for d in (due, date(2027, 10, 30), date(2027, 10, 31))] == [0, 75_000_00, 1_50_000_00]
    assert itr_fee.late_audit_report_fee("2026-27", date(2027, 1, 31), date(2027, 2, 28))[0] == 75_000_00
    assert "penalty" in itr_fee.late_audit_report_fee("2025-26", due, due)[1]


def test_a_company_form_bears_a_hundred_a_day():
    db = _Db()
    assert _costs(db, _row("MCA_AOC4", "2025-04-01", "2026-03-31", "2026-10-29", "2026-11-18"))[0]["fee_paise"] == 20 * 100_00


def test_every_obligation_the_calendar_can_hold_has_an_engine_or_a_reason():
    generic = late_cost.no_figure("nothing named this").why
    silent = [k for k in OBLIGATION_NAMES if k not in service._ENGINES and late_cost.no_figure(k).why == generic]
    assert silent == ["TDS"], "the calendar's old general TDS row is the one with no reason of its own"
    assert not set(service._ENGINES) & set(late_cost.NO_FIGURE)


def test_a_members_total_leaves_out_and_counts_what_has_no_figure(monkeypatch):
    db = _Db()
    _gstr1(db)
    db.late = [JUNE_1, {**_row("EPF_DEPOSIT", "2026-06-01", "2026-06-30", "2026-07-15", "2026-07-20"), "members": [ASHA, RAVI]}]
    monkeypatch.setattr(T.db_provider, "service_db_or_none", lambda: db)
    monkeypatch.setattr(T.db_provider, "service_db", lambda: db)
    monkeypatch.setattr(T, "effective_client_ids", lambda user: {"c1"})
    out = T.team_late_filings(financial_year="2026-27", current_user={"firm_id": FIRM})["data"]
    assert db.asked["p_client_ids"] == ["c1"] and (db.asked["p_from"], db.asked["p_to"]) == ("2026-04-01", "2027-03-31")
    assert out["by_member"][ASHA] == {"late": 2, "with_a_figure": 1, "fee_paise": 500_00, "interest_paise": 0, "total_paise": 500_00}
    assert out["by_member"][RAVI]["with_a_figure"] == 0
    assert [f["what"] for f in out["filings"]] == ["GSTR-1", "EPF contribution"] and out["filings"][1]["cost"]["why"].startswith("EPFO works out")
