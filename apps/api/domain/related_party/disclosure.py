"""WHO IS A RELATED PARTY, AND WHAT THE NOTE HAS TO SAY ABOUT THEM.

AS 18 *Related Party Disclosures* requires the financial statements to name
every related party, state the nature of the relationship, and — where there
were transactions — describe them with their volume and the amounts
outstanding at the year end. It is a note a statutory audit cannot omit, and
this product held every input for it and produced none of it.

`routers/relationships.py::related_party_report` existed and had ZERO CALLERS
anywhere in `apps/web`, which is the `capital_wip` shape this codebase keeps
finding: built, mounted, reachable by nobody. What it computed also could not
have been rendered — it returned raw `entity_roles` rows carrying an
`entity_id` UUID and no name, so the note would have listed identifiers.

── THE SILENT DROP THIS MODULE EXISTS TO FIX ────────────────────────────────

The old test was a literal set — ``{"Director", "Shareholder", "Partner",
"Trustee", "Guarantor", "related_party"}`` — against a role the client screen
lets a CA choose from ELEVEN values. So a **Karta of an HUF**, a
**Proprietor** and a **Beneficiary** of a trust were dropped from the
disclosure without a word. A note that omits a related party is a WRONG
disclosure, which is worse than no note at all: the reader believes it is
complete.

── THREE ANSWERS, NOT TWO, AND THE THIRD IS THE POINT ───────────────────────

A role resolves to `INCLUDED`, `EXCLUDED` or `UNDETERMINED`, and every answer
carries its own reason:

  INCLUDED      the role is a related party by its own nature — a director is
                key management personnel, a proprietor IS the enterprise.
  EXCLUDED      the role does not by itself make somebody a related party. A
                **guarantor** is the clear case: a bank guaranteeing a loan is
                not a related party, and a director who guarantees one is
                already caught as a director.
  UNDETERMINED  the role MIGHT. An **authorised signatory** may be a person
                who plans and directs the enterprise, or a clerk who signs
                cheques; AS 18's key-management test is about authority and
                responsibility, which no column holds. Naming it is the only
                honest answer — guessing IN puts a stranger in a statutory
                note, guessing OUT hides a director who happens to be
                recorded under that label.

A SHAREHOLDER IS THE SUBTLE ONE AND IT IS NOT A ROLE QUESTION AT ALL. AS 18
reaches a shareholder whose interest gives control or significant influence,
not everybody on the register — so a 1% holder is not a related party and
including them by role would inflate the note. `ownership_percent` decides it
where it is recorded, against `SIGNIFICANT_INFLUENCE_PERCENT`; where it is
NOT recorded the answer is UNDETERMINED and says so, because both guesses are
wrong in the ordinary case.

── WHAT IS REFUSED, AND NAMED ON EVERY ANSWER ───────────────────────────────

AS 18 asks for the VOLUME of transactions, and this module derives it by
matching the party's PAN against `customers.pan` and `vendors.pan` — which is
the identifier a CA matches on by hand. Four things it cannot derive and must
not invent:

  · A related party with NO PAN recorded cannot be matched at all, so their
    transactions are NOT nil — they are unknown, and the party is named.
  · A transaction with a related party who is neither a customer nor a vendor
    (a director's remuneration, a loan repayment, rent paid to a relative)
    runs through the journal, and nothing tags a journal line as related
    party. Named, never estimated.
  · **RELATIVES** (AS 18's own definition reaches a related party's spouse,
    children, parents and siblings) are not modelled — `entities` records a
    person, not a family — so a transaction with a director's wife is
    invisible. This is the largest gap and the note says so.
  · KMP **remuneration**, which Ind AS 24 requires split by category, is in
    payroll and is not linked to an entity.

THE NOTE IS OF ONE FINANCIAL YEAR (POST-A-984). Parties are related "if at any
time during the reporting period" one can control or influence the other
(paragraph 10.1); what is disclosed is the volume of the transactions "during the
existence of a related party relationship" and the items outstanding "at the
balance sheet date" (paragraph 23). `days_related` holds the first two against
the dates on the role. Until then the note added up every year the client had.

READ. AS 18 as notified in the Companies (Accounting Standards) Rules 2021
(`docs/compliance/sources/accounting-standards/as-3-15-18-23-from-the-2021-rules.txt`):
paragraphs 3, 4, 10, 12 to 14, 21 and 23. Reading it moved one answer: no
paragraph names the BENEFICIARY of a trust, so that role is undetermined and not
included. Each constant is pinned by `tests/test_who_is_a_related_party.py`.

Prepare-only: this module decides and reports. It posts nothing, files
nothing, and produces no signed note.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from enum import Enum
from typing import Optional

from core.ist_clock import fy_bounds, ist_fy_label, ist_today
from domain.day_text import day_text
from domain.related_party import transfer_pricing as tp

#: Whether the statutory positions below were read from a primary source: yes, on 31-12-2026 (see the module docstring).
VERIFIED = True


class Standing(str, Enum):
    """Whether a recorded role makes its holder a related party."""

    INCLUDED = "included"
    EXCLUDED = "excluded"
    UNDETERMINED = "undetermined"


#: AS 18 paragraph 13: a holding of 20 per cent or more of the voting power is presumed to give significant influence and one below it is presumed
#: not to, in each case unless the contrary can be clearly demonstrated. Paragraph 3(c) reaches a person whose interest gives control or significant influence.
SIGNIFICANT_INFLUENCE_PERCENT = 20

@dataclass(frozen=True)
class RoleRule:
    """One recorded role, and what AS 18 makes of it."""

    standing: Standing
    #: Written for a CA, because it is printed beside the party in the note.
    reason: str
    #: True where `ownership_percent` decides the answer rather than the role.
    turns_on_ownership: bool = False


#: Keyed on the role EXACTLY as the client screen records it. A role absent
#: from this map is UNDETERMINED with a reason naming itself, rather than
#: silently dropped — which is what the literal set it replaced did to three
#: real related parties.
ROLE_RULES: dict[str, RoleRule] = {
    "Director": RoleRule(
        Standing.INCLUDED,
        "A managing or whole-time director is key management personnel (AS 18 "
        "paragraph 14). A non-executive director is not, by that alone: if this "
        "person is one, leave them out unless they direct the enterprise's "
        "activities or hold enough shares.",
    ),
    "Partner": RoleRule(
        Standing.INCLUDED,
        "A partner participates in the control of the firm.",
    ),
    "Proprietor": RoleRule(
        Standing.INCLUDED,
        "A sole proprietor is the enterprise; the two are not separate persons.",
    ),
    "Karta (HUF)": RoleRule(
        Standing.INCLUDED,
        "The Karta manages the Hindu Undivided Family and is its key "
        "management personnel.",
    ),
    "Trustee": RoleRule(
        Standing.INCLUDED,
        "A trustee controls the trust's affairs.",
    ),
    "Beneficiary": RoleRule(
        Standing.UNDETERMINED,
        "AS 18 names no beneficiary of a trust. One is reached only if they "
        "control the trust or significantly influence it, which this record "
        "does not say.",
    ),
    "Manager": RoleRule(
        Standing.INCLUDED,
        "A company's manager is usually key management personnel (AS 18 "
        "paragraph 14), but a person recorded here as a departmental or branch "
        "manager is not, so check the appointment before relying on this row.",
    ),
    "Shareholder": RoleRule(
        Standing.UNDETERMINED,
        "AS 18 reaches a shareholder whose interest gives control or "
        "significant influence, not every holder on the register.",
        turns_on_ownership=True,
    ),
    "Authorized Signatory": RoleRule(
        Standing.UNDETERMINED,
        "An authorised signatory may be a person who directs the enterprise or "
        "may only be authorised to sign — AS 18's test is authority over the "
        "enterprise's activities, which this record does not hold.",
    ),
    "Guarantor": RoleRule(
        Standing.EXCLUDED,
        "Guaranteeing a borrowing does not by itself make somebody a related "
        "party; a director who guarantees one is already included as a "
        "director.",
    ),
}

#: The answer for a role this module has no rule for. Its own sentence, so a
#: screen can tell "we have no rule" from "the rule needs a figure".
UNKNOWN_ROLE = RoleRule(
    Standing.UNDETERMINED,
    "This role is not one AS 18 settles on its own — decide whether the "
    "person controls or significantly influences the enterprise.",
)


def standing_for(role: str, ownership_percent: Optional[float]) -> RoleRule:
    """What AS 18 makes of one recorded role.

    `ownership_percent` decides only where the rule says it does. Passing it
    for a director changes nothing, which is deliberate: a director is key
    management personnel whether or not they hold a share.
    """
    rule = ROLE_RULES.get((role or "").strip(), UNKNOWN_ROLE)
    if not rule.turns_on_ownership:
        return rule
    if ownership_percent is None:
        return RoleRule(
            Standing.UNDETERMINED,
            rule.reason + " No holding is recorded against this person, so it "
            "cannot be decided here.",
            turns_on_ownership=True,
        )
    if ownership_percent >= SIGNIFICANT_INFLUENCE_PERCENT:
        return RoleRule(
            Standing.INCLUDED,
            f"A holding of {_pct(ownership_percent)} is at or above the "
            f"{SIGNIFICANT_INFLUENCE_PERCENT}% taken as significant influence.",
            turns_on_ownership=True,
        )
    return RoleRule(
        Standing.EXCLUDED,
        f"A holding of {_pct(ownership_percent)} is below the "
        f"{SIGNIFICANT_INFLUENCE_PERCENT}% taken as significant influence, so "
        "this holding alone does not make them a related party.",
        turns_on_ownership=True,
    )


def _pct(v: float) -> str:
    return f"{v:g}%"


def days_related(effective_from: Optional[str], effective_to: Optional[str], start: date, end: date) -> Optional[tuple[date, date]]:
    """The days from `start` to `end` on which a role recorded with these dates was held, or None where there is none. A date left blank is open."""
    began = max(date.fromisoformat(str(effective_from)[:10]), start) if effective_from else start
    ended = min(date.fromisoformat(str(effective_to)[:10]), end) if effective_to else end
    return (began, ended) if began <= ended else None


def not_in_the_year(role: str, effective_from: Optional[str], effective_to: Optional[str], end: date) -> RoleRule:
    """The answer for a role held on no day of the year."""
    began = str(effective_from or "")[:10]
    when = f"from {day_text(began)}, after it ended" if began and began > end.isoformat() else f"until {day_text(str(effective_to)[:10])}, before it began"
    return RoleRule(Standing.EXCLUDED, f"Recorded as {role} {when}, so not a related party in this year by that role.")


@dataclass(frozen=True)
class Dealings:
    """What a related party transacted, where it could be matched at all.

    `matched_on_pan` is False when the party carries no PAN — and then every
    figure below is NOT nil but UNKNOWN, which is why the flag travels with
    them rather than being inferred from a zero.
    """

    matched_on_pan: bool
    sales_paise: int = 0
    purchases_paise: int = 0
    receivable_paise: int = 0
    payable_paise: int = 0


@dataclass(frozen=True)
class Party:
    """One related party, as the note names them."""

    entity_id: str
    name: str
    pan: Optional[str]
    role: str
    ownership_percent: Optional[float]
    standing: Standing
    reason: str
    effective_from: Optional[str] = None
    effective_to: Optional[str] = None
    dealings: Optional[Dealings] = None


@dataclass(frozen=True)
class Disclosure:
    """The note, and everything it could not derive."""

    client_id: str
    parties: list[Party]
    #: s.185 — a company advancing a loan to its director. Rows as stored.
    section_185_loans: list[dict]
    #: Entity-to-entity edges touching any of these parties.
    entity_relationships: list[dict]
    #: Sentences a CA must read before relying on the note.
    gaps: list[str] = field(default_factory=list)
    #: Standing positions this module takes, printed with the note.
    notes: list[str] = field(default_factory=list)
    #: One entry a year, newest first (`transfer_pricing.assess`).
    transfer_pricing: list[dict] = field(default_factory=list)
    #: The year the note is of, and the day its balances stand at: the year's last, or today where it has not ended.
    financial_year: str = ""
    as_at: str = ""

    @property
    def included(self) -> list[Party]:
        return [p for p in self.parties if p.standing is Standing.INCLUDED]

    @property
    def undetermined(self) -> list[Party]:
        return [p for p in self.parties if p.standing is Standing.UNDETERMINED]

    @property
    def disclosure_required(self) -> bool:
        """AS 18 asks for the relationship to be disclosed where control
        exists, whether or not there were any transactions — so this turns on
        a related party EXISTING, never on a figure being non-nil."""
        return bool(self.included)


#: Printed on every answer. Each names something the note needs and this
#: product cannot derive, so a nil beside it is never read as "there was none".
STANDING_GAPS: tuple[str, ...] = (
    "A related party's RELATIVES are not recorded — this product holds a "
    "person, not a family — so a transaction with a director's spouse, "
    "child, parent or sibling does not appear below.",
    "Transactions that are not a sale or a purchase (director's remuneration, "
    "rent, a loan repayment) run through the journal, and no journal line "
    "records that its counterparty is a related party. They are not below.",
    "Key management personnel remuneration is in payroll and is not linked to "
    "an entity, so it is not totalled here.",
    "AS 18 paragraph 23 also asks for the provision for doubtful debts due "
    "from a related party and for what was written off or written back in the "
    "year. Neither is recorded against a party, so add them if there were any.",
)

#: Positions this module takes deliberately, printed beside the note so a
#: reviewer can see them rather than having to infer them.
STANDING_NOTES: tuple[str, ...] = (
    "Transactions are matched on the party's PAN against the customer and "
    "vendor masters. A party with no PAN recorded is named with no figures — "
    "that is unknown, not nil.",
    "Sales and purchases are the invoices and bills dated in the year while "
    "the person was a related party, with the tax on them, before any tax "
    "deducted and before any credit or debit note.",
    "Receivable and payable are what stood between them on the date above, an "
    "advance counted on the side it is owed.",
    "This is an AS 18 note. Ind AS 24 asks for more, including key management "
    "personnel compensation by category, and is not produced here.",
    "Prepared for review. Nothing here is filed, signed or posted.",
)


def build(
    *,
    client_id: str,
    parties: list[Party],
    section_185_loans: list[dict],
    entity_relationships: list[dict],
    extra_gaps: Optional[list[str]] = None,
    transfer_pricing: Optional[list[dict]] = None,
    financial_year: Optional[str] = None,
    not_in_year: Optional[list[Party]] = None,
) -> Disclosure:
    """Assemble the note. Decides nothing a caller has not already resolved
    through `standing_for` — this exists so the gap list cannot be forgotten
    by a caller building the dataclass directly."""
    year = financial_year or ist_fy_label()
    gaps = [*STANDING_GAPS, tp.not_assessed(year)]
    unmatched = [p.name for p in parties
                 if p.standing is Standing.INCLUDED
                 and (p.dealings is None or not p.dealings.matched_on_pan)]
    if unmatched:
        gaps.append(
            "No PAN is recorded for " + ", ".join(sorted(unmatched)) +
            ", so their transactions could not be matched. The figures beside "
            "them are absent rather than nil."
        )
    undecided = [f"{p.name} ({p.role})" for p in parties
                 if p.standing is Standing.UNDETERMINED]
    if undecided:
        gaps.append(
            "Whether these are related parties could not be decided from what "
            "is recorded: " + ", ".join(sorted(undecided)) +
            ". They are listed apart and are NOT in the note above."
        )
    if not_in_year:
        gaps.append("Not in the note, because the role was held on no day of the year: " + "; ".join(f"{p.name}. {p.reason}" for p in not_in_year))
    gaps.extend(extra_gaps or [])
    return Disclosure(
        client_id=client_id,
        parties=parties,
        section_185_loans=section_185_loans,
        entity_relationships=entity_relationships,
        gaps=gaps,
        notes=list(STANDING_NOTES),
        transfer_pricing=list(transfer_pricing or []),
        financial_year=year,
        as_at=min(fy_bounds(year)[1], ist_today().isoformat()),
    )
