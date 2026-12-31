"""
Schedule III presentation grouping for the Balance Sheet and Statement of
Profit & Loss.

Companies Act 2013, Section 129 read with Schedule III (Division I) prescribes
the *form* in which a company's financial statements are presented — the
statutory line captions ("Trade receivables", "Reserves and surplus", "Finance
Costs", …) and their ordering. The monetary amounts themselves are the
authoritative, already-classified and sign-normalised line balances produced by
the reporting engine (builders.profit_loss / builders.balance_sheet). This
module only *groups* those amounts under the statutory captions and computes the
section subtotals.

Kept in the backend (not the React UI) so the statutory format is a single
source of truth and unit-tested — CLAUDE.md: zero business logic in the frontend.
All amounts are integer paise.
"""
from __future__ import annotations

import re


# ── The vocabulary ────────────────────────────────────────────────────────────
#
# THE EXACT SET OF CAPTIONS bs_bucket AND pl_bucket CAN RETURN.
#
# It exists because a caption is a STRING that travels: the year-end statements
# translate it into their own snake_case schedule lines, the P&L tab prints it,
# and the ratio engine matches on it. A caption one of those does not know does
# not fail — it falls through whatever default that caller has, silently.
#
# That is not hypothetical. `routers/year_end_mappings._CAPTION_TO_SCHEDULE_LINE`
# carried the key "Cost of Materials" while pl_bucket has always returned "Cost
# of Materials Consumed", and its fallback was `other_current_assets`. So on a
# trading or manufacturing client the single largest expense on the P&L was
# classified as a CURRENT ASSET in the year-end financial statements: profit
# overstated by the whole cost of materials, and a phantom asset of the same
# amount on the balance sheet. Nothing failed and nothing warned.
#
# So the set is declared once, the two functions are asserted to return only its
# members, and every translation table is asserted TOTAL over it.
BALANCE_SHEET_CAPTIONS = (
    "Share capital",
    "Reserves and surplus",
    "Deferred tax liabilities (Net)",
    "Trade payables",
    "Short-term borrowings",
    "Long-term borrowings",
    "Other current liabilities",
    # The other face captions Division I presents (POST-A-595, read 18-12-2026 in the stored Schedule III, Part I): under
    # Non-current liabilities "(c) Other Long-term liabilities" and "(d) Long-term provisions", under Current liabilities
    # "(d) Short-term provisions"; under Non-current assets "(c) Deferred tax assets (net)", "(d) Long-term loans and advances" and
    # "(e) Other non-current assets"; under Current assets "(a) Current investments". Spelled letter for letter, the text's own
    # capitals and its lower-case "(net)" on the asset included.
    "Other Long-term liabilities",
    "Long-term provisions",
    "Short-term provisions",
    "Deferred tax assets (net)",
    "Long-term loans and advances",
    "Other non-current assets",
    "Current investments",
    "Intangible assets",
    # The last three face captions of Division I (POST-A-595, 23-12-2026). Under Shareholders' funds "(c) Money received against share
    # warrants"; between Shareholders' funds and Non-current liabilities, a heading of its own, "(2) Share application money pending
    # allotment"; under Property, Plant and Equipment and Intangible assets "(iv) Intangible assets under development".
    "Money received against share warrants",
    "Share application money pending allotment",
    "Intangible assets under development",
    "Property, Plant and Equipment",
    # Schedule III Division I presents Capital work-in-progress on its own line
    # under Non-current assets, IMMEDIATELY AFTER Property, Plant and
    # Equipment, and never merged into it (MCA G.S.R. 207(E), 24-03-2021 — the
    # same amendment behind the two ageing schedules). Folding a CWIP balance
    # into Tangible Fixed Assets would present an asset under construction as
    # one in use, which is the whole of FA-11a.
    "Capital work-in-progress",
    "Non-current investments",
    "Inventories",
    "Trade receivables",
    "Cash and cash equivalents",
    "Short-term loans and advances",
    "Other current assets",
)

#: The balance-sheet captions Division I presents under Assets; every other caption in BALANCE_SHEET_CAPTIONS is under Equity and
#: Liabilities. `bucket_amounts` asks it to tell a balance mapped across the sheet from one on its own side.
ASSET_CAPTIONS = frozenset((
    "Property, Plant and Equipment", "Intangible assets", "Capital work-in-progress", "Intangible assets under development",
    "Non-current investments",
    "Deferred tax assets (net)", "Long-term loans and advances", "Other non-current assets",
    "Current investments", "Inventories", "Trade receivables", "Cash and cash equivalents", "Short-term loans and advances",
    "Other current assets",
))

PROFIT_LOSS_CAPTIONS = (
    "Revenue from operations",
    "Other income",
    "Cost of materials consumed",
    # Part II, IV. Expenses, as the stored text sets them out (POST-A-595): "Purchases of Stock-in-Trade" and "Changes in inventories
    # of finished goods work-in-progress and Stock-in-Trade". The text breaks the second over three lines with no commas; the comma
    # form below is how the published form reads and changes no word.
    "Purchases of Stock-in-Trade",
    "Changes in inventories of finished goods, work-in-progress and Stock-in-Trade",
    "Employee benefits expense",
    "Finance costs",
    "Depreciation and amortisation expense",
    # Part II, VI (POST-C-151): below "Profit before exceptional and extraordinary items and tax", inside no expense total. Which item is
    # exceptional is the CA's judgement, so an account is here only where its mapping or its own subtype says the word.
    "Exceptional items",
    "Tax expense",
    "Other expenses",
)

#: The profit and loss captions whose figure is income. A profit and loss line is signed for its own side (a revenue account's credit, an
#: expense account's debit, is positive), so a line whose caption is on the other side is turned before it is added, as `bucket_amounts`
#: does for the balance sheet: a gain the CA calls exceptional comes off the exceptional charge, and an income account mapped to Other
#: expenses reduces them.
PL_INCOME_CAPTIONS = frozenset(("Revenue from operations", "Other income"))

CAPTIONS = frozenset(BALANCE_SHEET_CAPTIONS) | frozenset(PROFIT_LOSS_CAPTIONS)

# Which captions a caller lands on when nothing more specific matched. Named,
# because "the residual caption" is a real statutory concept — Schedule III has
# an "Other" line in each section precisely so nothing is unpresented — and
# because a report can then say HOW MANY balances reached it, which is the
# difference between a classification and a shrug.
# NOT "Revenue from operations" or "Reserves and surplus". Those are the last
# branch of their section AND the right answer for the ordinary case: every
# sales account really is revenue from operations, and equity that is not share
# capital really is reserves. Calling them residual would report a gap on every
# well-classified client and teach people to ignore the count.
RESIDUAL_CAPTIONS = frozenset({
    "Other current assets",
    "Other current liabilities",
    "Other expenses",
})

