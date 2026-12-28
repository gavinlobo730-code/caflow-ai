"""A client's computation of total income and tax as one printed sheet, from a computation the CA saved (POST-A-068).

WHAT IT IS. The page a CA gives a client to approve before the return is made: each head of income, the losses set off, the deductions, the tax and what is
left to pay or comes back. It is drawn from a SAVED computation (`tax_computation_snapshots.computation_json`, the engine's whole answer as it was saved),
so the sheet, the screen's history and the return built on that computation carry one set of figures. Nothing is computed here.

WHAT IT CHECKS. The heads less the losses must come to the gross total, the gross total less the deductions to the total income, and the tax with its
surcharge and cess to the total tax. A sheet that does not add up is refused, never printed: it is the copy that leaves the office.

WHAT IT LEAVES OUT. A line that is nil, unless its being nil is the answer (the totals). A figure the saved computation does not hold is not on the sheet.
"""
from __future__ import annotations

from typing import Optional

from domain.day_text import day_text
from domain.income_tax import act_2025
from domain.money_sentence import rupee_text
from domain.reporting.export_document import EMPHASIS, MONEY, TEXT, Column, ExportRefused, ReportDocument, Row, Table

COMPUTATION_SHEET = "computation-sheet"

#: The engine's heads, in the order a computation is written.
HEADS = (("salary", "Income from salary (after the standard deduction)"), ("house_property", "Income from house property"),
         ("business_income", "Profits and gains of business or profession"), ("capital_gains_total", "Capital gains"),
         ("other_sources", "Income from other sources"))
#: What a trust's computation adds to the heads (POST-C-104): (key, words).
TRUST = (("trust_income_paise", "Income of the trust that is not exempt"), ("specified_income_115bbi_paise", "Specified income of the trust, taxed at 30%"),
         ("anonymous_donations_115bbc_paise", "Anonymous donations, taxed at 30%"))
#: The deductions the engine reports one figure each for: (key, the 1961 Act's section, words).
DEDUCTIONS = (("hra_paise", "10(13A)", "House rent allowance"), ("s24b_paise", "24(b)", "Interest on the home loan"),
              ("s80c_paise", "80C", "Savings and payments"), ("s80ccd_paise", "80CCD(1B)", "National Pension System, the person's own"),
              ("s80ccd2_paise", "80CCD(2)", "National Pension System, the employer's"), ("s80d_paise", "80D", "Health insurance"),
              ("s80g_paise", "80G", "Donations"), ("s80tta_paise", "80TTA", "Interest on savings"),
              ("s80p_paise", "80P", "A co-operative society's own activities"))
REGIMES = {"new": "New regime", "old": "Old regime"}

_COLUMNS = (Column("item", "Particulars", TEXT, 4.2), Column("amount", "Amount", MONEY, 1.3))


def _n(value) -> int:
    return int(value or 0)


def _must_foot(what: str, parts: int, total: int) -> None:
    if parts != total:
        raise ExportRefused(f"This saved computation's {what} does not add up, so it is not printed. Compute the year again, save it, and print that one.")


def document(snapshot: dict) -> ReportDocument:
    """The sheet of one saved computation, or a refusal in words."""
    c = snapshot.get("computation_json")
    if not isinstance(c, dict) or not isinstance(c.get("income"), dict) or not isinstance(c.get("tax"), dict):
        raise ExportRefused("This computation was saved without its working, so there is nothing to print. Compute the year again and save it.")
    fy = str(snapshot.get("financial_year") or c.get("fy") or "")
    tables = [_income(c, fy), *_losses(c), _tax(c, fy), *_minimum_tax(c)]
    version, reviewed = _n(snapshot.get("version")) or 1, snapshot.get("status") == "reviewed"
    kind = str((c.get("assessee") or {}).get("kind") or "").replace("_", " ")
    meta = [("Computation", f"Version {version}, {'reviewed' if reviewed else 'a draft nobody has reviewed yet'}"), ("Saved", day_text(snapshot.get("created_at")) or ""),
            *([("Assessed as", kind.capitalize())] if kind else []), *([("Regime", REGIMES[c["regime"]])] if c.get("regime") in REGIMES else [])]
    return ReportDocument(
        report_id=COMPUTATION_SHEET, title="Computation of total income and tax", subject="",
        period=f"Financial year {fy} ({act_2025.year_label(fy)})", tables=tuple(tables), meta=tuple((k, v) for k, v in meta if v),
        notes=tuple(_notes(c)), file_stem=f"computation-{fy}-v{version}", sheet_name="Computation",
        made_from=f"Drawn from version {version} of the computation as it was saved")


