"""
Year End Notes to Accounts router — Phase 6.
Manages Notes to Financial Statements.
Auto-generates standard notes from GL data; supports manual placeholder notes.
Notes can be locked individually (immutable after locking).

Reference: Companies Act 2013, Schedule III — Notes to Accounts.
All monetary values: integer paise (BIGINT). Never float.
"""
import os
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from core.db_paging import fetch_all
from core.ist_clock import ist_fy_label
from domain.fixed_assets import value_disclosure
from domain.inventory import costing
from domain.reporting import fixed_asset_movement as fa_movement
from core.observability import capture_soft_failure
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from models.common import api_response
from core.permissions import rbac
from services.audit_service import audited
from services.audit_service import log_event
# M2 audit finding: every endpoint below resolved its engagement by firm_id
# alone (_get_engagement_db, live mode) or not checked its client at all
# (_mock_engagement, mock mode); list_notes, get_note and lock_note didn't
# resolve the engagement at all, applying only an inline firm_id filter on
# year_end_notes in live mode and no tenancy check whatsoever in mock mode.
# Delegates to year_end.py's own _assert_engagement_scope rather than a
# fifth copy of the same check.
from routers.year_end import _assert_engagement_scope
from domain.money_sentence import rupee_text
from services import fixed_asset_note_service
from services.ind_as_service import follows_ind_as

_USE_MOCK = not os.environ.get("SUPABASE_URL")

router = APIRouter(prefix="/year-end", tags=["year-end-notes"])

# Note types — auto-generated (at least partly computed from real data) vs
# manual placeholder. task #240 fix: gst_tds moved out of _AUTO_NOTE_TYPES --
# there is no FY-level GST/TDS payable aggregation function anywhere in the
# codebase (gst_return_service's GL-movement helpers are period-scoped, one
# GSTR-3B return at a time, not a financial year), so unlike fixed_assets/
# share_capital/loans it genuinely cannot be computed here. It now gets the
# same honest CA-input placeholder as related_party/contingent_liabilities
# instead of a plausible-looking fabricated number.
# accounting_policies is "auto" in the same limited sense as the others:
# part of it is read off the books (which depreciation methods the register
# actually uses, whether stock is tracked), and the rest is named as the
# CA's to complete. Schedule III, Division I, General Instructions require
# the notes to disclose significant accounting policies, and there was no
# such note at all.
_AUTO_NOTE_TYPES   = {"accounting_policies", "fixed_assets", "share_capital", "loans"}
_MANUAL_NOTE_TYPES = {"related_party", "contingent_liabilities", "gst_tds"}
_ALL_NOTE_TYPES    = _AUTO_NOTE_TYPES | _MANUAL_NOTE_TYPES

# ── Mock store ────────────────────────────────────────────────────────────────
# engagement_id → list of note dicts
_MOCK_NOTES: dict[str, list[dict]] = {}


# ── Request models ────────────────────────────────────────────────────────────

class NoteUpdateIn(BaseModel):
    title:   Optional[str] = None
    content: Optional[str] = None
    note_data: Optional[dict] = None


# ── Real-data computation for auto note types ─────────────────────────────────
# task #240 fix: these figures used to be hardcoded literal constants (e.g.
# gross_block_paise=80_000_00) regardless of the actual client/FY — a
# "Generate Notes" click produced numbers with no connection to the client's
# books at all, which could have ended up in a filed Balance Sheet. Below,
# each figure is either computed from real data or explicitly left blank
# with requires_ca_review=True (the same honest-placeholder pattern already
# used for related_party/contingent_liabilities) — never a plausible-looking
# fabricated number.

#: The Schedule III Division I fixed-assets note is a MOVEMENT, not a snapshot,
#: and the arithmetic now lives in `domain/reporting/fixed_asset_movement.py` —
#: the fixed-asset module's own Reports tab needs the same answer (FA-15) and
#: two screens needing one answer is the point at which a third implementation
#: gets written. This module still fetches, still reads the ledger's own charge
#: and still writes the note; it no longer knows how to add the columns up.
_FA_MOVEMENT_KEYS = fa_movement.MOVEMENT_KEYS
_fy_window = fa_movement.fy_window


#: Moved to domain/reporting/fixed_asset_movement.py with the movement itself
#: (FA-15): the fixed-asset Reports tab needs the same ledger figure to state
#: the same difference, and a router importing another router's private
#: function is not a shared implementation, it is a shortcut to one.
_depreciation_charge_from_the_gl = fa_movement.posted_depreciation_paise


def _compute_fixed_assets_note_data(db, firm_id: str, client_id: str, fy_end: Optional[str]) -> dict:
    """The Schedule III fixed-assets note: a movement table per asset class.

    THREE THINGS THIS USED TO GET WRONG (FA-05)

      1. The charge was the THEORETICAL annual figure for every asset on the
         register, not what had been posted — see
         `_depreciation_charge_from_the_gl`.
      2. It filtered `is_disposed = False`, so an asset SOLD during the year
         vanished from the gross block entirely instead of appearing as a
         deduction. Last year's closing then did not tie to this year's opening,
         and the reader has no way to see why.
      3. There were no additions or deductions columns at all — four closing
         figures and nothing to reconcile them with.

    WHAT IS COMPUTED AND WHAT IS REFUSED

    The gross-block movement comes from the REGISTER, which holds every fact it
    needs: a purchase date, a cost, and — on a disposed row — the disposal date
    and the accumulated depreciation it carried out with it.

    The CHARGE comes from the ledger, and the per-CLASS split of it comes from
    the register's own record of what each asset was charged this year
    (`accumulated_depreciation_paise` less `depreciation_fy_start_accum_paise`,
    which the posting path writes). That record only speaks for the asset's
    CURRENT depreciation FY, so a note generated for an earlier year gets the
    total from the ledger and a named gap instead of a fabricated split. The two
    are also compared: where the classes do not sum to the ledger's figure, the
    difference is stated rather than absorbed.
    """
    if db is None:
        return {
            "gross_block_paise": 0, "accumulated_dep_paise": 0,
            "net_block_paise": 0, "depreciation_charge_paise": 0,
            "classes": [], "note_type": "fixed_assets", "is_auto_generated": True,
            "requires_ca_review": True,
            "review_note": "Fixed assets register unavailable — figures require manual entry.",
        }

    fy_start, fy_last = _fy_window(fy_end)
    # EVERY asset, disposed included — see (2) above. A soft-deleted one is a
    # row created by mistake (migration 351) and was never in the register.
    movement, disclosures = fixed_asset_note_service.movement_of(db, firm_id, client_id, fy_end, label="year_end_notes.fixed_assets")
    totals = movement.totals

    posted = (_depreciation_charge_from_the_gl(db, firm_id, client_id, fy_start, fy_last)
              if fy_start else None)
    gaps = fa_movement.movement_gaps(movement, posted)

    return {
        # The four the note has always carried, so nothing downstream breaks —
        # but the charge is now what was POSTED where the ledger could say.
        "gross_block_paise":        totals["closing_gross_paise"],
        "accumulated_dep_paise":    totals["closing_accum_paise"],
        "net_block_paise":          totals["closing_net_paise"],
        "depreciation_charge_paise": posted if posted is not None else totals["charge_paise"],
        # And the movement, which is what Schedule III actually asks for.
        "financial_year": movement.financial_year,
        "classes": movement.classes,
        "totals": totals,
        "posted_depreciation_paise": posted,
        "note_type": "fixed_assets",
        "is_auto_generated": True,
        # A revaluation or an impairment and what the Standards ask to be said of it (POST-B-222).
        **({"disclosures": disclosures} if disclosures else {}),
        **({"requires_ca_review": True, "statutory_gaps": gaps} if gaps else {}),
    }


