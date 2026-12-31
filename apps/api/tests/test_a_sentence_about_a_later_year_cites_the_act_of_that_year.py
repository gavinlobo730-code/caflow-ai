"""A sentence about tax year 2026-27 cites the Income-tax Act 2025, and one about FY 2025-26 or earlier is what it was (POST-B-119).

`domain/income_tax/act_2025_places.py` holds where the 2025 Act puts each rule the income-tax side cites. This file holds the table to the stored Act and to
the sentences:

  1. every place it names is a sub-section, clause or Table row the stored text of that section prints, and every section carries words of the rule moved;
  2. no sentence the engines can say about a later year still cites a 1961 section, but for the ones on a list with the reason;
  3. an earlier year is untouched to the letter, a key and what a person typed are never changed, and an answer said twice is the same answer;
  4. the routes a CA reads a year's answer from pass through it.
"""
from __future__ import annotations

import ast
import re
from functools import lru_cache
from pathlib import Path

import pytest

from domain.income_tax import act_2025_places as places
from domain.income_tax.act_2025_places import in_act_words, say
from tests import seams

API = Path(__file__).resolve().parents[1]
ACT = API.parents[1] / "docs/compliance/sources/income-tax/income-tax-act-2025.txt"
LATER = "2026-27"

#: Words of the rule, as the stored section prints them (spaces and line breaks apart).
WORDS = {
    "332": "make an application for registration",
    "2": "In this Act", "11": "any income enumerated in Schedules II", "16": "salary", "17": "perquisite", "18": "profits in lieu of salary", "19": "Standard deduction", "20": "annual value of property",
    "21": "the actual rent received or receivable by the owner", "22": "30% of the annual value", "23": "unrealised rent realised subsequently",
    "24": "definite and ascertainable share", "25": "transfers without adequate consideration", "26": "Profits and gains of business or profession", "33": "in respect of depreciation of",
    "35": "remuneration to a working partner", "36": "specified banking or online", "37": "micro or small enterprise", "43": "foreign exchange rates",
    "46": "specified business", "58": "presumptive basis", "61": "Non-", "62": "books of account", "63": "ten crore rupees",
    "72": "cost of acquisition of the asset", "74": "depreciable", "76": "Market Linked Debenture", "78": "stamp duty value", "82": "residential house",
    "83": "agricultural", "85": "long-term specified asset", "86": "net consideration", "90": "acquired before the 1st February, 2018",
    "92": "inseparable from the letting of such machinery, plant or furniture", "93": "laid out or expended wholly and exclusively",
    "108": "shall be set off against", "109": "to the extent of ₹ 200000", "110": "Income from house property", "111": "short-term capital asset",
    "112": "so much of the loss not so set off", "113": "speculation business", "114": "specified business", "115": "race horses",
    "119": "not less than 51% of the voting power", "121": "no loss which has", "123": "Schedule XV",
    "124": "pension scheme", "125": "Agnipath", "126": "health insurance", "127": "dependant", "128": "prescribed", "129": "higher education",
    "130": "1st April, 2016", "131": "31st March, 2022", "133": "National Defence Fund", "134": "payment of rent", "140": "eligible start-up", "144": "Special Economic Zone",
    "146": "30% of additional employee cost", "149": "co-operative society", "153": "interest on deposits", "154": "person with disability",
    "156": "₹ 12500", "157": "arrears", "159": "agreement", "160": "no agreement", "172": "report from an", "194": "virtual digital asset", "195": "section 102",
    "196": "at the rate of 20%", "197": "12.5%", "198": "₹ 125000", "199": "25%", "200": "at the rate of 22%", "201": "manufacturing",
    "202": "New tax regime", "203": "co-operative society", "204": "co-operative society", "206": "minimum alternate tax", "263": "furnish a return of his income",
    "266": "before furnishing the return", "270": "intimation", "289": "after the expiry of sixty months", "391": "specified security or sweat equity", "307": "maximum marginal rate", "336": "taxable regular income", "337": "Any anonymous donation", "310": "association of persons or body of individuals",
    "311": "indeterminate or unknown", "390": "treated as payment of tax on behalf of the person", "392": "eligible start-up", "393": "at the time of credit", "394": "collect", "403": "is of the age of sixty years or more", "404": "₹10000 or more",
    "405": "amount of advance tax payable", "408": "15th June", "412": "in default", "423": "return of income", "424": "less than 90% of the assessed tax",
    "425": "Shortfall", "428": "a sum of ₹5000", "510": "information statement in such form",
}
#: A citation that stays in the 1961 Act's words in an answer about a later year, with why.
STAYS = {
    "8": "a company's or a trust's own label, not a section of the income-tax law",
    "15": "MSMED Act s.15", "16": "MSMED Act s.16", "23": "MSMED Act s.23", "2(b)": "MSMED Act s.2(b)",
    "164(2)": "said of FY 2025-26 or earlier only: s.334(1)(b) of the 2025 Act settles the question it leaves open", "25F(b)": "the Industrial Disputes Act 1947's", "16(ii)": "said of FY 2025-26 or earlier only: the 2025 Act gives no such deduction",
    "21(6)": "quoted from section 202(2)(a)(v) of the 2025 Act", "22(1)(b)": "quoted from the same", "22(1)(c)": "the 2025 Act's own, set beside it",
    "143": "Companies Act 2013 s.143", "3(4)(b)": "Finance Act 2026", "38(2)": "the printed return of AY 2026-27", "40(a)(ii)": "the 1961 half of a pair chosen by year",
    "40A(7)(a)": "the 1961 half of a pair chosen by year (book_to_tax_bridge)",
    "37(1)": "the 1961 half of a pair chosen by year (bridge_fixed_assets)", "41(1)": "the 1961 half of a pair chosen by year (bridge_fixed_assets)", "43(6)(c)": "the 1961 half of a pair chosen by year (bridge_fixed_assets)",
    "34(1)": "the 2025 half of a pair chosen by year (bridge_fixed_assets)", "38(1)(a)": "the 2025 half of a pair chosen by year (bridge_fixed_assets)", "41(1)(c)": "the 2025 half of a pair chosen by year (bridge_fixed_assets)",
    "112(1)(c)(iii)": "said of a transfer before 23 July 2024 only", "115JAA": "the credit of the 1961 Act, by its own name", "115JD": "the credit of the 1961 Act, by its own name",
    "115JEE(2)": "the 1961 half of a pair chosen by year (minimum_tax)", "115JC(4)(i)": "the 1961 half of a pair chosen by year (minimum_tax)",
    "115JC(4)(ii)": "the 1961 half of a pair chosen by year (minimum_tax)", "115JC(5)(i)": "the 1961 half of a pair chosen by year (minimum_tax)",
    "115BAC(1)": "the option of FY 2021-22 and FY 2022-23, said of those years only", "115BAC(5)": "the same", "115BAC(5)(i)": "the same",
    "115BAC(5)(ii)": "the same", "115JC(1)": "a society's rate of FY 2021-22, said of that year only",
    "115JC(5)(ii)": "the 1961 half of a pair chosen by year (minimum_tax)", "271B": "the penalty that ended with the 1961 Act",
}
#: Modules that print or read a RETURN of the 1961 Act, or speak by year already.
NOT_ASKED = {"itr_json.py", "form_3cd.py", "form_26.py", "form_3cd_clause_40.py", "form_3cd_clause_35.py", "return_type.py", "form_eligibility.py",
             "act_2025.py", "act_2025_places.py", "trust_income.py", "trust_basis.py", "section_80p.py", "schedule_hp_rows.py", "schedule_cg_rows.py"}


