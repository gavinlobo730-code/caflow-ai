"use client";

/**
 * FORM GSTR-1A for a filed GSTR-1: what the books now say that the return does not, by the table each entry goes in, and the record of the one the CA filed (POST-B-097).
 *
 * The CA enters it on the portal by hand from this list and records it here. Nothing on this panel files anything. Which entries there are, their tables, their reasons, whether
 * the month may be opened and which entries the form takes are all the server's (`services/gstr1a_service`).
 */
import { useCallback, useContext, useEffect, useRef, useState } from "react";
import { api, request } from "@/lib/api";
import { arrayOrEmpty, objectWithLists } from "@/lib/api/shape";
import { failureSentence } from "@/lib/api/failureSentence";
import { formatDate, todayIstISO } from "@/lib/dates/format";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { GstReadOnly } from "@/components/gst/gstWorkspaceShared";
import { gstPeriodLabel } from "@/lib/gst/period";
import { returnDateLabel } from "@/lib/gst/gstr1Rows";
import { formatPaise } from "@/lib/money/format";
import { usePermissions } from "@/lib/auth/AuthContext";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { DateInput } from "@/components/ui/date-input";
import { Field, Input } from "@/components/ui/field";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import type { Body } from "@/lib/api/contract";

interface Envelope { success: boolean; data: unknown; error?: string | null }
interface Heads { taxable_paise: number; igst_paise: number; cgst_paise: number; sgst_paise: number; cess_paise: number }
interface RateRow extends Heads { rate: number; tab?: string; code?: string; uqc?: string; quantity?: number }
interface Entry extends Heads {
  key: string; table: string; action: "add" | "amend" | "ask"; why: string; kind: string; about?: string; doc_no?: string; doc_date?: string; party?: string;
  place_of_supply?: string; original_date?: string; rows: RateRow[]; amounts?: { what: string; paise: number }[]; can_be_entered?: boolean;
}
interface Sheet {
  period: string; gstin: string; status: "not_filed" | "payload_missing" | "available" | "open" | "shut" | "filed"; message: string | null; gstr1_filed_on: string | null;
  gstr1_arn: string | null; portal_opens_on: string | null; gstr3b_filed_on: string | null; statement: { arn: string | null; filed_on: string | null } | null;
  entries: Entry[]; left_over: number; notes: string[]; registration_caveat: string | null;
}

const READ_FAILED = "The GSTR-1A for this period could not be worked out.";
const ACTION = { add: "Add", amend: "Amend", ask: "Decide first" } as const;

/** Signed, because Table 12 takes a difference with its minus sign. */
const amount = (paise: number) => `${paise < 0 ? "−" : ""}${formatPaise(Math.abs(paise))}`;

function Figures({ entry }: { entry: Entry }) {
  if (entry.amounts?.length) return <>{entry.amounts.map((a) => <span key={a.what} className="block">{a.what}: {amount(a.paise)}</span>)}</>;
  const rows = entry.rows.length ? entry.rows : [{ ...entry, rate: NaN }];
  return (
    <>
      {rows.map((r, i) => (
        <span key={i} className="block whitespace-nowrap">
          {r.code ? `${r.tab ? `${r.tab} ` : ""}${r.code}, ${r.quantity} ${r.uqc}, ` : ""}{Number.isNaN(r.rate) ? "" : `${r.rate}%: `}{amount(r.taxable_paise)}
          <span className="text-ps-hint">
            {r.igst_paise ? ` · I ${amount(r.igst_paise)}` : ""}{r.cgst_paise || r.sgst_paise ? ` · C ${amount(r.cgst_paise)} · S ${amount(r.sgst_paise)}` : ""}
            {r.cess_paise ? ` · Cess ${amount(r.cess_paise)}` : ""}
          </span>
        </span>
      ))}
    </>
  );
}

