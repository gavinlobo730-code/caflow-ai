"""A sentence about tax year 2026-27 or later, with its 1961-Act citations given in the Act that governs that year (POST-B-119).

WHAT WAS WRONG
    The computation of tax year 2026-27 applies the right figures and said why in the numbers of an Act that no longer governs the year: "§80C", "§71(3A)",
    "§234B". A CA who opens the Income-tax Act 2025 at section 80C finds nothing, and at section 72 or 78 finds a different rule.

HOW IT WORKS
    `in_act_words(text, financial_year)` leaves a sentence about a year to 31-3-2026 exactly as it is. For a later year each citation that `PLACES` holds is
    replaced by the place the 2025 Act puts the same rule, and the Act is named once in each sentence. A citation `PLACES` does not hold is left as written:
    nothing is guessed. `say(payload, financial_year)` does it for every sentence of an answer, at the door it leaves by, so a sentence added to an engine
    later is covered without being remembered.

WHAT WAS READ
    Every place was read in the Income-tax Act 2025 as stored (docs/compliance/sources/income-tax/income-tax-act-2025.txt) on 28-12-2026, with the Finance
    Act 2026's amendments of it (none moves a place named here). `tests/test_a_sentence_about_a_later_year_cites_the_act_of_that_year.py` holds each row to
    words the stored section prints.

WHAT IT DOES NOT TOUCH
    A key (`80C`, `17(1)`), a figure, a sentence that already names its Act, and the modules that already speak by year (`minimum_tax`, `regime_election`,
    `tax_audit`, `presumptive`): the places they write are the 2025 Act's own numbers, and none of those is a key here.
"""
from __future__ import annotations

import re
from functools import lru_cache, partial
from typing import Any

from domain.tds.vocabulary import ACT_2025, act_for_fy

#: The first tax year of the 2025 Act (s. 536 with s. 1(3)): a label for a screen is said for it.
FROM_YEAR = "2026-27"

_SCH3 = "Schedule III (Table: Sl. No. {})"
_S19 = "section 19(1) (Table: Sl. No{})"

