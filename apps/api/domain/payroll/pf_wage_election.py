"""PF contributed on ACTUAL wages above the ceiling, because the employer says it is.

WHAT THIS IS, AND THE ONE THING IT DOES NOT KNOW

    Paragraph 9(4) of the Employees' Provident Funds Scheme, 2026 (G.S.R. 525(E), read from the Gazette on 19-11-2026; it replaced para
    26(6) of the 1952 Scheme on 29-06-2026 and names no officer's allowance) lets an employee and the employer jointly opt in writing
    to contribute on wages ABOVE the wage ceiling (the notified ceiling, Rs 25,000 from 17-09-2026 and Rs 15,000 before, from
    domain/payroll/statutory.py — never restated here). Many employers do: 12%
    of the whole of basic, not 12% of Rs 15,000. `_compute_pf` always capped,
    and so did the ECR builder, so such an employer had a payroll that
    under-deducted, a ledger that under-accrued and a return that declared the
    wrong EPF wage, with no way to say otherwise.

    WHAT WAS READ AND WHAT WAS NOT. This module was written when egress was refused, from knowledge, against paragraph 26(6) of the
    1952 Scheme (replaced on 29-06-2026). On 19-11-2026 the Employees' Provident Funds Scheme, 2026 was read from the Gazette (G.S.R. 525(E)): paragraph 9(4)
    says "any employee and his employer may jointly opt in writing, to enrol such employee as a member or allow him to contribute on
    such wages exceeding wage ceiling limit and thereupon such employee shall be entitled to the benefits and be subject to the
    conditions of the Fund", the employer paying the administrative charges and complying with all statutory provisions, and it
    names no officer's allowance (the 1952 text required one). The pension scheme caps the employer's EPS wages at the notified
    ceiling (the Employees' Pension Scheme, 2026 para 4(1), first proviso to 4(2)) and the Employees' Deposit-Linked Insurance
    Scheme, 2026 makes the contribution "subject to the wage ceiling" (its para 5(1)), which is what keeps EPS and EDLI at the
    ceiling for an elected member. THE ADMINISTRATIVE CHARGE FOLLOWS THE WHOLE WAGE (POST-C-125, 25-12-2026): the proviso to para 9(4)
    has the employer pay the charges for such an employee, and EPFO's own answer (FAQs on the revamped ECR of 08-10-2025, question 18,
    stored) is that "administrative charges are linked to Wages and not Contributions. Hence, whenever, contribution is received on
    higher wages, administrative charges are payable at specified rates on such higher wages". So every figure this module moves is
    read and `VERIFIED` is True of them. What is in no document read is the FORM the joint option takes and whether EPFO's portal has
    to accept it first (`NOT_READ`), and the screen says so. The all-or-nothing shape is this product's own.

    THE SECOND ROUTE, WHICH THIS IS NOT. Para 19 of the 2026 Scheme lets an EMPLOYEE contribute on wages above the ceiling on their own,
    "at statutory rate or at any rate in excess of statutory rate"; the employer "shall be under no obligation to match" (19(2)), pays
    additional administrative charges on those wages (19(3)), and either may reduce or stop it "at any time" (19(4)). It needs no joint
    option. Ticking this election for such an employee would charge the employer twelve per cent they do not owe, so the screen names
    it and it is not modelled (POST-A-806).

    So the product records THE EMPLOYER'S ASSERTION and does nothing cleverer:
    a boolean, an optional date from which it applies, and an optional
    reference to wherever the request is kept. It never infers an election —
    not from wages above the ceiling, not from an earlier month's contribution,
    not from anything on the employee — because an election inferred is a
    deduction nobody agreed to made out of somebody's pay, and an election
    missed is a contribution on the ceiling, which is the position of the law
    until somebody says otherwise.

PER EMPLOYEE, NOT PER ESTABLISHMENT OR PER CLIENT

    The request is JOINT: it is the employee's as much as the employer's, and
    EPFO treats contribution above the ceiling as a fact about the MEMBER. An
    establishment-wide switch would silently decide for every employee,
    including the ones who never asked and the ones hired next year. So the
    columns are on `payroll_employees` and nothing generalises them.

THREE STATES, AND THE THIRD IS THE ABSENCE OF A VALUE

    `pf_on_actual_wages` is NULL (never recorded — the statutory default, the
    ceiling), TRUE (elected) or FALSE (an election was recorded and has been
    withdrawn). NULL and FALSE compute identically; they differ because "nobody
    said" and "somebody withdrew it" are different facts to read back, the
    `vendors.msme_status` and `fixed_assets.rule_43_use` discipline. There is no
    default on the column and no backfill, so every employee that exists today
    is NULL and computes exactly what it computed before.

WHAT CHANGES FOR AN ELECTED MEMBER, AND WHAT DELIBERATELY DOES NOT

    Moves, because they follow the EPF wage:
      * the employee's 12% and the employer's 12% — on the whole PF wage;
      * the employer's EPF half, which absorbs everything above the pension
        diversion;
      * the EPF administrative charge, whose base follows the EPF wage (para
        9(4)'s proviso; EPFO's FAQs of 08-10-2025, question 18);
      * the ECR's EPF wage column.

    Does NOT move:
      * EPS wages and the EPS contribution — the pension scheme caps the employer's share at the notified wage ceiling whatever the
        election, so the diversion is 8.33% of the ceiling (Rs 1,250 at Rs 15,000, Rs 2,083 at Rs 25,000);
      * EDLI wages and the EDLI contribution — the insurance scheme's ceiling, which is the notified wage ceiling too;
      * the wage BASE itself. The uncapped figure is the SAME base the capped
        path takes — Basic + DA before 21-11-2025, the Code on Social Security
        s.2(88) aggregate after it (domain/payroll/wage_base.py) — so the
        pre-commencement branch keeps its own figure.
      * rounding. Contributions round exactly as `_compute_pf` always rounded
        them; this module touches no rounding.
      * ESI. Deliberately untouched, as CLAUDE.md records.

NOT MODELLED, AND NAMED RATHER THAN GUESSED  (see NOT_MODELLED)

    The higher-pension option under para 11(3) of the 1995 Pension Scheme (replaced on 29-06-2026) and the Supreme Court's 2022
    judgment is a different thing — a joint option exercised with EPFO, with its own validation and its own contribution — and is
    REFUSED here. Its 2026 counterpart is para 4(2), second proviso, of the Employees' Pension Scheme 2026 (stored, read
    15-12-2026): for a member who exercised that joint option and is found eligible, the employer contributes nine and forty-nine
    hundredths per cent on wages above Rs 15,000. EPS wages stay at the ceiling for every member here.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Nothing here transmits anything.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Optional

from domain.payroll import wage_base

#: A claim about PROVENANCE, not confidence, and about the FIGURES this module moves: the paragraph that allows the election, the wage the
#: administrative charge is raised on and the ceiling that holds EPS and EDLI are each read from a stored text (module docstring).
VERIFIED = True

#: What no document read says, so the screen says it is not known here.
NOT_READ = "what form the joint option takes, and whether EPFO's portal has to accept it before the higher contribution is paid"

PARA = "Employees' Provident Funds Scheme, 2026, para 9(4)"

# The three columns, named once. models/payroll.py, the router and the ECR guard
# all read these, so a rename is one edit and a typo is an import error.
ELECTION = "pf_on_actual_wages"
EFFECTIVE_FROM = "pf_on_actual_wages_from"
REFERENCE = "pf_on_actual_wages_reference"
DETAIL_KEYS = (EFFECTIVE_FROM, REFERENCE)
ALL_KEYS = (ELECTION, EFFECTIVE_FROM, REFERENCE)

REFERENCE_MAX_CHARS = 200

#: Before the Scheme itself (framed 1952) is not a date anybody elected anything.
#: It refuses the absurd year ("1926" for "2026") and nothing else: a past date
#: that is merely early reads as "applies to every month", which is what no date
#: means, so it cannot harm.
EARLIEST_EFFECTIVE_FROM = date(1952, 1, 1)

#: The sentence the employee form shows. It is held HERE and pinned into the
#: component from the Python side (tests/test_pf_on_actual_wages_...), because a
#: guard written in apps/web would assert the screen against a copy of itself.
#: No apostrophes and no markup, so the source can carry it character for
#: character.
SCREEN_NOTICE = (
    "This records a statement by the employer that the employee and the "
    "employer have jointly opted in writing to contribute on wages above the "
    "wage ceiling (paragraph 9(4) of the Employees' Provident Funds Scheme, "
    "2026). The employer then pays 12% and the administrative charge on the "
    "whole wage. This product does not check that the option exists, and does "
    "not know what form it takes or whether EPFO has to accept it first: that "
    "is for the employer to establish. Pension (EPS) wages, EDLI wages and the "
    "EDLI limit stay at the ceiling. Do not tick this for an employee who "
    "contributes more on their own while the employer does not match it "
    "(paragraph 19 of the 2026 Scheme): that, and the higher-pension option under the Pension "
    "Scheme, are not modelled."
)

#: What the product does not do about this, each a refusal with its reason.
NOT_MODELLED: tuple[str, ...] = (
    "The higher-pension option under the Employees' Pension Scheme (para 11(3) "
    "of the 1995 scheme, replaced on 29-06-2026, as the Supreme Court read it "
    "in 2022; para 4(2), second proviso, of the 2026 scheme, which gives such a "
    "member an employer contribution of 9.49% on wages above Rs 15,000) is a "
    "different joint option exercised with EPFO, with its own validation. EPS "
    "wages stay at the ceiling for every member, elected or not.",
    "An employee's own additional contribution on wages above the ceiling, "
    "which the employer need not match (paragraph 19 of the 2026 scheme): it "
    "needs no joint option, may be at more than 12%, may be reduced or stopped "
    "at any time, and the employer owes additional administrative charges on "
    "those wages.",
    "Contribution on an amount the employer picks between the ceiling and "
    "actual wages. The election here is all or nothing: the whole PF wage.",
    "The form of the joint option, and whether the portal asks for an "
    "officer's allowance or any document. Paragraph 9(4) of the 2026 scheme "
    "asks only that it be in writing (the 1952 text required an allowance); "
    "what the portal requires is in no document read.",
    "The joint request as a document. Only the employer's assertion, an "
    "optional date and an optional reference are held; nothing is uploaded, "
    "checked or sent to EPFO.",
)

#: Beside the ECR, once per file that carries an elected member.
ECR_WARNING = (
    "{n} member(s) in this file are declared on actual wages above the ceiling "
    "because the employer recorded an election to contribute on them. Their EPS "
    "wages and EDLI wages stay at the ceiling. Whether EPFO accepts "
    "contribution above the ceiling for them is not checked here: the employer "
    "must hold the joint option in writing (paragraph 9(4) of the Employees' "
    "Provident Funds Scheme, 2026)."
)


# ── Reading a recorded election ──────────────────────────────────────────────

def state_of(election) -> str:
    """'unrecorded' (NULL), 'elected' (true) or 'withdrawn' (false).

    Strictly `is True` / `is False`: PostgREST returns a JSON boolean, and a
    truthy string or a 1 from a fixture is not an election. The two non-elected
    states compute identically — see the module docstring for why they stay two.
    """
    if election is True:
        return "elected"
    if election is False:
        return "withdrawn"
    return "unrecorded"


def _as_date(value) -> Optional[date]:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str) and value.strip():
        try:
            return date.fromisoformat(value.strip()[:10])
        except ValueError:
            # Not a date. A DATE or timestamp column always reads back as ISO text, so a stored one never lands here: this is an absent value or text
            # that was never a date, and None says there is none.
            return None
    return None


def applies(emp: dict, *, fy_label: Optional[str], month: Optional[int]) -> bool:
    """Whether PF is contributed on ACTUAL wages for this employee in this month.

    All three must hold, and each is the safe direction when it fails — the
    ceiling, which is the position of the law until an election is made:

      * PF applies to the employee at all;
      * the election is recorded as TRUE (NULL and FALSE are both the ceiling);
      * the month is on or after the date the election takes effect. A month is
        paid as ONE thing, so it is tested on its END — a request dated the
        15th governs that month's whole wage, which is how
        `wage_base.rule_in_force` treats the month the Codes commenced in. A
        month ending before the date is capped, so a draft for an earlier month
        recomputed after the election was recorded does not reach back before
        the request.

    No date recorded means every month. That is the employer's own statement
    with nothing narrower in it, and the screen says so.

    A date that is recorded and cannot be read, or a month this cannot place,
    is NOT guessed into an election: it answers False (the ceiling).
    """
    if not emp.get("pf_applicable"):
        return False
    if emp.get(ELECTION) is not True:
        return False
    raw = emp.get(EFFECTIVE_FROM)
    if raw in (None, ""):
        return True
    start = _as_date(raw)
    if start is None:
        return False
    end = wage_base.month_end(fy_label, month)
    if end is None:
        return False
    return end >= start


# ── Cleaning what a person typed ─────────────────────────────────────────────

def clean_effective_from(raw) -> Optional[str]:
    """An ISO date, or None for blank. Raises ValueError with a sentence."""
    if raw is None:
        return None
    if isinstance(raw, (date, datetime)):
        value = _as_date(raw)
    else:
        text = str(raw).strip()
        if not text:
            return None
        try:
            value = date.fromisoformat(text)
        except ValueError:
            raise ValueError(
                "The date the election takes effect must be a date written "
                "YYYY-MM-DD.") from None
    if value is None or value < EARLIEST_EFFECTIVE_FROM:
        raise ValueError(
            "The date the election takes effect is not a plausible date for "
            "an election under the Employees' Provident Funds Scheme. Check "
            "the year.")
    return value.isoformat()


def clean_reference(raw) -> Optional[str]:
    """The employer's own reference for the joint request, or None for blank.

    Free text kept as typed (collapsed whitespace, no control characters): it is
    the employer's words about a document that may only exist on paper — the
    `proof_reference` discipline. Not a URL, not an upload.
    """
    if raw is None:
        return None
    text = " ".join("".join(
        ch if ch.isprintable() else " " for ch in str(raw)).split())
    if not text:
        return None
    if len(text) > REFERENCE_MAX_CHARS:
        raise ValueError(
            f"The reference for the joint request may be at most "
            f"{REFERENCE_MAX_CHARS} characters.")
    return text


# ── Consistency: one rule, asked at every door ───────────────────────────────

def problems(*, pf_applicable: Optional[bool], election, effective_from,
             reference) -> list[str]:
    """What is wrong with this COMPLETE election state, in sentences.

    Asked of the whole state at create, and of the stored row merged with the
    request at PATCH, so a validator is never only at one door. The database
    holds the same two rules as CHECK constraints (migration 477) as the last
    line for a write that skipped the API.
    """
    out: list[str] = []
    if election is True and pf_applicable is False:
        out.append(
            "PF is not applicable to this employee, so an election to "
            "contribute on actual wages above the ceiling has nothing to apply "
            "to. Switch PF on, or withdraw the election.")
    if election is not True and (effective_from or reference):
        out.append(
            "A date or a reference was given for an election that is not "
            "recorded as made. Record the election, or leave both blank.")
    return out


@dataclass(frozen=True)
class UpdatePlan:
    """What a PATCH must also write, and what is wrong with it."""
    changes: dict
    problems: list[str]


def needs_stored_row(patch: dict) -> bool:
    """Whether a PATCH can conflict with what is stored, so the row is read.

    An election key always can; `pf_applicable` only when it is being switched
    OFF (switching it on cannot contradict an election, because the database
    refuses an election beside PF off). Asked so a PATCH that touches neither
    never reads, or names, the new columns.
    """
    if any(k in patch for k in ALL_KEYS):
        return True
    return patch.get("pf_applicable") is False


def plan_update(stored: dict, patch: dict) -> UpdatePlan:
    """Resolve a PATCH against the row it lands on.

    `patch` is the request with Nones dropped (`exclude_none`), which is why a
    blank date or reference arrives as "" and means CLEAR — PATCH cannot send a
    null. Withdrawing the election (false) clears the date and the reference
    with it, because the database holds them only beside an election that is
    true; the old values are in the edit log the router writes.
    """
    if not needs_stored_row(patch):
        return UpdatePlan({}, [])
    changes: dict = {}
    for key in DETAIL_KEYS:
        if key in patch:
            changes[key] = patch[key] or None
    if patch.get(ELECTION) is False:
        for key in DETAIL_KEYS:
            if not patch.get(key):
                changes[key] = None
    merged_from = changes[EFFECTIVE_FROM] if EFFECTIVE_FROM in changes \
        else stored.get(EFFECTIVE_FROM)
    merged_reference = changes[REFERENCE] if REFERENCE in changes \
        else stored.get(REFERENCE)
    return UpdatePlan(
        changes,
        problems(
            pf_applicable=patch.get("pf_applicable", stored.get("pf_applicable")),
            election=patch.get(ELECTION, stored.get(ELECTION)),
            effective_from=merged_from,
            reference=merged_reference,
        ),
    )
