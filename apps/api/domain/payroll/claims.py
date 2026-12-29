"""Money an employee spent and claims back, and a flexible benefit they draw against bills (POST-B-149, migration 987).

WHAT EACH KIND IS IN LAW (all read in the stored texts, 29-12-2026 IST)
    A claim is not one thing. `NATURES` is the ones a claim can be, each with the provision that decides its tax:
      * money spent on the employer's work: rule 3(7)(v) of the Income-tax Rules 1962 puts no value on expenses "paid for or reimbursed by such employer" where they
        "are incurred wholly and exclusively for official purposes", the employer keeps "complete details ... which may, inter alia, include the date of expenditure and
        the nature of expenditure" and "gives a certificate for such expenditure". Rule 15, Table IV, Sl. No. 5 with sub-rule (5)(b) of the 2026 Rules says the same.
        So a claim keeps its day, what it was for and its bill, and whoever approves it is told that approving gives that certificate;
      * an allowance section 10(14)(i) leaves out to the extent it was spent: rule 2BB(1)(a) to (f), and rule 280(1)(a) to (g) of the 2026 Rules. Under the new tax
        regime only travel and daily charges on tour or transfer and conveyance in the performance of duties stay out (rule 2BB as amended on 26-6-2020; rule 280(3));
      * a telephone: the proviso to rule 3(7)(ix), and Table IV, Sl. No. 9, leave out "expenses on telephones including a mobile phone actually incurred on behalf of
        the employee by the employer", under either regime;
      * anything else is a perquisite at what it cost the employer (rule 3(7)(v) and (ix)): taxed, and in the perquisites' column of the year's salary statement.

    Provident fund and ESI: section 2(88)(e) of the Code on Social Security leaves out "any sum paid to the employed person to defray special expenses entailed on him by
    the nature of his employment", which is what all but the last are. The last is proposed as wages, because the Code counts "all remuneration" and names no such benefit.
    The answers are kept as the CA saved them. Claims are paid in a month the Code governs, so there is no older answer to give.

A FLEXIBLE BENEFIT IS PAID ON CLAIMS, AND WHAT IS NOT CLAIMED IS PAID AS ORDINARY PAY
    A person has a yearly sum. They divide it among the client's flexible kinds and claim each against bills, up to what they put there. Nothing of it is in the monthly
    pay. What is left at the end of the year, or when they leave, is paid in the month the CA names: it was promised as remuneration and no bill shows it was spent, so
    it is wages for provident fund and ESI and it is taxed.

THE YEAR A CLAIM BELONGS TO is the year the money was spent in, for a limit and for a flexible benefit. The tax is the paying month's.

# Every amount is integer paise. Nothing here uses floating point.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Any, Iterable, Mapping, Optional

from core.ist_clock import ist_fy_label
from domain.day_text import day_text
from domain.money_sentence import rupee_text
from domain.payroll.contribution_rate import month_words
from domain.payroll.one_time_earnings import governed_by_code

FIRST_MONTH = "2025-11"
OLD_REGIME, NEW_REGIME = "old", "new"
BOTH, OLD_ONLY, NEITHER = "both", "old", "none"
_WIDER = {BOTH: 2, OLD_ONLY: 1, NEITHER: 0}
FREE_WORDS = {BOTH: "Not taxed under either regime", OLD_ONLY: "Not taxed under the old regime, taxed under the new", NEITHER: "Taxed"}


@dataclass(frozen=True)
class Nature:
    key: str
    label: str
    rule_1962: str
    rule_2026: str
    tax_free: str
    wages: bool = False
    note: str = ""


_ACTUAL = "to the extent it was actually spent"
_WAGES_NO = ("Section 2(88)(e) of the Code on Social Security leaves out \"any sum paid to the employed person to defray special expenses entailed on him by the nature of "
             "his employment\", so it is not wages for provident fund or ESI.")
_WAGES_YES = "Section 2(88) of the Code on Social Security counts \"all remuneration\" as wages and names no such benefit, so it is wages for provident fund and ESI."

NATURES: dict[str, Nature] = {n.key: n for n in (
    Nature("work", "Money spent on the employer's work", "Rule 3(7)(v)", "Rule 15, Table IV, Sl. No. 5", BOTH,
           note="Only where it was spent wholly and exclusively for official purposes, the employer keeps its date and nature, and certifies it. Approving a claim gives that "
                "certificate."),
    Nature("tour", "Travel on tour or on transfer", "Rule 2BB(1)(a)", "Rule 280(1)(a) and (b)", BOTH, note=f"Left out {_ACTUAL}. Packing and moving on a transfer count."),
    Nature("daily", "Daily charges while away on tour or transfer", "Rule 2BB(1)(b)", "Rule 280(1)(c)", BOTH, note=f"Left out {_ACTUAL}."),
    Nature("conveyance", "Conveyance in the performance of duties", "Rule 2BB(1)(c)", "Rule 280(1)(d)", BOTH,
           note=f"Left out {_ACTUAL}, and only where the employer gives no free conveyance. Travel between home and work is not this."),
    Nature("helper", "A helper engaged for the work", "Rule 2BB(1)(d)", "Rule 280(1)(e)", OLD_ONLY, note=f"Left out {_ACTUAL}, under the old tax regime only."),
    Nature("academic", "Academic, research and training pursuits", "Rule 2BB(1)(e)", "Rule 280(1)(f)", OLD_ONLY,
           note=f"In educational and research institutions. Left out {_ACTUAL}, under the old tax regime only."),
    Nature("uniform", "Buying or maintaining a uniform worn at work", "Rule 2BB(1)(f)", "Rule 280(1)(g)", OLD_ONLY, note=f"Left out {_ACTUAL}, under the old tax regime only."),
    Nature("telephone", "A telephone, including a mobile phone", "The proviso to rule 3(7)(ix)", "Rule 15, Table IV, Sl. No. 9", BOTH),
    Nature("other", "Anything else, such as a gym or a course", "Rule 3(7)(v) and (ix)", "Rule 15, Table IV, Sl. Nos. 5 and 9", NEITHER, wages=True,
           note="A perquisite at what it cost the employer, so it is taxed."),
)}


def for_the_screen() -> dict:
    return {"natures": [{"key": n.key, "label": n.label, "tax_free": n.tax_free, "tax_words": FREE_WORDS[n.tax_free], "pf_wages": n.wages, "esi_wages": n.wages,
                         "rule": f"{n.rule_1962} of the Income-tax Rules 1962; from April 2026, {n.rule_2026[0].lower()}{n.rule_2026[1:]} of the 2026 Rules. {n.note}".strip(),
                         "wages_rule": _WAGES_YES if n.wages else _WAGES_NO} for n in NATURES.values()],
            "tax_words": FREE_WORDS, "certificate": CERTIFICATE_ASKED, "unclaimed": UNCLAIMED_RULE}


CERTIFICATE_ASKED = ("Approving money spent on the employer's work certifies that it was spent wholly and exclusively for the performance of official duties. The rule leaves it out "
                     "of salary only with that certificate.")
CERTIFICATE = "Certified that the expenditure listed above was incurred wholly and exclusively for the performance of official duties."
UNCLAIMED_RULE = ("What is not claimed by the end of the year, or when somebody leaves, is paid in the month you name. It is wages for provident fund and ESI (section 2(88) of the Code "
                  "on Social Security: \"all remuneration\") and it is taxed.")

_NAME = re.compile(r"^[^\W_][\w &/().,'-]{1,59}$")


def kind_problems(values: Mapping, taken: Iterable[str]) -> list[str]:
    """Every problem with a kind somebody typed. `taken` is the names of the client's other kinds."""
    out, name = [], " ".join(str(values.get("name") or "").split())
    nature = NATURES.get(str(values.get("nature")))
    if not _NAME.match(name):
        out.append("Give it a name of 2 to 60 letters, digits and simple marks, starting with a letter or a digit. It is printed on the payslip.")
    elif name.lower() in {t.strip().lower() for t in taken}:
        out.append(f"There is already a kind called {name}.")
    if nature is None:
        out.append("Choose what it is.")
    elif _WIDER.get(str(values.get("tax_free")), 9) > _WIDER[nature.tax_free]:
        out.append(f"{nature.label} is {FREE_WORDS[nature.tax_free][0].lower()}{FREE_WORDS[nature.tax_free][1:]}, so it cannot be recorded as taxed less than that.")
    month, year = values.get("month_limit_paise"), values.get("year_limit_paise")
    if any(v is not None and v <= 0 for v in (month, year)):
        out.append("A limit is more than nothing. Leave it blank where there is none.")
    elif month and year and month > year:
        out.append("The limit for a month cannot be more than the limit for a year.")
    return out


