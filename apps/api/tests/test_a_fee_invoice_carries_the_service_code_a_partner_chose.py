"""POST-A-606: the practice's own fee invoices carry the service code (SAC) a Partner chose for the kind of service billed.

Every fee line used to carry 998211 from one constant, which a comment called "legal and accounting services". GSTN's HSN and SAC
master, stored at `docs/compliance/sources/gst-hsn-sac/sac-master.csv`, names 998211 "Legal advisory and representation services
concerning criminal law". The code is now carried on each billing schedule and each time bill, chosen from six codes the master
gives to a CA's kinds of service, with no default; a schedule with none makes no draft and is named in the run's answer.
"""
from __future__ import annotations

import csv
from pathlib import Path

import pydantic
import pytest
from fastapi import HTTPException

import services.billing_service as billing
from domain.billing import practice_sac
from tests import stores

ROOT = Path(__file__).resolve().parents[3]
MASTER = ROOT / "docs" / "compliance" / "sources" / "gst-hsn-sac" / "sac-master.csv"
ITS_CLIENTS = {"F1": ["PRACTICE_CLIENT_1"]}
# The practice's own client, whose catalogue a retainer is billed out of.
ITS_ROWS = {"firms": [{"id": "F1", "internal_client_id": "INT"}],
            "clients": [{"id": "INT", "firm_id": "F1", "client_name": "The practice", "is_internal": True, "state_code": "27"},
                        {"id": "PRACTICE_CLIENT_1", "firm_id": "F1", "client_name": "Acme", "state_code": "27"}],
            "service_catalogue": [{"id": "SVC-1", "firm_id": "F1", "client_id": "INT", "name": "Retainer", "kind": "service"}]}
PARTNER = {"firm_id": "F1", "role": "Partner", "auth_user_id": "p", "email": "p@f"}


@pytest.fixture(autouse=True)
def _clean():
    stores.BILLING_SCHEDULES.clear()
    stores.CLIENT_FIRM_CUSTOMER_LINKS.clear()
    stores.CLIENT_SALES_INVOICES.clear()
    yield
    stores.BILLING_SCHEDULES.clear()
    stores.CLIENT_FIRM_CUSTOMER_LINKS.clear()
    stores.CLIENT_SALES_INVOICES.clear()


def _master() -> dict[str, str]:
    with MASTER.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    return {r[0].strip(): r[1].strip() for r in rows if len(r) >= 2 and r[0].strip().isdigit()}


def _schedule(sac_code=None, next_run_date="2026-06-01"):
    data = {"client_id": "PRACTICE_CLIENT_1", "arrangement": "retainer", "cadence": "monthly", "amount_paise": 100000,
            "gst_rate": 18.0, "next_run_date": next_run_date, "service_id": "SVC-1"}
    if sac_code is not None:
        data["sac_code"] = sac_code
    return billing.create_schedule("F1", data, created_by="p")


# ── the codes are the master's ──────────────────────────────────────────────────────────────────────────────────────────

def test_each_offered_code_is_in_gstns_master_with_the_words_the_master_gives_it():
    master = _master()
    assert len(master) > 500, "the master was not read"
    for code, words in practice_sac.PRACTICE_SAC_CODES.items():
        assert master.get(code) == words, (code, words, master.get(code))


def test_the_retired_code_is_criminal_law_advice_in_the_master_and_is_not_offered():
    assert _master()["998211"] == "Legal advisory and representation services concerning criminal law"
    assert "998211" not in practice_sac.PRACTICE_SAC_CODES
    # "nowhere else classified" is not a kind of service a Partner can be said to have chosen
    assert not {"998224", "998229"} & set(practice_sac.PRACTICE_SAC_CODES)


def test_no_module_that_bills_a_fee_holds_a_code_of_its_own():
    import services.time_billing_service as tb
    assert not hasattr(billing, "CA_SERVICE_SAC")
    for module in (billing, tb):
        src = Path(module.__file__).read_text(encoding="utf-8")
        assert '"998211"' not in src and "'998211'" not in src, module.__name__


# ── a schedule carries the code a Partner chose ─────────────────────────────────────────────────────────────────────────

def test_a_schedule_is_made_only_with_a_code_the_product_offers():
    from routers.billing import BillingScheduleIn, BillingScheduleUpdateIn
    base = {"client_id": "C", "arrangement": "retainer", "cadence": "monthly", "amount_paise": 100000, "service_id": "S"}
    with pytest.raises(pydantic.ValidationError, match="Field required"):
        BillingScheduleIn(**base)
    for bad in ("", "  ", "998211", "99822", "998224"):
        with pytest.raises(pydantic.ValidationError):
            BillingScheduleIn(**base, sac_code=bad)
    assert BillingScheduleIn(**base, sac_code=" 998231 ").sac_code == "998231"
    # an edit may leave the code alone or give one, never clear it or give one the product does not offer
    assert BillingScheduleUpdateIn().sac_code is None
    assert BillingScheduleUpdateIn(sac_code="998223").sac_code == "998223"
    for bad in ("", "998211"):
        with pytest.raises(pydantic.ValidationError):
            BillingScheduleUpdateIn(sac_code=bad)


