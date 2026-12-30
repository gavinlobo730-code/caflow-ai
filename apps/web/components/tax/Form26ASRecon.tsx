"use client";

import { useEffect, useState, useCallback } from "react";
import { Upload, RefreshCw, Loader2, AlertTriangle, CheckCircle, XCircle } from "lucide-react";
import { formatWhole } from "@/lib/money/format";
import { useClientNav } from "@/lib/workspace/ClientNavContext";
import { getSupabaseClient } from "@/lib/supabase/client";
import { financialYearChoicesAround } from "@/lib/dates/periods";
import { formatDate } from "@/lib/dates/format";
import { YearPicker } from "@/components/ui/year-picker";
import { objectWithLists } from "@/lib/api/shape";
import { errorMessage } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/field";
import { usePermissions } from "@/lib/auth/AuthContext";
import { doingOf, fetchBounded, jsonPlain, type UntypedJson, LONG_REQUEST_BOUND_MS } from "@/lib/api/failureSentence";
import { statusWords } from "@/lib/text/statusWords";
import { actWords } from "@/lib/incomeTax/actWords";
import type { Body } from "@/lib/api/contract";

const BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
// FROM THE CLOCK, NOT A LITERAL (TDS-20's first half).
//
// This was `["2025-26", "2024-25", "2023-24"]`, so on 12 September 2026 — a
// date inside FY 2026-27 — the CURRENT financial year could not be selected at
// all, and the default was last year's. A 26AS reconciliation is something a CA
// runs against the year they are working on; a picker that cannot express it is
// broken on 1 April with nothing saying so.
//
// `financialYearChoicesAround(null)` is the same helper the TDS returns screen
// uses, anchored on today and reaching back far enough for a belated or revised
// year.
const FY_OPTIONS = financialYearChoicesAround(null);

/** A refusal comes back in the envelope every caller already reads.
 *
 *  The 26AS endpoints refuse with HTTPException — an unreadable file is a 422
 *  naming the lines it could not read — and that body is `{"detail": "..."}`
 *  with no `error` key, so this screen said "Parse failed" over the sentence
 *  telling the CA what was wrong with their file. Normalised ONCE here rather
 *  than at each call site, through lib/api's `errorMessage`. */
async function apiFetch(path: string, opts?: RequestInit) {
  const { supabase } = await import("@/lib/supabase/client");
  const { data: { session } } = await supabase.auth.getSession();
  const token = session?.access_token;
  const doing = doingOf(opts?.method);
  const res = await fetchBounded(`${BASE}${path}`, {
    ...opts,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(opts?.headers ?? {}),
    },
  }, doing);
  if (!res.ok) return { success: false, data: null, error: await errorMessage(res) };
  return jsonPlain<UntypedJson>(res, doing);
}

const TALLY_TONES = {
  green: "bg-state-ready-surface text-state-ready text-ps-label",
  red: "bg-state-problem-surface text-state-problem text-ps-label",
  amber: "bg-state-attention-surface text-state-attention text-ps-label",
  neutral: "bg-ps-bg text-ps-body text-ps-label",
} as const;

function Tally({ value, label, tone }: { value: number; label: string; tone: keyof typeof TALLY_TONES }) {
  const [bg, fg, labelFg] = TALLY_TONES[tone].split(" ");
  return (
    <div className={`${bg} rounded-lg p-3 text-center`}>
      <p className={`text-lg font-bold ${fg}`}>{value}</p>
      <p className={`text-3xs ${labelFg}`}>{label}</p>
    </div>
  );
}

const paise = formatWhole;

interface Upload26AS {
  id: string;
  financial_year: string;
  parse_status: string;
  total_records: number;
  uploaded_at: string;
}

