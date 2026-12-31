/**
 * ACC-22 — where a ledger row's DOCUMENT lives.
 *
 * A general ledger whose rows cannot name the document behind them is a ledger
 * a CA has to take on trust. `journal_entries.source_type` / `source_id` have
 * been filled in by all twenty-six posting paths since commit 99ac94b5, and
 * migration 400 with `domain/reporting/builders.ledger` carry them onto the
 * row; this is the one place that says where the CA goes when they click it.
 *
 * THE VOCABULARY IS PYTHON'S, AND THIS IS NOT A SECOND COPY OF IT.
 *     `apps/api/domain/accounting/journal_source.py` owns ALL_SOURCES and
 *     ENTRY_IS_THE_RECORD. This file maps a source to a SCREEN, which is a
 *     fact about Next.js routes that the backend cannot hold — so the map lives
 *     here and is pinned FROM THE PYTHON SIDE by
 *     `apps/api/tests/test_the_browser_can_open_the_document_the_ledger_names.py`.
 *     A guard written in apps/web would assert this file against a copy of
 *     itself and pass whenever both drifted together, which is exactly what the
 *     Schedule III caption list did for months.
 *
 * SOME SOURCES ARE THE ENTRY ITSELF.
 *     journal_source.ENTRY_IS_THE_RECORD — a manual journal, an opening balance,
 *     a trial-balance import, opening stock, a currency revaluation and a voucher
 *     brought in from the client's old books name no row to open, so they carry no
 *     source_id and the target is the JOURNAL ENTRY, addressed by `entry_id`.
 *     The journal editor renders a posted entry read-only, which is what the
 *     day book's own row click already relies on.
 *
 * A SOURCE WITH NOWHERE TO GO IS REFUSED AND NAMED, NEVER GUESSED.
 *     NO_ROUTE_REASON holds the sentence for such a source. It was empty from POST-A-096 to POST-A-969: the last two
 *     had a screen that could not open them by the id the row carries, and each now has a way in.
 *       * a settlement (`payroll_settlements.id`) opens on the payroll screen's Inputs tab, which shows the
 *         RECORDED settlement read from `GET /api/payroll/settlements/{id}`. The leaver's drawer computes a new
 *         one and showed none that was recorded, so sending the CA there would have read as "this is the
 *         document" when it was not.
 *       * a year-end adjustment (`year_end_adjustments.id`) lives under its ENGAGEMENT, which the row does not
 *         carry. It routes to the year-end list, which asks `GET /api/year-end/adjustments/{id}/engagement` and
 *         goes on to that engagement's Adjustments stage with the adjustment ringed. No new dynamic route is
 *         added under /clients/[id] (decision D10): both are query parameters on routes that exist.
 *     A source added tomorrow with no screen goes back on the map with its own sentence.
 */

/** One target: a route, and what to call the document in a sentence. */
export interface DocumentTarget {
  href: string;
  label: string;
}

/** A ledger row, as much of it as this module reads. */
export interface LedgerRowSource {
  entry_id: string;
  source_type: string | null;
  source_id: string | null;
}

/** journal_source.ENTRY_IS_THE_RECORD, in its own spelling. */
export const ENTRY_IS_THE_RECORD: readonly string[] = ["manual", "Opening", "TrialBalance", "foreign_bank_entry", "carried_over_voucher", "opening_stock", "currency_revaluation"];

/** Module + sub-tab per source. The tab ids are the target page's own `TABS`
 *  values — a tab this page does not know is simply a tab the CA has to pick,
 *  so a typo here costs a click rather than a wrong document. */
const ROUTES: Record<string, { module: string; tab: string }> = {
  // Sales cycle.
  sales_invoice:         { module: "sales",        tab: "invoices" },
  credit_note:           { module: "sales",        tab: "credit-notes" },
  sales_debit_note:      { module: "sales",        tab: "debit-notes" },
  receipt:               { module: "sales",        tab: "receipts" },
  // Purchase cycle.
  purchase_bill:         { module: "purchases",    tab: "bills" },
  debit_note:            { module: "purchases",    tab: "debit-notes" },
  purchase_credit_note:  { module: "purchases",    tab: "credit-notes" },
  purchase_payment:      { module: "purchases",    tab: "payments" },
  bill_of_entry:         { module: "purchases",    tab: "bills-of-entry" },
  // Goods received and not billed at a period end (POST-B-210): the run opens its own day.
  goods_accrual:         { module: "purchases",    tab: "purchase-cycle" },
  // Credit a distributor sent to a registration of the client (POST-B-102): the distributor's months are on the registrations tab.
  isd_distribution:      { module: "compliance/gst", tab: "registrations" },
  // GST deducted from a supplier, or by a customer (POST-B-102): the same tab opens the month it is in, or the list of what customers deducted.
  gst_tds:               { module: "compliance/gst", tab: "registrations" },
  // Payroll. Both point at the RUN — the accrual and the disbursement are two
  // journals of one month's payroll.
  payroll_run:           { module: "payroll",      tab: "register" },
  payroll_disbursement:  { module: "payroll",      tab: "register" },
  // Fixed assets. All three point at the ASSET, because that is the row a CA
  // opens: a depreciation charge has no document of its own and its asset is
  // what explains it (journal_source says the same).
  fixed_asset:           { module: "fixed-assets", tab: "register" },
  depreciation:          { module: "fixed-assets", tab: "register" },
  asset_disposal:        { module: "fixed-assets", tab: "register" },
  amortisation_reclass:  { module: "fixed-assets", tab: "register" },
  // A revaluation or an impairment (POST-B-222) names its own entry, which may cover a whole class: the tab opens it.
  asset_valuation:       { module: "fixed-assets", tab: "values" },
  cwip_addition:         { module: "fixed-assets", tab: "cwip" },
  cwip_capitalisation:   { module: "fixed-assets", tab: "cwip" },
  // Manufacturing (POST-B-217): a run's conversion journal and its reversal open the run on the inventory page.
  production_voucher:    { module: "inventory",    tab: "production" },
  // Stock corrected by hand or written down (POST-A-981): the row names the movement, and the register opens its item's ledger on it.
  stock_adjustment:      { module: "inventory",    tab: "register" },
  stock_write_down:      { module: "inventory",    tab: "register" },
  // Banking.
  bank_transaction:      { module: "bank",         tab: "entries" },
  bank_overpayment:      { module: "bank",         tab: "entries" },
  // A leaver's settlement: the Inputs tab shows the RECORDED settlement the id names (POST-A-096).
  settlement:            { module: "payroll",      tab: "inputs" },
  // A year-end adjustment: the year-end list finds its engagement and opens that engagement's Adjustments stage.
  year_end_adjustment:   { module: "year-end",     tab: "adjustments" },
};