@lru_cache(maxsize=1)
def _sections() -> dict[int, str]:
    lines = ACT.read_text(encoding="utf-8").split("\n")
    here = next(i for i, l in enumerate(lines) if re.search(r"(^|\s)1\. \(1\) This Act may be called", l))
    starts = {1: here}
    for n in range(2, 537):
        head = re.compile(rf"(^|\s){n}\. ?(\(1\)|[A-Z“‘—(])")
        found = next((i for i in range(here, min(here + 1500, len(lines))) if head.search(lines[i]) and "Sl. No" not in lines[i]), None)
        if found is not None:
            starts[n] = here = found
    out = {}
    order = sorted(starts)
    for n, after in zip(order, [*order[1:], None], strict=True):
        end = starts[after] if after else starts[n] + 300
        # The marginal note is printed over the end of the section before, so a few lines are read either side.
        out[n] = re.sub(r"\s+", " ", " ".join(lines[max(0, starts[n] - 3):end + 6]))
    return out


def _named_places() -> set[str]:
    named = set(places.PLACES.values())
    for _pattern, words in places.PHRASES:
        named |= {p.replace("{0}", "").lstrip("§") for p in re.findall(r"<([^<>]+)>", words)}
    return {re.sub(r"^(?:s\.|section )", "", p) for whole in named for p in re.split(r" and §?|, §", re.sub(r"Nos\. (\d+) (?:and|to|or) \d+", r"No. \1", whole)) if re.match(r"(?:s\.|section )?\d", p)}