#: The 1961 Act's place -> the 2025 Act's. A value that begins with a letter is written whole; a number takes the sentence's own "§", "s." or "section".
PLACES: dict[str, str] = {
    # Definitions (s.2).
    "2(11)": "2(17)", "2(22)(e)": "2(40)(e)", "2(24)(ix)": "2(49)(n)", "2(28A)": "2(59)", "2(29C)": "2(70)", "2(42A)": "2(101)", "2(48)": "2(112)",
    # Salaries. The exemptions of s.10 for an employee are deductions of s.19(1) or rows of Schedule III.
    "10(5)": _SCH3.format("8"), "10(13A)": _SCH3.format("11"), "10(14)(i)": _SCH3.format("12"), "10(14)(ii)": _SCH3.format("13"),
    "10(10)": _S19.format("s. 3 to 6"), "10(10A)": _S19.format("s. 7 to 9"), "10(10AA)": _S19.format("s. 13 and 14"), "10(10C)": _S19.format(". 12"),
    "10(10)(i)": _S19.format("s. 3 and 4"), "10(10)(ii)": _S19.format(". 5"), "10(10)(iii)": _S19.format(". 6"), "10(10A)(i)": _S19.format(". 7"),
    "10(10A)(ii)": _S19.format(". 8"), "10(10A)(iii)": _S19.format(". 9"), "10(10B)": _S19.format("s. 10 and 11"),
    "10(23AAB)": "Schedule VII (Table: Sl. No. 3)",
    "10AA": "144", "16(ia)": _S19.format(". 2"), "16(iii)": _S19.format(". 1"),
    "17(1)": "16", "17(2)(vii)/(viia)": "17(1)(h) and (i)", "17(2)(vii)": "17(1)(h)", "17(2)": "17(1)", "17(3)": "18(1)", "192(1C)": "392(3)", "191(2)": "391(2)", "156(2)": "289(3)", "17(2)(vi)": "17(1)(d)", "80-IAC": "140",
    # House property.
    "22": "20", "23(1)": "21(1)", "23(1)(a)": "21(1)", "23(1)(c)": "21(2)", "23(2)": "21(6)", "23(3)(a)": "21(7)(b)", "23(4)(b)": "21(7)(a)", "23(5)": "21(5)",
    "24(a)": "22(1)(a)", "24(b)": "22(1)(b)", "25A": "23", "26": "24",
    # Business income.
    "32": "33", "32(1)": "33(1)", "32(1)(iia)": "33(8)", "32(2)": "33(11)", "35AD": "46", "40(b)": "35(e)", "40A": "36", "40A(3)": "36(4)", "43B": "37", "43B(h)": "37(2)(g)",
    "28(via)": "26(2)(j)", "43AA": "43", "44AA": "62", "44AA(1)": "62(4)", "44AB": "63", "44AB(a)": "63(1) (Table: Sl. No. 1(a))",
    "44AB(b)": "63(1) (Table: Sl. No. 1(c))", "44AB(c)": "63(1) (Table: Sl. No. 2)", "44AB(d)": "63(1) (Table: Sl. No. 2)",
    "44AB(e)": "63(1) (Table: Sl. No. 2)", "44BB": "61(2)", "44BBB": "61(2)",
    "44AD": "58(2) (Table: Sl. No. 1)", "44AD(1)": "58(2) (Table: Sl. No. 1)", "44AD(2)": "58(4)", "44AD(4)": "58(7)", "44AD(5)": "58(8)",
    "44ADA": "58(2) (Table: Sl. No. 3)", "44ADA(1)": "58(2) (Table: Sl. No. 3)", "44ADA(4)": "58(3)",
    "44AE(3)": "58(5)", "44AE(7)": "58(3)", "44AE": "58(2) (Table: Sl. No. 2)",
    # Other sources: a house let with furniture or plant.
    "56(2)(ii)": "92(2)(f)", "56(2)(iii)": "92(2)(g)", "57(ii)": "93(1)(c)", "57(iii)": "93(1)(e)",
    # Capital gains.
    "48": "72", "48(i)": "72(1)(a)", "50": "74", "50AA": "76", "50C": "78", "54": "82", "54B": "83", "54EC": "85", "54F": "86",
    "55(1)(b)": "90(1)(b)", "55(2)(ac)": "90(7)", "55(2)(ac)(i)": "90(7)", "55(2)(ac)(ii)": "90(7)(b)", "55(2)(b)(i)": "90(9)",
    "111A": "196", "112": "197", "112(1)": "197(1)", "112A": "198", "112A(2)": "198(2)", "115BBH": "194(1) (Table: Sl. No. 4)",
    "115BBH(2)(a)": "194(1) (Table: Sl. No. 4)", "115BBH(2)(b)": "194(1) (Table: Sl. No. 4)",
    # Losses.
    "70(2)": "108(2)(a)", "70(3)": "108(2)(b)", "71(1)": "109(1)", "71(2)": "109(1)", "71(2A)": "109(1)(a)", "71(3)": "109(2)", "71(3A)": "109(1)(b)",
    "71B": "110", "72": "112", "72(2)": "112(3)", "72(3)": "112(2)", "73": "113", "73(1)": "113(1)", "73(4)": "113(3)", "73A": "114", "73A(2)": "114(2)",
    "74": "111", "74(1)(a)": "111(1)(a)(i)", "74(1)(b)": "111(1)(a)(ii)", "74(2)": "111(2)", "74A": "115", "78": "119(1)", "79": "119(3)", "80": "121",
    # Deductions. 80C, 80CCC and the employee's own 80CCD(1) are one section and its Schedule XV.
    "80C": "123", "80C(1)": "123", "80CCD(1B)": "124(3)", "80CCD(2)": "124(1)", "80CCH(2)": "125(2)", "80D": "126", "80D(1)": "126(1)", "80DD": "127",
    "80DD(1)": "127(1)", "80DDB": "128", "80E": "129", "80EE": "130", "80EEA": "131", "80G": "133", "80G(4)": "133(2)", "80G(5D)": "133(5)", "80GG": "134",
    "80JJAA": "146", "80P": "149", "80TTA": "153", "80TTA(1)": "153(1)", "80TTB": "153", "80U": "154", "80U(1)": "154(1)",
    # Regimes, rebate and reliefs.
    "87A": "156", "89": "157", "90": "159(1)", "90A": "159(2)", "91": "160", "115BA": "199", "115BAA": "200", "115BAA(2)(ii)": "200(1)(b)",
    "115BAB": "201", "115BAC": "202", "115BAC(1A)": "202(1)", "115BAC(2)": "202(2)", "115BAC(2)(ii)(a)": "202(2)(b)(i)",
    "115BAC(2)(ii)(b)": "202(2)(b)(ii)", "115BAC(3)": "202(3)", "115BAC(6)": "202(4)", "115BAC(6)(i)": "202(4)(a)", "115BAC(6)(ii)": "202(4)(b)",
    "115BAD": "203", "115BAD(2)(ii)": "203(1)(b)", "115BAE": "204", "115BAE(2)(c)(ii)": "204(3)(b)", "115BBE": "195",
    "12AB": "332", "115BBC": "337 (Table: Sl. No. 1)", "115BBI": "337",
    # Associations and trusts.
    "115JB": "206(1)", "115JC": "206(2)",
    "86": "310", "164": "307", "164(1)": "307(1) and (2)", "167B": "311", "167B(1)": "311(1)", "167B(2)": "311(2)",
    # Returns, advance tax, interest and fee.
    "139": "263", "139(1)": "263(1)", "139(4)": "263(4)", "139(5)": "263(5)", "139(8A)": "263(6)", "140A": "266", "140A(1)": "266(1)", "140A(1)(vi)": "266(2)(g)", "140A(3)": "266(8)", "143(1)": "270(1)", "206C": "394", "221": "412",
    "92E": "172", "199": "390(5)", "285BB": "510",
    "207(2)": "403(3)", "208": "404", "209": "405", "211(1)(a)": "408(1)", "211(1)(b)": "408(2)", "234A": "423", "234B": "424", "234C": "425",
    "234C(1)": "425(1)", "234C(1)(a)": "425(1) and (2)", "234C(1)(b)": "425(3)", "234F": "428",
}

