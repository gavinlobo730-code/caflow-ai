"""THE FIRM-WIDE RISK REGISTER, AND WHY IT IS HERE RATHER THAN IN THE BROWSER.

`apps/web/app/risks/page.tsx` derived nine kinds of statutory risk in 856 lines
of TypeScript, from six PostgREST reads, and the register it built is the one
screen a partner opens to decide what the practice does next. Every part of
that was business logic in the frontend, which this repository's first code
rule forbids — and it was not an abstract violation:

  * **A STATUTORY FIGURE WAS STATED THAT NOTHING HERE CAN ESTABLISH.** The
    FD-maturity row advised *"TDS applicable u/s 194A if interest > ₹40,000"* —
    a literal typed into TypeScript, and wrong twice over. §194A(3)(i) sets a
    DIFFERENT limit for interest paid by a banking company from the section's
    general one, and a further one again for a senior citizen; the Finance Act
    2025 moved the bank limb. `domain/tds/section_rates` holds **one** figure
    for §194A and its own docstring says which limb that is — *"₹10,000 is the
    'any other payer' threshold"* — so the registry cannot supply the bank
    limb either. The section is NAMED here and no figure is quoted, which is
    this product's standing discipline for a statutory number it does not hold.

    ⚠️ **The first draft of this module quoted the registry's ₹10,000 as though
    it were the bank limb**, having misread 1000000 paise as ₹1,00,000. It is
    ₹10,000. The mistake is recorded because it is the third miscount of an
    Indian figure in this run, and because a wrong threshold on a screen a CA
    acts from is exactly what this module exists to stop.
  * **THE ADVANCE-TAX DATES WERE FOUR HARDCODED STRINGS** (`${year}-06-15` and
    so on) against `compliance_engine.advance_tax_due_dates`, which CLAUDE.md
    names as the single source for every due date in this product. A CBDT
    extension would move one and not the other.
  * **`rbac()` NEVER RAN**, and neither did `core.authz`'s assignment scope. The
    six reads were the browser's own, so an Executive who cannot see a client
    still read that client's compliance calendar, loans and fixed deposits.

**THIS MODULE DECIDES; IT DOES NOT FETCH.** Every function takes rows somebody
else read, so the rule can be tested without a database and so the service can
page, scope and bound the reads in one place.

── WHAT IS NOT MERGED INTO `domain/risk_engine` ────────────────────────────

`domain/risk_engine.py` derives a risk from an overdue compliance RECORD. This module derives from the compliance CALENDAR, the client
master, the DSC register, loans and fixed deposits. They are different
populations answering the same question, and folding one into the other would
make a caller unable to say which it asked for. `GET /api/risks/register` is a
separate endpoint beside `GET /api/risks` for the same reason.

── THE SEVERITY LADDER IS A JUDGEMENT AND IT IS WRITTEN DOWN ──────────────

An overdue filing is `high` past thirty days, `medium` from fifteen, `low`
below. That is a practice convention rather than a statutory rule — no section
grades lateness — so it is NAMED as one (`OVERDUE_LADDER`) rather than left as
two magic numbers, and the sentence saying it is a convention travels on the
answer. Everything else carries a fixed severity whose reason is in its own
builder.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Iterable, Optional

from core.ist_clock import ist_today
from domain.compliance_names import name_of
from domain.gst.gstin import problem_with as gstin_problem
from domain.notices import STILL_OPEN as NOTICE_STILL_OPEN, label as notice_label

# ── Vocabulary ─────────────────────────────────────────────────────────────

# The quarterly TDS statements, scored under §200A rather than as ordinary
# overdue filings. ONE list, read twice — once to hold these OUT of the general
# bucket and once to select them INTO the TDS one — because two copies is how
# 27Q lands in the wrong bucket instead of failing visibly.
#
# 27Q is the payments-to-non-residents statement (Rule 31A(1)(b)(i)); §200A's
# late-filing fee does not care which form it is, so it belongs with the other
# two. **27EQ is deliberately absent**: it is TCS under §206C, which
# `domain/tds/section_rates` records as reference data this product does not
# implement, so nothing here generates one to be late with.
TDS_STATEMENT_TYPES: tuple[str, ...] = ("TDS24Q", "TDS26Q", "TDS27Q")
#: The calendar's workflow words that owe nothing whatever the date: filed, and not applicable (an obligation the CA has recorded as not owed to
#: this client). The same pair the browser's rule settles on (`apps/web/lib/compliance/overdue.SETTLED_FILING_STATUSES`); this register used to
#: skip only "filed", so a not-applicable obligation with a past date was listed as an overdue filing (POST-A-280).
SETTLED_FILING_STATUSES: frozenset[str] = frozenset({"filed", "na"})

# A practice convention, not a statutory grading. See the module docstring.
OVERDUE_LADDER_HIGH_DAYS = 30
OVERDUE_LADDER_MEDIUM_DAYS = 15
OVERDUE_LADDER_NOTE = (
    "How lateness is graded is a practice convention: no section grades a "
    f"delay. Over {OVERDUE_LADDER_HIGH_DAYS} days is treated as high and "
    f"{OVERDUE_LADDER_MEDIUM_DAYS} days or more as medium."
)

# A client with no compliance entry inside this window is reported as inactive.
# Also a convention, and it is REPORTED rather than acted on: the CA decides
# whether the engagement ended or the calendar was never filled in.
INACTIVE_AFTER_DAYS = 90

# CBDT does not set a renewal window; sixty days is the practice's own notice
# period, long enough to order a new token and have it delivered.
DSC_NOTICE_DAYS = 60
DSC_URGENT_DAYS = 15

# A maturing deposit is worth raising while there is still time to advise on
# renewal or withdrawal.
FD_NOTICE_DAYS = 30

# A government notice a model read from an upload and no CA has checked (POST-A-052). The response date on it is the MODEL'S
# reading, so it is graded from that date with the ladder below, and a notice whose date could not be read is graded as
# urgent as one due this week: nobody can rule urgency out, and checking it costs a minute. How urgent a response is
# is set by the notice itself, not by a section, so this ladder is a practice convention and the register says so.
NOTICE_URGENT_DAYS = 7
NOTICE_SOON_DAYS = 30
NOTICE_LADDER_NOTE = (
    "A notice waiting for a CA's check is graded from the response date a model read from it: critical when that date has "
    f"passed or is within {NOTICE_URGENT_DAYS} days, high within {NOTICE_SOON_DAYS} days, medium after that, and high when no "
    "date could be read. That is a practice convention, and the date itself may be wrong, which is what the check is for."
)

SEVERITIES = ("critical", "high", "medium", "low")


@dataclass(frozen=True)
class RiskRow:
    """One line of the register. `client_id` is empty for a firm-level risk —
    a DSC is held by a PERSON and registered to the firm, and `dsc_records`
    carries no client_id, so there is no client to attribute one to."""

    client_id: str
    client_name: str
    risk_type: str
    description: str
    severity: str
    action: str
    days_overdue: Optional[int] = None
    amount_paise: Optional[int] = None
    on_date: Optional[str] = None
    #: The particulars this KIND of risk is read by, in the order they should be
    #: shown — "Filing Type" for an overdue return, "DSC Holder" for a
    #: certificate, "Lender" and "Loan Type" for a loan.
    #:
    #: THE SERVER DECIDES THE COLUMNS AND THE BROWSER RENDERS WHATEVER ARRIVES.
    #: The screen this replaced held nine hand-written tables, one per kind,
    #: each naming its own columns — so every particular was a fact about the
    #: risk that only the browser knew, and adding a kind meant writing a tenth
    #: table. One generic renderer over this map means the browser holds no
    #: per-kind knowledge at all, which is the whole point of moving the
    #: derivation. A dict preserves insertion order, which is the display order.
    particulars: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        assert self.severity in SEVERITIES, f"unknown severity {self.severity!r}"


@dataclass
class RiskRegister:
    rows: list[RiskRow] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)

    @property
    def counts(self) -> dict[str, int]:
        out = {s: 0 for s in SEVERITIES}
        for r in self.rows:
            out[r.severity] += 1
        out["total"] = len(self.rows)
        return out


# ── Helpers ────────────────────────────────────────────────────────────────

def _day(d: Optional[date]) -> str:
    """A day as a screen writes it: 07 May 2025. The register's own `on_date` stays the ISO day, which is what a list sorts on."""
    return d.strftime("%d %b %Y") if d else "a day not read"


