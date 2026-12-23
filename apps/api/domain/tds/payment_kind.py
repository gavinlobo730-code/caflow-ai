"""What a payment under a section IS, where the section's table splits on it (POST-B-133).

WHY A FACT AND NOT A GUESS

    From 01-04-2026 every row of Form 138, 140 and 144 carries a payment code (the Income-tax Act 2025; Protean's file format, Annexure
    2, stored under docs/compliance/sources/protean/). For most sections the section settles the code. For these it does not: one
    section reaches two or three rows of the table, and which row is a fact about the payment that no figure on the document holds.

        s.194A      1020 a senior citizen, 1021 anyone else, both paid by a bank, a co-operative bank or on a post office deposit;
                    1022 interest paid by any other person (s.393(1) Table Sl. No. 5(ii).D(a), (b) and 5(iii))
        s.194J(b)   1027 a professional fee, or a sum for not carrying on a business or not sharing know-how (s.26(2)(h)); a royalty
                    other than a film's has NO code in the Annexure, although Sl. No. 6(iii) Col. B (d) charges it
        s.194B      1058 winnings in money, 1059 winnings in kind or where the money does not cover the tax (s.393(3) Sl. No. 1)
        s.194R      1033 and 1034, the same two halves (s.393(1) Sl. No. 8(iv), Note 6)
        s.194S      1037 and 1038, the same two halves (s.393(1) Sl. No. 8(vi), Note 6)

    THE OWNER'S DECISION (14-12-2026): the CA states the fact, the code is filled from what they state, and until they state it the row
    says why it has none. Recorded on the supplier where it is true of every payment to them, and on a deduction typed on the TDS screen.

s.194A's THREE ARE THE LIMIT CLASSES the supplier already records (`section_rates`, TDS-30), and not a second list: who pays and whether
the payee is a senior citizen decide the limit and the code together, so one answer gives both. `ordinary` is a STATEMENT there and an
empty column is not: 1022 is given only for the first.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Nothing here transmits.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from domain.tds import section_rates as sr


@dataclass(frozen=True)
class Kind:
    key: str
    label: str
    #: The payment code a 2025-Act statement carries for it, or None where the Annexure gives none (`gap` then says so).
    code: Optional[str] = None
    gap: Optional[str] = None
    #: Said with the code, where the Annexure's own words for it take in a further fact nobody recorded.
    assumption: Optional[str] = None


PROFESSIONAL_FEE = "professional_fee"
NOT_TO_COMPETE = "not_to_compete"
ROYALTY = "royalty"
IN_MONEY = "in_money"
IN_KIND = "in_kind"

_ONLY_A_NON_INDIVIDUAL_BUYER = (
    "Code 1037 is worded for a buyer other than an individual or a Hindu undivided family. Check it if this client is one.")

KINDS: dict[str, tuple[Kind, ...]] = {
    "194A": (
        Kind(sr.THRESHOLD_CLASS_ORDINARY, sr.THRESHOLD_CLASS_LABELS[sr.THRESHOLD_CLASS_ORDINARY], "1022"),
        Kind(sr.THRESHOLD_CLASS_BANK_DEPOSIT, sr.THRESHOLD_CLASS_LABELS[sr.THRESHOLD_CLASS_BANK_DEPOSIT], "1021"),
        Kind(sr.THRESHOLD_CLASS_BANK_DEPOSIT_SENIOR, sr.THRESHOLD_CLASS_LABELS[sr.THRESHOLD_CLASS_BANK_DEPOSIT_SENIOR], "1020"),
    ),
    "194J(B)": (
        Kind(PROFESSIONAL_FEE, "Fees for professional services", "1027"),
        Kind(NOT_TO_COMPETE, "A sum for not carrying on a business, or for not sharing know-how or the like", "1027"),
        Kind(ROYALTY, "Royalty, other than for a film", None,
             gap="The list of payment codes for this statement gives no code to a royalty other than a film's, although the section "
                 "charges one (s.393(1) Table Sl. No. 6(iii), Col. B (d)). Ask TRACES which code it takes before filing."),
    ),
    "194B": (
        Kind(IN_MONEY, "Winnings paid in money", "1058"),
        Kind(IN_KIND, "Winnings in kind, or money that does not cover the tax, the tax being paid before release", "1059"),
    ),
    "194R": (
        Kind(IN_MONEY, "A benefit or perquisite in money, the tax taken out of it", "1033"),
        Kind(IN_KIND, "A benefit in kind, or money that does not cover the tax, the tax being paid before release", "1034"),
    ),
    "194S": (
        Kind(IN_MONEY, "Consideration in money, the tax taken out of it", "1037", assumption=_ONLY_A_NON_INDIVIDUAL_BUYER),
        Kind(IN_KIND, "Consideration in kind or in exchange, the tax being paid before release", "1038"),
    ),
}

ALL_KINDS: tuple[str, ...] = tuple(dict.fromkeys(k.key for kinds in KINDS.values() for k in kinds))


def _section(section: Optional[str]) -> str:
    return str(section or "").strip().upper()


def kinds_of(section: Optional[str]) -> tuple[Kind, ...]:
    return KINDS.get(_section(section), ())


def kind_named(section: Optional[str], key: Optional[str]) -> Optional[Kind]:
    wanted = str(key or "").strip().lower()
    return next((k for k in kinds_of(section) if k.key == wanted), None) if wanted else None


def choices_for(section: Optional[str]) -> list[dict]:
    """What a screen offers for a section: the server's keys and words, so none spells its own. Empty where nothing hangs on it."""
    return [{"key": k.key, "label": k.label} for k in kinds_of(section)]


