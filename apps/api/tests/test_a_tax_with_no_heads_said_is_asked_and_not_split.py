"""Which GST it is, asked where no record can say (POST-A-998): who a bank line was paid to, who bought an asset, and where lost stock came from.

Each had a box that started unticked, and an unticked box split the tax as CGST and SGST on nobody's word. The physical count never asked at all: every shortage of goods on no
bill went back as CGST and SGST, and no screen said so.
"""
from __future__ import annotations

from decimal import Decimal

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from domain.gst import section_18_6 as s186
from domain.inventory import write_off_credit as woc
from models.banking import BankSplitLineIn, EntriesPassReadyIn, MatchingRuleIn, MatchingRuleUpdateIn, PassEntryIn

RULE = {"client_id": "C", "rule_name": "Charges", "description_pattern": "CHGS", "suggested_account_id": "A"}
DOORS = [
    (PassEntryIn, {}, "gst_rate_bps", "is_interstate"),
    (EntriesPassReadyIn, {"client_id": "C"}, "gst_rate_bps", "is_interstate"),
    (BankSplitLineIn, {"account_id": "A", "amount_paise": 100}, "gst_rate_bps", "gst_is_interstate"),
    (MatchingRuleIn, RULE, "suggested_gst_rate_bps", "suggested_is_interstate"),
]


@pytest.mark.parametrize("model,rest,rate,heads", DOORS, ids=[m.__name__ for m, *_ in DOORS])
def test_a_rate_on_a_bank_line_is_taken_only_with_which_gst_it_is(model, rest, rate, heads):
    with pytest.raises(ValidationError) as e:
        model(**rest, **{rate: 1800})
    assert "Say which GST this is" in str(e.value)
    for said in (True, False):
        assert getattr(model(**rest, **{rate: 1800, heads: said}), heads) is said
    # No tax, no heads: nothing is asked, and what is stored is a plain no.
    assert getattr(model(**rest, **{rate: 0}), heads) is False
    assert getattr(model(**rest), heads) is False


def test_a_rate_put_on_a_saved_rule_says_which_gst_and_taking_it_off_asks_nothing():
    with pytest.raises(ValidationError):
        MatchingRuleUpdateIn(suggested_gst_rate_bps=1800)
    assert MatchingRuleUpdateIn(suggested_gst_rate_bps=1800, suggested_is_interstate=True).suggested_is_interstate is True
    assert MatchingRuleUpdateIn(suggested_gst_rate_bps=None).suggested_is_interstate is None
    assert "suggested_is_interstate" not in MatchingRuleUpdateIn(rule_name="x").model_dump(exclude_unset=True)


# ── the sale of an asset ─────────────────────────────────────────

def _sale(**kw):
    return s186.compute(**{"credit_taken": s186.TaxHeads(cgst_paise=9_00, sgst_paise=9_00), "itc_was_taken": True, "invoice_date": "2025-04-01", "disposal_date": "2026-04-01",
                           "proceeds_paise": 118_00, "rate_bps": 1800, "is_supply": True, **kw})


def test_the_tax_on_the_sale_of_an_asset_waits_for_where_the_buyer_is():
    unsaid = _sale()
    assert s186.ASK_WHERE_THE_BUYER_IS in unsaid.gaps and unsaid.tax_on_transaction_value.total_paise == 0
    assert not any("does not say which head" in c for c in unsaid.caveats), "the heads are compared before the sale's own are known"
    assert _sale(is_interstate=True).tax_on_transaction_value.igst_paise == 18_00
    here = _sale(is_interstate=False).tax_on_transaction_value
    assert (here.cgst_paise, here.sgst_paise, here.igst_paise) == (9_00, 9_00, 0)


@pytest.mark.parametrize("kw", [{"rate_bps": 0}, {"proceeds_paise": 0}, {"is_supply": False}])
def test_a_sale_with_no_tax_is_not_asked(kw):
    assert s186.ASK_WHERE_THE_BUYER_IS not in _sale(**kw).gaps


# ── stock written off ────────────────────────────────────────────

def _lost(is_interstate, named=None):
    bill = woc.ItemOnBill("B", "B-22", "2026-05-01", Decimal(10), {"cgst_paise": 90_00, "sgst_paise": 90_00, "igst_paise": 0, "cess_paise": 0})
    return woc.worked(named or {}, {"B": bill}, quantity=Decimal(4), value_paise=400_00, rate_bps=1800, is_interstate=is_interstate)