# A place already written in the 2025 Act's words, so that it is never read as a 1961 citation afterwards, and so that the Act is named after the first of them.
_OPEN, _CLOSE = "\x02", "\x03"
#: Words around a citation that have a place of their own in the 2025 Act, which has no provisos and no Explanations. `{k}` reads "§", "s." or "section ",
#: `{0}` writes back whichever it was, and `<` and `>` hold the place.
PHRASES: tuple[tuple[str, str], ...] = (
    (r"\bIT Act (?:1961, )?(?=§|s\.|Section )", ""),
    # A charitable trust's exemption is two sections in one Act and a Part of its own in the other.
    (r"what §11 and §12 do not exempt", "what <§336> does not exempt"),
    # A sentence written for both Acts already gives the new place beside the old one.
    (r"§25A; s\.23 of the 2025 Act", "<§23>"), (r"§24\(b\), third proviso; 2025 Act s\.22\(2\)\(a\)\(ii\)", "<§22(2)(a)(ii)>"),
    # Salary.
    (r"The §16\(ii\) entertainment allowance \(government employees\), §89 relief on arrears", "Relief on arrears under <§157>"),
    (r"Each §10 exemption's own ceiling", "Each <§19(1)> deduction's own ceiling"), (r"Another §10 exemption", "Another exemption of <§11>"),
    (r"Section 10 income is reported", "The exempt income of <section 11> is reported"),
    (r"\bRule 2BB\(1\)\(a\) to \(c\)", "rule 280(1)(a) to (d)"), (r"\bRule 2BB\(1\)\(d\) to \(f\)", "rule 280(1)(e) to (g)"),
    (r"\bRule 2BB\(2\) serial 11\b", "rule 280(2)"), (r"\bRule 4\b", "rule 21"),
    # House property.
    (r"§22 to §27", "<§20> to <§25>"), (r"§22 proviso", "<§20(2)>"), (r"[Tt]he Explanation to {k}24\(b\)", "<{0}22(1)(c)>"), (r"{k}24\(b\), first proviso", "<{0}22(2)(b)>"),
    (r"{k}24\(b\), third proviso", "<{0}22(2)(a)(ii)>"),
    # Business.
    (r"(?:the )?second proviso to {k}32\(1\)\(iia\)", "<{0}33(8)>"), (r"(?:the )?second proviso to {k}32\(1\)(?!\()", "<{0}33(4)>"),
    (r"machinery the second proviso does not exclude", "machinery <§33(8)(d)> does not exclude"), (r"\b[Tt]he third proviso(?: to {k}32\(1\))?(?! to| of th)", "<§33(9)(b)>"),
    (r'the proviso allows the balance "in respect of such asset" in the next', "<§33(9)(b)> allows the balance in the next"),
    (r"[Tt]he first proviso to {k}43B", "<{0}37(3)>"), (r"[Tt]he proviso to {k}44AE\(3\)", "<{0}58(5)>"), (r"[Tt]he first proviso to {k}44AB(?!\()", "<{0}63(2)>"),
    (r"[Tt]he proviso to {k}44AB\(a\)", "<{0}63(1) (Table: Sl. No. 1(b))>"),
    (r"§44AD's Explanation \(a\)", "<§58(11)(a)>"), (r"§44AD\(2\), §44ADA\(2\) and §44AE\(3\) each deem the deductions already allowed", "<§58(4)> allows none against it"),
    (r"{k}44AD\(1\) proviso", "<{0}58(2) (Table: Sl. No. 1)>"), (r"{k}44AD, 44ADA (?:and|or) 44AE", "<{0}58(2)>"), (r"{k}44AD(?:/| or | and )(?:§)?44ADA(?![(\w])", "<{0}58(2) (Table: Sl. No. 1 or 3)>"),
    (r"every deduction under §30 to §38 had already been allowed \(§44AD\(2\), and §44ADA and §44AE alike\)",
     "every deduction had already been allowed (<§58(4)>)"),
    # Capital gains. The amending Acts of 2023 and 2024 are history once the section is the 2025 Act's.
    (r"{k}50AA \(Finance (?:\(No\. 2\) )?Act 20\d\d\)", "<{0}76>"), (r"{k}112 \(Finance \(No\. 2\) Act 2024\)", "<{0}197>"),
    (r"(?:the )?second proviso to {k}112\(1\)\(a\)", "<{0}197(3)>"), (r"(?:the )?proviso to {k}2\(42A\)|{k2}2\(42A\), proviso", "<section 2(101)>"), (r"{k}112\(1\)\(a\), second proviso", "<{0}197(3)>"),
    (r"the provisos to §111A\(1\), §112\(1\)\(a\)\(ii\) and §112A\(2\)", "<§196(2), §197(2) and §198(3)>"),
    (r"s\.54F\(1\), proviso, and s\.54F\(2\)", "<s.86(5) and (6)>"),
    (r"s\.54EC's own limit, which the second proviso applies", "the limit of <s.85(2)>, which applies"),
    # Words quoted from the 1961 Act where the 2025 Act's own are different.
    (r'§80C\(1\): "an assessee, being an individual or a Hindu undivided family"', '<§123>: "An individual or a Hindu undivided family"'),
    (r'§80CCD\(1\): "an assessee, being an individual employed by the Central Government \.\.\. or any other employer"',
     '<§124(3)>: "any other assessee, being an individual"'),
    (r'§80TTA\(1\): "an assessee, being an individual or a Hindu undivided family"', '<§153(1)>: "an individual" or "a Hindu undivided family"'),
    (r'§80U\(1\): "an individual, being a resident"', '<§154(1)>: "An individual, being resident in India"'),
    (r'§80GG: "an assessee, not being [^"]*", which ITAT', '<§134>: "an assessee", the word of section 80GG of the 1961 Act, which ITAT'),
    (r'The proviso allows the balance "in respect of such asset" and does not say', "It does not say"),
    (r"section 194S \(section 393\(1\) of the 2025 Act from FY 2026-27\)", "<section 393(1)>"),
    (r"section 115BBH\(2\)\(b\); section 194 of the 2025 Act from FY 2026-27", "<section 194(1) (Table: Sl. No. 4)>"),
    # Losses.
    (r"{k}139\(3\) with {k2}80(?![(\w])", "<{0}121>"),
    # Deductions.
    (r"{k}80CCE caps §80C, §80CCC and §80CCD\(1\) at", "<{0}123> caps the payments listed in Schedule XV at"),
    (r"\bPart C of Chapter VI-A\b|\bChapter VI-A Part C\b", "Chapter VIII-C"), (r"\bChapter VI-A\b", "Chapter VIII"),
    # Minimum tax, advance tax and interest.
    (r"Explanation 1 to {k}115JB\(2\)", "<{0}206(1)(c)>"), (r"Explanation 1 to {k}234C(?![(\w])", "<{0}425(5)>"),
    (r"Explanation 2 to {k}234C(?![(\w])", "<{0}425(6)>"), (r"Explanation 1 to {k}234B(?![(\w])", "<{0}424(2)>"), (r"{k}234C\(1\)(?:'s)? proviso(?P<own>'s)?", "<{0}425(4)>"),
    (r"§115JAA or §115JD", "<§206>"),
    (r"\bRule 37BA\(1\)", "rule 203(1)"),
    # The due date of the return: s.263(1)(c) is one Table, and a transfer-pricing report is s.172's.
    (r"{k}139\(1\), Explanation 2\(a\)\(ii\)", "<{0}263(1)(c) (Table: Sl. No. 3)>"), (r"{k}139\(1\), Explanation 2\(aa\)", "<{0}263(1)(c) (Table: Sl. No. 1)>"),
    (r"is outside Chapter XII-BA entirely", "is outside it entirely"), (r"§80C to §80JJAA", "<§123> to <§146>"),
)