def problem(section: Optional[str], key: Optional[str]) -> Optional[str]:
    """Why a kind cannot be recorded under a section, in a person's words, or None."""
    if not str(key or "").strip() or kind_named(section, key) is not None:
        return None
    kinds = kinds_of(section)
    if not kinds:
        return f"Section {_section(section) or '(none)'} does not ask what the payment is, so leave that empty."
    return f"'{key}' is not one of the kinds of payment section {_section(section)} has. Choose one of: " + "; ".join(k.label for k in kinds) + "."


#: The one section whose kind is recorded on the SUPPLIER: what a supplier is paid for under s.194J(b) is the same at every bill. s.194A's
#: is the supplier's limit class, and the others are never a supplier's section (`residency.deduction_section_refusal`).
SUPPLIER_SECTION = "194J(B)"


def supplier_choices_for(section: Optional[str]) -> list[dict]:
    """What the supplier form offers: s.194J(b)'s kinds, and nothing for any other section."""
    return choices_for(section) if _section(section) == SUPPLIER_SECTION else []


def supplier_problem(section: Optional[str], key: Optional[str]) -> Optional[str]:
    """Why a supplier under `section` cannot carry this kind, or None. A kind recorded before the section is judged when the section arrives."""
    if not str(key or "").strip():
        return None
    if kind_named(SUPPLIER_SECTION, key) is None:
        return problem(SUPPLIER_SECTION, key)
    if section and _section(section) != SUPPLIER_SECTION:
        return (f"What a supplier is paid for is recorded only under section {SUPPLIER_SECTION}, and this supplier's section is "
                f"{_section(section)}. Take it off, or choose section {SUPPLIER_SECTION}.")
    return None


def recorded_for(section: Optional[str], stated: Optional[str], supplier: Optional[dict]) -> Optional[str]:
    """What a payment is, as anyone has said: on the deduction itself where it was typed with one, else on the supplier's record, and there
    only for the section the supplier is recorded under, because a supplier's kind says nothing about a payment under another."""
    if stated:
        return str(stated)
    key = _section(section)
    if not supplier or _section(supplier.get("tds_section")) != key:
        return None
    return (supplier.get("interest_threshold_class") if key == "194A" else supplier.get("tds_payment_kind")) or None


def limit_class(section: Optional[str], key: Optional[str]) -> Optional[str]:
    """The s.194A(3)(i) limit class a stated kind is, for the engine (`resolve_tds(threshold_class=...)`); None for every other section."""
    return str(key).strip().lower() if _section(section) == "194A" and kind_named("194A", key) else None