def _as_date(value: Any) -> Optional[date]:
    """A date column may come back as a date or as an ISO string, and a
    TIMESTAMPTZ string carries a time. Only the first ten characters are the
    calendar day, and the caller has already decided which day it wants."""
    if isinstance(value, date):
        return value
    if isinstance(value, str) and len(value) >= 10:
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            # Not a date. A DATE or timestamp column always reads back as ISO text, so a stored one never lands here: this is an absent value or text
            # that was never a date, and None says there is none.
            return None
    return None


def overdue_severity(days: int) -> str:
    if days > OVERDUE_LADDER_HIGH_DAYS:
        return "high"
    if days >= OVERDUE_LADDER_MEDIUM_DAYS:
        return "medium"
    return "low"


def _name(client_map: dict[str, str], client_id: str) -> str:
    return client_map.get(client_id) or "Unknown client"


# ── The nine derivations ───────────────────────────────────────────────────

#: The advance-tax obligation the calendar records. One spelling, read by the register's service and by the held-out rule below.
ADVANCE_TAX_TYPE = "ADVANCE_TAX"


def overdue_filings(
    calendar: Iterable[dict],
    client_map: dict[str, str],
    *,
    as_at: date,
    covered_by_advance_tax_default: frozenset[str] = frozenset(),
) -> list[RiskRow]:
    """A compliance obligation past its due date and not filed.

    The TDS statements are held out and scored by `tds_defaults` below, under a
    different section and at a fixed severity.

    AN UNFILED ADVANCE-TAX INSTALMENT IS ONE ROW, NOT TWO (POST-A-208). The register used to list it twice: here, as an Overdue Filing whose
    action reads 'CGST Act §47 for a GST return', and again as an Advance Tax Default (`advance_tax_defaults`), which names §208's instalment and
    §234C and is the statute that applies. The default row stays and this one is held out, exactly as a TDS statement is held out for
    `tds_defaults`. `covered_by_advance_tax_default` is the `client|due date` of every default row emitted; an advance-tax entry whose
    date is NOT one of them (a date the engine does not derive for the year) is no default row's, so it is still listed here and an
    instalment is never dropped from the register without being listed under the other name."""
    rows: list[RiskRow] = []
    for entry in calendar:
        if (entry.get("filing_status") or "") in SETTLED_FILING_STATUSES:
            continue
        if (entry.get("compliance_type") or "") in TDS_STATEMENT_TYPES:
            continue
        if ((entry.get("compliance_type") or "") == ADVANCE_TAX_TYPE
                and f"{entry.get('client_id') or ''}|{str(entry.get('due_date') or '')[:10]}" in covered_by_advance_tax_default):
            continue
        due = _as_date(entry.get("due_date"))
        if due is None or due >= as_at:
            continue
        days = (as_at - due).days
        kind = name_of(entry.get("compliance_type")) or "Filing"
        rows.append(RiskRow(
            client_id=entry.get("client_id") or "",
            client_name=_name(client_map, entry.get("client_id") or ""),
            risk_type="Overdue Filing",
            description=f"{kind} overdue by {days} days (due {_day(due)})",
            severity=overdue_severity(days),
            action="File and pay the late fee. CGST Act §47 for a GST return; "
                   "the fee and interest depend on which return it is.",
            days_overdue=days,
            on_date=due.isoformat(),
            particulars={
                "Filing Type": str(kind),
                "Due Date": _day(due),
                "Days Overdue": str(days),
            },
        ))
    return sorted(rows, key=lambda r: -(r.days_overdue or 0))


