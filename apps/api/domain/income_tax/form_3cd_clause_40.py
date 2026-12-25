"""Form 3CD clause 40: turnover and four ratios, for the year and the one before it (POST-A-069, POST-A-750).

THE FORM (docs/compliance/sources/income-tax/form-3cd.txt, clause 40; Form No. 26 item 12(d) asks the same five from tax year 2026-27):
total turnover; gross profit/turnover; net profit/turnover; stock-in-trade/turnover; material consumed/finished goods produced, "to be
furnished for principal items of goods traded or manufactured or services rendered".

HOW EACH IS TAKEN is the ICAI Guidance Note on Tax Audit under section 44AB (Revised 2023), paragraphs 78.1 to 78.9 (cited, not reproduced:
docs/compliance/sources/icai/README.md records the file read):

    78.1  the ratios are for a manufacturing or a trading concern; a trading concern need not give the fifth, and a service provider
          gives only the turnover and the net profit;
    78.2  every ratio is by value;
    78.3  net profit is BEFORE tax;
    78.4  stock-in-trade is the closing stock of finished goods only: no raw material, work in progress, stores, spare parts or tools;
    78.5  material consumed is raw materials with stores, spare parts and loose tools;
    78.6  finished goods produced = raw materials + stores and spare parts + wages + other manufacturing expenses except depreciation,
          plus the opening and less the closing stock in process;
    78.7  the working of each ratio is stated with it;
    78.9  the preceding year's figures come from its own audit report, or are restated to compare with this year, and nothing is given
          where that year was not audited.

WHAT THE BOOKS CANNOT SAY IS THE CA'S TO MARK, once for a client: what the business is, and which ledgers are which part of 78.6. Nothing is
assumed from a caption, because a ledger reaches "Cost of materials consumed" by its subtype alone and cost of goods sold is one of them. A
part with no ledger is named as holding nothing, never as nil. A STOCK LEDGER MAY BE MARKED TOO: where raw materials or stores are bought on a
purchase ledger and their stock is brought in at the year end, what was consumed is the purchases plus the fall in that stock. Where the stock
is kept item by item here, what production runs used is raw material consumed and needs no mark.

AN ITEM ONE PRODUCTION RUN MAKES AND ANOTHER USES is neither a raw material nor a finished good, so it is counted as stock in process: what
runs used of it is not raw material again, and its opening and closing stock stand with the stock in process. The Guidance Note does not
speak of one, so the working names every such item for the CA.
"""
from __future__ import annotations

from typing import Mapping, Optional, Sequence

from domain.money_sentence import rupee_text
from domain.reporting.ratios import ratio_bps

MANUFACTURING, TRADING, SERVICES = "manufacturing", "trading", "services"
CONCERNS = {
    MANUFACTURING: "Makes goods (all five ratios)",
    TRADING: "Buys and sells goods, and makes none (not the material ratio)",
    SERVICES: "Provides services only (turnover and net profit)",
}

RAW, STORES, WAGES, OTHER, IN_PROCESS = "raw_materials", "stores", "wages", "other_expenses", "in_process"
#: The parts of the working in the Guidance Note's order.
PARTS = {
    RAW: "Raw materials consumed",
    STORES: "Stores, spare parts and loose tools consumed",
    WAGES: "Wages",
    OTHER: "Other manufacturing expenses (not depreciation)",
    IN_PROCESS: "Stock in process",
}
_COSTS = (RAW, STORES, WAGES, OTHER)
#: The parts a stock ledger may be: what was consumed of a stock is the fall in it.
STOCK_PARTS = (RAW, STORES, IN_PROCESS)
DEPRECIATION_CAPTION = "Depreciation and amortisation expense"
TAX_CAPTION = "Tax expense"

NOT_STATED = ("What this client's business is has not been recorded, so it is not known which of the five ratios are asked. All but the last are "
              "given. A trading concern need not give material consumed to finished goods produced, and a service provider gives only its turnover "
              "and net profit (ICAI Guidance Note on Tax Audit, paragraph 78.1). Record it under \"Clause 40\" on this page.")
NOTHING_MARKED = ("Material consumed to finished goods produced is not computed: no ledger is marked as wages or as another manufacturing expense, and "
                  "both are part of the value of goods produced (paragraph 78.6). Mark them under \"Clause 40\" on this page.")
