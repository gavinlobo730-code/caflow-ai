"""What a bank line that carries GST owes the return (BANK-24).

WHAT WAS WRONG
    A CA opens a statement line in the posting drawer, says "there is 18% GST
    inside this ₹590", and `bank_posting_service` posts
    Dr Bank Charges 500 / Dr GST Input 90 / Cr Bank 590. That 90 is input tax
    credit under CGST Act s.16 — a bank charge is an input service received in
    the course or furtherance of business — and it sits in the GST Input
    ledger from that moment.

    GSTR-3B is built from DOCUMENTS. `gst_return_service.gstr3b_from_books`
    assembles Table 4(A) out of purchase bills and the two purchase note
    types, and Table 3.1(a) out of sales invoices and the s.34 notes. A bank
    charge is none of those, so the credit the CA declared never reached the
    return. And because `_gl_gst_movements` DOES read the GST Input account,
    the very same 90 came back on the other side of the books-vs-ledger
    reconciliation as an unexplained ITC difference — every month, on a return
    the CA is about to file under s.39.

    Money IN is the same defect and the worse one. `build_inclusive_lines`
    credits GST Output for an outward supply received straight into the bank,
    so the liability is recognised in the ledger and the return declares none
    of it: tax not paid, with s.50(1) interest running and a s.73 demand
    behind it.

THE DOCUMENT IS THE TRANSACTION, NOT THE JOURNAL
    The reconciliation is only worth reading while its two sides are derived
    independently — the same reason Table 4(B) is built from documents and
    never from the movement on gst_input. Reading the bank side out of
    `journal_lines` would make that slice compare the ledger with itself and
    agree by construction. So this module reads `bank_transactions`, where
    migration 382 records the rate that was POSTED, and the journal stays the
    other side of the check.

WHAT IS DECLARED, AND WHAT IS ONLY NAMED
    A row with a non-zero recorded rate is unambiguous: the CA said this
    amount contains tax at that rate, and the ledger already carries it. It is
    declared.

    A row with a recorded 0, or with none recorded, is NOT declared and must
    not be. Both post exactly the same two legs as an ordinary line, so
    nothing in the ledger distinguishes a nil-rated supply from a loan
    drawdown, a capital contribution or an interest credit — and putting one
    in Table 3.1(c) would assert a fact the books do not hold. Same refusal
    the advance receipt makes about Table 3.2.

    Two things the declaration cannot supply are NAMED on every answer rather
    than guessed:

    * s.16(2)(aa) with Rule 36(4) allows credit only where the supplier's
      invoice has been furnished and communicated in GSTR-2B. A bank charge
      here has no supplier GSTIN and no invoice number — the journal never
      carried one and the matching rule has no field for one — so the credit
      goes on the return (the CA declared it, and the ledger holds it) and the
      answer says it is not corroborated by a 2B document. Inventing a GSTIN
      to make the 2B match work would be worse than the gap.

    * An outward supply declared here has no tax invoice behind it, so GSTR-1
      — which is built from invoices — will not carry it and the portal's own
      3B-vs-1 comparison will differ by exactly this amount. Rule 46 requires
      the invoice; naming the difference is what puts that in front of the CA
      instead of leaving a silent mismatch on the portal.

RULE 36(4) REACHES IT, AND THAT IS RIGHT
    The credit goes into the population the 2A/2B cap is applied to, not
    alongside it. Rule 36(4) sits outside only SELF-ASSESSED reverse-charge
    tax, because that is raised on the recipient's own s.31(3)(f) invoice and
    no supplier furnishes it under s.37(1). A bank charges the tax and files
    it, so the invoice IS furnished — the product simply cannot see which 2B
    row it is. If the CA has uploaded a 2B that contains the bank's invoice
    the cap does not bite; if it does not contain it, s.16(2)(aa) genuinely
    withholds the credit and the cap is the right answer. Either way the
    direction is conservative.

PLACE OF SUPPLY
    The head is the CA's statement (IGST Act s.12(12) — an IFSC does not encode a
    state). Table 3.2 is "of the supplies shown in 3.1(a)" broken down by place of
    supply and recipient, so an outward line reaches it ONLY where the CA recorded
    both on the line (POST-A-615, migration 857); one without them stays in 3.1(a)
    alone and the answer counts how many. Neither is ever inferred.

BLOCKED CREDIT (POST-A-615)
    A payment the CA marks blocked under a clause of s.17(5) posts its whole amount
    to the ledger chosen (no GST Input leg: the credit is not available) and its
    tax is still on the return: in Table 4(A)(5), as GSTR-2B carries the supplier's
    invoice, and out again in Table 4(B)(1), which takes reversals absolute in
    nature, s.17(5) among them, exactly as a purchase bill's blocked lines are.

Pure: rows in, figures out, no database handle — the same shape as
`domain/reporting/fixed_asset_movement`.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Iterable

from domain.banking.charge_gst import ChargeSplit, split_inclusive_charge
from domain.money_sentence import rupee_text

# The columns this module reads off each row. NOT exported as a projection
# constant: there is exactly one fetch (gst_return_service.
# _bank_lines_declaring_gst) and a select list assembled in Python is invisible
# to test_backend_columns_exist_pg, which is what checks every column name
# against the real schema. The fetch spells them out; that a fetched row
# carries what this module needs is proved end to end, by posting a real
# transaction and reading the return.
_READS = ("id", "transaction_date", "description", "debit_paise",
          "credit_paise", "gst_rate_bps", "gst_is_interstate",
          "posted_journal_id", "category", "gst_credit_blocked_clause",
          "gst_place_of_supply", "gst_recipient_class")

_S16_2AA = (
    "Bank-line GST of {tax} is claimed with no supplier invoice or GSTIN "
    "behind it, so nothing here can match it to GSTR-2B. CGST Act s.16(2)(aa) "
    "allows the credit only where the supplier has furnished the invoice and "
    "it has been communicated to the recipient — check it appears in 2B "
    "before filing."
)

_RULE_46 = (
    "Output tax of {tax} is declared from bank receipts that have no tax "
    "invoice behind them. GSTR-1 is built from invoices, so it will not carry "
    "these and the portal's GSTR-1 vs GSTR-3B comparison will differ by this "
    "amount until the invoices are raised (CGST Rule 46)."
)

_NO_HEAD_SPLIT = (
    "No place of supply and recipient are recorded for {count} inter-State bank receipt(s), so they are in "
    "Table 3.1(a) and not in the Table 3.2 state-wise breakdown. Record them on the line if the supply was "
    "made to an unregistered person, a composition taxable person or a UIN holder."
)

_BLOCKED = (
    "Bank-line GST of {tax} is blocked under section 17(5) as the CA recorded it, so it is shown in Table "
    "4(A)(5) and taken out again in Table 4(B)(1); the line posted its whole amount to the ledger chosen."
)


#: CGST Act s.17(5), clause by clause, as the stored Act words each (read 18-12-2026; POST-A-615). The key is what a bank line stores
#: (migration 857); the words are shown beside the choice so the CA picks the clause and not a paraphrase. Each clause has exceptions
#: in the Act that the product cannot test, so the CA's choice is the statement and is never inferred. Clause (fa) is the Finance Act
#: 2023's s.139, in force from `CSR_CLAUSE_FROM` (Notification 28/2023-Central Tax); clause (i) is as the Finance (No. 2) Act 2024's
#: s.119 left it, in force from 1-11-2024 (Notification 17/2024-Central Tax); and the proviso that closes clause (b) reaches the whole
#: of it (Circular 172/04/2022-GST, paragraph 3). All stored; read 26-12-2026 (POST-A-886).
_EMPLOYER_PROVISO = "; the credit stays where a law obliges an employer to provide it to its employees"
CSR_CLAUSE_FROM = date(2023, 10, 1)
BLOCKED_CLAUSES: dict[str, str] = {
    "a": "s.17(5)(a): motor vehicles for transportation of persons with seating capacity of not more than thirteen (including the "
         "driver), except when used for further supply, transportation of passengers or driving training",
    "aa": "s.17(5)(aa): vessels and aircraft, except when used for the supplies the clause names or for transportation of goods",
    "ab": "s.17(5)(ab): general insurance, servicing, repair and maintenance of those motor vehicles, vessels or aircraft",
    "b_i": "s.17(5)(b)(i): food and beverages, outdoor catering, beauty treatment, health services, cosmetic and plastic surgery, "
           "leasing, renting or hiring of those vehicles, vessels or aircraft, life insurance and health insurance" + _EMPLOYER_PROVISO,
    "b_ii": "s.17(5)(b)(ii): membership of a club, health and fitness centre" + _EMPLOYER_PROVISO,
    "b_iii": "s.17(5)(b)(iii): travel benefits extended to employees on vacation such as leave or home travel concession"
             + _EMPLOYER_PROVISO,
    "c": "s.17(5)(c): works contract services for construction of an immovable property (other than plant and machinery)",
    "d": "s.17(5)(d): goods or services for construction of an immovable property on the taxable person's own account",
    "e": "s.17(5)(e): goods or services on which tax has been paid under section 10",
    "f": "s.17(5)(f): goods or services received by a non-resident taxable person, except goods imported by him",
    "fa": "s.17(5)(fa): goods or services used for the corporate social responsibility obligations of section 135 of the Companies Act "
          "2013, on a payment dated 1 October 2023 or later",
    "g": "s.17(5)(g): goods or services used for personal consumption",
    "h": "s.17(5)(h): goods lost, stolen, destroyed, written off or disposed of by way of gift or free samples",
    "i": "s.17(5)(i): tax paid in accordance with section 74 for a period up to FY 2023-24 (until 31 October 2024 the clause also named "
         "sections 129 and 130)",
}

#: GSTR-3B Table 3.2's three recipients, as the form names them: an inter-State supply to one of these is broken out of 3.1(a) by
#: place of supply. A registered recipient is none of them and the supply stays in 3.1(a) alone.
RECIPIENT_CLASSES: dict[str, str] = {
    "unregistered": "Unregistered person",
    "composition": "Composition taxable person",
    "uin": "UIN holder",
}


def facts_refusal(*, rate_bps, is_credit: bool, is_interstate: bool, blocked_clause, place_of_supply,
                  recipient_class, on_day) -> str | None:
    """The sentence refusing the GST facts a posting names that do not fit its line, or None (POST-A-615). The table's own checks
    (migrations 857 and 908) refuse the same shapes; this says why in words before anything is written. `on_day` is the bank line's
    own date, asked because clause (fa) did not exist before `CSR_CLAUSE_FROM`."""
    if blocked_clause is not None:
        if blocked_clause not in BLOCKED_CLAUSES:
            return "That is not a clause of section 17(5). Choose the clause that blocks the credit, or none."
        if not rate_bps or is_credit:
            return ("Only money paid out with a GST rate can have its credit blocked under section 17(5); a receipt carries output "
                    "tax, not credit.")
        if blocked_clause == "fa" and str(on_day or "")[:10] < CSR_CLAUSE_FROM.isoformat():
            return ("Credit on corporate social responsibility spending is blocked from 1 October 2023, so that clause cannot be "
                    "chosen for an earlier payment.")
    if place_of_supply is not None or recipient_class is not None:
        if place_of_supply is None or recipient_class is None:
            return ("Table 3.2 needs both the place of supply and whom the supply was made to; give both, or neither to leave the "
                    "supply in Table 3.1(a) alone.")
        if not rate_bps or not is_credit or not is_interstate:
            return ("Table 3.2 lists inter-State supplies received with a GST rate; a place of supply and a recipient are recorded "
                    "only on such a receipt.")
        from domain.gst.gstin import VALID_STATE_CODES
        if place_of_supply not in VALID_STATE_CODES:
            return "The place of supply is a state's two-digit code, for example 29 for Karnataka."
        if recipient_class not in RECIPIENT_CLASSES:
            return "Whom the supply was made to is one of: an unregistered person, a composition taxable person or a UIN holder."
    return None


@dataclass(frozen=True)
class DeclaredBankGST:
    """One posted bank line whose amount the CA said contains tax."""
    transaction_id: str
    transaction_date: str
    description: str
    category: str
    # True where the money left the bank: an INWARD supply, whose tax is input
    # credit. False where it arrived: an OUTWARD supply, whose tax is output
    # tax. The direction decides the head, exactly as it does in
    # charge_gst.build_inclusive_lines, and it is the only thing that does.
    is_inward: bool
    split: ChargeSplit
    #: POST-A-615 (migration 857): the s.17(5) clause on a blocked payment, and the place of supply and recipient class of a receipt.
    blocked_clause: str | None = None
    place_of_supply: str | None = None
    recipient_class: str | None = None

    @property
    def is_blocked(self) -> bool:
        return self.is_inward and self.blocked_clause is not None


@dataclass(frozen=True)
class BankGSTOnTheReturn:
    """Everything the period's bank lines contribute to GSTR-3B."""
    inward: tuple[DeclaredBankGST, ...]
    outward: tuple[DeclaredBankGST, ...]
    caveats: tuple[str, ...]

    @property
    def itc_paise(self) -> int:
        """The credit claimed: blocked lines are on the return (4(A)(5) and 4(B)(1)) and are not credit."""
        return sum(d.split.tax_paise for d in self.inward if not d.is_blocked)

    @property
    def blocked_paise(self) -> int:
        return sum(d.split.tax_paise for d in self.inward if d.is_blocked)

    @property
    def inward_taxable_paise(self) -> int:
        return sum(d.split.taxable_paise for d in self.inward)

    @property
    def output_tax_paise(self) -> int:
        return sum(d.split.tax_paise for d in self.outward)

    @property
    def outward_taxable_paise(self) -> int:
        return sum(d.split.taxable_paise for d in self.outward)

    @property
    def is_empty(self) -> bool:
        return not self.inward and not self.outward


