"use client";

import Link from "next/link";
import { useJournalApprovalRule } from "@/lib/accounting/journalApprovalRule";
import { deleteActsOn, deleteAppliesTo, POSTED_LEFT_ALONE } from "@/lib/accounting/journalDeleteScope";
import { useEffect, useState, useCallback, useMemo, useRef } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { Plus, Trash2, Undo2 } from "lucide-react";
import { getSupabaseClient } from "@/lib/supabase/client";
import { selectAllKeyset } from "@/lib/supabase/selectAll";
import { DataTable, exportSelectedAction } from "@/components/ui/data-table";
import { type BulkAction, type Column, type FilterDef } from "@/lib/table/types";
import ReportExportButtons from "@/components/accounting/ReportExportButtons";
import { api, type DayBookEntry, type DayBookPage } from "@/lib/api";
import { usePermissions } from "@/lib/auth/AuthContext";
import PeriodPicker from "@/components/PeriodPicker";
import { resolvePeriodRange, type PeriodMode } from "@/lib/dates/periods";
import { readStatementShape, writeStatementShape, type StatementShape } from "@/lib/reports/statementShape";
import { sourceLabel, journalEntryHref } from "@/lib/accounting/sourceDocument";
import { toast } from "@/components/ui/use-toast";
import { formatDate, todayIstISO } from "@/lib/dates/format";
import { VoucherImportButton } from "@/components/accounting/VoucherImport";
import { arrayOrEmpty, objectOrNull } from "@/lib/api/shape";
import { readWindow } from "@/lib/lists/readWindow";
import { windowDescription } from "@/lib/lists/window";
import { ListWindowNotice } from "@/components/lists/ListWindowNotice";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { EntryNumber } from "@/components/accounting/books/EntryNumber";
import { citedAs } from "@/lib/accounting/entryNumber";
import { type JournalEntry, entryAmountPaise, dayBookRow, fmt } from "@/components/accounting/books/shared";

/** The Journal (manual entries) and the Day Book (every posted entry) of a client, one component in two modes. Moved out of the client Accounting page unchanged (the owner's decision of 11-12-2026, IST: a report opens in Reports). */

// ── Journal List ───────────────────────────────────────────────────────────
// The list only. Creating and correcting an entry happens on its own page
// (accounting/journal/[entryId]/edit), the way Sales Invoices and Purchase
// Bills already work — a journal is a document with many lines, and editing it
// inline under the table it belongs to left no room for the lock reason, the
// per-line errors, or the fact that correcting a POSTED entry is a different
// act from typing a new one.

const ENTRY_TYPES = ["Journal", "Sales", "Purchase", "Payment", "Receipt", "Contra", "Opening"] as const;

export function journalEditorHref(clientId: string, entryId: string): string {
  // One spelling of the route. lib/accounting/sourceDocument owns it because
  // the ledger's drill-through has to build the same link for an entry that IS
  // its own record (a manual journal, an opening balance, a trial-balance
  // import), and two builders of one href is one rename from a dead link.
  return journalEntryHref(clientId, entryId);
}