#: Spellings a stored mapping may use that mean a caption above.
#:
#: WHY THIS EXISTS, measured rather than imagined. Until 11-09-2026 the caption
#: strings lived in three places that disagreed: this module, the hardcoded menu
#: in apps/web/app/accounting/schedule-iii-mapping/page.tsx, and a third
#: classifier in apps/web/lib/accounting/scheduleIiiCaptions.ts. The screen
#: offered "Employee Benefits Expense" and "Short-term Borrowings"; this module
#: recognised "Employee Benefit Expense" and "Short Term Borrowings". A mapping
#: that is not a known caption is IGNORED — deliberately, since the column is
#: free text — so the CA's explicit decision was silently discarded and the
#: statement fell back to guessing from the subtype.
#:
#: Measured on production: nine of the fifty mapped accounts were being
#: discarded that way. All nine were spelling, not disagreement.
#:
#: THE CANONICAL SPELLINGS ARE SCHEDULE III'S OWN, LETTER FOR LETTER (POST-A-595, 18-12-2026). Division I as stored in
#: `docs/compliance/sources/companies-act/companies-act-2013-schedule-iii.txt` (the Companies Act 2013 as consolidated to
#: 1-9-2026) writes "Share capital", "Reserves and surplus", "Long-term borrowings", "Deferred tax liabilities (Net)",
#: "Short-term borrowings", "Trade payables", "Other current liabilities", "Property, Plant and Equipment" (substituted for
#: "Tangible assets" by G.S.R. 207(E) of 24-03-2021, which had replaced "Fixed assets" by G.S.R. 1022(E) of 11-10-2018),
#: "Intangible assets", "Capital work-in-progress", "Non-current investments", "Inventories", "Trade receivables", "Cash and cash
#: equivalents", "Short-term loans and advances", "Other current assets", and on the statement of profit and loss "Revenue from
#: operations", "Other income", "Cost of materials consumed", "Employee benefits expense", "Finance costs", "Depreciation and
#: amortisation expense", "Other expenses" and "Tax expense". The spellings of 11-09-2026 were chosen on convergence, before the
#: text was read, and are reversed: every one of them, and every older spelling those honoured, is an alias below, so no CA's
#: stored mapping is lost.
CAPTION_ALIASES = {
    "Share Capital": "Share capital",
    "Reserves & Surplus": "Reserves and surplus",
    "Deferred Tax Liability": "Deferred tax liabilities (Net)",
    "Trade Payables": "Trade payables",
    "Short-term Borrowings": "Short-term borrowings",
    "Long-term Borrowings": "Long-term borrowings",
    "Other Current Liabilities": "Other current liabilities",
    "Intangible Fixed Assets": "Intangible assets",
    "Tangible Fixed Assets": "Property, Plant and Equipment",
    "Capital Work-in-Progress": "Capital work-in-progress",
    "Long-term Investments": "Non-current investments",
    "Trade Receivables": "Trade receivables",
    "Cash & Cash Equivalents": "Cash and cash equivalents",
    "Short-term Loans & Advances": "Short-term loans and advances",
    "Other Current Assets": "Other current assets",
    "Revenue from Operations": "Revenue from operations",
    "Other Income": "Other income",
    "Cost of Materials Consumed": "Cost of materials consumed",
    "Employee Benefits Expense": "Employee benefits expense",
    "Finance Costs": "Finance costs",
    "Depreciation & Amortisation": "Depreciation and amortisation expense",
    "Tax Expense": "Tax expense",
    "Other Expenses": "Other expenses",
    "Short Term Borrowings": "Short-term borrowings",
    "Long Term Borrowings": "Long-term borrowings",
    "Short Term Loans & Advances": "Short-term loans and advances",
    "Long Term Investments": "Non-current investments",
    "Employee Benefit Expense": "Employee benefits expense",
}

#: "Fixed Assets" is the odd one, and it is NOT an alias — it is a heading.
#: Schedule III puts Tangible and Intangible UNDER it, and this module presents
#: them as separate lines, so the caption a CA picked is real but under-specified
#: rather than merely spelled differently. Resolved from the account's own
#: subtype instead of guessed flat: all three accounts carrying it in production
#: are tangible (Computers & Laptops, Furniture & Fixtures, Office Equipment),
#: and aliasing it to Tangible would still have been wrong the first time
#: somebody mapped goodwill to it.
_FIXED_ASSETS_HEADING = "Fixed Assets"


def accepted_stored_spellings() -> frozenset:
    """Every string a stored `schedule_iii_mapping` may hold and `canonical_caption` can read: the captions the engine presents,
    the older spellings it still honours and the 'Fixed Assets' heading. Migration 520's CHECK lists exactly this set, pinned by
    tests/test_the_chart_mapping_check_lists_what_the_classifier_reads.py and by the real-Postgres test beside the migration."""
    return frozenset(CAPTIONS) | frozenset(CAPTION_ALIASES) | {_FIXED_ASSETS_HEADING}


def canonical_caption(mapping: str | None, account_subtype: str | None = None) -> str | None:
    """The caption a stored mapping means, or None if this module cannot say.

    None is the honest answer for an unknown string and the callers treat it as
    "no mapping" — the column is free text with no CHECK, an importer can put
    anything in it, and trusting an unknown value would carry it into the
    year-end translation to land wherever that table's fallback points.
    """
    if not mapping:
        return None
    mapping = mapping.strip()
    if mapping in CAPTIONS:
        return mapping
    if mapping in CAPTION_ALIASES:
        return CAPTION_ALIASES[mapping]
    if mapping == _FIXED_ASSETS_HEADING:
        sub = (account_subtype or "").lower()
        return ("Intangible assets" if "intangible" in sub or "goodwill" in sub
                else "Property, Plant and Equipment")
    return None


# ── Balance Sheet grouping — Companies Act 2013, Schedule III, Part I ──────────
#: Every dash a subtype can arrive with: the hyphen a keyboard types, and the en dash, em dash, non-breaking hyphen, figure dash
#: and minus sign that a word processor or a spreadsheet substitutes for it. Folding only the first sent "Non–current Investments"
#: (an en dash) to Current investments once that caption existed (the review of POST-A-595, 18-12-2026).
_DASHES = re.compile("[-\u2010\u2011\u2012\u2013\u2014\u2015\u2212]")


def fold_subtype(account_subtype: str | None) -> str:
    """The subtype as the keyword tests read it: lower case, every dash a space, "noncurrent" two words, one space between words.

    The keywords below are written "long term" and "non current", and a subtype a human typed as "Long-term borrowings",
    "Non–current investments" or "Noncurrent investments" means the same thing. One fold for every reader here, rather than a
    second spelling on every keyword.
    """
    sub = _DASHES.sub(" ", (account_subtype or "").lower())
    sub = re.sub(r"\bnoncurrent\b", "non current", sub)
    return " ".join(sub.split())


