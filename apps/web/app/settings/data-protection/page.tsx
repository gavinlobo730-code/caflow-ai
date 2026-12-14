"use client";

/**
 * DATA PROTECTION (POST-B-009, migration 800): the register of people's requests about their data, the breach register, and the
 * record of processing.
 *
 * Every date here is one the firm records. The product computes no deadline: the days to answer a request and the hours to report a
 * breach come from the DPDP Rules 2025, which this product has not read from their text, so the page says to confirm them with the
 * firm's adviser rather than showing a clock. The server holds the rules a row must meet and says what to correct in words.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import {
  api,
  type DataPrincipalRequest,
  type DataPrincipalRequestKind,
  type DataProtectionPage,
  type PersonalDataBreach,
} from "@/lib/api";
import { arrayOrEmpty, objectOrNull } from "@/lib/api/shape";
import { formatDate, formatDateTime, todayIstISO } from "@/lib/dates/format";
import { PageHeader } from "@/components/ui/page-header";
import { DateInput } from "@/components/ui/date-input";
import { LoadingRegion, Skeleton } from "@/components/ui/skeleton";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/states";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { PRODUCT_NAME } from "@/lib/brand";

const PAGE = 50;

const KIND_LABEL: Record<DataPrincipalRequestKind, string> = {
  access: "Access to their data",
  correction: "Correction",
  erasure: "Erasure",
  grievance: "Grievance",
  consent_withdrawn: "Consent withdrawn",
  nomination: "Nomination",
};

const STATUS_LABEL: Record<DataPrincipalRequest["status"], string> = {
  open: "Open",
  answered: "Answered",
  refused: "Refused",
  withdrawn: "Withdrawn",
};

/** A moment typed into a date-and-time box, as an instant the server reads (the browser's own time zone). */
function momentOf(local: string): string | null {
  if (!local) return null;
  const d = new Date(local);
  return Number.isNaN(d.getTime()) ? null : d.toISOString();
}

function useWindow<T>(read: (offset: number) => Promise<{ success: boolean; data?: unknown; error?: string | null }>) {
  const [rows, setRows] = useState<T[] | null>(null);
  const [total, setTotal] = useState<number | null>(null);
  const [error, setError] = useState("");
  const [more, setMore] = useState(false);
  const ticket = useRef(0);
  const load = useCallback(async (offset: number) => {
    const mine = ++ticket.current;
    if (offset > 0) setMore(true);
    setError("");
    try {
      const r = await read(offset);
      if (mine !== ticket.current) return;
      const page = r.success ? objectOrNull<DataProtectionPage<T>>(r.data) : null;
      if (!page) { setError(r.error ?? "The register could not be read."); if (offset === 0) setRows([]); return; }
      const got = arrayOrEmpty<T>(page.rows);
      setRows((prev) => (offset === 0 ? got : [...(prev ?? []), ...got]));
      setTotal(typeof page.total === "number" ? page.total : null);
    } catch (e) {
      if (mine !== ticket.current) return;
      setError(e instanceof Error ? e.message : "The register could not be read.");
      if (offset === 0) setRows([]);
    } finally {
      if (mine === ticket.current) setMore(false);
    }
  }, [read]);
  return { rows, total, error, more, load };
}

function Shown({ count, total, more, onMore }: { count: number; total: number | null; more: boolean; onMore: () => void }) {
  return (
    <div className="px-5 py-3 flex items-center justify-between border-t border-ps-border">
      <p className="text-xs text-ps-label">
        {total === null ? `Showing ${count}; the total could not be read.` : `Showing ${count} of ${total}.`}
      </p>
      {total !== null && count < total && (
        <button type="button" onClick={() => { if (!more) onMore(); }} disabled={more}
                className="text-xs border border-ps-border text-ps-label px-3 py-1.5 rounded-md hover:bg-ps-bg disabled:opacity-40">
          {more ? "Loading…" : "Load more"}
        </button>
      )}
    </div>
  );
}

