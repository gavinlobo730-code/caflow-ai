"use client";

// The GSTR-2B reconciliation tab of the GST workspace, loaded when it is opened (POST-A-133).
import { useState, useEffect, useRef, useContext } from "react";
import { ImsWorksheetPanel } from "@/components/gst/ImsWorksheetPanel";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { gstPeriodLabel } from "@/lib/gst/period";
import { objectWithLists } from "@/lib/api/shape";
import { failureSentence, LONG_REQUEST_BOUND_MS } from "@/lib/api/failureSentence";
import type { ProbableMatch2B } from "@/lib/api";
import { readGstr2bText } from "@/lib/gst/gstr2bFile";
import { RECON_2B_BUCKETS, savedReconciliationBreakdown, supplierLines } from "@/lib/gst/recon2bBuckets";
import { Probable2BMatches } from "@/components/gst/Probable2BMatches";
import { CreateDraftBillFrom2B } from "@/components/gst/CreateDraftBillFrom2B";
import { Gstr2bDifferences } from "@/components/gst/Gstr2bDifferences";
import { Button } from "@/components/ui/button";
import { usePermissions } from "@/lib/auth/AuthContext";
import { GstReadOnly, apiFetch, rupees } from "@/components/gst/gstWorkspaceShared";
import { formatDate } from "@/lib/dates/format";
import { OldBooksNote } from "@/components/ui/old-books-note";
import { ListSearch, NoMatchRow, SortTh } from "@/components/ui/list-tools";
import { useList } from "@/lib/table/useList";
import type { Body } from "@/lib/api/contract";

interface Recon2BSummary {
  matched_count: number;
  amount_mismatch_count: number;
  missing_in_2b_count: number;
  missing_in_books_count: number;
  books_tax_paise: number;
  portal_tax_paise: number;
  itc_available_per_2b_paise: number;
  itc_blocked_by_2b_paise: number;
  itc_at_risk_paise: number;
}

interface Recon2BMatch {
  status: string;
  reason: string;
  difference_paise: number;
  /** Which of the file's sections the document came from (gst-13). */
  section?: string | null;
  /** The server's answer to "may a draft bill be created from this row"
   *  (gst-13) — this screen keeps no list of which documents are draftable.
   *  Absent from an older backend, which reads as not offered. */
  draft_bill_offered?: boolean;
  draft_bill_refusal?: string | null;
  bill_id: string | null;
  bill_no: string | null;
  supplier_gstin: string;
  supplier_name: string | null;
  document_number: string | null;
  document_type: string | null;
  book_tax_paise: number | null;
  portal_tax_paise: number | null;
  itc_available: string | null;
}

/** What `POST /gstr2b/inspect` made of the chosen file (gst-09). The month and
 *  the GSTIN are the FILE's, and whether the client holds that registration is
 *  the server's — this screen decides none of it. */
interface Inspection2B {
  ok: boolean;
  is_gstr2b: boolean;
  period: string | null;
  period_source: "file" | "typed" | "none";
  gstin: string;
  registration: { gstin: string; label: string; is_primary: boolean } | null;
  refusals: string[];
  problems: string[];
  registration_caveat: string | null;
  document_count: number;
  generated_on: string;
}

interface Recon2BResult {
  period: string;
  gstin: string;
  return_period_in_file: string;
  generated_on: string;
  problems: string[];
  persisted: boolean;
  book_bill_count?: number;
  old_books_note?: string | null;
  portal_document_count?: number;
  summary: Recon2BSummary | null;
  matches: Recon2BMatch[];
  defaulters: { supplier_gstin: string; supplier_name?: string | null;
                unfiled_count: number;
                itc_at_risk_paise: number; bill_ids: string[] }[];
  /** gst-12 — suggestions only; they change no verdict and no credit. */
  probable_matches: ProbableMatch2B[];
}

// The four buckets and their words live in lib/gst/recon2bBuckets.ts, so the
// bucket buttons and the "last reconciled" line below say the same thing.