def bs_bucket(account_type: str, account_subtype: str | None,
              schedule_iii_mapping: str | None = None) -> str | None:
    """Map an account to a Schedule III Balance Sheet caption. Returns None for
    accounts that do not belong on the Balance Sheet (e.g. Revenue/Expense).

    THE CA'S OWN MAPPING WINS (ACC-10). `chart_of_accounts.schedule_iii_mapping`
    is an explicit decision a human made about where THIS account presents, and
    it used to be written by the CSV importer, displayed by a read-only screen,
    and read by no computation at all — so a CA could spend an afternoon on the
    Schedule III Mapping screen and the Balance Sheet would not move by a rupee.

    The subtype scan below is the FALLBACK, and it is a keyword match on free
    text: an account whose subtype happens not to contain the magic substring
    lands in "Other current assets" with no warning. That is fine as a default
    and indefensible as the only answer, which is why an explicit mapping now
    outranks it and why `classify()` reports how many balances reached a
    residual caption by default rather than by decision.

    A mapping that is not a caption this module knows is IGNORED rather than
    trusted: the column is free text with no CHECK, an importer can put anything
    in it, and an unknown string would otherwise travel into the year-end
    translation and land wherever that table's fallback points.
    """
    sub = fold_subtype(account_subtype)
    typ = (account_type or "").lower()

    # The mapping is honoured only once the account is known to belong on this
    # statement. Checking it first let a Revenue account carrying an
    # "Inventories" mapping return a Balance Sheet caption — which is a mistake
    # in the data, not an instruction, and would have put turnover on the
    # balance sheet.
    if typ in ("equity", "liability", "asset"):
        chosen = canonical_caption(schedule_iii_mapping, account_subtype)
        if chosen in BALANCE_SHEET_CAPTIONS:
            return chosen

    if typ == "equity":
        if (applied := _share_money_caption(sub)) is not None:
            return applied
        # "Share capital" vs "Reserves and surplus" (Schedule III, Part I, EQ&L)
        if "share capital" in sub or "capital" in sub:
            return "Share capital"
        return "Reserves and surplus"
    if typ == "liability":
        return _liability_caption(sub)
    if typ == "asset":
        return _non_current_asset_caption(sub) or _current_asset_caption(sub)
    return None


def _says_non_current(sub: str) -> bool:
    """Whether a folded subtype says its item falls due after twelve months: Division I's "long-term", or "non-current", the word
    the same captions take under Ind AS and that a CA types as often."""
    return "long term" in sub or "non current" in sub


def _share_money_caption(sub: str) -> str | None:
    """Money taken for shares not yet issued, on whichever side the CA typed the ledger (a practice opens it as equity or as a
    liability), or None. Note G(g) splits application money by whether it can be refunded: what is due for refund is an Other current
    liability, and what is not is the face's own caption."""
    if "share warrant" in sub:
        return "Money received against share warrants"
    if "share application" in sub or "application money" in sub:
        return "Other current liabilities" if "refund" in sub else "Share application money pending allotment"
    return None


def _liability_caption(sub: str) -> str:
    """A liability's caption from its folded subtype; the residual is Other current liabilities. Split out of bs_bucket so each
    side reads as one list of tests (POST-A-595 added the provisions and the other long-term liabilities)."""
    if (applied := _share_money_caption(sub)) is not None:
        return applied
    if "deferred tax" in sub:
        return "Deferred tax liabilities (Net)"
    # A provision is its own caption on both sides of the twelve months (POST-A-595): Division I lists Long-term and
    # Short-term provisions apart from borrowings and other liabilities. A subtype that does not say long term is read as
    # current, as the borrowings below are.
    # The WORD provision, so "Provisional ..." is not one, and not where the subtype names a borrowing ("Provision ... term loan",
    # "... debenture"), which the borrowing tests below have always placed (the review of POST-A-595, 18-12-2026).
    if re.search(r"\bprovisions?\b", sub) and not any(k in sub for k in ("loan", "debenture", "borrowing")):
        return "Long-term provisions" if _says_non_current(sub) else "Short-term provisions"
    if "other long term liabilit" in sub or "other non current liabilit" in sub:
        return "Other Long-term liabilities"
    # Bare "payable" included: the seeded vocabulary (coa_seed_service /
    # migration 197) tags Trade Payables with subtype "Payable" — without
    # it, Trade Payables showed ₹0 on the backend Schedule III while the
    # frontend statement (looser keywords) showed it correctly. Statutory-
    # dues subtypes ("GST Payable", "TDS Payable", …) are excluded so they
    # keep falling through to Other Current Liabilities; the seeded ones
    # carry "Current Liability" and never matched anyway.
    if "trade payable" in sub or "creditor" in sub:
        return "Trade payables"
    if "payable" in sub and not any(
        k in sub for k in ("gst", "tds", "tax", "duty", "pf", "esi", "salary", "wage", "statutory")
    ):
        return "Trade payables"
    # Short-term FIRST: the seeded subtype "Short Term Loan" contains
    # "term loan", so testing the long-term branch first presented every
    # working-capital loan as a non-current borrowing.
    # "credit card": a company card outstanding is a loan repayable on
    # demand from a bank, which is what Schedule III Division I puts under
    # Short-term Borrowings — the same caption the overdraft subtype
    # already lands in, and for the same reason. Added with the card
    # account type (BANK-21, migration 386); without it the subtype
    # 'Credit Card' would fall through to Other Current Liabilities BY
    # ACCIDENT rather than by a decision.
    # A READING, not the text's words: Schedule III's note F lists "Loans repayable on demand (A) from banks" under
    # Short-term borrowings and does not name a credit card (read 17-12-2026), so that the card's balance is such a loan
    # is this module's reading, and the alternative presentation (Other Current Liabilities) is defensible.
    # Both are current liabilities, so no total and no sub-total moves;
    # only which of two captions the figure sits on.
    if ("short term" in sub or "overdraft" in sub or "cc limit" in sub
            or "credit card" in sub):
        return "Short-term borrowings"
    if "long term" in sub or "term loan" in sub or "debenture" in sub:
        return "Long-term borrowings"
    return "Other current liabilities"


def _non_current_asset_caption(sub: str) -> str | None:
    """A non-current asset's caption from the folded subtype, or None to ask the current-asset tests."""
    # A deferred tax asset is its own non-current caption (POST-A-595); without this it fell to Other current assets.
    if "deferred tax" in sub:
        return "Deferred tax assets (net)"
    # Intangibles FIRST — their subtype ("Intangible Asset") also
    # contains "asset"-family keywords the tangible test matches. One still being developed is a caption of its own, asked before the
    # finished ones it would otherwise be read as, and before capital work-in-progress, which is of tangible assets.
    if ("intangible" in sub or "software" in sub) and ("under development" in sub or "in progress" in sub):
        return "Intangible assets under development"
    if "intangible" in sub or "goodwill" in sub or "software" in sub:
        return "Intangible assets"
    # BEFORE the tangible test, whose keywords a hand-typed subtype like
    # "Capital Work in Progress - Plant" would otherwise match first,
    # presenting an asset under construction as one in use.
    if ("work in progress" in sub or "cwip" in sub
            or "capital work" in sub or "under construction" in sub):
        return "Capital work-in-progress"
    if any(k in sub for k in (
        "fixed asset", "tangible", "plant", "machinery", "furniture", "building", "vehicle",
    )):
        return "Property, Plant and Equipment"
    # Current investments are a caption of their own under Current assets (POST-A-595). "non current investment" contains
    # "current investment", so the non-current words are asked first; an investment whose subtype says neither stays
    # non-current, as it always has.
    if "investment" in sub:
        if "current investment" in sub and "non current" not in sub:
            return "Current investments"
        return "Non-current investments"
    return None