function RequestsRegister() {
  const read = useCallback((offset: number) => api.dataProtection.requests({ limit: PAGE, offset }), []);
  const { rows, total, error, more, load } = useWindow<DataPrincipalRequest>(read);
  useEffect(() => { void load(0); }, [load]);

  const [kind, setKind] = useState<DataPrincipalRequestKind>("access");
  const [name, setName] = useState("");
  const [contact, setContact] = useState("");
  const [about, setAbout] = useState("");
  const [received, setReceived] = useState(todayIstISO());
  const [respondBy, setRespondBy] = useState("");
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState("");

  const [closing, setClosing] = useState<string | null>(null);
  const [closeAs, setCloseAs] = useState<"answered" | "refused" | "withdrawn">("answered");
  const [outcome, setOutcome] = useState("");
  const [closedOn, setClosedOn] = useState(todayIstISO());
  const [closeError, setCloseError] = useState("");
  const dates = useDateProblems();

  async function record() {
    if (saving) return;
    if (dates.first) { dates.refuseWith(setFormError); return; }
    if (!name.trim() || !about.trim() || !received) { setFormError("Give who asked, what it is about and the day it was received."); return; }
    setSaving(true); setFormError("");
    try {
      const r = await api.dataProtection.recordRequest({
        kind, requester_name: name.trim(), requester_contact: contact.trim() || null, about: about.trim(),
        received_on: received, respond_by: respondBy || null,
      });
      if (!r.success) { setFormError(r.error ?? "The request was not recorded."); return; }
      setName(""); setContact(""); setAbout(""); setRespondBy("");
      void load(0);
    } catch (e) {
      setFormError(e instanceof Error ? e.message : "The request was not recorded.");
    } finally {
      setSaving(false);
    }
  }

  async function close(id: string) {
    if (saving) return;
    if (dates.first) { dates.refuseWith(setCloseError); return; }
    setSaving(true); setCloseError("");
    try {
      const r = await api.dataProtection.changeRequest(id, {
        status: closeAs, outcome: closeAs === "withdrawn" ? (outcome.trim() || null) : outcome.trim(), closed_on: closedOn,
      });
      if (!r.success) { setCloseError(r.error ?? "The request was not closed."); return; }
      setClosing(null); setOutcome("");
      void load(0);
    } catch (e) {
      setCloseError(e instanceof Error ? e.message : "The request was not closed.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="bg-white rounded-xl border border-ps-border shadow-sm" aria-labelledby="dp-requests">
      <div className="px-5 py-4 border-b border-ps-border">
        <h2 id="dp-requests" className="text-sm font-semibold text-ps-ink">People&apos;s requests about their data</h2>
        <p className="text-xs text-ps-label mt-1">
          A request a person makes to see, correct or erase their data, a grievance, a withdrawal of consent or a nomination. The
          day to answer by is the one your firm sets: {PRODUCT_NAME} does not compute the legal time limit, so confirm it with your adviser.
        </p>
      </div>

      <div className="px-5 py-4 border-b border-ps-border grid grid-cols-1 md:grid-cols-3 gap-3">
        <label className="text-xs text-ps-label">Kind
          <select value={kind} onChange={(e) => setKind(e.target.value as DataPrincipalRequestKind)}
                  className="mt-1 block w-full text-sm border border-ps-border rounded-md px-2 py-1.5">
            {(Object.keys(KIND_LABEL) as DataPrincipalRequestKind[]).map((k) => <option key={k} value={k}>{KIND_LABEL[k]}</option>)}
          </select>
        </label>
        <label className="text-xs text-ps-label">Who asked
          <input value={name} onChange={(e) => setName(e.target.value)} maxLength={200}
                 className="mt-1 block w-full text-sm border border-ps-border rounded-md px-2 py-1.5" />
        </label>
        <label className="text-xs text-ps-label">How to reach them (optional)
          <input value={contact} onChange={(e) => setContact(e.target.value)} maxLength={200}
                 className="mt-1 block w-full text-sm border border-ps-border rounded-md px-2 py-1.5" />
        </label>
        <label className="text-xs text-ps-label md:col-span-3">What it is about
          <textarea value={about} onChange={(e) => setAbout(e.target.value)} maxLength={2000} rows={2}
                    className="mt-1 block w-full text-sm border border-ps-border rounded-md px-2 py-1.5" />
        </label>
        <div className="text-xs text-ps-label">Received on
          <DateInput aria-label="Received on" value={received} onChange={(iso) => setReceived(iso)} onStateChange={dates.watch("received", "Received on")} />
        </div>
        <div className="text-xs text-ps-label">Answer by (your firm&apos;s date, optional)
          <DateInput aria-label="Answer by" value={respondBy} onChange={(iso) => setRespondBy(iso)} onStateChange={dates.watch("respondBy", "Answer by")} />
        </div>
        <div className="flex items-end">
          <Button type="button" onClick={() => record()}>Record the request</Button>
        </div>
        {formError && <p className="text-xs text-state-problem md:col-span-3" role="alert">{formError}</p>}
      </div>

      {rows === null ? (
        <LoadingRegion label="Loading the register of requests" noticeClassName="px-5">
          <div className="px-5 py-3 space-y-2">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-4 w-2/3" />)}</div>
        </LoadingRegion>
      ) : error && rows.length === 0 ? (
        <div className="px-5 py-4" role="alert">
          <p className="text-sm text-state-problem">{error}</p>
          <button type="button" onClick={() => { void load(0); }} className="mt-2 text-xs border border-ps-border px-3 py-1.5 rounded-md">Try again</button>
        </div>
      ) : rows.length === 0 ? (
        <EmptyState title="No request recorded yet" description="When a person asks to see, correct or erase their data, record it above with the day it was received." />
      ) : (
        <>
          <ul className="divide-y divide-ps-border">
            {rows.map((r) => (
              <li key={r.id} className="px-5 py-3 text-sm space-y-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-medium text-ps-ink">{KIND_LABEL[r.kind] ?? r.kind}</span>
                  <span className="text-ps-label">· {r.requester_name}</span>
                  <span className="text-xs px-1.5 py-0.5 rounded-full bg-ps-muted text-ps-label">{STATUS_LABEL[r.status] ?? r.status}</span>
                </div>
                <p className="text-ps-body">{r.about}</p>
                <p className="text-xs text-ps-label">
                  Received {formatDate(r.received_on)}
                  {r.respond_by ? ` · answer by ${formatDate(r.respond_by)}` : " · no answer-by day set"}
                  {r.closed_on ? ` · closed ${formatDate(r.closed_on)}` : ""}
                </p>
                {r.outcome && <p className="text-xs text-ps-body">Outcome: {r.outcome}</p>}
                {r.status === "open" && (closing === r.id ? (
                  <div className="mt-2 grid grid-cols-1 md:grid-cols-3 gap-2">
                    <select aria-label="How it ended" value={closeAs} onChange={(e) => setCloseAs(e.target.value as typeof closeAs)}
                            className="text-sm border border-ps-border rounded-md px-2 py-1.5">
                      <option value="answered">Answered</option>
                      <option value="refused">Refused</option>
                      <option value="withdrawn">Withdrawn by the person</option>
                    </select>
                    <DateInput aria-label="Closed on" value={closedOn} onChange={(iso) => setClosedOn(iso)} onStateChange={dates.watch("requestClosed", "Closed on")} />
                    <input aria-label="What the answer was, or why it was refused" value={outcome} onChange={(e) => setOutcome(e.target.value)}
                           placeholder={closeAs === "withdrawn" ? "Note (optional)" : "What the answer was, or why it was refused"}
                           maxLength={2000} className="text-sm border border-ps-border rounded-md px-2 py-1.5" />
                    <div className="flex gap-2 md:col-span-3">
                      <Button type="button" size="sm" onClick={() => close(r.id)}>Close the request</Button>
                      <button type="button" onClick={() => { setClosing(null); setCloseError(""); }}
                              className="text-xs border border-ps-border px-3 py-1.5 rounded-md">Cancel</button>
                    </div>
                    {closeError && <p className="text-xs text-state-problem md:col-span-3" role="alert">{closeError}</p>}
                  </div>
                ) : (
                  <button type="button" onClick={() => { setClosing(r.id); setCloseError(""); setClosedOn(todayIstISO()); }}
                          className="text-xs border border-ps-border px-3 py-1 rounded-md">Close…</button>
                ))}
              </li>
            ))}
          </ul>
          <Shown count={rows.length} total={total} more={more} onMore={() => { void load(rows.length); }} />
        </>
      )}
    </section>
  );
}

function BreachRegister() {
  const read = useCallback((offset: number) => api.dataProtection.breaches({ limit: PAGE, offset }), []);
  const { rows, total, error, more, load } = useWindow<PersonalDataBreach>(read);
  useEffect(() => { void load(0); }, [load]);

  const [discovered, setDiscovered] = useState("");
  const [what, setWhat] = useState("");
  const [data, setData] = useState("");
  const [people, setPeople] = useState("");
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState("");
  const [editing, setEditing] = useState<string | null>(null);
  const [told, setTold] = useState({ board: "", people: "", certin: "" });
  const [closeIt, setCloseIt] = useState(false);
  const [closedOn, setClosedOn] = useState(todayIstISO());
  const [editError, setEditError] = useState("");
  const dates = useDateProblems();

  async function record() {
    if (saving) return;
    const at = momentOf(discovered);
    if (!at || !what.trim()) { setFormError("Give when the breach was discovered and what happened."); return; }
    const count = people.trim() === "" ? null : Number(people);
    if (count !== null && (!Number.isInteger(count) || count < 0)) { setFormError("People affected is a whole number, or leave it blank if not known."); return; }
    setSaving(true); setFormError("");
    try {
      const r = await api.dataProtection.recordBreach({ discovered_at: at, what_happened: what.trim(), data_affected: data.trim() || null, people_affected: count });
      if (!r.success) { setFormError(r.error ?? "The breach was not recorded."); return; }
      setDiscovered(""); setWhat(""); setData(""); setPeople("");
      void load(0);
    } catch (e) {
      setFormError(e instanceof Error ? e.message : "The breach was not recorded.");
    } finally {
      setSaving(false);
    }
  }

  async function update(b: PersonalDataBreach) {
    if (saving) return;
    if (dates.first) { dates.refuseWith(setEditError); return; }
    const change: Partial<PersonalDataBreach> = {};
    if (told.board) change.board_intimated_at = momentOf(told.board);
    if (told.people) change.people_intimated_at = momentOf(told.people);
    if (told.certin) change.certin_reported_at = momentOf(told.certin);
    if (closeIt) { change.status = "closed"; change.closed_on = closedOn; }
    if (Object.keys(change).length === 0) { setEditError("Give a moment someone was told, or close the breach."); return; }
    setSaving(true); setEditError("");
    try {
      const r = await api.dataProtection.changeBreach(b.id, change);
      if (!r.success) { setEditError(r.error ?? "The breach was not updated."); return; }
      setEditing(null); setTold({ board: "", people: "", certin: "" }); setCloseIt(false);
      void load(0);
    } catch (e) {
      setEditError(e instanceof Error ? e.message : "The breach was not updated.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="bg-white rounded-xl border border-ps-border shadow-sm" aria-labelledby="dp-breaches">
      <div className="px-5 py-4 border-b border-ps-border">
        <h2 id="dp-breaches" className="text-sm font-semibold text-ps-ink">Breach register</h2>
        <p className="text-xs text-ps-label mt-1">
          A breach of personal data, and when your firm told the Data Protection Board, the people affected and CERT-In. {PRODUCT_NAME}
          does not compute the legal time limits for telling them, so confirm them with your adviser.
        </p>
      </div>
      <div className="px-5 py-4 border-b border-ps-border grid grid-cols-1 md:grid-cols-3 gap-3">
        <label className="text-xs text-ps-label">Discovered at
          <input type="datetime-local" value={discovered} onChange={(e) => setDiscovered(e.target.value)}
                 className="mt-1 block w-full text-sm border border-ps-border rounded-md px-2 py-1.5" />
        </label>
        <label className="text-xs text-ps-label">People affected (if known)
          <input inputMode="numeric" value={people} onChange={(e) => setPeople(e.target.value)}
                 className="mt-1 block w-full text-sm border border-ps-border rounded-md px-2 py-1.5" />
        </label>
        <label className="text-xs text-ps-label">What data (optional)
          <input value={data} onChange={(e) => setData(e.target.value)} maxLength={2000}
                 className="mt-1 block w-full text-sm border border-ps-border rounded-md px-2 py-1.5" />
        </label>
        <label className="text-xs text-ps-label md:col-span-3">What happened
          <textarea value={what} onChange={(e) => setWhat(e.target.value)} maxLength={4000} rows={2}
                    className="mt-1 block w-full text-sm border border-ps-border rounded-md px-2 py-1.5" />
        </label>
        <div className="md:col-span-3">
          <Button type="button" onClick={() => record()}>Record the breach</Button>
        </div>
        {formError && <p className="text-xs text-state-problem md:col-span-3" role="alert">{formError}</p>}
      </div>
      {rows === null ? (
        <LoadingRegion label="Loading the breach register" noticeClassName="px-5">
          <div className="px-5 py-3 space-y-2">{[0, 1].map((i) => <Skeleton key={i} className="h-4 w-2/3" />)}</div>
        </LoadingRegion>
      ) : error && rows.length === 0 ? (
        <div className="px-5 py-4" role="alert">
          <p className="text-sm text-state-problem">{error}</p>
          <button type="button" onClick={() => { void load(0); }} className="mt-2 text-xs border border-ps-border px-3 py-1.5 rounded-md">Try again</button>
        </div>
      ) : rows.length === 0 ? (
        <EmptyState title="No breach recorded" description="Record a breach above as soon as it is discovered, then add when each party was told." />
      ) : (
        <>
          <ul className="divide-y divide-ps-border">
            {rows.map((b) => (
              <li key={b.id} className="px-5 py-3 text-sm space-y-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-medium text-ps-ink">Discovered {formatDateTime(b.discovered_at)}</span>
                  <span className="text-xs px-1.5 py-0.5 rounded-full bg-ps-muted text-ps-label">{b.status === "open" ? "Open" : `Closed ${formatDate(b.closed_on)}`}</span>
                </div>
                <p className="text-ps-body">{b.what_happened}</p>
                <p className="text-xs text-ps-label">
                  Board: {b.board_intimated_at ? formatDateTime(b.board_intimated_at) : "not told yet"} · People affected:{" "}
                  {b.people_intimated_at ? formatDateTime(b.people_intimated_at) : "not told yet"} · CERT-In:{" "}
                  {b.certin_reported_at ? formatDateTime(b.certin_reported_at) : "not told yet"}
                </p>
                {b.status === "open" && (editing === b.id ? (
                  <div className="mt-2 grid grid-cols-1 md:grid-cols-3 gap-2">
                    <label className="text-xs text-ps-label">Board told at
                      <input type="datetime-local" value={told.board} onChange={(e) => setTold({ ...told, board: e.target.value })}
                             className="mt-1 block w-full text-sm border border-ps-border rounded-md px-2 py-1.5" />
                    </label>
                    <label className="text-xs text-ps-label">People told at
                      <input type="datetime-local" value={told.people} onChange={(e) => setTold({ ...told, people: e.target.value })}
                             className="mt-1 block w-full text-sm border border-ps-border rounded-md px-2 py-1.5" />
                    </label>
                    <label className="text-xs text-ps-label">CERT-In told at
                      <input type="datetime-local" value={told.certin} onChange={(e) => setTold({ ...told, certin: e.target.value })}
                             className="mt-1 block w-full text-sm border border-ps-border rounded-md px-2 py-1.5" />
                    </label>
                    <label className="text-xs text-ps-label flex items-center gap-2">
                      <input type="checkbox" checked={closeIt} onChange={(e) => setCloseIt(e.target.checked)} /> Close the breach on
                    </label>
                    <DateInput aria-label="Closed on" value={closedOn} onChange={(iso) => setClosedOn(iso)} onStateChange={dates.watch("breachClosed", "Closed on")} />
                    <div className="flex gap-2">
                      <Button type="button" size="sm" onClick={() => update(b)}>Save</Button>
                      <button type="button" onClick={() => { setEditing(null); setEditError(""); }}
                              className="text-xs border border-ps-border px-3 py-1.5 rounded-md">Cancel</button>
                    </div>
                    {editError && <p className="text-xs text-state-problem md:col-span-3" role="alert">{editError}</p>}
                  </div>
                ) : (
                  <button type="button" onClick={() => { setEditing(b.id); setEditError(""); }}
                          className="text-xs border border-ps-border px-3 py-1 rounded-md">Record who was told, or close…</button>
                ))}
              </li>
            ))}
          </ul>
          <Shown count={rows.length} total={total} more={more} onMore={() => { void load(rows.length); }} />
        </>
      )}
    </section>
  );
}

export default function DataProtectionPage() {
  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState("");
  async function exportRecord() {
    if (exporting) return;
    setExporting(true); setExportError("");
    try {
      await api.dataProtection.processingRecord();
    } catch (e) {
      setExportError(e instanceof Error ? e.message : "The record of processing could not be downloaded.");
    } finally {
      setExporting(false);
    }
  }
  return (
    <div className="space-y-6">
      <PageHeader
        title="Data protection"
        subtitle="The register of people's requests about their data, the breach register, and the record of processing. These are records your firm keeps; they are not legal advice and do not by themselves make the firm compliant."
      />
      <div className="flex flex-wrap items-center gap-3">
        <button type="button" onClick={() => { void exportRecord(); }} disabled={exporting}
                className="text-sm border border-ps-border px-3 py-1.5 rounded-md hover:bg-ps-bg disabled:opacity-50">
          {exporting ? "Preparing…" : "Download the record of processing (CSV)"}
        </button>
        <p className="text-xs text-ps-label">What personal data {PRODUCT_NAME} holds, under which law it is kept and for how long; a period not yet established is said so.</p>
        {exportError && <p className="text-xs text-state-problem" role="alert">{exportError}</p>}
      </div>
      <RequestsRegister />
      <BreachRegister />
    </div>
  );
}