/** Why a source that names a document still has no screen to send the CA to.
 *  Rendered as a tooltip, so the row says what it cannot do rather than being
 *  silently inert. */
export const NO_ROUTE_REASON: Record<string, string> = {
  // A refund of a party's credit (POST-A-969): the statement opens by the party, and the row carries the refund's id.
  party_refund: "This refund is under the customer's or the supplier's statement, in \"What they hold in credit\".",
};

/** The journal entry itself, read-only for a posted one. */
export function journalEntryHref(clientId: string, entryId: string): string {
  return `/clients/${clientId}/accounting/journal/${entryId}/edit`;
}

/**
 * The document's own screen, with the sub-tab and the document in the URL:
 * `/clients/{c}/{module}?tab={tab}&doc={id}`.
 *
 * `doc` is ONE param for every kind rather than `?invoice=`, `?bill=`,
 * `?run=` — the screen already knows which kind its tab shows, so a param per
 * kind would be a vocabulary to keep in step with this one.
 */
export function documentHref(clientId: string, module: string, tab: string, docId: string): string {
  return `/clients/${clientId}/${module}?tab=${encodeURIComponent(tab)}&doc=${encodeURIComponent(docId)}`;
}

/**
 * The posting path a journal entry came from, spelled for a reader.
 *
 * DERIVED, NOT LISTED. journal_source.ALL_SOURCES is the canonical vocabulary
 * and a label map here would be a second copy of it, out of step the first time
 * one is added. Two of the values are CamelCase rather than snake_case
 * ("Opening", "TrialBalance") — journal_source.py explains why they keep their
 * original spelling — so both shapes are handled.
 * apps/api/tests/test_a_journal_source_reads_as_english.py holds the line from
 * the side that owns the vocabulary.
 */
export function sourceLabel(value: string | null | undefined): string {
  const v = (value ?? "").trim();
  if (!v) return "—";
  const spaced = v.replace(/([a-z])([A-Z])/g, "$1 $2").replace(/_/g, " ").trim();
  return spaced.charAt(0).toUpperCase() + spaced.slice(1).toLowerCase();
}

/**
 * Where this ledger row goes, or null when there is nowhere.
 *
 * Null has three causes and they are deliberately not distinguished HERE —
 * `noRouteReason` answers that, because a caller wanting a tooltip is a
 * different question from a caller wanting an href:
 *   * the entry carries no source at all (posted before its path stamped one);
 *   * the source names no screen (none today: NO_ROUTE_REASON is empty);
 *   * the source names a screen but the row carries no source_id, which would
 *     be a breadcrumb leading nowhere.
 */
export function documentTarget(clientId: string, row: LedgerRowSource): DocumentTarget | null {
  const st = (row.source_type ?? "").trim();
  if (!st) return null;
  if (ENTRY_IS_THE_RECORD.includes(st)) {
    return { href: journalEntryHref(clientId, row.entry_id), label: sourceLabel(st) };
  }
  const route = ROUTES[st];
  if (!route || !row.source_id) return null;
  return {
    href: documentHref(clientId, route.module, route.tab, row.source_id),
    label: sourceLabel(st),
  };
}

/** Why this row does not open, for a tooltip. Empty string when it does open,
 *  or when there is nothing to explain (no source at all). */
export function noRouteReason(row: LedgerRowSource): string {
  const st = (row.source_type ?? "").trim();
  if (!st) return "";
  if (ENTRY_IS_THE_RECORD.includes(st)) return "";
  if (NO_ROUTE_REASON[st]) return NO_ROUTE_REASON[st];
  if (ROUTES[st] && !row.source_id) {
    return `This ${sourceLabel(st).toLowerCase()} entry records no document id, so there is nothing to open.`;
  }
  if (!ROUTES[st]) return `No screen in this product shows a ${sourceLabel(st).toLowerCase()}.`;
  return "";
}

/** Every source this file routes — read by the guard on the Python side. */
export const ROUTED_SOURCES: readonly string[] = Object.keys(ROUTES);

/**
 * The sub-tab and document a screen was opened at.
 *
 * PURE — the caller passes `window.location.search` from inside an effect, the
 * way the `?cust=` convention on the Sales screen already does. Reading
 * `window` during render would break the static export's prerender, and
 * `useSearchParams` would need a Suspense boundary on every screen that took
 * one.
 *
 * A blank value reads as absent: `?doc=` with nothing after it is a link
 * somebody truncated, not a document with an empty id.
 */
export function openedAt(search: string): { tab: string | null; doc: string | null } {
  const p = new URLSearchParams(search);
  const clean = (v: string | null) => (v && v.trim() ? v.trim() : null);
  return { tab: clean(p.get("tab")), doc: clean(p.get("doc")) };
}