def tds_defaults(
    calendar: Iterable[dict],
    client_map: dict[str, str],
    *,
    as_at: date,
) -> list[RiskRow]:
    """A quarterly TDS statement past its due date.

    ALWAYS HIGH, and not on the ordinary ladder: §234E charges ₹200 a DAY from
    the due date, capped at the statement's own tax, and it is payable BEFORE
    the statement can be delivered (§234E(3)). A one-day-late statement is
    already a real exposure, so grading it `low` would be wrong."""
    rows: list[RiskRow] = []
    for entry in calendar:
        if (entry.get("compliance_type") or "") not in TDS_STATEMENT_TYPES:
            continue
        if (entry.get("filing_status") or "") in SETTLED_FILING_STATUSES:
            continue
        due = _as_date(entry.get("due_date"))
        if due is None or due >= as_at:
            continue
        days = (as_at - due).days
        rows.append(RiskRow(
            client_id=entry.get("client_id") or "",
            client_name=_name(client_map, entry.get("client_id") or ""),
            risk_type="TDS Default",
            description=f"{name_of(entry.get('compliance_type'))} overdue by {days} days",
            severity="high",
            action="File the statement. §234E charges ₹200 a day from the due "
                   "date, capped at the statement's own tax and payable before "
                   "it can be delivered; §201(1A) interest runs separately on "
                   "any tax deducted and not deposited.",
            days_overdue=days,
            on_date=due.isoformat(),
            particulars={
                "Return Type": name_of(entry.get("compliance_type")),
                "Due Date": _day(due),
                "Days Overdue": str(days),
            },
        ))
    return sorted(rows, key=lambda r: -(r.days_overdue or 0))