def test_every_place_is_one_the_stored_act_prints():
    wrong = []
    for place in sorted(_named_places()):
        number, rest = re.match(r"(\d+)(.*)", place).groups()
        text = _sections().get(int(number), "") or _sections()[int(number) - 1]
        for label in re.findall(r"\(([0-9a-zA-Z]+)\)", rest.split(" (Table")[0]):
            if f"({label})" not in text:
                wrong.append(f"{place}: ({label}) is not printed in section {number}")
        for row in re.findall(r"Sl\. No\. (\d+)", rest):
            if not re.search(rf"(?<!\d){row}\. ", text):
                wrong.append(f"{place}: the Table has no serial number {row}")
        if number not in WORDS:
            wrong.append(f"{place}: section {number} has no words here to be held to")
        elif WORDS[number].replace(" ", "").lower() not in text.replace(" ", "").lower():
            wrong.append(f"{place}: section {number} does not print {WORDS[number]!r}")
    assert not wrong, "\n".join(wrong)
    assert len(_named_places()) > 120


#: Beside the engines, the modules whose words leave by the doors below.
ALSO_SPEAK = ("routers/income_tax.py", "services/filing_season_service.py", "services/income_tax_worksheet_service.py", "services/msme_43bh_service.py",
              "services/section_32_service.py", "services/section_80jjaa_service.py", "services/self_assessment_service.py")
#: Sections of the 2025 Act that a module speaking by year already writes itself.
ALREADY = {"29", "35", "58", "61", "62", "63", "146", "149", "200", "201", "202", "206", "263", "536"}


def _sentences():
    for path in [*sorted((API / "domain/income_tax").glob("*.py")), *(API / f for f in ALSO_SPEAK)]:
        if path.name in NOT_ASKED:
            continue
        tree = ast.parse(seams.text(path))
        docstrings = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)}
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings and places._CITED.search(node.value):
                yield f"{path.name}:{node.lineno}", node.value


def _cited(text: str) -> list[str]:
    """Each section a sentence cites as the income-tax law's, without the ones that name their own Act or another's."""
    return [n for m in places._CITED.finditer(text) if not places._NAMES_ITS_ACT.search(text[m.end():]) and not places._ANOTHER_LAW_BEFORE.search(text[:m.start()])
            for n in re.findall(places._NUMBER, m["list"])]


def test_no_sentence_about_a_later_year_is_left_citing_the_1961_act():
    left, seen, used = [], 0, set()
    for where, text in _sentences():
        seen += 1
        after = _cited(in_act_words(text, LATER))
        for number in _cited(text):
            # What went in as it came out was not moved: it is a later section already, or one with a reason to stay.
            if number in after and number not in places.PLACES:
                if number in STAYS:
                    used.add(number)
                elif re.match(r"\d+", number).group() not in ALREADY:
                    left.append(f"{where}: {number} in {text[:120]!r}")
        # And nothing that has a place is still written the old way.
        left += [f"{where}: {n} was not moved" for n in after if n in places.PLACES and re.search(r"\d[A-Z]", n)]
    assert not left, "these still cite the 1961 Act for tax year 2026-27: add the place, or the reason, to the table\n" + "\n".join(left)
    assert seen > 250
    assert not set(STAYS) - used, f"nothing says these any more: {sorted(set(STAYS) - used)}"


def test_an_earlier_year_is_untouched_to_the_letter():
    for _where, text in _sentences():
        assert in_act_words(text, "2025-26") == text
        assert in_act_words(text, "2019-20") == text


def test_a_sentence_said_twice_is_the_same_sentence():
    for where, text in _sentences():
        once = in_act_words(text, LATER)
        assert in_act_words(once, LATER) == once, where


@pytest.mark.parametrize("before, after", [
    ("The section 87A rebate was limited to the tax", "The section 156 (2025 Act) rebate was limited to the tax"),
    ("is NOT set off (Section 115BAC(2)(ii)(b)), and Section 115BAC(3) treats it as used.",
     "is NOT set off (Section 202(2)(b)(ii), 2025 Act), and Section 202(3) treats it as used."),
    ("(IT Act §208, on the tax computed under §209) and no §234C interest arises.", "(§404, 2025 Act, on the tax computed under §405) and no §425 interest arises."),
    ("the tax due (Explanation 1 to §234C).", "the tax due (§425(5), 2025 Act)."),
    ("Section 80C/80CCD(1B) deductions are not available.", "Section 123/124(3) (2025 Act) deductions are not available."),
    ("It is carried forward for eight assessment years.", "It is carried forward for eight tax years."),
    ("Leave encashment on retirement — §10(10AA)", "Leave encashment on retirement — section 19(1) (Table: Sl. Nos. 13 and 14), 2025 Act"),
    ("Section 112 (Finance (No. 2) Act 2024)", "Section 197 (2025 Act)"),
])
def test_the_words(before, after):
    assert in_act_words(before, LATER) == after