export function Gstr1aPanel({ clientId, period, gstin }: { clientId: string; period: string; gstin?: string }) {
  const readOnly = useContext(GstReadOnly);
  const { can } = usePermissions();
  const mayApprove = !readOnly && can("gst", "approve");
  const [sheet, setSheet] = useState<Sheet | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [refusal, setRefusal] = useState<string | null>(null);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [arn, setArn] = useState("");
  const [on, setOn] = useState("");
  const [busy, setBusy] = useState(false);
  const dates = useDateProblems();
  const ticket = useRef(0);

  const show = useCallback((raw: unknown): boolean => {
    const read = objectWithLists<Sheet>(raw, "entries", "notes");
    if (!read) return false;
    setSheet({ ...read, entries: read.entries.map((e) => ({ ...e, rows: arrayOrEmpty<RateRow>(e.rows), amounts: arrayOrEmpty<{ what: string; paise: number }>(e.amounts) })) });
    setPicked(new Set());
    return true;
  }, []);

  const load = useCallback(async () => {
    const mine = ++ticket.current;
    setError(null);
    try {
      const j = await request<Envelope>(`/api/gst-workspace/gstr1a?client_id=${encodeURIComponent(clientId)}&period=${encodeURIComponent(period)}`
        + (gstin ? `&gstin=${encodeURIComponent(gstin)}` : ""));
      if (mine !== ticket.current) return;
      if (!j.success || !show(j.data)) setError(j.error || READ_FAILED);
    } catch (e) {
      if (mine === ticket.current) setError(failureSentence(e, READ_FAILED));
    }
  }, [clientId, period, gstin, show]);
  useEffect(() => { setSheet(null); setRefusal(null); void load(); }, [load]);

  const body = { client_id: clientId, period, ...(gstin ? { gstin } : {}) };

  async function open() {
    setBusy(true);
    setRefusal(null);
    try {
      const j = await request<Envelope>("/api/gst-workspace/gstr1a/open", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/gst-workspace/gstr1a/open">) });
      if (!j.success || !show(j.data)) setRefusal(j.error || "The month was not opened.");
    } catch (e) {
      setRefusal(failureSentence(e, "The month was not opened.", "write"));
    } finally {
      setBusy(false);
    }
  }

  async function close() {
    setBusy(true);
    setRefusal(null);
    try {
      const j = await request<Envelope>("/api/gst-workspace/gstr1a/close", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/gst-workspace/gstr1a/close">) });
      if (!j.success || !show(j.data)) setRefusal(j.error || "The month was not closed.");
    } catch (e) {
      setRefusal(failureSentence(e, "The month was not closed.", "write"));
    } finally {
      setBusy(false);
    }
  }

  async function record() {
    setRefusal(null);
    if (picked.size === 0) { setRefusal("Tick what you entered on the portal."); return; }
    if (!arn.trim()) { setRefusal("Enter the acknowledgement number (ARN) the portal gave."); return; }
    if (dates.first) { dates.refuseWith(setRefusal); return; }
    if (!on) { setRefusal("Enter the day it was filed on the portal."); return; }
    setBusy(true);
    try {
      const j = await request<Envelope>("/api/gst-workspace/gstr1a/filed", {
        method: "POST", body: JSON.stringify({ ...body, arn: arn.trim(), filed_on: on, entered: [...picked] } satisfies Body<"POST /api/gst-workspace/gstr1a/filed">),
      });
      if (!j.success || !show(j.data)) setRefusal(j.error || "The GSTR-1A was not recorded.");
    } catch (e) {
      setRefusal(failureSentence(e, "The GSTR-1A was not recorded.", "write"));
    } finally {
      setBusy(false);
    }
  }

  async function download() {
    setRefusal(null);
    try {
      await api.gstWorkspace.downloadGstr1a(clientId, period, gstin ?? null);
    } catch (e) {
      setRefusal(failureSentence(e, "The list could not be downloaded."));
    }
  }

  const label = gstPeriodLabel(period);
  const listed = sheet?.entries ?? [];
  const recordable = !!sheet && mayApprove && (sheet.status === "available" || sheet.status === "open" || sheet.status === "shut") && listed.some((e) => e.can_be_entered);
  // "Every entry" is what the form takes as drafted. A document that went is ticked one at a time, by somebody who amended it to nil.
  const drafted = listed.filter((e) => e.action !== "ask");
  const every = drafted.length > 0 && drafted.every((e) => picked.has(e.key));

  return (
    <section className="rounded-xl border border-ps-border p-3 space-y-3" aria-label={`GSTR-1A for ${label}`}>
      <h4 className="text-sm font-medium text-ps-body">GSTR-1A for {label}</h4>
      {error && (
        <p role="alert" className="text-xs text-state-problem">
          {error} <button type="button" className="underline" onClick={() => { void load(); }}>Try again</button>
        </p>
      )}
      {!sheet && !error && <LoadingRegion label="Working out the GSTR-1A"><SkeletonText lines={3} /></LoadingRegion>}
      {sheet && (
        <>
          {sheet.status === "filed" ? (
            <p className="text-xs text-state-ready">
              Filed on {formatDate(sheet.statement?.filed_on)}, ARN {sheet.statement?.arn}. The GSTR-1 is now read together with it.
              {sheet.left_over > 0 && <span className="text-state-attention"> {sheet.left_over} more {sheet.left_over === 1 ? "difference" : "differences"} since: a later month&apos;s GSTR-1 carries {sheet.left_over === 1 ? "it" : "them"}.</span>}
            </p>
          ) : (
            <p className="text-xs text-ps-body max-w-[80ch]">
              {sheet.message ?? (
                <>
                  The GSTR-1 was filed{sheet.gstr1_filed_on ? ` on ${formatDate(sheet.gstr1_filed_on)}` : ""}. The portal takes a GSTR-1A from {formatDate(sheet.portal_opens_on)} until this period&apos;s GSTR-3B is filed.
                </>
              )}
            </p>
          )}
          {sheet.registration_caveat && <Callout tone="attention">{sheet.registration_caveat}</Callout>}

          {sheet.status === "available" && (
            <div className="flex flex-wrap items-center gap-3">
              <p className="text-xs text-ps-label max-w-[70ch]">
                This month is closed to sales invoices and notes because its GSTR-1 is filed. Open it to enter one that was missed. It closes when the GSTR-1A is recorded or the GSTR-3B is filed.
              </p>
              {mayApprove
                ? <Button type="button" size="sm" variant="outline" disabled={busy} onClick={open}>Open the month</Button>
                : <span className="text-2xs text-ps-label">Opening it needs permission to approve GST returns.</span>}
            </div>
          )}
          {sheet.status === "open" && (
            <div className="flex flex-wrap items-center gap-3">
              <p className="text-xs text-state-attention">The month is open: its sales invoices and notes can be entered and corrected.</p>
              {mayApprove && <Button type="button" size="sm" variant="outline" disabled={busy} onClick={close}>Close it again</Button>}
            </div>
          )}

          {listed.length === 0 && (sheet.status === "available" || sheet.status === "open") && (
            <p className="text-xs text-ps-label">The books still agree with the GSTR-1 as filed, so there is nothing to enter in a GSTR-1A.</p>
          )}
          {listed.length > 0 && (
            <div className="overflow-x-auto">
              <table className="w-full text-2xs">
                <thead>
                  <tr className="text-left text-ps-label border-b border-ps-border bg-ps-bg">
                    {recordable && (
                      <th className="py-1.5 px-2 w-6">
                        <input type="checkbox" aria-label="Every entry drafted" checked={every} disabled={busy}
                          onChange={(e) => setPicked(new Set(e.target.checked ? drafted.map((d) => d.key) : []))} />
                      </th>
                    )}
                    <th className="py-1.5 pr-2">Table</th>
                    <th className="py-1.5 pr-2">Do</th>
                    <th className="py-1.5 pr-2">What</th>
                    <th className="py-1.5 pr-2">Figures to enter</th>
                    <th className="py-1.5">Why</th>
                  </tr>
                </thead>
                <tbody>
                  {listed.map((e) => (
                    <tr key={e.key} className="border-b border-ps-border align-top">
                      {recordable && (
                        <td className="py-1.5 px-2">
                          {e.can_be_entered && (
                            <input type="checkbox" aria-label={`Entered: Table ${e.table}, ${e.doc_no || e.about}`} checked={picked.has(e.key)} disabled={busy}
                              onChange={(x) => setPicked((was) => { const next = new Set(was); if (x.target.checked) next.add(e.key); else next.delete(e.key); return next; })} />
                          )}
                        </td>
                      )}
                      <td className="py-1.5 pr-2 font-mono text-ps-ink">{e.table}</td>
                      <td className={`py-1.5 pr-2 ${e.action === "ask" ? "text-state-attention" : "text-ps-body"}`}>{ACTION[e.action]}</td>
                      <td className="py-1.5 pr-2 text-ps-body">
                        {e.doc_no ? <span className="font-mono">{e.doc_no}</span> : e.about}
                        {e.doc_date && <span className="block text-3xs text-ps-hint">{returnDateLabel(e.doc_date)}</span>}
                        {e.party && <span className="block text-3xs text-ps-hint">{e.party}</span>}
                        {e.original_date && e.original_date !== e.doc_date && <span className="block text-3xs text-state-attention">Filed with the date {returnDateLabel(e.original_date)}</span>}
                      </td>
                      <td className="py-1.5 pr-2 font-mono text-ps-body"><Figures entry={e} /></td>
                      <td className="py-1.5 text-ps-label max-w-[40ch]">{e.why}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {listed.length > 0 && <Button type="button" size="sm" variant="outline" disabled={busy} onClick={download}>Download the list (CSV)</Button>}

          {recordable && (
            <div className="border-t border-ps-border pt-3 space-y-2" role="group" aria-label="Record the GSTR-1A">
              <p className="text-xs text-ps-body">Filed it on the portal? Tick what you entered, and record it.</p>
              <div className="flex flex-wrap items-start gap-3">
                <Field size="sm" label="ARN of the GSTR-1A"><Input size="sm" value={arn} maxLength={40} disabled={busy} onChange={(e) => setArn(e.target.value)} /></Field>
                <div>
                  <label htmlFor={`gstr1a-filed-on-${period}`} className="block text-xs text-ps-label mb-1">Filed on</label>
                  <DateInput className="py-1.5 w-auto" id={`gstr1a-filed-on-${period}`} aria-label="Filed on" value={on} onChange={setOn} disabled={busy} notAfter={todayIstISO()}
                    onStateChange={dates.watch("gstr1a-filed-on", "Filed on", { afterMax: true })} />
                </div>
              </div>
              <Button type="button" size="sm" disabled={busy} onClick={record}>{busy ? "Working…" : "Record the GSTR-1A as filed"}</Button>
            </div>
          )}
          {refusal && <p role="alert" className="text-xs text-state-problem">{refusal}</p>}
          {sheet.status !== "not_filed" && sheet.status !== "payload_missing" && (
            <ul className="text-3xs text-ps-hint space-y-0.5 max-w-[90ch]">{sheet.notes.map((n) => <li key={n}>{n}</li>)}</ul>
          )}
        </>
      )}
    </section>
  );
}