def _rupees(paise: int) -> str:
    """Paise as a plain rupee figure for a sentence a CA reads. "Rs", not the sign: this text is stored in a note that is printed on a
    PDF page, which cannot draw the sign. A negative figure is written in words, never "Rs -5.00"."""
    return rupee_text(paise, "Rs ")


#: How each AS-2 paragraph 16 formula is worded in a sentence a CA reads. Keyed by `costing.METHODS` and nothing
#: else: tests/test_accounting_policies_note.py asserts every member has an entry, so a formula added there fails
#: that test and does not arrive as a note that quietly describes the weighted average. The moving-average sentence
#: is the one this note has always carried and is deliberately unchanged.
_INVENTORY_BASIS_NAME = {
    costing.MOVING_AVERAGE: "moving average",
    costing.FIFO: "first-in, first-out",
}
_INVENTORY_SENTENCE = {
    costing.MOVING_AVERAGE: (
        "Inventories — valued on the moving average cost basis, which is how "
        "stock movements are costed in these books."
    ),
    costing.FIFO: (
        "Inventories — cost is assigned on the first-in, first-out (FIFO) formula "
        "(AS-2 paragraph 16), which is how stock issues are costed in these books."
    ),
}
_INVENTORY_FORMULA_INPUT = "Inventory cost formula (AS-2 paragraph 16)"
_INVENTORY_CHANGE_INPUT = "Effect of the change in the inventory cost formula (AS-5 paragraph 32)"


def _dmy(iso: Optional[str]) -> str:
    """An ISO date as dd-mm-yyyy for a sentence; anything unreadable is returned as given."""
    text = str(iso or "")[:10]
    parts = text.split("-")
    return f"{parts[2]}-{parts[1]}-{parts[0]}" if len(parts) == 3 else text


def _formula_name(method: str) -> str:
    return _INVENTORY_BASIS_NAME.get(method) or costing.METHOD_LABELS.get(method, method)


def _only_movements_a_formula_priced(query):
    """The query without the movement types no cost formula priced (`costing.MOVEMENT_TYPES_THAT_PRICE_NOTHING`)."""
    for movement_type in costing.MOVEMENT_TYPES_THAT_PRICE_NOTHING:
        query = query.neq("movement_type", movement_type)
    return query


def _movement_dates_by_formula(
    db, firm_id: str, client_id: str, fy_start: str, fy_end: str,
) -> dict:
    """For each cost formula that priced a stock movement DATED IN THIS YEAR: `[first_date, last_date_or_None]`.

    `inventory_stock_ledger.costing_method` is stamped on every row (migration 394), so which formula priced a
    year is a fact about that year's movements and not about the client's policy as it stands today, which is
    what a switch after the year-end would make a different thing. Four reads at most, each a single row,
    because what a note needs is a date and not the movements: the first date for each formula, and the last
    only when more than one formula appears (to tell a clean change from documents dated either side of it).
    The table is named in each query as a literal, for tests/test_backend_columns_exist_pg.

    A MOVEMENT NO FORMULA PRICED IS NOT COUNTED. "Stamped on every row" is true of the column and not of the
    pricing: a godown transfer (migration 398) issues nothing, and its two rows carry whatever the column holds,
    which for every transfer on file is the NOT NULL DEFAULT 'moving_average' (the writer did not stamp one).
    Counting them read a FIFO client with one transfer in the year as having changed its accounting policy, in
    a note a CA signs (AS-5 paragraphs 29 and 32). They are left out of both reads by movement type, which
    protects history as well as new rows, because nothing is back-filled.
    """
    seen: dict = {}
    for method in costing.METHODS:
        first = (_only_movements_a_formula_priced(
                     db.table("inventory_stock_ledger").select("movement_date")
                     .eq("firm_id", firm_id).eq("client_id", client_id)
                     .eq("costing_method", method))
                 .gte("movement_date", fy_start).lte("movement_date", fy_end)
                 .order("movement_date").limit(1)
                 .execute().data or [])
        if first:
            seen[method] = [str(first[0].get("movement_date"))[:10], None]
    if len(seen) > 1:
        for method in seen:
            last = (_only_movements_a_formula_priced(
                        db.table("inventory_stock_ledger").select("movement_date")
                        .eq("firm_id", firm_id).eq("client_id", client_id)
                        .eq("costing_method", method))
                    .gte("movement_date", fy_start).lte("movement_date", fy_end)
                    .order("movement_date", desc=True).limit(1)
                    .execute().data or [])
            seen[method][1] = str(last[0].get("movement_date"))[:10] if last else seen[method][0]
    return seen


