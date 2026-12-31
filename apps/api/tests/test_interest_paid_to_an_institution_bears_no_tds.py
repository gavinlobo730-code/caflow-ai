"""Interest paid to an institution the Act names bears no TDS (POST-A-737).

Read 18-12-2026 (IST) in the stored texts: s.194A(3)(iii)(a) to (f) of the 1961 Act, and s.393(4), Table Sl. No. 7(a)(i) to (vi)
with s.402(5) of the 2025 Act. Read 24-12-2026: s.84(b)(i) of the Finance Act 2026 puts a co-operative society carrying on banking
into clause (i) of that row from the day the Act begins, so interest paid to a co-operative bank bears none in either Act. Until
then the product read the Act's first print, called the point open and deducted.
"""
from __future__ import annotations

import pathlib
import re

import pytest
from pydantic import ValidationError

from domain.tds import interest_payee as ip
from models.parties import VendorIn, VendorUpdateIn
from services import vendor_tds
from tests import stores

SOURCES = pathlib.Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "income-tax"


def _flat(name: str) -> str:
    return re.sub(r"\s+", " ", (SOURCES / name).read_text(encoding="utf-8"))


def test_the_clauses_are_in_both_stored_acts():
    act61 = _flat("ita-1961-pages-0701-0800.txt")
    for words in ("(a) any banking company to which the Banking Regulation Act, 1949 (10 of 1949), applies, or any co-operative society "
                  "engaged in carrying on the business of banking (including a co-operative land mortgage bank), or",
                  "(b) any financial corporation established by or under a Central, State or Provincial Act, or",
                  "(e) any company or co-operative society carrying on the business of insurance, or",
                  "Provided that no notification under this sub-clause shall be issued on or after the 1st day of April, 2020"):
        assert words in act61, words
    act25 = _flat("income-tax-act-2025.txt")
    assert "Interest other than (a) Interest income credited or paid to— interest on securities (i) any banking company; or" in act25
    assert "(5) “banking company” means a banking company to which the Banking 10 of 1949. Regulation Act, 1949 applies;" in act25
    fa26 = _flat("finance-act-2026-part-1.txt")
    assert ("(b) in sub-section (4), in the Table, against serial number 7, in column C,–– (i) in clause (a), in sub-clause (i), after "
            "the words “banking company”, the words and brackets “or any co-operative society engaged in carrying on the business of "
            "banking (including a co-operative land mortgage bank)” shall be inserted;") in fa26
    assert "sections 2 to 129, clause (b) of section 152 and section 156 shall come into force on the 1st day of April, 2026" in fa26


@pytest.mark.parametrize("institution", sorted(ip.INSTITUTIONS))
def test_every_institution_bears_none_under_the_1961_act(institution):
    r = ip.reading(institution, "194A", "2025-26")
    assert r is not None
    assert "s.194A(3)(iii)(" in r.sentence and "1961 Act" in r.sentence


@pytest.mark.parametrize("institution", sorted(ip.INSTITUTIONS))
def test_every_institution_bears_none_from_2026_27(institution):
    r = ip.reading(institution, "194A", "2026-27")
    assert r is not None
    assert "s.393(4), Table Sl. No. 7(a)(" in r.sentence and "2025 Act" in r.sentence


def test_a_cooperative_bank_is_named_by_the_finance_act_2026_amendment():
    r = ip.reading("cooperative_bank", "194A", "2026-27")
    assert "Table Sl. No. 7(a)(i)" in r.sentence and "s.84(b) of the Finance Act 2026" in r.sentence
    assert r.sentence.startswith("No tax is deducted")


@pytest.mark.parametrize("institution, section", [(None, "194A"), ("none", "194A"), ("banking_company", "194C"),
                                                  ("banking_company", "194J"), ("banking_company", None), ("bogus", "194A")])
def test_nothing_said_none_or_another_section_changes_nothing(institution, section):
    assert ip.reading(institution, section, "2026-27") is None


def test_the_form_is_offered_the_choices_for_194a_only_with_each_clause():
    assert ip.choices_for("194C", "2026-27") == []
    later = {c["key"]: c for c in ip.choices_for("194A", "2026-27")}
    assert list(later) == list(ip.VALUES)
    assert later["none"]["clause"] is None
    assert "Finance Act 2026" in later["cooperative_bank"]["clause"]
    assert later["lic"]["clause"].startswith("s.393(4), Table Sl. No. 7(a)(iii)")
    earlier = {c["key"]: c for c in ip.choices_for("194A", "2025-26")}
    assert earlier["cooperative_bank"]["clause"] == "s.194A(3)(iii)(a) of the 1961 Act"