def _current_asset_caption(sub: str) -> str:
    """A current asset's caption from the folded subtype; the residual is Other current assets. Long-term loans and advances and
    other non-current assets are asked here because their keywords sit beside the short-term ones they must be told from."""
    if "inventor" in sub or "stock" in sub:
        return "Inventories"
    # Bare "receivable": the seeded subtype is "Receivable" (TDS
    # Receivable / Advance Tax carry "Tax", so they don't over-match).
    if "trade receivable" in sub or "debtor" in sub or "receivable" in sub:
        return "Trade receivables"
    if "cash" in sub or "bank" in sub:
        return "Cash and cash equivalents"
    # Long-term loans and advances are asked before the short-term ones (POST-A-595), whose "advance" keyword would take them.
    if "long term loan" in sub or (_says_non_current(sub) and ("advance" in sub or "loan" in sub)):
        return "Long-term loans and advances"
    if "short term loan" in sub or "advance" in sub:
        return "Short-term loans and advances"
    if "other non current asset" in sub:
        return "Other non-current assets"
    return "Other current assets"


# ── Statement of P&L grouping — Companies Act 2013, Schedule III, Part II ──────
def pl_bucket(account_type: str, account_subtype: str | None,
              schedule_iii_mapping: str | None = None) -> str | None:
    """Map an account to a Schedule III P&L caption. Returns None for non-P&L
    accounts. The CA's own `schedule_iii_mapping` wins — see bs_bucket."""
    sub = fold_subtype(account_subtype)
    typ = (account_type or "").lower()

    # Same rule, same reason — see bs_bucket.
    if typ in ("revenue", "expense"):
        chosen = canonical_caption(schedule_iii_mapping, account_subtype)
        if chosen in PROFIT_LOSS_CAPTIONS:
            return chosen

    if typ in ("revenue", "expense") and "exceptional" in sub:
        return "Exceptional items"
    if typ == "revenue":
        if "other income" in sub or "interest income" in sub or "dividend" in sub:
            return "Other income"
        return "Revenue from operations"
    if typ == "expense":
        # Full statutory name, not a shorthand key — apps/web's Accounting >
        # P&L tab now consumes this string DIRECTLY as a display caption (via
        # builders.profit_loss()'s schedule_iii_caption field), not just as an
        # internal lookup key the way build_schedule_iii() below uses it. A
        # mismatched shorthand ("Cost of Materials") silently dropped this
        # entire line from that tab even though the grand total (computed
        # independently of bucketing) was correct — caught 2026-07-25.
        # Asked before the materials test, whose "purchase" keyword would take a purchase of stock-in-trade (POST-A-595). A
        # subtype that says only "purchase" stays Cost of materials consumed, as it always has: which of the two a bare purchase
        # is turns on whether the goods are consumed or traded, which the subtype does not say.
        # The change in inventories FIRST: its own caption names Stock-in-Trade, so a subtype spelled like it would otherwise be
        # read as a purchase; and a purchase must SAY purchase, so "Stock-in-Trade written off" stays an Other expense (the review
        # of POST-A-595, 18-12-2026).
        if any(k in sub for k in ("change in inventor", "changes in inventor", "change in stock", "changes in stock")):
            return "Changes in inventories of finished goods, work-in-progress and Stock-in-Trade"
        if "stock in trade" in sub and "purchase" in sub:
            return "Purchases of Stock-in-Trade"
        if "material" in sub or "cost of goods" in sub or "purchase" in sub or "raw material" in sub:
            return "Cost of materials consumed"
        if "employee" in sub or "salary" in sub or "wages" in sub or "staff" in sub:
            return "Employee benefits expense"
        if "finance" in sub or "interest expense" in sub or "bank charge" in sub:
            return "Finance costs"
        if "depreciation" in sub or "amortisation" in sub or "amortization" in sub:
            return "Depreciation and amortisation expense"
        if "tax" in sub or "income tax" in sub or "deferred tax" in sub:
            return "Tax expense"
        return "Other expenses"
    return None


#: POST-A-726 point (11): the one placement this module makes by inference, said on the statement it affects. Schedule III,
#: Division I, lists "Loans repayable on demand ... from banks" under Short-term borrowings (note F) and "Other payables" under
#: Other current liabilities (note G), and names no credit card; the ICAI Guidance Note on Division I of Schedule III (Revised
#: January 2022) treats loans payable on demand as short-term borrowings (para 8.6.1.2) and gives statutory dues as its examples
#: of other payables (para 8.6.3), and does not name a credit card either. Cited by paragraph, not reproduced (ICAI copyright;
#: docs/compliance/readings-2026-12-15.md, point 11).
CREDIT_CARD_READING = (
    "A company credit card's balance is shown under Short-term borrowings. Schedule III names no credit card: it lists loans "
    "repayable on demand from banks under Short-term borrowings and other payables under Other current liabilities. The placement "
    "is an inference from the ICAI Guidance Note on Division I of Schedule III (Revised January 2022), para 8.6.1.2 (loans payable "
    "on demand are short-term borrowings), and Other current liabilities is a defensible alternative. To choose, map the account "
    "on the Schedule III screen.")


def presentation_readings(lines: list[dict]) -> list[dict]:
    """The placements on a statement that are this module's reading rather than the text's words or the CA's mapping, each once,
    with the accounts it reaches (POST-A-726 point (11)). A line carries `schedule_iii_caption`, `schedule_iii_basis`,
    `account_subtype` and `account_name`, as the balance sheet builder writes them; a mapped account is the CA's decision and is
    not a reading."""
    cards = sorted({str(ln.get("account_name") or "") for ln in lines
                    if ln.get("schedule_iii_caption") == "Short-term borrowings" and ln.get("schedule_iii_basis") != "mapping"
                    and "credit card" in fold_subtype(ln.get("account_subtype"))})
    return [{"caption": "Short-term borrowings", "accounts": cards, "sentence": CREDIT_CARD_READING}] if cards else []


