"""The rules that draft a bank line by its words, and which of them may pass by themselves."""

from fastapi import HTTPException
from typing import Optional
from models.clearable import patch_dict
from services.audit_service import log_event
from services.named_row_ownership import customer_is_the_clients, vendor_is_the_clients
from core.authz import assert_client_access
from core.db_provider import privileged_for
from models.banking import MatchingRuleIn, MatchingRuleUpdateIn
from services.bank_entry_service import bank_entry_service
from services.trusted_rule_authority import WAITING_SENTENCE
from domain.banking import rules as bank_rules
from core import db_provider

_db = db_provider.request_db


# ─── Matching rules (Phase B.2.3) ─────────────────────────────────────────────
#
# A rule annotates the work queue with a suggested category / counter account /
# narration. It NEVER posts and never writes to a transaction on its own — the
# CA accepts the suggestion. Precedence is creation order (bank_matching_service
# orders by created_at), so the first rule that fires wins.
def _rule_or_404(db, firm_id: str, rule_id: str) -> dict:
    """Fetch a rule scoped to the caller's firm. 404 rather than 403 for a rule
    belonging to another firm — the caller learns nothing about its existence."""
    res = (privileged_for(db).table("bank_matching_rules").select("*")
           .eq("id", rule_id).eq("firm_id", firm_id).execute())
    rows = res.data or []
    if not rows:
        raise HTTPException(status_code=404, detail="Matching rule not found.")
    return rows[0]


def list_rules(*, client_id: str, current_user: dict):
    """Every rule for the client — INACTIVE ONES INCLUDED. The rules screen has
    to show a deactivated rule to let anyone reactivate it; the queue applies its
    own is_active filter (bank_matching_service.queue), so nothing is applied
    that shouldn't be. Ordered by PRECEDENCE — priority, then created_at — which
    is the order domain.banking.rules.by_precedence evaluates them in, so the
    screen shows which rule wins rather than merely when it was written."""
    assert_client_access(current_user, client_id)
    db = _db()
    res = (privileged_for(db).table("bank_matching_rules").select("*")
           .eq("firm_id", current_user["firm_id"]).eq("client_id", client_id)
           .order("priority").order("created_at").execute())
    rules = res.data or []
    # A trusted rule whose person can no longer let it post is NOT passing, and the screen must not say it is (POST-A-339). The
    # specific reason names a colleague's status and goes to the run summary; the screen gets the neutral sentence. A trusted rule
    # that does not say its GST waits too, and says that (POST-A-496).
    waiting = bank_entry_service.waiting_rule_ids(db, current_user["firm_id"], client_id) if any(
        x.get("is_trusted") for x in rules) else {}
    # Every rule that books money out to an expense ledger and says nothing about GST says so, trusted or not (POST-A-496): its
    # lines wait for a person until it does.
    kinds = bank_entry_service.account_types(db, current_user["firm_id"], [x.get("suggested_account_id") for x in rules])
    out = []
    for x in rules:
        if x.get("id") in waiting:
            x = {**x, "trusted_waiting": True, "trusted_waiting_reason": _why_a_trusted_rule_waits(waiting[x["id"]])}
        if bank_rules.rule_owes_a_gst_answer(x, kinds.get(x.get("suggested_account_id"))):
            x = {**x, "gst_answer_needed": True, "gst_answer_reason": bank_rules.GST_UNSTATED_ON_THE_RULE}
        out.append(x)
    return out


def _why_a_trusted_rule_waits(code: Optional[str]) -> str:
    """The sentence a caller is shown for a trusted rule that is not passing: its GST is not stated (POST-A-496), or else the
    neutral one about the person who trusted it (the specific reason names a colleague's status)."""
    return bank_rules.GST_UNSTATED_SWEEP if code == bank_rules.GST_UNSTATED_CODE else WAITING_SENTENCE