export function JournalList({ clientId, financialYear, onFinancialYearChange, mode = "manual" }: {
  clientId: string;
  financialYear: string;
  onFinancialYearChange: (fy: string) => void;
  /** "manual" is the authored Journal. "day_book" is every voucher that hit the
   *  ledger in the window, read-only — see the note below. */
  mode?: "manual" | "day_book";
}) {
  const router = useRouter();
  const dayBook = mode === "day_book";
  // A bulk action is offered only to someone its route admits (POST-A-455): Delete asks `accounting` `write` (Manager and
  // above) and Reverse posted asks `accounting` `approve` (a Partner), and both were offered to every member, who was refused.
  const { can: canDo } = usePermissions();
  const mayDeleteEntries = canDo("accounting", "write");
  // New Journal Entry and the voucher import write the books too (`accounting` `write`), and were drawn to an Executive.
  const mayWriteBooks = canDo("accounting", "write");
  const mayReverseEntries = canDo("accounting", "approve");
  // Where the firm has a Partner approve every manual journal, a posted entry is deleted only by someone who may approve
  // (POST-A-462): the server's own answer for this person (`may_post`), never a copy of the rule.
  const deleteRule = useJournalApprovalRule();
  const [entries, setEntries] = useState<JournalEntry[]>([]);
  const [entriesLoading, setEntriesLoading] = useState(true);
  const [entriesError, setEntriesError] = useState<string | null>(null);
  // THE DAY BOOK IS READ A WINDOW AT A TIME FROM THE SERVER (POST-A-091) and says when it stopped: `hasMore` is the
  // server's answer, never a comparison of the rows to the limit asked for. "Show more" grew the window for ONE client and
  // period: the ask carries the key it was made for, so a new period or client starts from the server's own window again in the
  // very render that changes it (resetting it in an effect afterwards read the new period twice, and the slower answer won).
  const [dayBookAsk, setDayBookAsk] = useState<{ key: string; limit: number } | null>(null);
  // Only the newest read may write the screen: a slower answer for the client or period just left must not replace this one.
  const entriesRequest = useRef(0);
  const [dayBookWindow, setDayBookWindow] = useState<{
    hasMore: boolean; limit: number; maxLimit: number; total: number;
    sources: { source_type: string | null; entries: number }[];
  } | null>(null);
  // THIS SCREEN SHOWS MANUAL ENTRIES ONLY, AND HAS NO WAY TO SHOW THE OTHERS.
  //
  // Every package a CA arrives from draws the same line. In TallyPrime the
  // document IS the voucher — recording a sales invoice creates no separate
  // journal behind it — and the Journal Register lists Journal-type vouchers
  // only. QuickBooks, Xero and Zoho Books do post behind documents, and all
  // three split it the same way: a Manual Journals list of what a human wrote,
  // and a separate Journal/General Ledger REPORT carrying every posting.
  //
  // This is the authored list. An auto-posted entry — the COGS behind an
  // invoice, the reversal behind a deleted one, opening balances — is the
  // mechanism working, not something the CA wrote, and showing it here invites
  // acting on it. There used to be a "Show system-generated entries" toggle;
  // it is gone, because a control that reveals rows no action on this screen
  // can touch is a trap rather than a feature.
  //
  // Those postings are not hidden, only moved to where they belong: per account
  // in Trial Balance and the Ledger drill-down, and as an immutable record of
  // who changed what in Settings -> Audit Log.
  //
  // AND, SINCE ACC-13, IN THE DAY BOOK — which is the OTHER half of the split
  // this note already describes. QuickBooks, Xero and Zoho all pair the manual
  // list with a report carrying every posting, and the report was the half that
  // did not exist: a CA who wanted "everything that hit the books on 14 August"
  // had to open each account's ledger in turn. `mode="day_book"` is that
  // report, off the same fetch (which has always loaded every entry in the
  // window and discarded the non-manual ones in the browser), and it is
  // READ-ONLY for the reason the removed toggle was removed — nothing on this
  // screen may act on an auto-posted entry, so the day book offers no action
  // that would invite it. Rows that ARE manual still open, because for those
  // the editor is the right destination.

  // The date window that SCOPES THE SERVER QUERY — which entries load at all —
  // exactly as Sales Invoices and Purchase Bills do it. Search, sort and
  // pagination over what loaded stay with the DataTable below. Before this the
  // tab pulled a client's ENTIRE ledger every visit; 12,836 entries with their
  // lines embedded is not a page load, it is a report.
  //
  // The period is held in the address (POST-A-707), so a day book of a chosen period can be linked and saved under
  // "My reports"; it is named by its kind (this financial year), so a saved day book opens on the year being looked at.
  const searchParams = useSearchParams();
  const shape = readStatementShape(searchParams);
  const setShape = (next: StatementShape) =>
    router.replace(`?${writeStatementShape(new URLSearchParams(searchParams.toString()), { ...next, by: "total", compare: false }).toString()}`, { scroll: false });
  const periodMode = shape.period;
  const customFrom = shape.from;
  const customTo = shape.to;
  const setPeriodMode = (period: PeriodMode) => setShape({ ...shape, period });
  const setCustomFrom = (from: string) => setShape({ ...shape, from });
  const setCustomTo = (to: string) => setShape({ ...shape, to });
  // The Day Book's one kind of document, held in its address too and read by the SERVER (POST-A-707, migration 821), so the
  // list, its count, its totals and its PDF and Excel files are all that kind's, and never a filter over one loaded window.
  const rawKind = dayBook ? (searchParams.get("source") ?? "") : "";
  const kind = /^[a-z][a-z0-9_]*$/.test(rawKind) ? rawKind : "";
  const setKind = (next: string) => {
    const q = new URLSearchParams(searchParams.toString());
    if (next) q.set("source", next); else q.delete("source");
    router.replace(`?${q.toString()}`, { scroll: false });
  };
  const journalRange = useMemo(
    () => resolvePeriodRange(periodMode, financialYear, { from: customFrom, to: customTo }),
    [periodMode, customFrom, customTo, financialYear],
  );
  const visibleEntries = useMemo(
    () => (dayBook ? entries : entries.filter((e) => e.source_type === "manual")),
    [entries, dayBook]
  );
  const dayBookKey = `${clientId}|${journalRange.start}|${journalRange.end}|${kind}`;
  const dayBookLimit = dayBookAsk && dayBookAsk.key === dayBookKey ? dayBookAsk.limit : undefined;

  const loadEntries = useCallback(async () => {
    if (!clientId || clientId === "_placeholder") return;
    const mine = ++entriesRequest.current;
    setEntriesLoading(true);
    try {
      // THE DAY BOOK IS THE SERVER'S PAGE, NOT A BROWSER READ OF `journal_entries` (POST-A-091). It used to embed every
      // entry's lines for the whole period and sum a debit column out of them here; the database now cuts the page and
      // sums each entry's lines, and the PDF and Excel files beside it read the very same function, so the screen and
      // the file cannot disagree. Newest first, as the table has always opened.
      if (dayBook) {
        const res = await api.accounting.dayBook(clientId, {
          start: journalRange.start, end: journalRange.end, limit: dayBookLimit, newestFirst: true,
          source: kind || undefined,
        });
        if (mine !== entriesRequest.current) return;
        const win = res?.success ? readWindow<DayBookEntry>(res.data, "entries", dayBookLimit ?? 500) : null;
        if (!win) throw new Error(res?.error || "Couldn't load the Day Book.");
        const page = objectOrNull<DayBookPage>(res.data);
        setEntries(win.rows.map(dayBookRow));
        setDayBookWindow({
          hasMore: win.hasMore, limit: win.limit, maxLimit: win.maxLimit,
          total: Number(page?.total_entries ?? win.rows.length),
          sources: arrayOrEmpty<{ source_type: string | null; entries: number }>(page?.sources),
        });
        setEntriesError(null);
        return;
      }
      setDayBookWindow(null);
      const supabase = getSupabaseClient();
      // KEYSET, not .range(). This query embeds journal_lines, and with OFFSET
      // paging Postgres re-runs the line aggregate for every entry in the
      // client's ledger on every page — measured at 12,836 aggregate runs and
      // 1,342 ms per page for a 12,836-entry client, thirteen pages deep, fired
      // four-wide. It did not just run slowly, it failed, and this tab showed
      // "Couldn't load journal entries". Keyset makes each page a bounded seek:
      // 835 aggregate runs, ~32 ms. See selectAllKeyset for the full numbers.
      // The Journal tab shows MANUAL entries only, so it filters source_type ON THE
      // SERVER (apex-accounting-reports-11): paging a client's whole FY of
      // auto-posted entries just to discard them in the browser — and reading zero
      // rows as "no manual journal entries" only after fetching everything — is
      // exactly the read-proportional-to-the-ledger CLAUDE.md's
      // reporting-performance rule forbids. (Every source is the Day Book's, above.)
      const { data, error: fetchErr } = await selectAllKeyset(() => supabase
        .from("journal_entries")
        // Alias the embed to `lines` so it matches the JournalEntry type (and the
        // amount column, which sums debit_paise across the entry's lines).
        .select("id, entry_date, reference_no, voucher_no, narration, entry_type, is_posted, source_type, lines:journal_lines(account_id, debit_paise, credit_paise, narration)")
        .eq("client_id", clientId)
        .is("deleted_at", null)
        .gte("entry_date", journalRange.start)
        .lte("entry_date", journalRange.end)
        .eq("source_type", "manual"));
      if (mine !== entriesRequest.current) return;
      if (fetchErr) throw fetchErr;
      // Display order, applied after the walk: keyset pages by id, so the
      // newest-first ordering the table wants is restored here.
      const sorted = ((data as unknown as JournalEntry[]) ?? []).slice().sort((a, b) =>
        b.entry_date === a.entry_date
          ? String(a.id).localeCompare(String(b.id))
          : String(b.entry_date).localeCompare(String(a.entry_date)));
      setEntries(sorted);
      setEntriesError(null);
    } catch (e) {
      if (mine !== entriesRequest.current) return;
      // The window notice belongs to a read that succeeded: after a failed one it would describe the period before.
      setDayBookWindow(null);
      setEntriesError(e instanceof Error ? e.message : "Couldn't load journal entries.");
    } finally {
      if (mine === entriesRequest.current) setEntriesLoading(false);
    }
  }, [clientId, journalRange.start, journalRange.end, dayBook, dayBookLimit, kind]);

  useEffect(() => { loadEntries(); }, [loadEntries]);

  // Memoised: journalBulkActions depends on it, and a fresh array each render
  // would rebuild the bulk actions on every keystroke in the table's search box.
  const journalColumns: Column<JournalEntry>[] = useMemo(() => [
    { key: "entry_date", header: "Date", accessor: (e) => e.entry_date, sortable: true, sticky: true, hideable: false, width: "7rem",
      render: (e) => <span className="text-ps-label whitespace-nowrap">{formatDate(e.entry_date)}</span> },
    { key: "reference_no", header: "Voucher / ref", accessor: (e) => citedAs(e.voucher_no, e.reference_no), searchable: true,
      render: (e) => <EntryNumber voucherNo={e.voucher_no} referenceNo={e.reference_no} /> },
    { key: "narration", header: "Narration", accessor: (e) => e.narration, searchable: true,
      render: (e) => <span className="text-ps-body">{e.narration}</span> },
    { key: "entry_type", header: "Type", accessor: (e) => e.entry_type, sortable: true,
      render: (e) => <span className="text-ps-hint">{e.entry_type}</span> },
    { key: "amount", header: "Amount", accessor: (e) => entryAmountPaise(e), align: "right",
      exportValue: (e) => entryAmountPaise(e) / 100,
      render: (e) => <span className="font-mono text-ps-body">{fmt(entryAmountPaise(e))}</span> },
    // Not in the Day Book: it lists POSTED entries only, so the column would say "Posted" on every row. The Journal tab
    // is where a draft is, and where it is posted or discarded.
    ...(dayBook ? [] : [{ key: "status", header: "Status", accessor: (e: JournalEntry) => (e.is_posted ? "Posted" : "Draft"),
      render: (e: JournalEntry) => <span className={`px-1.5 py-0.5 rounded-full text-3xs font-medium ${e.is_posted ? "bg-state-ready-surface text-state-ready" : "bg-ps-muted text-ps-label"}`}>{e.is_posted ? "Posted" : "Draft"}</span> } as Column<JournalEntry>]),
    // Day book only: the manual list is by definition all one source, so the
    // column would say "manual" on every row. Here it is the point — it is what
    // tells a CA that a voucher came from an invoice rather than from someone's
    // keyboard, and therefore where to go to change it.
    ...(dayBook ? [{
      key: "source_type", header: "Source", accessor: (e: JournalEntry) => e.source_type ?? "",
      sortable: true,
      render: (e: JournalEntry) => (
        <span className="text-3xs px-1.5 py-0.5 rounded-full font-medium bg-ps-muted text-ps-label">
          {sourceLabel(e.source_type)}
        </span>
      ),
    } as Column<JournalEntry>] : []),
  ], [dayBook]);

  const journalFilters: FilterDef<JournalEntry>[] = [
    { key: "entry_type", label: "Type", type: "select", accessor: (e) => e.entry_type,
      options: (ENTRY_TYPES as readonly string[]).map((t) => ({ value: t, label: t })) },
    { key: "entry_date", label: "Date", type: "dateRange", accessor: (e) => e.entry_date },
    // Options come from the rows on screen, not from a hardcoded list of source
    // types: `journal_entries.source_type` is written by 26 posting paths and a
    // literal list here would be a 27th place to keep in step. An option that
    // matches nothing is also useless to offer.
    // The Day Book's kind of document is NOT a filter here: it is asked of the server (the select beside the period), so
    // the count and the totals are that kind's and not a filter over the one window that loaded.
  ];

  // ── Bulk actions ───────────────────────────────────────────────────────────
  // Selecting rows is one thing; what you may DO with them is another.
  //
  //   Draft   off-books. is_posted = false, in no report, in no return.
  //           Deleting one changes no balance.
  //   Posted  on the books, and deletable while its period is still open —
  //           manual entries only, judged by the same gate that governs
  //           editing one (migrations 275/276). This is TallyPrime's position,
  //           not a loosening of it: Edit Log is mandatory and non-disableable
  //           under the proviso to Rule 3(1), and Tally still lets you delete a
  //           voucher. The LOG is what is immutable, not the entry. Ours keeps
  //           the row, its lines and the account names.
  //
  // Reversal stays, because it is a different act: an equal-and-opposite entry
  // that leaves the original standing, which is what a real correction to a
  // real transaction looks like. Deletion is for what was never a transaction.
  //
  // Neither action decides eligibility here. The server owns every rule, and a
  // copy of it in the browser would drift from the one that matters.
  const runBulk = useCallback(async (
    rows: JournalEntry[],
    applies: (e: JournalEntry) => boolean,
    act: (e: JournalEntry) => Promise<unknown>,
    verb: string,        // imperative, for "Nothing to delete"
    pastTense: string,    // "delete" + "d" spelled "deleted"; not every verb takes a d
    // Ids the server removed BESIDES the one asked about — a reversed entry and
    // its reversal go together, so one call can clear two rows. Without this the
    // second row's turn comes round to a 404 reported as a failure, and the
    // count says 1 while two entries left the screen.
    collateral?: (result: unknown) => string[],
  ) => {
    const eligible = rows.filter(applies);
    const skipped = rows.length - eligible.length;
    if (!eligible.length) {
      toast({
        title: `Nothing to ${verb}`,
        description: `None of the ${rows.length} selected ${rows.length === 1 ? "entry is" : "entries are"} eligible.`,
      });
      return;
    }
    // Sequential, not Promise.all: these post to the ledger through the single
    // kernel, and firing a dozen at once at a cold free-tier instance is how a
    // half-applied batch happens. A handful of entries is not worth the risk.
    const failed: string[] = [];
    const gone = new Set<string>();
    for (const e of eligible) {
      if (gone.has(e.id)) continue;   // already taken by an earlier row's pair
      try {
        const result = await act(e);
        gone.add(e.id);
        collateral?.(result).forEach((id) => gone.add(id));
      }
      catch (err) { failed.push(`${citedAs(e.voucher_no, e.reference_no) || e.id.slice(0, 8)}: ${err instanceof Error ? err.message : "failed"}`); }
    }
    // Counted from what the server says it REMOVED, not from the rows clicked —
    // the two differ in both directions once a pair can go in one call. Removed
    // and refused are reported as separate numbers rather than as "N of M",
    // which would read "2 of 2 deleted" for a pair delete alongside a refusal.
    const removed = gone.size;
    toast({
      title: failed.length
        ? `${removed} ${pastTense}, ${failed.length} refused`
        : removed > eligible.length
          ? `${removed} ${pastTense} (${eligible.length} selected, with reversals)`
          : `${removed} ${pastTense}`,
      description: [
        skipped ? `${skipped} skipped (not eligible).` : "",
        failed.length ? failed.join(" · ") : "",
      ].filter(Boolean).join(" ") || undefined,
      variant: failed.length ? "destructive" : undefined,
    });
    await loadEntries();
  }, [loadEntries]);

  const journalBulkActions: BulkAction<JournalEntry>[] = useMemo(() => ([
    {
      id: "discard",
      // "Delete", not "Discard". A CA arriving from Tally goes looking for
      // Delete, finds a word the product invented, and concludes the feature
      // does not exist. It does; only the label was in the way.
      label: "Delete",
      icon: <Trash2 size={13} />,
      variant: "danger",
      // Not offered for a selection of posted entries alone when the server says this person may not change them (POST-A-462).
      appliesTo: (rows) => deleteAppliesTo(deleteRule.mayPost, rows),
      // Drafts always; a MANUAL posted entry while its period is open
      // (migration 275, the same gate that governs editing one). The server
      // decides — an auto-posted entry, a locked year or a filed return each
      // come back with a sentence naming the reason, which runBulk shows.
      confirm: deleteRule.mayPost === false ? POSTED_LEFT_ALONE :
        "Delete the selected entries? Drafts go immediately. A posted entry goes " +
        "only if you typed it yourself and its period is still open — anything " +
        "auto-posted or covered by a filed return is refused and named. An entry " +
        "you reversed is deleted together with its reversal; the pair nets to " +
        "zero, so no balance moves. Deleted entries leave every screen and every " +
        "report, and stay in Settings → Audit Log with their lines.",
      run: (rows) => runBulk(
        rows,
        // No client-side eligibility rule beyond "not already gone" and the
        // server's own answer on posted entries (POST-A-462). Deciding here
        // which posted entries qualify would be a second copy of the period
        // gate, and the two would drift.
        deleteActsOn(deleteRule.mayPost),
        // with_pair, because the confirm above said so. Half a pair is still
        // refused by the server either way round — it would strand the other.
        (e) => api.accounting.discardJournalEntry(e.id, true),
        "delete", "deleted",
        (result) => {
          const ids = (result as { data?: { deleted_ids?: unknown } } | null)?.data?.deleted_ids;
          return Array.isArray(ids) ? ids.filter((i): i is string => typeof i === "string") : [];
        },
      ),
    },
    {
      id: "reverse-posted",
      label: "Reverse posted",
      icon: <Undo2 size={13} />,
      variant: "danger",
      // A selection of drafts alone has nothing this action can do to it —
      // reversal only ever touches a POSTED entry — so the button must not be
      // offered at all, the same reasoning every other appliesTo in this
      // codebase follows (see BulkAction.appliesTo).
      appliesTo: (rows) => rows.some((e) => e.is_posted),
      confirm: "Reverse the selected POSTED entries? Each gets an equal-and-opposite entry dated today; the originals stay on the books. Drafts in the selection are left untouched.",
      run: (rows) => runBulk(
        rows,
        (e) => e.is_posted,
        (e) => api.accounting.reverseJournalEntry(
          e.id,
          todayIstISO(),
          `Reversal of ${citedAs(e.voucher_no, e.reference_no) || "journal entry"}`,
        ),
        "reverse", "reversed",
      ),
    },
    exportSelectedAction("journal.csv", journalColumns),
  ] satisfies BulkAction<JournalEntry>[]).filter((a) => (a.id !== "discard" || mayDeleteEntries) && (a.id !== "reverse-posted" || mayReverseEntries)),
  [runBulk, journalColumns, mayDeleteEntries, mayReverseEntries, deleteRule.mayPost]);

  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between">
        <p className="text-xs font-semibold text-ps-body">
          {dayBook ? (kind ? `Day Book — postings from: ${sourceLabel(kind)}` : "Day Book — every posting in this period") : "All Journal Entries"}
        </p>
        <div className="flex items-center gap-4">
          {/* No New Journal Entry here. The day book is a REPORT; writing an
              entry belongs on the Journal tab, where the list afterwards is the
              list you can act on. */}
          {/* A spreadsheet of journals, payments, receipts and contras
              (accounting-17). Posts through the same kernel as the editor, and
              is its OWN branch beside New Journal Entry's rather than wrapping
              it — the day-book guard reads that button's own condition. */}
          {/* THE FILE IS THE SCREEN (POST-A-091): the PDF and the spreadsheet are built by the server from the very
              function this table reads, for the whole period and not just the window below. */}
          {dayBook && (
            <ReportExportButtons report="day-book" clientId={clientId} formats={["pdf", "xlsx"]}
              params={{ start_date: journalRange.start, end_date: journalRange.end, ...(kind ? { source: kind } : {}) }} />
          )}
          {!dayBook && mayWriteBooks && (
            <VoucherImportButton clientId={clientId} onImported={loadEntries}
              onSummary={(description) => toast({ title: "Voucher import", description })} />
          )}
          {!dayBook && mayWriteBooks && (
            <Link href={journalEditorHref(clientId, "new")}
              className="text-xs px-3 py-1.5 bg-gold text-brand-dark rounded-lg hover:bg-gold-hover flex items-center gap-1">
              <Plus size={12} /> New Journal Entry
            </Link>
          )}
        </div>
      </div>
      {dayBook && dayBookWindow && (
        <ListWindowNotice
          hasMore={dayBookWindow.hasMore}
          what={windowDescription(dayBookWindow.limit, "entries", "latest",
            `of ${dayBookWindow.total.toLocaleString("en-IN")} posted in this period`)}
          limit={dayBookWindow.limit}
          maxLimit={dayBookWindow.maxLimit}
          onShowMore={(n) => setDayBookAsk({ key: dayBookKey, limit: n })}
          busy={entriesLoading}
          elsewhere="Download the PDF or Excel file for the whole period, or choose a shorter one."
        />
      )}
      <DataTable
        data={visibleEntries}
        columns={journalColumns}
        filters={journalFilters}
        getRowId={(e) => e.id}
        loading={entriesLoading}
        error={entriesError}
        onRetry={loadEntries}
        onRefresh={loadEntries}
        // In the day book only a MANUAL row opens: everything else was posted
        // behind a document and the journal editor refuses it (ACC-04), so
        // offering the click would be offering a refusal. The document itself
        // is reachable from its own module, and from the account's ledger
        // drill-down.
        onRowClick={dayBook
          ? (e) => { if ((e.source_type ?? "") === "manual") router.push(journalEditorHref(clientId, e.id)); }
          : (e) => router.push(journalEditorHref(clientId, e.id))}
        searchPlaceholder="Search by reference or narration…"
        toolbarExtra={
          <>
            <PeriodPicker
              mode={periodMode}
              onModeChange={setPeriodMode}
              financialYear={financialYear}
              onFinancialYearChange={onFinancialYearChange}
              customFrom={customFrom}
              customTo={customTo}
              onCustomFromChange={setCustomFrom}
              onCustomToChange={setCustomTo}
              ariaLabel="Date range"
            />
            {dayBook && (
              // Every kind in the period with its count, from the server's whole-period list, whichever kind is shown.
              <select value={kind} onChange={(e) => setKind(e.target.value)} aria-label="Kind of document"
                className="px-2.5 py-1.5 text-xs border border-ps-border rounded-lg bg-white text-ps-label focus:outline-none focus:ring-2 focus:ring-brand">
                <option value="">Every kind of document</option>
                {(dayBookWindow?.sources ?? []).filter((x) => x.source_type).map((x) => (
                  <option key={x.source_type} value={x.source_type ?? ""}>{sourceLabel(x.source_type)} ({x.entries.toLocaleString("en-IN")})</option>
                ))}
                {kind && !(dayBookWindow?.sources ?? []).some((x) => x.source_type === kind) && (
                  <option value={kind}>{sourceLabel(kind)} (none in this period)</option>
                )}
              </select>
            )}
          </>
        }
        // Every bulk action on this screen (approve, reverse, delete) is an
        // action on a MANUAL entry — the server refuses each of them for
        // anything else. Offering them over a list that is mostly
        // document-sourced would be offering a refusal in bulk.
        bulkActions={dayBook ? undefined : journalBulkActions}
        initialSort={{ key: "entry_date", dir: "desc" }}
        // The Day Book holds one WINDOW of the period, so a CSV of the table would be a partial file with nothing to say so:
        // its PDF and Excel files beside it are the whole period, and the Journal tab (every manual entry) keeps the table's own.
        exportFilename={dayBook ? undefined : "journal"}
        // A separate key: the two tables show different columns, so sharing one
        // would carry the day book's Source column preference back to the
        // Journal tab, which has no such column.
        persistKey={dayBook ? "accounting.dayBook" : "accounting.journal"}
        emptyTitle={dayBook ? (kind ? `Nothing posted in this period from: ${sourceLabel(kind)}` : "Nothing posted in this period") : "No manual journal entries"}
        emptyDescription={
          dayBook
            ? "No entry hit the general ledger between these dates — from a document or "
              + "from anyone\u2019s keyboard. Widen the date range above if you expected some."
            : entries.length > 0
            ? "Everything posted for this client so far came from a document — an invoice, "
              + "a bill, a bank line, a year-end close. Those are on Trial Balance and in "
              + "each account\u2019s ledger, and every change to them is in Settings \u2192 Audit Log. "
              + "This list is for entries you write yourself."
            : "A manual journal entry is one you write yourself, for something no document records: an accrual, a correction, a transfer between ledgers."
        }
        emptyAction={
          dayBook ? undefined : (
            <EmptyStateActions>
              <EmptyStateAction requires={["accounting", "write"]} icon={<Plus size={14} />} label="New Journal Entry"
                href={journalEditorHref(clientId, "new")} />
            </EmptyStateActions>
          )
        }
      />
    </div>
  );
}
