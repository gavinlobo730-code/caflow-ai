"""An LLP's annual return, LLP Form 11, from the record of its partners (POST-A-614).

THE FORM is the one substituted by the LLP (Second Amendment) Rules 2022 (`docs/compliance/sources/partnership-and-llp/llp-second-amendment-rules-2022.txt`), filed under
section 35(1) of the LLP Act 2008 and rule 25(1) of the LLP Rules 2009, and its field-by-field notes are MCA's instruction kit of March 2022
(`mca-instruction-kits/llp-form-11-kit-2022-03.txt`).

THE PORTAL FILLS most of it from what the LLP has filed before (Forms 3 and 4), and will not let it be edited there: the partners, their dates, what each has agreed to
contribute. So this is chiefly a check. Where the product's record of the partners differs from what the portal shows, a Form 4 or Form 3 was missed, and the
kit says the return is refused while a Form 4 is pending. What a person types on the portal is the contribution received, the penalties and compounding, and whether
turnover was above five crore rupees.

Pure: takes rows, reads nothing. Integer paise.
"""
from __future__ import annotations

from datetime import date
from typing import Iterable, Mapping, Optional, Sequence

from domain.day_text import day_text
from domain.money_sentence import rupee_text

FORM_VERSION = ("LLP Form No. 11 as substituted by the Limited Liability Partnership (Second Amendment) Rules 2022, with MCA's instruction kit of March 2022. Check on the MCA portal "
                "that the form has not changed since.")

INDIVIDUAL = "individual"
#: Field 9's rows after individuals, in the form's own order. The words are the form's.
BODY_TYPES: tuple[tuple[str, str], ...] = (
    ("llp", "LLPs"), ("company", "Companies"), ("foreign_llp", "Foreign LLPs"), ("foreign_company", "Foreign companies"),
    ("llp_outside_india", "LLPs incorporated outside India"), ("company_outside_india", "Companies incorporated outside India/ Companies registered in Sikkim"),
)
CATEGORIES: tuple[tuple[str, str], ...] = ((INDIVIDUAL, "Individuals"), *BODY_TYPES)

#: Rule 25(2): a designated partner's certificate up to these, a company secretary in practice's above both.
CERTIFICATE_TURNOVER_PAISE = 5_00_00_000 * 100
CERTIFICATE_CONTRIBUTION_PAISE = 50_00_000 * 100


def category(partner: Mapping) -> str:
    return INDIVIDUAL if partner.get("kind") == INDIVIDUAL else str(partner.get("body_type") or "")


def _day(value: object) -> Optional[date]:
    text = str(value or "")[:10]
    return date.fromisoformat(text) if text else None


def of_the_year(partners: Iterable[Mapping], start: date, end: date) -> list[Mapping]:
    """Everybody who was a partner at any time in the year (fields 7 and 8), designated partners first."""
    mine = [p for p in partners if (_day(p.get("appointed_on")) or start) <= end and (_day(p.get("ceased_on")) or end) >= start]
    return sorted(mine, key=lambda p: (not p.get("designated"), str(p.get("appointed_on") or ""), str(p.get("name") or "")))


def on(partners: Iterable[Mapping], day: date) -> list[Mapping]:
    """The partners on one day. Somebody who ceased on it is no longer one at its close."""
    return [p for p in partners if (_day(p.get("appointed_on")) or day) <= day and ((_day(p.get("ceased_on")) or date.max) > day)]


def figures(partner: Mapping, changed: Mapping[str, Mapping]) -> tuple[Optional[int], Optional[int]]:
    """(what the partner agreed to contribute, what was received) as at the year end: the year's own figures where they were recorded, else the partner's record."""
    mine = changed.get(str(partner.get("id"))) or {}
    out = []
    for key in ("obligation_paise", "received_paise"):
        value = mine.get(key) if mine.get(key) is not None else partner.get(key)
        out.append(int(value) if value is not None else None)
    return out[0], out[1]


def summary(at_the_end: Sequence[Mapping]) -> list[dict]:
    """Field 9: partners, then designated partners resident in India and the others, for each kind of partner."""
    rows = []
    for key, label in CATEGORIES:
        mine = [p for p in at_the_end if category(p) == key]
        designated = [p for p in mine if p.get("designated")]
        resident = sum(1 for p in designated if p.get("resident_in_india") is True)
        rows.append({"key": key, "label": label, "partners": len(mine) - len(designated), "designated_resident": resident, "designated_others": len(designated) - resident,
                     "total": len(mine)})
    return rows