# Fields of MatchingRuleIn that mean "not stated" when None and whose column is
# NOT NULL DEFAULT. PostgREST inserts exactly the keys it is sent, so a JSON null
# is written as NULL and the default never applies; the key is left out instead.
# Migration 413 made `flags_tds_decision` NOT NULL DEFAULT false and the model
# kept `Optional[bool] = None` (so PATCH can tell "leave it" from "set it"):
# every create that did not send the flag -- every API caller, the demo seeder
# included; the rules screen always sends it -- answered 400 "A required value
# was missing". The same class as routers/clients._OMITTED_WHEN_NOT_STATED.
_RULE_KEYS_OMITTED_WHEN_NOT_STATED = ("flags_tds_decision", "suggested_is_interstate")


def _rule_fields(data: MatchingRuleIn) -> dict:
    """What POST /api/banking/rules writes of the request: its fields, less any
    that were not stated and whose column has a default. Returned as a spread
    source, not as the whole row, so the insert below stays a dict literal that
    tests/test_backend_columns_exist_pg.py can read the column names of."""
    fields = data.model_dump()
    for key in _RULE_KEYS_OMITTED_WHEN_NOT_STATED:
        if fields.get(key) is None:
            fields.pop(key, None)
    return fields


def create_rule(*, data: MatchingRuleIn, current_user: dict):
    assert_client_access(current_user, data.client_id)
    # BANK-11 step 3 — before the mock short-circuit, so the refusal is the same
    # in both modes. The model has already checked the TYPE; this is the PAIR.
    _refuse_an_unresolvable_party(data.model_dump())
    db = _db()
    # POST-A-373 — the party is asked when the rule is SAVED, not once for every line it is later applied to.
    _refuse_a_party_that_is_not_the_clients(db, current_user["firm_id"], data.model_dump())
    _refuse_a_rule_that_does_not_say_its_gst(db, current_user["firm_id"], data.model_dump())
    row = privileged_for(db).table("bank_matching_rules").insert(
        {"firm_id": current_user["firm_id"], **_rule_fields(data)}
    ).execute()
    # A new rule may cover lines already drafted from history or nothing.
    # Mark them for re-proposal; the screen redrafts in chunks on its next load.
    bank_entry_service.mark_stale(db, current_user["firm_id"], data.client_id)
    return (row.data or [{}])[0]