def classify(account_type: str, account_subtype: str | None,
             schedule_iii_mapping: str | None = None) -> tuple[str | None, str]:
    """The caption AND how it was arrived at.

    Returns `(caption, basis)` where basis is one of:

      * `"mapping"`  — the CA said so, on the Schedule III Mapping screen or in
        the imported chart of accounts. The only answer with a human behind it.
      * `"subtype"`  — a keyword in the account's free-text subtype matched.
        Usually right, and never checked by anyone.
      * `"residual"` — nothing matched and the account landed on one of the
        section's "Other" lines. Schedule III HAS those lines so nothing goes
        unpresented, but a balance that reached one by default is not the same
        as a balance a CA put there, and a statement that cannot tell them apart
        is a statement nobody can review.

    "Revenue from operations" and "Reserves and surplus" are deliberately NOT
    residual even though they are the last branch of their section: they are
    also the right answer for the ordinary case, so reporting them as gaps
    would flag every well-classified client and teach people to ignore the
    count.

    The basis exists so a report can SAY how many balances are on an "Other"
    line because nobody decided. That was the missing half of ACC-10: the
    mapping screen showed a green "37 of 53 accounts mapped" while the
    statements ignored the mapping entirely, so the count measured nothing.
    """
    chosen = canonical_caption(schedule_iii_mapping, account_subtype)
    if chosen in CAPTIONS:
        # Honoured only on the side it belongs to — an "Inventories" mapping on
        # a Revenue account is a mistake, not an instruction.
        caption = (bs_bucket(account_type, account_subtype, schedule_iii_mapping)
                   or pl_bucket(account_type, account_subtype, schedule_iii_mapping))
        # Compared against the CANONICAL form, not the raw string: an aliased
        # spelling resolves to a caption that is deliberately not equal to what
        # was stored, and comparing to the raw value would report every aliased
        # mapping as "subtype" — the CA's decision honoured but not credited.
        if caption == chosen:
            return caption, "mapping"

    caption = bs_bucket(account_type, account_subtype) or pl_bucket(account_type, account_subtype)
    if caption is None:
        return None, "residual"
    return caption, ("residual" if caption in RESIDUAL_CAPTIONS else "subtype")


def _line(label: str, paise: int, indent: bool = True,
          prior_paise: int | None = None) -> dict:
    return {"label": label, "paise": paise, "indent": indent,
            "prior_paise": prior_paise}


def _section(heading: str, lines: list[dict], total_paise: int, total_label: str,
             prior_total_paise: int | None = None) -> dict:
    return {"heading": heading, "lines": lines, "total_paise": total_paise,
            "total_label": total_label, "prior_total_paise": prior_total_paise}


# builders.profit_loss() keeps Cost of Goods Sold in its OWN "cost_of_sales"
# section (separate from "operating_expenses", so gross profit can be computed)
# — omitting it here silently dropped COGS from every Schedule III P&L entirely:
# "Cost of materials consumed" showed only the (near-zero, once goods purchases
# are reclassified into Inventory) "Purchases" balance, and "Total Expenses (II)"
# / "Profit for the Period" no longer reconciled against the displayed Revenue
# and Expense lines.
_PL_GROUPS = ("revenue", "operating_expenses", "cost_of_sales")


def bucket_amounts(pl: dict, bs: dict) -> tuple[dict[str, int], dict[str, int]]:
    """The authoritative P&L and Balance Sheet amounts, summed under their
    Schedule III captions. Returns (bs_buckets, pl_buckets).

    Extracted from build_schedule_iii so the Schedule III ratios
    (domain/reporting/ratios.py, Division I General Instructions item (xii))
    read the SAME numbers the statements present. A ratio computed from a second
    bucketing of the same ledger would drift from the balance sheet it is a note
    to — and the CA signs both.
    """
    # A line's balance is signed for its OWN side of the sheet (an asset's debit, a liability's or equity's credit, is positive). A
    # line the CA mapped to a caption on the OTHER side (a Liability-typed "Deferred Tax" ledger holding a debit, mapped to Deferred
    # tax assets (net); an Asset-typed provision for doubtful debts mapped to Short-term provisions) is signed the other way round,
    # so it is turned before it is added: unturned, the asset caption took -20 for a 20 debit and the statement stopped balancing,
    # while the year-end engine, which signs by line, showed +20 (the review of POST-A-595, 18-12-2026).
    bs_buckets: dict[str, int] = {}
    for side, sections in (("asset", bs.get("assets", [])), ("other", bs.get("liabilities", [])), ("other", bs.get("equity", []))):
        for section in sections:
            for ln in section.get("lines", []):
                cap = _caption_of(ln, bs_bucket)
                if cap:
                    amount = ln.get("balance_paise", 0)
                    if (cap in ASSET_CAPTIONS) != (side == "asset"):
                        amount = -amount
                    bs_buckets[cap] = bs_buckets.get(cap, 0) + amount

    pl_buckets: dict[str, int] = {}
    for group in _PL_GROUPS:
        for ln in pl.get(group, {}).get("lines", []):
            cap = _caption_of(ln, pl_bucket)
            if cap:
                amount = ln.get("amount_paise", 0)
                if (cap in PL_INCOME_CAPTIONS) != (group == "revenue"):
                    amount = -amount
                pl_buckets[cap] = pl_buckets.get(cap, 0) + amount
    return bs_buckets, pl_buckets


def residual_balances(pl: dict, bs: dict) -> dict:
    """How many balances sit on an "Other" line because nobody decided, and how much money (POST-A-097).

    `classify` says WHICH decided for every account: `"mapping"` (the CA mapped it), `"subtype"` (a keyword in its subtype matched) or
    `"residual"` (nothing matched and it landed on a caption in `RESIDUAL_CAPTIONS`). The builders put that on every statement line as
    `schedule_iii_basis`, and nothing counted it, so the mapping screen's green "N of M accounts mapped" measured the chart and not the
    books: an account with no balance counted the same as the one holding the year's deposits. This counts the other thing, over the
    lines the statements actually present (an account with no balance is not a line), so the number is a fact about this client's year.

    `absolute_paise` is the sum of the absolute balances, because a debit and a credit balance both sit on a line nobody chose and a
    plain sum would let them cancel. `by_caption` names which line each landed on. A line with NO basis (a statement built elsewhere,
    which predates the key), and one that `classify` could place on no caption at all, is not counted and not guessed at;
    `unjudged_lines` says how many there were, so a count of zero is never a claim about lines this could not read.
    """
    accounts = 0
    absolute = 0
    unjudged = 0
    by_caption: dict[str, dict[str, int]] = {}

    def take(line: dict, amount_key: str) -> None:
        nonlocal accounts, absolute, unjudged
        basis = line.get("schedule_iii_basis")
        caption = line.get("schedule_iii_caption")
        if basis is None:
            unjudged += 1
            return
        if basis != "residual":
            return
        if caption not in RESIDUAL_CAPTIONS:
            # `classify` also answers (None, "residual") for an account whose type is on neither statement: it sits on no
            # "Other" line, it sits on none, and saying it did would be a second wrong answer about it.
            unjudged += 1
            return
        amount = abs(int(line.get(amount_key) or 0))
        accounts += 1
        absolute += amount
        row = by_caption.setdefault(caption, {"accounts": 0, "absolute_paise": 0})
        row["accounts"] += 1
        row["absolute_paise"] += amount

    for section in (*bs.get("assets", []), *bs.get("liabilities", []), *bs.get("equity", [])):
        for ln in section.get("lines", []):
            take(ln, "balance_paise")
    for group in _PL_GROUPS:
        for ln in pl.get(group, {}).get("lines", []):
            take(ln, "amount_paise")
    return {
        "accounts": accounts,
        "absolute_paise": absolute,
        "by_caption": dict(sorted(by_caption.items())),
        "unjudged_lines": unjudged,
    }


