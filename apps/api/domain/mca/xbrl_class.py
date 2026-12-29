"""Whether a company files its financial statements in Form AOC-4 XBRL, and in which of MCA's two taxonomies (POST-B-256).

THE TEXT. Rule 3 of the Companies (Filing of Documents and Forms in Extensible Business Reporting Language) Rules 2015, as substituted by G.S.R. 1372(E) of
6-11-2017, in force from 7-11-2017, read in full on 29-12-2026 (IST) (docs/compliance/sources/companies-act/xbrl-rules-2015-with-2016-and-2017-amendments.txt):

    "The following class of companies shall file their financial statements and other documents under section 137 of the Act with the Registrar in e-form
    AOC-4 XBRL as per Annexure-I:-
      (i) companies listed with stock exchanges in India and their Indian subsidiaries;
      (ii) companies having paid up capital of five crore rupees or above;
      (iii) companies having turnover of one hundred crore rupees or above;
      (iv) all companies which are required to prepare their financial statements in accordance with Companies (Indian Accounting Standards) Rules, 2015:
    Provided that the companies preparing their financial statements under the Companies (Accounting Standards) Rules, 2006 shall file the statements using the
    Taxonomy provided in Annexure-II and companies preparing their financial statements under Companies (Indian Accounting Standards) Rules, 2015, shall file the
    statements using the Taxonomy provided in Annexure-II A:
    Provided further that non-banking financial companies, housing finance companies and companies engaged in the business of banking and insurance sector are
    exempted from filing of financial statements under these rules."

THREE THINGS THE EARLIER TEXTS SAID AND THIS ONE DOES NOT. A company in the power sector was exempt until 7-11-2017 and is not now. A company that had once been
covered stayed covered (the 2015 rule's limb (iv)), and that limb is gone. And limb (iv) is a company REQUIRED to follow Ind AS; one that follows it by choice is
asked about, because the text does not name it.

WHAT IS NOT DECIDED HERE. The rule does not say on which day the capital is taken or of which year the turnover is; both are taken from the statements being filed,
and that is said. Whether a company is listed, or is an Indian subsidiary of one that is, and what business it is in, are facts nobody can read from its ledger, so
they are asked. India Code lists no amendment after 2017 and mca.gov.in cannot be opened from where this was read, so a later change is named as not checked.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from domain.money_sentence import rupee_whole_text

#: The first year whose statements are filed under the rule as it now stands: those of a year ending 31 March 2018 are adopted after 7-11-2017.
FIRST_YEAR = "2017-18"
CAPITAL_PAISE = 5_00_00_000 * 100
TURNOVER_PAISE = 100_00_00_000 * 100

RULE = "rule 3 of the Companies (Filing of Documents and Forms in XBRL) Rules 2015, as substituted from 7 November 2017"
NOT_CHECKED = "India Code lists no change to this rule after 2017. A later one was not looked for on MCA's own site, so confirm the class there before filing."
EARLIER_YEAR = (f"Not worked out for this year. The rule read is the one in force since 7 November 2017, for the statements of FY {FIRST_YEAR} and later; before it "
                "the classes were different.")

#: The businesses the second proviso exempts, in the order it names them.
EXEMPT_BUSINESSES = {
    "nbfc": "a non-banking financial company",
    "housing_finance": "a housing finance company",
    "banking": "a company in the business of banking",
    "insurance": "a company in the business of insurance",
}
NONE_OF_THEM = "none"
BUSINESSES = (*EXEMPT_BUSINESSES, NONE_OF_THEM)


@dataclass(frozen=True)
class Facts:
    """What is known of the company for the year. None is not known, never no."""
    listed_or_subsidiary: Optional[bool] = None
    business: Optional[str] = None
    paid_up_capital_paise: Optional[int] = None
    turnover_paise: Optional[int] = None
    follows_ind_as: Optional[bool] = None
    #: Where the standards are Ind AS: whether the company is required to follow them, or chose to.
    ind_as_by_choice: Optional[bool] = None


def _limbs(f: Facts) -> list[dict]:
    """The four classes in the rule's own order, each true, false or not known, with the figure it was read from."""
    def over(value: Optional[int], limit: int) -> Optional[bool]:
        return None if value is None else value >= limit

    required = None if f.follows_ind_as is None else False if not f.follows_ind_as else None if f.ind_as_by_choice is None else not f.ind_as_by_choice
    return [
        {"key": "listed", "limb": "(i)", "holds": f.listed_or_subsidiary, "paise": None, "from_books": False,
         "words": "It is listed with a stock exchange in India, or is an Indian subsidiary of a company that is."},
        {"key": "capital", "limb": "(ii)", "holds": over(f.paid_up_capital_paise, CAPITAL_PAISE), "paise": f.paid_up_capital_paise, "from_books": True,
         "words": f"Its paid-up capital is {rupee_whole_text(CAPITAL_PAISE)} or more."},
        {"key": "turnover", "limb": "(iii)", "holds": over(f.turnover_paise, TURNOVER_PAISE), "paise": f.turnover_paise, "from_books": True,
         "words": f"Its turnover is {rupee_whole_text(TURNOVER_PAISE)} or more."},
        {"key": "ind_as", "limb": "(iv)", "holds": required, "paise": None, "from_books": False,
         "words": "It is required to prepare its statements under the Companies (Indian Accounting Standards) Rules 2015."},
    ]