def update_rule(*, rule_id: str, data: MatchingRuleUpdateIn, current_user: dict):
    """Edit a rule, or toggle it with {"is_active": false}. Only the supplied
    fields change. client_id is NOT editable — moving a rule between clients
    would silently re-target every suggestion it has ever made."""
    db = _db()
    # POST-A-399. The rule form sends an emptied box as null (a narration phrase, an amount bound, the proposed ledger, category, narration or
    # GST rate), and the route read its body with `exclude_none`, so none of them could be taken away while the screen said "Rule saved".
    # `patch_dict` writes NULL for the fields MatchingRuleUpdateIn names in CLEARABLE; every other null still reads "not sent".
    rule = _rule_or_404(db, current_user["firm_id"], rule_id)
    assert_client_access(current_user, rule["client_id"])
    fields = patch_dict(data)
    # TRUSTED is the one place the product acts without a click (migration
    # 322, 09-bank-entries.md). Promoting needs banking.approve — a Manager or
    # Partner — and records WHO, because that person is the journal's
    # created_by for everything the rule passes. An Executive may write a
    # rule; only someone answerable for the books may let it post. Demoting
    # needs no more than editing the rule, and clears the record.
    if "is_trusted" in fields:
        if fields["is_trusted"]:
            from core.permissions import can_user
            if not can_user(current_user, "banking", "approve"):      # the per-person grid, as the sweep asks it
                raise HTTPException(
                    status_code=403,
                    detail="Only someone with Banking approval can let a rule pass entries by itself.")
            if not (rule.get("suggested_account_id") or fields.get("suggested_account_id")):
                raise HTTPException(
                    status_code=422,
                    detail="A trusted rule must name a ledger — it cannot pass an entry without one.")
            fields["trusted_by"] = current_user.get("id")
            fields["trusted_at"] = _now_iso()
        else:
            fields["trusted_by"] = None
            fields["trusted_at"] = None
    # An EXPLICIT null clears a CLEARABLE field (the GST rate among them: a rule stamped 18% by mistake would otherwise keep proposing an
    # input credit forever, and 0 is NOT the escape hatch, it positively means "this charge carries no GST"); an omitted one still means
    # "leave it".
    if not fields:
        return rule
    # A TRUSTED rule must keep naming a ledger, which only promotion used to ask: emptying the ledger box of one is refused (POST-A-399).
    if "suggested_account_id" in fields and not fields["suggested_account_id"] and fields.get("is_trusted", rule.get("is_trusted")):
        raise HTTPException(status_code=422, detail=(
            "A trusted rule must name a ledger — it cannot pass an entry without one. Stop trusting the rule first, or choose a ledger."))
    _refuse_a_cleared_rule_that_no_longer_holds(rule, fields)
    # The GST-rate/account pairing can only be judged against the MERGED rule —
    # the model sees the patch alone, and "rate supplied, account already stored"
    # is perfectly valid. Same rule as MatchingRuleIn and migration 254's CHECK:
    # a rate with no account to code the ex-tax amount to cannot be posted.
    merged = {**rule, **fields}
    if merged.get("suggested_gst_rate_bps") is not None and not merged.get("suggested_account_id"):
        raise HTTPException(
            status_code=422,
            detail=("A GST rate needs a ledger to code the amount to — "
                    "the split books the ex-tax amount there."))
    _refuse_an_unresolvable_party(merged)
    # POST-A-496 — asked when this edit changes what the rule books or how (its ledger, its GST, the direction it covers) or lets it
    # pass by itself: a rule stored before the question existed stays editable otherwise (a name, a priority, a switch off), and
    # its lines wait for a person meanwhile, so nothing posts without the answer.
    if any(k in fields for k in ("suggested_account_id", "suggested_gst_rate_bps", "txn_type")) or fields.get("is_trusted"):
        _refuse_a_rule_that_does_not_say_its_gst(db, current_user["firm_id"], merged)
    # POST-A-373 — only when this edit names a party: a rule whose stored party has since been deleted must still be editable (its name, its
    # ledger, its switch), and the day it is applied the line simply carries no tag, as before.
    if "payee_type" in fields or "payee_id" in fields:
        _refuse_a_party_that_is_not_the_clients(db, current_user["firm_id"], merged)
    row = (privileged_for(db).table("bank_matching_rules").update(fields)
           .eq("id", rule_id).eq("firm_id", current_user["firm_id"]).execute())
    # What the rule proposes may have changed; what it is trusted to do has not
    # changed which lines it covers, so only a payload edit re-proposes.
    # BANK-11: `priority`, `match_field`, `match_operator` and
    # `description_patterns` all change WHICH lines this rule covers or which
    # rule wins, so each of them re-proposes for the same reason the pattern
    # does. Leaving them out would show the CA an old draft under a new rule.
    # BANK-11 step 3 — the party travels on the draft, so changing it changes
    # what a CA is shown and has to re-propose like every other payload field.
    if any(k in fields for k in ("description_pattern", "description_patterns",
                                 "amount_min_paise", "amount_max_paise",
                                 "txn_type", "priority", "match_field", "match_operator",
                                 "suggested_account_id", "suggested_category",
                                 "suggested_gst_rate_bps", "suggested_is_interstate",
                                 "payee_type", "payee_id", "is_active",
                                 # D19 — the flag travels on the draft, so
                                 # turning it on or off changes what the CA is
                                 # shown and has to re-propose like the party.
                                 "flags_tds_decision")):
        bank_entry_service.mark_stale(db, current_user["firm_id"], rule["client_id"])
    return (row.data or [{}])[0]


