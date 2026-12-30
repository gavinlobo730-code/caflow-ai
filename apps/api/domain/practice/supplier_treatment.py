"""
One supplier billing several of a firm's clients, and treated differently by them (POST-B-183).

FOUR QUESTIONS, EACH OF THE BILLS THEMSELVES: was tax withheld, under which section and at what rate; which account did the same goods or services go to; was the GST on them taken as credit; was the bill marked for
reverse charge. Where two clients answer one differently, both answers are shown with bills behind each.

DIFFERENT IS NOT WRONG, and nothing here says it is. A limit not yet reached, a certificate, a composition dealer that takes no credit and a repair that is another client's stock all explain a
difference, so what this gives is a list to look at and never a correction.

A LIMIT NOT REACHED IS NOT A DIFFERENCE where both clients have the supplier set to the same section: the one that has withheld nothing yet will, by the same rule.

THE SUPPLIER IS THE GSTIN. A business registered in two States is two GSTINs and is two suppliers here.

Pure: no I/O. The clients are the ones the caller was given; nothing here can name another.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Optional

from domain.money_sentence import rupee_whole_text
from domain.money_text import percent_text
from domain.spreadsheet_cells import fold_name

TDS, ACCOUNT, CREDIT, REVERSE_CHARGE = "tds", "account", "credit", "reverse_charge"
TITLES = {TDS: "Tax withheld", ACCOUNT: "Account it is booked to", CREDIT: "GST taken as credit", REVERSE_CHARGE: "Reverse charge"}
NOTE = ("Different is not wrong. A limit not reached yet, a certificate, a composition dealer that takes no credit and the business each client is in can each explain it. Look at the bills "
        "before changing anything.")

_NO_ACCOUNT = "the purchases account, none chosen"


@dataclass
class _Said:
    """How one client treated a supplier's bills in one respect: the answers it gave, each with its amount and its bills."""
    paise: dict[str, int] = field(default_factory=dict)
    words: dict[str, str] = field(default_factory=dict)
    bills: int = 0
    examples: list[dict] = field(default_factory=list)

    def add(self, key: str, words: str, row: Mapping[str, Any]) -> None:
        self.paise[key] = self.paise.get(key, 0) + int(row.get("taxable_paise") or 0)
        self.words.setdefault(key, words)
        self.bills += int(row.get("bills") or 0)
        self.examples += [e for e in row.get("examples") or [] if e not in self.examples]

    @property
    def main(self) -> str:
        """The answer most of the value was given. A client that split its own bills is compared on the greater part, and every part is shown."""
        return max(sorted(self.paise), key=lambda k: self.paise[k])


def _section(value: Any) -> Optional[str]:
    return str(value).strip().upper() or None if value else None


def _tds(bills: Iterable[Mapping[str, Any]], setting: Mapping[str, Any]) -> tuple[_Said, _Said]:
    """(by section, by section and rate). A client set to a section that has withheld nothing yet answers the first and not the second, because it has shown no rate."""
    by_section, by_rate = _Said(), _Said()
    taken: dict[tuple[str, int], int] = {}
    set_to = _section(setting.get("tds_section")) if setting.get("tds_applicable") else None
    rows = list(bills)
    for row in rows:
        if row.get("withheld"):
            key = (_section(row.get("tds_section")) or set_to or "", int(row.get("tds_rate_bps") or 0))
            taken[key] = taken.get(key, 0) + int(row.get("tds_paise") or 0)
    for row in rows:
        section = _section(row.get("tds_section")) or set_to
        if row.get("withheld"):
            rate = int(row.get("tds_rate_bps") or 0)
            words = (f"{rupee_whole_text(taken[(section or '', rate)], 'Rs ')} withheld{f' under section {section}' if section else ''}{f' at {percent_text(rate)}' if rate else ''}")
            by_rate.add(f"{section}|{rate}", words, row)
            by_section.add(section or "withheld", words, row)
        elif section:
            by_section.add(section, f"nothing withheld yet; set to section {section}", row)
        else:
            by_section.add("none", "nothing withheld, and the supplier is not set for it", row)
    return by_section, by_rate


def _tds_difference(bills: Mapping[str, list], settings: Mapping[str, Mapping[str, Any]], clients: Mapping[str, str]) -> Optional[dict[str, Any]]:
    """Under different sections, or under one section at different rates."""
    both = {c: _tds(rows, settings.get(c) or {}) for c, rows in bills.items()}
    return _difference(TDS, None, {c: b[0] for c, b in both.items()}, clients) or _difference(TDS, None, {c: b[1] for c, b in both.items()}, clients)


