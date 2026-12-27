"""The file of the statement of payments to non-residents, 27Q and Form 144, is held to the Department's own two formats (POST-B-132).

Both texts are stored under docs/compliance/sources/protean/ and read here: how many fields a payee's record has and which it must fill, and every
status, nature, section and country code the file can carry.
"""
from __future__ import annotations

import re
from datetime import date

import pytest

from domain.tds import section_195_rates as r195
from domain.tds.statement_file import formats, non_resident, writer
from tests.test_the_tds_statement_file_follows_the_published_format import _AT, CLIENT, SAID, SIGNS, TWO, _challan, _held_to, _published, _records

TEXTS = {
    True: (_AT / "form-number-144-27q---q1-to-q4_22072026.xlsx.txt").read_text(encoding="utf-8"),
    False: (_AT / "file_format_27q_regular_q1_to_q4_version_7.5_27052025_201011.xls.txt").read_text(encoding="utf-8"),
}
PUBLISHED = {act: _published(re.sub(r"\| Annexure 1\n", "| Annexure - 1\n", text)) for act, text in TEXTS.items()}


def _about(**over) -> dict:
    return {"payee_class": "foreign_company", "status": None, "opts_out": None, "grossed_up": False, "country": "SG", "tin": "201912345K", "email": "pay@lim.sg",
            "phone": "+65 6123 4567", "address": "1 Raffles Place, Singapore", **over}


def _payee(**over) -> dict:
    about = _about(**over.pop("about", {}))
    return {"deductee_name": "Lim Consulting Pte Ltd", "deductee_pan": "AAACL1234C", "section": "195", "section_1961": "195", "payment_code": "1057", "vendor_id": "v1",
            "payment_date": "2026-07-02", "payment_amount_paise": 50_000_00, "tds_rate_pct": 10.0, "tds_deducted_paise": 5_000_00, "tds_deposited_paise": 5_000_00,
            "deposited_by": [["c1", 3_000_00], ["c2", 2_000_00]], "tds_basis": "treaty", "income_nature": "fees_for_technical_services",
            "surcharge_paise": 0, "cess_paise": 0, "form_15ca_ack_no": "123456789012", "about": about, **over}


def _build(act_2025: bool = True, payees=None, challans=None, year: int = 0):
    y = year or (2026 if act_2025 else 2025)
    back = lambda rows, key: [{**r, key: str(r[key]).replace("2026", str(y))} for r in rows]  # noqa: E731
    statement = {"form": "144" if act_2025 else "27Q", "financial_year": f"{y}-{(y + 1) % 100:02d}", "quarter": "Q2", "tan": "PNES12345B",
                 "period": {"start": f"{y}-07-01", "end": f"{y}-09-30"}, "deductees": back(payees if payees is not None else [_payee()], "payment_date"),
                 "challans": back(TWO if challans is None else challans, "payment_date")}
    return writer.build(statement, deductor=CLIENT, person=SIGNS, filing=SAID, entity_type="Partnership", today=date(2026, 12, 27))


def _rows(out) -> list[list[str]]:
    return [r for r in _records(out) if r[1] == "DD"]


NO_PAN = dict(deductee_name="Aoki Kaoru", deductee_pan="PANNOTAVBL", tds_rate_pct=20.0, tds_deducted_paise=1_000_01, tds_deposited_paise=1_000_01,
              deposited_by=[["c1", 1_000_01]], tds_basis="206aa_floor", income_nature="royalty")
EVERY_KIND_OF_ROW = [
    _payee(), _payee(vendor_id="v2", about={"payee_class": "individual_huf", "status": 2, "opts_out": True, "country": "JP"}, **NO_PAN),
    _payee(vendor_id="v3", deductee_name="Nil & Co", tds_deducted_paise=0, tds_deposited_paise=0, deposited_by=[], tds_basis="not_chargeable",
           income_nature="business_profits_no_pe", payment_code=None),
]


# ── The records and the codes are the documents' ─────────────────────────────────────────────────

@pytest.mark.parametrize("layout", [formats.ACT_1961, formats.ACT_2025])
def test_each_record_has_as_many_fields_as_this_statements_format_numbers(layout):
    assert {k: len(v) for k, v in PUBLISHED[layout.act_2025].items()} == dict(layout.fields)


@pytest.mark.parametrize("act_2025", [True, False])
def test_every_compulsory_field_is_filled_no_forbidden_one_is_and_none_is_too_long(act_2025):
    _held_to(PUBLISHED[act_2025], _records(_build(act_2025, EVERY_KIND_OF_ROW)))