PRECEDING_YEAR = ("The preceding year is worked out here from its books. The Guidance Note takes it from that year's own audit report, or from "
                  "figures restated to compare with this year, and leaves it blank where that year was not audited (paragraph 78.9).")
NOT_ASKED = {
    TRADING: "Material consumed to finished goods produced is not asked of a trading concern (paragraph 78.1).",
    SERVICES: "The gross profit, stock and material ratios are not asked of a service provider (paragraph 78.1).",
}
UNREAD_PRODUCTION = "What the client's production runs used and made could not be read, so {what} not computed."


def _names(items: Sequence[str], most: int = 5) -> str:
    shown = ", ".join(items[:most])
    return shown + (f" and {len(items) - most} more" if len(items) > most else "")


def net_profit_before_tax(net_profit_paise: int, lines: Sequence[Mapping]) -> int:
    """Paragraph 78.3(c): the net profit of this clause is before tax, so what the books charged as tax is added back."""
    return net_profit_paise + sum(int(ln.get("amount_paise") or 0) for ln in lines if ln.get("schedule_iii_caption") == TAX_CAPTION)


def stock_in_trade(position: Mapping, production: Optional[Mapping], concern: Optional[str]) -> tuple[Optional[int], Optional[str]]:
    """The closing stock of finished goods (78.4) and a sentence on what was left out of it, or (None, why)."""
    items = position.get("items") or []
    if production is None:
        return None, UNREAD_PRODUCTION.format(what="the stock-in-trade ratio is")
    used = {str(i) for i in production.get("used_items") or []}
    if concern == MANUFACTURING and not used:
        return None, ("The stock-in-trade ratio is not computed. It takes finished goods only (paragraph 78.4), and with no production run posted the "
                      "stock ledger does not show which items are raw materials.")
    left_out = [r for r in items if str(r["service_catalogue_id"]) in used and int(r.get("value_paise") or 0) != 0]
    total = sum(int(r.get("value_paise") or 0) for r in items)
    out = sum(int(r.get("value_paise") or 0) for r in left_out)
    said = (f"Stock-in-trade is finished goods only (paragraph 78.4): {rupee_text(out)} of stock that production runs use is left out "
            f"({_names([str(r.get('name') or 'an item') for r in left_out])}).") if left_out else None
    return total - out, said


def _in_process_items(production: Mapping) -> set[str]:
    return {str(i) for i in production.get("used_items") or []} & {str(i) for i in production.get("made_items") or []}


def _stock_of(position: Mapping, items: set[str]) -> int:
    return sum(int(r.get("value_paise") or 0) for r in position.get("items") or [] if str(r["service_catalogue_id"]) in items)


def _costs_by_part(lines: Sequence[Mapping], marks: Mapping[str, str], stocks: Mapping[str, tuple[int, int]],
                   absorbed: Mapping[str, int]) -> dict[str, dict[str, int]]:
    """Each part of the cost of goods made, by the ledger it is from."""
    out: dict[str, dict[str, int]] = {p: {} for p in _COSTS}

    def put(account: str, paise: int) -> None:
        part = marks.get(account)
        if part in out:
            out[part][account] = out[part].get(account, 0) + paise
    for ln in lines:
        put(str(ln["account_id"]), int(ln.get("amount_paise") or 0))
    for account, (at_start, at_end) in stocks.items():
        put(account, at_start - at_end)
    # A cost a run took into the goods was credited to its ledger, so what is left there is only the rest of it.
    for account, taken in absorbed.items():
        put(account, taken)
    return out


