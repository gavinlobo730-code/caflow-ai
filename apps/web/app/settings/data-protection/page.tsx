"use client";

/**
 * DATA PROTECTION (POST-B-009, migration 800; POST-B-261, migration 849): what the firm publishes about a person's data rights, the
 * register of people's requests about their data, the breach register, and the record of processing.
 *
 * The DPDP Rules 2025 were read from their text (17 and 18-12-2026). They set one period for answering, for a grievance (rule 14(3),
 * at most ninety days, from 13 May 2027), and the server holds it: a grievance received from that day may not be given a later
 * answer-by day, and one recorded with none takes the firm's published period. Every other date is one the firm records, and the
 * breach register computes no clock: the page states rule 7's words and leaves the moments to the firm. The server holds the rules a
 * row must meet and says what to correct in words.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import {
  api,
  type DataPrincipalRequest,
  type DataPrincipalRequestKind,
  type DataProtectionPage,
  type DataRightsNoticeView,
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
import { AnswerARequest } from "@/components/settings/AnswerARequest";

const PAGE = 50;

const KIND_LABEL: Record<DataPrincipalRequestKind, string> = {
  access: "Access to their data",
  correction: "Correction",
  erasure: "Erasure",
  grievance: "Grievance",
  consent_withdrawn: "Consent withdrawn",
  nomination: "Nomination",
};

const DOOR_LABEL: Record<NonNullable<DataPrincipalRequest["raised_through"]>, string> = {
  firm: "recorded by the firm",
  client_portal: "sent on the client portal",
  employee_portal: "sent on the employee portal",
};

const STATUS_LABEL: Record<DataPrincipalRequest["status"], string> = {
  open: "Open",
  answered: "Answered",
  refused: "Refused",
  withdrawn: "Withdrawn",
};

/** The requests whose answer starts from the person's own records. */
const FINDS_RECORDS: ReadonlySet<DataPrincipalRequestKind> = new Set<DataPrincipalRequestKind>(["access", "correction", "erasure"]);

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