export default function GSTR2BTab({ clientId }: { clientId: string }) {
  // Reading a file (`/gstr2b/inspect`) and reconciling it (`/gstr2b/upload`) both ask `gst` `compute` (POST-A-455).
  const readOnly = useContext(GstReadOnly);
  const { can: canPermission, resolved: permissionsResolved } = usePermissions();
  const canDo = (resource: string, action: string) => !readOnly && canPermission(resource, action);
  const permissionsRead = permissionsResolved && !readOnly;
  const mayCompute = canDo("gst", "compute");
  // THE FILE IS THE INPUT, AND THE MONTH IS NOT (gst-09). There is no period box
  // and no textarea: the CA chooses (or drops) the .json the portal gave them,
  // the server reads the month and the recipient GSTIN off it
  // (`POST /gstr2b/inspect`) and says whether this client holds that
  // registration, and the upload sends the file and nothing else — so a month
  // typed against the wrong file, which used to replace another month's
  // reconciliation, cannot be typed at all.
  const fileRef = useRef<HTMLInputElement | null>(null);
  const [fileName, setFileName] = useState<string | null>(null);
  const [raw, setRaw] = useState<Record<string, unknown> | null>(null);
  const [inspection, setInspection] = useState<Inspection2B | null>(null);
  const [reading, setReading] = useState(false);
  const [dragOver, setDragOver] = useState(false);
  const [result, setResult] = useState<Recon2BResult | null>(null);
  // The month the last upload was for: the list of differences below opens on it and is read again (POST-B-096).
  const [uploaded, setUploaded] = useState<{ period: string; gstin: string | null } | null>(null);
  const [saved, setSaved] = useState<{ record_count: number; by_status: Record<string, number> } | null>(null);
  const [bucket, setBucket] = useState<string>("missing_in_2b");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // The month the FILE names — only once the server has cleared the file.
  const period = inspection?.ok ? inspection.period : null;
  // ...and the registration it names: each registration keeps its own reconciliation for a month (POST-B-091, migration 794).
  const registrationGstin = inspection?.ok ? inspection.registration?.gstin ?? null : null;

  // What the LAST reconciliation for this period found. The whole reason the
  // answer is persisted: the browser reconciliation this replaces started from
  // zero every time it was reopened.
  useEffect(() => {
    let cancelled = false;
    if (!period) { setSaved(null); return; }
    (async () => {
      try {
        const r = await apiFetch(
          `/api/gst-workspace/gstr2b/reconciliation?client_id=${encodeURIComponent(clientId)}`
          + `&period=${encodeURIComponent(period)}`
          + (registrationGstin ? `&gstin=${encodeURIComponent(registrationGstin)}` : ""));
        if (!cancelled && r.success) setSaved(r.data);
      } catch { /* leave it; the upload answers definitively */ }
    })();
    return () => { cancelled = true; };
  }, [clientId, period, registrationGstin]);

  function forgetFile() {
    setFileName(null);
    setRaw(null);
    setInspection(null);
    setResult(null);
    setSaved(null);
    setError(null);
    if (fileRef.current) fileRef.current.value = "";
  }

  async function chooseFile(file: File | null) {
    forgetFile();
    if (!file) return;
    setFileName(file.name);
    setReading(true);
    try {
      let text: string;
      try {
        text = await file.text();
      } catch {
        setError("That file could not be read. Choose it again.");
        return;
      }
      const read = readGstr2bText(text);
      if (!read.ok) { setError(read.error); return; }
      setRaw(read.raw);
      // The server reads the month and the GSTIN. Nothing is stored by this.
      const resp = await apiFetch("/api/gst-workspace/gstr2b/inspect", {
        // It carries the whole GSTR-2B file: the long bound (POST-A-470).
        signal: AbortSignal.timeout(LONG_REQUEST_BOUND_MS),
        method: "POST",
        body: JSON.stringify({ client_id: clientId, raw_data: read.raw } satisfies Body<"POST /api/gst-workspace/gstr2b/inspect">),
      }, "read");
      if (resp.success) {
        setInspection(objectWithLists<Inspection2B>(resp.data, "refusals", "problems"));
      } else {
        setError(resp.error ?? "Couldn't read that file. Please try again.");
      }
    } catch (e) {
      setError(failureSentence(e, "Couldn't read that file. Please try again.", "read"));
    } finally {
      setReading(false);
    }
  }

  async function upload() {
    if (!raw || !inspection?.ok) return;
    setLoading(true);
    setError(null);
    try {
      // The file and the client — no period. The server takes the month from the
      // file and asks the same question `inspect` just answered.
      const resp = await apiFetch("/api/gst-workspace/gstr2b/upload", {
        // It carries the whole GSTR-2B file and reconciles it against the books: the long bound (POST-A-470).
        signal: AbortSignal.timeout(LONG_REQUEST_BOUND_MS),
        method: "POST",
        body: JSON.stringify({ client_id: clientId, raw_data: raw } satisfies Body<"POST /api/gst-workspace/gstr2b/upload">),
      });
      if (resp.success) {
        const read = objectWithLists<Recon2BResult>(resp.data, "defaulters", "problems", "probable_matches");
        setResult(read);
        if (read?.persisted) setUploaded({ period: read.period, gstin: read.gstin || null });
      }
      else setError(resp.error ?? "Upload failed");
    } catch (e) {
      setError(failureSentence(e, "Upload failed", "write"));
    } finally {
      setLoading(false);
    }
  }

  const summary = result?.summary;
  const shown = (result?.matches ?? []).filter((m) => m.status === bucket);

  const list = useList(shown.map((m, at) => ({ m, at })), {
    supplier: ({ m }) => `${m.supplier_name ?? ""} ${m.supplier_gstin ?? ""}`.trim(),
    document: ({ m }) => m.document_number || m.bill_no,
    books: ({ m }) => m.book_tax_paise,
    portal: ({ m }) => m.portal_tax_paise,
    difference: ({ m }) => m.difference_paise,
  });
  return (
    <div className="space-y-4">
      <div>
        <h3 className="font-medium">GSTR-2B Reconciliation</h3>
        <p className="text-xs text-ps-label mt-0.5">
          Choose the GSTR-2B .json file exactly as downloaded from the portal. The
          month and the GSTIN are read from the file — there is nothing to type —
          and the purchase bills are read from this client&apos;s own books.
        </p>
      </div>
      <div className="space-y-3">
        {permissionsRead && !mayCompute && (
          <p className="text-xs text-ps-label">
            Reading a GSTR-2B file and reconciling it needs permission to compute GST returns, so the file box and the button are not shown to you.
          </p>
        )}
        {mayCompute && (
        <div
          data-testid="gstr2b-dropzone"
          onDragOver={(e) => { e.preventDefault(); setDragOver(true); }}
          onDragLeave={() => setDragOver(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragOver(false);
            void chooseFile(e.dataTransfer.files?.[0] ?? null);
          }}
          className={`border-2 border-dashed rounded-xl p-6 text-center transition-colors ${
            dragOver ? "border-brand bg-brand-surface" : "border-ps-border-strong"}`}>
          <p className="text-sm font-medium text-ps-body">
            {fileName ?? "Drop the GSTR-2B .json file here"}
          </p>
          <label className="inline-block mt-2 px-3 py-1.5 border rounded text-sm cursor-pointer hover:bg-ps-bg focus-within:ring-2 focus-within:ring-brand">
            {fileName ? "Choose a different file" : "Choose file"}
            <input ref={fileRef} type="file" accept=".json,application/json"
              aria-label="GSTR-2B JSON file" className="sr-only"
              onChange={(e) => { void chooseFile(e.target.files?.[0] ?? null); }} />
          </label>
        </div>
        )}
        {reading && <LoadingRegion label="Reading the GSTR-2B file"><SkeletonText lines={3} /></LoadingRegion>}

        {/* WHAT THE SERVER MADE OF THE FILE. The month and the GSTIN are the
            file's and whether this client holds that registration is the
            server's; nothing is decided here. */}
        {inspection && inspection.ok && inspection.period && (
          <div className="text-sm border rounded p-3 space-y-1" data-testid="gstr2b-inspection">
            <p>
              <span className="text-xs text-ps-label">Return period, read from the file: </span>
              <span className="font-medium" data-testid="gstr2b-period">{gstPeriodLabel(inspection.period)}</span>
              <span className="text-xs text-ps-hint"> ({inspection.period})</span>
            </p>
            <p className="text-xs text-ps-label">
              GSTIN {inspection.registration?.label ?? inspection.gstin}
              {" "}· {inspection.document_count} document(s)
              {inspection.generated_on ? ` · generated ${formatDate(inspection.generated_on)}` : ""}
            </p>
          </div>
        )}
        {inspection && !inspection.ok && (
          <div role="alert" className="border border-state-problem-border bg-state-problem-surface rounded p-3 space-y-1">
            <p className="text-sm font-medium text-state-problem">This file was not uploaded.</p>
            {inspection.refusals.map((r, i) => (
              <p key={i} className="text-xs text-state-problem">{r}</p>
            ))}
          </div>
        )}
        {/* Hidden once the upload has answered: its own `problems` carry the same
            sentences and showing both would say everything twice. */}
        {inspection && inspection.ok && !result
          && (inspection.registration_caveat || inspection.problems.length > 0) && (
          <div className="border border-state-attention-border bg-state-attention-surface rounded p-3 space-y-1">
            {inspection.registration_caveat && (
              <p className="text-xs text-state-attention">{inspection.registration_caveat}</p>
            )}
            {inspection.problems.map((p, i) => (
              <p key={i} className="text-xs text-state-attention">{p}</p>
            ))}
          </div>
        )}

        {saved && saved.record_count > 0 && (
          <p className="text-xs text-ps-label">
            Last reconciled for this period: {saved.record_count} document(s) —{" "}
            {savedReconciliationBreakdown(saved.by_status)}.
          </p>
        )}
        {error && <p role="alert" className="text-state-problem text-sm">{error}</p>}
        {mayCompute && (
          <Button variant="plain" size="none" onClick={upload} disabled={loading || reading || !raw || !inspection?.ok}
            className="px-4 py-2 bg-gold text-brand-dark rounded text-sm disabled:opacity-50">
            {loading ? "Reconciling…" : "Upload & Reconcile"}
          </Button>
        )}
      </div>

      {result && (result.problems?.length ?? 0) > 0 && (
        <div className="border border-state-attention-border bg-state-attention-surface rounded p-3 space-y-1">
          {result.problems.map((p, i) => (
            <p key={i} className="text-xs text-state-attention">{p}</p>
          ))}
        </div>
      )}

      <OldBooksNote note={result?.old_books_note} />

      {result && !result.persisted && (
        <p className="text-sm text-state-problem">
          Nothing was reconciled and nothing was saved. Fix what is named above and
          upload again — a result of zero from a file that would not read is not a
          clean reconciliation.
        </p>
      )}

      {result && summary && (
        <div className="border rounded p-4 space-y-4">
          <div>
            <p className="font-medium text-sm">
              GSTIN {result.gstin} · 2B for {result.return_period_in_file}
              {result.generated_on ? ` · generated ${formatDate(result.generated_on)}` : ""}
            </p>
            <p className="text-xs text-ps-label mt-0.5">
              {result.portal_document_count} document(s) in the file against{" "}
              {result.book_bill_count} bill(s) in the books for this period.
            </p>
          </div>

          {/* THE FIGURES §16(2)(aa) TURNS ON. "Matched 12" is not an answer to
              "how much credit may I take this month". */}
          <div className="grid grid-cols-3 gap-3 text-sm max-sm:grid-cols-1">
            <div>
              <p className="text-xs text-ps-label">Credit the books claim</p>
              <p className="font-medium">{rupees(summary.books_tax_paise)}</p>
            </div>
            <div>
              <p className="text-xs text-ps-label">Available per GSTR-2B</p>
              <p className="font-medium text-state-ready">{rupees(summary.itc_available_per_2b_paise)}</p>
            </div>
            <div>
              <p className="text-xs text-ps-label">At risk — supplier has not filed</p>
              <p className="font-medium text-state-problem">{rupees(summary.itc_at_risk_paise)}</p>
            </div>
          </div>
          {summary.itc_blocked_by_2b_paise > 0 && (
            <p className="text-xs text-state-attention bg-state-attention-surface border border-state-attention-border rounded p-2">
              {rupees(summary.itc_blocked_by_2b_paise)} of the credit on this GSTR-2B is
              marked UNAVAILABLE by GSTR-2B itself, whether or not the books hold
              the bill — the figures agreeing does not make it claimable
              (§16(2)(aa)).
            </p>
          )}

          <div className="flex flex-wrap gap-2">
            {RECON_2B_BUCKETS.map((b) => {
              const n = (summary as unknown as Record<string, number>)[
                b.status === "missing_in_2b" ? "missing_in_2b_count"
                  : b.status === "missing_in_books" ? "missing_in_books_count"
                  : b.status === "amount_mismatch" ? "amount_mismatch_count"
                  : "matched_count"] ?? 0;
              return (
                <button key={b.status} onClick={() => setBucket(b.status)}
                  title={b.hint}
                  className={`text-xs px-3 py-1.5 rounded-lg border ${
                    bucket === b.status ? "border-brand bg-brand-surface" : "border-ps-border"}`}>
                  <span className={b.tone}>{b.label}</span>{" "}
                  <span className="font-medium">{n}</span>
                </button>
              );
            })}
          </div>
          <p className="text-xs text-ps-label">
            {RECON_2B_BUCKETS.find((b) => b.status === bucket)?.hint}
          </p>

          <ListSearch list={list} label="Search the documents of this bucket" of={clientId} />
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead className="text-ps-label border-b">
                <tr className="bg-ps-bg">
                  <SortTh list={list} by="supplier" className="text-left py-1.5 pr-3 font-medium">Supplier</SortTh>
                  <SortTh list={list} by="document" className="text-left py-1.5 pr-3 font-medium">Document</SortTh>
                  <SortTh list={list} by="books" className="text-right py-1.5 pr-3 font-medium">Books tax</SortTh>
                  <SortTh list={list} by="portal" className="text-right py-1.5 pr-3 font-medium">2B tax</SortTh>
                  <SortTh list={list} by="difference" className="text-right py-1.5 font-medium">Difference</SortTh>
                  {bucket === "missing_in_books" && (
                    <th className="text-left py-1.5 pl-3 font-medium">Book it</th>
                  )}
                </tr>
              </thead>
              <tbody>
                {shown.length === 0 && (
                  <tr><td colSpan={bucket === "missing_in_books" ? 6 : 5} className="py-3 text-ps-hint"><div>Nothing in this bucket.</div></td></tr>
                )}
                {list.rows.map(({ m, at: i }) => (
                  <tr key={i} className="border-b last:border-0">
                    <td className="py-1.5 pr-3">
                      {(() => {
                        // The name with the GSTIN under it, or the GSTIN ONCE
                        // where nobody holds a name for the supplier.
                        const s = supplierLines(m.supplier_name, m.supplier_gstin);
                        return (<>
                          {s.primary}
                          {s.secondary && <span className="block text-3xs text-ps-hint">{s.secondary}</span>}
                        </>);
                      })()}
                    </td>
                    <td className="py-1.5 pr-3">
                      {m.document_number || m.bill_no || "—"}
                      {m.itc_available === "N" && (
                        <span className="block text-3xs text-state-attention">2B: ITC not available</span>
                      )}
                    </td>
                    <td className="py-1.5 pr-3 text-right font-mono">
                      {m.book_tax_paise == null ? "—" : rupees(m.book_tax_paise)}
                    </td>
                    <td className="py-1.5 pr-3 text-right font-mono">
                      {m.portal_tax_paise == null ? "—" : rupees(m.portal_tax_paise)}
                    </td>
                    <td className="py-1.5 text-right font-mono">
                      {m.difference_paise === 0 ? "—" : rupees(m.difference_paise)}
                    </td>
                    {bucket === "missing_in_books" && (
                      <td className="py-1.5 pl-3 align-top">
                        {m.draft_bill_offered ? (
                          <CreateDraftBillFrom2B clientId={clientId} period={result.period}
                            document={{ section: m.section ?? null,
                                        document_type: m.document_type,
                                        supplier_gstin: m.supplier_gstin,
                                        document_number: m.document_number }} />
                        ) : (
                          <span className="text-3xs text-ps-hint">
                            {m.draft_bill_refusal ?? ""}
                          </span>
                        )}
                      </td>
                    )}
                  </tr>
                ))}

                <NoMatchRow list={list} span={bucket === "missing_in_books" ? 6 : 5} />
              </tbody>
            </table>
          </div>

          <Probable2BMatches clientId={clientId} matches={result.probable_matches ?? []} />

          {/* POST-B-092: what to do with each supplier document in IMS on the portal, read from this reconciliation. */}
          {period && <ImsWorksheetPanel clientId={clientId} period={period} gstin={registrationGstin} />}

          {(result.defaulters?.length ?? 0) > 0 && (
            <div>
              <p className="text-sm font-medium text-ps-body">
                Suppliers to chase — worst first
              </p>
              <p className="text-xs text-ps-label mb-1">
                Each of these has bills on our books that they have not filed. Until
                they do, §16(2)(aa) holds the credit back.
              </p>
              <ul className="text-xs space-y-1">
                {result.defaulters.map((d) => (
                  <li key={d.supplier_gstin} className="flex justify-between">
                    <span>
                      {d.supplier_name ? `${d.supplier_name} · ` : ""}
                      {d.supplier_gstin || "(no GSTIN recorded)"} — {d.unfiled_count} bill(s)
                    </span>
                    <span className="font-mono text-state-problem">{rupees(d.itc_at_risk_paise)}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}

      <Gstr2bDifferences clientId={clientId} mayRecord={mayCompute} maySignOff={canDo("gst", "approve")} focus={uploaded} />
    </div>
  );
}

// ── Filing History ─────────────────────────────────────────────────────────