def test_the_credit_on_goods_on_no_bill_is_in_no_head_until_somebody_says_where_they_were_bought():
    unsaid = _lost(None)
    assert (unsaid.unsaid_paise, unsaid.total_paise, set(unsaid.heads.values())) == (72_00, 0, {0})
    assert woc.ASK_WHERE_BOUGHT in woc.said(unsaid, is_interstate=None)[-1] and "CGST + SGST" not in " ".join(woc.said(unsaid, is_interstate=None))
    assert _lost(True).heads["igst_paise"] == 72_00 and _lost(True).unsaid_paise == 0
    assert (_lost(False).heads["cgst_paise"], _lost(False).heads["sgst_paise"]) == (36_00, 36_00)


def test_goods_on_a_bill_are_not_asked_about():
    """The bill says what was charged, head by head."""
    credit = _lost(None, {"B": Decimal(4)})
    assert (credit.unsaid_paise, credit.heads["cgst_paise"], credit.heads["sgst_paise"]) == (0, 36_00, 36_00)


# ── the physical count, through its own service ──────────────────

FIRM, CLIENT = "F1", "CL-1"


@pytest.fixture
def count(monkeypatch):
    """An open count sheet with one shortage of four, of goods on no bill, marked to give the credit back."""
    from services import inventory_service, period_lock_service, stock_count_service, stock_position_service
    from services.period_validation_service import period_validation_service
    from tests.e2e_harness import FakeDB
    db = FakeDB()
    db.seed("clients", {"id": CLIENT, "firm_id": FIRM, "state_code": "27"})
    db.seed("service_catalogue", {"id": "SVC", "firm_id": FIRM, "client_id": CLIENT, "name": "Copper pipe", "kind": "good", "unit": "MTR", "gst_rate_bps": 1800})
    db.seed("stock_count_sessions", {"id": "S", "firm_id": FIRM, "client_id": CLIENT, "count_date": "2026-06-30", "reference_no": "CNT/1", "status": "open", "notes": None, "posted_at": None})
    db.seed("stock_count_lines", {"id": "L", "session_id": "S", "firm_id": FIRM, "client_id": CLIENT, "service_catalogue_id": "SVC", "system_qty_units": "10", "counted_qty_units": "6",
                                  "reverse_itc": True, "itc_reversal_is_interstate": None, "notes": None})
    monkeypatch.setattr(stock_position_service, "position", lambda *a, **k: {"items": [{"service_catalogue_id": "SVC", "qty_units": "10"}]})
    monkeypatch.setattr(period_validation_service, "validate_posting_date", lambda *a, **k: None)
    monkeypatch.setattr(period_lock_service, "assert_open", lambda *a, **k: None)
    monkeypatch.setattr(inventory_service, "preview_issue_value", lambda *a, **k: 400_00)
    posted: list[dict] = []
    monkeypatch.setattr(inventory_service, "apply_stock_adjustment", lambda *a, **k: posted.append(k) or {"id": "M"})
    return db, stock_count_service, posted


def test_a_count_sheet_is_not_posted_until_it_says_where_the_goods_on_no_bill_were_bought(count):
    from routers.inventory import _count_plan_response
    db, service, posted = count
    session, plan = service.read_plan(db, firm_id=FIRM, session_id="S")
    shown = _count_plan_response(session, plan, service.credits_of(db, firm_id=FIRM, session=session, plan=plan))
    line = shown["lines"][0]
    assert (line["asks_where_bought"], line["will_post"], line["itc_reversal_is_interstate"]) == (True, False, None)
    assert woc.ASK_WHERE_BOUGHT in line["gaps"] and (shown["postable_count"], shown["blocked_count"]) == (0, 1)
    with pytest.raises(HTTPException) as e:
        service.post_session(db, firm_id=FIRM, session_id="S", actor_id="u1")
    assert e.value.status_code == 422 and e.value.detail == f"Copper pipe: {woc.ASK_WHERE_BOUGHT}"
    assert posted == [] and db.rows("stock_count_sessions")[0]["status"] == "open"

    service.save_counts(db, firm_id=FIRM, session_id="S", entries=[{"service_catalogue_id": "SVC", "itc_reversal_is_interstate": True}])
    session, plan = service.read_plan(db, firm_id=FIRM, session_id="S")
    shown = _count_plan_response(session, plan, service.credits_of(db, firm_id=FIRM, session=session, plan=plan))
    assert (shown["lines"][0]["asks_where_bought"], shown["lines"][0]["will_post"]) == (True, True), "an answer given can still be changed on the sheet"
    service.post_session(db, firm_id=FIRM, session_id="S", actor_id="u1")
    assert posted[0]["credit"].heads["igst_paise"] == 72_00


def test_saving_a_count_alone_does_not_answer_the_question(count):
    db, service, _posted = count
    service.save_counts(db, firm_id=FIRM, session_id="S", entries=[{"service_catalogue_id": "SVC", "counted_qty_units": 5}])
    assert db.rows("stock_count_lines")[0]["itc_reversal_is_interstate"] is None