def _decide_inventory_formula(seen: dict, recorded: Optional[str], recorded_known: bool) -> dict:
    """Which cost formula the note may state for the year, from what the ledger shows and what the client records.

    Pure. AS-2 paragraph 16 permits two formulas and AS-5 paragraphs 29 and 32 govern changing one, so the answer
    is one of four, and they are told apart because the note says something different for each:

      * `ledger`   — exactly one formula priced the year's movements. Stated, with no caveat. If the client's
                     CURRENTLY RECORDED formula differs, a switch was recorded after those movements and the
                     note says so rather than describing the year by today's policy.
      * `change`   — two formulas priced movements dated in the year. A change of accounting policy, stated with
                     its dates and flagged for the CA: the effect is not a figure this module can compute.
                     `interleaved` when the dates overlap (a document entered after the change, dated before
                     it), where the date the change took effect cannot be read off the ledger.
      * `recorded` — no movement in the year to read it from (or the year is not known), so it is the client's
                     recorded formula, said to be exactly that. A client with NOTHING recorded is the exception
                     and is not caveated: no recorded formula means every issue was priced at the weighted
                     average, because it was the only formula the product had (costing.UNRECORDED_MEANS), which
                     is a fact about the books and not a reading of a setting.
      * `unavailable` — nothing could be read, so nothing is asserted.
    """
    recorded_formula = costing.method_for(recorded) if recorded_known else None
    base = {"source": "unavailable", "formula": None, "change": None,
            "recorded_formula": recorded_formula, "recorded_differs": False, "caveat": False}
    if len(seen) == 1:
        (formula,) = seen
        return {**base, "source": "ledger", "formula": formula,
                "recorded_differs": recorded_known and recorded_formula != formula}
    if len(seen) > 1:
        ordered = sorted(seen, key=lambda m: seen[m][0])
        clean = len(ordered) == 2 and seen[ordered[0]][1] < seen[ordered[1]][0]
        return {**base, "source": "change", "change": {
            "formulas": ordered,
            "last_movement_on_earlier_formula": seen[ordered[0]][1],
            "first_movement_on_later_formula": seen[ordered[1]][0],
            "interleaved": not clean,
        }}
    if not recorded_known:
        return base
    return {**base, "source": "recorded", "formula": recorded_formula,
            "caveat": bool((recorded or "").strip())}


def _inventory_cost_formula(
    db, firm_id: str, client_id: str, fy_start: Optional[str], fy_end: Optional[str],
    recorded: Optional[str], recorded_known: bool,
) -> dict:
    """The inventory cost formula for the note: `{"data": {...keys of the note's data...}, "ca_input": [...]}`.

    A ledger that cannot be read asserts NOTHING and puts the formula on the CA's list: the sentence this note
    used to carry was true by construction, and with a second formula it is true only of a client that has not
    chosen the other one.
    """
    seen: dict = {}
    if fy_start and fy_end:
        try:
            seen = _movement_dates_by_formula(db, firm_id, client_id, fy_start, fy_end)
        except Exception as exc:
            capture_soft_failure(exc, operation="accounting_policies.inventory_formula",
                                 firm_id=firm_id, client_id=client_id)
            return _formula_result(_decide_inventory_formula({}, recorded, False), unreadable=True)
    return _formula_result(_decide_inventory_formula(seen, recorded, recorded_known))


def _formula_result(decision: dict, unreadable: bool = False) -> dict:
    change = decision["change"]
    formula = decision["formula"]
    if change:
        basis = ", then ".join(_formula_name(m) for m in change["formulas"])
    else:
        basis = _formula_name(formula) if formula else None
    ca_input = []
    if formula is None and (change is None):
        ca_input.append(_INVENTORY_FORMULA_INPUT)
    if change:
        ca_input.append(_INVENTORY_CHANGE_INPUT)
    return {
        "data": {
            "inventory_valuation_basis": basis,
            "inventory_cost_formula": formula,
            "inventory_cost_formula_source": decision["source"],
            "inventory_cost_formula_change": change,
            "inventory_recorded_cost_formula": decision["recorded_formula"],
            "inventory_cost_formula_is_as_recorded_only": decision["caveat"],
            "inventory_cost_formula_unreadable": unreadable,
        },
        "ca_input": ca_input,
    }


def _inventory_policy_sentences(data: dict) -> list[str]:
    """The inventory sentence(s) of the policies note, from the data `_inventory_cost_formula` produced."""
    if not data.get("inventory_is_stock_tracked"):
        return []
    change = data.get("inventory_cost_formula_change")
    formula = data.get("inventory_cost_formula")
    if change:
        earlier, later = change["formulas"][0], change["formulas"][1]
        if change["interleaved"]:
            return [(
                f"Inventories — both the {_formula_name(earlier)} and the {_formula_name(later)} cost formulas priced "
                f"stock movements dated within this year, and their dates overlap (a document entered after the change "
                f"was dated before it), so the date the change took effect cannot be read from the ledger. Which "
                f"formula applied from which date requires the CA's input (AS-5 paragraphs 29 and 32)."
            )]
        return [(
            f"Inventories — the cost formula changed during the year (AS-5 paragraphs 29 and 32). Stock movements "
            f"dated up to {_dmy(change['last_movement_on_earlier_formula'])} were costed on the "
            f"{_formula_name(earlier)} formula and those from {_dmy(change['first_movement_on_later_formula'])} on the "
            f"{_formula_name(later)} formula; the change is prospective and no earlier period has been re-costed. The "
            f"effect of the change on the financial statements is not computed here and requires the CA's input."
        )]
    if formula is None:
        return [(
            "Inventories — the cost formula (AS-2 paragraph 16) could not be established from the books, so it "
            "requires the CA's input."
        )]
    sentence = _INVENTORY_SENTENCE.get(formula) or (
        f"Inventories — cost is assigned on the {_formula_name(formula)} formula (AS-2 paragraph 16)."
    )
    if data.get("inventory_cost_formula_is_as_recorded_only"):
        sentence += (
            " This is the formula currently recorded for the client; it has not been confirmed against a "
            "stock movement dated in this year."
        )
    recorded_now = data.get("inventory_recorded_cost_formula")
    if data.get("inventory_cost_formula_source") == "ledger" and recorded_now and recorded_now != formula:
        sentence += (
            f" The formula now recorded for this client is {_formula_name(recorded_now)}, which differs from the "
            f"one that costed this year's stock movements; the CA should confirm the date from which it applies."
        )
    return [sentence]


