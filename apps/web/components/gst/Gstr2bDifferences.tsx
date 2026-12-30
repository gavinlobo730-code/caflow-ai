"use client";

/**
 * The differences a month's GSTR-2B left against the books, and the log of what was decided about each (POST-B-096, migration 972).
 *
 * It opens on any month already reconciled, with no file: the server works the list again from the stored reconciliation and the books as they are. A decision is a record and
 * moves no credit, which the server says and this screen repeats. Which decisions there are, which need a reason, which close a row and whether an old one still answers the
 * row are all the server's.
 */
import { EmptyState } from "@/components/ui/states";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { request } from "@/lib/api";
import { arrayOrEmpty, objectWithLists } from "@/lib/api/shape";
import { failureSentence } from "@/lib/api/failureSentence";
import { formatDate, formatDateTime } from "@/lib/dates/format";
import { gstPeriodLabel } from "@/lib/gst/period";
import { reconStatusLabel, supplierLines } from "@/lib/gst/recon2bBuckets";
import { formatPaise } from "@/lib/money/format";
import { Button } from "@/components/ui/button";
import { Field, Select, Textarea } from "@/components/ui/field";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { ListSearch, NoMatchRow, SortTh } from "@/components/ui/list-tools";
import { useList, useShownSelection } from "@/lib/table/useList";
import type { Body } from "@/lib/api/contract";

interface Envelope { success: boolean; data: unknown; error?: string | null }
interface Month { period: string; gstin: string | null; reconciled_at: string | null }
interface Kind { key: Body<"POST /api/gst-workspace/gstr2b/differences/decisions">["decision"]; label: string; needs_note: boolean; signs_off: boolean }
interface Said {
  id: string; label: string; note: string | null; decided_at: string | null; decided_by_name: string | null; match_status: string; supplier_gstin: string | null; supplier_name: string | null;
  document_number: string | null; book_tax_paise: number | null; portal_tax_paise: number | null; figures_unchanged: boolean | null;
}
interface Row {
  key: string; status: string; reason: string; difference_paise: number; supplier_gstin: string; supplier_name: string | null; document_number: string | null; document_date: string | null;
  book_tax_paise: number | null; portal_tax_paise: number | null; decision: string | null; decision_label: string | null; signed_off: boolean; history: Said[];
}
interface Differences {
  period: string; gstin: string | null; reconciled: boolean; reconciled_at: string | null; what_this_is: string; books_moved_note: string | null;
  counts: { differences: number; signed_off: number; decided: number; open: number }; rows: Row[]; settled: Said[]; decisions: Kind[];
}

const READ_FAILED = "The differences for this month could not be read.";
const MONTHS_FAILED = "The months already reconciled could not be read.";
/** The server takes this many rows in one decision. */
const MOST_AT_ONCE = 200;
const monthKey = (m: { period: string; gstin: string | null }) => `${m.period}|${m.gstin ?? ""}`;

function SaidLine({ said }: { said: Said }) {
  return (
    <li className="text-2xs text-ps-label">
      <span className="text-ps-body">{said.label}</span>, {said.decided_by_name ?? "somebody no longer on the team"}, {formatDateTime(said.decided_at)}
      {said.note ? <>: {said.note}</> : null}
      {said.figures_unchanged === false && (
        <span className="block text-state-attention">
          Decided when the books said {said.book_tax_paise == null ? "nothing" : formatPaise(said.book_tax_paise)} and GSTR-2B {said.portal_tax_paise == null ? "nothing" : formatPaise(said.portal_tax_paise)}. The row reads differently now.
        </span>
      )}
    </li>
  );
}

