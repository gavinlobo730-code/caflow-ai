"""A client's MAIN GST registration records what kind it is and the day it ended (POST-A-851 and POST-A-900, 26-12-2026).

WHAT WAS WRONG
    An end date could be recorded on an ADDITIONAL registration only. A client with one GSTIN that was cancelled was refused the true date its final return
    was filed on, the refusal did not say why, and the calendar went on owing returns for months after the registration had ended. And no screen could say
    what kind of registration the main one is: `clients.gst_registration_type` was written by the API alone, so a composition dealer with one GSTIN could
    not be recorded as one from the product, and the CMP-08 and GSTR-4 built for it were never offered.

WHAT IS HELD HERE
    The end date reaches the registration the rules read; the calendar stops after it (and says GSTR-10 is not on it); the refusal names GSTN's two
    exceptions and what to record; the client's edit takes the fields, refuses an end before the beginning, clears them and brings the calendar in line.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi import HTTPException

import routers.clients as clients_router
import services.compliance_obligation_service as ob
from domain.gst import registrations as reg
from models.client import ClientCreate, ClientUpdate
from services import client_gst_registration_service as regs
from services.gst_filing_record_service import FILING_TYPE_GSTR1, FILING_TYPE_GSTR3B, FiledDateRefused, checked_filed_date

ITS_CLIENTS = {"f1": ["c1"]}

ROOT = Path(__file__).resolve().parents[3]
GSTIN, FY = "27AAPFU0939F1ZV", "2026-27"
CLIENT = {"id": "c1", "firm_id": "f1", "client_name": "Acme", "entity_type": "Proprietorship", "pan": "AAPFU0939F", "gstin": GSTIN, "state_code": "27",
          "gst_filing_frequency": "monthly", "gst_registration_type": "regular", "gst_registration_date": "2024-04-01", "is_internal": False}


# ── the registration carries the day ────────────────────────────────────────

def test_the_main_registration_carries_the_day_it_ended_and_a_final_return_may_then_be_recorded():
    live, ended = reg.primary_of(CLIENT), reg.primary_of({**CLIENT, "gst_registration_end_date": "2026-09-12"})
    assert live.effective_to is None and ended.effective_to == "2026-09-12"
    assert checked_filed_date(FILING_TYPE_GSTR1, "2026-09-15", period="092026", registrations=(ended,)) == "2026-09-15"
    with pytest.raises(FiledDateRefused):
        checked_filed_date(FILING_TYPE_GSTR1, "2026-09-15", period="092026", registrations=(live,))


def test_every_read_of_the_client_for_its_registrations_asks_for_the_column():
    import inspect
    assert "gst_registration_end_date" in regs.CLIENT_COLUMNS
    assert "gst_registration_end_date" in inspect.getsource(regs._client)


def test_a_document_dated_after_the_end_is_still_taken_under_the_main_registration():
    ended = {**CLIENT, "gst_registration_end_date": "2026-09-12"}
    assert reg.for_document(ended, [], None, on="2026-11-01").gstin == GSTIN


# ── the refusal's words ─────────────────────────────────────────────────────

def test_the_refusal_names_gstns_exceptions_for_the_return_that_has_them():
    def said(filing_type, period, **k):
        with pytest.raises(FiledDateRefused) as e:
            checked_filed_date(filing_type, "2026-10-05", period=period, **k)
        return e.value.sentence
    assert "casual taxable person and for a registration being cancelled" in said(FILING_TYPE_GSTR1, "102026")
    assert "cancelled inside the quarter files earlier" in said(FILING_TYPE_GSTR3B, "102026", frequency="quarterly")
    assert said(FILING_TYPE_GSTR3B, "102026").endswith("ended on 31 Oct 2026."), "a monthly GSTR-3B has neither exception, so none is offered"


# ── the calendar ────────────────────────────────────────────────────────────

def _months(specs, kind):
    return [s["period_start"][:7] for s in specs if s["obligation_type"] == kind]


@pytest.mark.parametrize("frequency,kind,ended,expected", [
    ("monthly", "GSTR1", "2026-06-12", ["2026-04", "2026-05", "2026-06"]),
    ("monthly", "GSTR3B", "2026-06-30", ["2026-04", "2026-05", "2026-06"]),
    ("quarterly", "GSTR1", "2026-07-01", ["2026-04", "2026-07"]),
    ("quarterly", "PMT06", "2026-07-01", ["2026-04", "2026-05", "2026-07"]),
])
def test_no_period_that_began_after_the_registration_ended_is_owed(frequency, kind, ended, expected):
    assert _months(ob._gst_obligations(FY, frequency, "27", registered_until=date.fromisoformat(ended)), kind) == expected


def test_the_years_annual_return_stays_and_a_later_year_owes_nothing():
    ended = date(2026, 6, 12)
    assert _months(ob._gst_obligations(FY, "monthly", "27", registered_until=ended), "GSTR9") == ["2026-04"]
    assert ob._gst_obligations("2027-28", "monthly", "27", registered_until=ended) == []


@pytest.mark.parametrize("kind,form", [(reg.COMPOSITION, "CMP08"), (reg.CASUAL, "GSTR1"), *reg.MONTHLY_RETURN_OF.items()])
def test_every_kind_of_registration_stops_at_its_end(kind, form):
    specs = ob._gst_obligations(FY, "monthly", "27", date(2026, 4, 1), kind, None, date(2026, 5, 20))
    assert specs and max(s["period_start"] for s in specs if s["obligation_type"] == form) <= "2026-05-20"


def test_the_calendar_says_the_final_return_is_not_on_it_and_why():
    act = " ".join((ROOT / "docs/compliance/sources/gst-acts/cgst-act-2017-consolidated-to-2022-09-28.txt").read_text(encoding="utf-8").split())
    assert "shall furnish a final return within three months of the date of cancellation or date of order of cancellation, whichever is later" in act
    note = ob.final_gst_return_note(FY, date(2026, 6, 12))
    assert "ended on 12 Jun 2026" in note and "GSTR-10" in note and "s.45" in note
    assert ob.final_gst_return_note("2027-28", date(2026, 6, 12)) is None and ob.final_gst_return_note(FY, None) is None


# ── the client's edit ───────────────────────────────────────────────────────

def _edit(body: dict, existing: dict | None = None):
    row = dict(existing or CLIENT)
    with patch("routers.clients.client_repo") as repo, patch("routers.clients.log_event"), \
            patch("services.compliance_obligation_service.generate_due") as generate:
        repo.find_by_id.return_value = row
        repo.update.side_effect = lambda cid, updates, firm_id=None: (row.update(updates), row)[1]
        clients_router.update_client(client_id="c1", body=ClientUpdate(**body), current_user={"role": "Partner", "firm_id": "f1", "auth_user_id": "a", "email": "e"})
        return repo.update.call_args.args[1], generate.call_count


@pytest.mark.parametrize("body", [{"gst_registration_end_date": "2026-09-12"}, {"gst_registration_type": "composition"},
                                  {"gst_registration_date": "2026-04-01"}, {"gst_filing_frequency": "quarterly"}])
def test_a_change_to_the_registration_brings_the_calendar_in_line_at_once(body):
    sent, generated = _edit(body)
    assert {k: str(getattr(v, "value", v)) for k, v in sent.items()} == body and generated == 1


@pytest.mark.parametrize("body", [{"notes": "x"}, {"gst_registration_type": "regular", "gst_filing_frequency": "monthly", "gst_registration_date": "2024-04-01"}])
def test_an_edit_that_changes_nothing_about_the_registration_leaves_the_calendar_alone(body):
    assert _edit(body)[1] == 0


def test_an_end_recorded_by_mistake_is_taken_away():
    sent, generated = _edit({"gst_registration_end_date": None}, {**CLIENT, "gst_registration_end_date": "2026-09-12"})
    assert sent == {"gst_registration_end_date": None} and generated == 1


def test_a_registration_cannot_end_before_it_began_whichever_day_is_being_changed():
    for body, existing in (({"gst_registration_end_date": "2024-03-31"}, None),
                           ({"gst_registration_date": "2026-10-01"}, {**CLIENT, "gst_registration_end_date": "2026-09-12"})):
        with pytest.raises(HTTPException) as refused:
            _edit(body, existing)
        assert refused.value.status_code == 422 and "before it took effect on" in refused.value.detail
    with pytest.raises(HTTPException):
        clients_router.create_client(ClientCreate(client_name="X", entity_type="Proprietorship", pan="AAPFU0939F", gst_registration_date="2026-04-02",
                                                  gst_registration_end_date="2026-04-01"), current_user={"firm_id": "f1"})


def test_the_form_offers_the_type_from_the_servers_list_and_both_days():
    web = (ROOT / "apps/web/components/MainGstRegistrationFields.tsx").read_text(encoding="utf-8")
    form = (ROOT / "apps/web/components/ClientFormModal.tsx").read_text(encoding="utf-8")
    assert "<MainGstRegistrationFields" in form and "clientGstRegistrations.kinds()" in web
    for name in ("gst_registration_type", "composition_category", "gst_registration_date", "gst_registration_end_date"):
        assert name in web and name in form
    written = [k for k in reg.REGISTRATION_TYPES if k not in ("regular", "composition") and f'"{k}"' in web + form]
    assert not written, f"the form lists registration types of its own: {written}"
