"use client";

/**
 * Where the stock is, and which lot it came from (INV-03a, migration 398).
 *
 * THREE THINGS THIS SCREEN RENDERS AND DECIDES NONE OF
 *
 *   Whether a transfer between two godowns is a SUPPLY. CGST s.25(4) makes two
 *   registrations of one entity distinct persons and Schedule I paragraph 2
 *   treats a movement between them as a supply even without consideration —
 *   so it needs a tax invoice. The browser asks /transfer-preview and renders
 *   the answer; it never compares two GSTINs itself. The transfers that owe
 *   an invoice are listed by `TransferSupplies`, where the CA prepares the
 *   draft and says how its value is reached under Rule 28.
 *
 *   WHICH BUCKET a batch's expiry falls in. "Expires within 30 days" is a
 *   boundary the server owns, including the part that is easy to get wrong:
 *   stock is still good ON its expiry date.
 *
 *   What "unallocated" means. Every movement recorded before this feature has
 *   no godown, nothing was back-filled, and the sentence explaining that is
 *   the server's.
 */
import { useCallback, useEffect, useState } from "react";
import { useFirstRead } from "@/lib/loading/firstRead";
import { Plus, AlertCircle, Info, Warehouse, ArrowRightLeft, Trash2, Boxes, RotateCcw } from "lucide-react";
import { request } from "@/lib/api";
import { formatPaise } from "@/lib/services/formatting";
import { todayIstISO } from "@/lib/dates/format";
import { parseQuantity, plainDecimalText } from "@/lib/money/rupeeInput";
import { TableSkeleton } from "@/components/ui/skeleton";
import { Callout } from "@/components/ui/callout";
import { objectWithLists } from "@/lib/api/shape";
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/modal";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { EmptyState } from "@/components/ui/states";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { formatDate } from "@/lib/dates/format";
import { DateInput } from "@/components/ui/date-input";
import { Input, Select } from "@/components/ui/field";
import { useDateProblems, useDateRefusal } from "@/lib/dates/useDateProblems";
import { usePermissions } from "@/lib/auth/AuthContext";
import { TransferSupplies } from "@/components/inventory/TransferSupplies";
import { ListSearch, NoMatchRow, SortTh } from "@/components/ui/list-tools";
import { useList } from "@/lib/table/useList";
import type { Body } from "@/lib/api/contract";

interface Godown {
  id: string;
  name: string;
  code: string | null;
  state_code: string | null;
  gstin: string | null;
  is_default: boolean;
  is_active: boolean;
}

interface DetailRow {
  service_catalogue_id: string;
  item_name: string;
  unit: string | null;
  godown_id: string | null;
  godown_name: string | null;
  batch_id: string | null;
  batch_no: string | null;
  expiry_date: string | null;
  qty_units: string;
  value_paise: number;
}

interface Batch {
  id: string;
  service_catalogue_id: string;
  batch_no: string;
  manufactured_on: string | null;
  expiry_date: string | null;
}

interface StockItem { id: string; name: string }

// apex-bank-assets-inventory-07. The register (`/api/inventory/items`, a
// potentially large per-item fetch) was read TWICE per page load — once by
// the parent page's own `load()`, and again here, independently, inside this
// component's own effect. The parent already has the answer by the time this
// component mounts (both are triggered by the same page render), so it is
// passed down as a prop instead of being asked for a second time.

interface Expiry {
  bucket_order: string[];
  bucket_labels: Record<string, string>;
  buckets: Record<string, { quantity: string; value_paise: number; batches: number }>;
  rows: Array<{
    batch_no: string | null; item_name: string; godown_name: string | null;
    quantity: string; value_paise: number; expiry_date: string | null;
    bucket: string; days_to_expiry: number | null;
  }>;
  notes: string[];
}