def _refuse_a_cleared_rule_that_no_longer_holds(rule: dict, fields: dict) -> None:
    """A clear is judged against the MERGED rule by the create door's own shape (POST-A-399).

    Taking a box away can leave a rule the create door would never have accepted: no condition at all (it would fire on every line, and a
    trusted one would post them), nothing proposed, or a GST rate with no ledger. (A TRUSTED rule keeping its ledger is asked in
    `update_rule` itself, the one edit-side reader of the trusted flag.) Asked when the edit clears something or changes a condition, so a rule stored before a check existed stays editable otherwise.
    """
    # Asked when the edit clears something OR changes a condition (an emptied list of patterns, a type set back to "any"): either can leave
    # the rule with nothing to fire on (found by the independent review of POST-A-399's slice 4).
    touches_a_condition = any(k in fields for k in ("description_pattern", "description_patterns", "amount_min_paise", "amount_max_paise", "txn_type"))
    if not (touches_a_condition or any(v is None for k, v in fields.items() if k in MatchingRuleUpdateIn.CLEARABLE)):
        return
    from types import SimpleNamespace
    from models.banking import _validate_rule_shape
    merged = {**rule, **fields}
    keys = ("description_pattern", "description_patterns", "amount_min_paise", "amount_max_paise", "txn_type", "suggested_category",
            "suggested_account_id", "suggested_narration", "suggested_gst_rate_bps")
    try:
        _validate_rule_shape(SimpleNamespace(**{k: merged.get(k) for k in keys}))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


def _refuse_a_rule_that_does_not_say_its_gst(db, firm_id: str, rule: dict) -> None:
    """A rule that books money out to an expense ledger is saved only with its GST answer: a rate, or 0 for "carries none"
    (POST-A-496, the owner's answer (a) of 29-11-2026). Judged on the MERGED rule on an edit, for the GST pairing's reason above."""
    account_id = rule.get("suggested_account_id")
    if not account_id or rule.get("suggested_gst_rate_bps") is not None:
        return
    kind = bank_entry_service.account_types(db, firm_id, [account_id]).get(account_id)
    if bank_rules.rule_owes_a_gst_answer(rule, kind):
        raise HTTPException(status_code=422, detail=bank_rules.GST_UNSTATED_ON_THE_RULE)


def _refuse_an_unresolvable_party(rule: dict) -> None:
    """BANK-11 step 3, migration 404's CHECK said at the door.

    Judged on the MERGED rule for the GST pairing's reason: the model sees one
    patch, and "id supplied, type already stored" is perfectly valid. Both
    directions are refused because both produce a tag nothing can apply —
    `bank_payee_service.apply_rule_party` would silently drop it, and a rule
    that silently does nothing is worse than one that refuses to be saved.
    """
    from domain.banking.rules import PAYEE_TYPES_WITH_AN_ID
    ptype = (rule.get("payee_type") or "").strip().lower()
    pid = rule.get("payee_id") or None
    if pid and ptype not in PAYEE_TYPES_WITH_AN_ID:
        raise HTTPException(
            status_code=422,
            detail="A linked party must be a customer or a vendor. Use 'other' for a "
                   "party that is neither — it tags a name and no link.")
    if ptype in PAYEE_TYPES_WITH_AN_ID and not pid:
        raise HTTPException(
            status_code=422,
            detail=f"Choose the {ptype} this rule tags, or tag the party as 'other'.")


def _refuse_a_party_that_is_not_the_clients(db, firm_id: str, rule: dict) -> None:
    """POST-A-373 — a rule that tags a customer or a supplier names one of ITS OWN client's, asked when the rule is saved.

    The rule's create and update models check the pair's shape and nothing more, so a rule could be saved naming a party of another client
    (or of nobody) and failed later, once for every line it was applied to, with the failure swallowed as a soft one. The question is the one
    every other named row is asked (`services/named_row_ownership`): a party that is not this client's, one of another firm's and an invented
    id are all "That customer was not found." (404), so the answer does not say which it was. Nothing is asked of a rule that names no party
    or tags one as 'other' (a name and no link), and `_refuse_an_unresolvable_party` has already refused a type without an id and an id
    without a type.
    """
    ptype = (rule.get("payee_type") or "").strip().lower()
    pid = rule.get("payee_id") or None
    if not pid:
        return
    if ptype == "customer":
        customer_is_the_clients(db, firm_id, rule["client_id"], pid)
    elif ptype == "vendor":
        vendor_is_the_clients(db, firm_id, rule["client_id"], pid)