_KEYWORD = r"(?:§§? ?|\b[Ss]ections? |\bss?\. ?)"
_NUMBER = r"\d{1,3}[A-Z]{0,4}(?:\([0-9A-Za-z]+\))*(?:/\([a-z]+\))?(?![\w(])"
_JOIN = r"(?:/|, and |, or |, | and | or )(?:§ ?|s\. ?)?"
_CITED = re.compile(rf"(?P<kw>{_KEYWORD})(?P<list>{_NUMBER}(?:{_JOIN}{_NUMBER})*)")
#: A citation that names its own Act, or another law's, is not one of ours.
_NAMES_ITS_ACT = re.compile(r"^,? (?:of|under) (?:the |that )?(?:[A-Z][\w,()&' -]*? )?(?:2025 |1961 )?(?:Act|Code|Rules)\b")
_ANOTHER_LAW_BEFORE = re.compile(r"(?:Companies Act(?: 2013)?|LLP Act(?: 2008)?|MSMED(?: Act)?(?:,? 2006)?|CGST(?: Act)?|2025 Act(?:'s)?|Income-tax Act 2025) $")
_SAID = re.compile(r"\(2025 Act\)|, 2025 Act\b")
#: What a sentence has to say before it can need moving: most strings of an answer are a code, a name or a date.
_SPEAKS_OF_LAW = re.compile(r"§|\b[Ss]ections? |\bss?\. ?\d|\bRule \d|\bChapter VI|proviso|assessment year|Explanation|Budget")
_YEARS = re.compile(r"\bassessment (years?)\b(?! \d)")
_ONE = {"Sections ": "Section ", "sections ": "section ", "ss. ": "s. ", "ss.": "s.", "§§ ": "§", "§§": "§"}