def _rupees(paise: int) -> str:
    """A caveat is read by a person, so it says rupees."""
    return rupee_text(paise, "Rs ")


def rows_of_split_lines(lines: Iterable[dict], legs: Iterable[dict]) -> list[dict]:
    """One row per part of each posted line split across ledgers, in the shape a whole line has, so `declared_gst` reads both the same way
    (POST-B-230, migration 875). The part's amount stands on the line's own side: money out stays money out."""
    by_line: dict[str, list[dict]] = {}
    for leg in legs:
        by_line.setdefault(str(leg.get("bank_transaction_id")), []).append(leg)
    out: list[dict] = []
    for line in lines:
        received = int(line.get("credit_paise") or 0) > 0
        for leg in by_line.get(str(line.get("id")), []):
            amount = int(leg.get("amount_paise") or 0)
            words = str(leg.get("narration") or "").strip()
            out.append({
                "id": line.get("id"), "transaction_date": line.get("transaction_date"), "category": line.get("category"),
                "posted_journal_id": line.get("posted_journal_id"),
                "description": f"{line.get('description') or ''} ({words})" if words else line.get("description"),
                "debit_paise": 0 if received else amount, "credit_paise": amount if received else 0,
                "gst_rate_bps": leg.get("gst_rate_bps"), "gst_is_interstate": leg.get("gst_is_interstate"),
                "gst_credit_blocked_clause": leg.get("gst_credit_blocked_clause"),
                "gst_place_of_supply": leg.get("gst_place_of_supply"), "gst_recipient_class": leg.get("gst_recipient_class")})
    return out