def invalid_gstins(clients: Iterable[dict]) -> list[RiskRow]:
    """A client GSTIN this product's own authority refuses.

    THIS IS THE ROW THE WHOLE SECTION EXISTS FOR, and in the browser it was
    decided by a bare shape regex, which accepts every transposition inside the
    PAN — the commonest wrong GSTIN, and the only kind a CA needs a screen to
    find. `domain/gst/gstin.problem_with` tests the state code and the check
    digit, and names the character to look at."""
    rows: list[RiskRow] = []
    for client in clients:
        gstin = (client.get("gstin") or "").strip()
        if not gstin:
            continue  # unregistered is not wrong
        problem = gstin_problem(gstin)
        if not problem:
            continue
        rows.append(RiskRow(
            client_id=client.get("id") or "",
            client_name=client.get("client_name") or "Unknown client",
            risk_type="GSTIN Mismatch",
            description=f"GSTIN {gstin} is invalid: {problem}",
            severity="medium",
            action="Verify the GSTIN on the GST portal and correct the client "
                   "record. CGST Act §16(2)(aa) sends the recipient's credit to "
                   "whoever the GSTIN names.",
            particulars={"GSTIN": gstin, "Issue": problem},
        ))
    return rows


def notices_awaiting_review(
    notices: Iterable[dict],
    client_map: dict[str, str],
    *,
    as_at: date,
) -> list[RiskRow]:
    """A government notice staged from an upload that no CA has approved yet.

    Staging creates ONE `government_notices` row with `ca_approved = false` and, on purpose, no task, timeline event or
    alert (ai-16: a model's reading may not put work in front of other people). Until a CA approves it, nothing else in the
    product mentions it, and a notice has a response date. This row is what makes a staged notice visible firm-wide. It
    asks nothing of the model: it reports that a reading is waiting, grades it from the date on that reading, and says
    the date is a reading. A notice a CA has since closed or answered, or has approved, is not a risk.

    An absent date is NOT a distant one: it is graded `high` and its particulars say "not read"."""
    rows: list[RiskRow] = []
    for n in notices:
        if n.get("ca_approved") is True:
            continue
        if (n.get("status") or "open") not in NOTICE_STILL_OPEN:
            continue
        due = _as_date(n.get("response_due_date"))
        issued = _as_date(n.get("issue_date"))
        reference = (n.get("reference_no") or "").strip()
        authority = (n.get("authority") or "").strip() or "an unnamed authority"
        days_left = (due - as_at).days if due else None
        if days_left is None:
            severity, timing = "high", "No response date could be read from it."
        elif days_left < 0:
            severity = "critical"
            timing = f"The response date read from it, {_day(due)}, passed {-days_left} day(s) ago."
        elif days_left <= NOTICE_URGENT_DAYS:
            severity, timing = "critical", f"The response date read from it is {_day(due)} ({days_left} day(s) away)."
        elif days_left <= NOTICE_SOON_DAYS:
            severity, timing = "high", f"The response date read from it is {_day(due)} ({days_left} days away)."
        else:
            severity, timing = "medium", f"The response date read from it is {_day(due)} ({days_left} days away)."
        cid = n.get("client_id") or ""
        rows.append(RiskRow(
            client_id=cid,
            client_name=_name(client_map, cid),
            risk_type="Notice Awaiting Review",
            description=(f"{notice_label(n)} from {authority}{' (ref ' + reference + ')' if reference else ''} was read from "
                         f"an upload and no CA has checked it. {timing}"),
            severity=severity,
            action=("Check the details against the notice itself, then approve it: approving creates the response task and "
                    "tells the partners. The dates were read by a model and may be wrong."),
            days_overdue=(-days_left if days_left is not None and days_left < 0 else None),
            on_date=due.isoformat() if due else None,
            particulars={
                "Authority": authority,
                "Reference": reference or "not read",
                "Issued": _day(issued) if issued else "not read",
                "Response Due": _day(due) if due else "not read",
            },
        ))
    return sorted(rows, key=lambda r: (r.on_date is None, r.on_date or ""))