export function LocationsAndBatches({ clientId, asOf, items }: {
  clientId: string; asOf: string;
  /** Already fetched by the parent page's own register load — see the note
   *  above `StockItem`. Used only to label a lot's item in the Lots table and
   *  to populate the Add Lot / transfer item pickers. */
  items: StockItem[];
}) {
  // Adding or closing a godown, adding a lot and moving stock ask `accounting` `write`, a Manager's or a Partner's; they were
  // drawn to an Executive, whose `accounting` is read only, and came back refused (POST-A-455).
  const mayWriteBooks = usePermissions().can("accounting", "write");
  const [godowns, setGodowns] = useState<Godown[]>([]);
  const [unallocatedMeans, setUnallocatedMeans] = useState("");
  const [detail, setDetail] = useState<DetailRow[]>([]);
  const [expiry, setExpiry] = useState<Expiry | null>(null);
  const [batches, setBatches] = useState<Batch[]>([]);
  const [addingBatch, setAddingBatch] = useState(false);
  // The skeleton for the first read of this client and day only (POST-A-400): Move stock records a transfer and asks for
  // this read again (`onDone={load}`), and a read that replaced the section unmounted the panel mid-answer.
  const { loading, reader: firstRead } = useFirstRead(`${clientId}|${asOf}`);
  const [error, setError] = useState("");
  const [adding, setAdding] = useState(false);
  const [movedCount, setMovedCount] = useState(0);

  const load = useCallback(async () => {
    const read = firstRead.begin();
    try {
      const [g, d, e, b] = await Promise.all([
        request<{ success: boolean; data: { godowns: Godown[]; unallocated_means: string }; error: string | null }>(
          `/api/inventory/godowns?client_id=${encodeURIComponent(clientId)}`),
        request<{ success: boolean; data: { rows: DetailRow[] }; error: string | null }>(
          `/api/inventory/position-detail?client_id=${encodeURIComponent(clientId)}&as_of=${asOf}`),
        request<{ success: boolean; data: Expiry; error: string | null }>(
          `/api/inventory/expiry?client_id=${encodeURIComponent(clientId)}&as_of=${asOf}`),
        request<{ success: boolean; data: Batch[]; error: string | null }>(
          `/api/inventory/batches?client_id=${encodeURIComponent(clientId)}`),
      ]);
      if (!firstRead.isLatest(read)) return;   // a later read has been asked for: its answer is the one to show
      if (!g.success || !d.success || !e.success || !b.success) {
        throw new Error(g.error ?? d.error ?? e.error ?? b.error ?? "Couldn't load.");
      }
      setGodowns(g.data.godowns ?? []);
      setUnallocatedMeans(g.data.unallocated_means ?? "");
      setDetail(d.data.rows ?? []);
      setExpiry(objectWithLists<Expiry>(e.data, "bucket_order", "notes", "rows"));
      setBatches(b.data ?? []);
      setError("");
      firstRead.landed(read);
    } catch (err) {
      if (!firstRead.isLatest(read)) return;
      firstRead.failed(read);
      setError(err instanceof Error ? err.message : "Couldn't load stock locations.");
    } finally {
      firstRead.settled(read);
    }
  }, [clientId, asOf, firstRead]);

  useEffect(() => { load(); }, [load]);

  async function closeGodown(g: Godown) {
    // A single misclick used to permanently close a godown with nothing
    // asking first. This does not delete anything recorded against it — it
    // just stops it taking new stock and being offered as a destination —
    // and it can be reopened, both of which the dialog says so the CA is not
    // choosing blind.
    if (!(await confirmDialog({ message: `Close ${g.name}? It stops taking new stock movements and won't be ` +
      `offered as a destination any more. Nothing recorded against it is ` +
      `deleted, and you can reopen it later.`, confirmLabel: "Close" }))) return;
    try {
      const res = await request<{ success: boolean; data: { ok: boolean; closed: boolean }; error: string | null }>(
        `/api/inventory/godowns/${g.id}?client_id=${encodeURIComponent(clientId)}`,
        { method: "DELETE" });
      if (!res.success) { setError(res.error ?? "Couldn't close the godown."); return; }
      setError("");
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't close the godown.");
    }
  }

  async function reopenGodown(g: Godown) {
    try {
      const res = await request<{ success: boolean; data: { ok: boolean; reopened: boolean }; error: string | null }>(
        `/api/inventory/godowns/${g.id}/reopen?client_id=${encodeURIComponent(clientId)}`,
        { method: "POST" });
      if (!res.success) { setError(res.error ?? "Couldn't reopen the godown."); return; }
      setError("");
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't reopen the godown.");
    }
  }

  const detailList = useList(detail, {
    item: (r) => r.item_name,
    godown: (r) => r.godown_name ?? "Unallocated",
    lot: (r) => r.batch_no,
    expires: (r) => r.expiry_date,
    quantity: (r) => Number(r.qty_units),
    value: (r) => r.value_paise,
  });
  const lotList = useList(batches, {
    lot: (b) => b.batch_no,
    item: (b) => items.find((i) => i.id === b.service_catalogue_id)?.name,
    made: (b) => b.manufactured_on,
    expires: (b) => b.expiry_date,
  });
  if (loading) return <TableSkeleton />;

  // apex-bank-assets-inventory-10. `error` was set in the catch block and
  // rendered as a banner, but nothing then stopped the three sub-panels below
  // it from rendering their own EMPTY-state text off their untouched initial
  // state — so a genuine fetch failure looked exactly like a client with no
  // godowns, no stock movements and no lots recorded. Only when there is
  // truly nothing already on screen to fall back to: a reload that fails
  // AFTER a successful one keeps showing what was last loaded, with the
  // banner on top of it, rather than hiding data the CA already had.
  if (error && !godowns.length && !detail.length && !batches.length) {
    return (
      <div role="alert" className="bg-state-problem-surface border border-state-problem-border rounded-lg px-3 py-2 text-xs text-state-problem flex gap-2">
        <AlertCircle size={13} className="shrink-0 mt-0.5" /><span>{error}</span>
      </div>
    );
  }

  const unallocated = detail.filter((r) => !r.godown_id);

  return (
    <div className="space-y-5">
      {error && (
        <div role="alert" className="bg-state-problem-surface border border-state-problem-border rounded-lg px-3 py-2 text-xs text-state-problem flex gap-2">
          <AlertCircle size={13} className="shrink-0 mt-0.5" /><span>{error}</span>
        </div>
      )}

      {/* ── godowns ──────────────────────────────────────────────────── */}
      <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
        <div className="px-5 py-3 border-b border-ps-border flex items-center justify-between">
          <h3 className="text-sm font-semibold text-ps-ink flex items-center gap-2">
            <Warehouse size={15} className="text-brand" /> Godowns
          </h3>
          {mayWriteBooks && (
            <button onClick={() => setAdding(true)}
              className="text-xs px-3 py-1.5 rounded-lg bg-gold text-brand-dark flex items-center gap-1">
              <Plus size={12} /> Add godown
            </button>
          )}
        </div>
        {godowns.length === 0 ? (
          <EmptyState
            icon={<Warehouse size={28} />}
            className="py-8"
            title="No godowns recorded"
            description="Stock is tracked in one undifferentiated pile until you add a godown. Add one for each place stock is held."
            action={
              <EmptyStateActions>
                <EmptyStateAction requires={["accounting", "write"]} icon={<Plus size={14} />} label="Add godown"
                  onClick={() => setAdding(true)} />
              </EmptyStateActions>
            }
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="border-b border-ps-border text-ps-label bg-ps-bg">
                  <th className="px-5 py-2 text-left font-semibold">Godown</th>
                  <th className="px-5 py-2 text-left font-semibold">State</th>
                  <th className="px-5 py-2 text-left font-semibold">Registration</th>
                  <th className="px-5 py-2 text-right font-semibold">Value held</th>
                  <th className="px-5 py-2 text-right font-semibold"></th>
                </tr>
              </thead>
              <tbody className="divide-y divide-ps-border">
                {godowns.map((g) => (
                  <tr key={g.id} className={g.is_active ? "" : "bg-ps-bg"}>
                    <td className="px-5 py-2 text-ps-ink">
                      {g.name}
                      {g.is_default && (
                        <span className="ml-1.5 text-3xs px-1.5 py-0.5 rounded bg-brand-surface text-brand">
                          default
                        </span>
                      )}
                      {!g.is_active && (
                        <span className="ml-1.5 text-3xs px-1.5 py-0.5 rounded bg-ps-muted text-ps-label">
                          Closed
                        </span>
                      )}
                    </td>
                    <td className="px-5 py-2 text-ps-label">{g.state_code ?? "—"}</td>
                    <td className="px-5 py-2 font-mono text-2xs text-ps-label">
                      {/* Not recorded is its own answer: whether a transfer is a
                          supply cannot be determined without it. A CLOSED
                          godown cannot take a transfer any more, so the
                          warning is withheld once it stops being something to
                          act on. */}
                      {g.is_active
                        ? (g.gstin ?? <span className="font-sans text-state-attention">Not recorded</span>)
                        : (g.gstin ?? <span className="font-sans text-ps-hint">—</span>)}
                    </td>
                    <td className="px-5 py-2 text-right tabular-nums">
                      {formatPaise(detail
                        .filter((r) => r.godown_id === g.id)
                        .reduce((t, r) => t + r.value_paise, 0))}
                    </td>
                    <td className="px-5 py-2 text-right">
                      {mayWriteBooks && g.is_active ? (
                        <Button variant="plain" size="none" spinner={false} onClick={() => closeGodown(g)} aria-label={`Close ${g.name}`}
                          className="p-1 rounded hover:bg-state-problem-hover text-state-problem">
                          <Trash2 size={12} />
                        </Button>
                      ) : mayWriteBooks ? (
                        <Button variant="plain" size="none" spinner={false} onClick={() => reopenGodown(g)} aria-label={`Reopen ${g.name}`}
                          className="p-1 rounded hover:bg-ps-hover text-ps-label">
                          <RotateCcw size={12} />
                        </Button>
                      ) : null}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {unallocated.length > 0 && unallocatedMeans && (
          <div className="px-5 py-3 border-t border-ps-border bg-ps-bg flex gap-2">
            <Info size={13} className="shrink-0 mt-0.5 text-ps-hint" />
            <span className="text-2xs text-ps-label">{unallocatedMeans}</span>
          </div>
        )}
      </div>

      {/* ── the position, per godown per batch ───────────────────────── */}
      <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
        <div className="px-5 py-3 border-b border-ps-border">
          <h3 className="text-sm font-semibold text-ps-ink">Stock by godown and lot</h3>
          <p className="text-2xs text-ps-hint mt-0.5">As at {formatDate(asOf)}</p>
        </div>
        {detail.length === 0 ? (
          <p className="px-5 py-6 text-xs text-ps-hint">No stock movements yet.</p>
        ) : (
          <>
            <ListSearch list={detailList} label="Search the stock by godown and lot" of={clientId} className="px-0 pt-0" />
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="border-b border-ps-border text-ps-label bg-ps-bg">
                  <SortTh list={detailList} by="item" className="px-5 py-2 text-left font-semibold">Item</SortTh>
                  <SortTh list={detailList} by="godown" className="px-5 py-2 text-left font-semibold">Godown</SortTh>
                  <SortTh list={detailList} by="lot" className="px-5 py-2 text-left font-semibold">Lot</SortTh>
                  <SortTh list={detailList} by="expires" className="px-5 py-2 text-left font-semibold">Expires</SortTh>
                  <SortTh list={detailList} by="quantity" className="px-5 py-2 text-right font-semibold">Qty</SortTh>
                  <SortTh list={detailList} by="value" className="px-5 py-2 text-right font-semibold">Value</SortTh>
                </tr>
              </thead>
              <tbody className="divide-y divide-ps-border">
                {detailList.rows.map((r, i) => (
                  <tr key={i}>
                    <td className="px-5 py-2 text-ps-ink">{r.item_name}</td>
                    <td className="px-5 py-2 text-ps-label">
                      {r.godown_name ?? <span className="text-ps-hint">Unallocated</span>}
                    </td>
                    <td className="px-5 py-2 text-ps-label">{r.batch_no ?? "—"}</td>
                    <td className="px-5 py-2 text-ps-label">{formatDate(r.expiry_date)}</td>
                    <td className="px-5 py-2 text-right tabular-nums">{r.qty_units}</td>
                    <td className="px-5 py-2 text-right tabular-nums">{formatPaise(r.value_paise)}</td>
                  </tr>
                ))}

                <NoMatchRow list={detailList} span={6} />
              </tbody>
            </table>
          </div>
          </>
        )}
      </div>

      {/* ── lots ─────────────────────────────────────────────────────── */}
      <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
        <div className="px-5 py-3 border-b border-ps-border flex items-center justify-between">
          <h3 className="text-sm font-semibold text-ps-ink flex items-center gap-2">
            <Boxes size={15} className="text-brand" /> Lots
          </h3>
          {mayWriteBooks && (
            <button onClick={() => setAddingBatch(true)}
              className="text-xs px-3 py-1.5 rounded-lg bg-gold text-brand-dark flex items-center gap-1">
              <Plus size={12} /> Add lot
            </button>
          )}
        </div>
        {batches.length === 0 ? (
          <EmptyState
            icon={<Boxes size={28} />}
            className="py-8"
            title="No lots recorded"
            description="Add a lot to track an expiry date or to trace a recall."
            action={
              <EmptyStateActions>
                <EmptyStateAction requires={["accounting", "write"]} icon={<Plus size={14} />} label="Add lot"
                  onClick={() => setAddingBatch(true)} />
              </EmptyStateActions>
            }
          />
        ) : (
          <>
            <ListSearch list={lotList} label="Search the lots" of={clientId} className="px-0 pt-0" />
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="border-b border-ps-border text-ps-label bg-ps-bg">
                  <SortTh list={lotList} by="lot" className="px-5 py-2 text-left font-semibold">Lot</SortTh>
                  <SortTh list={lotList} by="item" className="px-5 py-2 text-left font-semibold">Item</SortTh>
                  <SortTh list={lotList} by="made" className="px-5 py-2 text-left font-semibold">Manufactured</SortTh>
                  <SortTh list={lotList} by="expires" className="px-5 py-2 text-left font-semibold">Expires</SortTh>
                </tr>
              </thead>
              <tbody className="divide-y divide-ps-border">
                {lotList.rows.map((b) => (
                  <tr key={b.id}>
                    <td className="px-5 py-2 text-ps-ink">{b.batch_no}</td>
                    <td className="px-5 py-2 text-ps-label">
                      {items.find((i) => i.id === b.service_catalogue_id)?.name ?? "—"}
                    </td>
                    <td className="px-5 py-2 text-ps-label">{formatDate(b.manufactured_on)}</td>
                    <td className="px-5 py-2 text-ps-label">
                      {/* Not recorded is its own answer: it is not the same as
                          stock that does not expire, and the server says so on
                          the expiry report below. */}
                      {b.expiry_date ? formatDate(b.expiry_date) : <span className="text-state-attention">Not recorded</span>}
                    </td>
                  </tr>
                ))}

                <NoMatchRow list={lotList} span={4} />
              </tbody>
            </table>
          </div>
          </>
        )}
      </div>

      {/* ── expiry ───────────────────────────────────────────────────── */}
      {expiry && (
        <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
          <div className="px-5 py-3 border-b border-ps-border">
            <h3 className="text-sm font-semibold text-ps-ink">Expiry</h3>
          </div>
          <div className="grid grid-cols-2 sm:grid-cols-5 gap-px bg-ps-muted">
            {expiry.bucket_order.map((b) => (
              <div key={b} className="bg-white px-4 py-3">
                <p className="text-2xs text-ps-hint">{expiry.bucket_labels[b]}</p>
                <p className="text-sm font-semibold text-ps-ink tabular-nums mt-0.5">
                  {formatPaise(expiry.buckets[b]?.value_paise ?? 0)}
                </p>
                <p className="text-3xs text-ps-hint">
                  {expiry.buckets[b]?.batches ?? 0} lot(s)
                </p>
              </div>
            ))}
          </div>
          {expiry.rows.length > 0 && (
            <div className="overflow-x-auto border-t border-ps-border">
              <table className="w-full text-xs">
                <thead>
                  <tr className="border-b border-ps-border text-ps-label bg-ps-bg">
                    <th className="px-5 py-2 text-left font-semibold">Lot</th>
                    <th className="px-5 py-2 text-left font-semibold">Item</th>
                    <th className="px-5 py-2 text-left font-semibold">Godown</th>
                    <th className="px-5 py-2 text-right font-semibold">Qty</th>
                    <th className="px-5 py-2 text-right font-semibold">Value</th>
                    <th className="px-5 py-2 text-left font-semibold">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-ps-border">
                  {expiry.rows.map((r, i) => (
                    <tr key={i}>
                      <td className="px-5 py-2 text-ps-ink">{r.batch_no ?? "—"}</td>
                      <td className="px-5 py-2 text-ps-label">{r.item_name}</td>
                      <td className="px-5 py-2 text-ps-label">{r.godown_name ?? "—"}</td>
                      <td className="px-5 py-2 text-right tabular-nums">{r.quantity}</td>
                      <td className="px-5 py-2 text-right tabular-nums">{formatPaise(r.value_paise)}</td>
                      <td className="px-5 py-2">
                        {/* The BUCKET is the server's; the colour is the only
                            thing decided here, and it is decided from the
                            bucket rather than from the date. */}
                        <span className={`text-2xs px-1.5 py-0.5 rounded ${
                          r.bucket === "expired" ? "bg-state-problem-surface text-state-problem"
                          : r.bucket === "within_30_days" ? "bg-state-attention-surface text-state-attention"
                          : r.bucket === "no_expiry_recorded" ? "bg-ps-muted text-ps-label"
                          : "bg-state-ready-surface text-state-ready"}`}>
                          {expiry.bucket_labels[r.bucket]}
                        </span>
                        {r.expiry_date && (
                          <span className="ml-1.5 text-3xs text-ps-hint">{formatDate(r.expiry_date)}</span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {expiry.notes.length > 0 && (
            <div className="px-5 py-3 border-t border-ps-border space-y-1">
              {expiry.notes.map((n, i) => (
                <p key={i} className="text-2xs text-ps-label">{n}</p>
              ))}
            </div>
          )}
        </div>
      )}

      {godowns.filter((g) => g.is_active).length >= 2 && mayWriteBooks && (
        <TransferPanel clientId={clientId} godowns={godowns.filter((g) => g.is_active)}
          detail={detail} onDone={() => { setMovedCount((n) => n + 1); void load(); }} />
      )}
      <TransferSupplies clientId={clientId} movedCount={movedCount} />

      {adding && (
        <GodownModal clientId={clientId} onClose={() => setAdding(false)}
          onSaved={() => { setAdding(false); load(); }} />
      )}

      {addingBatch && (
        <BatchModal clientId={clientId} items={items}
          onClose={() => setAddingBatch(false)}
          onSaved={() => { setAddingBatch(false); load(); }} />
      )}
    </div>
  );
}


function TransferPanel({ clientId, godowns, detail, onDone }: {
  clientId: string; godowns: Godown[]; detail: DetailRow[]; onDone: () => void;
}) {
  const [from, setFrom] = useState(godowns[0]?.id ?? "");
  const [to, setTo] = useState(godowns[1]?.id ?? "");
  const [item, setItem] = useState("");
  const [quantity, setQuantity] = useState("");
  // India's day, not the browser's: a transfer recorded in the small hours in India from a browser set to another zone started from yesterday or tomorrow.
  const [when, setWhen] = useState(todayIstISO());
  const [decision, setDecision] = useState<{ is_supply: boolean | null; reason: string } | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  // The movement date decides which return the transfer is in: unreadable text is refused in the date's own sentence (frontend_ux-19), said once a Move was tried
  // and withdrawn the moment the date is right (a copy of it in `error` stayed after the fix). The box starts with today and can be cleared; a cleared one went to the
  // server as "", which answered in pydantic's words, so the sentence that asks for it is derived from the box too.
  const dates = useDateProblems();
  const clearedProblem = !when ? "Date: enter the date the stock moved." : null;
  const refusal = useDateRefusal(dates.first ?? clearedProblem);

  // WHETHER IT IS A SUPPLY IS ASKED OF THE SERVER, on every change of either
  // godown. Comparing the two GSTINs here would be a second implementation of
  // s.25(4) with Schedule I paragraph 2 — and it is the answer that decides
  // whether a tax invoice is owed.
  useEffect(() => {
    if (!from || !to || from === to) { setDecision(null); return; }
    let live = true;
    request<{ success: boolean; data: { is_supply: boolean | null; reason: string } }>(
      `/api/inventory/transfer-preview?client_id=${encodeURIComponent(clientId)}` +
      `&from_godown_id=${encodeURIComponent(from)}&to_godown_id=${encodeURIComponent(to)}`)
      .then((r) => { if (live && r.success) setDecision(r.data); })
      .catch(() => { if (live) setDecision(null); });
    return () => { live = false; };
  }, [clientId, from, to]);

  const items = Array.from(new Map(
    detail.filter((r) => r.godown_id === from)
      .map((r) => [r.service_catalogue_id, r.item_name])).entries());

  async function move() {
    setError("");
    if (dates.first ?? clearedProblem) { refusal.refuse(); return; }
    // A quantity the server cannot read ("5 kg", a comma in a wrong place, a fourth decimal) came back as a generic failure naming nothing: it is refused here, in the unit the column keeps.
    // A quantity grouped properly ("1,500") is read by that check, so what is SENT is the plain digits the server reads (it refuses a comma), not the text as typed.
    const plainQuantity = plainDecimalText(quantity);
    if (parseQuantity(quantity) === null || plainQuantity === null) { setError("Quantity: enter a number, like 5 or 12.5 (up to three decimals)."); return; }
    setSaving(true);
    try {
      const res = await request<{ success: boolean; data: { invoice_note_not_kept?: string | null } | null; error: string | null }>("/api/inventory/transfer", {
        method: "POST",
        body: JSON.stringify({
          client_id: clientId, service_catalogue_id: item,
          from_godown_id: from, to_godown_id: to,
          quantity: plainQuantity, movement_date: when,
        } satisfies Body<"POST /api/inventory/transfer">),
      });
      setQuantity("");
      if (res?.data?.invoice_note_not_kept) setError(res.data.invoice_note_not_kept);
      onDone();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't move the stock.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
      <div className="px-5 py-3 border-b border-ps-border">
        <h3 className="text-sm font-semibold text-ps-ink flex items-center gap-2">
          <ArrowRightLeft size={15} className="text-brand" /> Move stock between godowns
        </h3>
      </div>
      <div className="px-5 py-4 space-y-3">
        {(refusal.shown ?? error) && <Callout tone="problem">{refusal.shown ?? error}</Callout>}
        <div className="grid grid-cols-2 sm:grid-cols-5 gap-3 max-sm:grid-cols-1">
          <label className="text-xs">
            <span className="block text-ps-hint mb-1">From</span>
            <Select value={from} onChange={(e) => setFrom(e.target.value)} size="sm">
              {godowns.map((g) => <option key={g.id} value={g.id}>{g.name}</option>)}
            </Select>
          </label>
          <label className="text-xs">
            <span className="block text-ps-hint mb-1">To</span>
            <Select value={to} onChange={(e) => setTo(e.target.value)} size="sm">
              {godowns.map((g) => <option key={g.id} value={g.id}>{g.name}</option>)}
            </Select>
          </label>
          <label className="text-xs">
            <span className="block text-ps-hint mb-1">Item</span>
            <Select value={item} onChange={(e) => setItem(e.target.value)} size="sm">
              <option value="">Choose…</option>
              {items.map(([id, name]) => <option key={id} value={id}>{name}</option>)}
            </Select>
          </label>
          <label className="text-xs">
            <span className="block text-ps-hint mb-1">Quantity</span>
            <Input value={quantity} inputMode="decimal" onChange={(e) => setQuantity(e.target.value)}
              size="sm" className="text-right tabular-nums" />
          </label>
          <label className="text-xs">
            <span className="block text-ps-hint mb-1">Date</span>
            <DateInput aria-label="Date the stock moved" value={when} onChange={setWhen} onStateChange={dates.watch("when", "Date")} size="sm" />
          </label>
        </div>

        {/* THE ANSWER THE CA HAS TO SEE BEFORE MOVING ANYTHING. */}
        {decision && (
          <div className={`rounded-lg px-3 py-2 text-xs flex gap-2 ${
            decision.is_supply === true ? "bg-state-attention-surface border border-state-attention-border text-state-attention"
            : decision.is_supply === false ? "bg-ps-bg border border-ps-border text-ps-body"
            : "bg-state-attention-surface border border-state-attention-border text-state-attention"}`}>
            <Info size={13} className="shrink-0 mt-0.5" />
            <span>{decision.reason}</span>
          </div>
        )}

        <div className="flex justify-end">
          <Button variant="plain" size="none" onClick={move} disabled={saving || !item || !quantity || from === to}
            className="px-3 py-1.5 rounded-lg bg-gold text-brand-dark text-xs disabled:opacity-40">
            Move stock
          </Button>
        </div>
      </div>
    </div>
  );
}


function GodownModal({ clientId, onClose, onSaved }: {
  clientId: string; onClose: () => void; onSaved: () => void;
}) {
  const [name, setName] = useState("");
  const [code, setCode] = useState("");
  const [address, setAddress] = useState("");
  const [stateCode, setStateCode] = useState("");
  const [gstin, setGstin] = useState("");
  const [isDefault, setIsDefault] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  async function save() {
    setSaving(true); setError("");
    try {
      await request("/api/inventory/godowns", {
        method: "POST",
        body: JSON.stringify({
          client_id: clientId, name: name.trim(), code: code.trim() || null,
          address: address.trim() || null, state_code: stateCode.trim() || null,
          gstin: gstin.trim().toUpperCase() || null, is_default: isDefault,
        } satisfies Body<"POST /api/inventory/godowns">),
      });
      onSaved();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't save the godown.");
    } finally { setSaving(false); }
  }

  return (
    // The shared dialog (POST-A-130). Its close is held while the godown is being created.
    <Modal title="New godown" maxWidthClass="max-w-lg" onClose={() => { if (!saving) onClose(); }}
      footer={<>
        <button onClick={onClose} disabled={saving}
          className="px-3 py-1.5 rounded-lg border border-ps-border text-xs text-ps-label disabled:opacity-50">
          Cancel
        </button>
        <Button variant="plain" size="none" onClick={save} disabled={saving || !name.trim()}
          className="px-3 py-1.5 rounded-lg bg-gold text-brand-dark text-xs disabled:opacity-40">
          Create
        </Button>
      </>}>
        <div className="space-y-3">
          {error && <Callout tone="problem">{error}</Callout>}
          <label className="block text-xs">
            <span className="block text-ps-hint mb-1">Name</span>
            <Input value={name} onChange={(e) => setName(e.target.value)} size="sm" />
          </label>
          <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
            <label className="block text-xs">
              <span className="block text-ps-hint mb-1">Reference (optional)</span>
              <Input value={code} onChange={(e) => setCode(e.target.value)} size="sm" />
            </label>
            <label className="block text-xs">
              <span className="block text-ps-hint mb-1">State code</span>
              <Input value={stateCode} onChange={(e) => setStateCode(e.target.value)}
                placeholder="27" maxLength={2} size="sm" />
            </label>
          </div>
          <label className="block text-xs">
            <span className="block text-ps-hint mb-1">Address (optional)</span>
            <Input value={address} onChange={(e) => setAddress(e.target.value)} size="sm" />
          </label>
          {/* WHICH REGISTRATION IT OPERATES UNDER. Needed only where the client
              holds several — and it is what decides whether a transfer out of
              this godown is a supply between distinct persons. */}
          <label className="block text-xs">
            <span className="block text-ps-hint mb-1">GST registration (optional)</span>
            <Input value={gstin} onChange={(e) => setGstin(e.target.value.toUpperCase())}
              size="sm" className="font-mono" maxLength={15} />
            <span className="block text-3xs text-ps-hint mt-1">
              Only needed where this client holds more than one. Whether moving
              stock out of here is a supply depends on it.
            </span>
          </label>
          <label className="flex items-center gap-2 text-xs text-ps-body">
            <input type="checkbox" checked={isDefault}
              onChange={(e) => setIsDefault(e.target.checked)} />
            Stock movements default to this godown
          </label>
        </div>
    </Modal>
  );
}


function BatchModal({ clientId, items, onClose, onSaved }: {
  clientId: string; items: StockItem[]; onClose: () => void; onSaved: () => void;
}) {
  const [item, setItem] = useState("");
  const [batchNo, setBatchNo] = useState("");
  const [made, setMade] = useState("");
  const [expires, setExpires] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  // Both dates are optional and a blank one is stored as "this lot has no date", which is a different fact from stock that does not
  // expire: text that is not a date is refused in the date's own sentence and never stored as that (frontend_ux-19), said once a Create was tried and withdrawn the
  // moment the date is right (a copy of it in `error` stayed after the fix).
  const dates = useDateProblems();
  // A lot cannot lapse before it was made (the box hints at it with `notBefore` and the form sent it): the sentence is derived from the two boxes, so it is true only
  // while they are out of order, and it is said once a Create was tried and withdrawn the moment they are right. ISO dates compare as text.
  const orderProblem = made && expires && expires < made ? "Expires: it cannot be before the manufacture date." : null;
  const refusal = useDateRefusal(dates.first ?? orderProblem);

  async function save() {
    setError("");
    if (dates.first ?? orderProblem) { refusal.refuse(); return; }
    setSaving(true);
    try {
      await request("/api/inventory/batches", {
        method: "POST",
        body: JSON.stringify({
          client_id: clientId, service_catalogue_id: item,
          batch_no: batchNo.trim(),
          manufactured_on: made || null,
          // LEFT NULL WHERE NOT TYPED, never defaulted: a batch with no date
          // is reported as having none, which is a different fact from stock
          // that does not expire.
          expiry_date: expires || null,
        } satisfies Body<"POST /api/inventory/batches">),
      });
      onSaved();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't save the lot.");
    } finally { setSaving(false); }
  }

  return (
    // The shared dialog (POST-A-130), which is bounded by the window and scrolls with its buttons in a footer that stays in view, so on a
    // short window they stay on the screen (POST-A-395). Its close is held while the lot is being created.
    <Modal title="New lot" maxWidthClass="max-w-lg" onClose={() => { if (!saving) onClose(); }}
      footer={<>
        <button onClick={onClose} disabled={saving}
          className="px-3 py-1.5 rounded-lg border border-ps-border text-xs text-ps-label disabled:opacity-50">
          Cancel
        </button>
        <Button variant="plain" size="none" onClick={save} disabled={saving || !item || !batchNo.trim()}
          className="px-3 py-1.5 rounded-lg bg-gold text-brand-dark text-xs disabled:opacity-40">
          Create
        </Button>
      </>}>
        <div className="space-y-3">
          {(refusal.shown ?? error) && <Callout tone="problem">{refusal.shown ?? error}</Callout>}
          <label className="block text-xs">
            <span className="block text-ps-hint mb-1">Item</span>
            <Select value={item} onChange={(e) => setItem(e.target.value)} size="sm">
              <option value="">Choose…</option>
              {items.map((i) => <option key={i.id} value={i.id}>{i.name}</option>)}
            </Select>
          </label>
          <label className="block text-xs">
            <span className="block text-ps-hint mb-1">Lot number</span>
            <Input value={batchNo} onChange={(e) => setBatchNo(e.target.value)}
              placeholder="As printed on the carton" size="sm" />
          </label>
          <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
            <label className="block text-xs">
              <span className="block text-ps-hint mb-1">Manufactured (optional)</span>
              {/* A lot is made before it is recorded: a day after today is refused (a lot made tomorrow is not a lot yet). */}
              <DateInput aria-label="Manufactured (optional)" notAfter={todayIstISO()} value={made} onChange={setMade} onStateChange={dates.watch("made", "Manufactured", { afterMax: true })} size="sm" />
            </label>
            <label className="block text-xs">
              <span className="block text-ps-hint mb-1">Expires (optional)</span>
              <DateInput aria-label="Expires (optional)" anchor={made || null} notBefore={made || null} value={expires} onChange={setExpires} onStateChange={dates.watch("expires", "Expires")} size="sm" />
              <span className="block text-3xs text-ps-hint mt-1">
                Leave blank if there is no date to record: the expiry report then says this lot has none recorded, which is not the same as stock that does not expire.
              </span>
            </label>
          </div>
        </div>
    </Modal>
  );
}