def _account(lines: Iterable[Mapping[str, Any]]) -> _Said:
    out = _Said()
    for row in lines:
        if row.get("to_stock"):
            out.add("stock", f"stock ({row.get('booked_to')})" if row.get("booked_to") else "stock", row)
        else:
            out.add(fold_name(row.get("booked_to")) or "none", str(row.get("booked_to") or _NO_ACCOUNT), row)
    return out


def _credit(lines: Iterable[Mapping[str, Any]]) -> _Said:
    """Only lines with GST on them: a line with none has no credit to take or leave."""
    out = _Said()
    for row in lines:
        if int(row.get("gst_paise") or 0) > 0:
            out.add("taken" if row.get("credit") else "left", "taken as credit" if row.get("credit") else "marked as no credit", row)
    return out


def _reverse(bills: Iterable[Mapping[str, Any]]) -> _Said:
    out = _Said()
    for row in bills:
        out.add("yes" if row.get("reverse_charge") else "no", "marked for reverse charge" if row.get("reverse_charge") else "not marked for reverse charge", row)
    return out


def _difference(kind: str, about: Optional[str], by_client: Mapping[str, _Said], clients: Mapping[str, str]) -> Optional[dict[str, Any]]:
    answered = {c: s for c, s in by_client.items() if s.paise}
    if len(answered) < 2 or len({s.main for s in answered.values()}) < 2:
        return None
    return {"kind": kind, "title": TITLES[kind], "about": about, "clients": [{
        "client_id": c, "client_name": clients[c], "bills": s.bills, "taxable_paise": sum(s.paise.values()),
        "said": "; ".join(s.words[k] if len(s.paise) == 1 else f"{s.words[k]} on {rupee_whole_text(s.paise[k], 'Rs ')}" for k in sorted(s.paise, key=lambda k: (-s.paise[k], k))),
        "examples": sorted(s.examples, key=lambda e: str(e.get("date")), reverse=True)[:3],
    } for c, s in sorted(answered.items(), key=lambda kv: (clients[kv[0]].casefold(), kv[0]))]}


def differences(found: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Each shared supplier two or more of these clients treated differently, the one with the most billed first. `found` is `supplier_treatment_by_client`'s answer."""
    clients: Mapping[str, str] = {str(k): str(v or "A client") for k, v in (found.get("clients") or {}).items()}
    held: dict[str, dict[str, Any]] = {}

    def of(gstin: str) -> dict[str, Any]:
        return held.setdefault(gstin, {"names": {}, "settings": {}, "bills": {}, "lines": {}})

    for v in found.get("suppliers") or []:
        s = of(str(v["gstin"]))
        s["names"].setdefault(str(v.get("name") or ""), None)
        s["settings"][str(v["client_id"])] = v
    for part in ("bills", "lines"):
        for row in found.get(part) or []:
            of(str(row["gstin"]))[part].setdefault(str(row["client_id"]), []).append(row)
    out = []
    for gstin, s in held.items():
        shown = [_tds_difference(s["bills"], s["settings"], clients),
                 _difference(REVERSE_CHARGE, None, {c: _reverse(rows) for c, rows in s["bills"].items()}, clients)]
        for hsn in sorted({str(r.get("hsn") or "") for rows in s["lines"].values() for r in rows}):
            mine = {c: [r for r in rows if str(r.get("hsn") or "") == hsn] for c, rows in s["lines"].items()}
            about = f"HSN or SAC {hsn}" if hsn else "Lines with no HSN or SAC"
            shown += [_difference(ACCOUNT, about, {c: _account(rows) for c, rows in mine.items()}, clients), _difference(CREDIT, about, {c: _credit(rows) for c, rows in mine.items()}, clients)]
        real = [d for d in shown if d]
        if real:
            billed = sum(int(r.get("taxable_paise") or 0) for rows in s["bills"].values() for r in rows)
            names = [n for n in s["names"] if n]
            out.append({"gstin": gstin, "supplier": names[0] if names else gstin, "also_called": names[1:], "clients": len(s["bills"]), "taxable_paise": billed, "differences": real})
    return sorted(out, key=lambda x: (-x["taxable_paise"], x["gstin"]))