def missing_pans(clients: Iterable[dict]) -> list[RiskRow]:
    return [
        RiskRow(
            client_id=c.get("id") or "",
            client_name=c.get("client_name") or "Unknown client",
            risk_type="Missing PAN",
            description="No PAN on record for this client",
            severity="medium",
            action="Obtain the PAN. IT Act §139A — it is required to file a "
                   "return, and §206AA charges a higher rate where a deductee "
                   "has not furnished one.",
            particulars={"Client": c.get("client_name") or "Unknown client"},
        )
        for c in clients
        if not (c.get("pan") or "").strip()
    ]


def inactive_clients(
    clients: Iterable[dict],
    client_ids_with_recent_entries: set[str],
) -> list[RiskRow]:
    """A client the compliance calendar has said nothing about for ninety days.

    REPORTED, NEVER ACTED ON, and the description says which two things it
    cannot tell apart: an engagement that ended and a calendar nobody filled
    in look identical from here."""
    return [
        RiskRow(
            client_id=c.get("id") or "",
            client_name=c.get("client_name") or "Unknown client",
            risk_type="Inactive Client",
            description=f"No compliance entry in the last {INACTIVE_AFTER_DAYS} days",
            severity="low",
            action="Confirm whether the engagement is live. An ended engagement "
                   "and an unfilled calendar look the same from here.",
            particulars={"Days Inactive": f"{INACTIVE_AFTER_DAYS}+"},
        )
        for c in clients
        if (c.get("id") or "") not in client_ids_with_recent_entries
    ]


def advance_tax_defaults(
    clients_tracked: Iterable[dict],
    installments: Iterable[dict],
    filed_keys: set[str],
    client_map: dict[str, str],
    *,
    as_at: date,
) -> list[RiskRow]:
    """A §208 instalment past its date with nothing recorded as filed.

    THE DATES ARE `compliance_engine.advance_tax_due_dates`, NOT FOUR LITERALS.
    CLAUDE.md makes that module the single source for every due date in this
    product precisely so a CBDT extension moves one thing.

    Only clients the calendar ALREADY TRACKS for advance tax are considered: a
    client with no advance-tax obligation recorded has no instalment to miss,
    and inventing one for every client would bury the real ones."""
    rows: list[RiskRow] = []
    for client in clients_tracked:
        cid = client.get("id") or ""
        for inst in installments:
            due = _as_date(inst.get("due_date"))
            if due is None or due >= as_at:
                continue
            if f"{cid}|{due.isoformat()}" in filed_keys:
                continue
            days = (as_at - due).days
            rows.append(RiskRow(
                client_id=cid,
                client_name=_name(client_map, cid),
                risk_type="Advance Tax Default",
                description=(
                    f"{inst.get('installment')} not recorded as paid — due "
                    f"{_day(due)}, {days} days ago"
                ),
                severity="high",
                action="Pay with interest. IT Act §234C charges on a shortfall "
                       "in an instalment and §234B on the year's shortfall from "
                       "1 April of the assessment year.",
                days_overdue=days,
                on_date=due.isoformat(),
                particulars={
                    "Installment": str(inst.get("installment")),
                    "Due Date": _day(due),
                    "Days Overdue": str(days),
                },
            ))
    return sorted(rows, key=lambda r: -(r.days_overdue or 0))


