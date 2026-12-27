"""The TDS statement file is held to the Department's own published format, both Acts' layouts (POST-B-132).

The two format documents are stored under docs/compliance/sources/protean/. These tests read them, so what is checked is the file against the
text: how many fields a record has, which are compulsory, how long each may be, which must be empty, and every code the file can carry.
"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path

import pytest

from domain.tds.statement_file import formats, writer
from domain.tds.statement_file.writer import Filing, Party

_AT = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "protean"
_TEXTS = {
    True: (_AT / "form-number-140---26q---q1-to-q4_22072026.xlsx.txt").read_text(encoding="utf-8"),
    False: (_AT / "file_format_26q_regular_q1_to_q4_version_7.8_27052025_201011.xls.txt").read_text(encoding="utf-8"),
}
#: The salary statement's own format, for the first three quarters of a 2025-Act year.
_SALARY_TEXT = (_AT / "form-number-138-24q---q1-to-q3_22072026.xlsx.txt").read_text(encoding="utf-8")
_KINDS = ("FH", "BH", "CD", "DD")


def _published(text: str) -> dict[str, dict[int, list[str]]]:
    """Each record's fields by number, as the document's own rows: name, column, type, size, M or O, remarks."""
    out: dict[str, dict[int, list[str]]] = {}
    rows: dict[int, list[str]] = {}
    for line in text.split("Annexure - 1")[0].splitlines():
        m = re.match(r"(\d+) \| (.*)", line)
        if m and m.group(2).startswith("Line Number"):
            rows = out[_KINDS[len(out)]] = {}
        if m and int(m.group(1)) == len(rows) + 1 and out:
            rows[int(m.group(1))] = [c.strip() for c in m.group(2).split(" | ")]
    return out


PUBLISHED = {act: _published(_TEXTS[act]) for act in (True, False)}


def _payee(**over) -> dict:
    base = {
        "deductee_name": "Asha & Co", "deductee_pan": "ABCPT1234F", "section": "194J(B)", "section_1961": "194J(B)", "payment_code": "1027",
        "payment_date": "2026-07-02", "payment_amount_paise": 50_000_00, "tds_rate_pct": 10.0, "tds_deducted_paise": 5_000_00,
        "tds_deposited_paise": 5_000_00, "deposited_by": [["c1", 3_000_00], ["c2", 2_000_00]],
    }
    return {**base, **over}


def _challan(**over) -> dict:
    base = {"id": "c1", "challan_no": "123", "bsr_code": "0510308", "payment_date": "2026-08-06", "tds_paise": 5_000_00, "surcharge_paise": 0,
            "interest_paise": 100_00, "penalty_paise": 0, "total_paise": 5_100_00, "minor_head": "200"}
    return {**base, **over}


TWO = [_challan(), _challan(id="c2", challan_no="00045", payment_date="2026-09-06", tds_paise=2_000_00, interest_paise=0, total_paise=2_000_00)]
CLIENT = Party(name="Shree Fabrication Works", pan="AAPFU0939F", address=("12 Industrial Estate, Station Road", "Near the old mill"), city="Pune",
               state="Maharashtra", pincode="411001", email="accounts@example.com", phone="+91 98200 11111")
SIGNS = Party(name="Ravi Kulkarni", pan="ABCPK1234L", address=("4 Lake View",), city="Pune", state="Maharashtra", pincode="411004",
              email="ravi@example.com", phone="9820022222", designation="Partner")
SAID = Filing(filed_before=False, deductor_moved=False, responsible_moved=True)


def _statement(act_2025: bool, payees, challans) -> dict:
    y = 2026 if act_2025 else 2025
    back = lambda rows, key: [{**r, key: str(r[key]).replace("2026", str(y))} for r in rows]  # noqa: E731
    return {"form": "140" if act_2025 else "26Q", "financial_year": f"{y}-{y - 1999}", "quarter": "Q2", "tan": "PNES12345B",
            "period": {"start": f"{y}-07-01", "end": f"{y}-09-30"}, "deductees": back(payees, "payment_date"), "challans": back(challans, "payment_date")}


def _build(act_2025: bool = True, payees=None, challans=None, **over):
    given = {"deductor": CLIENT, "person": SIGNS, "filing": SAID, "entity_type": "Partnership", "today": date(2026, 12, 27), **over}
    return writer.build(_statement(act_2025, payees if payees is not None else [_payee()], TWO if challans is None else challans), **given)


def _records(out) -> list[list[str]]:
    assert out.text is not None, out.stops
    return [line.split("^") for line in out.text.split("\r\n")[:-1]]


EVERY_KIND_OF_ROW = [
    _payee(), _payee(deductee_name="No Pan Limited", deductee_pan="PANNOTAVBL", tds_rate_pct=20.0, tds_deducted_paise=1_000_01, tds_deposited_paise=1_000_01,
                     deposited_by=[["c1", 1_000_01]]),
    _payee(is_lower_deduction=True, lower_deduction_cert="1234567890", tds_deducted_paise=0, tds_deposited_paise=0, deposited_by=[]),
]


# ── The layouts are the document's ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("layout", [formats.ACT_1961, formats.ACT_2025])
def test_each_record_has_as_many_fields_as_the_format_numbers(layout):
    assert {k: len(v) for k, v in PUBLISHED[layout.act_2025].items()} == dict(layout.fields)


@pytest.mark.parametrize("act_2025", [True, False])
def test_every_compulsory_field_is_filled_no_forbidden_one_is_and_none_is_too_long(act_2025):
    _held_to(PUBLISHED[act_2025], _records(_build(act_2025, EVERY_KIND_OF_ROW)))


def _held_to(document: dict[str, dict[int, list[str]]], records: list[list[str]], filled_though_forbidden: frozenset = frozenset()) -> None:
    seen = set()
    for record in records:
        kind = record[1]
        seen.add(kind)
        published = document[kind]
        assert len(record) == len(published)
        for number, value in enumerate(record, start=1):
            name, *_, size, must, remarks = (published[number] + [""] * 6)[:6]
            if (kind, number) in filled_though_forbidden:
                continue
            if "No value should be specified" in remarks:
                assert value == "", f"{kind} {number} ({name}) must be empty, not {value!r}"
            if must == "M" and "No value" not in remarks:
                assert value != "" or "nil" in remarks.lower(), f"{kind} {number} ({name}) is compulsory"
            if size.isdigit() and int(size):
                # Form 138 gives its date of deposit a size of 7 and the shape DDMMYYYY, which is eight: the shape is the one its checker takes.
                assert len(value.split(".")[0]) <= max(int(size), 8 if "DDMMYYYY" in remarks else 0), f"{kind} {number} ({name}) is longer than {size}: {value!r}"
    assert seen == set(_KINDS)


def test_every_state_category_section_and_minor_head_code_is_the_formats_own():
    for text in _TEXTS.values():
        for name, code in formats.STATE_CODES.items():
            assert re.search(rf"\| {re.escape(name)} \| 0?{int(code)}$", text, re.I | re.M), (name, code)      # the older sheet drops the nought
        for code, name in formats.CATEGORIES.items():
            assert re.search(rf"\| {re.escape(name)} \| {code}\b", text, re.I), (name, code)
        for head in formats.MINOR_HEADS:
            assert re.search(rf"\b{head}\b", text.split("Annexure 7")[-1]), head
    annexure = _TEXTS[False].split("Annexure 2")[-1].split("Annexure - 3")[0]
    for section, code in formats.SECTION_CODES_1961.items():
        assert re.search(rf"\| {code}\b", annexure), (section, code)


def test_a_state_written_another_way_is_still_the_state_and_an_unknown_one_is_nothing():
    assert formats.state_code("Puducherry") == "25" and formats.state_code(" new   delhi ") == "09"
    assert formats.state_code("Dadra and Nagar Haveli and Daman and Diu") == "07"
    assert formats.state_code("Bavaria") is None and formats.state_code(None) is None


# ── What a record says ───────────────────────────────────────────────────────────────────────────

def test_a_deduction_two_challans_paid_is_a_row_under_each_and_the_amounts_add_up_to_it():
    out = _build(payees=[_payee(payment_amount_paise=50_000_01)])
    rows = [r for r in _records(out) if r[1] == "DD"]
    assert [(r[4], r[3], r[23], r[24]) for r in rows] == [("1", "1", "3000.00", "3000.00"), ("2", "1", "2000.00", "2000.00")]
    assert sum(round(float(r[19]) * 100) for r in rows) == 50_000_01
    assert out.challans == 2 and out.rows == 2 and any("more than one challan" in n for n in out.notes)


def test_a_challans_sums_are_its_own_rows_and_its_total_is_the_challans():
    first = [r for r in _records(_build()) if r[1] == "CD"][0]
    assert (first[7], first[8], first[11]) == ("5000.00", "100.00", "5100.00")      # tax, interest, total
    assert (first[20], first[21]) == ("3000.00", "3000.00")                          # what its rows deposited and deducted
    assert (first[14], first[16], first[18], first[22]) == ("0510308", "00123", "06082026", "200")
    batch = _records(_build())[1]
    assert batch[46] == "7100.00" and batch[3] == "2"


def test_the_1961_layout_carries_the_section_the_kind_of_payee_and_equal_deducted_and_deposited():
    row = [r for r in _records(_build(False)) if r[1] == "DD"][0]
    assert (row[32], row[7], row[16], row[18]) == ("4JB", "2", "3000.00", "3000.00")
    company = [r for r in _records(_build(False, [_payee(deductee_pan="AAACT2727Q")])) if r[1] == "DD"][0]
    assert company[7] == "1"


def test_surcharge_and_cess_are_split_with_the_tax_and_no_paisa_is_lost():
    payee = _payee(surcharge_paise=333_33, cess_paise=100_01)
    rows = [r for r in _records(_build(False, [payee])) if r[1] == "DD"]
    paise = lambda i: sum(round(float(r[i]) * 100) for r in rows)  # noqa: E731
    assert (paise(14), paise(15), paise(16)) == (333_33, 100_01, 5_000_00) and paise(13) == 5_000_00 - 333_33 - 100_01


def test_a_payee_without_a_pan_is_said_so_with_code_c_and_a_certificate_is_code_a():
    rows = [r for r in _records(_build(payees=EVERY_KIND_OF_ROW)) if r[1] == "DD"]
    by_name = {(r[8], r[23]): r for r in rows}
    no_pan, certificate = by_name[("No Pan Limited", "1000.01")], by_name[("Asha & Co", "0.00")]
    assert no_pan[7] == "PANNOTAVBL" and no_pan[31] == "C"
    assert certificate[31] == "A" and certificate[32] == "1234567890" and certificate[17] == "N"


def test_nil_rows_sit_under_a_nil_challan_of_their_own_at_the_end():
    records = _records(_build(payees=EVERY_KIND_OF_ROW))
    challans = [r for r in records if r[1] == "CD"]
    assert [c[5] for c in challans] == ["N", "N", "Y"]
    assert challans[-1][18] == "30092026" and challans[-1][11] == "0.00" and challans[-1][14] == ""


def test_the_file_is_ascii_with_crlf_numbered_lines_and_no_separator_inside_a_name():
    out = _build(payees=[_payee(deductee_name="Café ^ Société – Pune")])
    assert out.text.isascii() and out.text.endswith("\r\n") and "\n" not in out.text.replace("\r\n", "")
    records = _records(out)
    assert [r[0] for r in records] == [str(i) for i in range(1, len(records) + 1)]
    assert [r for r in records if r[1] == "DD"][0][8] == "Cafe Societe - Pune"
    assert out.filename == "140Q2.txt"


def test_the_earlier_statement_is_named_by_its_token_and_only_where_there_is_one():
    named = _records(_build(filing=Filing(filed_before=True, previous_token="123456789012345")))[1]
    assert named[8] == "123456789012345" and named[51] == "Y"
    first = _records(_build())[1]
    assert first[8] == "" and first[51] == "N"


# ── What stops it ────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("over, says", [
    ({"payees": []}, "no payee"),
    ({"payees": [_payee(tds_deposited_paise=0, deposited_by=[])]}, "has no challan recorded"),
    ({"payees": [_payee(payment_code=None, payment_code_gap="Which it is has not been recorded: state it on the supplier. Read the code off the Rules.")]},
     "Asha & Co: Which it is has not been recorded: state it on the supplier."),
    ({"payees": [_payee(payment_code=None)]}, "Asha & Co: the statement has no code for section 194J(b)"),
    ({"act_2025": False, "payees": [_payee(section_1961="194J", section="194J")]}, "no code for section 194J,"),
    ({"payees": [_payee(tds_deducted_paise=0, tds_deposited_paise=0, deposited_by=[])]}, "no reason is recorded"),
    ({"payees": [_payee(is_lower_deduction=True, lower_deduction_cert="12")]}, "certificate number"),
    ({"act_2025": False, "payees": [_payee(deductee_pan="PANNOTAVBL", tds_rate_pct=2.0)]}, "less than 5%"),
    ({"challans": [_challan(bsr_code="51"), TWO[1]]}, "7-digit BSR code"),
    ({"challans": [_challan(tds_paise=5_000_50, total_paise=5_100_50), TWO[1]]}, "not in whole rupees"),
    ({"challans": [_challan(total_paise=9_000_00), TWO[1]]}, "add up to"),
    ({"challans": [_challan(minor_head=None), TWO[1]]}, "minor head"),
    ({"today": date(2026, 9, 30)}, "has not ended"),
    ({"entity_type": "Society"}, "what kind of deductor"),
    ({"filing": Filing()}, "earlier quarter"),
    ({"filing": Filing(filed_before=True, previous_token="12")}, "15-digit provisional receipt number"),
    ({"act_2025": False, "filing": Filing(filed_before=False)}, "has changed since the last statement"),
    ({"person": Party()}, "The person responsible for deducting tax: the statement needs the name, PAN"),
    ({"deductor": Party(name="X", pan="AAPFU0939F")}, "The client: the statement needs the address and city"),
])
def test_what_is_missing_stops_the_whole_file_in_words(over, says):
    out = _build(**over)
    assert out.text is None and out.filename is None
    assert any(says in s for s in out.stops), out.stops


def test_an_address_that_does_not_fit_is_a_stop_and_not_cut():
    long = Party(**{**CLIENT.__dict__, "address": ("Unit 1204, Twelfth Floor, The Very Long Named Commercial Complex, Behind the Railway Goods Yard, Station Road",)})
    out = _build(deductor=long)
    assert out.text is None and any("does not fit" in s for s in out.stops)


def test_a_year_before_the_format_begins_is_refused():
    st = {**_statement(False, [_payee()], TWO), "financial_year": "2012-13"}
    assert "begins with FY 2013-14" in writer.build(st, deductor=CLIENT, person=SIGNS, filing=SAID, entity_type="Partnership", today=date(2026, 12, 27)).stops[0]


def test_a_no_pan_row_at_five_per_cent_is_taken_and_a_2025_act_one_below_it_is_not_stopped():
    five = _payee(deductee_pan="PANNOTAVBL", tds_rate_pct=5.0)
    assert _build(False, [five]).text and _build(True, [_payee(deductee_pan="PANNOTAVBL", tds_rate_pct=2.0)]).text


def test_the_file_says_how_far_it_was_checked():
    assert "CSI file" in writer.CHECKED_AS_FAR_AS and "before you furnish it" in writer.CHECKED_AS_FAR_AS


@pytest.mark.parametrize("act_2025, form", [(True, "Form 121"), (False, "Form 15G or 15H")])
def test_the_file_says_that_payments_with_nothing_deducted_are_not_in_it(act_2025, form):
    said = [n for n in _build(act_2025).notes if "Only payments with tax deducted" in n]
    assert len(said) == 1 and form in said[0]
    with_one = [_payee(), _payee(tds_deducted_paise=0, tds_deposited_paise=0, deposited_by=[], remark_flag="B")]
    assert not any("Only payments with tax deducted" in n for n in _build(act_2025, with_one).notes)


# ── The salary statement ─────────────────────────────────────────────────────────────────────────

def _salary(payees=None, challans=None):
    people = payees if payees is not None else [
        _payee(section="192", section_1961="192", payment_code="1002"),
        _payee(section="192", section_1961="192", payment_code="1002", deductee_name="Meera Test", deductee_pan="PANNOTAVBL", tds_rate_pct=20.0,
               deposited_by=[["c1", 5_000_00]]),
    ]
    st = {**_statement(True, people, TWO if challans is None else challans), "form": "138"}
    return writer.build(st, deductor=CLIENT, person=SIGNS, filing=SAID, entity_type="Partnership", today=date(2026, 12, 27))


def test_the_salary_statement_is_held_to_its_own_format():
    document = _published(_SALARY_TEXT)
    assert {k: len(v) for k, v in document.items()} == dict(formats.ACT_2025.fields)
    records = _records(_salary())
    _held_to(document, records, frozenset({("BH", 49)}))
    assert records[0][2] == "SL1" and records[1][4] == "138"


def test_the_salary_statement_counts_its_salary_records_as_the_departments_own_sample_does():
    """The document says to leave the count empty; the sample file published beside it writes 0, and the checker refuses a statement without it."""
    sample = next(line.split("^") for line in (_AT / "138rq1.txt").read_text(encoding="utf-8").splitlines() if "^BH^" in line)
    assert sample[48] == "0" and _records(_salary())[1][48] == "0"
    assert _records(_build())[1][48] == ""


def test_an_employees_row_gives_the_day_the_challan_was_paid_and_no_rate():
    rows = [r for r in _records(_salary()) if r[1] == "DD"]
    assert [(r[8], r[14], r[27], r[28], r[31]) for r in rows] == [
        ("Asha & Co", "1002", "", "06082026", ""), ("Meera Test", "1002", "", "06082026", "C"), ("Asha & Co", "1002", "", "06092026", "")]
    assert _salary().filename == "138Q2.txt" and "Only employees tax was deducted from" in _salary().notes[0]


def test_an_employees_nil_row_under_a_certificate_has_neither_a_rate_nor_a_day_of_deposit():
    nil = _payee(section_1961="192", payment_code="1002", tds_deducted_paise=0, tds_deposited_paise=0, deposited_by=[], is_lower_deduction=True,
                 lower_deduction_cert="1234567890")
    row = [r for r in _records(_salary([nil])) if r[1] == "DD"][0]
    assert (row[27], row[28], row[31]) == ("", "", "A")


def test_an_employee_without_a_pan_below_twenty_per_cent_stops_the_file():
    out = _salary([_payee(section_1961="192", payment_code="1002", deductee_pan="PANNOTAVBL", tds_rate_pct=19.0)])
    assert out.text is None and "less than 20%" in out.stops[0] and "on the employee" in out.stops[0]