# ── limits ──────────────────────────────────────────────────────────────

_COUNTED = ("asked", "approved")


def fy_of(day: date) -> str:
    return ist_fy_label(day)


def _counts(claim: Mapping) -> int:
    """What a claim takes out of a limit: what was approved of it, or all of it while nobody has decided."""
    if claim.get("status") not in _COUNTED:
        return 0
    return int(claim.get("approved_paise") or 0) if claim["status"] == "approved" else int(claim["amount_paise"])


def over_a_limit(kind: Mapping, *, spent_on: date, amount_paise: int, others: Iterable[Mapping], plan: Optional[Mapping]) -> Optional[str]:
    """Why this amount cannot be claimed or approved under the kind, or None. `others` are the person's other claims of the same kind."""
    day_of = [(date.fromisoformat(str(c["spent_on"])[:10]), _counts(c)) for c in others]
    fy, name = fy_of(spent_on), kind["name"]
    in_month = sum(v for d, v in day_of if (d.year, d.month) == (spent_on.year, spent_on.month))
    in_year = sum(v for d, v in day_of if fy_of(d) == fy)

    def said(limit: int, used: int, when: str) -> Optional[str]:
        if amount_paise <= limit - used:
            return None
        left = max(0, limit - used)
        return (f"{name} is limited to {rupee_text(limit)} {when}. {rupee_text(used)} of it is claimed already, so {rupee_text(left)} is left." if used
                else f"{name} is limited to {rupee_text(limit)} {when}.")

    if kind.get("is_flexible"):
        plan = plan or {}
        chosen = int((plan.get("choices") or {}).get(str(kind["id"])) or 0)
        if not chosen:
            return f"{name} comes out of the flexible benefit, and nothing of it is put under {name} for {fy}."
        if plan.get("payout_month"):
            return f"What was left of the flexible benefit for {fy} is already set to be paid in {month_words(str(plan['payout_month']))}, so no more can be claimed from it."
        found = said(chosen, in_year, f"by what is put under it for {fy}")
        if found:
            return found
    if kind.get("month_limit_paise"):
        found = said(int(kind["month_limit_paise"]), in_month, f"for {month_words(spent_on.isoformat()[:7])}")
        if found:
            return found
    return said(int(kind["year_limit_paise"]), in_year, f"for {fy}") if kind.get("year_limit_paise") else None