def _codes_on(invoice: dict) -> list:
    return [line["hsn_sac"] for line in stores.CLIENT_SALES_INVOICE_LINES if line["sales_invoice_id"] == invoice["id"]]


def test_the_draft_carries_the_schedules_own_code():
    for code in ("998221", "998232"):
        s = _schedule(code)
        inv = billing.generate_for_schedule("F1", s, PARTNER)["invoice"]
        assert _codes_on(inv) == [code]


def test_a_schedule_with_no_code_makes_no_draft_and_says_why():
    s = _schedule()
    with pytest.raises(HTTPException) as exc:
        billing.generate_for_schedule("F1", s, PARTNER)
    assert exc.value.status_code == 409 and exc.value.detail == practice_sac.NEEDS_A_CODE
    assert stores.CLIENT_SALES_INVOICES == [] and stores.CLIENT_FIRM_CUSTOMER_LINKS == [], "something was written for a schedule with no code"


def test_the_run_names_a_schedule_with_no_code_and_leaves_it_due():
    coded, bare = _schedule("998222"), _schedule()
    out = billing.run_due("F1", PARTNER, as_of="2026-06-15")
    assert [g["schedule_id"] for g in out["generated"]] == [coded["id"]]
    assert out["needs_code_count"] == 1 and out["needs_code"][0]["schedule_id"] == bare["id"]
    assert out["needs_code"][0]["reason"] == practice_sac.NEEDS_A_CODE and out["needs_code"][0]["period"] == "2026-06"
    still = next(s for s in billing.list_schedules("F1") if s["id"] == bare["id"])
    assert still["next_run_date"] == "2026-06-01", "a schedule with no code was moved past the period it never billed"


def test_a_fee_that_is_refused_is_named_and_does_not_stop_the_others(monkeypatch):
    """A client with an address and no State: which GST its fee bears is not known (POST-A-998), and the other clients are billed."""
    from fastapi import HTTPException
    one, other = _schedule("998221"), _schedule("998231")
    real = billing.generate_for_schedule

    def refuses_one(firm_id, schedule, user):
        if schedule["id"] == one["id"]:
            raise HTTPException(status_code=422, detail="No State is recorded for the customer.")
        return real(firm_id, schedule, user)
    monkeypatch.setattr(billing, "generate_for_schedule", refuses_one)
    out = billing.run_due("F1", PARTNER, as_of="2026-06-01")
    assert [r["schedule_id"] for r in out["generated"]] == [other["id"]]
    assert [(r["schedule_id"], r["reason"]) for r in out["refused"]] == [(one["id"], "No State is recorded for the customer.")]


def test_once_a_code_is_chosen_the_period_it_missed_is_billed_under_it():
    bare = _schedule()
    billing.run_due("F1", PARTNER, as_of="2026-06-15")
    billing.update_schedule("F1", bare["id"], {"sac_code": "998239"}, client_id=bare["client_id"])
    out = billing.run_due("F1", PARTNER, as_of="2026-06-15")
    assert out["needs_code_count"] == 0 and len(out["generated"]) == 1 and out["generated"][0]["period"] == "2026-06"
    inv = next(i for i in stores.CLIENT_SALES_INVOICES if i.get("billing_schedule_id") == bare["id"])
    assert _codes_on(inv) == ["998239"]


def test_the_codes_are_served_with_the_sentence_a_screen_shows():
    from routers.billing import sac_options
    out = sac_options(current_user=PARTNER)
    assert out["success"] is True
    assert [o["code"] for o in out["data"]["options"]] == list(practice_sac.PRACTICE_SAC_CODES)
    assert out["data"]["needs_a_code"] == practice_sac.NEEDS_A_CODE


# ── what stays as it was ────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_reprint_of_a_retired_fee_bill_prints_the_code_it_printed():
    """`fee_invoices` is read-only history: a reprint must match the bill as issued, so the retired engine's code stays, named."""
    from services import invoice_pdf_service
    assert invoice_pdf_service.RETIRED_FEE_ENGINE_SAC == "998211"


def test_the_column_holds_a_services_code_shape_and_existing_rows_stay_empty():
    sql = (Path(__file__).resolve().parents[1] / "migrations"
           / "840_a_billing_schedule_carries_the_service_code_a_partner_chose.sql").read_text(encoding="utf-8")
    assert "ADD COLUMN IF NOT EXISTS sac_code text;" in sql
    assert "CHECK (sac_code IS NULL OR sac_code ~ '^99[0-9]{4}$')" in sql
    assert "UPDATE" not in sql.upper().split("COMMENT ON")[0], "the migration fills a code nobody chose"