def _now_iso() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()


def delete_rule(*, rule_id: str, current_user: dict):
    """Remove a rule outright.

    THE DOCSTRING USED TO SAY a rule "has never written anything to the ledger,
    so there is nothing to preserve". That stopped being true when migration
    322 made a rule TRUSTABLE: a trusted rule passes entries by itself and
    `bank_entry_service` stamps `posted_by_rule_id` on every line it posted
    (`created_by = trusted_by`). So a rule can be the recorded reason a journal
    exists, and `ON DELETE SET NULL` means deleting it silently erases that
    reason from every one of those lines (BANK-12).

    Three things follow, and none of them is "refuse":
      * a rule that HAS posted is only deletable by someone who could have
        trusted it in the first place — `banking.approve`, a Manager or
        Partner. An Executive may write a rule; only someone answerable for
        the books may erase why a line posted.
      * the deletion is written to `audit_log` with the count, because after
        the delete nothing else records that the rule existed.
      * the response says how many lines lost their attribution, so a screen
        can say it rather than reporting a silent success.

    To keep a rule for later, deactivate it instead (PATCH is_active=false).
    """
    db = _db()
    rule = _rule_or_404(db, current_user["firm_id"], rule_id)
    assert_client_access(current_user, rule["client_id"])

    # The partial index on posted_by_rule_id (migration 322) makes this cheap,
    # and `count="exact"` with `limit(1)` asks the database for the number
    # rather than shipping the rows to count them here.
    #
    # AN UNREADABLE COUNT IS "UNKNOWN", NEVER ZERO (POST-A-342). It was zero, and the count decides whether an Executive may delete the
    # rule, so a failed read let the deletion through exactly where it is meant to be refused. Deleting is irreversible
    # (`ON DELETE SET NULL` erases the record of why each line posted), a retry is not, so a person who could not delete a rule that
    # posted lines is refused with a sentence until the count can be taken. Someone who may delete it whatever the count says is not
    # held up, and the audit entry and the answer then say the count was not known.
    posted: Optional[int] = None
    try:
        resp = (privileged_for(db).table("bank_transactions").select("id", count="exact")
                .eq("firm_id", current_user["firm_id"])
                .eq("posted_by_rule_id", rule_id).limit(1).execute())
        counted = getattr(resp, "count", None)
        if counted is None:
            raise ValueError("the response carried no count")      # a missing Content-Range is unknown, not zero
        posted = int(counted)
    except Exception as exc:                                       # noqa: BLE001 — reported; see above
        from core.observability import capture_soft_failure
        capture_soft_failure(exc, operation="banking.delete_rule.count", firm_id=current_user["firm_id"], rule_id=rule_id)

    from core.permissions import can_user
    may_delete_a_rule_that_posted = can_user(current_user, "banking", "approve")
    if posted is None and not may_delete_a_rule_that_posted:
        raise HTTPException(
            status_code=503,
            detail=("Could not check whether this rule has posted bank lines, and deleting one that has erases the record of why "
                    "they posted, so nothing was deleted. Try again in a moment, or ask someone with Banking approval, or deactivate the "
                    "rule instead."))
    if posted and not may_delete_a_rule_that_posted:
        raise HTTPException(
            status_code=403,
            detail=(f"This rule posted {posted} bank line{'s' if posted != 1 else ''} by "
                    f"itself, and deleting it erases the record of why they posted. "
                    f"Only someone with Banking approval can delete it — or deactivate it instead."))

    (privileged_for(db).table("bank_matching_rules").delete()
     .eq("id", rule_id).eq("firm_id", current_user["firm_id"]).execute())
    # AFTER the delete, because there is nothing left to read afterwards: the
    # whole rule goes into the audit entry, not merely its id.
    log_event(
        current_user["firm_id"], "bank_matching_rule", rule_id, "delete",
        actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
        old_data={**rule, "posted_lines_at_delete": posted},
    )
    return {"id": rule_id, "deleted": True, "posted_lines": posted}
