"""Which accounts of a chart are the GST control accounts, output and input.

ONE ANSWER, MOVED HERE FROM `services/gst_return_service._gl_gst_movements`
(POST-A-090), because a second reader needed it: the nightly books check that
asks whether output tax fell while money received rose. Two readers each
deciding which accounts hold output tax is the drift this codebase keeps
recording, so the rule lives once and both call it.

THE RULE (unchanged from where it was):

  * by `system_account_key` first — `gst_output` is the one ledger for all three
    heads (keyed by migration 950), `gst_cgst`, `gst_sgst`, `gst_igst` a head's own
    (migrations 092/098 key them on Liability accounts only) and
    `INPUT_KEYS` are input credit: one ledger for all three heads (`gst_input`), or one per head (POST-B-176);
  * and ONLY where the key finds nothing on a side, by the name, kept apart by
    `account_type`: output tax is a Liability named "GST Output…", input credit
    an Asset named "GST Input…". A chart built by `coa_seed_service` carries
    these accounts with the key left NULL (observed on a live firm: `1301 GST
    Input Tax Credit` and `2002 GST Output Tax Payable`, both NULL-keyed), and a
    key-only lookup found none of them, so the return read zero output tax.

WHICH LEDGER A HEAD OF INPUT TAX IS POSTED TO is `InputLedgers`, and it chooses only among the accounts the rule above counts as input
credit, so nothing is posted to a ledger the tie-out does not read (POST-B-176, the owner's decision of 29-11-2026). A chart seeded from
today has one ledger per head, because CGST, SGST and IGST credit are three balances the law sets off in an order (CGST Act s.49(5)) and
one ledger cannot show them. A chart seeded before has one, and it goes on taking all three.

Pure: takes the chart rows, reads nothing.
"""
from __future__ import annotations

import re

from typing import Iterable, Mapping, Optional

OUTPUT_KEYS: frozenset[str] = frozenset({"gst_output", "gst_cgst", "gst_sgst", "gst_igst"})
#: A head's own output ledger that nobody has keyed ("GST Output - CGST"): a posting finds it by this, so the tie-out counts it.
_OUTPUT_HEAD = re.compile(r"output.*(cgst|sgst|igst)", re.IGNORECASE)
INPUT_KEY = "gst_input"
#: Each head's own input ledger, on a chart that keeps them apart. The cess has its own already (`gst_cess_input`) and is never in
#: this total: its credit pays only cess.
INPUT_HEAD_KEYS: Mapping[str, str] = {"CGST": "gst_input_cgst", "SGST": "gst_input_sgst", "IGST": "gst_input_igst"}
CESS_INPUT_KEY = "gst_cess_input"
INPUT_KEYS: frozenset[str] = frozenset({INPUT_KEY, *INPUT_HEAD_KEYS.values()})
#: The input ledger is searched for by this name only on a chart with no key on that side.
INPUT_NAME = "%GST Input%"


def output_and_input_ids(coa: Iterable[dict]) -> tuple[set[str], set[str]]:
    """(output-tax account ids, input-credit account ids) of these chart rows."""
    rows = list(coa)
    out_ids = {c["id"] for c in rows if c.get("system_account_key") in OUTPUT_KEYS or (
        not c.get("system_account_key") and c.get("account_type") == "Liability" and _OUTPUT_HEAD.search(c.get("account_name") or ""))}
    in_ids = {c["id"] for c in rows if c.get("system_account_key") in INPUT_KEYS}
    if not out_ids:
        out_ids = {c["id"] for c in rows
                   if c.get("account_type") == "Liability"
                   and "gst output" in (c.get("account_name") or "").lower()}
    if not in_ids:
        in_ids = {c["id"] for c in rows
                  if c.get("account_type") == "Asset"
                  and "gst input" in (c.get("account_name") or "").lower()}
    return out_ids, in_ids


def is_input_ledger(row: Mapping) -> bool:
    """One of the ledgers input credit is counted in: by its key, or by its name on a chart nobody has keyed. The cess's own ledger counts here."""
    key = row.get("system_account_key")
    return key in INPUT_KEYS or key == CESS_INPUT_KEY or (not key and "gst input" in (row.get("account_name") or "").lower())


def input_head_of(row: Mapping) -> Optional[str]:
    """The head an input ledger is for, by its key and then by its name ("GST Input Credit - CGST"), or None for one that takes all."""
    key = row.get("system_account_key")
    for head, head_key in INPUT_HEAD_KEYS.items():
        if key == head_key:
            return head
    name = (row.get("account_name") or "").upper()
    return next((head for head in INPUT_HEAD_KEYS if head in name), None)


class InputLedgers:
    """The input-credit ledgers of one client's chart: the client's own, then the firm's. `rows` are the ACTIVE ones, keyed where any
    is keyed and otherwise found by name."""

    def __init__(self, rows: Iterable[Mapping], client_id: Optional[str]):
        found = list(rows)
        own = [r for r in found if client_id and str(r.get("client_id") or "") == str(client_id)]
        self._tiers = (own, [r for r in found if not r.get("client_id")])

    def __bool__(self) -> bool:
        return any(self._tiers)

    def account_for(self, head: Optional[str]) -> Optional[str]:
        """The ledger this head goes to: its own, else the one that takes all three. NEVER ANOTHER HEAD'S: central tax booked to the
        State's ledger is credit the return cannot use as posted, so a chart missing one head answers None. `head` None asks for the
        ledger that takes all three, for the one posting that does not know the head (stock written off)."""
        for tier in self._tiers:
            by_head = {input_head_of(r): str(r["id"]) for r in reversed(tier)}
            chosen = by_head.get(head) or by_head.get(None)
            if chosen:
                return chosen
        return None