def _caption_of(line: dict, fallback_bucket) -> str | None:
    """The caption the BUILDER already put on this line, or the bucket scan if
    the line predates it.

    THIS IS THE STEP THAT MAKES THE MAPPING SCREEN MEAN SOMETHING (ACC-10).
    `builders` resolves each account's caption through `classify`, which honours
    `chart_of_accounts.schedule_iii_mapping`. Re-deriving it here from the
    subtype alone would throw that away — which is exactly what happened for as
    long as the mapping existed: it was written by the importer, shown on a
    read-only screen, and read by nothing, so a CA could map every account and
    the Balance Sheet would not move by a rupee.

    The fallback survives because `bucket_amounts` is also handed statement
    dicts built elsewhere (the year-end snapshots, and any caller that
    constructs a document by hand), and a line with no caption on it is not an
    error — it is an older shape.
    """
    cap = line.get("schedule_iii_caption")
    if cap and cap in CAPTIONS:
        return cap
    return fallback_bucket(line.get("account_type", ""), line.get("account_subtype"))


# ── Comparatives — Schedule III, Division I, General Instructions para 5 ─────
#
# "Except in the case of the first Financial Statements laid before the Company
#  (after its incorporation) the corresponding amounts (comparatives) for the
#  immediately preceding reporting period for all items shown in the Financial
#  Statements including notes shall also be given."
#
# ALL ITEMS, INCLUDING NOTES. This is not presentation polish: a balance sheet
# with one column is not a Schedule III balance sheet, and a CA cannot sign it.
# The engine produced exactly one column until this was added, and the Reports
# hub said out loud that "the statements carry a previous-year column" — which
# was the second thing that page claimed and did not have.
#
# HOW THE SECOND COLUMN IS PRODUCED, AND WHY THAT WAY
#     By running build_schedule_iii's own body over the preceding year's P&L and
#     Balance Sheet and merging the result in, rather than by threading a second
#     amount through twenty-four call sites. Two consequences, both wanted:
#     the comparative CANNOT be computed by a different rule from the figure it
#     sits beside, and a caption added to one column is added to both or the
#     merge refuses.
#
#     The merge is positional and asserts the captions line up. They always do —
#     both documents come from the same builder with the same fixed labels — so
#     a mismatch means the two were not built by the same code, which is exactly
#     the thing that must never be presented as a comparative.
#
# THE EXCEPTION IS THE STATUTE'S OWN. A company's first financial statements
# after incorporation have no preceding period, and para 5 excepts them. The
# same is true of a client's first year on this platform, so the document says
# `comparatives.present: false` with the reason rather than inventing a column
# of zeros — which would assert the business had nil everything last year.

_COMPARATIVE_SECTIONS = (
    ("balance_sheet", "equity_and_liabilities"),
    ("balance_sheet", "assets"),
    ("profit_and_loss", "revenue"),
    ("profit_and_loss", "expenses"),
)

_COMPARATIVE_TOTALS = (
    ("balance_sheet", "total_equity_liabilities_paise"),
    ("balance_sheet", "total_assets_paise"),
    ("profit_and_loss", "total_revenue_paise"),
    ("profit_and_loss", "total_expenses_paise"),
    ("profit_and_loss", "profit_before_exceptional_paise"),
    ("profit_and_loss", "exceptional_items_paise"),
    ("profit_and_loss", "profit_before_tax_paise"),
    ("profit_and_loss", "tax_expense_paise"),
    ("profit_and_loss", "profit_after_tax_paise"),
)

NO_COMPARATIVES_REASON = (
    "No preceding reporting period is on record for this client. Schedule III "
    "General Instructions para 5 requires corresponding amounts for the "
    "immediately preceding period for all items including notes, and excepts "
    "only the first financial statements laid before a company after its "
    "incorporation. A column of zeros is not the same disclosure — it would "
    "assert the business had nil against every caption last year."
)


def _attach_comparatives(doc: dict, prior: dict) -> None:
    """Merge the preceding year's document into this one as a second column.

    Positional, with the captions asserted. Both documents are built by the same
    function from the same fixed caption list, so a mismatch is not a data
    condition — it means the two columns were not produced by the same code, and
    presenting them side by side would be the exact defect comparatives exist to
    avoid."""
    for top, key in _COMPARATIVE_SECTIONS:
        cur_sections, prior_sections = doc[top][key], prior[top][key]
        if len(cur_sections) != len(prior_sections):
            raise ValueError(
                f"comparative mismatch in {top}.{key}: "
                f"{len(cur_sections)} sections this year, {len(prior_sections)} last")
        for cs, ps in zip(cur_sections, prior_sections, strict=False):
            if cs["heading"] != ps["heading"]:
                raise ValueError(
                    f"comparative mismatch: {cs['heading']!r} against {ps['heading']!r}")
            cs["prior_total_paise"] = ps["total_paise"]
            if len(cs["lines"]) != len(ps["lines"]):
                raise ValueError(f"comparative line-count mismatch in {cs['heading']!r}")
            for cl, plr in zip(cs["lines"], ps["lines"], strict=False):
                if cl["label"] != plr["label"]:
                    raise ValueError(
                        f"comparative mismatch: {cl['label']!r} against {plr['label']!r}")
                cl["prior_paise"] = plr["paise"]

    for top, key in _COMPARATIVE_TOTALS:
        doc[top][key.replace("_paise", "_prior_paise")] = prior[top][key]


def build_schedule_iii(pl: dict, bs: dict, fy_start: str, fy_end: str,
                       prior_pl: dict | None = None, prior_bs: dict | None = None,
                       prior_fy_start: str | None = None,
                       prior_fy_end: str | None = None) -> dict:
    """Group the authoritative P&L and Balance Sheet line amounts into the
    Companies Act 2013 Schedule III format with section subtotals, with the
    preceding period's corresponding amounts beside them (General Instructions
    para 5) where a preceding period exists.

    `pl` is a builders.profit_loss() dict (revenue/operating_expenses sections
    with `amount_paise` lines); `bs` is a builders.balance_sheet() dict
    (assets/liabilities/equity sections with `balance_paise` lines). Both carry
    `account_type`/`account_subtype` presentation hints on each line.
    `prior_pl` / `prior_bs` are the same two things for the preceding period.
    """
    doc = _build_one_year(pl, bs, fy_start, fy_end)
    # Of the reporting period only: the comparative column is a presentation of the year before, and the mapping decision
    # it would be counted against is today's (POST-A-097).
    doc["residual_balances"] = residual_balances(pl, bs)
    if prior_pl is not None and prior_bs is not None:
        _attach_comparatives(doc, _build_one_year(
            prior_pl, prior_bs, prior_fy_start or "", prior_fy_end or ""))
        doc["comparatives"] = {
            "present": True,
            "period": {"fy_start": prior_fy_start, "fy_end": prior_fy_end},
            "reason": None,
        }
    else:
        doc["comparatives"] = {"present": False, "period": None,
                               "reason": NO_COMPARATIVES_REASON}
    return doc