def _withhold(institution, on):
    vendor = {"id": "V-int", "pan": "AAACB1234C", "tds_section": "194A", "client_id": "C1", "interest_payee_institution": institution}
    return vendor_tds.resolve_resident_tds(vendor, "194A", 5_00_000_00, on, "F", stores.CURRENT, client_id="C1")


def test_interest_to_a_bank_withholds_nothing_and_says_why():
    r = _withhold("banking_company", "2026-08-10")
    assert r.tds_paise == 0 and not r.applies
    assert "s.393(4), Table Sl. No. 7(a)(i) of the 2025 Act" in r.why
    old = _withhold("insurer", "2025-08-10")
    assert old.tds_paise == 0 and "s.194A(3)(iii)(e) of the 1961 Act" in old.why


def test_interest_to_a_cooperative_bank_withholds_nothing_in_either_acts_years():
    r = _withhold("cooperative_bank", "2026-08-10")
    assert r.tds_paise == 0 and not r.applies and "Finance Act 2026" in r.why
    assert _withhold("cooperative_bank", "2025-08-10").tds_paise == 0


@pytest.mark.parametrize("institution", [None, "none"])
def test_a_payee_that_is_no_institution_is_charged_as_before(institution):
    r = _withhold(institution, "2026-08-10")
    assert r.applies and r.tds_paise > 0
    assert "co-operative bank" not in r.why


def test_both_supplier_doors_normalise_and_refuse_alike():
    assert VendorIn(name="Bank", client_id="C1", interest_payee_institution=" Banking_Company ").interest_payee_institution == "banking_company"
    assert VendorUpdateIn(interest_payee_institution="NONE").interest_payee_institution == "none"
    for model, kwargs in ((VendorIn, {"name": "Bank", "client_id": "C1"}), (VendorUpdateIn, {})):
        with pytest.raises(ValidationError) as e:
            model(**kwargs, interest_payee_institution="post_office")
        assert "interest_payee_institution must be one of" in str(e.value)


# ── The independent review of 18-12-2026 (IST) ──────────────────────────────────────────────────────────────────────────────────

def _holders(monkeypatch, rows):
    import core.db_paging
    monkeypatch.setattr(core.db_paging, "fetch_all", lambda builder, label=None: [dict(r) for r in rows])


RECORD_B = {"id": "V-b", "pan": "AAACB1234C", "tds_section": "194A", "client_id": "C1", "interest_payee_institution": None}


def test_a_record_that_says_nothing_takes_the_institution_another_record_of_the_pan_states(monkeypatch):
    """One PAN, two supplier records: A says banking company, B says nothing. Interest on B was charged at 10% on the year's total,
    taxing A's exempt interest with it; the institution is the person's, so B now reads A's."""
    _holders(monkeypatch, [{"id": "V-a", "residential_status": "resident", "interest_payee_institution": "banking_company"},
                           {"id": "V-b", "residential_status": "resident", "interest_payee_institution": None}])
    stop, _tail = vendor_tds._payee_gates(RECORD_B, "194A", "2026-08-10", "F", "C1", vendor_tds.Aggregate(), db=object())
    assert stop is not None and stop.tds_paise == 0 and not stop.applies
    assert "another record of this client holding PAN AAACB1234C does" in stop.why


def test_a_record_that_says_none_keeps_it_and_records_that_disagree_decide_nothing(monkeypatch):
    _holders(monkeypatch, [{"id": "V-a", "residential_status": "resident", "interest_payee_institution": "banking_company"}])
    stop, _ = vendor_tds._payee_gates({**RECORD_B, "interest_payee_institution": "none"}, "194A", "2026-08-10", "F", "C1",
                                      vendor_tds.Aggregate(), db=object())
    assert stop is None
    _holders(monkeypatch, [{"id": "V-a", "residential_status": "resident", "interest_payee_institution": "banking_company"},
                           {"id": "V-c", "residential_status": "resident", "interest_payee_institution": "insurer"}])
    stop, tail = vendor_tds._payee_gates(RECORD_B, "194A", "2026-08-10", "F", "C1", vendor_tds.Aggregate(), db=object())
    assert stop is None and "disagree about which institution" in tail


def test_an_institution_stop_still_absorbs_the_advance():
    vendor = {**RECORD_B, "interest_payee_institution": "banking_company"}
    stop, _ = vendor_tds._payee_gates(vendor, "194A", "2026-08-10", "F", "C1", vendor_tds.Aggregate(), adjusted=2_00_000_00,
                                      event_noun="bill")
    assert stop.advance_adjusted_paise == 2_00_000_00 and "already charged as an advance" in stop.why