interface Reconciliation {
  total_26as_records: number;
  matched_count: number;
  mismatch_count: number;
  missing_in_books_count: number;
  // Book credits no deductor reported in 26AS. Under Rule 37BA(1) credit is
  // given on the basis of the deductor's own information, so these are not
  // claimable in the return until the deductor files a correction — the figure
  // a CA acts on before filing.
  not_in_26as_count: number;
  unsupported_credit_paise: number;
  // Rows matched on the deductor's NAME only, because no TAN is recorded on the
  // customer. A human has to confirm the identity.
  needs_confirmation_count: number;
  // TDS on 26AS rows whose TRACES booking status is not F — the deductor
  // reported the deduction but the challan is unmatched, overbooked or
  // provisional, so the credit is not settled.
  provisional_credit_paise: number;
  total_tds_26as_paise: number;
  total_tds_books_paise: number;
  variance_paise: number;
  // TDS Receivable control-account movement for the year. Anything the
  // receipt-by-receipt population does not explain lands in unreconciled_gl.
  gl_control_paise: number;
  unreconciled_gl_paise: number;
  // NULL on rows produced before the reconciliation was rebuilt — those
  // compared 26AS against the client's OWN vendor deductions, the opposite
  // direction of TDS, and their figures mean nothing.
  books_source: string | null;
  ai_insight_triggered: boolean;
  status: string;
  // TDS-19. Rows of 26AS that are NOT a credit deducted from this client —
  // Part C (tax the client paid themselves), Part D (a refund already
  // received) and Part F (s.194-IA the client deducted as BUYER of property).
  // They are excluded from the comparison above and reported here instead of
  // being dropped. Absent when the reconciliation was read back from the
  // database rather than just run: they are not columns of
  // form_26as_reconciliations, deliberately.
  not_a_tds_credit?: { part: string | null; record_type: string | null;
                       amount_paise: number; deductor_name: string }[];
  not_a_tds_credit_paise?: number;
}

/** One line of the upload the server could not turn into a record.
 *  Shape of domain/income_tax/form26as_service.SkippedLine. */
type SkippedLine = { line_no: number; text: string; reason: string };

