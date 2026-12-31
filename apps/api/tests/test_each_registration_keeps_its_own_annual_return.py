"""Each registration keeps its own annual return (POST-A-756).

CGST Act s.44 makes the annual return a duty of each registered person, and migration 390 keys the return store on the GSTIN, so a
client with two registrations holds two GSTR-9 drafts for a year. The save used to find the draft to replace by client and year
alone, so the second registration's save overwrote the first's; the read took no registration at all. Both are keyed on it now,
and a read that names none answers with the main registration's draft.
"""
from __future__ import annotations

import pytest

import routers.gst_workspace as gw
from models import gst_workspace_requests
from tests.e2e_harness import FakeDB, wire_e2e

FIRM = "firm-1"
CLIENT = "client-1"
MAIN = "27AAPFU0939F1ZV"      # checksum-valid (tests/fixtures/gstin.json)
OTHER = "24AAACC1206D1ZM"     # checksum-valid (tests/fixtures/gstin.json)
PARTNER = {"id": "ptr", "firm_id": FIRM, "auth_user_id": "auth-ptr", "email": "ptr@f.test", "role": "Partner"}


@pytest.fixture
def world(monkeypatch):
    d = FakeDB()
    monkeypatch.setenv("SUPABASE_URL", "https://fake.supabase.test")
    wire_e2e(monkeypatch, d, [gw])
    d.seed("clients", {
        "id": CLIENT, "firm_id": FIRM, "client_name": "Acme Industries",
        "legal_name": "Acme Industries Private Limited", "gstin": MAIN, "state_code": "27",
        "gst_filing_frequency": "monthly", "gst_registration_date": None,
        "gst_registration_type": None, "composition_category": None,
    })
    d.seed("firms", {"id": FIRM, "name": "F", "locked_financial_years": []})
    return d


def _save(gstin: str, taxable_paise: int):
    return gw.save_gstr9(gst_workspace_requests.GSTR9In(client_id=CLIENT, financial_year="2025-26", gstin=gstin,
                                    total_taxable_paise=taxable_paise), current_user=PARTNER)


def _drafts(world) -> dict:
    return {r["gstin"]: r["total_taxable_paise"] for r in world.rows("gstr1_returns") if r.get("return_type") == "gstr9"}


def test_a_second_registrations_save_does_not_replace_the_firsts(world):
    assert _save(MAIN, 500_00)["success"] is True
    assert _save(OTHER, 700_00)["success"] is True
    assert _drafts(world) == {MAIN: 500_00, OTHER: 700_00}
    # Saving one again replaces that registration's draft and no other.
    assert _save(MAIN, 550_00)["success"] is True
    assert _drafts(world) == {MAIN: 550_00, OTHER: 700_00}


def test_the_read_answers_for_the_registration_asked_and_the_main_one_unasked(world):
    _save(MAIN, 500_00)
    _save(OTHER, 700_00)

    def read(gstin=None):
        out = gw.get_gstr9(client_id=CLIENT, financial_year="2025-26", gstin=gstin, current_user=PARTNER)
        return out["data"] and (out["data"]["gstin"], out["data"]["total_taxable_paise"])

    assert read(OTHER) == (OTHER, 700_00)
    assert read(f"  {OTHER.lower()} ") == (OTHER, 700_00)
    assert read(MAIN) == (MAIN, 500_00)
    # Unasked, a client with drafts for two registrations is answered with the main one's, never whichever comes first.
    assert read() == (MAIN, 500_00)
    # A registration with no draft has none, rather than another registration's.
    assert read("29AAGCB7383J1Z4") is None


def test_a_client_with_one_draft_is_answered_with_it_unasked(world):
    _save(OTHER, 700_00)
    out = gw.get_gstr9(client_id=CLIENT, financial_year="2025-26", gstin=None, current_user=PARTNER)
    assert out["data"]["gstin"] == OTHER
