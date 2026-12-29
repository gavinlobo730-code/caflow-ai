"""
Where the fixed-asset register disagrees with the ledger, or with Schedule II.

WHY IT REPORTS AND REPAIRS NOTHING

    Every remedy here is a judgement. Repost the acquisition, delete the
    duplicate, re-link the bill, record the life, correct the rate or disclose
    it — which one is right depends on facts the ledger does not hold. So this
    states the finding and the endpoint that serves it offers no fix button.

WHY IT IS PURE

    Rows in, findings out. `routers/fixed_assets.py` calls it on demand from the
    Reports tab; `services/reconciliation_service.py` calls it in the nightly
    sweep and on "Verify Books" (FA-20). Those two were about to hold one copy
    each, over the same register, for the same client — and the second copy is
    always the one that stops being updated. Fetching stays at the callers,
    where the query and the paging rule are.

WHAT EACH CHECK MEANS, because none of them is self-evident from its name:

  * `no_acquisition_journal` — the register says the client owns a machine and
    no entry ever put it on the balance sheet. It arises when journal posting
    failed after the row was inserted: the router updates `journal_entry_id` in
    a SECOND statement, so a failure between the two leaves exactly this.
    NOT raised for an asset brought over with its own accumulated depreciation
    (`opening_position_date`, accounting-18): that one reaches the ledger through the
    opening balances and was never meant to have an acquisition entry.
  * `bill_capitalised_more_than_once` — migration 343's unique index stops it
    now, but rows created before it are unprotected, and the same bill's cost
    then sits in Fixed Assets twice while its payable is recorded once.
  * `capitalised_from_a_bill_that_is_gone` — `acquisition_mode = 'from_bill'`
    means the entry only RECLASSIFIED cost out of purchases; with the bill
    deleted, nothing supports the asset.
  * `depreciation_basis_departs_from_schedule_ii` (FA-02) — rows written before
    the rate was derived from Part C carry Income-tax Act block rates, which
    under-depreciate. NOT an error report: Part A expressly permits a different
    life or residual, provided it is disclosed.
  * `wdv_asset_has_no_stopping_point` (FA-13) — a reducing balance approaches
    its floor and never reaches it, so a row with no useful life and no salvage
    is still being charged years after the asset is worn out.

A DISPOSED ASSET IS NOT CHECKED FOR THE LAST TWO. Its basis is settled — the
gain or loss was computed from it — so a finding there is noise the CA cannot
act on.

TWO MORE ASK THE LEDGER ABOUT THE REGISTER, rather than the register about itself:

  * `disposed_asset_has_no_disposal_journal` (FA-20, POST-A-110) — the register says
    the asset was disposed of and the ledger holds no live disposal entry for it, so its
    cost and its accumulated depreciation are still on the balance sheet and no gain or
    loss reached the profit and loss account. The disposal route claims the row first and
    posts the journal second (compensating if the post fails), so a process that dies
    between the two leaves exactly this.
  * `acquisition_journal_has_no_asset` (FA-20, POST-A-110) — the opposite direction: a
    live acquisition entry (source `fixed_asset`: the cost entry `FA-ACQ-` or the reclassification `FA-CAP-`) whose
    asset is not in the register, so the cost sits in Fixed Assets with nothing behind it.
    A reversed entry, and a reversal itself, are not live and are not asked.

  These two need what the LEDGER holds, which only the caller can fetch, so they run
  only when the caller passes a `LedgerLinks`; without one they are not asked (and the
  response must not read as having been). Both callers pass one.

TWO MORE ASK THE CHART AND THE ACCUMULATED AMORTISATION LEDGER (POST-A-345), and run only when the caller passes
`AccumulatedLedgerFacts`:

  * `intangible_amortisation_in_the_shared_ledger` — an asset on the intangible line whose amortisation is still credited to
    the shared Accumulated Depreciation ledger, which presents on the tangible line. Warning: the books balance, two lines are
    out by the same amount, and the remedy is a Partner's posting.
  * `accumulated_amortisation_ledger_disagrees_with_register` — the ledger's credit balance against the live assets pointed at
    it, one finding per client, with the direction of the difference in words and nothing netted.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Iterable, Optional

from domain.fixed_assets import estimate, schedule_ii, value
from domain.money_sentence import rupee_text


#: The columns `register_findings` reads. Named here, beside the rule that
#: needs them, because BOTH callers fetch their own rows — the endpoint and the
#: reconciliation sweep — and a column added to one query and not the other
#: makes one of them quietly answer "clean" on a finding it could not see. A
#: check cannot judge what was never selected.
COLUMNS = (
    "id, asset_code, asset_name, purchase_cost_paise, accumulated_depreciation_paise, "
    "salvage_value_paise, journal_entry_id, acquisition_mode, purchase_bill_id, "
    "is_disposed, asset_category, depreciation_method, wdv_rate_percent, "
    "useful_life_years, opening_position_date, accumulated_account_id, "
    # POST-B-214, POST-A-953 (migration 949): whether the row is a part of another asset, and whether its life was revised part way.
    "component_of, purchase_date, estimate_from, estimate_accumulated_paise, "
    # POST-B-222 (migration 1002): what a revaluation moved the cost by, and any impairment.
    "revaluation_paise, impairment_paise"
)

#: Every `kind` `register_findings` can produce. DECLARED here rather than
#: rediscovered by each reader, because `services/reconciliation_service`
#: builds a check name as `fixed_asset_register.{kind}` and the Verify Books
#: screen needs a human label per NAME — so a kind added below with nothing
#: naming it renders to a CA as its own identifier. Pinned against the module's
#: own `"kind":` literals by
#: `tests/test_every_check_this_engine_emits_is_named.py`, so the declaration
#: cannot drift from the code it declares.
ALL_KINDS: tuple[str, ...] = (
    "depreciation_basis_departs_from_schedule_ii",
    "wdv_asset_has_no_stopping_point",
    "no_acquisition_journal",
    "bill_capitalised_more_than_once",
    "capitalised_from_a_bill_that_is_gone",
    "disposed_asset_has_no_disposal_journal",
    "acquisition_journal_has_no_asset",
    "intangible_amortisation_in_the_shared_ledger",
    "accumulated_amortisation_ledger_disagrees_with_register",
)


@dataclass(frozen=True)
class LedgerLinks:
    """What the ledger holds about one client's fixed assets, resolved by the caller.

    `disposal_journalled_asset_ids` are the `fixed_assets.id`s (as strings) with a LIVE disposal entry: source `asset_disposal`,
    not deleted, not reversed and not itself a reversal. `acquisition_journals` are the client's live acquisition entries
    (source `fixed_asset`, same liveness), each a dict with `id`, `source_id`, `reference_no` and `entry_date`. An EMPTY
    `disposal_journalled_asset_ids` is an answer ("no asset has one") and reports every disposed asset, so a caller that could
    not read the ledger must pass no `LedgerLinks` at all."""
    disposal_journalled_asset_ids: frozenset
    acquisition_journals: tuple


@dataclass(frozen=True)
class AccumulatedLedgerFacts:
    """What the chart and the ledger say about the Accumulated Amortisation ledger for one client (POST-A-345), resolved by the caller.

    `own_ledger_id` is None where the chart has no such ledger (nothing can be pointed at it, so neither check is asked).
    `own_ledger_credit_paise` is this client's credit balance of it, None where it could not be read (the disagreement is then not
    asked). `belongs_asset_ids` are the ids of live, undisposed assets that have no pointer and whose cost sits on the same Schedule III
    line as the ledger: the assets the reclassification would move. A caller that could not work any of this out passes no facts at all."""
    own_ledger_id: Optional[str]
    own_ledger_credit_paise: Optional[int]
    belongs_asset_ids: frozenset


def _is_the_rate_of_a_revised_life(asset: dict, rate: Decimal, classes) -> bool:
    """Whether a reducing-balance asset revised part way is on a life Part C gives, at the rate that ends it there from what it stood at then (POST-A-953): the
    rate for a whole life is not the one that takes what is left to its residual over what is left of it."""
    start, life = estimate.revised_from(asset), asset.get("useful_life_years")
    if not start or not life or not asset.get("purchase_date") or not any(c["useful_life_years"] == int(life) for c in classes):
        return False
    charged_on = int(value.as_charged(asset).get("purchase_cost_paise") or 0)
    return rate == estimate.reducing_balance_rate(int(asset.get("purchase_cost_paise") or 0), charged_on - int(asset["estimate_accumulated_paise"]), int(asset.get("salvage_value_paise") or 0),
                                                  estimate.months_left(asset["purchase_date"], int(life), start))


def schedule_ii_departure(asset: dict) -> Optional[dict]:
    """Whether this asset depreciates on a basis Schedule II does not prescribe.

    WHY THIS REPORTS AND DOES NOT CORRECT (FA-02)

    The stored `wdv_rate_percent` is what every charge the asset will ever
    produce is computed from, and rows written before the rate was derived from
    Schedule II Part C carry Income-tax Act block rates instead — Furniture at
    10%, Intangibles at 25% — every one of them under-depreciating.

    The obvious fix is a backfill migration. It is the wrong fix, and the
    statute is why: **Schedule II Part A expressly allows a company to use a
    different useful life or residual value**, provided the difference is
    DISCLOSED in the accounts and justified. So a rate that departs from the
    table is not necessarily an error — it may be a judgement somebody made and
    has to disclose. Nothing in this schema distinguishes the two, and a
    migration that rewrote them would silently overwrite the judgement, change
    the depreciation charge, and move the profit.

    So the departure is NAMED and the CA decides: correct it through
    PATCH /{asset_id} (wdv_rate_percent is a Tier C field), or keep it and
    disclose it.

    CONFORMING MEANS MATCHING ANY CLASS THE CATEGORY OFFERS, not the default.
    Schedule II gives several lives per category — a CA choosing "Plant and
    Machinery used in manufacture" over the category's first entry has picked
    from the table, not departed from it.

    A COMPONENT DEPARTS FROM NOTHING (POST-B-214). Part C Note 4(a): the life in Part C "is for whole of the asset", and that of a
    significant part "shall be determined separately", so there is no prescribed life for a part to be set against.
    """
    category = asset.get("asset_category")
    if category in schedule_ii.NOT_DEPRECIABLE or asset.get("component_of"):
        return None
    classes = schedule_ii.CATEGORIES.get(category or "")
    # A category Schedule II prescribes nothing for cannot be departed FROM.
    # Creation already refuses those without a figure (_no_statutory_basis).
    if not classes or all(c["useful_life_years"] is None for c in classes):
        return None

    method = (asset.get("depreciation_method") or "WDV")
    method = getattr(method, "value", method)
    if method == "SL":
        stored = asset.get("useful_life_years")
        if stored is None:
            return None
        if any(c["useful_life_years"] == int(stored) for c in classes):
            return None
        field, prescribed = "useful_life_years", sorted(
            {c["useful_life_years"] for c in classes if c["useful_life_years"]})
    else:
        stored = asset.get("wdv_rate_percent")
        if stored is None:
            return None
        stored_d = Decimal(str(stored)).quantize(Decimal("0.01"))
        if _is_the_rate_of_a_revised_life(asset, stored_d, classes):
            return None
        if any(c["wdv_rate_percent"] is not None
               and c["wdv_rate_percent"] == stored_d for c in classes):
            return None
        field, prescribed = "wdv_rate_percent", sorted(
            {float(c["wdv_rate_percent"]) for c in classes
             if c["wdv_rate_percent"] is not None})

    return {
        "kind": "depreciation_basis_departs_from_schedule_ii",
        "asset_code": asset.get("asset_code"),
        "asset_name": asset.get("asset_name"),
        "asset_category": category,
        "field": field,
        "stored": float(stored),
        "schedule_ii_prescribes": prescribed,
        "what_it_means": (
            f"This asset depreciates on a {field.replace('_', ' ')} of {stored}, "
            f"which is not one Schedule II Part C prescribes for '{category}'. "
            "That is ALLOWED — Part A permits a different useful life or residual "
            "value — but it must be disclosed in the accounts and justified. "
            "Correct it on the asset, or keep it and disclose it."),
    }


def wdv_with_no_stopping_point(asset: dict) -> Optional[dict]:
    """A reducing-balance asset with nothing to stop it (FA-13).

    `_wdv_residual_at_end_of_life` needs the row's own useful life to work out
    where the charge ends. Where there is no life recorded, the only terminal
    left is `salvage_value_paise` — and a reducing balance never reaches a
    salvage of zero, which is the column's default and what the form
    pre-fills. Such a row is charged for ever, in ever-smaller amounts, long
    after the asset is worn out.

    Reported rather than repaired, for the same reason FA-02's departure is:
    the life is a Schedule II Part C judgement about THIS asset, and writing
    one in from the category default would change the charge on a row a CA may
    have deliberately left open. Naming it costs a CA one edit; guessing it
    moves the profit.

    Not raised for Land (never depreciated), for a category Schedule II
    prescribes nothing for (there is no life to have recorded), or where the
    rate is 0.00 or the asset is already fully depreciated — none of those
    keeps charging.
    """
    category = asset.get("asset_category")
    if category in schedule_ii.NOT_DEPRECIABLE:
        return None
    method = asset.get("depreciation_method") or "WDV"
    method = getattr(method, "value", method)
    if method != "WDV":
        return None                    # SL divides by the life; it terminates
    if asset.get("useful_life_years"):
        return None
    classes = schedule_ii.CATEGORIES.get(category or "")
    if not classes or all(c["useful_life_years"] is None for c in classes):
        return None
    if int(asset.get("salvage_value_paise") or 0) > 0:
        return None                    # the salvage is the terminal
    rate = asset.get("wdv_rate_percent")
    if rate is None or Decimal(str(rate)) <= 0:
        return None                    # nothing is being charged
    stands = value.stands_at(asset)
    if int(asset.get("purchase_cost_paise") or 0) <= 0 or stands <= 0:
        return None
    prescribed = sorted({c["useful_life_years"] for c in classes
                         if c["useful_life_years"]})
    return {
        "kind": "wdv_asset_has_no_stopping_point",
        "asset_code": asset.get("asset_code"),
        "asset_name": asset.get("asset_name"),
        "wdv_rate_percent": float(rate),
        "prescribed_useful_life_years": prescribed,
        "amount_paise": stands,
        "what_it_means": (
            "This asset depreciates on the reducing balance with no useful life "
            "recorded and no salvage value, so nothing ever stops the charge — "
            "it keeps writing the asset down after it is fully depreciated. "
            "Record the useful life (Schedule II Part C gives "
            f"{', '.join(str(y) for y in prescribed)} year"
            f"{'s' if prescribed != [1] else ''} for this category) or a salvage "
            "value, and the charge will stop where Schedule II says it should."),
    }


def disposed_without_disposal_journal(asset: dict, links: LedgerLinks) -> Optional[dict]:
    """A disposed asset with no live disposal entry in the ledger (FA-20)."""
    if not asset.get("is_disposed"):
        return None
    if str(asset.get("id")) in links.disposal_journalled_asset_ids:
        return None
    return {
        "kind": "disposed_asset_has_no_disposal_journal",
        "asset_code": asset.get("asset_code"),
        "asset_name": asset.get("asset_name"),
        "amount_paise": value.stands_at(asset),
        "what_it_means": (
            "The register says this asset was disposed of and the ledger holds no disposal entry for it, so its cost and its "
            "accumulated depreciation are still on the balance sheet and no gain or loss has reached the profit and loss "
            "account. If the asset was not sold, take the sale back on the Disposal tab. If it was, take it back there and record "
            "it again, which posts the entry."),
    }


def acquisition_journals_without_an_asset(assets: list, links: LedgerLinks) -> list[dict]:
    """Live acquisition entries whose asset the register does not hold (FA-20)."""
    held = {str(a.get("id")) for a in assets}
    out = []
    for journal in links.acquisition_journals:
        if str(journal.get("source_id")) in held:
            continue
        reference = journal.get("reference_no")
        out.append({
            "kind": "acquisition_journal_has_no_asset",
            "journal_entry_id": journal.get("id"),
            "reference_no": reference,
            "entry_date": journal.get("entry_date"),
            "what_it_means": (
                f"The ledger holds {'the acquisition entry ' + reference if reference else 'an acquisition entry'} for an asset "
                "the register does not hold, so its cost sits in Fixed Assets with nothing behind it. Reverse the entry, or "
                "restore the asset if it was removed by mistake."),
        })
    return out


def amortisation_in_the_shared_ledger(asset: dict, facts: AccumulatedLedgerFacts) -> Optional[dict]:
    """An intangible asset whose amortisation is still credited to the shared ledger on the tangible line (POST-A-345)."""
    if asset.get("is_disposed") or asset.get("accumulated_account_id"):
        return None
    if str(asset.get("id")) not in facts.belongs_asset_ids:
        return None
    amount = value.gross_paise(asset) - value.stands_at(asset)
    return {
        "kind": "intangible_amortisation_in_the_shared_ledger",
        "asset_code": asset.get("asset_code"),
        "asset_name": asset.get("asset_name"),
        "amount_paise": amount,
        "what_it_means": (
            "This asset is on the intangible line of the balance sheet, and what it has been amortised is credited to the shared "
            "Accumulated Depreciation ledger, which is presented on the tangible line. Each line is then out by the same amount. "
            "Someone who may approve Accounting can move it from the Depreciation tab of the fixed-asset register." if amount else
            "This asset is on the intangible line of the balance sheet and has not been amortised yet, but its first month will be "
            "credited to the shared Accumulated Depreciation ledger, which is presented on the tangible line, unless someone who may approve Accounting points it "
            "at the Accumulated Amortisation ledger first (the Depreciation tab of the fixed-asset register)."),
    }


def accumulated_ledger_disagrees(assets: list, facts: AccumulatedLedgerFacts) -> Optional[dict]:
    """The Accumulated Amortisation ledger against the live assets pointed at it. One finding per client, not per asset (POST-A-345).

    An impairment is kept in the same ledger (POST-B-222), so it counts. A disposed asset is left out because its disposal debits the ledger it was pointed at for exactly its accumulated figure, so the
    ledger no longer holds it. The difference is named with its direction and NOT absorbed: an unexplained credit is often a trial
    balance mapped to this ledger by name, an unexplained shortfall a reclassification journal reversed by hand, and which it is, is
    the person's answer."""
    if facts.own_ledger_id is None or facts.own_ledger_credit_paise is None:
        return None
    pointed = sum(value.gross_paise(a) - value.stands_at(a) for a in assets
                  if not a.get("is_disposed") and str(a.get("accumulated_account_id") or "") == facts.own_ledger_id)
    held = facts.own_ledger_credit_paise
    if held == pointed:
        return None
    if held > pointed:
        direction = (f"holds {rupee_text(held - pointed)} more than the assets pointed at it account for. A trial balance "
                     "mapped to it by name, or an entry made by hand, is the usual cause.")
    elif held >= 0:
        direction = (f"holds {rupee_text(pointed - held)} less than the assets pointed at it account for. A reclassification "
                     "journal reversed or edited by hand is the usual cause.")
    else:
        direction = (f"is on the debit side by {rupee_text(-held)}, while the assets pointed at it account for a credit of "
                     f"{rupee_text(pointed)}. A reclassification journal reversed by hand, or an asset disposed of twice, is the "
                     "usual cause.")
    return {
        "kind": "accumulated_amortisation_ledger_disagrees_with_register",
        "amount_paise": abs(held - pointed),
        "what_it_means": (f"The Accumulated Amortisation ledger {direction} Nothing is netted here: look at its entries "
                          "and at the register, and correct whichever is wrong."),
    }