def claim_problem(*, spent_on: date, today: date, joined: Optional[date], amount_paise: int, what: str) -> Optional[str]:
    if amount_paise <= 0:
        return "The amount is more than nothing."
    if spent_on > today:
        return f"{day_text(spent_on)} has not come yet. A claim is for money already spent."
    if joined and spent_on < joined:
        return f"This person joined on {day_text(joined)}, after the money was spent."
    if not what.strip() or len(what.strip()) > 300:
        return "Say what it was for, in up to 300 characters. The rule asks for the nature of the expense."
    return None


# ── the flexible benefit ────────────────────────────────────────────────

def plan_problem(total_paise: int, choices: Mapping[str, int], kinds: Mapping[str, Mapping], claimed: Mapping[str, int]) -> Optional[str]:
    """Why a year's flexible benefit cannot be kept this way. `kinds` are the client's flexible kinds by id; `claimed` what each already has claimed or approved."""
    if total_paise <= 0:
        return "The flexible benefit for the year is more than nothing."
    for kind_id, amount in choices.items():
        kind = kinds.get(kind_id)
        if kind is None:
            return "One of the kinds chosen is not a flexible benefit of this client."
        if amount < 0:
            return f"{kind['name']}: an amount is not less than nothing."
        if kind.get("year_limit_paise") and amount > int(kind["year_limit_paise"]):
            return f"{kind['name']} is limited to {rupee_text(int(kind['year_limit_paise']))} for a year."
    for kind_id, used in claimed.items():
        if used > int(choices.get(kind_id) or 0):
            name = (kinds.get(kind_id) or {}).get("name") or "A kind"
            return f"{name}: {rupee_text(used)} is claimed already, so not less than that can be put under it."
    put = sum(choices.values())
    if put > total_paise:
        return f"{rupee_text(put)} is put under the kinds, which is more than the {rupee_text(total_paise)} of the year."
    return None


