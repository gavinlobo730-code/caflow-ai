"use client";

/**
 * The physical stock count — one sheet, not a hundred adjustments (INV-08).
 *
 * WHAT WAS WRONG
 *   Stock adjustment was one item per API call and one item per modal.
 *   Stock-taking at 31 March produces a sheet with a hundred variances, so the
 *   CA opened each item's ledger, retyped the quantity, chose a reason and
 *   confirmed the s.17(5)(h) checkbox — a hundred times — and the hundred
 *   journals that came out had no common reference tying them to the count.
 *
 * THIS SCREEN COMPUTES NOTHING (CLAUDE.md). The variance, its direction, its
 * reason, whether a line may post and why not are all
 * domain/inventory/count_session.py's answers, recomputed on the server
 * against the position AS AT THE COUNT DATE every time the sheet is read —
 * because stock moves between opening a sheet and keying it in, and the count
 * is a fact about the count date.
 */
import { useCallback, useEffect, useState } from "react";
import { AlertTriangle, Check } from "lucide-react";
import { ListSearch, NoMatchRow, SortTh } from "@/components/ui/list-tools";
import { useList } from "@/lib/table/useList";
import { api, type StockCountSheet as Sheet, type StockCountLine,
         type StockCountPostResult } from "@/lib/api";
import { parseQuantity } from "@/lib/money/rupeeInput";
import { Callout } from "@/components/ui/callout";
import { arrayOrEmpty, objectOrNull, objectWithLists } from "@/lib/api/shape";
import { formatPaise } from "@/lib/money/format";
import { Button } from "@/components/ui/button";
import { Input, Select } from "@/components/ui/field";
import { Modal } from "@/components/ui/modal";
import { formatDate } from "@/lib/dates/format";
import type { Body } from "@/lib/api/contract";
import { WhichGst } from "@/components/gst/WhichGst";

/** The sheet is read for `session.status`, `session.reference_no` and `session.count_date` (POST-A-360): a sheet without its session is
 *  no sheet, so it is checked where it is loaded and not thrown on at the first read. */
function readableSheet(data: unknown): Sheet | null {
  const sh = objectWithLists<Sheet>(data, "gaps", "lines");
  return sh && objectOrNull(sh.session) ? sh : null;
}