def _compute_accounting_policies_data(
    db, firm_id: str, client_id: str, fy_end: Optional[str], *, fy_start: Optional[str] = None,
) -> dict:
    """What the books themselves say about the entity's accounting policies.

    Schedule III, Division I, General Instructions require the notes to
    disclose the significant accounting policies. Most of them are the CA's
    JUDGEMENTS — revenue recognition, employee benefits, provisions, taxes on
    income — and the system has no basis whatever for asserting them.

    Two it genuinely knows, because they are facts about how these books were
    kept rather than opinions about them:

      * DEPRECIATION — every row in fixed_assets carries its own
        depreciation_method (SL or WDV, models/accounting.DepreciationMethod),
        so the methods actually in use are read off the register rather than
        assumed. The Fixed Assets note used to assert "Written Down Value
        method" as flat text for every client, which is simply false for any
        client whose assets are on straight line.
      * INVENTORY — the cost formula (AS-2 paragraph 16). It was moving
        average "by construction", and has not been since migration 394 made
        FIFO a client policy (INV-02): the note now says which formula priced
        THIS YEAR's movements, read from the stamp every stock-ledger row
        carries, and says so when two did (POST-A-108; the helpers above).

    Everything else is left explicitly blank for the CA, following the pattern
    task #240 established for gst_tds: an honest placeholder, never a
    plausible-looking fabrication. A policies note is the WORST place to
    invent text, because it reads as boilerplate — nobody re-reads it, and it
    ends up attached to a filed AOC-4 asserting a policy the client does not
    follow.
    """
    # Judgements no ledger can answer. Named individually so the CA is
    # prompted for each rather than handed one blank box.
    ca_input_required = [
        "Basis of preparation and compliance with applicable accounting standards",
        "Revenue recognition",
        "Employee benefits",
        "Provisions, contingent liabilities and contingent assets",
        "Taxes on income, including deferred tax",
        "Borrowing costs",
        "Impairment of assets",
    ]
    blank = {
        "entity_type": None,
        "depreciation_methods": [],
        "has_fixed_assets": False,
        "revalued_classes": [],
        "has_impairment": False,
        "inventory_is_stock_tracked": False,
        "inventory_valuation_basis": None,
        "inventory_cost_formula": None,
        "inventory_cost_formula_change": None,
        "has_foreign_currency_transactions": False,
        "follows_ind_as": False,
        "ca_input_required": ca_input_required,
        "note_type": "accounting_policies",
        "is_auto_generated": True,
        # Always true, whatever was derived. The derived policies are a
        # starting point the CA confirms, not a disclosure the software makes
        # on their behalf.
        "requires_ca_review": True,
    }
    if db is None:
        blank["review_note"] = (
            "Books unavailable — every accounting policy requires the CA's input."
        )
        return blank

    data = dict(blank)

    # Each read is written out in full rather than through a helper taking the
    # table name as a parameter. A dynamic table name is invisible to
    # tests/test_backend_columns_exist_pg, which checks every backend query
    # against the real schema — and CLAUDE.md's whole point about renaming a
    # column is that the breakage is silent. Four explicit queries the checker
    # can read beat one tidy helper it cannot.
    #
    # Each is guarded on its own: a table this deployment lacks, or an
    # unreachable one, must not fail note generation. The note is still useful
    # with fewer derived policies, and every policy it cannot derive is named
    # for the CA anyway.
    # The client's recorded cost formula rides on the same read as its entity type (one round trip). Whether the
    # row was READ matters as much as what it says: a client whose row could not be read may be on FIFO, and the
    # inventory sentence below asserts nothing it cannot support.
    recorded_cost_formula: Optional[str] = None
    client_row_read = False
    extra_inputs: list[str] = []
    try:
        entity = (db.table("clients").select("id, entity_type, inventory_costing_method, accounting_framework, ind_as_from_fy")
                  .eq("firm_id", firm_id).eq("id", client_id)
                  .execute().data or [])
        if entity:
            data["entity_type"] = entity[0].get("entity_type")
            data["follows_ind_as"] = bool(fy_end) and follows_ind_as(entity[0], ist_fy_label(str(fy_end)[:10]))
            recorded_cost_formula = entity[0].get("inventory_costing_method")
            client_row_read = True
    except Exception as exc:
        capture_soft_failure(exc, operation="accounting_policies.entity_type",
                             firm_id=firm_id, client_id=client_id)

    try:
        # FA-12. `id` is in the projection because it is the cursor: paging
        # reads it off the last row of each page, and a select list without it
        # works perfectly until the thousandth asset and then cannot advance.
        assets = fetch_all(
            lambda: (db.table("fixed_assets").select("id, depreciation_method, asset_category, revalued_on, impairment_paise")
                     .eq("firm_id", firm_id).eq("client_id", client_id)
                     .eq("is_disposed", False)),
            label="year_end_notes.depreciation_methods")
    except Exception as exc:
        capture_soft_failure(exc, operation="accounting_policies.depreciation_methods",
                             firm_id=firm_id, client_id=client_id)
        assets = []
    if assets:
        data["has_fixed_assets"] = True
        data["depreciation_methods"] = sorted(
            {a.get("depreciation_method") for a in assets if a.get("depreciation_method")}
        )
        data["revalued_classes"] = sorted({str(a.get("asset_category") or "Other") for a in assets if a.get("revalued_on")})
        data["has_impairment"] = any(int(a.get("impairment_paise") or 0) for a in assets)

    try:
        catalogue = (db.table("service_catalogue").select("kind")
                     .eq("firm_id", firm_id).eq("client_id", client_id)
                     .execute().data or [])
    except Exception as exc:
        capture_soft_failure(exc, operation="accounting_policies.inventory_basis",
                             firm_id=firm_id, client_id=client_id)
        catalogue = []
    if any(i.get("kind") == "good" for i in catalogue):
        data["inventory_is_stock_tracked"] = True
        formula = _inventory_cost_formula(db, firm_id, client_id, fy_start, fy_end,
                                          recorded_cost_formula, client_row_read)
        data.update(formula["data"])
        extra_inputs += formula["ca_input"]

    # Multi-currency is dormant for most clients (migration 147 defaults
    # txn_currency to INR), so this is normally False and the policy is
    # omitted rather than stated as "nil".
    #
    # txn_currency is on journal_LINES, not journal_entries — migration 147
    # adds it to the line because the rate is frozen per leg. Reading it off
    # the entry compiles, returns nothing, and reports "no foreign currency"
    # for every client in the practice; the backend column checker caught
    # that, which is the whole reason these queries are written out where it
    # can see them.
    #
    # Filtered and limited server-side rather than fetched and scanned: this
    # answers a yes/no question, and CLAUDE.md's reporting rule is that what
    # crosses the wire is proportional to the ANSWER, not to the ledger.
    # txn_currency is NOT NULL DEFAULT 'INR' (migration 147), so neq is safe
    # here — no row can carry a NULL for the comparison to swallow.
    try:
        foreign = (db.table("journal_lines")
                   .select("txn_currency, journal_entries!inner(client_id, firm_id)")
                   .eq("journal_entries.firm_id", firm_id)
                   .eq("journal_entries.client_id", client_id)
                   .neq("txn_currency", "INR")
                   .limit(1)
                   .execute().data or [])
    except Exception as exc:
        capture_soft_failure(exc, operation="accounting_policies.foreign_currency",
                             firm_id=firm_id, client_id=client_id)
        foreign = []
    if foreign:
        data["has_foreign_currency_transactions"] = True
        extra_inputs.append("Foreign currency transactions and translation")
    if extra_inputs:
        data["ca_input_required"] = ca_input_required + extra_inputs
    return data