def material_ratio(*, lines: Sequence[Mapping], marks: Mapping[str, str], names: Mapping[str, str], production: Optional[Mapping],
                   opening_position: Mapping, closing_position: Mapping, stocks: Mapping[str, tuple[int, int]]) -> dict:
    """Material consumed over the value of finished goods produced for one year, with its working (78.5 to 78.7).

    `lines` are the year's Profit & Loss lines, `marks` account id to part, `names` account id to name, `production` the year's
    `production_year_totals`, the positions the stock ledger at the two ends, and `stocks` the balance at the two ends of each stock ledger
    that is marked. `gaps` says what is missing; the two values are absent where the ratio cannot be taken."""
    if not any(p in (WAGES, OTHER) for p in marks.values()):
        return {"gaps": [NOTHING_MARKED]}
    if production is None:
        return {"gaps": [UNREAD_PRODUCTION.format(what="material consumed to finished goods produced is")]}

    absorbed = {str(r["account_id"]): int(r["paise"]) for r in production.get("absorbed") or []}
    by_part = _costs_by_part(lines, marks, stocks, absorbed)
    in_process = {a: v for a, v in stocks.items() if marks.get(a) == IN_PROCESS}
    between = _in_process_items(production)
    from_runs = sum(int(m["value_paise"]) for m in production.get("materials") or [] if str(m["item_id"]) not in between)
    totals = {p: sum(v.values()) for p, v in by_part.items()}
    totals[RAW] += from_runs
    opening = _stock_of(opening_position, between) + sum(o for o, _ in in_process.values())
    closing = _stock_of(closing_position, between) + sum(c for _, c in in_process.values())
    cost = sum(totals.values())
    produced = cost + opening - closing
    consumed = totals[RAW] + totals[STORES]

    working, gaps = [], []
    for part in _COSTS:
        ledgers = [f"{names.get(a) or 'a ledger'} {rupee_text(v)}" for a, v in sorted(by_part[part].items(), key=lambda kv: -abs(kv[1])) if v]
        if part == RAW and from_runs:
            ledgers.insert(0, f"used by production runs {rupee_text(from_runs)}")
        working.append(f"{PARTS[part]}: {rupee_text(totals[part])}" + (f" ({_names(ledgers)})" if ledgers else ""))
        if not by_part[part] and not (part == RAW and from_runs):
            gaps.append(f"{PARTS[part]}: no ledger is marked, so none is counted.")
    working.append(f"Add opening stock in process: {rupee_text(opening)}")
    working.append(f"Less closing stock in process: {rupee_text(closing)}")
    working.append(f"Finished goods produced: {rupee_text(produced)}")
    if not in_process and not between:
        gaps.append("No ledger is marked as stock in process, so none is counted at either end of the year.")
    if between:
        stock_names = {str(r["service_catalogue_id"]): str(r.get("name") or "an item")
                       for pos in (opening_position, closing_position) for r in pos.get("items") or []}
        gaps.append(f"Made by one production run and used by another, so counted as stock in process: "
                    f"{_names(sorted(stock_names.get(i, 'an item no longer held') for i in between))}. The Guidance Note does not speak of such an item.")
    unmarked = sorted(names.get(a) or "a ledger" for a, v in absorbed.items() if v and marks.get(a) not in by_part)
    if unmarked:
        gaps.append(f"Production runs took costs from {_names(unmarked)}, which {'is' if len(unmarked) == 1 else 'are'} not marked as a manufacturing "
                    "cost, so what is left there is not counted.")
    in_flight = int(production.get("runs_in_flight") or 0)
    if in_flight:
        gaps.append(f"{in_flight} production run{'s are' if in_flight != 1 else ' is'} part-way through posting or reversal, so this is not final.")
    if produced <= 0 or consumed < 0:
        gaps.append("The value of goods produced does not come to a figure a ratio can be taken on. Check the ledgers marked.")
        return {"working": working, "gaps": gaps}
    return {"material_consumed_paise": consumed, "finished_goods_produced_paise": produced,
            "material_to_goods_produced_bps": ratio_bps(consumed, produced), "working": working, "gaps": gaps}


def below_gross_profit(lines: Sequence[Mapping], marks: Mapping[str, str]) -> Optional[str]:
    """What the CA marked as a manufacturing cost and the books show after gross profit, said because 78.3(a) takes gross profit after the
    whole cost of the goods."""
    total = sum(int(ln.get("amount_paise") or 0) for ln in lines if marks.get(str(ln["account_id"])) in _COSTS)
    if not total:
        return None
    return (f"The books show {rupee_text(total)} of the ledgers marked as manufacturing costs after gross profit, so the gross profit here is before "
            "them. The Guidance Note takes it after the cost of the goods (paragraph 78.3).")