def certified_by(turnover_paise: Optional[int], obligation_paise: Optional[int]) -> dict:
    """Who certifies the return: rule 25(2). Read as it is written, turnover up to five crore OR contribution up to fifty lakh is enough for the designated partner's."""
    rule = ("Rule 25(2) of the LLP Rules 2009: where turnover is up to ₹5 crore in the year, or contribution is up to ₹50 lakh, a designated partner other than the one who signs certifies the "
            "return. In all other cases a company secretary in practice does.")
    small_turnover = None if turnover_paise is None else turnover_paise <= CERTIFICATE_TURNOVER_PAISE
    small_contribution = None if obligation_paise is None else obligation_paise <= CERTIFICATE_CONTRIBUTION_PAISE
    if small_turnover or small_contribution:
        return {"who": "designated_partner", "words": "A designated partner other than the one who signs.", "rule": rule}
    if small_turnover is None or small_contribution is None:
        return {"who": None, "words": "Not settled: it turns on the year's turnover and the contribution, and one of them is not recorded.", "rule": rule}
    return {"who": "company_secretary", "words": "A company secretary in practice.", "rule": rule}


def build(partners: Sequence[Mapping], *, start: date, end: date, turnover_paise: Optional[int], answers: Mapping, form_8_received_paise: Optional[int] = None) -> dict:
    """The return's figures in its own order, with what is missing named. `answers` is what the CA recorded for the year (penalties, compounding, the year's figures)."""
    changed = answers.get("partner_figures") or {}
    everybody, last = of_the_year(partners, start, end), on(partners, end)
    rows, gaps = [], []
    for p in everybody:
        agreed, received = figures(p, changed)
        rows.append({**p, "obligation_paise": agreed, "received_paise": received})
    by_id = {str(r.get("id")): r for r in rows}
    at_end = [by_id[str(p.get("id"))] for p in last if str(p.get("id")) in by_id]
    agreed = _total(at_end, "obligation_paise")
    received = _total(at_end, "received_paise")
    for label, key, total in (("agreed to contribute", "obligation_paise", agreed), ("has been received", "received_paise", received)):
        if at_end and total is None:
            gaps.append(f"What {label} is not recorded for {_names([p for p in at_end if p.get(key) is None])}.")
    if agreed is not None and received is not None and received > agreed:
        gaps.append(f"The contribution received ({rupee_text(received)}) is more than the partners agreed to contribute ({rupee_text(agreed)}). The portal refuses that.")
    if form_8_received_paise is not None and received is not None and form_8_received_paise != received:
        gaps.append(f"Form 8 of the same year says {rupee_text(form_8_received_paise)} was received and this says {rupee_text(received)}. MCA asks for the same figure on both.")
    gaps += _partner_gaps(everybody, at_end, end)
    designated = sum(1 for p in at_end if p.get("designated"))
    return {
        "partners": rows, "designated_count": designated, "partner_count": len(at_end), "obligation_paise": agreed, "received_paise": received, "summary": summary(at_end),
        "turnover_paise": turnover_paise, "turnover_above_five_crore": None if turnover_paise is None else turnover_paise > CERTIFICATE_TURNOVER_PAISE,
        "certified_by": certified_by(turnover_paise, agreed), "penalties": answers.get("penalties") or [], "compounding": answers.get("compounding") or [],
        "gaps": gaps, "form_version": FORM_VERSION,
    }


def _total(rows: Sequence[Mapping], key: str) -> Optional[int]:
    """The sum, or None where one of them is not recorded: a part is never shown as the whole."""
    return None if not rows or any(r.get(key) is None for r in rows) else sum(int(r[key]) for r in rows)


def _names(rows: Sequence[Mapping]) -> str:
    return ", ".join(str(r.get("name") or "a partner with no name") for r in rows)


def _partner_gaps(everybody: Sequence[Mapping], at_end: Sequence[Mapping], end: date) -> list[str]:
    if not everybody:
        return ["No partner is recorded for this year. Add the partners first."]
    out = []
    unknown = [p for p in everybody if p.get("resident_in_india") is None and not p.get("ceased_on")]
    if unknown:
        out.append(f"Whether each is resident in India (120 days or more in India in the year: section 7, Explanation) is not recorded for {_names(unknown)}.")
    unnumbered = [p for p in everybody if not p.get("identifier")]
    if unnumbered:
        out.append(f"No identification number is recorded for {_names(unnumbered)}.")
    undated = [p for p in everybody if not p.get("appointed_on")]
    if undated:
        out.append(f"The day of appointment is not recorded for {_names(undated)}.")
    designated = [p for p in at_end if p.get("designated")]
    resident = [p for p in designated if p.get("resident_in_india") is True]
    # LLP Act 2008 s.7(1): at least two designated partners who are individuals, one at least resident in India. A body corporate acts by its nominee (the proviso).
    if len(designated) < 2:
        out.append(f"On {day_text(end)} the record has {len(designated)} designated partner{'' if len(designated) == 1 else 's'}. Section 7(1) of the LLP Act asks for two at least.")
    elif not resident and not any(p.get("resident_in_india") is None for p in designated):
        out.append(f"On {day_text(end)} no designated partner is recorded as resident in India. Section 7(1) of the LLP Act asks for one at least.")
    return out