def _listed(match: re.Match) -> str:
    keyword, before = match["kw"], match.string[:match.start()]
    numbers = re.findall(rf"({_JOIN})?({_NUMBER})", match["list"])
    if (_NAMES_ITS_ACT.search(match.string[match.end():]) or _ANOTHER_LAW_BEFORE.search(before) or before.count(_OPEN) > before.count(_CLOSE)
            or not any(n in PLACES for _, n in numbers)):
        return match.group(0)
    one = _ONE.get(keyword, keyword)
    text = ""
    for join, number in numbers:
        place = PLACES.get(number, number)
        repeated = join.rstrip("§s. ") != join.rstrip()     # the sentence wrote its mark again: "§80C and §80D"
        joiner = re.sub(r"(?:§ ?|s\. ?)$", "", join)
        text += joiner + (place if place[0].isalpha() else f"{one if repeated or not text else ''}{place}")
    if keyword != one and text.startswith(one):
        text = keyword + text[len(one):]
    return f"{_OPEN}{text}{_CLOSE}"


def _name_the_act(text: str) -> str:
    """The Act's name after the first place of a sentence: "§156 (2025 Act)", and "§156, 2025 Act" where the place stands in brackets or ends with a Table's."""
    end = text.find(_CLOSE)
    if end < 0:
        return text
    before, after = text[:end], text[end + 1:]
    if before.count("(") > before.count(")") or before.endswith(")") and "Table: " in before[before.rfind(_OPEN):]:
        name = ", 2025 Act" + ("," if re.match(r" [a-z]", after) else "")
    else:
        name = " (2025 Act)"
    return before + name + after