def _income(c: dict, fy: str) -> Table:
    income, heads, given = c["income"], c.get("income_heads") or {}, c.get("deductions") or {}
    gross, taxable = _n(income.get("gross_total_paise")), _n(income.get("taxable_income_paise"))
    rows: list[Row] = []
    if heads:
        rows += [Row((words, _n(heads.get(key)))) for key, words in HEADS if _n(heads.get(key))]
        of_the_trust = [(words, _n((c.get("trust") or {}).get(key))) for key, words in TRUST]
        rows += [Row((words, amount)) for words, amount in of_the_trust if amount]
        lost = [("Less: this year's losses set off", _n(heads.get("current_year_set_off"))), ("Less: brought-forward losses set off", _n(heads.get("brought_forward_set_off")))]
        rows += [Row((words, -amount)) for words, amount in lost if amount]
        _must_foot("income", sum(_n(heads.get(k)) for k, _w in HEADS) + sum(a for _w, a in of_the_trust) - sum(a for _w, a in lost), gross)
    rows.append(Row(("Gross total income", gross), EMPHASIS))
    taken = [(f"{words} ({act_2025.section_label(section, fy)})", _n(given.get(key))) for key, section, words in DEDUCTIONS]
    taken += [(f"{ln.get('label') or 'Deduction'} ({act_2025.section_label(str(ln.get('section') or '').lstrip('§'), fy)})", _n(ln.get("allowed_paise")))
              for ln in given.get("chapter_vi_a_lines") or []]
    total = _n(income.get("total_deductions_paise"))
    other = total - sum(a for _w, a in taken)
    rows += [Row((f"Less: {words}", -amount)) for words, amount in taken if amount]
    if other > 0:
        # Typed as one figure on the computation, with no section of its own.
        rows.append(Row(("Less: other deductions", -other)))
    elif other < 0:
        _must_foot("deductions", total - other, total)
    not_used = _n(income.get("deductions_not_used_paise"))
    if not_used:
        rows.append(Row(("Add back: deductions above the income they can be taken from", not_used)))
    # The total to the nearest ten rupees (s.288A; s.516 of the 2025 Act). A computation saved before 27-12-2026 was not rounded and carries none.
    rounding = _n(income.get("rounding_paise"))
    if rounding:
        rows.append(Row((f"Rounded to the nearest ten rupees ({act_2025.section_label('288A', fy)})", rounding)))
    _must_foot("total income", max(0, gross - total + not_used) + rounding, taxable)
    rows.append(Row(("Total income", taxable), EMPHASIS))
    return Table(columns=_COLUMNS, rows=tuple(rows), heading="Income")


def _losses(c: dict) -> list[Table]:
    rows: list[Row] = []
    for ln in (c.get("current_year") or {}).get("lines") or []:
        rows.append(Row((f"This year's loss from {ln.get('head')}", _n(ln.get("loss_paise")))))
        rows += [Row((f"set off against {a.get('head')}", _n(a.get("amount_paise")))) for a in ln.get("against") or []]
        if _n(ln.get("left_paise")):
            rows.append(Row(("not set off", _n(ln.get("left_paise")))))
    for ln in (c.get("brought_forward") or {}).get("lines") or []:
        words = str(ln.get("loss_type") or "").replace("_", " ")
        rows.append(Row((f"Brought-forward loss, {words}: set off this year", _n(ln.get("set_off_paise")))))
        if _n(ln.get("carried_forward_paise")):
            rows.append(Row((f"Brought-forward loss, {words}: carried forward", _n(ln.get("carried_forward_paise")))))
    return [Table(columns=_COLUMNS, rows=tuple(rows), heading="Losses")] if rows else []