@pytest.mark.parametrize("text", [
    "Section 58(4) of the Income-tax Act 2025 allows no loss.", "(section 146 of the 2025 Act from tax year 2026-27)", "s.33B of the 1961 Act",
    "Companies Act 2013 §139 with §143", "MSMED §15 runs from the day of acceptance", "s.202(4)(a)(iii) and (iv)", "Rs 80 lakh", "80C", "AY 2024-25",
    "from assessment year 2023-24",
])
def test_what_is_left_alone(text):
    assert in_act_words(text, LATER) == text


def test_a_key_and_what_a_person_typed_are_never_changed():
    answer = {"80C": 1, "§80C": "§80C", "vendor_name": "Section 22 Traders", "payload": {"label": "Section 22, Kharghar"}, "lines": [{"reference": "§32", "amount_paise": 80}]}
    said = say(answer, LATER)
    assert list(said) == list(answer)
    assert said["vendor_name"] == "Section 22 Traders" and said["payload"] == {"label": "Section 22, Kharghar"}
    assert said["§80C"] == "§123 (2025 Act)" and said["lines"] == [{"reference": "§33 (2025 Act)", "amount_paise": 80}]
    assert say(answer, "2025-26") is answer


#: The doors a year's answer leaves by, each of which says its sentences for that year. A new route that answers about a year is added here with its call.
DOORS = {
    "routers/income_tax.py": {
        "advance_tax_unforeseen_income", "book_to_tax_bridge", "compute_234ab_interest", "compute_advance_tax_interest", "compute_capital_gains_endpoint",
        "compute_itr", "compute_presumptive_44ad", "compute_presumptive_44ada", "compute_presumptive_44ae", "create_capital_gains",
        "get_capital_gain_exemption", "list_self_assessment_challans", "msme_section_43bh_export", "msme_section_43bh", "regime_election", "section_32_depreciation",
        "section_80jjaa_working", "tax_audit_applicability"},
    "routers/income_tax_worksheets.py": {"read_worksheet", "save_worksheet"}, "routers/form_26as.py": {"get_claimable_credit"},
    "routers/itr_workspace.py": {"filing_season_compute"},
}


def test_the_doors_a_years_answer_leaves_by_say_it_for_the_year():
    for rel, _names in DOORS.items():
        tree = ast.parse(seams.text(API / rel))
        said = {f.name for f in ast.walk(tree) if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)) and f.decorator_list
                for c in ast.walk(f) if isinstance(c, ast.Call)
                and ((isinstance(c.func, ast.Name) and c.func.id == "_about_year") or (isinstance(c.func, ast.Attribute) and c.func.attr == "say"))}
        assert said == DOORS[rel], rel


def _compute(fy: str):
    from models.income_tax_requests import ComputeITRRequest
    from routers.income_tax import compute_itr
    asked = ComputeITRRequest(
        fy=fy, use_new_regime=False, gross_salary_paise=18_00_000_00, business_income_paise=6_00_000_00, capital_gains_stcg_paise=3_00_000_00,
        capital_gains_ltcg_paise=4_00_000_00, s80c={"ppf_paise": 1_50_000_00}, house_property_income_paise=-3_00_000_00)
    return compute_itr(asked, {"firm_id": "firm-1", "id": "u1"})["data"]


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from _strings(v)


def test_a_computation_read_through_its_route_is_in_its_years_words():
    this_year, last_year = list(_strings(_compute("2026-27"))), list(_strings(_compute("2025-26")))
    old = {n for n in places.PLACES if not n[0].isdigit() or re.match(r"\d+[A-Z]", n)}
    cites = [s for s in this_year if any(n in old for m in places._CITED.finditer(s) for n in re.findall(places._NUMBER, m["list"])
                                         if not places._NAMES_ITS_ACT.search(s[m.end():]))]
    assert not cites, cites
    assert any("2025 Act" in s for s in this_year) and not any("(2025 Act)" in s or ", 2025 Act" in s for s in last_year)
