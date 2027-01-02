"""
Assembling one client's IT Act §32 blocks for one previous year.

WHERE EACH FACT COMES FROM, AND WHY THE SPLIT IS WHERE IT IS

    DERIVED from the fixed-asset register, because the register genuinely holds
    it:
      * ADDITIONS  — an asset whose purchase date falls in the previous year,
                     at its actual cost;
      * DELETIONS  — an asset disposed of in the previous year, at the MONEYS
                     PAYABLE (§43(6)(c)(i)(B)), which is the disposal value, not
                     the asset's cost and not its book value.

    STORED, because nobody can derive it (migration 357):
      * WHICH BLOCK an asset falls in. §2(11) groups by nature AND rate, and the
        Schedule II categories on the register do not map onto it — "Plant &
        Machinery" is one Schedule II category and several §32 blocks.
      * THE RATE, which is half a block's identity under §2(11) and comes out of
        Appendix I, a statutory table this repository does not write from memory.
      * THE OPENING WRITTEN-DOWN VALUE, which comes off last year's return.
      * WHETHER ANY ASSET OF THE BLOCK REMAINS, which §50 turns on and which the
        money cannot answer.
      * WHEN AN ASSET WAS PUT TO USE, which is what the second proviso to
        §32(1) turns on — never the purchase date.

WHAT IS REFUSED RATHER THAN GUESSED

An asset with no `it_block_key` is NOT placed in a block. There is no default
that is safe: putting it in the wrong block charges the wrong rate on the wrong
base for the rest of the asset's life, and putting it in no block silently drops
its cost out of the allowance. It is named, per asset, in `unclassified`.

A block referenced by an asset but with no opening row is likewise named. A
missing opening written-down value is not a zero — a zero allows no depreciation
at all on a block that may have been running for a decade.
"""
from __future__ import annotations

from datetime import date
from typing import Optional

from core.db_paging import fetch_all
from domain.income_tax import additional_depreciation as addl
from domain.income_tax import itr_depreciation_rows as itr_rows
from domain.income_tax.section_32 import (
    Addition, Block, Deletion, Section32Result, compute, compute_block, half_rate_cutoff, third_proviso_balance,
)
from domain.income_tax.tax_audit import ACT_2025_FROM_FY


def _d(value) -> Optional[date]:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        # Not a date. A DATE or timestamp column always reads back as ISO text, so a stored one never lands here: this is an absent value or text that
        # was never a date, and None says there is none.
        return None


def fy_window(financial_year: str) -> tuple[date, date]:
    """(1 April, 31 March) for a 'YYYY-YY' label. April to March (CLAUDE.md)."""
    start_year = int(str(financial_year)[:4])
    return date(start_year, 4, 1), date(start_year + 1, 3, 31)


def block_to_dict(b, itr_schedule_row: Optional[str] = None) -> dict:
    """One block's result as the service serves it. A function of its own so the Part A schedules' tests build their input with the
    SAME dict the screen is served, and cannot drift from it."""
    return {
        "block_key": b.key, "rate_percent": b.rate_percent,
        "opening_wdv_paise": b.opening_wdv_paise,
        "additions_full_rate_paise": b.additions_full_rate_paise,
        "additions_half_rate_paise": b.additions_half_rate_paise,
        "additions_not_put_to_use_paise": b.additions_not_put_to_use_paise,
        "deletions_paise": b.deletions_paise,
        "wdv_before_depreciation_paise": b.wdv_before_depreciation_paise,
        "depreciation_paise": b.depreciation_paise,
        "additional_depreciation_paise": b.additional_depreciation_paise,
        # The third proviso to §32(1) (POST-A-114): carried in from last year and allowed, and carried out to next year.
        "additional_brought_forward_paise": b.additional_brought_forward_paise,
        "additional_carried_forward_paise": b.additional_carried_forward_paise,
        "closing_wdv_paise": b.closing_wdv_paise,
        "short_term_capital_gain_paise": b.short_term_capital_gain_paise,
        # What selling the assets that left this year cost, and the question where §50 turns on it and nobody has said (migration 1024).
        "transfer_expense_paise": b.transfer_expense_paise,
        "selling_cost_question": b.selling_cost_question,
        # The working behind the allowance, which the return's Schedule DPM and DOA print column by column
        # (domain/income_tax/books_schedules), and the row of the return the CA recorded for the block (migration 552; None until
        # somebody records it, and read with `.get` so a database that has not applied the migration yet reads as "none recorded"
        # and not as a fault).
        "realization_against_full_paise": b.realization_against_full_paise,
        "realization_against_half_paise": b.realization_against_half_paise,
        "depreciation_base_full_paise": b.depreciation_base_full_paise,
        "depreciation_base_half_paise": b.depreciation_base_half_paise,
        "depreciation_at_full_rate_paise": b.depreciation_at_full_rate_paise,
        "depreciation_at_half_rate_paise": b.depreciation_at_half_rate_paise,
        "additional_on_full_rate_additions_paise": b.additional_on_full_rate_additions_paise,
        "additional_on_half_rate_additions_paise": b.additional_on_half_rate_additions_paise,
        "itr_schedule_row": itr_schedule_row,
        # The words for the key, so the screen shows a caption and holds no list of rows of its own. A key the form no longer has reads
        # as the key itself, which is what a CA needs to see to record another.
        "itr_schedule_row_caption": (None if not itr_schedule_row else
                                     (lambda r: r.caption if r else itr_schedule_row)(itr_rows.row_by_key("ITR-3", itr_schedule_row))),
        "gaps": list(b.gaps),
        # An asset left the block and nobody has said whether any remains: the figures above that turn on it are null (POST-A-998).
        "waits": b.waits,
    }