def _tax(c: dict, fy: str) -> Table:
    tax, payable = c["tax"], c.get("payable") or {}
    before, surcharge, cess, total = (_n(tax.get(k)) for k in ("tax_before_cess_paise", "surcharge_paise", "cess_paise", "total_tax_paise"))
    _must_foot("tax", before + surcharge + cess, total)
    gains = [ln for ln in (c.get("capital_gains") or {}).get("lines") or [] if _n(ln.get("tax_paise"))]
    on_gains = sum(_n(ln.get("tax_paise")) for ln in gains)
    rebate = _n(tax.get("rebate_87a_paise"))
    rows = [Row((f"Of which on capital gains, {ln.get('section')} at {ln.get('rate_percent'):g}% on the part charged", _n(ln.get("tax_paise")))) for ln in gains]
    minimum = bool((c.get("minimum_tax") or {}).get("applied"))
    head = Row(("The minimum tax, before surcharge and cess" if minimum else "Tax on total income" + (", after the rebate below" if rebate else ""), before))
    rows = [head, *(rows if on_gains <= before + rebate and not minimum else [])]
    if rebate:
        rows.append(Row(("Rebate already taken off", rebate)))
    if surcharge:
        rows.append(Row(("Surcharge", surcharge)))
    rows += [Row(("Health and education cess", cess)), Row(("Tax for the year", total), EMPHASIS)]
    credit = _n(((c.get("minimum_tax") or {}).get("brought_forward_credit") or {}).get("set_off_paise"))
    if credit:
        rows.append(Row(("Less: minimum tax credit brought forward and set off", -credit)))
    abroad = _n(payable.get("relief_90_90a_paise")) + _n(payable.get("relief_91_paise"))
    if abroad:
        rows.append(Row(("Less: credit for tax paid abroad", -abroad)))
    deferred, due_now = _n(payable.get("startup_esop_tax_deferred_paise")), _n(payable.get("startup_esop_tax_due_now_paise"))
    if deferred:
        rows.append(Row(("Less: tax on a start-up's shares, paid later", -deferred)))
    if due_now:
        rows.append(Row(("Add: tax put off in an earlier year, payable now", due_now)))
    after = max(0, total - credit - abroad - deferred + due_now)
    paid, net = _n(payable.get("tds_and_advance_paise")), _n(payable.get("net_payable_paise"))
    rounding = _n(payable.get("rounding_paise"))
    rows.append(Row(("Less: tax deducted and advance tax paid", -paid)))
    if rounding:
        rows.append(Row((f"Rounded to the nearest ten rupees ({act_2025.section_label('288B', fy)})", rounding)))
    rows.append(Row(("Refund due" if net < 0 else "Left to pay, before interest and any late fee", abs(net)), EMPHASIS))
    _must_foot("tax payable", after - paid + rounding, net)
    return Table(columns=_COLUMNS, rows=tuple(rows), heading="Tax")


def _minimum_tax(c: dict) -> list[Table]:
    m = c.get("minimum_tax") or {}
    if not m.get("applied"):
        return []
    rows = [Row(("The minimum tax with surcharge and cess, charged because it is more than the ordinary tax", _n(m.get("minimum_tax_paise"))))]
    if _n(m.get("credit_paise")):
        rows.append(Row(("Credit carried forward for later years", _n(m.get("credit_paise")))))
    return [Table(columns=_COLUMNS, rows=tuple(rows), heading="Minimum tax")]


def _notes(c: dict) -> list[str]:
    notes = ["For the client's approval. This is a working: nothing is filed by it, and the return is filed on the income-tax portal.",
             "Interest for late payment and a late filing fee are not in these figures."]
    exempt = _n((c.get("exempt_income") or {}).get("reported_paise"))
    if exempt:
        notes.append(f"Exempt income of {rupee_text(exempt, 'Rs. ')} is reported in the return and is not taxed.")
    if c.get("rates_verified") is False:
        notes.append("The rates of this year had not been read against its Finance Act when this was computed.")
    seen: list[Optional[str]] = [*((c.get("assessee") or {}).get("workings") or []), *((c.get("minimum_tax") or {}).get("reasons") or [])]
    notes += [str(text) for text in dict.fromkeys(seen) if text]
    # The engine's warnings are written to the CA (which box to use, what to record where). The client's page counts them and does not repeat them.
    points = len([w for w in c.get("warnings") or [] if w])
    if points:
        notes.append(f"The computation has {points} {'point' if points == 1 else 'points'} for the CA to check, on the client's computation screen.")
    return notes
