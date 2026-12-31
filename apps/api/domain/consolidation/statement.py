"""The group's balance sheet and statement of profit and loss, in Schedule III's form with a column for each member.

The lines and their order are Division I's (`schedule_iii.lay_out`), as Schedule III, General Instructions for the preparation of consolidated financial
statements, paragraph 1 asks. Three lines are the group's own: goodwill on consolidation, under the intangible assets; the minority interest, within
equity and apart from the equity of the owners of the parent (paragraph 1 (ii)); and at the foot of the profit, what of it belongs to each (paragraph 1
(i)). A line that is nil in every column and in the year before is not shown.
"""
from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal
from typing import Mapping, Optional

from domain.consolidation.group import (
    GOODWILL, MINORITY, RESERVE_PARTS, TRANSLATION_RESERVE, WHOLE, Consolidated, Member,
)
from domain.consolidation.figures import EQUITY_CAPTIONS, RESERVES
from domain.reporting.schedule_iii import ASSET_CAPTIONS, PL_INCOME_CAPTIONS, lay_out

#: The numbers the form gives its headings. The group's statement leaves out a heading with nothing under it and adds one of its own, so they would not run.
_UNNUMBERED = re.compile(r"^[IVX]+\.\s*|\s*\([IVX]+\)$")
PARENT, ADJUSTMENTS, TOTAL = "parent", "adjustments", "total"


def _columns(members: list[tuple[str, str]], parent_name: str) -> list[dict]:
    return [{"key": PARENT, "name": parent_name}, *({"key": k, "name": n} for k, n in members), {"key": ADJUSTMENTS, "name": "Consolidation"},
            {"key": TOTAL, "name": "Group"}]


def _of(column: str, lines: Mapping[str, Mapping[str, int]]) -> dict[str, int]:
    return {c: v.get(column, 0) if column != TOTAL else sum(v.values()) for c, v in lines.items()}


def _row(label: str, by_column: Mapping[str, int], before: Optional[int], **extra) -> dict:
    return {"label": label, "amounts": dict(by_column), "before_paise": before, **extra}


def _anything(row: dict) -> bool:
    return any(row["amounts"].values()) or bool(row["before_paise"])


def _sections(kind: str, laid: Mapping[str, dict], before: Optional[dict], *, statement: str) -> list[dict]:
    """The sections of one side, each line with its amount in every column."""
    out = []
    for i, section in enumerate(laid[TOTAL][statement][kind]):
        rows = []
        for j, line in enumerate(section["lines"]):
            amounts = {c: d[statement][kind][i]["lines"][j]["paise"] for c, d in laid.items()}
            rows.append(_row(line["label"], amounts, before[statement][kind][i]["lines"][j]["paise"] if before else None))
        subtotal = {c: d[statement][kind][i]["total_paise"] for c, d in laid.items()}
        out.append({"title": _UNNUMBERED.sub("", section["heading"]), "rows": [r for r in rows if _anything(r)],
                    "total": _row(_UNNUMBERED.sub("", section["total_label"]), subtotal, before[statement][kind][i]["total_paise"] if before else None)})
    return out


def _own_line(out: Consolidated, line: str, columns: list[str], prior: Optional[Consolidated]) -> dict:
    held = out.balance_sheet.get(line, {})
    amounts = {c: held.get(c, 0) if c != TOTAL else sum(held.values()) for c in columns}
    return _row(line, amounts, prior.total(line) if prior else None)


def _add(a: dict, b: dict) -> dict:
    return _row(a["label"], {c: v + b["amounts"].get(c, 0) for c, v in a["amounts"].items()},
                None if a["before_paise"] is None else a["before_paise"] + (b["before_paise"] or 0))