export default function Form26ASPage({ embedded = false }: { embedded?: boolean } = {}) {
  // Not useParams(): apps/web is a static export and Cloudflare's 200-rewrite
  // serves the pre-rendered "_placeholder" HTML for every real client URL, so
  // useParams().id was the literal string "_placeholder" — the load below bailed
  // on its own guard and the page rendered permanently empty (no upload history,
  // no reconciliation), while Upload & Parse posted "_placeholder" as client_id.
  // useClientNav reads the real UUID out of window.location.
  const { clientId } = useClientNav();
  // Upload and Run Reconciliation ask `income_tax` `compute` (routers/form_26as.py), and were drawn to every member; read
  // in Reports (11-12-2026, IST) nobody is offered either.
  const mayCompute = usePermissions().can("income_tax", "compute");

  const [fy, setFy] = useState(FY_OPTIONS[0]);
  const say = actWords(fy);
  const [uploads, setUploads] = useState<Upload26AS[]>([]);
  const [recon, setRecon] = useState<Reconciliation | null>(null);
  const [showUpload, setShowUpload] = useState(false);
  const [rawText, setRawText] = useState("");
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);
  // Lines the server read the file but could not turn into a record.
  const [skipped, setSkipped] = useState<{ read: number; lines: SkippedLine[] } | null>(null);

  const [reconciling, setReconciling] = useState(false);
  // One action at a time: every button that starts work waits for whichever
  // is already running. Guarding each on its own flag alone let two fire at
  // once, and the second could act on what the first was still changing.
  const actionInFlight = reconciling || uploading;
  const [reconError, setReconError] = useState<string | null>(null);

  // Distinguishes "fetch failed" from "nothing uploaded yet" — a masked
  // failure previously rendered the upload history and reconciliation
  // summary as fully empty with no indication of the actual failure.
  const [loadError, setLoadError] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!clientId || clientId === "_placeholder") return;
    // Plain reads — routed directly to Supabase (RLS: firm_isolation) instead
    // of through the FastAPI backend, which cold-starts. The reconciliation read
    // is the last stored row (no recompute): the server had a GET route for the
    // same row that no screen called, and it was deleted rather than left beside
    // this read (POST-A-081). The actual POST /reconcile matching logic stays
    // backend-routed.
    const supabase = getSupabaseClient();
    const [
      { data: uploadsData, error: uploadsErr },
      { data: reconData, error: reconErr },
    ] = await Promise.all([
      supabase
        .from("form_26as_uploads")
        .select("id, financial_year, parse_status, total_records, uploaded_at")
        .eq("client_id", clientId)
        .eq("financial_year", fy)
        // form_26as_uploads is shared with the TDS workspace's deductor-side
        // comparison, which has no parse step. Its rows default to
        // parse_status 'pending', so without this filter they show here as
        // spinners that never resolve over "0 records". Migration 291.
        .eq("source", "form_26as_pipeline")
        .order("uploaded_at", { ascending: false }),
      supabase
        .from("form_26as_reconciliations")
        .select("total_26as_records, matched_count, mismatch_count, missing_in_books_count, not_in_26as_count, unsupported_credit_paise, needs_confirmation_count, provisional_credit_paise, total_tds_26as_paise, total_tds_books_paise, variance_paise, gl_control_paise, unreconciled_gl_paise, books_source, ai_insight_triggered, status")
        .eq("client_id", clientId)
        .eq("financial_year", fy)
        .order("created_at", { ascending: false })
        .limit(1)
        .maybeSingle(),
    ]);
    const firstError = uploadsErr ?? reconErr;
    if (firstError) {
      setUploads([]);
      setRecon(null);
      setLoadError(firstError.message || "Couldn't load Form 26AS data.");
      return;
    }
    setUploads((uploadsData as Upload26AS[]) ?? []);
    setRecon((reconData as Reconciliation | null) ?? null);
    setLoadError(null);
  }, [clientId, fy]);

  useEffect(() => { load(); }, [load]);

  async function handleUploadAndParse() {
    setUploading(true);
    setUploadError(null);
    try {
      // Create upload record
      const uploadRes = await apiFetch("/api/form-26as/uploads", {
        method: "POST",
        body: JSON.stringify({ client_id: clientId, financial_year: fy } satisfies Body<"POST /api/form-26as/uploads">),
      });
      if (!uploadRes.success) throw new Error(uploadRes.error ?? "Failed to create upload");

      const uploadId = uploadRes.data.id;

      // Parse the text
      const parseRes = await apiFetch(`/api/form-26as/uploads/${uploadId}/parse`, {
        // It carries the whole Form 26AS text: the long bound (POST-A-470).
        signal: AbortSignal.timeout(LONG_REQUEST_BOUND_MS),
        method: "POST",
        body: JSON.stringify({ raw_text: rawText } satisfies Body<"POST /api/form-26as/uploads/{upload_id}/parse">),
      });
      if (!parseRes.success) throw new Error(parseRes.error ?? "Parse failed");

      // IT-24. A line the parser could not read is a tax credit the client is
      // entitled to under IT Act s.199, and the reconciliation that runs next
      // will report its deductor as "missing in 26AS" — sending the CA to
      // chase somebody who filed correctly. The upload is kept (a partial read
      // beats none) and the drawer STAYS OPEN with the lines named, because
      // closing it is what made this invisible.
      const parsed = parseRes.data as {
        records_parsed?: number;
        lines_skipped?: number;
        skipped?: SkippedLine[];
      };
      if (parsed?.skipped?.length) {
        setSkipped({ read: parsed.records_parsed ?? 0, lines: parsed.skipped });
        await load();
        return;
      }

      setShowUpload(false);
      setRawText("");
      setSkipped(null);
      await load();
    } catch (err) {
      setUploadError(err instanceof Error ? err.message : "Failed");
    } finally {
      setUploading(false);
    }
  }

  async function handleReconcile() {
    setReconciling(true);
    setReconError(null);
    try {
      const res = await apiFetch("/api/form-26as/reconcile", {
        method: "POST",
        body: JSON.stringify({ client_id: clientId, financial_year: fy } satisfies Body<"POST /api/form-26as/reconcile">),
      });
      if (!res.success) throw new Error(res.error ?? "Reconciliation failed");
      setRecon(objectWithLists<Reconciliation>(res.data, "not_a_tds_credit"));
    } catch (err) {
      setReconError(err instanceof Error ? err.message : "Failed");
    } finally {
      setReconciling(false);
    }
  }

  const parsedUploads = uploads.filter(u => u.parse_status === "parsed");

  return (
    <div className={embedded ? "max-w-3xl space-y-4" : "p-4 sm:p-6 max-w-3xl mx-auto space-y-4"}>
      <div className="flex items-center justify-between">
        <div className={embedded ? "sr-only" : undefined}>
          <h2 className="text-sm font-semibold text-ps-ink">Form 26AS Reconciliation</h2>
          <p className="text-xs text-ps-hint mt-0.5">{say("IT Act §285BB — Annual Information Statement")}</p>
        </div>
        <YearPicker value={fy} onChange={setFy} size="sm" className="w-auto" />
      </div>

      <div className="flex items-center gap-2 bg-state-attention-surface border border-state-attention-border rounded-xl px-4 py-2.5">
        <AlertTriangle size={13} className="text-state-attention flex-shrink-0" />
        <p className="text-xs text-state-attention font-medium">
          CA REVIEW REQUIRED — Review reconciliation results before filing ITR.
        </p>
      </div>

      {loadError && (
        <div role="alert" className="flex items-center justify-between gap-2 bg-state-problem-surface border border-state-problem-border rounded-xl px-4 py-2.5">
          <p className="text-xs text-state-problem font-medium">{loadError}</p>
          <button onClick={() => load()} className="text-xs px-3 py-1 border border-state-problem-border rounded hover:bg-state-problem-hover text-state-problem shrink-0">Retry</button>
        </div>
      )}

      {/* Reconciliation Summary */}
      {recon && (
        <div className="bg-white border border-ps-border rounded-xl p-5 space-y-4 shadow-sm">
          <div className="flex items-center justify-between">
            <p className="text-xs font-semibold text-ps-body">Reconciliation Summary</p>
            <span className={`text-3xs px-2 py-0.5 rounded-full font-medium ${
              recon.status === "completed" ? "bg-state-ready-surface text-state-ready" : "bg-state-attention-surface text-state-attention"
            }`}>{statusWords(recon.status)}</span>
          </div>

          {/* A row written before the reconciliation was rebuilt compared 26AS
              against the client's OWN vendor deductions — the opposite
              direction of TDS — so its figures mean nothing. books_source is
              NULL on exactly those rows. */}
          {!recon.books_source && (
            <div className="flex items-start gap-2 bg-state-attention-surface border border-state-attention-border rounded-lg p-3">
              <AlertTriangle size={14} className="text-state-attention mt-px shrink-0" />
              <p className="text-xs text-state-attention">
                This result predates the current reconciliation and compared the wrong
                side of TDS. Run it again before relying on any figure below.
              </p>
            </div>
          )}

          <div className="grid grid-cols-4 gap-3 max-sm:grid-cols-2">
            <Tally value={recon.matched_count} label="Matched" tone={recon.matched_count > 0 ? "green" : "neutral"} />
            <Tally value={recon.mismatch_count} label="Amount differs" tone={recon.mismatch_count > 0 ? "red" : "neutral"} />
            <Tally value={recon.missing_in_books_count} label="Not in books" tone={recon.missing_in_books_count > 0 ? "amber" : "neutral"} />
            <Tally value={recon.not_in_26as_count} label="Not in 26AS" tone={recon.not_in_26as_count > 0 ? "red" : "neutral"} />
          </div>

          {/* The direction that decides what can be claimed. Rule 37BA(1) gives
              credit on the basis of what the DEDUCTOR reported, so a credit
              sitting only in the books is not claimable until they correct
              their TDS statement. */}
          {recon.unsupported_credit_paise > 0 && (
            <div className="flex items-start gap-2 bg-state-problem-surface border border-state-problem-border rounded-lg p-3">
              <XCircle size={14} className="text-state-problem mt-px shrink-0" />
              <p className="text-xs text-state-problem">
                <span className="font-semibold">{paise(recon.unsupported_credit_paise)}</span>{" "}
                of TDS credit in the books is not reported in 26AS. It cannot be claimed
                in the return (Rule 37BA(1)) until the deductor files a correction.
              </p>
            </div>
          )}

          {recon.provisional_credit_paise > 0 && (
            <div className="flex items-start gap-2 bg-state-attention-surface border border-state-attention-border rounded-lg p-3">
              <AlertTriangle size={14} className="text-state-attention mt-px shrink-0" />
              <p className="text-xs text-state-attention">
                <span className="font-semibold">{paise(recon.provisional_credit_paise)}</span>{" "}
                sits on 26AS rows whose booking status is not final — the deductor has
                reported it but the challan is unmatched, overbooked or provisional.
              </p>
            </div>
          )}

          {(recon.not_a_tds_credit?.length ?? 0) > 0 && (
            <div className="text-2xs bg-ps-bg border border-ps-border rounded-lg px-3 py-2 space-y-1">
              <p className="text-ps-body">
                <span className="font-semibold">{paise(recon.not_a_tds_credit_paise ?? 0)}</span>{" "}
                on this 26AS is <span className="font-semibold">not a TDS credit</span>{say(" and is left out of the comparison above — advance or self-assessment tax the client paid themselves (Part C), a refund already received (Part D), or s.194-IA tax the client deducted as BUYER of property (Part F).")}
              </p>
              <ul className="text-ps-label">
                {recon.not_a_tds_credit!.map((r, i) => (
                  <li key={i}>
                    Part {r.part ?? "?"} · {r.deductor_name || "—"} · {paise(r.amount_paise)}
                  </li>
                ))}
              </ul>
            </div>
          )}
          {recon.needs_confirmation_count > 0 && (
            <div className="flex items-start gap-2 bg-ps-bg border border-ps-border rounded-lg p-3">
              <AlertTriangle size={14} className="text-ps-label mt-px shrink-0" />
              <p className="text-xs text-ps-label">
                {recon.needs_confirmation_count} row{recon.needs_confirmation_count === 1 ? "" : "s"}{" "}
                matched on the deductor&apos;s name alone, because no TAN is recorded against
                the customer. Confirm the identity, or add the TAN on the customer record.
              </p>
            </div>
          )}

          <div className="grid grid-cols-3 gap-4 text-xs max-sm:grid-cols-1">
            <div>
              <p className="text-ps-hint">26AS TDS Total</p>
              <p className="font-semibold text-ps-ink">{paise(recon.total_tds_26as_paise)}</p>
            </div>
            <div>
              <p className="text-ps-hint">Books TDS Total</p>
              <p className="font-semibold text-ps-ink">{paise(recon.total_tds_books_paise)}</p>
            </div>
            <div>
              <p className="text-ps-hint">Variance</p>
              <p className={`font-semibold ${recon.variance_paise > 0 ? "text-state-problem" : "text-state-ready"}`}>
                {paise(recon.variance_paise)}
              </p>
            </div>
          </div>

          {/* The line-by-line population is receipts. A manual journal straight
              to TDS Receivable is not one, so it would otherwise sit outside
              the reconciliation with the summary still claiming to cover the
              books. */}
          {recon.unreconciled_gl_paise !== 0 && (
            <div className="flex items-start gap-2 bg-state-attention-surface border border-state-attention-border rounded-lg p-3">
              <AlertTriangle size={14} className="text-state-attention mt-px shrink-0" />
              <p className="text-xs text-state-attention">
                The TDS Receivable ledger moved {paise(recon.gl_control_paise)} this year,
                but only {paise(recon.total_tds_books_paise)} of that came through receipts.{" "}
                <span className="font-semibold">{paise(Math.abs(recon.unreconciled_gl_paise))}</span>{" "}
                is outside this reconciliation — most likely a manual journal.
              </p>
            </div>
          )}

          {recon.ai_insight_triggered && (
            <div className="flex items-center gap-2 bg-state-problem-surface border border-state-problem-border rounded-lg p-3">
              <XCircle size={14} className="text-state-problem" />
              <p className="text-xs text-state-problem">
                Flagged for review — the variance exceeds the 1% threshold, or credit in
                the books is unreported in 26AS. Review before filing.
              </p>
            </div>
          )}
        </div>
      )}

      {/* Actions */}
      {mayCompute && <div className="flex gap-3">
        <button
          onClick={() => setShowUpload(true)}
          className="flex items-center gap-1.5 text-xs border border-ps-border bg-white px-3 py-2 rounded-lg hover:bg-ps-bg"
        >
          <Upload size={12} /> Upload 26AS Text
        </button>
        {parsedUploads.length > 0 && (
          <Button variant="plain" size="none" spinner={false}
            onClick={handleReconcile}
            disabled={actionInFlight}
            className="flex items-center gap-1.5 text-xs bg-gold text-brand-dark px-3 py-2 rounded-lg hover:bg-gold-hover disabled:opacity-50"
          >
            {reconciling ? <Loader2 size={12} className="animate-spin" /> : <RefreshCw size={12} />}
            Run Reconciliation
          </Button>
        )}
      </div>}

      {reconError && <p className="text-xs text-state-problem">{reconError}</p>}

      {/* Upload Form */}
      {showUpload && (
        <div className="bg-white border border-ps-border rounded-xl p-5 space-y-3 shadow-sm">
          <p className="text-xs font-semibold text-ps-body">Upload 26AS Text</p>
          <p className="text-2xs text-ps-label">
            Download Form 26AS from the TRACES portal (tdscpc.gov.in) or via the e-filing portal login, and paste its text below with the columns separated by tabs or the | character. Text copied out of a PDF, with only spaces between the columns, cannot be read and is refused.
          </p>
          <Textarea aria-label="Form 26AS text"
            value={rawText}
            onChange={e => setRawText(e.target.value)}
            rows={10}
            size="sm" className="font-mono px-3 py-2"
            placeholder="Paste Form 26AS text here..."
          />
          {uploadError && <p className="text-xs text-state-problem">{uploadError}</p>}
          {skipped && (
            <div className="text-xs bg-state-attention-surface border border-state-attention-border rounded-lg px-3 py-2.5 space-y-2">
              <p className="font-semibold text-state-attention">
                {skipped.read} row{skipped.read === 1 ? "" : "s"} read
                {" · "}{skipped.lines.length} line{skipped.lines.length === 1 ? "" : "s"} could not be
              </p>
              <p className="text-state-attention">
                {say("Each of these is tax the deductor may have deposited. Leave them out and the reconciliation reports the deductor as missing from 26AS, and the return claims less credit than the portal shows (IT Act s.199).")}
              </p>
              <ul className="space-y-1.5 max-h-52 overflow-y-auto">
                {skipped.lines.map(l => (
                  <li key={l.line_no} className="text-state-attention">
                    <span className="font-mono">line {l.line_no}:</span>{" "}
                    <span className="font-mono">{l.text}</span>
                    <br />
                    {l.reason}
                  </li>
                ))}
              </ul>
              <button
                onClick={() => { setShowUpload(false); setRawText(""); setSkipped(null); }}
                className="rounded-md bg-state-attention px-3 py-1.5 text-2xs font-semibold text-white">
                I have read these — close
              </button>
            </div>
          )}
          <div className="flex gap-2 justify-end">
            <button onClick={() => { setShowUpload(false); setRawText(""); }}
              className="text-xs px-3 py-1.5 border border-ps-border rounded">Cancel</button>
            <Button variant="plain" size="none" spinner={false}
              onClick={handleUploadAndParse}
              disabled={actionInFlight || !rawText.trim()}
              className="text-xs px-3 py-1.5 bg-gold text-brand-dark rounded disabled:opacity-50 flex items-center gap-1"
            >
              {uploading && <Loader2 size={10} className="animate-spin" />}
              Upload &amp; Parse
            </Button>
          </div>
        </div>
      )}

      {/* Upload History */}
      {uploads.length > 0 && (
        <div className="bg-white border border-ps-border rounded-xl p-5 space-y-3 shadow-sm">
          <p className="text-xs font-semibold text-ps-body">Upload History</p>
          <div className="space-y-2">
            {uploads.map(u => (
              <div key={u.id} className="flex items-center justify-between p-3 bg-ps-bg rounded-lg">
                <div>
                  <p className="text-xs font-medium text-ps-ink">FY {u.financial_year}</p>
                  <p className="text-3xs text-ps-hint">
                    {formatDate(u.uploaded_at)} · {u.total_records} records
                  </p>
                </div>
                <div className="flex items-center gap-1.5">
                  {u.parse_status === "parsed"
                    ? <CheckCircle size={12} className="text-state-ready" />
                    : <Loader2 size={12} className="text-state-attention animate-spin" />
                  }
                  <span className={`text-3xs ${u.parse_status === "parsed" ? "text-state-ready" : "text-state-attention"}`}>
                    {u.parse_status}
                  </span>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