/** What the firm publishes on its portals (DPDP Rules 2025, rules 9 and 14), in its own words. The server says what the rules ask. */
function NoticeSection() {
  const [view, setView] = useState<DataRightsNoticeView | null>(null);
  const [loadError, setLoadError] = useState("");
  const [means, setMeans] = useState("");
  const [particulars, setParticulars] = useState("");
  const [contact, setContact] = useState("");
  const [days, setDays] = useState("");
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState("");
  const [saved, setSaved] = useState(false);

  const read = useCallback(async () => {
    setLoadError("");
    try {
      const r = await api.dataProtection.notice();
      const got = r.success ? objectOrNull<DataRightsNoticeView>(r.data) : null;
      if (!got) { setLoadError(r.error ?? "What the firm publishes could not be read."); return; }
      setView(got);
      setMeans(got.notice?.request_means ?? "");
      setParticulars(got.notice?.identifying_particulars ?? "");
      setContact(got.notice?.questions_contact ?? "");
      setDays(got.notice ? String(got.notice.grievance_days) : "");
    } catch (e) {
      setLoadError(e instanceof Error ? e.message : "What the firm publishes could not be read.");
    }
  }, []);
  useEffect(() => { void read(); }, [read]);

  async function save() {
    if (saving) return;
    const n = days.trim() === "" ? NaN : Number(days.trim());
    if (!means.trim() || !contact.trim()) { setFormError("Say how a person makes a request and who answers their questions."); return; }
    if (!Number.isInteger(n) || n < 1 || n > (view?.max_grievance_days ?? 90)) {
      setFormError(`The period for answering a grievance is a whole number of days from 1 to ${view?.max_grievance_days ?? 90}.`);
      return;
    }
    setSaving(true); setFormError(""); setSaved(false);
    try {
      const r = await api.dataProtection.saveNotice({
        request_means: means.trim(), identifying_particulars: particulars.trim() || null, questions_contact: contact.trim(),
        grievance_days: n,
      });
      const got = r.success ? objectOrNull<DataRightsNoticeView>(r.data) : null;
      if (!got) { setFormError(r.error ?? "The notice was not saved."); return; }
      setView(got); setSaved(true);
    } catch (e) {
      setFormError(e instanceof Error ? e.message : "The notice was not saved.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="bg-white rounded-xl border border-ps-border shadow-sm" aria-labelledby="dp-notice">
      <div className="px-5 py-4 border-b border-ps-border">
        <h2 id="dp-notice" className="text-sm font-semibold text-ps-ink">What your firm publishes about a person&apos;s data rights</h2>
        {view && <p className="text-xs text-ps-label mt-1">{view.in_force_note}</p>}
      </div>
      {loadError ? (
        <div className="px-5 py-4" role="alert">
          <p className="text-sm text-state-problem">{loadError}</p>
          <button type="button" onClick={() => { void read(); }} className="mt-2 text-xs border border-ps-border px-3 py-1.5 rounded-md">Try again</button>
        </div>
      ) : view === null ? (
        <LoadingRegion label="Loading what your firm publishes" noticeClassName="px-5">
          <div className="px-5 py-3 space-y-2">{[0, 1].map((i) => <Skeleton key={i} className="h-4 w-2/3" />)}</div>
        </LoadingRegion>
      ) : (
        <div className="px-5 py-4 grid grid-cols-1 md:grid-cols-2 gap-3">
          {!view.notice && (
            <p className="text-sm text-state-attention md:col-span-2" role="status">Nothing is published yet: the portals say so to the people who open them.</p>
          )}
          <label className="text-xs text-ps-label md:col-span-2">How a person makes a request (rule 14(1)(a))
            <textarea value={means} onChange={(e) => setMeans(e.target.value)} maxLength={2000} rows={2}
                      placeholder="For example: write to the address below, or use the Your data page of your portal."
                      className="mt-1 block w-full text-sm border border-ps-border rounded-md px-2 py-1.5" />
          </label>
          <label className="text-xs text-ps-label">The details that identify the person (rule 14(1)(b), optional)
            <textarea value={particulars} onChange={(e) => setParticulars(e.target.value)} maxLength={1000} rows={2}
                      className="mt-1 block w-full text-sm border border-ps-border rounded-md px-2 py-1.5" />
          </label>
          <label className="text-xs text-ps-label">Who answers questions about the processing, and how to reach them (rule 9)
            <textarea value={contact} onChange={(e) => setContact(e.target.value)} maxLength={500} rows={2}
                      className="mt-1 block w-full text-sm border border-ps-border rounded-md px-2 py-1.5" />
          </label>
          <label className="text-xs text-ps-label">Days within which a grievance is answered (rule 14(3), at most {view.max_grievance_days})
            <input value={days} onChange={(e) => setDays(e.target.value)} inputMode="numeric" maxLength={2}
                   className="mt-1 block w-32 text-sm border border-ps-border rounded-md px-2 py-1.5" />
          </label>
          <div className="flex items-end gap-3">
            <Button type="button" disabled={saving} onClick={() => save()}>{saving ? "Saving…" : "Publish on the portals"}</Button>
            {saved && <p className="text-xs text-state-ready" role="status">Published. The client and employee portals show it.</p>}
          </div>
          {formError && <p className="text-xs text-state-problem md:col-span-2" role="alert">{formError}</p>}
          <ul className="md:col-span-2 text-xs text-ps-label list-disc pl-4 space-y-1">
            <li>{view.periods_note}</li>
            <li>{view.rule_9_note}</li>
            <li>{view.employee_portal_note}</li>
          </ul>
        </div>
      )}
    </section>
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
  // Where a newly recorded grievance's answer-by day came from, when the firm gave none (the server's sentence).
  const [recordedNote, setRecordedNote] = useState("");

  const [closing, setClosing] = useState<string | null>(null);
  const [answering, setAnswering] = useState<string | null>(null);
  const [closeAs, setCloseAs] = useState<"answered" | "refused" | "withdrawn">("answered");
  const [outcome, setOutcome] = useState("");
  const [closedOn, setClosedOn] = useState(todayIstISO());
  const [closeError, setCloseError] = useState("");
  const dates = useDateProblems();

  async function record() {
    if (saving) return;
    if (dates.first) { dates.refuseWith(setFormError); return; }
    if (!name.trim() || !about.trim() || !received) { setFormError("Give who asked, what it is about and the day it was received."); return; }
    setSaving(true); setFormError(""); setRecordedNote("");
    try {
      const r = await api.dataProtection.recordRequest({
        kind, requester_name: name.trim(), requester_contact: contact.trim() || null, about: about.trim(),
        received_on: received, respond_by: respondBy || null,
      });
      if (!r.success) { setFormError(r.error ?? "The request was not recorded."); return; }
      setRecordedNote(typeof r.data?.respond_by_note === "string" ? r.data.respond_by_note : "");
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
          A request a person makes to see, correct or erase their data, a grievance, a withdrawal of consent or a nomination, recorded
          here or sent on a portal. A grievance received from 13 May 2027 must be answered within ninety days (rule 14(3) of the DPDP
          Rules 2025), and one recorded with no day takes your published period. Every other answer-by day is the one your firm sets.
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
        <div className="text-xs text-ps-label">Answer by (optional)
          <DateInput aria-label="Answer by" value={respondBy} onChange={(iso) => setRespondBy(iso)} onStateChange={dates.watch("respondBy", "Answer by")} />
        </div>
        <div className="flex items-end">
          <Button type="button" onClick={() => record()}>Record the request</Button>
        </div>
        {formError && <p className="text-xs text-state-problem md:col-span-3" role="alert">{formError}</p>}
        {recordedNote && <p className="text-xs text-ps-label md:col-span-3" role="status">{recordedNote}</p>}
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
                  {r.raised_through && r.raised_through !== "firm" && (
                    <span className="text-xs px-1.5 py-0.5 rounded-full bg-ps-muted text-ps-label">{DOOR_LABEL[r.raised_through] ?? r.raised_through}</span>
                  )}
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
                  <div className="flex flex-wrap gap-2">
                    {FINDS_RECORDS.has(r.kind) && (
                      <button type="button" aria-expanded={answering === r.id} onClick={() => setAnswering(answering === r.id ? null : r.id)}
                              className="text-xs border border-ps-border px-3 py-1 rounded-md">
                        {answering === r.id ? "Put this away" : "Find their records and prepare the answer"}
                      </button>
                    )}
                    <button type="button" onClick={() => { setClosing(r.id); setCloseError(""); setClosedOn(todayIstISO()); }}
                            className="text-xs border border-ps-border px-3 py-1 rounded-md">Close…</button>
                  </div>
                ))}
                {r.status === "open" && answering === r.id && <AnswerARequest request={r} />}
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
          A breach of personal data, and when your firm told the Data Protection Board, the people affected and CERT-In. From 13 May
          2027, rule 7 of the DPDP Rules 2025 has the people affected and the Board told without delay, and the Board given the full
          details within seventy-two hours of the firm becoming aware, or a longer period the Board allows on a written request.
          {" "}{PRODUCT_NAME} does not compute these moments: record each as
          it happens. CERT-In&apos;s Directions of 28 April 2022 have a service provider, intermediary, data centre, body corporate or
          Government organisation report a data breach or a data leak within 6 hours of noticing it or being told of it; whether
          your firm is one of those is for your adviser.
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
        subtitle="What your firm publishes about a person's data rights, the register of people's requests about their data, the breach register, and the record of processing. These are records your firm keeps; they are not legal advice and do not by themselves make the firm compliant."
      />
      <div className="flex flex-wrap items-center gap-3">
        <button type="button" onClick={() => { void exportRecord(); }} disabled={exporting}
                className="text-sm border border-ps-border px-3 py-1.5 rounded-md hover:bg-ps-bg disabled:opacity-50">
          {exporting ? "Preparing…" : "Download the record of processing (CSV)"}
        </button>
        <p className="text-xs text-ps-label">What personal data {PRODUCT_NAME} holds, under which law it is kept and for how long; a period not yet established is said so.</p>
        {exportError && <p className="text-xs text-state-problem" role="alert">{exportError}</p>}
      </div>
      <NoticeSection />
      <RequestsRegister />
      <BreachRegister />
    </div>
  );
}