def expiring_dscs(dsc_rows: Iterable[dict], *, as_at: date) -> list[RiskRow]:
    """A digital signature certificate inside its notice window.

    FIRM-LEVEL, not client-level: a DSC is held by a PERSON and registered to
    the firm, and `dsc_records` carries no client_id. The holder's name is the
    identifying fact, so `client_id` is empty and the register says "Firm-wide"
    rather than attributing the certificate to a client that did not buy it."""
    rows: list[RiskRow] = []
    for row in dsc_rows:
        expiry = _as_date(row.get("expiry_date"))
        if expiry is None:
            continue
        days_left = (expiry - as_at).days
        if days_left < 0 or days_left > DSC_NOTICE_DAYS:
            continue
        holder = row.get("holder_name") or "an unnamed holder"
        rows.append(RiskRow(
            client_id="",
            client_name="Firm-wide",
            risk_type="DSC Expiry",
            description=f"DSC of {holder} expires on {_day(expiry)} "
                        f"({days_left} days left)",
            severity="high" if days_left <= DSC_URGENT_DAYS else "medium",
            action="Renew before it expires. Every e-filing this firm signs "
                   "stops the day it lapses, and a replacement token takes days "
                   "to arrive.",
            on_date=expiry.isoformat(),
            particulars={
                "DSC Holder": str(holder),
                "Expiry Date": _day(expiry),
                "Days Left": str(days_left),
            },
        ))
    return sorted(rows, key=lambda r: r.on_date or "")


def overdue_loans(loans: Iterable[dict], client_map: dict[str, str]) -> list[RiskRow]:
    rows: list[RiskRow] = []
    for loan in loans:
        cid = loan.get("client_id") or ""
        outstanding = int(loan.get("outstanding_paise") or 0)
        rows.append(RiskRow(
            client_id=cid,
            client_name=_name(client_map, cid),
            risk_type="Loan Overdue",
            description=(
                f"{loan.get('loan_type') or 'Loan'} from "
                f"{loan.get('lender_name') or 'an unnamed lender'} is overdue"
            ),
            severity="high",
            action="Contact the lender. An overdue account attracts penal "
                   "interest and is reported to the credit bureaus.",
            amount_paise=outstanding,
            particulars={
                "Lender": str(loan.get("lender_name") or "—"),
                "Loan Type": str(loan.get("loan_type") or "—"),
            },
        ))
    return sorted(rows, key=lambda r: -(r.amount_paise or 0))


def maturing_deposits(
    deposits: Iterable[dict],
    client_map: dict[str, str],
    *,
    as_at: date,
) -> list[RiskRow]:
    """A fixed deposit maturing inside the notice window.

    **§194A IS NAMED AND NO THRESHOLD IS QUOTED.** See the module docstring:
    §194A(3)(i) sets one limit for interest from a banking company, another as
    the section's general rule and another again for a senior citizen.
    `domain/tds/section_rates` holds all of them since POST-B-130, and a deposit
    row records neither the depositor's age nor the payer's class. The
    browser's version of this row stated ₹40,000 — the bank limb as it stood
    before the Finance Act 2025 — which is both stale and a figure no module
    here can confirm. A section a CA can look up beats a number they cannot
    trust.
    """
    rows: list[RiskRow] = []
    for fd in deposits:
        maturity = _as_date(fd.get("maturity_date"))
        if maturity is None:
            continue
        days_left = (maturity - as_at).days
        if days_left < 0 or days_left > FD_NOTICE_DAYS:
            continue
        cid = fd.get("client_id") or ""
        amount = fd.get("maturity_amount_paise")
        rows.append(RiskRow(
            client_id=cid,
            client_name=_name(client_map, cid),
            risk_type="FD Maturing Soon",
            description=(
                f"Deposit at {fd.get('bank_name') or 'an unnamed bank'} matures "
                f"on {_day(maturity)} ({days_left} days)"
            ),
            severity="low",
            action=(
                "Advise on renewal or withdrawal, and check the interest "
                "against IT Act §194A. Its threshold differs for a banking "
                "company, for any other payer and for a senior citizen "
                "(§194A(3)(i)), and this list does not know which limit "
                "governs this deposit, so no figure is quoted here."
            ),
            amount_paise=None if amount is None else int(amount),
            on_date=maturity.isoformat(),
            particulars={
                "Bank": str(fd.get("bank_name") or "—"),
                "Maturity Date": _day(maturity),
                "Days Left": str(days_left),
                # Migrations 521 and 882: the receipt's, or worked out from the deposit's own terms, or not known. A row that does not
                # carry the flag is never called the receipt's.
                "Maturity Amount": ("Not recorded" if amount is None
                                    else "Per the deposit receipt" if fd.get("maturity_amount_is_estimate") is False
                                    else "Worked out from the terms recorded; the receipt governs"),
            },
        ))
    return sorted(rows, key=lambda r: r.on_date or "")


