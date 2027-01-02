"""Which registration's documents a GST return is built from (POST-B-091).

WHAT WAS WRONG
    A client may hold several GSTINs and each files its own GSTR-1 and GSTR-3B, but every document read of a return build was by
    client, so a return built "for" a second registration carried every registration's documents, and said so in a caveat. Since
    migration 793 each sales invoice, credit and debit note, purchase bill and purchase note names its registration (none named is the
    main one), so a return can be built from its own registration's documents.

WHAT IT IS
    A scope, opened by each build that is FOR one registration (`gst_return_service`'s GSTR-1, IFF, GSTR-3B and the GSTR-3B drill-down),
    inside which the document readers keep only the rows that belong to that registration (`domain/gst/registrations.belongs_to`). The
    same pattern as `gst_read_memo`: the readers are many and shared, and threading a registration through every one of them is how one
    of them would come to be missed. With no scope open, nothing is filtered, and every caller that is not a return build is unchanged.

    The client holds the registrations; the scope is opened with all of them, because a document with none named belongs to the first of
    them (the main registration, or for a client with no main GSTIN the first additional one), which only the whole list can say.

WHAT IT DOES NOT SPLIT
    What names no registration: bank lines declaring GST, fixed-asset disposals declaring GST, and the ledger (receipts, and Table 11's
    advances, do since migration 795). Those stay in the MAIN registration's return (the ITC reversal register and the bills of entry of imports too); `client_wide_sentence` is what an
    additional registration's return says about them.
"""
from __future__ import annotations

import contextvars
from contextlib import contextmanager
from typing import Iterator, Optional

from domain.gst import registrations as reg

_ACTIVE: contextvars.ContextVar[Optional[tuple[reg.Registration, tuple[reg.Registration, ...]]]] = contextvars.ContextVar(
    "gst_registration_scope", default=None)


@contextmanager
def building_for(registration: Optional[reg.Registration], regs: list[reg.Registration]) -> Iterator[None]:
    """Keep only `registration`'s documents in every read inside. None (a registration that could not be resolved) filters nothing."""
    if registration is None:
        yield
        return
    token = _ACTIVE.set((registration, tuple(regs)))
    try:
        yield
    finally:
        _ACTIVE.reset(token)


@contextmanager
def for_gstin(db, firm_id: str, client_id: str, gstin: Optional[str]) -> Iterator[Optional[reg.Registration]]:
    """Open the scope for the registration `gstin` names. A GSTIN the client does not hold, or a client that cannot be read, opens
    none: the build then reads every document as it did before this change, and the router has already refused a GSTIN it does not
    hold, so this is the path of a caller that asked for the client as a whole."""
    from services import client_gst_registration_service as svc
    try:
        regs = svc.held(db, firm_id, client_id)
    except Exception:  # noqa: BLE001 - a client that cannot be read is a build with no scope, as before
        regs = []
    wanted = (gstin or "").strip().upper()
    chosen = next((r for r in regs if r.gstin == wanted), None) if wanted else (regs[0] if regs else None)
    with building_for(chosen, regs):
        yield chosen


def current() -> Optional[reg.Registration]:
    """The registration the open scope is for, or None."""
    scope = _ACTIVE.get()
    return scope[0] if scope else None


def is_main() -> bool:
    """Whether the open scope is for the registration a document with none named belongs to (True with no scope open)."""
    scope = _ACTIVE.get()
    return scope is None or (bool(scope[1]) and scope[1][0].gstin == scope[0].gstin)


def keep(rows: list[dict]) -> list[dict]:
    """The rows that belong to the open scope's registration; every row with no scope open."""
    scope = _ACTIVE.get()
    if scope is None:
        return rows
    registration, regs = scope
    return [r for r in rows if reg.belongs_to(r.get("registration_gstin"), registration, list(regs))]


def client_wide_sentence() -> Optional[str]:
    """What the open scope's return does not carry (`registrations.documents_not_split_caveat`) and what its registration's record does not say
    (`registrations.not_recorded`), or None where there is neither and with no scope open."""
    scope = _ACTIVE.get()
    if scope is None:
        return None
    registration, regs = scope
    return " ".join(filter(None, (reg.documents_not_split_caveat(list(regs), registration.gstin), reg.not_recorded(registration)))) or None


def several() -> bool:
    """Whether the open scope is one of two or more registrations the client holds (False with no scope open)."""
    scope = _ACTIVE.get()
    return scope is not None and len([r for r in scope[1] if r.files_gstr1_and_3b]) > 1


def ledger_is_shared() -> bool:
    """Whether another registration's documents are in the same ledger: one that files the ordinary pair, or an Input Service Distributor, whose bills carry input GST and which files
    neither (POST-B-102). The books-against-ledger check is then the client's. Table 13 asks `several`, which a distributor is no part of."""
    scope = _ACTIVE.get()
    return scope is not None and any(r.gstin != scope[0].gstin and (r.files_gstr1_and_3b or r.registration_type == reg.ISD) for r in scope[1])


@contextmanager
def unscoped() -> Iterator[None]:
    """Read every registration's documents inside, whatever scope is open outside: for what is the CLIENT's, not one registration's."""
    token = _ACTIVE.set(None)
    try:
        yield
    finally:
        _ACTIVE.reset(token)


#: What a return for one of several registrations says about its books-against-ledger check (POST-B-091). The ledger is the client's
#: and is not split by registration, so the check compares all of the client's documents with it: one registration's share of them
#: could never agree with the whole ledger, and a difference it showed would be no difference at all.
LEDGER_IS_THE_CLIENTS = ("The ledger is not split by GST registration, so this check compares all of this client's documents, under "
                         "every registration, with the ledger. The figures of this return are this registration's share.")


def keep_by(rows: list[dict], field: str) -> list[dict]:
    """`keep` for a table that names its registration in another column (a 2B reconciliation's header carries it as `gstin`)."""
    scope = _ACTIVE.get()
    if scope is None:
        return rows
    registration, regs = scope
    return [r for r in rows if reg.belongs_to(r.get(field), registration, list(regs))]


def belongs_here(stored: Optional[str]) -> bool:
    """Whether a row storing `stored` as its registration belongs to the open scope's registration (True with no scope open)."""
    scope = _ACTIVE.get()
    if scope is None:
        return True
    registration, regs = scope
    return reg.belongs_to(stored, registration, list(regs))