def _build_one_year(pl: dict, bs: dict, fy_start: str, fy_end: str) -> dict:
    """One column. Called twice by build_schedule_iii — once for the reporting
    period and once for the preceding one — so neither can be computed by a rule
    the other does not use."""
    return lay_out(*bucket_amounts(pl, bs), fy_start, fy_end)


def lay_out(bs_buckets: dict[str, int], pl_buckets: dict[str, int], fy_start: str, fy_end: str) -> dict:
    """The two statements in Division I's order from amounts already under its captions. A group's statements are laid out by it too."""
    def gb(k: str) -> int:
        return bs_buckets.get(k, 0)

    def gp(k: str) -> int:
        return pl_buckets.get(k, 0)

    # ── Balance Sheet: Equity & Liabilities ──────────────────────────────────
    share_cap, reserves, warrants = (gb("Share capital"), gb("Reserves and surplus"),
                                     gb("Money received against share warrants"))
    shareholders_funds = share_cap + reserves + warrants
    # A heading of its own on the face, inside neither the shareholders' funds above it nor the non-current liabilities below.
    app_money = gb("Share application money pending allotment")
    ltb, dtl = gb("Long-term borrowings"), gb("Deferred tax liabilities (Net)")
    oltl, ltp = gb("Other Long-term liabilities"), gb("Long-term provisions")
    non_current_liab = ltb + dtl + oltl + ltp
    stb, tp, ocl = gb("Short-term borrowings"), gb("Trade payables"), gb("Other current liabilities")
    stp = gb("Short-term provisions")
    current_liab = stb + tp + ocl + stp
    total_equity_liab = shareholders_funds + app_money + non_current_liab + current_liab

    equity_and_liabilities = [
        _section("I. Shareholders' Funds", [
            _line("Share capital", share_cap),
            _line("Reserves and surplus", reserves),
            _line("Money received against share warrants", warrants),
        ], shareholders_funds, "Total Shareholders' Funds"),
        _section("II. Share Application Money Pending Allotment", [
            _line("Share application money pending allotment", app_money),
        ], app_money, "Total Share Application Money"),
        _section("III. Non-Current Liabilities", [
            _line("Long-term borrowings", ltb),
            _line("Deferred tax liabilities (Net)", dtl),
            _line("Other Long-term liabilities", oltl),
            _line("Long-term provisions", ltp),
        ], non_current_liab, "Total Non-Current Liabilities"),
        _section("IV. Current Liabilities", [
            _line("Short-term borrowings", stb),
            _line("Trade payables", tp),
            _line("Other current liabilities", ocl),
            _line("Short-term provisions", stp),
        ], current_liab, "Total Current Liabilities"),
    ]

    # ── Balance Sheet: Assets ────────────────────────────────────────────────
    tangible, intangible, lt_inv = gb("Property, Plant and Equipment"), gb("Intangible assets"), gb("Non-current investments")
    # Capital work-in-progress is its own line (Division I Part I, Non-current
    # assets, after the fixed assets -- the caption's comment above says so) and
    # it used to be read by nothing: the statement's assets were short by
    # exactly the balance and `is_balanced` said False.
    cwip = gb("Capital work-in-progress")
    intangible_dev = gb("Intangible assets under development")
    dta, ltla, onca = gb("Deferred tax assets (net)"), gb("Long-term loans and advances"), gb("Other non-current assets")
    non_current_assets = tangible + intangible + cwip + intangible_dev + lt_inv + dta + ltla + onca
    cur_inv = gb("Current investments")
    inv, tr, cash = gb("Inventories"), gb("Trade receivables"), gb("Cash and cash equivalents")
    stla, oca = gb("Short-term loans and advances"), gb("Other current assets")
    current_assets = cur_inv + inv + tr + cash + stla + oca
    total_assets = non_current_assets + current_assets

    assets = [
        _section("I. Non-Current Assets", [
            _line("Property, Plant and Equipment", tangible),
            _line("Intangible assets", intangible),
            _line("Capital work-in-progress", cwip),
            _line("Intangible assets under development", intangible_dev),
            _line("Non-current investments", lt_inv),
            _line("Deferred tax assets (net)", dta),
            _line("Long-term loans and advances", ltla),
            _line("Other non-current assets", onca),
        ], non_current_assets, "Total Non-Current Assets"),
        _section("II. Current Assets", [
            _line("Current investments", cur_inv),
            _line("Inventories", inv),
            _line("Trade receivables", tr),
            _line("Cash and cash equivalents", cash),
            _line("Short-term loans and advances", stla),
            _line("Other current assets", oca),
        ], current_assets, "Total Current Assets"),
    ]

    # ── Statement of Profit & Loss ───────────────────────────────────────────
    rev_ops, other_income = gp("Revenue from operations"), gp("Other income")
    total_revenue = rev_ops + other_income

    materials = gp("Cost of materials consumed")
    purchases_sit = gp("Purchases of Stock-in-Trade")
    inv_change = gp("Changes in inventories of finished goods, work-in-progress and Stock-in-Trade")
    emp = gp("Employee benefits expense")
    finance = gp("Finance costs")
    depr = gp("Depreciation and amortisation expense")
    other_exp = gp("Other expenses")
    tax_exp = gp("Tax expense")  # shown below the line, not in "Total Expenses (II)"
    exceptional = gp("Exceptional items")   # Part II, VI: a charge is positive, a gain negative; below the line, like the tax
    operating_expenses = materials + purchases_sit + inv_change + emp + finance + depr + other_exp
    # V less VI. VIII "Extraordinary items" is not held apart by the books, so VII and IX are one figure.
    profit_before_exceptional = total_revenue - operating_expenses
    profit_before_tax = profit_before_exceptional - exceptional
    profit_after_tax = profit_before_tax - tax_exp

    revenue = [
        _section("I. Revenue", [
            _line("Revenue from operations", rev_ops),
            _line("Other income", other_income),
        ], total_revenue, "Total Revenue (I)"),
    ]
    expenses = [
        _section("II. Expenses", [
            _line("Cost of materials consumed", materials),
            _line("Purchases of Stock-in-Trade", purchases_sit),
            _line("Changes in inventories of finished goods, work-in-progress and Stock-in-Trade", inv_change),
            _line("Employee benefits expense", emp),
            _line("Finance costs", finance),
            _line("Depreciation and amortisation expense", depr),
            _line("Other expenses", other_exp),
        ], operating_expenses, "Total Expenses (II)"),
    ]

    return {
        "period": {"fy_start": fy_start, "fy_end": fy_end},
        "balance_sheet": {
            "equity_and_liabilities": equity_and_liabilities,
            "assets": assets,
            "total_equity_liabilities_paise": total_equity_liab,
            "total_assets_paise": total_assets,
            "is_balanced": total_assets == total_equity_liab,
        },
        "profit_and_loss": {
            "revenue": revenue,
            "expenses": expenses,
            "total_revenue_paise": total_revenue,
            "total_expenses_paise": operating_expenses,
            "profit_before_exceptional_paise": profit_before_exceptional,
            "exceptional_items_paise": exceptional,
            "profit_before_tax_paise": profit_before_tax,
            "tax_expense_paise": tax_exp,
            "profit_after_tax_paise": profit_after_tax,
        },
    }


