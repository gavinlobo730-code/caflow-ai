"""Earnings per equity share, for the foot of a company's Division I statement of profit and loss (POST-C-151).

THE LAW
    Companies Act 2013, Schedule III, Division I, Part II, item XVI: "Earnings per equity share: (1) Basic (2) Diluted".
    How it is worked out is Accounting Standard 20 of the Companies (Accounting Standards) Rules, 2021, whose text is stored at
    docs/compliance/sources/accounting-standards/as-20-from-the-2021-rules.txt and was read on 26-12-2026:
      * para 1: every company; a Small and Medium Sized Company may leave the diluted figure out;
      * paras 8 and 9: both on the face, with equal prominence, for every period shown, a loss per share included;
      * paras 10 and 11: basic is the profit after the preference dividend and any tax on it, over the weighted average number of
        equity shares outstanding in the year (paras 15 and 16);
      * paras 26 and 27: diluted adds what the dilutive potential equity shares would add to each side;
      * paras 39 and 41: potential shares that would raise the figure (or lessen a loss) are ignored;
      * paras 22 to 25 and 44: a bonus issue, split or consolidation, and the bonus element of a rights issue, restate every period
        shown, and the statement says so;
      * para 48(ii): the numerators, the denominators and the nominal value are disclosed.

THE NUMBER OF SHARES IS A FACT THE CA STATES, NEVER INFERRED. Share capital divided by a face value is the shares at the year end and
not their weighted average, and neither figure is in the ledger. Without a stated count nothing here divides by anything: the answer
is a sentence saying what to record.

WHAT IT DOES NOT DO. Two classes of equity share with different dividend rights each have a figure of their own (paras 8 and 14), and
one count is held. Each issue of potential shares is tested on its own, most dilutive first (para 42); the CA states them already
sorted, as one figure, and `SERIES` says so. A company that follows Ind AS is under Ind AS 33, which has not been read.

Pure: no database, no clock. Every amount is integer paise and every count is whole shares.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping, Optional

from domain.money_sentence import rupee_text

NOT_RECORDED = ("The number of equity shares is not recorded for this year, so earnings per share is not worked out. Every company shows it "
                "on the face of its statement of profit and loss (Accounting Standard 20, paragraph 8).")
A_WHOLE_YEAR = "Earnings per share is worked out for a whole financial year, 1 April to 31 March."
POTENTIAL_NOT_SAID = ("It is not recorded whether the company has potential equity shares (convertible debentures or preference shares, "
                      "options, warrants), so the diluted figure is not worked out. A Small and Medium Sized Company may leave it out "
                      "(Accounting Standard 20, paragraph 1).")
NO_POTENTIAL = "The company has no potential equity shares, so the diluted figure is the basic one."
ANTI_DILUTIVE = ("The potential equity shares would raise the figure or lessen the loss, so they are ignored and the diluted figure is the "
                 "basic one (Accounting Standard 20, paragraph 41).")
SERIES = ("The potential equity shares are taken as the one figure recorded. Where there is more than one issue, each is tested on its own, "
          "the most dilutive first (Accounting Standard 20, paragraph 42), and only the dilutive ones belong in that figure.")
RESTATED = ("Last year's figure is worked out on the number of shares after this year's bonus issue, split, consolidation or rights issue "
            "(Accounting Standard 20, paragraphs 22 to 25 and 44).")
PRIOR_NOT_RECORDED = ("Last year's shares and preference dividend are not recorded, so last year's earnings per share is not shown. Record them "
                      "for last year.")


@dataclass(frozen=True)
class ShareFacts:
    """What the CA states for one financial year (`client_equity_shares`)."""
    weighted_average_shares: int
    nominal_value_paise: int
    preference_dividend_paise: int = 0
    has_potential_shares: Optional[bool] = None       # None is "not said", never "none"
    potential_shares: Optional[int] = None
    potential_shares_earnings_paise: Optional[int] = None
    prior_weighted_average_shares: Optional[int] = None
    prior_potential_shares: Optional[int] = None
    note: Optional[str] = None

    @classmethod
    def of(cls, row: Optional[Mapping]) -> Optional["ShareFacts"]:
        return None if not row else cls(
            weighted_average_shares=int(row["weighted_average_shares"]), nominal_value_paise=int(row["nominal_value_paise"]),
            preference_dividend_paise=int(row.get("preference_dividend_paise") or 0), has_potential_shares=row.get("has_potential_shares"),
            potential_shares=row.get("potential_shares"), potential_shares_earnings_paise=row.get("potential_shares_earnings_paise"),
            prior_weighted_average_shares=row.get("prior_weighted_average_shares"), prior_potential_shares=row.get("prior_potential_shares"),
            note=row.get("note"))


def per_share(earnings_paise: int, shares: int) -> int:
    """Paise per share, to the nearest paisa, a half away from zero. A loss is negative (para 9)."""
    if shares <= 0:
        raise ValueError("A per-share figure needs at least one share.")
    whole = (2 * abs(earnings_paise) + shares) // (2 * shares)
    return whole if earnings_paise >= 0 else -whole


def one_year(profit_after_tax_paise: int, facts: ShareFacts, *, shares: Optional[int] = None,
             potential_shares: Optional[int] = None) -> dict:
    """One year's two figures with what each was divided from. `shares` and `potential_shares` replace the year's own counts where a
    later bonus issue or split restates them (para 44)."""
    count = shares or facts.weighted_average_shares
    earnings = profit_after_tax_paise - facts.preference_dividend_paise
    out = {"profit_after_tax_paise": profit_after_tax_paise, "preference_dividend_paise": facts.preference_dividend_paise,
           "earnings_paise": earnings, "shares": count, "basic_paise": per_share(earnings, count),
           "diluted_paise": None, "diluted_earnings_paise": None, "diluted_shares": None, "diluted_is": "not_stated"}
    if facts.has_potential_shares is None:
        return out
    more, adds = (potential_shares or facts.potential_shares or 0), (facts.potential_shares_earnings_paise or 0)
    # Dilutive only where the figure falls: (E + e) / (S + s) < E / S, compared without dividing (paras 39 and 41).
    dilutive = bool(facts.has_potential_shares and more) and (earnings + adds) * count < earnings * (count + more)
    d_earnings, d_count = (earnings + adds, count + more) if dilutive else (earnings, count)
    return {**out, "diluted_paise": per_share(d_earnings, d_count), "diluted_earnings_paise": d_earnings, "diluted_shares": d_count,
            "diluted_is": "diluted" if dilutive else ("anti_dilutive" if facts.has_potential_shares else "none")}


def _shares(n: int) -> str:
    from domain.money_text import group_indian
    return group_indian(str(n))


def _worked(year: dict, when: str) -> str:
    """The numerators and denominators para 48(ii) asks for, in one sentence."""
    less = (f" less the preference dividend of {rupee_text(year['preference_dividend_paise'])}" if year["preference_dividend_paise"] else "")
    text = (f"{when}: {rupee_text(year['profit_after_tax_paise'])} of profit after tax{less}, over {_shares(year['shares'])} equity shares "
            "(weighted average)")
    if year["diluted_is"] == "diluted":
        text += f"; diluted, {rupee_text(year['diluted_earnings_paise'])} over {_shares(year['diluted_shares'])} shares"
    return text + "."


def statement(profit_after_tax_paise: int, facts: Optional[ShareFacts], *, prior_profit_after_tax_paise: Optional[int] = None,
              prior_facts: Optional[ShareFacts] = None) -> dict:
    """The block a statement prints: `heading`, `rows` (the two lines, None where not worked out), `notes`, and `gap` where nothing is."""
    if facts is None:
        return {"heading": "Earnings per equity share", "rows": [], "notes": [], "gap": NOT_RECORDED, "current": None, "comparative": None}
    now = one_year(profit_after_tax_paise, facts)
    notes = [_worked(now, "This year")]
    before = None
    if prior_profit_after_tax_paise is not None:
        if prior_facts is None:
            notes.append(PRIOR_NOT_RECORDED)
        else:
            before = one_year(prior_profit_after_tax_paise, prior_facts, shares=facts.prior_weighted_average_shares,
                              potential_shares=facts.prior_potential_shares)
            notes.append(_worked(before, "Last year"))
            if facts.prior_weighted_average_shares:
                notes.append(RESTATED)
    notes.append({"not_stated": POTENTIAL_NOT_SAID, "none": NO_POTENTIAL, "anti_dilutive": ANTI_DILUTIVE, "diluted": SERIES}[now["diluted_is"]])
    if facts.note:
        notes.append(facts.note)
    return {
        "heading": f"Earnings per equity share (nominal value {rupee_text(facts.nominal_value_paise)} each)",
        "rows": [{"label": "Basic", "paise": now["basic_paise"], "prior_paise": before and before["basic_paise"]},
                 {"label": "Diluted", "paise": now["diluted_paise"], "prior_paise": before and before["diluted_paise"]}],
        "notes": notes, "gap": None, "current": now, "comparative": before,
    }
