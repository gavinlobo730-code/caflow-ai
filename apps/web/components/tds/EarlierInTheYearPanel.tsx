"use client";

/**
 * What the client credited to a supplier, and deducted, earlier in the year than its books came here (POST-B-139).
 *
 * Section 194's yearly limits count everything credited to one person in the financial year, so a client whose books came here in October
 * has six months the product cannot see: its opening bills hold only what is still owed. The CA records the figure for each supplier and
 * section, and the server adds it to that supplier's year and credits the tax. Every figure, every section offered and every refusal here is
 * the server's; this file adds nothing up.
 *
 * It is on no statement built here, and the panel says so: it was reported from where the books were.
 */
import { useCallback, useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { DateInput } from "@/components/ui/date-input";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { Input, Select } from "@/components/ui/field";
import { VendorLookup } from "@/components/lookups/VendorLookup";
import { recentFirst, useRecentPartyIds } from "@/lib/lookups/recentParties";
import { api, type Vendor } from "@/lib/api";
import { arrayOrEmpty } from "@/lib/api/shape";
import { failureSentence } from "@/lib/api/failureSentence";
import { formatDate, todayIstISO } from "@/lib/dates/format";
import { financialYearChoicesAround, fyRangeFor } from "@/lib/dates/periods";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { paiseFromRupeeInput, rupeeInputFromPaise } from "@/lib/money/rupeeInput";
import { formatPaise } from "@/lib/services/formatting";
import { ListSearch, NoMatchRow, SortTh } from "@/components/ui/list-tools";
import { useList } from "@/lib/table/useList";
import type { Body } from "@/lib/api/contract";

type Envelope = { success: boolean; data?: unknown; error?: string | null };
type Fetcher = (path: string, opts?: RequestInit) => Promise<Envelope>;

interface EarlierRow {
  id: string;
  vendor_id: string;
  vendor_name: string;
  section: string;
  credited_paise: number;
  tds_paise: number;
  up_to: string;
  note: string | null;
  /** Bills of this supplier recorded here on or before `up_to`, which the figure covers as well: counted twice until one goes. */
  also_recorded_here: { count: number; credited_paise: number };
}
/** A supplier the client's old books credited in the year, after the day its recorded figure runs to (POST-A-945). As credited, any GST included. */
interface OldBooksSupplier { vendor_id: string; vendor_name: string; marked_for_tds: boolean; credited_paise: number; last_day: string }
interface Reading { rows: EarlierRow[]; sections: { section: string; label: string | null }[]; oldBooks: OldBooksSupplier[] }

function readReading(data: unknown): Reading | null {
  if (!data || typeof data !== "object") return null;
  const d = data as Record<string, unknown>;
  if (!Array.isArray(d.rows) || !Array.isArray(d.sections)) return null;
  const rows = (d.rows as EarlierRow[]).filter((r) => !!r && typeof r === "object" && typeof r.id === "string" && typeof r.credited_paise === "number");
  return {
    rows, sections: (d.sections as Reading["sections"]).filter((s) => !!s && typeof s.section === "string"),
    oldBooks: arrayOrEmpty<OldBooksSupplier>(d.old_books).filter((s) => !!s && typeof s.vendor_id === "string" && typeof s.credited_paise === "number"),
  };
}

const BLANK = { vendorId: "", section: "", credited: "", tds: "", upTo: "", note: "" };
const PATH = "/api/tds-workspace/earlier-in-the-year";

export function EarlierInTheYearPanel({ clientId, apiFetch, mayRecord, mayRemove }: {
  clientId: string; apiFetch: Fetcher; mayRecord: boolean; mayRemove: boolean;
}) {
  const years = financialYearChoicesAround();
  const [fy, setFy] = useState(years[0]);
  const [state, setState] = useState<{ kind: "loading" } | { kind: "failed"; why: string } | { kind: "ready"; reading: Reading }>({ kind: "loading" });
  const [vendors, setVendors] = useState<Vendor[]>([]);
  const [vendorsWhy, setVendorsWhy] = useState<string | null>(null);
  const [form, setForm] = useState<typeof BLANK | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const dates = useDateProblems();

  const load = useCallback(async (live: () => boolean = () => true) => {
    const r = await apiFetch(`${PATH}?client_id=${encodeURIComponent(clientId)}&financial_year=${encodeURIComponent(fy)}`)
      .catch((e: unknown) => ({ success: false, error: failureSentence(e, "The request did not complete.") }) as Envelope);
    if (!live()) return;
    const reading = r.success ? readReading(r.data) : null;
    setState(reading ? { kind: "ready", reading } : { kind: "failed", why: r.error ?? "The answer came back in a form this screen cannot read." });
  }, [apiFetch, clientId, fy]);

  useEffect(() => {
    let live = true;
    setState({ kind: "loading" });
    void load(() => live);
    return () => { live = false; };
  }, [load]);

  const formOpen = form !== null;
  // The suppliers used last go to the top of the picker (POST-A-155); nothing is pre-selected.
  const recentIds = useRecentPartyIds(api.vendors.recent, clientId, formOpen);
  useEffect(() => {
    if (!formOpen) return;
    let live = true;
    api.vendors.list(clientId)
      .then((r) => {
        if (!live) return;
        if (r.success) { setVendors(arrayOrEmpty<Vendor>(r.data)); setVendorsWhy(null); } else setVendorsWhy(r.error ?? "The server did not say why.");
      })
      .catch((e: unknown) => { if (live) setVendorsWhy(failureSentence(e, "The request did not complete.")); });
    return () => { live = false; };
  }, [formOpen, clientId]);

  function open(row?: EarlierRow) {
    setError(null);
    setSaved(null);
    setForm(row ? { vendorId: row.vendor_id, section: row.section, credited: rupeeInputFromPaise(row.credited_paise), tds: rupeeInputFromPaise(row.tds_paise),
                    upTo: row.up_to.slice(0, 10), note: row.note ?? "" } : BLANK);
  }

  async function save() {
    if (!form) return;
    if (dates.first) { dates.refuseWith(setError); return; }
    if (!form.vendorId || !form.section || !form.upTo) { setError("Choose the supplier, the section and the last day the figure covers."); return; }
    const credited = paiseFromRupeeInput(form.credited);
    const tds = paiseFromRupeeInput(form.tds || "0");
    if (credited === null || credited <= 0) { setError("Type what was credited as an amount in rupees, for example 1,25,000."); return; }
    if (tds === null) { setError("The tax deducted is not an amount. Type it as 1,250 or leave it empty for none."); return; }
    setBusy(true);
    setError(null);
    try {
      const r = await apiFetch("/api/tds-workspace/earlier-in-the-year", { method: "PUT", body: JSON.stringify({
        client_id: clientId, vendor_id: form.vendorId, financial_year: fy, section: form.section, credited_paise: credited, tds_paise: tds,
        up_to: form.upTo, note: form.note.trim() || null } satisfies Body<"PUT /api/tds-workspace/earlier-in-the-year">) });
      if (!r.success) { setError(r.error ?? "It was not recorded."); return; }
      setForm(null);
      setSaved("Recorded. It counts towards the supplier's limit from the next bill or payment.");
      await load();
    } catch (e: unknown) {
      setError(failureSentence(e, "It was not recorded."));
    } finally {
      setBusy(false);
    }
  }

  async function remove(row: EarlierRow) {
    if (!(await confirmDialog({
      title: "Take this figure off?", danger: true, confirmLabel: "Take it off",
      message: `${formatPaise(row.credited_paise)} credited to ${row.vendor_name || "this supplier"} under section ${row.section} will no longer count towards the year's limit. Tax already worked out on bills is not changed.`,
    }))) return;
    setBusy(true);
    setError(null);
    setSaved(null);
    try {
      const r = await apiFetch(`/api/tds-workspace/earlier-in-the-year/${encodeURIComponent(row.id)}?client_id=${encodeURIComponent(clientId)}`, { method: "DELETE" });
      if (!r.success) { setError(r.error ?? "It was not taken off."); return; }
      await load();
    } catch (e: unknown) {
      setError(failureSentence(e, "It was not taken off."));
    } finally {
      setBusy(false);
    }
  }

  const reading = state.kind === "ready" ? state.reading : null;
  const rows = reading?.rows ?? [];
  const oldBooks = reading?.oldBooks ?? [];
  const yearDays = fyRangeFor(fy);

  const list = useList(rows, {
    supplier: (r) => r.vendor_name,
    section: (r) => r.section,
    credited: (r) => r.credited_paise,
    tds: (r) => r.tds_paise,
    upTo: (r) => r.up_to,
  });
  return (
    <section aria-labelledby="earlier-year-heading" className="rounded border p-4 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 id="earlier-year-heading" className="text-sm font-semibold text-ps-ink">Credited earlier in the year, before the books came here</h3>
        <label className="flex items-center gap-2 text-xs text-ps-label">
          Year
          <Select id="earlier-year" value={fy} disabled={busy} onChange={(e) => { setSaved(null); setForm(null); setFy(e.target.value); }}
            size="sm" className="text-ps-body bg-ps-surface pl-2 py-1 w-auto">
            {years.map((y) => <option key={y} value={y}>{y}</option>)}
          </Select>
        </label>
      </div>
      <p className="text-xs text-ps-label">
        The TDS limits count what a supplier was credited in the whole year. Record here what was credited to each supplier before the first
        bill in these books, and the tax deducted on it. It is counted when tax is worked out and is on no return prepared here, because it was
        reported from where the books were.
      </p>

      {state.kind === "loading" && <LoadingRegion label="Reading what was credited earlier in the year"><SkeletonText lines={2} /></LoadingRegion>}
      {state.kind === "failed" && (
        <Callout tone="attention" title="What was credited earlier in the year could not be read">{state.why}</Callout>
      )}
      {reading && rows.length === 0 && !form && (
        <p role="status" className="text-xs text-ps-hint">None recorded for {fy}. Where the books began on 1 April, there is none to record.</p>
      )}
      {oldBooks.length > 0 && !form && (
        <Callout tone="attention" title={`${oldBooks.length === 1 ? "1 supplier was" : `${oldBooks.length} suppliers were`} credited in the client's old books this year and ${oldBooks.length === 1 ? "is" : "are"} not counted`}>
          Record each one that is under TDS, with the value before GST. What the old books show, GST included:
          <ul className="list-disc pl-4 mt-1">
            {oldBooks.slice(0, 20).map((s) => (
              <li key={s.vendor_id}>
                {s.vendor_name || "A supplier no longer on the list"}: {formatPaise(s.credited_paise)} up to {formatDate(s.last_day)}{s.marked_for_tds ? " (marked for TDS)" : ""}
              </li>
            ))}
          </ul>
          {oldBooks.length > 20 && <p className="mt-1">And {oldBooks.length - 20} more.</p>}
        </Callout>
      )}
      {rows.length > 0 && (
        <>
          <ListSearch list={list} label="Search the suppliers credited before the books came here" of={clientId} className="px-0 pt-0" />
        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <caption className="sr-only">Credited to each supplier in {fy} before the books came here</caption>
            <thead>
              <tr className="text-left text-ps-label bg-ps-bg">
                <SortTh list={list} by="supplier" scope="col" className="py-1 pr-3 font-medium">Supplier</SortTh>
                <SortTh list={list} by="section" scope="col" className="py-1 pr-3 font-medium">Section</SortTh>
                <SortTh list={list} by="credited" scope="col" className="py-1 pr-3 font-medium text-right">Credited</SortTh>
                <SortTh list={list} by="tds" scope="col" className="py-1 pr-3 font-medium text-right">TDS deducted</SortTh>
                <SortTh list={list} by="upTo" scope="col" className="py-1 pr-3 font-medium">Up to</SortTh>
                <th scope="col" className="py-1 font-medium"><span className="sr-only">Actions</span></th>
              </tr>
            </thead>
            <tbody>
              {list.rows.map((r) => (
                <tr key={r.id} className="border-t align-top">
                  <td className="py-1 pr-3 min-w-[10rem]">
                    <span className="text-ps-ink">{r.vendor_name || "A supplier no longer on the list"}</span>
                    {r.note && <span className="block text-ps-label">{r.note}</span>}
                    {r.also_recorded_here?.count > 0 && (
                      <span className="block text-state-attention">
                        {r.also_recorded_here.count === 1 ? "A bill" : `${r.also_recorded_here.count} bills`} of {formatPaise(r.also_recorded_here.credited_paise)} dated
                        on or before {formatDate(r.up_to)} {r.also_recorded_here.count === 1 ? "is" : "are"} also in these books, so counted twice. Lower the figure
                        or the day it runs to.
                      </span>
                    )}
                  </td>
                  <td className="py-1 pr-3">{r.section}</td>
                  <td className="py-1 pr-3 text-right tabular-nums whitespace-nowrap">{formatPaise(r.credited_paise)}</td>
                  <td className="py-1 pr-3 text-right tabular-nums whitespace-nowrap">{formatPaise(r.tds_paise)}</td>
                  <td className="py-1 pr-3 whitespace-nowrap">{formatDate(r.up_to)}</td>
                  <td className="py-1 text-right whitespace-nowrap">
                    {mayRecord && <Button variant="plain" size="none" disabled={busy} onClick={() => open(r)} aria-label={`Change ${r.vendor_name}, section ${r.section}`}
                      className="text-xs font-medium text-link underline">Change</Button>}
                    {mayRemove && <Button variant="plain" size="none" disabled={busy} onClick={() => remove(r)} aria-label={`Take off ${r.vendor_name}, section ${r.section}`}
                      className="ml-3 text-xs font-medium text-state-problem underline">Take off</Button>}
                  </td>
                </tr>
              ))}

              <NoMatchRow list={list} span={6} />
            </tbody>
          </table>
        </div>
        </>
      )}

      {reading && mayRecord && !form && <Button size="sm" variant="outline" onClick={() => open()}>Record a supplier</Button>}
      {reading && !mayRecord && <p className="text-xs text-ps-label">Recording a figure needs the TDS compute permission.</p>}
      {reading && form && (
        <div className="rounded border bg-ps-bg p-3 space-y-3">
          <div className="grid grid-cols-3 gap-3 max-md:grid-cols-2 max-sm:grid-cols-1">
            <div>
              <label htmlFor="earlier-supplier" className="block text-xs text-ps-label mb-1">Supplier</label>
              <VendorLookup id="earlier-supplier" vendors={vendors} recent={recentFirst(recentIds, vendors)} value={form.vendorId} onChange={(id) => setForm({ ...form, vendorId: id })} ariaLabel="Supplier" />
              {vendorsWhy && <p className="text-2xs text-state-attention mt-1">The suppliers could not be read: {vendorsWhy}</p>}
            </div>
            <div>
              <label htmlFor="earlier-section" className="block text-xs text-ps-label mb-1">Section</label>
              <Select id="earlier-section" className="text-ps-body bg-ps-surface pl-2 py-1" value={form.section} onChange={(e) => setForm({ ...form, section: e.target.value })}>
                <option value="">Choose a section</option>
                {reading.sections.map((s) => <option key={s.section} value={s.section}>{s.label ? `${s.section} — ${s.label}` : s.section}</option>)}
              </Select>
            </div>
            <div>
              <label htmlFor="earlier-up-to" className="block text-xs text-ps-label mb-1">Up to and including</label>
              <DateInput id="earlier-up-to" className="text-ps-body bg-ps-surface px-2 py-1" value={form.upTo} anchor={yearDays.start} notBefore={yearDays.start} min={yearDays.start}
                max={yearDays.end < todayIstISO() ? yearDays.end : todayIstISO()} onChange={(v) => setForm({ ...form, upTo: v })}
                onStateChange={dates.watch("earlierUpTo", "Up to and including")} />
            </div>
            <div>
              <label htmlFor="earlier-credited" className="block text-xs text-ps-label mb-1">Credited or paid, before GST (₹)</label>
              <Input id="earlier-credited" inputMode="decimal" autoComplete="off" className="text-ps-body bg-ps-surface text-right px-2 py-1" value={form.credited}
                onChange={(e) => setForm({ ...form, credited: e.target.value })} />
            </div>
            <div>
              <label htmlFor="earlier-tds" className="block text-xs text-ps-label mb-1">TDS deducted on it (₹)</label>
              <Input id="earlier-tds" inputMode="decimal" autoComplete="off" className="text-ps-body bg-ps-surface text-right px-2 py-1" value={form.tds}
                onChange={(e) => setForm({ ...form, tds: e.target.value })} />
            </div>
            <div>
              <label htmlFor="earlier-note" className="block text-xs text-ps-label mb-1">Note (optional)</label>
              <Input id="earlier-note" className="text-ps-body bg-ps-surface px-2 py-1" maxLength={500} value={form.note} onChange={(e) => setForm({ ...form, note: e.target.value })} />
            </div>
          </div>
          <p className="text-xs text-ps-label">A supplier has one figure for each section and year: recording it again replaces it. Tax already worked out on bills is not changed.</p>
          <div className="flex flex-wrap gap-2">
            <Button size="sm" onClick={save} disabled={busy}>{busy ? "Saving…" : "Record"}</Button>
            <Button size="sm" variant="outline" onClick={() => setForm(null)} disabled={busy}>Cancel</Button>
          </div>
        </div>
      )}
      {error && <p role="alert" className="text-xs text-state-problem">{error}</p>}
      {saved && <p role="status" className="text-xs text-state-ready">{saved}</p>}
    </section>
  );
}