#: The notes cite the Accounting Standards by number (AS-2, AS-5, AS-18, AS-29). For a company that follows Ind AS each has an Ind AS
#: counterpart whose text is not held here, so the citation is left for the CA to replace and is not guessed (POST-B-342).
_AS_CITATIONS_IN_IND_AS_NOTES = ("This company is recorded as following Ind AS. The notes prepared here cite the Accounting Standards (AS), so each "
                                 "such citation is to be replaced by the CA with the Ind AS that applies.")


def _measured_at(policies: dict) -> str:
    return value_disclosure.measured_at(policies.get("revalued_classes") or [], bool(policies.get("has_impairment")))


def _accounting_policies_text(data: dict) -> str:
    """The note as a CA would read it: what the books show, then what is
    still needed. Derived policies are stated as derived; the rest are named
    as outstanding rather than filled with boilerplate."""
    _METHOD_NAMES = {"SL": "Straight Line", "WDV": "Written Down Value"}
    lines: list[str] = []

    if data.get("has_fixed_assets"):
        methods = [_METHOD_NAMES.get(m, m) for m in data.get("depreciation_methods") or []]
        if len(methods) == 1:
            lines.append(
                f"Depreciation — fixed assets are {_measured_at(data)}. "
                f"Depreciation is provided on the {methods[0]} method, "
                f"read from the fixed assets register."
            )
        elif len(methods) > 1:
            # Worth saying plainly: mixed methods within one register are
            # legitimate but a CA should be able to see it at a glance.
            lines.append(
                f"Depreciation — fixed assets are {_measured_at(data)}. "
                f"The register uses more than one method "
                f"({', '.join(methods)}); the basis for each class requires the "
                f"CA's confirmation."
            )
        else:
            lines.append(
                "Depreciation — the fixed assets register records no depreciation "
                "method, so the basis requires the CA's input."
            )

    lines += _inventory_policy_sentences(data)
    if data.get("follows_ind_as"):
        lines.append(_AS_CITATIONS_IN_IND_AS_NOTES)

    outstanding = data.get("ca_input_required") or []
    if outstanding:
        lines.append(
            "The following policies require the CA's input before these "
            "statements are issued, and are deliberately left blank rather "
            "than pre-filled: " + "; ".join(outstanding) + "."
        )
    return " ".join(lines)


def _compute_gl_schedule_balances(
    db, firm_id: str, client_id: str, fy_start: Optional[str], fy_end: Optional[str],
) -> Optional[dict]:
    """Balance Sheet schedule-line balances straight from the General Ledger,
    via the SAME account_group_mappings-driven engine the Balance Sheet
    itself uses (services.year_end_financial_service) — single source of
    truth, never a fabricated placeholder. Returns None if unavailable (e.g.
    the books don't balance yet), so callers fall back to an honest
    CA-review note rather than a wrong number.

    BOTH sides are returned, flattened into one dict. The schedule-line
    vocabularies do not overlap (BS_EQUITY_LIABILITY_LINES and BS_ASSET_LINES
    are disjoint), so a flat mapping is unambiguous and every existing
    `.get("share_capital")` caller is unaffected. Assets are needed because a
    note has to be checked against the face of the Balance Sheet, and the
    Fixed Assets note is struck from the asset REGISTER — a different source
    from the ledger, which is exactly why the two can disagree."""
    if db is None or not fy_start or not fy_end:
        return None
    from services.year_end_financial_service import generate_financial_statements
    try:
        result = generate_financial_statements(db, client_id, firm_id, fy_start, fy_end)
    except Exception as exc:
        capture_soft_failure(exc, operation="year_end_notes.gl_schedule_balances",
                             firm_id=firm_id, client_id=client_id)
        return None
    bs = result.get("balance_sheet", {})
    return {**(bs.get("equity_and_liabilities") or {}), **(bs.get("assets") or {})}