export function StockCountSheetPanel({
  clientId, sessionId, onClose, onPosted,
}: {
  clientId: string;
  sessionId: string;
  onClose: () => void;
  onPosted: () => void;
}) {
  const [sheet, setSheet] = useState<Sheet | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<StockCountPostResult | null>(null);
  // What the CA has typed but not yet saved, keyed by item. Held as the TEXT
  // they typed so `parseQuantity` sees it exactly once, at save.
  const [typed, setTyped] = useState<Record<string, string>>({});
  const [itc, setItc] = useState<Record<string, "" | "yes" | "no">>({});
  const [boughtFrom, setBoughtFrom] = useState<Record<string, boolean | null>>({});

  const load = useCallback(async () => {
    setBusy(true);
    try {
      const res = await api.inventory.countSession(sessionId);
      if (!res.success || !res.data) throw new Error(res.error ?? "Couldn't load the count sheet.");
      const sh = readableSheet(res.data);
      if (!sh) throw new Error("The count sheet came back in a shape this screen cannot read.");
      setSheet(sh);
      setError("");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't load the count sheet.");
    } finally {
      setBusy(false);
    }
  }, [sessionId]);

  useEffect(() => { load(); }, [load]);

  async function save() {
    if (!sheet) return;
    setBusy(true);
    try {
      const entries = sheet.lines.flatMap((l) => {
        const t = typed[l.service_catalogue_id];
        const decision = itc[l.service_catalogue_id];
        const bought = boughtFrom[l.service_catalogue_id];
        if (t === undefined && decision === undefined && bought === undefined) return [];
        const entry: Body<"PATCH /api/inventory/count-sessions/{session_id}">["entries"][number] = { service_catalogue_id: l.service_catalogue_id };
        if (t !== undefined) {
          // Blank is NOT COUNTED, which is not zero — the server refuses a
          // blank line and a zero count writes the item's stock off.
          entry.counted_qty_units = t.trim() === "" ? null : parseQuantity(t);
        }
        if (decision !== undefined) {
          entry.reverse_itc = decision === "" ? null : decision === "yes";
        }
        if (bought !== undefined) entry.itc_reversal_is_interstate = bought;
        return [entry];
      });
      if (!entries.length) { setBusy(false); return; }
      const res = await api.inventory.saveCountSession(sessionId, { client_id: clientId, entries });
      if (!res.success || !res.data) throw new Error(res.error ?? "Couldn't save the sheet.");
      setTyped({});
      setItc({});
      setBoughtFrom({});
      const sh = readableSheet(res.data);
      if (sh) { setSheet(sh); setError(""); }
      // The save happened; only its answer is unreadable, so the sheet is read again rather than the save reported as failed.
      else { setError("The counts were saved, but the sheet came back in a shape this screen cannot read. Reading it again."); void load(); }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't save the sheet.");
    } finally {
      setBusy(false);
    }
  }

  async function post() {
    setBusy(true);
    try {
      const res = await api.inventory.postCountSession(sessionId);
      if (!res.success || !res.data) throw new Error(res.error ?? "Couldn't post the count.");
      setResult(objectWithLists<StockCountPostResult>(res.data, "failed"));
      await load();
      onPosted();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't post the count.");
    } finally {
      setBusy(false);
    }
  }

  const open = sheet?.session.status === "open";

  const list = useList(sheet?.lines ?? [], {
    item: (l) => l.item_name,
    books: (l) => Number(l.current_qty_units),
    counted: (l) => (l.counted_qty_units == null ? null : Number(l.counted_qty_units)),
    variance: (l) => (l.variance_qty_units == null ? null : Number(l.variance_qty_units)),
  });
  return (
    // The shared dialog (POST-A-130): named for the count, modal, Tab kept inside, focus given back. Its close (Escape, a click beside it,
    // its ×) is held over a save or a post, not over the first read: the sheet is null until it has been read.
    <Modal title={`Physical stock count — ${sheet?.session.reference_no ?? ""}`} maxWidthClass="max-w-5xl"
      note={<>Counted as at {formatDate(sheet?.session.count_date)} · {sheet?.session.status ?? ""}</>}
      onClose={() => { if (!(busy && sheet !== null)) onClose(); }}>
        <div className="space-y-3">
          {error && <Callout tone="problem">{error}</Callout>}

          {result && (
            <div className="bg-state-ready-surface border border-state-ready-border rounded-lg px-3 py-2 text-xs text-ps-ink space-y-1">
              <p className="font-semibold">
                {result.posted_count} adjustment{result.posted_count !== 1 ? "s" : ""} posted
                under {result.reference_no}.
              </p>
              {/* NAMED, never swallowed: a line that could not post leaves the
                  books disagreeing with the count. */}
              {result.failed_count > 0 && (
                <div className="text-state-problem">
                  <p className="font-semibold">{result.failed_count} could not post:</p>
                  {result.failed.map((f, i) => <p key={i}>{f.item} — {f.why}</p>)}
                </div>
              )}
            </div>
          )}

          {sheet && (
            <div className="grid grid-cols-4 gap-3 max-sm:grid-cols-2">
              {[["Counted", sheet.counted_count], ["Variances", sheet.variance_count],
                ["Will post", sheet.postable_count], ["Needs you", sheet.blocked_count]]
                .map(([label, n]) => (
                <div key={label as string} className="bg-ps-bg rounded-lg px-3 py-2">
                  <p className="text-2xs text-ps-label">{label}</p>
                  <p className="text-sm font-semibold text-ps-ink">{n}</p>
                </div>
              ))}
            </div>
          )}

          {sheet?.gaps?.map((g, i) => (
            <p key={i} className="text-2xs text-state-attention flex gap-1.5">
              <AlertTriangle size={12} className="shrink-0 mt-0.5" />{g}
            </p>
          ))}

          <ListSearch list={list} label="Search the items of this count" of={sessionId} className="px-0 pt-0" />
          <div className="overflow-x-auto border border-ps-border rounded-lg">
            <table className="w-full text-xs">
              <thead>
                <tr className="bg-ps-bg text-ps-label">
                  <SortTh list={list} by="item" className="px-3 py-2 text-left font-semibold">Item</SortTh>
                  <SortTh list={list} by="books" className="px-3 py-2 text-right font-semibold">Books</SortTh>
                  <SortTh list={list} by="counted" className="px-3 py-2 text-right font-semibold">Counted</SortTh>
                  <SortTh list={list} by="variance" className="px-3 py-2 text-right font-semibold">Variance</SortTh>
                  <th className="px-3 py-2 text-left font-semibold">s.17(5)(h)</th>
                  <th className="px-3 py-2 text-left font-semibold">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-ps-border">
                {list.rows.map((l: StockCountLine) => (
                  <tr key={l.service_catalogue_id} className="align-top">
                    <td className="px-3 py-2">
                      <p className="font-medium text-ps-ink">{l.item_name}</p>
                      {l.caveats.map((c, i) => (
                        <p key={i} className="text-3xs text-ps-label italic">{c}</p>
                      ))}
                    </td>
                    <td className="px-3 py-2 text-right font-mono text-ps-label">
                      {l.current_qty_units}{l.unit ? ` ${l.unit}` : ""}
                    </td>
                    <td className="px-3 py-2 text-right">
                      {open ? (
                        <Input
                          size="sm" className="w-24 text-right font-mono px-2 py-1"
                          aria-label={`Counted quantity for ${l.item_name}`}
                          value={typed[l.service_catalogue_id] ?? (l.counted_qty_units ?? "")}
                          onChange={(e) => setTyped((t) => ({ ...t, [l.service_catalogue_id]: e.target.value }))}
                          placeholder="—" />
                      ) : (
                        <span className="font-mono">{l.counted_qty_units ?? "—"}</span>
                      )}
                    </td>
                    <td className={`px-3 py-2 text-right font-mono ${
                      l.direction === "decrease" ? "text-state-problem"
                        : l.direction === "increase" ? "text-state-ready" : "text-ps-hint"}`}>
                      {l.variance_qty_units ?? "—"}
                    </td>
                    <td className="px-3 py-2">
                      {/* Asked only where the section reaches: a shortage. A
                          surplus is stock FOUND, so there is no credit to
                          reverse, and the server refuses one that claims
                          otherwise. */}
                      {l.direction === "decrease" && open ? (
                        <Select
                          size="sm" className="pl-2 py-1 w-auto"
                          aria-label={`ITC reversal for ${l.item_name}`}
                          value={itc[l.service_catalogue_id]
                                 ?? (l.reverse_itc === null ? "" : l.reverse_itc ? "yes" : "no")}
                          onChange={(e) => setItc((m) => ({
                            ...m, [l.service_catalogue_id]: e.target.value as "" | "yes" | "no" }))}>
                          <option value="">Not decided</option>
                          <option value="yes">Reverse the credit</option>
                          <option value="no">No reversal</option>
                        </Select>
                      ) : (
                        <span className="text-ps-hint">
                          {l.direction === "decrease"
                            ? (l.reverse_itc === null ? "—" : l.reverse_itc ? "Reversed" : "No reversal")
                            : "—"}
                        </span>
                      )}
                      {l.asks_where_bought && open && (
                        <WhichGst className="mt-1 pl-2 py-1 w-auto" label={`Where the units of ${l.item_name} on no bill were bought`}
                          value={boughtFrom[l.service_catalogue_id] !== undefined ? boughtFrom[l.service_catalogue_id] : l.itc_reversal_is_interstate}
                          onChange={(v) => setBoughtFrom((m) => ({ ...m, [l.service_catalogue_id]: v }))}
                          ask="Bought from which State?" yes="Another State (IGST)" no="This client's own State (CGST and SGST)" />
                      )}
                      {l.credit_to_give_back && (
                        <p className="mt-1 max-w-xs text-2xs text-ps-hint">{formatPaise(l.credit_to_give_back.total_paise)} goes back. {arrayOrEmpty<string>(l.credit_to_give_back.said).join(" ")}</p>
                      )}
                    </td>
                    <td className="px-3 py-2">
                      {l.will_post ? (
                        <span className="inline-flex items-center gap-1 text-state-ready">
                          <Check size={11} /> will post
                        </span>
                      ) : l.gaps.length ? (
                        l.gaps.map((g, i) => (
                          <p key={i} className="text-state-attention flex gap-1">
                            <AlertTriangle size={11} className="shrink-0 mt-0.5" />{g}
                          </p>
                        ))
                      ) : (
                        <span className="text-ps-hint">no variance</span>
                      )}
                    </td>
                  </tr>
                ))}
                {!sheet?.lines?.length && (
                  <tr><td colSpan={6} className="px-3 py-8 text-center text-ps-hint"><div>
                    No stock-tracked products on this sheet.
                  </div></td></tr>
                )}

                <NoMatchRow list={list} span={6} />
              </tbody>
            </table>
          </div>

          {open && (
            <div className="flex items-center justify-between gap-3 border-t pt-3">
              <p className="text-2xs text-ps-label">
                Posting writes one adjustment per varying line, all under{" "}
                <span className="font-mono">{sheet?.session.reference_no}</span>, dated{" "}
                {formatDate(sheet?.session.count_date)}. A line that needs you is left alone.
              </p>
              <div className="flex gap-2">
                <Button variant="plain" size="none" onClick={save} disabled={busy}
                        className="px-3 py-1.5 text-xs border border-ps-border rounded-lg hover:bg-ps-bg">
                  {busy ? "Saving…" : "Save counts"}
                </Button>
                <Button variant="plain" size="none" onClick={post} disabled={busy || !sheet?.postable_count}
                        className="px-3 py-1.5 text-xs bg-state-ready text-white rounded-lg hover:bg-state-ready/90 disabled:opacity-40">
                  Post {sheet?.postable_count ?? 0} adjustment{sheet?.postable_count === 1 ? "" : "s"}
                </Button>
              </div>
            </div>
          )}
        </div>
    </Modal>
  );
}
