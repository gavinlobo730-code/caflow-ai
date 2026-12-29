"""The fixed-asset register beside the ledger it is the breakup of (POST-B-227).

Companies Act 2013 Schedule III asks for the gross block, the accumulated depreciation and the net block of each class; the ledger holds the
totals and the register the assets. For a client brought over (migration 456) the two arrive by different doors, the opening balances and the
register's own file, and nothing compared them. This does, and REPORTS ONLY: which of the two is wrong is the CA's to find, so a difference
is named with its direction and usual cause and nothing is netted, posted or corrected.

COMPARED AS THE TWO STAND NOW, not as at the position date. Every movement after the position (a month's depreciation, an addition, a disposal)
moves both by the same amount, so a difference at the position is the same difference today, and a journal passed by hand since then shows too.

A REVALUATION OR AN IMPAIRMENT recorded here moves both sides alike (POST-B-222): the cost's side is what revaluations left it at, and an impairment counts with the
depreciation, as AS 10 paragraph 81(d) has it. One posted as a journal moves the ledger alone, and the register goes on charging what the asset was bought for, which is
why the sentences name it.

A CLIENT WHOSE LEDGER CARRIES ITS ASSETS AT WRITTEN-DOWN VALUE is common in small books: depreciation is credited to the asset's own ledger.
Cost and accumulated then both differ by the same amount and the NET agrees. That is said as what it is and not as two mistakes.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable

from domain.fixed_assets import value
from domain.money_sentence import rupee_text

#: The two Schedule III lines a fixed asset's ledgers present on (`year_end_lines`). Work in progress has lines of its own and is not here.
LINES = ("tangible_assets", "intangible_assets")

#: A ledger on one of those lines that holds depreciation and not cost, by its name: "Accumulated Depreciation", "Provision for Depreciation".
_HOLDS_DEPRECIATION = re.compile(r"accumulated|depreciation|amorti[sz]ation", re.IGNORECASE)


@dataclass(frozen=True)
class LedgerBalance:
    """One of the client's fixed-asset ledgers and its balance, debit positive."""
    account_code: str
    account_name: str
    debit_paise: int

    @property
    def holds_depreciation(self) -> bool:
        return bool(_HOLDS_DEPRECIATION.search(self.account_name or ""))


def _side(register: int, ledger: int) -> dict:
    return {"register_paise": register, "ledger_paise": ledger, "difference_paise": ledger - register}


#: A value changed by hand leaves the register charging the old one, so where the ledger is the higher this is said.
_BY_JOURNAL = ("If a revaluation or an impairment was posted as a journal, take that journal back and record it under Value changes, so that the depreciation follows it.")


def _more_or_less(difference: int) -> str:
    return f"{rupee_text(abs(difference))} {'more' if difference > 0 else 'less'}"


def _sentences(cost: int, accumulated: int, anything: bool) -> list[str]:
    """What the two differences (ledger minus register) amount to, in words. Empty where both agree."""
    if not anything or (cost == 0 and accumulated == 0):
        return []
    if cost == accumulated:
        return [f"The net block agrees. The ledger holds {_more_or_less(cost)} than the register in the cost of the assets and the same in "
                "accumulated depreciation, which is what books that credit depreciation to the asset's own ledger look like."]
    out = []
    if cost:
        out.append(f"The ledger holds {_more_or_less(cost)} than the register in the cost of fixed assets. "
                   + ("An asset not yet on the register, or an opening balance entered twice, is the usual cause. " + _BY_JOURNAL
                      if cost > 0 else "An opening balance not yet entered, or an asset on the register whose cost never reached the ledger, is the "
                                       "usual cause."))
    if accumulated:
        out.append(f"The ledger holds {_more_or_less(accumulated)} than the register in accumulated depreciation. "
                   + ("Depreciation passed by a journal and not through the register is the usual cause. " + _BY_JOURNAL
                      if accumulated > 0 else "An opening balance not yet entered, or a depreciation entry reversed by hand, is the usual cause."))
    return out


def compare(assets: Iterable[dict], ledgers: Iterable[LedgerBalance]) -> dict:
    """The register's live, undisposed assets against the ledgers they are the breakup of."""
    on_hand = [a for a in assets if not a.get("is_disposed")]
    held = sorted((x for x in ledgers if x.debit_paise), key=lambda x: (x.account_code or "", x.account_name or ""))
    cost_register = sum(value.gross_paise(a) for a in on_hand)
    accumulated_register = cost_register - sum(value.stands_at(a) for a in on_hand)
    cost = _side(cost_register, sum(x.debit_paise for x in held if not x.holds_depreciation))
    accumulated = _side(accumulated_register, sum(-x.debit_paise for x in held if x.holds_depreciation))
    net = _side(cost_register - accumulated_register, cost["ledger_paise"] - accumulated["ledger_paise"])
    return {
        "assets": len(on_hand),
        "cost": cost,
        "accumulated": accumulated,
        "net": net,
        "agrees": cost["difference_paise"] == 0 and accumulated["difference_paise"] == 0,
        "ledgers": [{"account_code": x.account_code, "account_name": x.account_name, "holds_depreciation": x.holds_depreciation,
                     "amount_paise": -x.debit_paise if x.holds_depreciation else x.debit_paise} for x in held],
        "sentences": _sentences(cost["difference_paise"], accumulated["difference_paise"], bool(on_hand or held)),
    }