def _tie_to_balance_sheet(note_total_paise, gl: Optional[dict], *schedule_lines: str) -> dict:
    """Check a note's total against the face of the Balance Sheet.

    A sub-schedule that does not agree with the figure it supports is worse
    than no sub-schedule: it is a second, contradictory number over the same
    signature, and whichever one the reader believes, the other is in the same
    document saying otherwise.

    It matters most for Fixed Assets, which is the only auto note struck from a
    source INDEPENDENT of the ledger — the asset register — so the two can
    genuinely drift. Share Capital and Borrowings are read from the general
    ledger through the same engine the Balance Sheet uses, so they tie by
    construction; checking them anyway is cheap and stops a later refactor
    quietly breaking that.

    Reported, never reconciled. Nothing here knows WHICH side is right: an
    asset bought and entered in the register but never posted, and one posted
    but never registered, produce the same difference with opposite fixes.
    Silently adopting either number would hide the discrepancy that is the
    whole point of checking.
    """
    if gl is None or note_total_paise is None:
        return {
            "checked": False,
            "reason": "General Ledger balance unavailable — the note could not be "
                      "checked against the Balance Sheet.",
        }
    bs_total = sum(int(gl.get(line, 0) or 0) for line in schedule_lines)
    difference = int(note_total_paise) - bs_total
    return {
        "checked": True,
        "schedule_lines": list(schedule_lines),
        "note_total_paise": int(note_total_paise),
        "balance_sheet_paise": bs_total,
        "difference_paise": difference,
        "ties": difference == 0,
    }


def _tie_out_sentence(tie: dict, what: str) -> str:
    """One plain sentence a CA can act on. Never softened — a note that does
    not tie is a finding, not a formatting detail."""
    if not tie.get("checked"):
        return f" {tie.get('reason', '')}".rstrip()
    if tie["ties"]:
        return f" This note agrees with {what} on the Balance Sheet."
    diff = tie["difference_paise"]
    direction = "more than" if diff > 0 else "less than"
    return (
        f" THIS NOTE DOES NOT AGREE WITH THE BALANCE SHEET: it shows "
        f"{_rupees(abs(diff))} {direction} {what} "
        f"({_rupees(tie['note_total_paise'])} against {_rupees(tie['balance_sheet_paise'])}). "
        f"The difference must be resolved before these statements are issued."
    )


# ── Note content generators ───────────────────────────────────────────────────

def _generate_note_content(note_type: str, eng: dict, computed: dict) -> dict:
    """
    Generate note content for auto note types.
    All monetary values in integer paise. Never float.
    """
    fy = eng.get("financial_year", "")
    gl = computed.get("gl_balances")

    policies = computed.get("accounting_policies") or {}

    # Each auto note that carries a figure is checked against the face of the
    # Balance Sheet. Fixed Assets is the one that can genuinely disagree — it
    # is struck from the asset REGISTER, an independent source from the ledger.
    # Its carrying amount supports the four Schedule III lines of fixed assets together, because
    # a register does not distinguish tangible from intangible from either's
    # work in progress; splitting it would compare the wrong things.
    _fa = computed.get("fixed_assets") or {}
    _fa_tie = _tie_to_balance_sheet(
        _fa.get("net_block_paise"), gl,
        "tangible_assets", "intangible_assets", "capital_wip", "intangible_assets_under_development")
    _sc_tie = _tie_to_balance_sheet(
        (gl or {}).get("share_capital") if gl is not None else None, gl,
        "share_capital")
    _lt = (gl or {}).get("long_term_borrowings", 0) if gl is not None else None
    _st = (gl or {}).get("short_term_borrowings", 0) if gl is not None else None
    _loan_tie = _tie_to_balance_sheet(
        None if _lt is None else _lt + _st, gl,
        "long_term_borrowings", "short_term_borrowings")

    _note_templates: dict[str, dict] = {
        "accounting_policies": {
            "title":   "Significant Accounting Policies",
            "content": _accounting_policies_text(policies),
            "note_data": policies,
        },
        "fixed_assets": {
            "title":   "Property, Plant and Equipment and Intangible assets (Schedule III, Companies Act 2013)",
            # The depreciation basis is NOT restated here. This used to read
            # "Depreciation is provided on Written Down Value method" for every
            # client, as flat text — false for any client whose register is on
            # straight line, and every asset row carries its own
            # depreciation_method. The basis now belongs to the Significant
            # Accounting Policies note, derived from the register, and stating
            # it twice is how the two come to disagree.
            "content": (
                f"Fixed assets are {_measured_at(policies)}. "
                f"The depreciation basis is disclosed in the Significant Accounting "
                f"Policies note. Useful lives follow Companies Act 2013, Schedule II. "
                f"Financial year: {fy}."
                + _tie_out_sentence(_fa_tie, "the carrying amount of fixed assets")
            ),
            "note_data": {**computed["fixed_assets"], "ties_to_balance_sheet": _fa_tie},
        },
        "share_capital": {
            "title":   "Share Capital",
            "content": (
                f"Details of authorised, issued, subscribed and paid-up share capital "
                f"as at 31st March of FY {fy}. "
                f"[Reference: Companies Act 2013, Schedule III, Division I, note 6.A]"
                + _tie_out_sentence(_sc_tie, "Share Capital")
            ),
            "note_data": {
                "authorised_paise":  None,   # Memorandum/Articles fact — not a GL balance
                "issued_paise":      None,   # Memorandum/Articles fact — not a GL balance
                "subscribed_paise":  None,   # Memorandum/Articles fact — not a GL balance
                "paid_up_paise":     (gl or {}).get("share_capital", 0) if gl is not None else None,
                "note_type":         "share_capital",
                "is_auto_generated": True,
                "ties_to_balance_sheet": _sc_tie,
                "requires_ca_review": True,
                "review_note": (
                    "Paid-up capital is computed from the General Ledger (share_capital "
                    "schedule line). Authorised, issued and subscribed capital are "
                    "Memorandum/Articles of Association facts, not GL balances — CA must fill these in."
                    if gl is not None else
                    "General Ledger balance unavailable — all figures require manual entry."
                ),
            },
        },
        "loans": {
            "title":   "Long-term and Short-term Borrowings",
            "content": (
                f"Secured and unsecured loans as at 31st March of FY {fy}. "
                f"PLACEHOLDER — CA to state the nature of security of each secured loan. "
                f"[Companies Act 2013, Schedule III, Division I, note 6.C(ii)]"
                + _tie_out_sentence(_loan_tie, "total borrowings")
            ),
            "note_data": {
                "long_term_total_paise":  (gl or {}).get("long_term_borrowings", 0) if gl is not None else None,
                "short_term_total_paise": (gl or {}).get("short_term_borrowings", 0) if gl is not None else None,
                "long_term_secured_paise":    None,
                "long_term_unsecured_paise":  None,
                "short_term_secured_paise":   None,
                "short_term_unsecured_paise": None,
                "note_type": "loans",
                "is_auto_generated": True,
                "ties_to_balance_sheet": _loan_tie,
                "requires_ca_review": True,
                "review_note": (
                    "Totals are computed from the General Ledger (long_term_borrowings / "
                    "short_term_borrowings schedule lines). The secured/unsecured split is "
                    "not tracked in the Chart of Accounts — CA must classify each loan."
                    if gl is not None else
                    "General Ledger balance unavailable — figures require manual entry."
                ),
            },
        },
        "gst_tds": {
            "title":   "Statutory Dues (GST & TDS)",
            "content": (
                f"GST and TDS dues as at 31st March of FY {fy}. "
                f"PLACEHOLDER — CA to fill in from GSTR-3B and TDS return records for the FY. "
                f"[CGST Act 2017 §49; IT Act 1961 §200, or §397(3) of the 2025 Act from FY 2026-27]"
            ),
            "note_data": {
                "gst_payable_paise": None,
                "tds_payable_paise": None,
                "input_itc_paise":   None,
                "note_type": "gst_tds",
                "is_auto_generated": False,
                "requires_ca_review": True,
                "review_note": (
                    "No financial-year-level GST/TDS payable aggregation exists yet — "
                    "CA must fill this in from GSTR-3B and TDS return records for the FY."
                ),
            },
        },
        "related_party": {
            "title":   "Related Party Transactions",
            "content": (
                "PLACEHOLDER — CA to fill in related party transactions. "
                "[Companies Act 2013, §188; AS-18 / Ind AS 24]"
            ),
            "note_data": {
                "transactions": [],
                "note_type": "related_party",
                "is_auto_generated": False,
                "requires_ca_review": True,
            },
        },
        "contingent_liabilities": {
            "title":   "Contingent Liabilities and Capital Commitments",
            "content": (
                "PLACEHOLDER — CA to disclose contingent liabilities and capital commitments. "
                "[AS-29; Companies Act 2013, Schedule III]"
            ),
            "note_data": {
                "items": [],
                "note_type": "contingent_liabilities",
                "is_auto_generated": False,
                "requires_ca_review": True,
            },
        },
    }

    return _note_templates.get(note_type, {
        "title":     note_type.replace("_", " ").title(),
        "content":   f"Auto-generated note for {note_type}.",
        "note_data": {"note_type": note_type, "is_auto_generated": True},
    })


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.get("/{engagement_id}/notes")
def list_notes(
    engagement_id: str,
    current_user: dict = Depends(rbac("year_end", "read")),
):
    # M2 audit finding: never resolved the engagement at all — live mode
    # applied only an inline firm_id filter on year_end_notes, mock mode
    # had no tenancy check whatsoever.
    _assert_engagement_scope(current_user, engagement_id)

    if _USE_MOCK:
        return api_response(True, _MOCK_NOTES.get(engagement_id, []))

    from core.supabase_client import get_supabase
    db = get_supabase()
    rows = (
        db.table("year_end_notes")
        .select("*")
        .eq("engagement_id", engagement_id)
        .eq("firm_id", current_user["firm_id"])
        .order("sequence_no")
        .execute()
        .data
    )
    return api_response(True, rows)


