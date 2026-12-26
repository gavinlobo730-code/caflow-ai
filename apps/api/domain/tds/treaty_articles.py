"""What two of India's tax treaties say about the sums a bill pays, read off the stored texts (POST-C-119).

Shown beside the treaty-rate box for the CA to record; nothing is ever withheld from here. `dtaa_treaty_rates` stays the only table a
withholding reads, empty until a CA records a reading (migration 310), because a rate also turns on facts about the payee that no table
holds: who beneficially owns the income, whether it belongs to a permanent establishment in India, whether the arrangement was made for the
treaty's benefit.

ONLY TEXTS THAT WERE READ. docs/compliance/sources/income-tax/treaties/: Singapore, the Department's consolidated text with the protocols of
2005, 2011 and 2016, and the UAE, the synthesised text with the protocols of 2007 and 2012 and the Multilateral Instrument, both taken from
incometaxindia.gov.in on 26-12-2026. Another country's text is asked for when a client pays someone there.

A CAPITAL GAIN IS NOT HERE. Article 13 of both turns on what was sold, when it was bought and the company's own facts; read it.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Optional

from domain.tds.section_195_rates import NATURE_INTEREST_194LC

READ_ON = "2026-12-26"


@dataclass(frozen=True)
class Article:
    """One article's answer for one nature of income: a rate, two rates each with what it is for, or that there is no such article."""
    country_code: str
    country: str
    nature: str
    article: str
    rate_bps: Optional[int] = None
    rate_condition: Optional[str] = None
    second_rate_bps: Optional[int] = None
    second_rate_condition: Optional[str] = None
    no_article: bool = False
    note: str = ""


_BENEFICIAL = ("The rate is for a payee that beneficially owns the income, and not where the income belongs to a permanent establishment it has in "
               "India.")
_SG = ("Where Singapore taxes the income only on what is remitted there, the lower rate reaches only what is remitted (Article 24).")
_AE = ("The benefit is refused where getting it was one of the principal purposes of the arrangement (Article 7 of the Multilateral Instrument, "
       "which replaces Article 29).")
_BANK = "Interest on a loan from a bank doing genuine banking business or a similar financial institution"

ARTICLES: tuple[Article, ...] = (
    Article("SG", "Singapore", "dividend", "Article 10(2)", 1000, "A company that owns at least 25% of the shares of the company paying the dividend",
            1500, "Any other payee", note=f"{_BENEFICIAL} {_SG}"),
    Article("SG", "Singapore", "interest", "Article 11(2)", 1000, f"{_BANK}, an insurance company included", 1500, "Any other interest",
            note=f"{_BENEFICIAL} {_SG}"),
    Article("SG", "Singapore", "royalty", "Article 12(2)", 1000, note=f"{_BENEFICIAL} {_SG}"),
    Article("SG", "Singapore", "fees_for_technical_services", "Article 12(2)", 1000,
            note=("Narrower than the Act: a managerial, technical or consultancy service is such a fee only where it goes with a royalty, makes "
                  "technical knowledge available so that the payer can apply it, or transfers a technical plan or design (Article 12(4)). One "
                  f"that does none of these is not taxed under this article. {_BENEFICIAL} {_SG}")),
    Article("AE", "United Arab Emirates", "dividend", "Article 10(2)", 1000, note=f"{_BENEFICIAL} {_AE}"),
    Article("AE", "United Arab Emirates", "interest", "Article 11(2)", 500, _BANK, 1250, "Any other interest",
            note=("Interest beneficially owned by the UAE's government, a political sub-division, a local authority or its central bank is exempt "
                  f"(Article 11(3)). {_BENEFICIAL} {_AE}")),
    Article("AE", "United Arab Emirates", "royalty", "Article 12(2)", 1000, note=f"{_BENEFICIAL} {_AE}"),
    Article("AE", "United Arab Emirates", "fees_for_technical_services", "Article 12", no_article=True,
            note=("Article 12 is on royalties alone and nothing else in this agreement covers a technical fee, so it is business profits under "
                  "Article 7: not taxed in India without a permanent establishment there. Record the payee's no-PE declaration.")),
)

#: A concessional interest nature of the Act is interest to a treaty.
_SAME_ARTICLE = {NATURE_INTEREST_194LC: "interest"}


def article_for(country_code: Optional[str], nature: Optional[str]) -> Optional[Article]:
    country, key = (country_code or "").strip().upper(), (nature or "").strip().lower()
    key = _SAME_ARTICLE.get(key, key)
    return next((a for a in ARTICLES if a.country_code == country and a.nature == key), None)


def held() -> list[dict[str, Any]]:
    """Every article read, for the screen, a nature that shares one listed under its own name too."""
    out = [asdict(a) for a in ARTICLES]
    out += [{**asdict(a), "nature": nature} for nature, same in _SAME_ARTICLE.items() for a in ARTICLES if a.nature == same]
    return [{**row, "read_on": READ_ON} for row in out]


def same_words(a: Optional[str], b: Optional[str]) -> bool:
    """Whether two conditions are the same words, spacing and capitals aside."""
    return bool((a or "").strip()) and " ".join((a or "").split()).casefold() == " ".join((b or "").split()).casefold()


def two_rates_problem(*, rate_bps: Optional[int], no_article: bool, rate_condition: Optional[str], second_rate_bps: Optional[int],
                      second_rate_condition: Optional[str]) -> Optional[str]:
    """Why a reading's second rate cannot be recorded as typed, or None. The database holds the same (migration 918)."""
    given = [bool((rate_condition or "").strip()), second_rate_bps is not None, bool((second_rate_condition or "").strip())]
    if not any(given):
        return None
    if no_article:
        return "An agreement with no article for this nature has no rates at all."
    if not all(given):
        return "An article with two rates needs both rates and what each is for, so a bill can be charged at the right one."
    if not 0 <= int(second_rate_bps or 0) <= 10000:
        return "The second rate must be between 0% and 100%."
    if second_rate_bps == rate_bps:
        return "The two rates are the same. Record one rate."
    if max(len((rate_condition or "").strip()), len((second_rate_condition or "").strip())) > 300:
        return "Keep what each rate is for to 300 characters."
    if same_words(rate_condition, second_rate_condition):
        return "The two rates are described in the same words, so nothing tells them apart."
    return None
