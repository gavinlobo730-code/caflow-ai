"""Which registrations owe GSTR-1, GSTR-3B and the annual return is read from the Act, and the calendar follows it
(POST-A-732, 24-12-2026).

WHAT WAS WRONG
    * A NON-RESIDENT taxable person's registration was treated as filing GSTR-1 and GSTR-3B ("s.27 shortens the validity, it
      does not change the forms"). CGST s.37(1) and s.39(1) both leave a non-resident taxable person out, s.39(5) gives it a
      return of its own and rule 63 names it FORM GSTR-5.
    * The compliance calendar generated the monthly GSTR-1 and GSTR-3B and the annual GSTR-9 for every registration type but
      composition, so a client recorded as an Input Service Distributor, a s.51 deductor, a s.52 operator or a non-resident
      taxable person was shown some twenty-five deadlines it does not owe, and a casual taxable person an annual return that
      s.44 leaves it out of.
    * The refusals of CMP-08 and GSTR-4 told every non-composition registration that it "files GSTR-1 and GSTR-3B instead",
      which is false of the four types above.

WHAT IS HELD HERE
    The Act's and the rules' own words, the two sets in `domain/gst/registrations`, what the calendar generates per type, and
    the sentence the generation says in place of the deadlines it no longer invents.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from domain.gst import registrations as reg
from services import compliance_obligation_service as svc

SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources"
ANOTHER_RETURN = (reg.ISD, reg.TDS_DEDUCTOR, reg.TCS_COLLECTOR, reg.NON_RESIDENT)


def _flat(*parts: str) -> str:
    return " ".join(SOURCES.joinpath(*parts).read_text(encoding="utf-8").split())


# ── the texts ───────────────────────────────────────────────────────────────

def test_sections_37_39_and_44_name_who_is_left_out():
    act = _flat("gst-acts", "cgst-act-2017-consolidated-to-2022-09-28.txt")
    assert ("Every registered person, other than an Input Service Distributor, a non-resident taxable person and a person paying "
            "tax under the provisions of section 10 or section 51 or section 52 , shall furnish, electronically") in act
    assert ("Every registered person, other than an Input Service Distributor or a non-resident taxable person or a person "
            "paying tax under the provisions of section 10 or section 51 or section 52 shall, for every calendar month or part "
            "thereof, furnish, a return") in act
    assert "(5) Every registered non-resident taxable person shall, for every calendar month or part thereof, furnish" in act
    assert ("Every registered person, other than an Input Service Distributor, a person paying tax under section 51 or section "
            "52 , a casual taxable person and a non-resident taxable person shall furnish an annual return") in act


def test_rules_63_and_80_name_the_forms():
    rules = _flat("gst-notifications", "cgst-rules-consolidated-to-2022-12-26-part-1.txt")
    assert "Every registered non-resident taxable person shall furnish a return in FORM GSTR-5 electronically" in rules
    assert ("Every registered person, other than an Input Service Distributor, a person paying tax under section 51 or section "
            "52, a casual taxable person and a non- resident taxable person, shall furnish an annual return") in rules


def test_a_casual_taxpayer_files_gstr3b_in_gstns_own_words():
    assert "mandatory for all normal and casual taxpayers" in _flat("gstn-faqs", "gst-portal-faqs-gstr-3b.txt")


# ── the registration module ─────────────────────────────────────────────────

def test_a_non_resident_taxable_person_files_gstr5_and_not_the_pair():
    assert reg.NON_RESIDENT not in reg.FILES_GSTR1_AND_3B
    assert "GSTR-5" in reg.OTHER_RETURN_FORMS[reg.NON_RESIDENT] and "rule 63" in reg.OTHER_RETURN_FORMS[reg.NON_RESIDENT]
    assert reg.Registration(gstin="27AAPFU0939F1ZV", state_code="27", registration_type=reg.NON_RESIDENT).files_gstr1_and_3b is False
    assert reg.FILES_GSTR1_AND_3B == {reg.REGULAR, reg.CASUAL, reg.SEZ_UNIT, reg.SEZ_DEVELOPER}


def test_the_annual_return_leaves_out_exactly_section_44s_five():
    assert reg.NO_ANNUAL_RETURN == {reg.ISD, reg.TDS_DEDUCTOR, reg.TCS_COLLECTOR, reg.CASUAL, reg.NON_RESIDENT}
    assert reg.NO_ANNUAL_RETURN <= set(reg.REGISTRATION_TYPES)


# ── the calendar ────────────────────────────────────────────────────────────

def _types_generated(kind):
    return sorted({s["obligation_type"] for s in svc._gst_obligations("2026-27", registration_type=kind)})


@pytest.mark.parametrize("kind", ANOTHER_RETURN)
def test_a_registration_that_files_another_return_is_given_no_gstr1_gstr3b_or_gstr9(kind):
    # Its own monthly return and no other (POST-A-852), whatever frequency or turnover the client also carries.
    own = reg.MONTHLY_RETURN_OF[kind]
    assert _types_generated(kind) == [own]
    assert {s["obligation_type"] for s in svc._gst_obligations("2026-27", frequency=svc.ce.QUARTERLY, registration_type=kind,
                                                               owes_gstr9c=True)} == {own}


def test_a_casual_taxable_person_owes_the_monthly_pair_and_no_annual_return():
    assert _types_generated(reg.CASUAL) == ["GSTR1", "GSTR3B"]
    with_9c = {s["obligation_type"] for s in svc._gst_obligations("2026-27", registration_type=reg.CASUAL, owes_gstr9c=True)}
    assert "GSTR9" not in with_9c and "GSTR9C" not in with_9c


@pytest.mark.parametrize("kind", [None, reg.REGULAR, reg.SEZ_UNIT, reg.SEZ_DEVELOPER])
def test_everyone_else_is_generated_as_before(kind):
    assert _types_generated(kind) == ["GSTR1", "GSTR3B", "GSTR9"]
    assert len(svc._gst_obligations("2026-27", registration_type=kind)) == 25


def test_a_composition_dealer_is_untouched():
    assert _types_generated(reg.COMPOSITION) == ["CMP08", "GSTR4"]


@pytest.mark.parametrize("kind", ANOTHER_RETURN)
def test_the_generation_says_what_is_not_on_the_calendar_and_why(monkeypatch, kind):
    monkeypatch.setattr(svc.client_repo, "find_by_id", lambda cid, firm_id=None: {"gst_registration_type": kind})
    got_kind, owed, gap = svc.gst_return_profile("c-1", "f-1", "2026-27")
    assert (got_kind, owed) == (kind, None)
    assert gap.startswith(svc.GST_TYPE_FILES_ANOTHER_RETURN.format(what=reg.OTHER_RETURN_FORMS[kind]))
    assert gap.startswith("GSTR-1, GSTR-3B and GSTR-9 are not on the calendar: ") and "sections 37(1), 39(1) and 44" in gap
    # The return it does file is on the calendar for this year since POST-A-852, so nothing tells the CA to track it alone.
    assert "track that" not in gap


def test_a_casual_taxable_person_is_told_the_annual_return_is_not_owed(monkeypatch):
    monkeypatch.setattr(svc.client_repo, "find_by_id", lambda cid, firm_id=None: {"gst_registration_type": reg.CASUAL, "gst_registration_date": "2025-06-01"})
    assert svc.gst_return_profile("c-1", "f-1", "2025-26") == (
        reg.CASUAL, None, "GSTR-9 for FY 2025-26 is not on the calendar: section 44 of the CGST Act leaves a casual taxable "
                          "person out of the annual return.")


# ── the two refusals ────────────────────────────────────────────────────────

@pytest.mark.parametrize("kind,tail", [
    (reg.REGULAR, "this one files GSTR-1 and GSTR-3B instead."),
    (reg.CASUAL, "this one files GSTR-1 and GSTR-3B instead."),
    (reg.ISD, "this one files a different return."),
    (reg.NON_RESIDENT, "this one files a different return."),
])
def test_cmp08_and_gstr4_say_what_the_registration_files_instead(monkeypatch, kind, tail):
    from services import client_gst_registration_service as regs
    from services import gst_return_service, gstr4_annual_service
    registration = reg.Registration(gstin="27AAPFU0939F1ZV", state_code="27", registration_type=kind)
    monkeypatch.setattr(regs, "resolve", lambda db, firm_id, client_id, gstin=None: registration)
    with pytest.raises(ValueError) as cmp08:
        gst_return_service.cmp08_statement(None, "f", "c", "062026")
    assert str(cmp08.value).endswith(tail)
    with pytest.raises(ValueError) as gstr4:
        gstr4_annual_service.gstr4_annual_statement(None, "f", "c", "2026-27")
    assert str(gstr4.value).endswith(tail)
