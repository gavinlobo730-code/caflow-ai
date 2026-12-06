"""A partnership firm and an LLP whose audit is unknown keep 31 July, and the reading of the two Acts that decides it is held
(POST-A-636).

WHAT WAS OPEN
    From FY 2025-26 the ITR due-date table (Explanation 2 to s. 139(1) as substituted by the Finance Act 2026, and the 2025 Act's
    s. 263(1)(c) after it) gives 31 August to an "Assessee having income from profits and gains of business or profession whose
    accounts are not required to be audited" (row 3(i)) and 31 July to "Any other assessee" (row 4). A proprietorship is shown
    31 August because its label says it carries on a business. A firm and an LLP were kept at 31 July, on the stated ground that
    the Indian Partnership Act 1932 and the LLP Act 2008 had not been read.

WHAT THE READING FOUND
    Both Acts were read on India Code on 06-12-2026. Each makes a firm and an LLP an arrangement FORMED to carry on a business
    (Partnership Act s. 4; LLP Act s. 11(1)(a)), but row 3(i) asks about a head of income in the year, and neither Act settles
    that: an LLP is a body corporate with perpetual succession (s. 3(2)) that the Act expects may stop carrying on business
    (s. 75 strikes off such an LLP), and rent from a house the firm owns is charged under "Income from house property" (Income-tax
    Act 2025 s. 20(1) and s. 26(4)). So row 4 is not ruled out, and the earliest date stays. No date changes in this change.

WHAT IS HELD
    * a firm and an LLP, in every spelling the client form stores, are 31 July and undecided for FY 2025-26 and tax year 2026-27,
      and the gap says that whether the client has business income is not recorded;
    * neither is in the set of entity types whose label says they carry on a business, and a proprietorship still is;
    * the words the reading rests on are in the stored text of each Act and of the Income-tax Act 2025, so an edit of either side
      fails here.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from services import compliance_obligation_service as ob

_SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources"
_PARTNERSHIP = _SOURCES / "partnership-and-llp" / "indian-partnership-act-1932.txt"
_LLP = _SOURCES / "partnership-and-llp" / "limited-liability-partnership-act-2008.txt"
_ITA_2025 = _SOURCES / "income-tax" / "income-tax-act-2025.txt"

_FIRM_AND_LLP = ("Partnership", "Partnership Firm", "LLP", "Limited Liability Partnership")


def _flat(path: Path) -> str:
    return re.sub(r"\s+", " ", path.read_text(encoding="utf-8"))


@pytest.mark.parametrize("entity_type", _FIRM_AND_LLP)
@pytest.mark.parametrize(("fy", "due"), [("2025-26", "2026-07-31"), ("2026-27", "2027-07-31")])
def test_a_firm_or_an_llp_whose_audit_is_unknown_is_31_july(entity_type, fy, due):
    r = ob.itr_due_date_for_client(fy, entity_type)
    assert r["due_date"] == due
    assert r["decided"] is False and r["is_audit"] is False
    gap = r["statutory_gaps"][0]
    assert "31 August for income from business or profession" in gap
    assert "Whether this client has such income is not recorded" in gap


@pytest.mark.parametrize("entity_type", _FIRM_AND_LLP)
def test_an_audit_engagement_still_makes_it_31_october(entity_type):
    r = ob.itr_due_date_for_client("2025-26", entity_type, has_tax_audit_engagement=True)
    assert (r["due_date"], r["decided"]) == ("2026-10-31", True)


def test_neither_is_read_as_carrying_on_a_business_and_a_proprietorship_still_is():
    for entity_type in _FIRM_AND_LLP:
        assert ob.normalise_entity_type(entity_type) not in ob._CARRIES_ON_BUSINESS, entity_type
    assert ob.normalise_entity_type("Proprietorship") in ob._CARRIES_ON_BUSINESS
    assert ob.itr_due_date_for_client("2025-26", "Proprietorship")["due_date"] == "2026-08-31"


def test_the_partnership_act_makes_a_firm_an_arrangement_for_a_business():
    act = _flat(_PARTNERSHIP)
    for words in (
        "(ACT NO. 9 OF 1932)",
        "(b) “business” includes every trade, occupation and profession;",
        "“Partnership” is the relation between persons who have agreed to share the profits of a business carried on by all or "
        "any of them acting for all.",
        "Persons who have entered into partnership with one another are called individually “partners” and collectively “a firm”",
    ):
        assert words in act, words


def test_the_llp_act_lets_an_llp_exist_while_it_carries_on_no_business():
    act = _flat(_LLP)
    for words in (
        "(ACT NO. 6 OF 2009)",
        "(e) “business” includes every trade, profession, service",
        "(2) A limited liability partnership shall have perpetual succession.",
        "(a) two or more persons associated for carrying on a lawful business with a view to profit shall subscribe their names "
        "to an incorporation document;",
        "Where the Registrar has reasonable cause to believe that a limited liability partnership is not carrying on business or "
        "its operation",
    ):
        assert words in act, words


def test_the_income_tax_act_charges_a_house_the_assessee_owns_as_house_property():
    act = _flat(_ITA_2025)
    for words in (
        "(b) Income from house property; (c) Profits and gains of business or profession;",
        # s. 20(1); the margin note "Income from house property." sits between "lands" and "appurtenant" in the text
        "20. (1) The annual value of property consisting of any buildings or lands",
        "appurtenant thereto, owned by the assessee shall be chargeable to income-tax under the head “Income from house property”.",
        "Any income from letting out of a residential house or a part of it by the owner shall not be included in income under "
        "sub-section (1) and shall be chargeable only under the head “Income from house property”.",
    ):
        assert words in act, words


def test_the_service_names_the_reading_beside_the_set():
    source = Path(ob.__file__).read_text(encoding="utf-8")
    note = source[:source.index("_CARRIES_ON_BUSINESS = frozenset(")]
    note = note[note.rindex("#: Entity types whose label"):]
    assert "POST-A-636" in note and "docs/compliance/sources/partnership-and-llp/" in note
    assert "neither read here" not in note
