"""The group's statements as a document: the statements the reader of a set of accounts expects, the notes that are made of the same figures, and in the
spreadsheet the working with a column for each member. Every figure is one the screen shows; nothing is worked out here."""
from __future__ import annotations

from typing import Optional

from domain.day_text import day_text
from domain.money_sentence import rupee_text
from domain.reporting.export_document import EMPHASIS, MONEY, SECTION, TEXT, Column, ExportRefused, ReportDocument, Row, Table

REPORT_ID = "consolidated_statements"


def _per_cent(bps: Optional[int]) -> Optional[str]:
    return None if bps is None else f"{'-' if bps < 0 else ''}{abs(bps) // 100}.{abs(bps) % 100:02d}%"


def _rows(answer: dict) -> list[tuple[str, dict]]:
    """Every line of both statements in the order they are read: (style, row), a heading being a row of a label alone."""
    sheet, earned = answer["balance_sheet"], answer["profit_and_loss"]
    out: list[tuple[str, dict]] = []

    def sections(of: list[dict]) -> None:
        for s in of:
            out.append((EMPHASIS, {"label": s["title"]}))
            out.extend(("", r) for r in s["rows"])
            if s["total"]:
                out.append((EMPHASIS, s["total"]))
    for title, of, total in (("Equity and liabilities", sheet["equity_and_liabilities"], sheet["total_equity_and_liabilities"]),
                             ("Assets", sheet["assets"], sheet["total_assets"])):
        out.append((SECTION, {"label": title}))
        sections(of)
        out.append((EMPHASIS, total))
    out.append((SECTION, {"label": "Profit and loss"}))
    sections(earned["sections"])
    out.extend((EMPHASIS, r) for r in earned["results"])
    return out


def _cash_rows(moved: dict) -> list[tuple[str, dict]]:
    """The cash flow statement in the order it is read, as `_rows` gives the other two."""
    out: list[tuple[str, dict]] = []
    for s in moved["sections"]:
        out.append((SECTION, {"label": s["title"]}))
        out.extend(("", r) for r in s["rows"])
        out.append((EMPHASIS, s["total"]))
        if s is moved["sections"][0] and moved["income_tax_paid"]:
            out.append(("", moved["income_tax_paid"]))
    out.extend((EMPHASIS, r) for r in moved["results"])
    return out


def _published(lines: list[tuple[str, dict]], heading: str, year_end: str, year_before: Optional[str]) -> Table:
    columns = [Column("item", "Particulars", TEXT, 3.4), Column("group", f"Year to {day_text(year_end)}", MONEY, 1.6)]
    if year_before:
        columns.append(Column("before", f"Year to {day_text(year_before)}", MONEY, 1.6))

    def cells(label: str, now: Optional[int], before: Optional[int]) -> tuple:
        return (label, now, before) if year_before else (label, now)
    rows = []
    for style, r in lines:
        amounts: dict = r.get("amounts") or {}           # a heading has none
        if not style and not amounts.get("total") and not r["before_paise"]:
            continue                                     # what one company holds of another: in the working, and nothing to the group
        label = r["label"] if style else f"  {r['label']}"
        rows.append(Row(cells(label, amounts["total"] if amounts else None, r.get("before_paise")), *([style] if style else [])))
        rows.extend(Row(cells(f"      {p['label']}", p["amount_paise"], p["before_paise"])) for p in r.get("parts") or [])
    return Table(columns=tuple(columns), rows=tuple(rows), heading=heading)


def _working(named: list[dict], lines: list[tuple[str, dict]], heading: str) -> Table:
    columns = (Column("item", "Particulars", TEXT, 3.0), *(Column(c["key"], c["name"], MONEY, 1.5) for c in named))
    rows = [Row((r["label"] if style else f"  {r['label']}", *((r["amounts"][c["key"]] if r.get("amounts") else None) for c in named)), *([style] if style else []))
            for style, r in lines]
    return Table(columns=columns, rows=tuple(rows), heading=heading)


def _by_enterprise(answer: dict) -> Table:
    columns = (Column("name", "Name", TEXT, 3.0), Column("net_assets", "Net assets", MONEY, 1.6), Column("net_part", "Part of the whole", TEXT, 1.0),
               Column("profit", "Share in profit or loss", MONEY, 1.6), Column("profit_part", "Part of the whole", TEXT, 1.0))
    return Table(columns=columns, heading="Net assets and profit or loss, by enterprise", rows=tuple(
        Row((r["name"], r["net_assets_paise"], _per_cent(r["net_assets_bps"]), r["profit_paise"], _per_cent(r["profit_bps"])), *([EMPHASIS] if r["kind"] == "total" else []))
        for r in answer["by_enterprise"]))


