"""A month whose PF return counts one-time pay recorded as PF wages says so on the PF panel, with the people, the amounts and EPFO's own words on
arrears (POST-A-927).

EPFO's FAQ on ECR 2.0 (question 1) has the monthly return and arrears filed "through separate files"; the product puts such pay in the regular file
and said nothing. The file itself is not changed here: only what the CA is told before uploading it.
"""
from __future__ import annotations

from pathlib import Path

from domain.payroll import ecr_arrears
from tests.test_epfo_ecr import _build, _slip
from tests.test_the_handoff_endpoint_assembles_one_month import _by_key, _handoff
from tests.test_the_handoff_endpoint_assembles_one_month import _slip as _run_slip


def test_the_file_knows_whose_line_counts_one_time_pf_wages_and_carries_the_same_text():
    plain = _build([_slip(pf_wages_paise=12_000_00, basic_paise=12_000_00)])
    with_arrears = _build([_slip(pf_wages_paise=12_000_00, basic_paise=12_000_00, one_time_pf_wages_paise=2_000_50)])
    assert plain.one_time_pf_wages() == []
    assert with_arrears.one_time_pf_wages() == [("ASHA KUMAR", 2_000_50)]
    line = with_arrears.to_text().split("#~#")
    assert len(line) == 11 and line[3] == "14000", "the amount is still in the regular file, and no column was added to it"


def test_the_sentence_names_the_people_the_amount_and_what_epfo_says():
    said = ecr_arrears.warning([("ASHA KUMAR", 2_000_50), ("BIMAL SEN", 1_25_000_00)])
    assert "₹1,27,000.50 of one-time pay recorded as PF wages, for 2 members: ASHA KUMAR (₹2,000.50), BIMAL SEN (₹1,25,000.00)." in said
    assert "through separate files and the file formats for both are different" in said and "question 1" in said
    assert "File Arrear Return" in said and "only the monthly file is made here" in said
    assert "for 1 member: ASHA KUMAR" in ecr_arrears.warning([("ASHA KUMAR", 100)])


def test_a_long_list_is_named_in_part_and_adds_up():
    many = [(f"P{i}", 1_000_00) for i in range(13)]
    said = ecr_arrears.warning(many)
    assert "₹13,000.00 of one-time pay" in said and "P9 (₹1,000.00) and 3 more (₹3,000.00)." in said and "P10" not in said


def test_a_month_with_none_says_nothing():
    assert ecr_arrears.warning([]) is None and ecr_arrears.warning([("ASHA", 0)]) is None


def test_what_epfo_said_in_2025_about_arrears_is_the_stored_text():
    text = (Path(__file__).resolve().parents[3] / "docs/compliance/sources/labour-codes/epfo-revamped-ecr-faqs-2025-10-08.txt").read_text(encoding="utf-8")
    flat = " ".join(text.split())
    assert "15. What is the relevance of Arrear disbursal date in Arrear payment?" in flat
    assert "i.e. the month in which the arrear amount is actually disbursed" in flat


def _said(panel):
    return [w for w in panel["warnings"] if "one-time pay" in w]


def test_the_pf_panel_of_a_run_says_it_and_a_run_with_none_does_not(monkeypatch):
    panel = _by_key(_handoff(monkeypatch, slips=[_run_slip("E1", one_time_pf_wages_paise=5_000_00), _run_slip("E2")]))["epf"]
    warning, = _said(panel)
    assert "₹5,000.00" in warning and "ASHA" in warning and "BIMAL" not in warning
    assert panel["artefact"]["available"] is True and panel["blocking"] == [], "it is a thing to check, and withholds nothing"
    assert _said(_by_key(_handoff(monkeypatch))["epf"]) == []


def test_a_month_with_no_file_to_upload_is_not_told_how_to_upload_it(monkeypatch):
    panel = _by_key(_handoff(monkeypatch, slips=[_run_slip("E1", one_time_pf_wages_paise=5_000_00, uan=None), _run_slip("E2")],
                             employees=[{"id": "E1", "name": "Asha", "uan": None, "pf_applicable": True, "eps_eligible": True},
                                        {"id": "E2", "name": "Bimal", "uan": "100000000002", "pf_applicable": True, "eps_eligible": True}]))["epf"]
    assert panel["artefact"]["available"] is False and _said(panel) == []