def unclaimed_paise(plan: Mapping, approved: Iterable[Mapping]) -> int:
    """What is left of the year's benefit once the approved claims are out of it. A claim still waiting is in what is left, and stops the payment being set."""
    return int(plan["total_paise"]) - sum(int(c.get("approved_paise") or 0) for c in approved)


# ── what a month pays ───────────────────────────────────────────────────

def _is_taxed(tax_free: str, regime: str) -> bool:
    return tax_free == NEITHER or (tax_free == OLD_ONLY and regime != OLD_REGIME)


def rows_of_a_month(claims: Iterable[Mapping], kinds: Mapping[str, Mapping], plans: Iterable[Mapping], regimes: Mapping[str, str]) -> list[dict[str, Any]]:
    """The one-time rows a month's run pays for approved claims, and for a flexible benefit nobody claimed. Shaped as `one_time_earnings.bundle` reads them.

    One line a claim, with the claim's id on it, so the payslip says what it paid and a release can tell whether anything was left out. The kind is `reimbursement` for
    what the Code leaves out as money spent for the job, and `other` for a benefit, which counts toward the one-half where the CA says it is not wages.
    """
    out: list[dict[str, Any]] = []
    for c in claims:
        kind = kinds[str(c["kind_id"])]
        taxed = _is_taxed(str(kind["tax_free"]), regimes.get(str(c["employee_id"])) or NEW_REGIME)
        out.append({"employee_id": str(c["employee_id"]), "claim_id": str(c["id"]), "kind": "other" if kind["nature"] == "other" else "reimbursement", "label": kind["name"],
                    "amount_paise": int(c["approved_paise"]), "pf_wages": bool(kind["pf_wages"]), "esi_wages": bool(kind["esi_wages"]), "taxable": taxed, "perquisite": taxed})
    for p in plans:
        out.append({"employee_id": str(p["employee_id"]), "claim_id": str(p["id"]), "kind": "other", "label": f"Flexible benefit not claimed, {p['financial_year']}",
                    "amount_paise": int(p["payout_paise"]), "pf_wages": True, "esi_wages": True, "taxable": True, "perquisite": False})
    return out


def left_out_of(slip: Mapping, rows: Iterable[Mapping], *, who: str, month: str) -> list[str]:
    """What a release says where a month's approved claims are not what its payslip pays: the run was made before one was approved, changed or cancelled."""
    on_it = {str(x["claim_id"]): int(x["amount_paise"]) for x in slip.get("one_time_lines") or () if x.get("claim_id")}
    due = {str(r["claim_id"]): int(r["amount_paise"]) for r in rows}
    if on_it == due:
        return []
    return [f"{who}: the claims approved for {month_words(month)} are {rupee_text(sum(due.values()))} and the payslip pays {rupee_text(sum(on_it.values()))}. Make the run again so that "
            "it pays what was approved."]


def perquisite_of(slip: Mapping) -> int:
    """The part of a slip's taxed one-time payments that is a perquisite and not salary, for the year's statement."""
    return sum(int(x.get("amount_paise") or 0) for x in slip.get("one_time_lines") or () if x.get("perquisite"))


def month_problem(month: str) -> Optional[str]:
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month):
        return "Choose the payroll month that pays it."
    return None if governed_by_code(month) else f"Claims are paid in {month_words(FIRST_MONTH)} or later."