ASKED = {
    "listed": "say whether it is listed in India, or is an Indian subsidiary of a listed company",
    "capital": "its paid-up capital for the year is not in the books",
    "turnover": "its revenue for the year is not in the books",
    "ind_as": "record on the Schedule III report which accounting standards it follows",
    "ind_as_choice": "say whether it is required to follow Ind AS or chose to",
    "business": "say whether its business is banking, insurance, housing finance or that of a non-banking financial company, which the rule exempts",
}


def decide(f: Facts, financial_year: str) -> dict:
    """`must_file`: True, False, or None where what is known does not settle it; then `needed` says what would."""
    if financial_year < FIRST_YEAR:
        return {"must_file": None, "words": EARLIER_YEAR, "limbs": [], "needed": [], "taxonomy": None, "rule": None, "not_checked": None}
    limbs = _limbs(f)
    in_class = [x for x in limbs if x["holds"] is True]
    unknown = ["ind_as_choice" if x["key"] == "ind_as" and f.follows_ind_as else x["key"] for x in limbs if x["holds"] is None]
    needed: list[str] = []
    if f.business in EXEMPT_BUSINESSES:
        must, words = False, (f"No. It is {EXEMPT_BUSINESSES[f.business]}, which the rule exempts, so its statements go with Form AOC-4 in the form meant for its "
                              "kind of company and not in XBRL.")
    elif in_class:
        which = " and ".join(x["limb"] for x in in_class)
        if f.business is None:
            must, needed = None, ["business"]
            words = f"It is in the class that files in XBRL, by limb {which} of the rule, unless its business is one the rule exempts."
        else:
            must, words = True, f"Yes. It files Form AOC-4 XBRL and not Form AOC-4, by limb {which} of the rule."
    elif unknown:
        must, needed = None, unknown
        words = "Not settled: nothing known puts it in the class, and something is not known."
    else:
        must, words = False, "No. It is in none of the four classes, so its statements go with Form AOC-4."
    return {"must_file": must, "words": words, "limbs": limbs, "needed": [ASKED[k] for k in needed], "taxonomy": _taxonomy(f, must), "rule": RULE,
            "not_checked": NOT_CHECKED}


def _taxonomy(f: Facts, must: Optional[bool]) -> Optional[dict]:
    """The first proviso: Annexure II for the Accounting Standards, Annexure II-A for Ind AS. None where it does not file in XBRL or the standards are not known."""
    if must is False or f.follows_ind_as is None:
        return None
    if f.follows_ind_as:
        return {"annexure": "Annexure II-A", "words": "It uses MCA's Ind AS taxonomy (Annexure II-A). The names of that taxonomy are not held here, so its XBRL file is "
                                                      "prepared in another tool.", "made_here": False}
    return {"annexure": "Annexure II", "words": "It uses MCA's Commercial and Industrial taxonomy (Annexure II), which is the one a file made here is in.",
            "made_here": True}