class Section32Service:
    def assemble(self, db, firm_id: str, client_id: str,
                 financial_year: str) -> dict:
        """The blocks, the computation, and everything that could not be placed.

        Returns the engine's answer plus the two lists a CA has to act on before
        it means anything: assets with no block, and blocks with no opening
        written-down value on record.
        """
        fy_start, fy_end = fy_window(financial_year)

        blocks_rows = (db.table("income_tax_asset_blocks").select("*")
                       .eq("firm_id", firm_id).eq("client_id", client_id)
                       .eq("financial_year", financial_year).execute().data or [])
        by_key = {r["block_key"]: r for r in blocks_rows}

        # EVERY page: an unpaged read stops at PostgREST's row cap (about 1,000) and a client with more assets than
        # that had its block allowance understated, silently. `fetch_all` calls the builder once per page.
        def _assets_query():
            return (db.table("fixed_assets").select("*")
                    .eq("firm_id", firm_id).eq("client_id", client_id)
                    .is_("deleted_at", "null"))

        assets = fetch_all(_assets_query, label="section_32.fixed_assets")

        # §32(1)(iia) (IT-09, migration 406). TWO facts, and this one is about
        # the CLIENT: the section reaches only an assessee engaged in
        # manufacture, production, or the generation, transmission or
        # distribution of power. `domain/income_tax/additional_depreciation`
        # decides; nothing here infers it from `industry` (free text) or
        # `business_type` (the legal form).
        #
        # A row that cannot be read leaves the fact UNRECORDED rather than
        # False — the distinction the hardcoded False destroyed.
        client_rows = (db.table("clients").select("id, section_32_1_iia_business")
                       .eq("firm_id", firm_id).eq("id", client_id)
                       .execute().data or [])
        within = addl.assessee_is_within_the_section(
            (client_rows[0] if client_rows else {}).get("section_32_1_iia_business"))

        def _movements(fy_start: date, fy_end: date):
            """The year's additions and deletions by block, from the register, and what could not be placed. One function for this
            year and for last year, so the year the third proviso's balance is carried from is read by the same rule (POST-A-114)."""
            unclassified: list[dict] = []
            additions: dict[str, list[Addition]] = {}
            deletions: dict[str, list[Deletion]] = {}
            blocks_seen: set[str] = set()
            addl_additions: list = []
            for a in assets:
                _one(a, fy_start, fy_end, unclassified, additions, deletions, blocks_seen, addl_additions)
            return unclassified, additions, deletions, blocks_seen, addl_additions

        def _one(a, fy_start, fy_end, unclassified, additions, deletions, blocks_seen, addl_additions):
            key = a.get("it_block_key")
            bought = _d(a.get("purchase_date"))
            sold = _d(a.get("disposal_date")) if a.get("is_disposed") else None
            in_year = ((bought and fy_start <= bought <= fy_end)
                       or (sold and fy_start <= sold <= fy_end))
            if not key:
                # Only worth naming if it would have MATTERED this year. An
                # unclassified asset bought four years ago and still held is a
                # gap in the opening written-down value somebody has already
                # entered, not a gap in this year's movement.
                if in_year:
                    unclassified.append({
                        "asset_id": a["id"], "asset_code": a.get("asset_code"),
                        "asset_name": a.get("asset_name"),
                        "asset_category": a.get("asset_category"),
                        "purchase_cost_paise": int(a.get("purchase_cost_paise") or 0),
                    })
                return
            blocks_seen.add(key)
            if bought and fy_start <= bought <= fy_end:
                additions.setdefault(key, []).append(Addition(
                    label=a.get("asset_code") or a.get("asset_name") or a["id"][:8],
                    cost_paise=int(a.get("purchase_cost_paise") or 0),
                    # NOT the purchase date. Migration 357's own comment says
                    # why, and the engine reports a gap where it is absent
                    # rather than substituting one for the other.
                    put_to_use_date=_d(a.get("put_to_use_date")),
                    # §32(1)(iia) (IT-09). BOTH facts, ANDed in the domain
                    # module: the assessee has to be within the section and the
                    # asset has to be marked. An asset ticked at a client the
                    # section does not reach claims nothing, which is not a
                    # contradiction to resolve — a CA may mark their machines
                    # before recording the business.
                    additional_depreciation_eligible=addl.addition_is_eligible(
                        assessee_within_section=within.reaches_the_assessee,
                        asset_flag=a.get("additional_depreciation_eligible")),
                ))
                addl_additions.append((
                    a.get("asset_code") or a.get("asset_name") or a["id"][:8],
                    a.get("additional_depreciation_eligible")))
            if sold and fy_start <= sold <= fy_end:
                deletions.setdefault(key, []).append(Deletion(
                    label=a.get("asset_code") or a.get("asset_name") or a["id"][:8],
                    moneys_payable_paise=int(a.get("disposal_value_paise") or 0),
                ))

        unclassified, additions, deletions, blocks_seen, addl_additions = _movements(fy_start, fy_end)

        carried_in, carried_notes, transition = _carried_in(db, firm_id, client_id, financial_year, fy_start, _movements)
        transition_in = dict(transition["by_block"]) if transition else {}

        blocks: list[Block] = []
        without_opening: list[str] = []
        for key in sorted(set(by_key) | blocks_seen):
            row = by_key.get(key)
            if row is None:
                without_opening.append(key)
                continue
            blocks.append(Block(
                key=key,
                rate_percent=int(row["rate_percent"]),
                opening_wdv_paise=int(row["opening_wdv_paise"]),
                additions=tuple(additions.get(key, ())),
                deletions=tuple(deletions.get(key, ())),
                assets_remain=row.get("assets_remain"),
                transfer_expense_paise=row.get("transfer_expense_paise"),
                brought_forward_additional_paise=carried_in.get(key, 0),
            ))

        result: Section32Result = compute(blocks, fy_end=fy_end)
        if transition:
            # The other reading, worked by the same engine with the balance taken in, so the block's written-down value bounds it as it
            # would any other year's; never this figure plus that one on a screen.
            import dataclasses
            with_balance = compute([dataclasses.replace(b, brought_forward_additional_paise=transition_in.get(b.key, 0))
                                    for b in blocks], fy_end=fy_end)
            transition["allowance_with_balance_paise"] = with_balance.total_allowance_paise
        gaps = list(result.gaps)
        # §32(1)(iia)'s own gaps come FIRST, because the business fact settles
        # every asset at once and a CA works down the list. Before IT-09 the
        # additional-depreciation row was a structural ₹0 with no sentence at
        # all, which reads as "there was none" rather than "nobody said".
        eligibility = addl.report(
            section_32_1_iia_business=(
                (client_rows[0] if client_rows else {}).get("section_32_1_iia_business")),
            additions=addl_additions)
        gaps = list(eligibility.gaps) + gaps + carried_notes
        if transition:
            gaps.append(transition["sentence"])
        if unclassified:
            gaps.append(
                f"{len(unclassified)} asset(s) bought or sold this year are not "
                f"assigned to a §32 block, so their cost is in no block's "
                f"written-down value. §2(11) groups by nature AND rate and the "
                f"Schedule II category does not decide it — assign them before "
                f"relying on this figure.")
        for key in without_opening:
            gaps.append(
                f"Block \"{key}\" has assets but no opening written-down value on "
                f"record for {financial_year}. It comes off last year's return; "
                f"a zero would allow no depreciation at all on a block that may "
                f"have been running for years, so the block is omitted.")

        return {
            "financial_year": financial_year,
            "period_start": fy_start.isoformat(),
            "period_end": fy_end.isoformat(),
            # Whether an asset left the block this year, and what is recorded on whether any remains: asked together on the screen.
            "blocks": [{**block_to_dict(b, (by_key.get(b.key) or {}).get("itr_schedule_row")), "asset_left": bool(deletions.get(b.key)),
                        "assets_remain": (by_key.get(b.key) or {}).get("assets_remain")} for b in result.blocks],
            "depreciation_paise": result.depreciation_paise,
            "additional_depreciation_paise": result.additional_depreciation_paise,
            # The third proviso to §32(1) (POST-A-114): last year's balance allowed this year, and this year's carried to next year.
            "additional_brought_forward_paise": result.additional_brought_forward_paise,
            "additional_carried_forward_paise": result.additional_carried_forward_paise,
            # Tax year 2026-27 only: the balance from FY 2025-26 that rests on the 2025 Act's savings, shown and not added.
            "additional_brought_forward_transition": transition,
            # What the book-to-tax bridge deducts.
            "allowance_paise": result.total_allowance_paise,
            # NOT netted into the allowance — it belongs in the capital-gains
            # schedule, and §74 does not let a capital loss relieve business
            # income anyway.
            "short_term_capital_gain_paise": result.short_term_capital_gain_paise,
            # The §32(1)(iia) working, so the screen renders WHY the row is
            # what it is rather than a number with no account of itself.
            "additional_depreciation": eligibility.to_dict(),
            "unclassified_assets": unclassified,
            "blocks_without_opening_wdv": without_opening,
            "statutory_gaps": gaps,
            # The blocks whose year waits for "does any asset of it remain?", so no total above is given.
            "blocks_waiting": [b.key for b in result.blocks if b.waits],
            # The one thing a caller must not have to infer: whether this figure
            # is safe to put in a return.
            "is_complete": not gaps,
            # The same of the ALLOWANCE alone: what the sales of a closed block cost moves its §50 gain and never its depreciation, so
            # the book-to-tax bridge does not wait for it.
            "allowance_is_complete": not [g for g in gaps if g not in {b.selling_cost_question for b in result.blocks}],
        }