def gratuity_not_provided(silent: Iterable[tuple[str, str, str]], client_map: dict[str, str]) -> list[RiskRow]:
    """A client with staff whose ended year neither provides for gratuity nor says why (POST-B-163). `silent`: (client id, financial year, where it stands).

    HIGH, by the owner's decision of 30-11-2026: it stays until the entry is posted or the answer recorded, and the year is not finalised over it."""
    return [RiskRow(
        client_id=client_id, client_name=_name(client_map, client_id), risk_type="Gratuity Not Provided", description=said, severity="high",
        action="Open the year end for that year. Its checklist works the figure out from payroll, takes an actuary's, or records why none is provided, and prepares the entry.",
        particulars={"Financial Year": financial_year},
    ) for client_id, financial_year, said in silent]


# ── The register ───────────────────────────────────────────────────────────

def build(
    *,
    calendar: Iterable[dict],
    clients: Iterable[dict],
    client_ids_with_recent_entries: set[str],
    advance_tax_installments: Iterable[dict],
    advance_tax_tracked_client_ids: set[str],
    advance_tax_filed_keys: set[str],
    dsc_rows: Iterable[dict],
    loans: Iterable[dict],
    deposits: Iterable[dict],
    notices: Iterable[dict] = (),
    silent_on_gratuity: Iterable[tuple[str, str, str]] = (),
    as_at: Optional[date] = None,
) -> RiskRegister:
    """Assemble the register from rows somebody else read."""
    as_at = as_at or ist_today()
    clients = list(clients)
    calendar = list(calendar)
    client_map = {
        (c.get("id") or ""): (c.get("client_name") or "")
        for c in clients
    }
    tracked = [c for c in clients if (c.get("id") or "") in advance_tax_tracked_client_ids]

    reg = RiskRegister()
    advance_defaults = advance_tax_defaults(
        tracked, advance_tax_installments, advance_tax_filed_keys,
        client_map, as_at=as_at,
    )
    reg.rows.extend(overdue_filings(
        calendar, client_map, as_at=as_at,
        covered_by_advance_tax_default=frozenset(f"{r.client_id}|{r.on_date}" for r in advance_defaults)))
    reg.rows.extend(tds_defaults(calendar, client_map, as_at=as_at))
    reg.rows.extend(invalid_gstins(clients))
    reg.rows.extend(inactive_clients(clients, client_ids_with_recent_entries))
    reg.rows.extend(advance_defaults)
    reg.rows.extend(expiring_dscs(dsc_rows, as_at=as_at))
    reg.rows.extend(overdue_loans(loans, client_map))
    reg.rows.extend(maturing_deposits(deposits, client_map, as_at=as_at))
    reg.rows.extend(missing_pans(clients))
    notice_rows = notices_awaiting_review(notices, client_map, as_at=as_at)
    reg.rows.extend(notice_rows)
    reg.rows.extend(gratuity_not_provided(silent_on_gratuity, client_map))

    reg.notes.append(OVERDUE_LADDER_NOTE)
    if notice_rows:
        reg.notes.append(NOTICE_LADDER_NOTE)
    reg.notes.append(
        "A DSC is held by a person and registered to the firm, so those rows "
        "carry no client."
    )
    return reg