def accumulated_ledger_findings(assets: list, facts: Optional[AccumulatedLedgerFacts]) -> list[dict]:
    """Both Accumulated Amortisation checks over one client's register; none where the caller passed no facts (they were not asked)."""
    if facts is None:
        return []
    out = [f for f in (amortisation_in_the_shared_ledger(a, facts) for a in assets) if f]
    disagreement = accumulated_ledger_disagrees(assets, facts)
    return out + [disagreement] if disagreement else out


def register_findings(assets: Iterable[dict], live_bill_ids: set,
                      ledger: Optional[LedgerLinks] = None,
                      accumulated: Optional[AccumulatedLedgerFacts] = None) -> list[dict]:
    """Every finding over one client's register.

    `assets` are `fixed_assets` rows with the soft-deleted ones already
    excluded by the caller's query. `live_bill_ids` is the set of
    `purchase_bills.id` that still exist, which the caller resolves because
    only it has the database — passing an EMPTY set therefore reports every
    bill-backed asset as orphaned, so a caller that cannot resolve them must
    not call this rather than passing nothing. `ledger` is the same kind of
    fact about the journals (see `LedgerLinks`): None means the two checks
    that need it are not asked. `accumulated` is the same again for the Accumulated Amortisation ledger (POST-A-345): None means those
    two checks are not asked.
    """
    assets = list(assets)
    findings: list[dict] = []
    by_bill: dict[str, list[dict]] = {}

    for a in assets:
        # AN ASSET THAT ARRIVED WITH ITS OWN HISTORY HAS NO ACQUISITION JOURNAL BY
        # DESIGN (accounting-18, migration 456): the ledger carries it through the
        # opening balances and the register is the breakup of them, so reposting
        # an acquisition — the only remedy this finding could offer — would count
        # the cost twice. `opening_position_date` is the fact that says so, and an
        # ABSENT key reads as an ordinary asset, the direction that cannot hide a
        # real missing journal behind a narrow select.
        if not a.get("journal_entry_id") and not a.get("opening_position_date"):
            findings.append({
                "kind": "no_acquisition_journal",
                "asset_code": a.get("asset_code"),
                "asset_name": a.get("asset_name"),
                "amount_paise": int(a.get("purchase_cost_paise") or 0),
                "what_it_means": (
                    "This asset is in the register and no journal entry ever put "
                    "it on the balance sheet."),
            })
        if ledger is not None:
            unjournalled = disposed_without_disposal_journal(a, ledger)
            if unjournalled:
                findings.append(unjournalled)
        # A disposed asset's basis is settled — see the module docstring.
        if not a.get("is_disposed"):
            departure = schedule_ii_departure(a)
            if departure:
                findings.append(departure)
            no_terminal = wdv_with_no_stopping_point(a)
            if no_terminal:
                findings.append(no_terminal)
        if a.get("purchase_bill_id"):
            by_bill.setdefault(a["purchase_bill_id"], []).append(a)

    for bill_id, group in by_bill.items():
        if len(group) > 1:
            findings.append({
                "kind": "bill_capitalised_more_than_once",
                "purchase_bill_id": bill_id,
                "asset_codes": [x.get("asset_code") for x in group],
                "amount_paise": sum(int(x.get("purchase_cost_paise") or 0) for x in group),
                "what_it_means": (
                    "One purchase bill is capitalised as several assets, so its "
                    "cost is in Fixed Assets more than once."),
            })

    for bill_id, group in by_bill.items():
        if bill_id not in live_bill_ids:
            findings.append({
                "kind": "capitalised_from_a_bill_that_is_gone",
                "purchase_bill_id": bill_id,
                "asset_codes": [x.get("asset_code") for x in group],
                "what_it_means": (
                    "The entry only moved cost out of purchases; with the bill "
                    "deleted, nothing supports the asset."),
            })

    if ledger is not None:
        findings.extend(acquisition_journals_without_an_asset(assets, ledger))

    findings.extend(accumulated_ledger_findings(assets, accumulated))

    return findings