def statement(out: Consolidated, *, parent_name: str, members: list[Member], prior: Optional[Consolidated], fy_start: str, fy_end: str) -> dict:
    """The two statements, column by column, and the notes that are made of the same figures."""
    columns = _columns([(m.key, m.name) for m in members], parent_name)
    keys = [c["key"] for c in columns]
    laid = {k: lay_out(_of(k, out.balance_sheet), _of(k, out.profit_and_loss), fy_start, fy_end) for k in keys}
    before = lay_out(_of(TOTAL, prior.balance_sheet), _of(TOTAL, prior.profit_and_loss), fy_start, fy_end) if prior else None

    liabilities = _sections("equity_and_liabilities", laid, before, statement="balance_sheet")
    assets = _sections("assets", laid, before, statement="balance_sheet")
    for section in liabilities:
        for row in section["rows"]:
            if row["label"] == RESERVES:
                row["parts"] = [{"label": p, "amount_paise": out.reserves[p], "before_paise": prior.reserves[p] if prior else None}
                                for p in RESERVE_PARTS if out.reserves[p] or (prior and prior.reserves[p])]
    minority, goodwill = _own_line(out, MINORITY, keys, prior), _own_line(out, GOODWILL, keys, prior)
    if _anything(minority):
        liabilities.insert(1, {"title": MINORITY, "rows": [minority], "total": None})
    if _anything(goodwill):
        rows = assets[0]["rows"]
        rows.insert(sum(1 for r in rows if r["label"] in ("Property, Plant and Equipment", "Intangible assets")), goodwill)
        assets[0]["total"] = _add(assets[0]["total"], goodwill)

    def of_both(label: str, key: str, side: Mapping[str, dict], *own: dict) -> dict:
        row = _row(label, {c: d["balance_sheet"][key] for c, d in side.items()}, before["balance_sheet"][key] if before else None)
        for extra in own:
            row = _add(row, extra)
        return row

    def of_the_profit(label: str, key: str) -> dict:
        return _row(label, {c: d["profit_and_loss"][key] for c, d in laid.items()}, before["profit_and_loss"][key] if before else None)

    def shared(label: str, amount: int, was: Optional[int]) -> dict:
        return _row(label, {c: amount if c == TOTAL else 0 for c in keys}, was)

    return {
        "columns": columns,
        "balance_sheet": {
            "equity_and_liabilities": [s for s in liabilities if s["rows"]], "assets": [s for s in assets if s["rows"]],
            "total_equity_and_liabilities": of_both("Total equity and liabilities", "total_equity_liabilities_paise", laid, minority),
            "total_assets": of_both("Total assets", "total_assets_paise", laid, goodwill),
            "out_of_balance_paise": out.out_of_balance_paise,
        },
        "profit_and_loss": {
            "sections": [s for s in (*_sections("revenue", laid, before, statement="profit_and_loss"),
                                     *_sections("expenses", laid, before, statement="profit_and_loss")) if s["rows"]],
            "results": [r for r in (
                of_the_profit("Profit before exceptional items and tax", "profit_before_exceptional_paise"),
                of_the_profit("Exceptional items", "exceptional_items_paise"),
                of_the_profit("Profit before tax", "profit_before_tax_paise"),
                of_the_profit("Tax expense", "tax_expense_paise"),
                of_the_profit("Profit for the year", "profit_after_tax_paise"),
                shared("Of it, the minority interest's", out.minority_profit_paise, prior.minority_profit_paise if prior else None),
                shared("Of it, the owners of the parent's", out.owners_profit_paise, prior.owners_profit_paise if prior else None),
            ) if _anything(r) or r["label"] == "Profit for the year"],
        },
        "translation_reserve": _translation_reserve(out, prior),
        "by_enterprise": _by_enterprise(out, parent_name, members),
    }


def _translation_reserve(out: Consolidated, prior: Optional[Consolidated]) -> Optional[dict]:
    """AS 11, paragraph 40 (b): the reserve at the beginning and the end of the year, and what moved it. The opening is known where the year before was worked out."""
    closing, opening = out.reserves[TRANSLATION_RESERVE], prior.reserves[TRANSLATION_RESERVE] if prior else None
    if not closing and not opening:
        return None
    return {"opening_paise": opening, "movement_paise": None if opening is None else closing - opening, "closing_paise": closing}


def _bps(amount: int, whole: int) -> Optional[int]:
    """A part in hundredths of a per cent., to the nearest; None of a whole that is nil, which nothing is a part of."""
    if not whole:
        return None
    return int((Decimal(amount) * WHOLE / whole).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def _by_enterprise(out: Consolidated, parent_name: str, members: list[Member]) -> list[dict]:
    """Schedule III, General Instructions for consolidated statements, paragraph 2: each one's part of the net assets and of the profit.

    A subsidiary's is the parent's owners' part of it, the outside owners' being one line for all of them, so the lines add up to the group's."""
    whole = sum(out.total(c) for c in EQUITY_CAPTIONS) + out.minority_paise
    results = {r.key: r for r in out.members}
    rows: list[dict] = [{"name": m.name, "kind": m.kind, "net_assets_paise": 0 if results[m.key].ended else results[m.key].net_assets_paise - results[m.key].minority_paise,
             "profit_paise": results[m.key].profit_paise - results[m.key].minority_profit_paise} for m in members]
    minority: dict = {"name": "Minority interest in all subsidiaries", "kind": "minority", "net_assets_paise": out.minority_paise, "profit_paise": out.minority_profit_paise}
    parent_profit = sum((-1 if line not in PL_INCOME_CAPTIONS else 1) * v.get(PARENT, 0) for line, v in out.profit_and_loss.items())
    parent_assets = sum((1 if line in ASSET_CAPTIONS else -1) * v.get(PARENT, 0) for line, v in out.balance_sheet.items() if line not in EQUITY_CAPTIONS)
    parent: dict = {"name": parent_name, "kind": "parent", "net_assets_paise": parent_assets, "profit_paise": parent_profit}
    listed = [parent, *rows, minority]
    listed.append({"name": "Taken out or added on consolidation", "kind": "adjustments",
                   "net_assets_paise": whole - sum(r["net_assets_paise"] for r in listed), "profit_paise": out.profit_paise - sum(r["profit_paise"] for r in listed)})
    listed.append({"name": "The group", "kind": "total", "net_assets_paise": whole, "profit_paise": out.profit_paise})
    return [{**r, "net_assets_bps": _bps(r["net_assets_paise"], whole), "profit_bps": _bps(r["profit_paise"], out.profit_paise)} for r in listed]