@pytest.mark.parametrize("act_2025", [True, False])
def test_every_country_status_nature_and_section_code_is_the_formats_own(act_2025):
    text = TEXTS[act_2025]
    names = dict(re.findall(r"^ \| ([A-Z][A-Z .,&'()]+?) \| (\d{2,3})$", text.split("Country name")[-1], re.M))
    by_code = {v: k for k, v in names.items()}
    assert len(non_resident.COUNTRY_CODES) == 241 and all(c in by_code for c in non_resident.COUNTRY_CODES.values())
    for iso, name in {"SG": "SINGAPORE", "AE": "UNITED ARAB EMIRATES", "US": "UNITED STATES OF AMERICA", "GB": "UNITED KINGDOM", "KR": "KOREA, SOUTH",
                      "AU": "AUSTRALIA", "AT": "AUSTRIA", "NE": "NIGER", "NG": "NIGERIA", "CD": "CONGO,DEMOCRATIC REPUBLIC OF THE", "HK": "HONG KONG"}.items():
        assert by_code[non_resident.COUNTRY_CODES[iso]] == name
    statuses = text.split("Annexure 8 - Status" if act_2025 else "Annexure 11 - List of deductee codes")[1]
    for code, name in non_resident.STATUSES.items():
        first = name.split(" (")[0].split(" of companies")[0]
        assert re.search(rf"\| {first}.*\| 0?{code}$", statuses, re.I | re.M), (code, name)
    natures = text.split("Annexure 9\n" if act_2025 else "Annexure 8 - Nature of Remittances")[1]
    for nature, codes in non_resident.NATURE_CODES.items():
        code = codes[1 if act_2025 else 0]
        assert code is None or re.search(rf"\| {code}\b", natures), (nature, code)
    if not act_2025:
        annexure = text.split("| Annexure 2")[1].split("Annexure - 3")[0]
        assert all(re.search(rf"\| {code}\b", annexure) for code in non_resident.SECTION_CODES_1961.values())


def test_every_nature_a_payment_can_be_charged_under_has_a_code_but_the_one_nothing_is_charged_on():
    assert set(r195.ALL_NATURES) - set(non_resident.NATURE_CODES) == {"business_profits_no_pe"}


# ── What a record says ───────────────────────────────────────────────────────────────────────────

def test_a_payee_of_the_2026_form_carries_who_they_are_where_they_live_and_whose_rate_it_was():
    row = _rows(_build())[0]
    assert (row[11], row[13], row[14], row[15], row[16], row[20], row[29]) == ("1", "N", "1057", "21", "221", "N", "B")
    assert row[30] == "123456789012"


def test_a_payee_of_the_older_form_carries_the_same_in_its_own_places():
    row = _rows(_build(False))[0]
    assert (row[7], row[26], row[32], row[34], row[35], row[36], row[37], row[48]) == ("01", "N", "195", "B", "21", "123456789012", "221", "N")

@pytest.mark.parametrize("payee, kind", [({}, "1"), ({"deductee_pan": "AAAFL1234C", "about": {"payee_class": None}}, "2")])
def test_before_fy_2023_24_the_older_form_takes_a_company_or_anybody_else_and_no_answer_about_the_regime(payee, kind):
    """What the government's own checker took and refused for FY 2022-23 (T-FV-4056 and T_FV_6344), on 27-12-2026."""
    row = _rows(_build(False, [_payee(**payee)], year=2022))[0]
    assert (row[7], row[48]) == (kind, "")


def test_an_act_rate_is_a_and_a_dividend_is_the_ordinary_one():
    row = _rows(_build(payees=[_payee(tds_basis="act", income_nature="dividend", tds_rate_pct=20.0)]))[0]
    assert (row[29], row[15]) == ("A", "73")
    assert _rows(_build(False, [_payee(tds_basis="act", income_nature="dividend", tds_rate_pct=20.0)]))[0][35] == "16"


@pytest.mark.parametrize("pan, payee_class, recorded, says", [
    ("AAACL1234C", None, None, 1), ("AAAPL1234C", "foreign_company", None, 2), ("AAAHL1234C", None, None, 3), ("AAAFL1234C", None, None, 7),
    ("AAACL1234C", "co_operative", None, 6), ("AAACL1234C", None, 6, 6), ("AAACL1234C", None, 2, 1), ("AAAAL1234C", None, None, None),
    ("AAAAL1234C", "aop_boi", None, 4), ("AAAAL1234C", "aop_of_companies", None, 5), ("AAATL1234C", None, None, 10),
    ("PANNOTAVBL", "foreign_company", None, 1), ("PANNOTAVBL", "individual_huf", None, None), ("PANNOTAVBL", "individual_huf", 3, 3), ("PANNOTAVBL", None, None, None),
])
def test_what_kind_of_person_is_read_from_the_pan_and_the_class_and_asked_only_where_they_leave_it_open(pan, payee_class, recorded, says):
    assert non_resident.status_of(pan, payee_class, recorded) == says


def test_the_regime_is_a_question_only_for_somebody_it_reaches():
    assert non_resident.opts_out(1, "foreign_company", None) is False and non_resident.opts_out(7, None, None) is False
    assert non_resident.opts_out(2, "individual_huf_s202", None) is False
    assert non_resident.opts_out(2, "individual_huf", None) is None and non_resident.opts_out(2, None, True) is True


