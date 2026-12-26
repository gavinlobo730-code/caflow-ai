"""MCA's XBRL names are a registry with a verified marker, and every one of them is in MCA's own taxonomy (POST-A-118, POST-C-170).

WHAT WAS WRONG
    First (POST-A-118) a version was a string nothing read. Then (POST-C-170) MCA's taxonomy arrived and the 35 names held were checked against it:
    all 35 carried a prefix it does not have and five do not exist in it, so any file made here would have been refused.

WHAT IS HELD
    * every name, the kind of period it is stated for, which are mandatory and which may not be negative are the stored texts' own, read here from
      `docs/compliance/sources/mca-xbrl/`;
    * a total is made only of lines above it, and every line of the year-end statements has a place;
    * `verified` and `LATEST_VERIFIED_TAXONOMY` move only together, and neither has: no file has been run through MCA's tool (POST-C-910);
    * a version this product does not hold is refused and nothing is stored under it.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

import domain.income_tax.xbrl_taxonomy as tax
from domain.reporting import year_end_lines

SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "mca-xbrl"
NAMES = (SOURCES / "c-and-i-taxonomy-2016-names.txt").read_text(encoding="utf-8")
RULES = (SOURCES / "c-and-i-business-rules-v1.3.txt").read_text(encoding="utf-8")
T = tax.TAXONOMY_BY_VERSION["CI_2016"]


def _periods() -> dict[str, str]:
    """in-gaap name -> "instant" or "duration", as the taxonomy lists it."""
    return {m[1]: m[2] for m in re.finditer(r"in-gaap:(\w+) \| [^\n]*\b(instant|duration)\b", NAMES)}


def _rule_of(name: str, statement: str) -> str:
    start = RULES.index("[100100] Balance sheet" if statement == tax.BALANCE_SHEET else "[100200] Statement of profit and loss")
    end = RULES.index("[100200]" if statement == tax.BALANCE_SHEET else "[100300]", start)
    found = re.search(rf"^{name}(?: \| (.*))?$", RULES[start:end], re.M)
    assert found, f"{name} is not in MCA's rules"
    return found[1] or ""


@pytest.mark.parametrize("line", T.lines, ids=lambda ln: ln.code)
def test_every_name_its_period_and_its_rule_are_mcas_own(line):
    assert _periods()[line.name] == ("instant" if line.statement == tax.BALANCE_SHEET else "duration")
    rule = _rule_of(line.name, line.statement)
    # Total equity and liabilities is mandatory by its own rule ("equal to value entered in element 'Assets'"), not by the word.
    assert line.mandatory is bool(re.search(r"mandatory", rule, re.I)) or line.code == "equity_and_liabilities", rule
    assert line.not_negative is bool(re.search(r"greater than (?:or )?equal to zero", rule, re.I)), rule


def test_the_two_statements_carry_every_mandatory_line_of_mcas_rules():
    """What the rules make mandatory on the two statements, less what only a consolidated or a discontinuing company has."""
    held = {ln.name for ln in T.lines}
    for heading, after in (("[100100] Balance sheet", "[100200]"), ("[100200] Statement of profit and loss", "[100300]")):
        block = RULES[RULES.index(heading):RULES.index(after, RULES.index(heading))]
        for name, rule in re.findall(r"^(\w+) \| (.*mandatory.*)$", block, re.M | re.I):
            if re.search(r"in case", rule, re.I):
                continue
            assert name in held | {"BasicEarningPerEquityShare", "DilutedEarningsPerEquityShare"}, f"{name}: {rule}"


def test_the_namespaces_and_the_entry_point_are_the_ones_read_from_the_download():
    for text in (T.namespace, T.company_namespace, T.entry_point):
        assert text in NAMES
    assert "in-bse-fin" not in NAMES and T.prefix == "in-gaap"


def test_a_total_is_made_only_of_lines_above_it_and_each_part_once():
    seen: set[str] = set()
    used: list[str] = []
    for ln in T.lines:
        for part, sign in ln.parts:
            assert part in seen and sign in (1, -1), f"{ln.code} adds {part}, which is not above it"
            used.append(part)
        assert ln.code not in seen
        seen.add(ln.code)
    # profit before tax feeds one line and the revenue one: nothing is counted twice.
    assert len(used) == len(set(used))
    assert len({ln.name for ln in T.lines}) == len(T.lines)


def test_every_line_of_the_year_end_statements_has_a_place():
    theirs = {*year_end_lines.BS_EQUITY_LIABILITY_LINES, *year_end_lines.BS_ASSET_LINES, *year_end_lines.PL_INCOME_LINES,
              *year_end_lines.PL_EXPENSE_LINES, *year_end_lines.PL_TAX_LINES}
    assert theirs <= {ln.code for ln in T.lines}


def test_the_verified_flag_and_the_marker_only_move_together():
    verified = {v for v, t in tax.TAXONOMY_BY_VERSION.items() if t.verified}
    if tax.LATEST_VERIFIED_TAXONOMY is None:
        assert not verified, f"{sorted(verified)} are flagged verified but LATEST_VERIFIED_TAXONOMY is None"
        assert "has been run through MCA's XBRL Validation Tool yet" in tax.taxonomy_notice(None)
    else:
        assert tax.LATEST_VERIFIED_TAXONOMY in verified


def test_a_blank_version_is_the_default_and_one_not_held_is_refused_naming_what_is(monkeypatch):
    assert tax.taxonomy_for(None).version == tax.taxonomy_for("  ").version == tax.DEFAULT_TAXONOMY
    with pytest.raises(tax.UnknownTaxonomy) as refused:
        tax.taxonomy_for("MCA_2023")
    assert isinstance(refused.value, ValueError) and "MCA_2023" in str(refused.value) and "CI_2016" in str(refused.value)
    assert "not one this product holds" in tax.taxonomy_notice("MCA_2023")
    monkeypatch.setitem(tax.TAXONOMY_BY_VERSION, "NEXT", tax.Taxonomy(**{**T.__dict__, "version": "NEXT", "verified": True}))
    assert tax.taxonomy_notice("NEXT") is None