# ── Rounding off — Schedule III, Division I, General Instructions para 4 ──────
#
# "The figures appearing in the Financial Statements shall be rounded off as
#  given below:
#     (a) total income less than one hundred crore rupees — to the nearest
#         hundreds, thousands, lakhs or millions, or decimals thereof;
#     (b) total income of one hundred crore rupees or more — to the nearest
#         lakhs, millions or crores, or decimals thereof.
#  Provided that once a unit of measurement is used, it shall be used
#  uniformly in the Financial Statements."
#
# Two things changed when MCA amended Schedule III on 24 March 2021, with
# effect from 1 April 2021, and both matter here:
#
#   * the test became TOTAL INCOME, where the original 2013 text said
#     TURNOVER. Total income is revenue from operations PLUS other income, so
#     a company with modest sales and large other income can cross the
#     threshold on a figure its turnover never reaches;
#   * "may be rounded off" became "SHALL be rounded off". Presenting figures
#     to the rupee is no longer one of the choices — the least coarse unit
#     the statute now offers is the nearest hundred.
#
# The unit is the CA's to choose from the permitted set; the statute fixes
# which set, not which member of it.

# Paise per unit. 1 rupee = 100 paise; 1 lakh = 1,00,000 rupees;
# 1 million = 10,00,000 rupees; 1 crore = 1,00,00,000 rupees.
ROUNDING_UNITS: dict[str, int] = {
    "hundreds":  100_00,
    "thousands": 1_000_00,
    "lakhs":     1_00_000_00,
    "millions":  10_00_000_00,
    "crores":    1_00_00_000_00,
}

# The caption that must appear on the face of the statements, so a reader
# knows what the figures are denominated in.
ROUNDING_LABELS: dict[str, str] = {
    "hundreds":  "₹ in hundreds",
    "thousands": "₹ in thousands",
    "lakhs":     "₹ in lakhs",
    "millions":  "₹ in millions",
    "crores":    "₹ in crores",
}

# One hundred crore rupees, in paise — the para 4 threshold.
HUNDRED_CRORE_PAISE = 100 * 1_00_00_000 * 100

_UNITS_BELOW_THRESHOLD = ["hundreds", "thousands", "lakhs", "millions"]
_UNITS_AT_OR_ABOVE_THRESHOLD = ["lakhs", "millions", "crores"]


def permitted_rounding_units(total_income_paise: int) -> list[str]:
    """The units para 4 allows for this total income, coarsest last.

    The threshold is "one hundred crore rupees or more", so exactly one
    hundred crore falls in limb (b) — a >= test, not >.
    """
    if total_income_paise >= HUNDRED_CRORE_PAISE:
        return list(_UNITS_AT_OR_ABOVE_THRESHOLD)
    return list(_UNITS_BELOW_THRESHOLD)


def default_rounding_unit(total_income_paise: int) -> str:
    """A sensible default from the permitted set, if the CA expresses no
    preference. Chosen so the largest figures stay legible without collapsing
    the small ones to nothing: broadly, keep four to six significant digits.

    Para 4 does not prescribe a default — it fixes only the permitted set —
    so this is a presentation choice and a CA may override it with any other
    permitted unit.
    """
    permitted = permitted_rounding_units(total_income_paise)
    # Coarsest unit that still leaves total income with at least three
    # significant digits. Coarsest, because Indian statements are read in
    # lakhs and crores far more often than in hundreds; three digits, because
    # a unit so coarse that the headline figure reads "2" has thrown away the
    # precision the reader came for.
    for unit in reversed(permitted):
        if abs(total_income_paise) // ROUNDING_UNITS[unit] >= 100:
            return unit
    # Every permitted unit swallows the figure — a dormant or tiny client.
    # Take the finest one on offer.
    return permitted[0]


def round_to_unit(paise: int, unit: str) -> int:
    """Round integer paise to the nearest whole `unit`, half away from zero.

    Half AWAY FROM ZERO rather than half up, so a loss and a profit of the
    same magnitude round to the same magnitude: -150 hundreds-of-paise and
    +150 both go to 2, not to -1 and +2. Asymmetric rounding would make a
    comparative column of losses drift against the profits beside it.

    Integer arithmetic throughout — never float. CLAUDE.md: every rupee
    calculation uses integer paise.
    """
    if unit not in ROUNDING_UNITS:
        raise ValueError(
            f"{unit!r} is not a Schedule III rounding unit; "
            f"expected one of {sorted(ROUNDING_UNITS)}"
        )
    divisor = ROUNDING_UNITS[unit]
    sign = -1 if paise < 0 else 1
    return sign * ((abs(paise) + divisor // 2) // divisor)


def round_section(lines: dict[str, int], unit: str) -> dict[str, int]:
    """Round every line in a section so the lines still sum to the rounded
    total of the section.

    Rounding each line independently is the obvious implementation and it is
    wrong for a financial statement: the rounded lines need not add up to the
    rounded total, so the statement does not foot, and — worse — the rounded
    Total Assets and rounded Total Equity & Liabilities can drift apart and
    the Balance Sheet stops balancing on its face for no reason but
    arithmetic.

    So the section total is rounded from the TRUE total, and the residual is
    handed out by largest remainder (the Hamilton apportionment): the lines
    whose discarded fraction was biggest are the ones nudged. That keeps every
    line within one unit of its own true value while making the column add up
    exactly. Because both sides of the Balance Sheet are struck from the same
    true totals, and those totals are equal, their rounded totals are equal
    too — so the sheet still balances after rounding.
    """
    if not lines:
        return {}
    divisor = ROUNDING_UNITS[unit]
    target = round_to_unit(sum(lines.values()), unit)

    rounded = {k: round_to_unit(v, unit) for k, v in lines.items()}
    residual = target - sum(rounded.values())
    if residual == 0:
        return rounded

    # Distance from the value that was rounded to, as a fraction of a unit —
    # the line rounded furthest is the one with most claim on an extra unit
    # (or least on keeping one). Ties break on the line name so the result is
    # deterministic rather than dict-order dependent.
    def _remainder(name: str) -> tuple[int, str]:
        return (abs(lines[name] - rounded[name] * divisor), name)

    order = sorted(lines, key=_remainder, reverse=True)
    step = 1 if residual > 0 else -1
    for name in order[:abs(residual)]:
        rounded[name] += step
    return rounded