def _with_its_mark(words: str, match: re.Match) -> str:
    """The place's words, with "§", "s." or "section" as the sentence wrote it."""
    return words.replace("{0}", match.groupdict().get("k") or "")


@lru_cache(maxsize=1)
def _phrases() -> tuple[tuple[re.Pattern[str], str], ...]:
    return tuple((re.compile(pattern.replace("{k2}", _KEYWORD).replace("{k}", rf"(?P<k>{_KEYWORD})", 1)), place.replace("<", _OPEN).replace(">", _CLOSE))
                 for pattern, place in PHRASES)


def _a_sentence(text: str) -> str:
    if _SAID.search(text):
        return text     # already in the later Act's words: section 112 is a loss there and a rate of tax in the 1961 Act, so it is not read twice
    for where, words in _phrases():
        text = where.sub(partial(_with_its_mark, words), text)
    text = _name_the_act(_CITED.sub(_listed, text)).replace(_OPEN, "").replace(_CLOSE, "")
    return re.sub(r"\b([Aa])n (?=§|tax year)", r"\1 ", _YEARS.sub(r"tax \1", text))


def in_act_words(text: str, financial_year: str) -> str:
    """The sentence as it should be read for this year: unchanged to FY 2025-26, and with the 2025 Act's places from tax year 2026-27."""
    if act_for_fy(financial_year) != ACT_2025 or not _SPEAKS_OF_LAW.search(text):
        return text
    # The Act is named once in each sentence, so a sentence quoted alone still says which Act it means.
    return "".join(_a_sentence(s) for s in re.split(r"(?<=[a-z)%\d]\. )(?=[A-Z§])", text))


def in_label_words(label: str) -> str:
    """A screen's label for a year of the 2025 Act. One that names a single section keeps the old number beside the new one, "§123 (was §80C)", because that
    is the number the person filling the box knows it by; a sentence names the Act instead, as the server's do."""
    said = in_act_words(label, FROM_YEAR)
    cited = [m for m in _CITED.finditer(label)]
    if len(cited) != 1 or ". " in label or said == label:
        return said
    was = f"was §{cited[0]['list']}"
    # A Table's row carries it inside its own bracket. The comma after the Act's name is the label's own only where the label had one.
    own_comma = label[cited[0].end():].startswith(",")
    said = re.sub(r"\), 2025 Act(,?)", lambda m: f"; {was}){m[1] if own_comma else ''}", said, count=1)
    return said.replace(" (2025 Act)", f" ({was})", 1).replace(", 2025 Act", f", {was}", 1)


#: What a person typed, or a code the screen sends back: never a sentence of ours, and "Section 22, Kharghar" is an address.
_AS_TYPED = frozenset({
    "payload", "inputs", "name", "employee", "vendor_name", "bill_no", "asset_name", "asset_code", "asset_category", "asset_type", "asset_description",
    "new_asset_description", "transferred_asset_nature", "block_key", "bsr_code", "challan_serial",
})


def say(payload: Any, financial_year: str) -> Any:
    """Every sentence of an answer in the words of its year's Act. Keys, and values a person typed, are never changed, and an answer about an earlier year is
    returned as it is."""
    if act_for_fy(financial_year) != ACT_2025:
        return payload
    if isinstance(payload, str):
        return in_act_words(payload, financial_year)
    if isinstance(payload, dict):
        return {k: v if k in _AS_TYPED else say(v, financial_year) for k, v in payload.items()}
    if isinstance(payload, (list, tuple)):
        return type(payload)(say(v, financial_year) for v in payload)
    return payload