def declared_gst(rows: Iterable[dict]) -> BankGSTOnTheReturn:
    """Split every posted bank line that declares a non-zero GST rate.

    A row is read only if it is POSTED — an unposted line has no journal, so
    the ledger side of the reconciliation has nothing for it either, and
    declaring it would put tax on the return for an entry that is not in the
    books.
    """
    inward: list[DeclaredBankGST] = []
    outward: list[DeclaredBankGST] = []

    for row in rows:
        if not row.get("posted_journal_id"):
            continue
        rate = row.get("gst_rate_bps")
        if rate is None:
            continue
        rate = int(rate)
        if rate == 0:
            # Recorded, and recorded as nil. See the module docstring: the CA
            # saying "no GST in this" is an answer, but it is not a supply
            # classification, so it goes nowhere on the return.
            continue

        debit = int(row.get("debit_paise") or 0)
        credit = int(row.get("credit_paise") or 0)
        gross = max(debit, credit)
        if gross <= 0:
            # split_inclusive_charge refuses a non-positive amount, and rightly
            # — but a return build must not raise on one stray row. A zero-
            # amount line declares nothing either way.
            continue

        is_inward = credit <= 0
        entry = DeclaredBankGST(
            transaction_id=str(row.get("id") or ""),
            transaction_date=str(row.get("transaction_date") or "")[:10],
            description=str(row.get("description") or ""),
            category=str(row.get("category") or ""),
            is_inward=is_inward,
            split=split_inclusive_charge(
                gross, rate, bool(row.get("gst_is_interstate"))),
            blocked_clause=(row.get("gst_credit_blocked_clause") or None) if is_inward else None,
            place_of_supply=(row.get("gst_place_of_supply") or None) if not is_inward else None,
            recipient_class=(row.get("gst_recipient_class") or None) if not is_inward else None,
        )
        (inward if is_inward else outward).append(entry)

    caveats: list[str] = []
    itc = sum(d.split.tax_paise for d in inward if not d.is_blocked)
    blocked = sum(d.split.tax_paise for d in inward if d.is_blocked)
    out_tax = sum(d.split.tax_paise for d in outward)
    if itc:
        caveats.append(_S16_2AA.format(tax=_rupees(itc)))
    if blocked:
        caveats.append(_BLOCKED.format(tax=_rupees(blocked)))
    if out_tax:
        caveats.append(_RULE_46.format(tax=_rupees(out_tax)))
        unplaced = [d for d in outward if d.split.igst_paise and not (d.place_of_supply and d.recipient_class)]
        if unplaced:
            caveats.append(_NO_HEAD_SPLIT.format(count=len(unplaced)))

    return BankGSTOnTheReturn(tuple(inward), tuple(outward), tuple(caveats))