# ── A payment nothing was deducted on ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("act_2025, form", [(True, "Form 145"), (False, "Form 15CA")])
def test_a_payment_that_is_not_chargeable_is_left_out_and_named(act_2025, form):
    out = _build(act_2025, EVERY_KIND_OF_ROW)
    assert "Nil & Co" not in out.text and out.challans == 2, "no nil challan is written for it"
    note = next(n for n in out.notes if "Nil & Co" in n)
    assert form in note and "no letter for the reason" in note


def test_a_quarter_with_nothing_but_those_has_nothing_to_report():
    out = _build(payees=[EVERY_KIND_OF_ROW[2]], challans=[])
    assert out.text is None and out.stops[0].startswith("No tax was deducted from a non-resident this quarter")


# ── What is asked, and what stops the file ───────────────────────────────────────────────────────

def test_what_nothing_records_is_asked_of_each_supplier_once():
    unsaid = {"about": {"payee_class": None, "grossed_up": None}}
    out = _build(payees=[_payee(**unsaid), _payee(**unsaid, deductee_name="Again"), _payee(vendor_id="v9", deductee_name="A Person", deductee_pan="AAAPL1234C", **unsaid)])
    assert out.text is None
    assert [(a["vendor_id"], a["asks"]) for a in out.asks] == [("v1", ["grossed_up"]), ("v9", ["opts_out", "grossed_up"])]
    assert "Lim Consulting Pte Ltd, A Person" in out.stops[0] and out.stops[0].endswith("Answer them below.")
    aop = _build(payees=[_payee(deductee_pan="AAAAL1234C", about={"payee_class": None, "opts_out": False})]).asks[0]
    assert aop["asks"] == ["status"] and [s["code"] for s in aop["statuses"]] == [4, 5, 6]


@pytest.mark.parametrize("over, says", [
    ({"about": {"country": ""}}, "the country they live in is not recorded"), ({"about": {"country": "SS"}}, "no entry for SS"),
    ({"income_nature": None}, "the nature of the income is not recorded"), ({"tds_basis": None}, "typed by hand"),
    ({"vendor_id": None}, "names no supplier"),
    ({**NO_PAN, "tds_rate_pct": 10.0, "about": {"tin": "X" * 26}}, "foreign tax number is longer than the 25"),
    ({"payment_code": None, "payment_code_gap": "Interest at the concessional rate takes 1040."}, "Interest at the concessional rate takes 1040."),
])
def test_what_the_file_needs_and_the_books_do_not_hold_is_said_in_words(over, says):
    out = _build(payees=[_payee(**over)])
    assert out.text is None and any(says in s for s in out.stops), out.stops


def test_the_older_format_has_two_codes_for_a_gain_under_section_112_so_that_row_stops_it_and_the_newer_one_does_not():
    gain = _payee(income_nature="ltcg_112", tds_rate_pct=12.5)
    assert any("two codes" in s for s in _build(False, [gain]).stops) and _rows(_build(payees=[gain]))[0][15] == "67"


def test_under_twenty_per_cent_with_no_pan_the_four_particulars_are_wanted_and_only_for_the_income_the_rule_names():
    low = {**NO_PAN, "tds_rate_pct": 10.0, "tds_basis": "treaty"}
    who = {"payee_class": "foreign_company"}
    row, older = _rows(_build(payees=[_payee(about=who, **low)]))[0], _rows(_build(False, [_payee(about=who, **low)]))[0]
    assert row[36:39] == ["1 Raffles Place, Singapore", "pay@lim.sg", "6561234567"] and (row[40], row[31]) == ("201912345K", "C")
    assert older[38:42] == ["pay@lim.sg", "6561234567", "1 Raffles Place, Singapore", "201912345K"] and older[29] == "C"
    stop = _build(payees=[_payee(about={**who, "email": "", "tin": None}, **low)]).stops
    assert any("their email address and tax number in their own country" in s for s in stop), stop
    assert _build(payees=[_payee(about={**who, "email": "", "tin": None}, **NO_PAN)]).text, "at 20% nothing more is wanted"
    assert any("does not take for this kind of income" in s for s in _build(payees=[_payee(about=who, **{**low, "income_nature": "other_sums"})]).stops)


@pytest.mark.parametrize("act_2025", [True, False])
def test_the_four_particulars_are_empty_on_every_other_row_because_the_checker_refuses_them_there(act_2025):
    """T-FV-4335 to T-FV-4338, from both of the government's checkers, for a payee with a PAN and for one without at 20%."""
    for row in _rows(_build(act_2025, EVERY_KIND_OF_ROW)):
        assert ([*row[36:39], row[40]] if act_2025 else row[38:42]) == [""] * 4


def test_the_one_figure_of_tax_says_it_includes_surcharge_and_cess():
    out = _build(payees=[_payee(tds_basis="act", surcharge_paise=100_00, cess_paise=200_00)])
    assert any("includes surcharge and cess" in n for n in out.notes)
    older = _rows(_build(False, [_payee(tds_basis="act", surcharge_paise=100_00, cess_paise=200_00, deposited_by=[["c1", 5_000_00]])], challans=[_challan()]))[0]
    assert older[13:17] == ["4700.00", "100.00", "200.00", "5000.00"]
