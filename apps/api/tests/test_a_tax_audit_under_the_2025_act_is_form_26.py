"""From tax year 2026-27 the tax-audit report is Form No. 26 and not Form 3CD, and the register says which item of it each clause goes
to (POST-A-629). The form is stored as notified.

The register was headed "Form 3CD" for every year, so a CA preparing FY 2026-27 was told to fill a form that year does not have."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from domain.income_tax import form_26, form_3cd
from domain.reporting.form_3cd_document import form_3cd_document

SOURCES = Path(__file__).resolve().parents[3] / "docs/compliance/sources/income-tax"


def _flat(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


FORM_LINES = [_flat(line) for line in (SOURCES / "income-tax-rules-2026-form-26.txt").read_text(encoding="utf-8").splitlines()]
FORM = _flat(" ".join(FORM_LINES))


def _register(year: str) -> dict:
    return form_3cd.build_register(client_id="c", financial_year=year, derived={"8": ("(a)", "from the books")}).to_dict()


def test_every_clause_of_3cd_is_placed_or_said_not_to_be_asked_and_never_both():
    codes = [c.code for c in form_3cd.CLAUSES]
    assert sorted(codes) == sorted([*form_26.CLAUSE_ITEMS, *form_26.NOT_ASKED])
    assert not set(form_26.CLAUSE_ITEMS) & set(form_26.NOT_ASKED)


def test_every_item_named_is_an_item_the_form_prints_with_those_words():
    named = {i for items in form_26.CLAUSE_ITEMS.values() for i in items} | {i for i, _ in form_26.ASKED_ONLY_BY_FORM_26}
    assert named <= set(form_26.ITEM_WORDS)
    for item, words in form_26.ITEM_WORDS.items():
        number, limb = re.match(r"(\d+)(\([a-z]\))?", item).groups()
        assert _flat(words) in FORM, f"item {item}: the stored form does not say {words!r}"
        # The words sit on a line that opens with the item's own number, or, for a limb, after that number and its letter.
        starts = [n for n, line in enumerate(FORM_LINES) if re.match(rf"{number}(\.| ?\(|\s)", line)]
        holds = [n for n, line in enumerate(FORM_LINES) if words[:28] in line]
        assert any(0 <= h - s <= 16 for h in holds for s in starts), f"item {item}: {words!r} is not beside that number"


def test_the_items_run_from_1_to_53_with_only_parts_a_to_c_left_out():
    held = {int(re.match(r"\d+", i).group()) for i in form_26.ITEM_WORDS}
    assert set(range(8, 54)) <= held
    used = {int(re.match(r"\d+", i).group()) for items in form_26.CLAUSE_ITEMS.values() for i in items}
    only = {int(i) for i, _ in form_26.ASKED_ONLY_BY_FORM_26}
    assert set(range(9, 54)) <= used | only, sorted(set(range(9, 54)) - used - only)


@pytest.mark.parametrize("clause,section", [
    ("22", "Micro, Small and Medium Enterprises"), ("26", "37(2)(g)"), ("34", "398(3)(a)"), ("30B", "177"), ("32", "119"), ("23", "36(3)")])
def test_a_clause_lands_on_the_item_that_names_its_2025_act_section(clause, section):
    wanted = form_26.CLAUSE_ITEMS[clause]
    numbers = {re.match(r"\d+", i).group() for i in wanted}
    windows = [" ".join(FORM_LINES[n:n + 45]) for n, line in enumerate(FORM_LINES) if any(re.match(rf"{x}\.", line) for x in numbers)]
    assert any(section in w for w in windows)


def test_the_form_is_the_report_and_the_particulars_of_section_63():
    assert "FORM NO. 26 [See rule 47] Audit report and Statement of particulars required to be furnished under section 63" in FORM


def test_a_year_up_to_2025_26_is_form_3cd_and_says_nothing_of_form_26():
    out = _register("2025-26")
    assert out["form_26"] is None and all(c["form_26_items"] is None for c in out["clauses"])
    doc = form_3cd_document({**out, "checklist_status": "draft"})
    assert [c.label for c in doc.tables[0].columns] == ["Clause", "Particulars", "Answer", "Source"]


def test_a_year_from_2026_27_names_form_26_and_each_clauses_item():
    out = _register("2026-27")
    assert "Form No. 26 under section 63 of the Income-tax Act 2025 (see rule 47" in out["form_26"]["sentence"]
    by = {c["code"]: c["form_26_items"] for c in out["clauses"]}
    assert by["18"] == ["36"] and by["44"] == ["52"] and by["30C"] == [] and by["26"] == ["32", "33(b)", "33(c)"]
    assert {a["item"] for a in out["form_26"]["asked_only_here"]} == {"14", "39", "42", "43", "44", "47", "48"}


def test_the_working_paper_of_that_year_carries_the_item_and_the_sentence():
    doc = form_3cd_document({**_register("2026-27"), "checklist_status": "draft"})
    assert [c.label for c in doc.tables[0].columns][:3] == ["Clause", "Form 26 item", "Particulars"]
    cells = {r.cells[0]: r.cells[1] for r in doc.tables[0].rows if r.cells[0]}
    assert cells["18"] == "36" and cells["30C"] == "Not asked" and all(len(r.cells) == 5 for r in doc.tables[0].rows)
    assert any("Form No. 26 under section 63" in n for n in doc.notes)
    assert any("Item 47" in n for n in doc.notes)


def test_items_20_and_21_are_the_schedules_and_the_register_says_part_d_numbers_them_the_other_way():
    """POST-A-732: the stored form asks for the section 92(2)(m) amount at 20 and the other amounts at 21 in Part D, and heads the
    two tables the other way round in its schedule. The map uses the schedule's numbers, and the notice says so."""
    asked_20 = FORM.index(_flat("20. Amount chargeable to income-tax under the head"))
    asked_21 = FORM.index(_flat("21. Amounts chargeable to income-tax (other than covered in"))   # the Yes/No column sits mid-line
    assert "Sl. No. 20 above) but not credited to profit & loss account" in FORM[asked_21:asked_21 + 200]
    table_20 = FORM.index(_flat("20. Particulars of amounts chargeable to income-tax but not credited to profit & loss account"))
    table_21 = FORM.index(_flat("21. Particulars of amount chargeable to income-tax under section 92(2)(m)"))
    assert asked_20 < asked_21 < table_20 < table_21
    assert "92(2)(m)" in FORM[asked_20:asked_21] and "92(2)(m)" not in FORM[table_20:table_21]
    assert form_26.ITEM_WORDS["21"].startswith("Particulars of amount chargeable to income-tax under section 92(2)(m)")
    sentence = form_26.notice("2026-27")["sentence"]
    assert form_26.ITEMS_20_AND_21 in sentence and "the other way round" in sentence