@router.post("/{engagement_id}/notes/generate")
def generate_notes(
    engagement_id: str,
    current_user: dict = Depends(rbac("year_end", "write")),
):
    """
    Auto-generate standard Notes to Accounts from GL data.
    Creates auto notes for: fixed_assets, share_capital, loans, gst_tds.
    Creates manual placeholders for: related_party, contingent_liabilities.
    """
    now = datetime.now(timezone.utc).isoformat()

    # M2 audit finding: engagement resolved by firm_id alone (live) or not
    # checked at all (mock) — never checked the caller's assignment to its
    # client.
    eng = _assert_engagement_scope(current_user, engagement_id)
    if eng.get("status") == "locked":
        raise HTTPException(status_code=403, detail="Engagement is locked")

    db: Any = None
    if not _USE_MOCK:
        from core.supabase_client import get_supabase
        db = get_supabase()

    computed = {
        "accounting_policies": _compute_accounting_policies_data(
            db, current_user["firm_id"], eng.get("client_id", ""), eng.get("fy_end"),
            fy_start=eng.get("fy_start"),
        ),
        "fixed_assets": _compute_fixed_assets_note_data(
            db, current_user["firm_id"], eng.get("client_id", ""), eng.get("fy_end"),
        ),
        "gl_balances": _compute_gl_schedule_balances(
            db, current_user["firm_id"], eng.get("client_id", ""),
            eng.get("fy_start"), eng.get("fy_end"),
        ),
    }

    # Significant Accounting Policies comes FIRST. Schedule III presents it
    # ahead of the notes that depend on it — a reader has to know the
    # depreciation basis before the Fixed Assets figures mean anything.
    note_types_ordered = [
        "accounting_policies",
        "fixed_assets", "share_capital", "loans", "gst_tds",
        "related_party", "contingent_liabilities",
    ]

    generated_notes = []
    for idx, note_type in enumerate(note_types_ordered, start=1):
        content = _generate_note_content(note_type, eng, computed)
        note = {
            "id":            str(uuid.uuid4()),
            "engagement_id": engagement_id,
            "firm_id":       current_user["firm_id"],
            "note_type":     note_type,
            # `note_number` deliberately omitted: it belongs to the never-applied
            # notes_to_accounts schema (migration 067). The table this actually
            # writes to, year_end_notes, orders by sequence_no and has no
            # note_number column — sending it makes PostgREST reject the insert.
            "sequence_no":   idx,
            # Numbered from POSITION, not from a literal in the template.
            # Every title used to carry its own hardcoded "Note 1 —", so
            # inserting a note ahead of them left "Note 1 — Fixed Assets"
            # sitting at sequence 2 and the note references in the statements
            # pointing at the wrong note.
            "title":         f"Note {idx} — {content['title']}",
            "content":       content["content"],
            "note_data":     content["note_data"],
            "is_locked":     False,
            "is_auto_generated": note_type in _AUTO_NOTE_TYPES,
            "created_by":    current_user.get("auth_user_id"),
            "created_at":    now,
            "updated_at":    now,
        }
        generated_notes.append(note)

    if _USE_MOCK:
        _MOCK_NOTES[engagement_id] = generated_notes
        return api_response(True, generated_notes)

    # Regenerate the unlocked notes only.
    #
    # This used to be an unfiltered DELETE over the engagement. A partner locks
    # a note after reviewing its wording — the update endpoint refuses to touch
    # a locked note for exactly that reason — and then anyone with
    # year_end:write clicking "Generate Notes" replaced it with the empty
    # placeholder, with no warning and no record of what it had said. The lock
    # has to mean the same thing on both paths or it means nothing.
    locked = (db.table("year_end_notes")
              .select("note_type")
              .eq("engagement_id", engagement_id)
              .eq("is_locked", True)
              .execute().data) or []
    locked_types = {row.get("note_type") for row in locked}

    db.table("year_end_notes").delete().eq(
        "engagement_id", engagement_id).eq("is_locked", False).execute()
    to_insert = [n for n in generated_notes if n["note_type"] not in locked_types]
    result = db.table("year_end_notes").insert(to_insert).execute() if to_insert else None
    inserted = result.data if result is not None else []

    log_event(
        current_user["firm_id"], "year_end_notes", engagement_id, "generate",
        actor_id=current_user.get("auth_user_id"),
        actor_email=current_user.get("email"),
        new_data={"count": len(inserted), "preserved_locked": len(locked_types)},
    )
    return api_response(True, inserted)