def _money_text(paise: int) -> str:
    from domain.money_sentence import rupee_text
    return rupee_text(paise)


def _carried_in(db, firm_id: str, client_id: str, financial_year: str, fy_start: date, movements):
    """(the balance carried in from last year by block, the sentences about it, the 2026-27 crossover or None).

    `movements` is the assembly's own reader of a year's additions and deletions, so last year is read by the rule this year is."""
    # THE THIRD PROVISO'S BALANCE, CARRIED IN FROM LAST YEAR (POST-A-114). Last year's blocks are worked by the same engine from the
    # register's additions and deletions of that year and the block rows recorded for it, and each block's carried-out half is this
    # year's carried-in half. Where last year has no block row, the block is worked from its additions alone, so whether it closed
    # under §50 last year is not checked, and that is said. Last year's additions are judged with this year's record of the
    # business, which holds no year of its own, and that is said too.
    prior_start = date(fy_start.year - 1, 4, 1)
    prior_end = date(fy_start.year, 3, 31)
    prior_fy = f"{prior_start.year}-{str(prior_end.year)[2:]}"
    prior_rows = {r["block_key"]: r for r in (db.table("income_tax_asset_blocks").select("*")
                                              .eq("firm_id", firm_id).eq("client_id", client_id)
                                              .eq("financial_year", prior_fy).execute().data or [])}
    _p_uncl, p_additions, p_deletions, _p_seen, _p_addl = movements(prior_start, prior_end)
    carried_in: dict[str, int] = {}
    carried_notes: list[str] = []
    for key in sorted(p_additions):
        if not any(x.additional_depreciation_eligible for x in p_additions[key]):
            continue
        prow = prior_rows.get(key)
        # With last year's block row, the block is worked as it was (opening value, additions, sales, whether assets remain); with
        # none, from that year's additions ALONE, as the note says: a sale against a zero opening value would close the block and
        # drop the balance without a word.
        worked = compute_block(Block(
            key=key, rate_percent=int(prow["rate_percent"]) if prow else 0,
            opening_wdv_paise=int(prow["opening_wdv_paise"]) if prow else 0,
            additions=tuple(p_additions[key]), deletions=tuple(p_deletions.get(key, ())) if prow else (),
            transfer_expense_paise=prow.get("transfer_expense_paise") if prow else None,
            assets_remain=prow.get("assets_remain") if prow else True), fy_end=prior_end)
        carried = worked.additional_carried_forward_paise
        if carried is None:
            carried_notes.append(
                f"Block \"{key}\": an asset of it was sold in {prior_fy} and whether any remained at that year end is not recorded, so "
                f"whether a balance is carried in under the third proviso is not known and none is added. Record the answer on {prior_fy}.")
            continue
        if not carried and any(g for g in worked.gaps if "not carried to next year" in g):
            # Last year's block closed under §50, so last year allowed no deduction and nothing was restricted to half: said, not
            # left as a silent nil.
            carried_notes.append(
                f"Block \"{key}\": nothing is carried in from {prior_fy} under the third proviso, because the block closed under "
                f"§50 that year and allowed no depreciation.")
        if carried:
            # A machine sold in the year it was put to use: §32(1) allows depreciation on an asset "owned ... and used" in the
            # year, and the third proviso allows the balance "in respect of such asset" in the next, when it is no longer owned.
            # The text does not settle it, so the balance is not added and is named with its amount.
            sold = {d.label for d in p_deletions.get(key, ())}
            gone = [a for a in p_additions[key] if a.label in sold and a.additional_depreciation_eligible
                    and a.put_to_use_date and half_rate_cutoff(prior_end) < a.put_to_use_date <= prior_end]
            for a in gone:
                carried -= third_proviso_balance(a.cost_paise)
                carried_notes.append(
                    f"{a.label}: its {_money_text(third_proviso_balance(a.cost_paise))} balance from {prior_fy} under the third "
                    f"proviso to §32(1) is not added, because it was sold in {prior_fy}. §32(1) allows depreciation on an asset "
                    f"\"owned ... and used\" in the year and the proviso allows the balance \"in respect of such asset\" in the "
                    f"next; the text does not say whether an asset no longer owned keeps it. The CA decides.")
            carried = max(0, carried)
        if carried:
            carried_in[key] = carried
            if prow is None:
                carried_notes.append(
                    f"Block \"{key}\": the balance carried in from {prior_fy} is worked from that year's additions alone, because "
                    f"{prior_fy} has no opening written-down value on record for the block, so whether the block closed under §50 "
                    f"that year was not checked.")
    if carried_in:
        carried_notes.append(
            f"The balance carried in from {prior_fy} judges that year's additions with this year's record of whether the "
            f"assessee is within §32(1)(iia); the record holds no year of its own.")
    # TAX YEAR 2026-27, the first under the 2025 Act, takes a balance from FY 2025-26, a previous year under the 1961 Act. The 2025
    # Act's s.33(9)(b) allows the second 10 per cent of an asset "acquired and put to use for less than one hundred and eighty days
    # in the relevant tax year", and its s.536(2)(b) saves "any right ... accrued ... under the repealed Income-tax Act" without
    # naming this deduction. Whether the balance is allowed in 2026-27 is a reading, so it is not added and both figures are shown.
    transition = None
    if financial_year == ACT_2025_FROM_FY and carried_in:
        transition = {
            "from_financial_year": prior_fy,
            "balance_paise": sum(carried_in.values()),
            "by_block": dict(carried_in),
            "sentence": (
                f"The balance of additional depreciation under §32(1)(iia) of the 1961 Act, carried from {prior_fy} by the third proviso to §32(1) of "
                f"that Act, is not added to this tax year's allowance. The 2025 Act's s.33(9)(b) allows the second half for an "
                f"asset put to use for less than 180 days in \"the relevant tax year\", and its s.536(2)(b) saves a right accrued "
                f"under the repealed Act without naming this deduction, so whether it is allowed in {financial_year} is a reading. "
                f"Both allowances are shown: without the balance, and worked with it taken in. The CA decides."),
        }
        carried_in = {}
    return carried_in, carried_notes, transition


section_32_service = Section32Service()