_KINDS = {"subsidiary": "Subsidiary", "branch": "Branch", "associate": "Associate", "joint_venture": "Jointly controlled company"}


def _members(members: list[dict]) -> Table:
    columns = (Column("name", "Name", TEXT, 2.4), Column("country", "Country", TEXT, 1.2), Column("kind", "What it is", TEXT, 1.0),
               Column("holding", "Holding", TEXT, 0.9), Column("control", "In the group", TEXT, 2.4))

    def control(m: dict) -> str:
        words = f"From {day_text(m['control_from'])}" + (f" to {day_text(m['control_to'])}" if m.get("control_to") else "")
        return words + (f". {m['control_nature']}" if m.get("control_nature") else "")
    return Table(columns=columns, heading="The companies and branches of the group", rows=tuple(
        Row((m["name"], m["country"], _KINDS[m["kind"]], _per_cent(m["holding_bps"]), control(m))) for m in members))


def _taken_out(adjustments: list[dict]) -> Table:
    columns = (Column("words", "What it is for", TEXT, 3.0), Column("debit", "Debit", TEXT, 1.6), Column("credit", "Credit", TEXT, 1.6), Column("amount", "Amount", MONEY, 1.4))
    return Table(columns=columns, heading="Taken out and adjusted between the companies", rows=tuple(
        Row((a["words"], a["debit"], a["credit"], int(a["amount_paise"]))) for a in adjustments))


def group_document(out: dict, *, with_working: bool) -> ReportDocument:
    """`out` is `services.consolidation.working.for_the_year`'s answer. A group with something missing has no statements, and there is nothing to print."""
    if not out["ready"]:
        first = next((f"{p['name']}: {p['words']}" for p in out["problems"]), "The group has no company in it for this year.")
        raise ExportRefused(f"The group's statements cannot be made yet. {first}")
    answer = out["statements"]
    year_before = None if out["no_year_before"] else f"{int(out['to'][:4]) - 1}{out['to'][4:]}"
    moved = out["cash_flow"]
    tables = [_published(_rows(answer), "Consolidated balance sheet and statement of profit and loss", out["to"], year_before)]
    if moved:
        tables.append(_published(_cash_rows(moved), "Consolidated cash flow statement", out["to"], year_before))
    if with_working:
        tables.append(_working(answer["columns"], _rows(answer), "The working: each company's own statements, and what consolidation takes out or adds"))
        if moved:
            tables.append(_working(moved["columns"], _cash_rows(moved), "The working of the cash flow statement: each company's own cash, and what consolidation takes out or adds"))
    tables += [_by_enterprise(answer), _members(out["members"])]
    if out["adjustments"]:
        tables.append(_taken_out(out["adjustments"]))
    notes = ["Companies Act 2013, section 129(3) and Schedule III (Division I), with AS 21, AS 23 for associates, AS 27 for jointly controlled companies, AS 3 for the cash flow "
             "statement and, for books kept in another currency, AS 11. Prepared from the books and from what is recorded about each company.",
             *out["notes"], *out["cash_flow_notes"]]
    reserve = answer.get("translation_reserve")
    if reserve and reserve["opening_paise"] is not None:
        notes.append(f"Foreign currency translation reserve: {rupee_text(reserve['opening_paise'], 'Rs. ')} at the beginning of the year, "
                     f"{rupee_text(reserve['movement_paise'], 'Rs. ')} in it, {rupee_text(reserve['closing_paise'], 'Rs. ')} at its end (AS 11, paragraph 40 (b)).")
    notes += [f"{x['name']} is not consolidated. {x['ground']} {x['reason']}" for x in out["left_out"]]
    if out["no_year_before"]:
        notes.append(out["no_year_before"])
    gap = answer["balance_sheet"]["out_of_balance_paise"]
    if gap:
        notes.append(f"THE BALANCE SHEET DOES NOT BALANCE. The two sides differ by {rupee_text(abs(gap), 'Rs. ')}, because one of the statements added up does not balance.")
    if out["cash_flow_problems"]:
        notes.append("The consolidated cash flow statement is not here, because something it needs is not recorded: "
                     + " ".join(f"{p['name']}: {p['words']}" for p in out["cash_flow_problems"])
                     + " It is owed where the client presents a cash flow statement of its own (AS 21, paragraph 6).")
    notes += out["not_in_it"]
    return ReportDocument(
        report_id=REPORT_ID, title="Consolidated financial statements", subject=out["parent"]["name"], period=f"{day_text(out['from'])} to {day_text(out['to'])}",
        tables=tuple(tables), notes=tuple(n.replace("₹", "Rs. ") for n in notes), file_stem=f"consolidated-{out['financial_year']}", sheet_name="Consolidated",
        made_from="Prepared from the books as they stand and from what is recorded about the group")