@router.get("/{engagement_id}/notes/{note_id}")
def get_note(
    engagement_id: str,
    note_id: str,
    current_user: dict = Depends(rbac("year_end", "read")),
):
    # M2 audit finding: never resolved the engagement at all.
    _assert_engagement_scope(current_user, engagement_id)

    if _USE_MOCK:
        notes = _MOCK_NOTES.get(engagement_id, [])
        note = next((n for n in notes if n["id"] == note_id), None)
        if not note:
            raise HTTPException(status_code=404, detail="Note not found")
        return api_response(True, note)

    from core.supabase_client import get_supabase
    db = get_supabase()
    row = (
        db.table("year_end_notes")
        .select("*")
        .eq("id", note_id)
        .eq("engagement_id", engagement_id)
        .eq("firm_id", current_user["firm_id"])
        .maybe_single()
        .execute()
        .data
    )
    if not row:
        raise HTTPException(status_code=404, detail="Note not found")
    return api_response(True, row)


@router.patch("/{engagement_id}/notes/{note_id}")
@audited("year_end_note", "update")
def update_note(
    engagement_id: str,
    note_id: str,
    data: NoteUpdateIn,
    current_user: dict = Depends(rbac("year_end", "write")),
):
    now = datetime.now(timezone.utc).isoformat()

    # M2 audit finding: engagement resolved by firm_id alone (live) or not
    # checked at all (mock) — never checked the caller's assignment to its
    # client.
    eng = _assert_engagement_scope(current_user, engagement_id)
    if eng.get("status") == "locked":
        raise HTTPException(status_code=403, detail="Engagement is locked")

    if _USE_MOCK:
        notes = _MOCK_NOTES.get(engagement_id, [])
        note = next((n for n in notes if n["id"] == note_id), None)
        if not note:
            raise HTTPException(status_code=404, detail="Note not found")
        if note.get("is_locked"):
            raise HTTPException(status_code=403, detail="Note is locked and cannot be modified")
        updates = data.model_dump(exclude_none=True)
        note.update(updates)
        note["updated_at"] = now
        return api_response(True, note)

    from core.supabase_client import get_supabase
    db = get_supabase()

    existing = (
        db.table("year_end_notes")
        .select("*")
        .eq("id", note_id)
        .eq("engagement_id", engagement_id)
        .maybe_single()
        .execute()
        .data
    )
    if not existing:
        raise HTTPException(status_code=404, detail="Note not found")
    if existing.get("is_locked"):
        raise HTTPException(status_code=403, detail="Note is locked and cannot be modified")

    updates = data.model_dump(exclude_none=True)
    updates["updated_at"] = now

    updated = (
        db.table("year_end_notes")
        .update(updates)
        .eq("id", note_id)
        .execute()
        .data[0]
    )
    return api_response(True, updated)


@router.post("/{engagement_id}/notes/{note_id}/lock")
def lock_note(
    engagement_id: str,
    note_id: str,
    current_user: dict = Depends(rbac("year_end", "approve")),
):
    """Lock a note — immutable after locking. Requires Manager or Partner."""
    now = datetime.now(timezone.utc).isoformat()

    # M2 audit finding: never resolved the engagement at all.
    _assert_engagement_scope(current_user, engagement_id)

    if _USE_MOCK:
        notes = _MOCK_NOTES.get(engagement_id, [])
        note = next((n for n in notes if n["id"] == note_id), None)
        if not note:
            raise HTTPException(status_code=404, detail="Note not found")
        if note.get("is_locked"):
            raise HTTPException(status_code=409, detail="Note is already locked")
        note["is_locked"]  = True
        note["locked_by"]  = current_user.get("auth_user_id")
        note["locked_at"]  = now
        note["updated_at"] = now
        return api_response(True, note)

    from core.supabase_client import get_supabase
    db = get_supabase()

    existing = (
        db.table("year_end_notes")
        .select("*")
        .eq("id", note_id)
        .eq("engagement_id", engagement_id)
        .eq("firm_id", current_user["firm_id"])
        .maybe_single()
        .execute()
        .data
    )
    if not existing:
        raise HTTPException(status_code=404, detail="Note not found")
    if existing.get("is_locked"):
        raise HTTPException(status_code=409, detail="Note is already locked")

    updated = (
        db.table("year_end_notes")
        .update({
            "is_locked":  True,
            "locked_by":  current_user.get("auth_user_id"),
            "locked_at":  now,
            "updated_at": now,
        })
        .eq("id", note_id)
        .execute()
        .data[0]
    )
    log_event(
        current_user["firm_id"], "year_end_note", note_id, "lock",
        actor_id=current_user.get("auth_user_id"),
        actor_email=current_user.get("email"),
        new_data={"is_locked": True},
    )
    return api_response(True, updated)