export function Gstr2bDifferences({ clientId, mayRecord, maySignOff, focus }: {
  clientId: string; mayRecord: boolean; maySignOff: boolean;
  /** The month the last upload was for: the list opens on it and is read again. */
  focus: { period: string; gstin: string | null } | null;
}) {
  const [months, setMonths] = useState<Month[] | null>(null);
  const [chosen, setChosen] = useState("");
  const [data, setData] = useState<Differences | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [openOnly, setOpenOnly] = useState(false);
  const [decision, setDecision] = useState("");
  const [note, setNote] = useState("");
  const [refusal, setRefusal] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const ticket = useRef(0);

  const loadMonths = useCallback(async () => {
    setError(null);
    try {
      const j = await request<Envelope>(`/api/gst-workspace/gstr2b/reconciled-months?client_id=${encodeURIComponent(clientId)}`);
      const read = j.success ? objectWithLists<{ months: Month[] }>(j.data, "months") : null;
      if (!read) { setError(j.error || MONTHS_FAILED); return; }
      setMonths(read.months);
      const wanted = focus ? read.months.find((m) => m.period === focus.period && (!focus.gstin || m.gstin === focus.gstin)) : undefined;
      const first = wanted ?? read.months[0];
      setChosen((was) => (wanted ? monthKey(wanted) : read.months.some((m) => monthKey(m) === was) ? was : first ? monthKey(first) : ""));
    } catch (e) {
      setError(failureSentence(e, MONTHS_FAILED));
    }
  }, [clientId, focus]);
  useEffect(() => { void loadMonths(); }, [loadMonths]);

  const month = useMemo(() => (months ?? []).find((m) => monthKey(m) === chosen) ?? null, [months, chosen]);

  const show = useCallback((raw: unknown): boolean => {
    const read = objectWithLists<Differences>(raw, "rows", "settled", "decisions");
    if (!read) return false;
    setData({ ...read, rows: read.rows.map((r) => ({ ...r, history: arrayOrEmpty<Said>(r.history) })) });
    setPicked(new Set());
    return true;
  }, []);

  const load = useCallback(async () => {
    if (!month) { setData(null); return; }
    const mine = ++ticket.current;
    setError(null);
    try {
      const j = await request<Envelope>(`/api/gst-workspace/gstr2b/differences?client_id=${encodeURIComponent(clientId)}&period=${encodeURIComponent(month.period)}`
        + (month.gstin ? `&gstin=${encodeURIComponent(month.gstin)}` : ""));
      if (mine !== ticket.current) return;
      if (!j.success || !show(j.data)) setError(j.error || READ_FAILED);
    } catch (e) {
      if (mine === ticket.current) setError(failureSentence(e, READ_FAILED));
    }
  }, [clientId, month, show]);
  useEffect(() => { setData(null); setDone(null); setRefusal(null); void load(); }, [load]);

  const rows = (data?.rows ?? []).filter((r) => !openOnly || !r.decision);
  const kinds = (data?.decisions ?? []).filter((k) => maySignOff || !k.signs_off);
  const kind = kinds.find((k) => k.key === decision) ?? null;
  const list = useList(rows, {
    supplier: (r) => `${r.supplier_name ?? ""} ${r.supplier_gstin ?? ""}`.trim(),
    document: (r) => r.document_number,
    date: (r) => r.document_date,
    kind: (r) => reconStatusLabel(r.status),
    books: (r) => r.book_tax_paise,
    portal: (r) => r.portal_tax_paise,
    difference: (r) => r.difference_paise,
    decided: (r) => r.decision_label,
  });
  useShownSelection(list.rows.map((r) => r.key), setPicked);
  const everyShown = list.rows.length > 0 && list.rows.every((r) => picked.has(r.key));

  function toggle(keys: string[], on: boolean) {
    setPicked((was) => {
      const next = new Set(was);
      for (const k of keys) { if (on) next.add(k); else next.delete(k); }
      return next;
    });
  }

  async function record() {
    setRefusal(null);
    setDone(null);
    if (!month || !kind) { setRefusal("Choose what was decided."); return; }
    if (kind.needs_note && !note.trim()) { setRefusal("Write the reason. A later reader has only this note to go by."); return; }
    if (picked.size > MOST_AT_ONCE) { setRefusal(`Choose at most ${MOST_AT_ONCE} rows at a time.`); return; }
    const count = picked.size;
    setSaving(true);
    try {
      const j = await request<Envelope>("/api/gst-workspace/gstr2b/differences/decisions", {
        method: "POST",
        body: JSON.stringify({ client_id: clientId, period: month.period, gstin: month.gstin, keys: [...picked], decision: kind.key, note: note.trim() || null } satisfies Body<"POST /api/gst-workspace/gstr2b/differences/decisions">),
      });
      if (!j.success || !show(j.data)) { setRefusal(j.error || "The decision was not recorded."); return; }
      setDone(`Recorded for ${count} ${count === 1 ? "row" : "rows"}: ${kind.label.toLowerCase()}.`);
      setDecision("");
      setNote("");
    } catch (e) {
      setRefusal(failureSentence(e, "The decision was not recorded.", "write"));
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="border border-ps-border rounded-lg p-4 space-y-3" aria-label="Differences and what was decided">
      <div>
        <h4 className="text-sm font-medium text-ps-body">Differences and what was decided</h4>
        <p className="text-xs text-ps-label mt-0.5 max-w-[80ch]">
          {data?.what_this_is ?? "What was decided about each difference between the books and GSTR-2B, for any month already reconciled."}
        </p>
      </div>
      {error && (
        <p role="alert" className="text-xs text-state-problem">
          {error} <button type="button" className="underline" onClick={() => { void (months === null ? loadMonths() : load()); }}>Try again</button>
        </p>
      )}
      {months === null && !error && <LoadingRegion label="Loading the months already reconciled"><SkeletonText lines={2} /></LoadingRegion>}
      {months !== null && months.length === 0 && <EmptyState title="No month reconciled yet" description="Upload the client's GSTR-2B file above first." />}
      {months !== null && months.length > 0 && (
        <div className="flex flex-wrap items-end gap-3">
          <Field size="sm" label="Month reconciled">
            <Select size="sm" value={chosen} onChange={(e) => setChosen(e.target.value)} disabled={saving}>
              {months.map((m) => <option key={monthKey(m)} value={monthKey(m)}>{gstPeriodLabel(m.period)}{m.gstin ? `, ${m.gstin}` : ""}</option>)}
            </Select>
          </Field>
          {data && (
            <label className="flex items-center gap-1.5 text-xs text-ps-body pb-1.5">
              <input type="checkbox" checked={openOnly} onChange={(e) => { setOpenOnly(e.target.checked); setPicked(new Set()); }} /> Only those nobody has decided on
            </label>
          )}
        </div>
      )}
      {month && !data && !error && <LoadingRegion label="Loading the differences"><SkeletonText lines={4} /></LoadingRegion>}

      {data && (
        <>
          <p className="text-xs text-ps-body">
            {data.counts.differences === 0
              ? "The books and GSTR-2B agree on every document of this month."
              : `${data.counts.differences} ${data.counts.differences === 1 ? "difference" : "differences"}: ${data.counts.signed_off} accepted, ${data.counts.decided - data.counts.signed_off} waiting on somebody, ${data.counts.open} not decided.`}
            {data.reconciled_at ? ` Reconciled ${formatDate(data.reconciled_at)}.` : ""}
          </p>
          {data.books_moved_note && <p className="text-xs text-state-attention bg-state-attention-surface border border-state-attention-border rounded p-2">{data.books_moved_note}</p>}
          {data.counts.differences > 0 && rows.length === 0 && <p className="text-xs text-ps-label">Every difference of this month has been decided on.</p>}
          {rows.length > 0 && (
            <>
              <ListSearch list={list} label="Search the differences" of={clientId} />
              <div className="overflow-x-auto">
                <table className="w-full text-xs">
                  <thead className="text-ps-label border-b border-ps-border">
                    <tr className="bg-ps-bg">
                      {mayRecord && (
                        <th className="text-left py-1.5 px-2 w-6">
                          <input type="checkbox" aria-label="Choose every row shown" checked={everyShown} disabled={saving} onChange={(e) => toggle(list.rows.map((r) => r.key), e.target.checked)} />
                        </th>
                      )}
                      <SortTh list={list} by="supplier" className="text-left py-1.5 pr-3 font-medium">Supplier</SortTh>
                      <SortTh list={list} by="document" className="text-left py-1.5 pr-3 font-medium">Document</SortTh>
                      <SortTh list={list} by="kind" className="text-left py-1.5 pr-3 font-medium">Difference is</SortTh>
                      <SortTh list={list} by="books" className="text-right py-1.5 pr-3 font-medium">Books tax</SortTh>
                      <SortTh list={list} by="portal" className="text-right py-1.5 pr-3 font-medium">2B tax</SortTh>
                      <SortTh list={list} by="difference" className="text-right py-1.5 pr-3 font-medium">Difference</SortTh>
                      <SortTh list={list} by="decided" className="text-left py-1.5 font-medium">Decided</SortTh>
                    </tr>
                  </thead>
                  <tbody>
                    {list.rows.map((r) => {
                      const who = supplierLines(r.supplier_name, r.supplier_gstin);
                      return (
                        <tr key={r.key} className="border-b border-ps-border/60 last:border-0 align-top">
                          {mayRecord && (
                            <td className="py-1.5 px-2">
                              <input type="checkbox" aria-label={`Choose ${r.document_number || "the bill with no number"} of ${who.primary}`} checked={picked.has(r.key)} disabled={saving}
                                onChange={(e) => toggle([r.key], e.target.checked)} />
                            </td>
                          )}
                          <td className="py-1.5 pr-3 text-ps-body">{who.primary}{who.secondary && <span className="block text-3xs text-ps-hint">{who.secondary}</span>}</td>
                          <td className="py-1.5 pr-3 text-ps-body">{r.document_number || "No number"}{r.document_date && <span className="block text-3xs text-ps-hint">{formatDate(r.document_date)}</span>}</td>
                          <td className="py-1.5 pr-3 text-ps-body" title={r.reason}>{reconStatusLabel(r.status)}</td>
                          <td className="py-1.5 pr-3 text-right font-mono">{r.book_tax_paise == null ? "—" : formatPaise(r.book_tax_paise)}</td>
                          <td className="py-1.5 pr-3 text-right font-mono">{r.portal_tax_paise == null ? "—" : formatPaise(r.portal_tax_paise)}</td>
                          <td className="py-1.5 pr-3 text-right font-mono">{formatPaise(r.difference_paise)}</td>
                          <td className="py-1.5">
                            <span className={r.signed_off ? "text-state-ready" : r.decision ? "text-ps-body" : "text-state-attention"}>{r.decision_label ?? "Not decided"}</span>
                            {r.history.length > 0 && <ul className="mt-0.5 space-y-0.5">{r.history.map((h) => <SaidLine key={h.id} said={h} />)}</ul>}
                          </td>
                        </tr>
                      );
                    })}

                    <NoMatchRow list={list} span={mayRecord ? 8 : 7} />
                  </tbody>
                </table>
              </div>
            </>
          )}

          {mayRecord && rows.length > 0 && (
            <div className="border-t border-ps-border pt-3 space-y-2" role="group" aria-label="Record a decision">
              <div className="flex flex-wrap items-start gap-3">
                <Field size="sm" label="What was decided">
                  <Select size="sm" value={decision} disabled={saving} onChange={(e) => { setDecision(e.target.value); setRefusal(null); }}>
                    <option value="">Choose</option>
                    {kinds.map((k) => <option key={k.key} value={k.key}>{k.label}</option>)}
                  </Select>
                </Field>
                <Field size="sm" label={kind?.needs_note ? "Why" : "Why (if it helps)"} className="flex-1 min-w-[16rem]">
                  <Textarea size="sm" rows={2} maxLength={1000} value={note} disabled={saving} onChange={(e) => { setNote(e.target.value); setRefusal(null); }} />
                </Field>
              </div>
              {!maySignOff && <p className="text-2xs text-ps-label">Accepting a difference is a sign-off and needs permission to approve GST returns, so it is not offered to you.</p>}
              {refusal && <p role="alert" className="text-xs text-state-problem">{refusal}</p>}
              <Button type="button" size="sm" disabled={saving || picked.size === 0} onClick={record}>
                {saving ? "Recording…" : picked.size === 0 ? "Choose the rows first" : `Record for ${picked.size} ${picked.size === 1 ? "row" : "rows"}`}
              </Button>
            </div>
          )}
          {done && <p role="status" className="text-xs text-state-ready">{done}</p>}

          {data.settled.length > 0 && (
            <details className="text-xs">
              <summary className="cursor-pointer text-ps-label">Decided earlier and no longer a difference ({data.settled.length})</summary>
              <ul className="mt-1.5 space-y-1">
                {data.settled.map((s) => (
                  <li key={s.id}>
                    <span className="text-ps-body">{s.supplier_name || s.supplier_gstin || "Supplier not named"}, {s.document_number || "no number"} ({reconStatusLabel(s.match_status)})</span>
                    <ul><SaidLine said={s} /></ul>
                  </li>
                ))}
              </ul>
            </details>
          )}
        </>
      )}
    </section>
  );
}
