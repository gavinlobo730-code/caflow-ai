"use client";

/**
 * AIS review — IT Act §285BB, the Annual Information Statement.
 *
 * The department's statement of what OTHERS reported about the taxpayer. A CA
 * reviews it before filing an ITR because it is what a §143(1)(a) adjustment
 * is raised from and what a §143(3) scrutiny starts with.
 *
 * WHAT THIS PAGE USED TO BE
 *   805 lines holding a JSON parser, a books-comparison grid and the whole
 *   reconciliation in React state, with no call to anything. It was gone on
 *   refresh — and its own footer said the working was "stored locally in your
 *   browser only", which was not true either: it was stored nowhere.
 *
 *   It also asserted two things nothing knew. A BLANK books box meant "Not in
 *   Books", which fed an "Est. Undeclared Amount" and lit a red discrepancy
 *   banner — so an uploaded, unreviewed statement reported every line as
 *   undeclared income. And it showed "Est. Tax Impact (30%)" in rupees, with
 *   no knowledge of the client's regime, entity type or slab.
 *
 * WHAT IT IS NOW
 *   A view over /api/ais. The file's TEXT is posted; the server parses it
 *   (domain/income_tax/ais.py), keeps it (migration 352) and derives every
 *   status from the two figures. There is no parser in this file, and there
 *   is no tax figure anywhere on the screen.
 *
 * # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
 * # Nothing here reaches the income-tax portal. AIS is downloaded by hand from
 * # incometax.gov.in, and feedback on a wrong line is submitted there.
 */

import { ClientLookup } from "@/components/lookups/ClientLookup";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
// xlsx is fetched by the export click below and is NOT imported here: a static
// `import * as XLSX from "xlsx"` put SheetJS (135 KB gzip) in this page's first
// load for a button most visits never press. Namespace object, never `.default`
// (scripts/a-dynamic-xlsx-import-has-no-default.test.ts); the rule that no file
// imports it statically is scripts/the-spreadsheet-library-is-not-in-the-first-load.test.ts.
import { api, type AISLine, type AISStatement } from "@/lib/api";
import { useClientPicker } from "@/lib/workspace/useClientPicker";
import { assessmentYearChoices, financialYearForAy } from "@/lib/income-tax/assessmentYear";
import { paiseFromRupeeInput } from "@/lib/money/rupeeInput";
import { todayIstISO } from "@/lib/dates/format";
import {
  AlertCircle,
  AlertTriangle,
  CheckCircle2,
  Download,
  FileText,
  HelpCircle,
  Plus,
  Trash2,
  Upload,
} from "lucide-react";
import { Callout } from "@/components/ui/callout";
import { buildWorkbook } from "@/lib/export/xlsx";
import { downloadCsv, toCsvRows } from "@/lib/export/csv";
import { objectWithLists } from "@/lib/api/shape";
import { Button } from "@/components/ui/button";
import { PageHeader } from "@/components/ui/page-header";
import { usePermissions } from "@/lib/auth/AuthContext";

function formatRupees(paise: number): string {
  const rupees = Math.floor(Math.abs(paise) / 100);
  const rest = Math.abs(paise) % 100;
  const sign = paise < 0 ? "-" : "";
  return `${sign}₹${rupees.toLocaleString("en-IN")}.${String(rest).padStart(2, "0")}`;
}

/** Blank means the CA has not answered. It is NOT nil, and the two go to the
 *  server as different requests — null and 0. */
function booksInputToPaise(text: string): number | null | "invalid" {
  if (text.trim() === "") return null;
  const paise = paiseFromRupeeInput(text);
  return paise === null ? "invalid" : paise;
}

const STATUS_LABEL: Record<AISLine["status"], string> = {
  not_reviewed: "Not reviewed",
  matched: "Agreed",
  amount_mismatch: "Differs",
  not_in_books: "Not in books",
  explained: "Explained",
};

function StatusBadge({ status }: { status: AISLine["status"] }) {
  const base = "inline-flex items-center gap-1 text-xs px-2 py-0.5 rounded-full font-medium";
  if (status === "matched")
    return <span className={`${base} bg-state-ready-surface text-state-ready`}><CheckCircle2 className="w-3 h-3" /> Agreed</span>;
  if (status === "explained")
    // Settled by the CA's recorded reason rather than by agreeing: `done`, kept for the record. Agreed is `ready`.
    return <span className={`${base} bg-state-done-surface text-state-done`}><CheckCircle2 className="w-3 h-3" /> Explained</span>;
  if (status === "not_in_books")
    return <span className={`${base} bg-state-problem-surface text-state-problem`}><AlertCircle className="w-3 h-3" /> Not in books</span>;
  if (status === "amount_mismatch")
    return <span className={`${base} bg-state-attention-surface text-state-attention`}><AlertTriangle className="w-3 h-3" /> Differs</span>;
  // Not a finding. It is the absence of one, and it reads that way.
  return <span className={`${base} bg-ps-muted text-ps-label`}><HelpCircle className="w-3 h-3" /> Not reviewed</span>;
}

const BLANK_MANUAL = { transaction_type: "Salary", payer: "", amount: "", tds: "" };

/** The review for one client: the firm page passes nothing and picks a client; a client's Tax and its Reports pass the
 *  client, and the picker and the page's own heading are not drawn. Every write asks `income_tax` `compute`, the
 *  permission its route asks, so inside Reports (ReadOnlyView) the screen is the statement and the review as recorded. */
export default function AisReview({ clientId: fixedClientId }: { clientId?: string }) {
  const { clients, clientId: pickedClientId, setClientId } = useClientPicker();
  const clientId = fixedClientId ?? pickedClientId;
  const mayCompute = usePermissions().can("income_tax", "compute");
  const years = useMemo(() => assessmentYearChoices(), []);
  const [assessmentYear, setAssessmentYear] = useState(years[1] ?? years[0] ?? "");

  const [statement, setStatement] = useState<AISStatement | null>(null);
  const [types, setTypes] = useState<string[]>([]);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const [books, setBooks] = useState<Record<string, string>>({});
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [showManual, setShowManual] = useState(false);
  const [manual, setManual] = useState(BLANK_MANUAL);
  const fileRef = useRef<HTMLInputElement>(null);

  const client = clients.find((c) => c.id === clientId);

  // sweep-income-tax-hub-04: preselect from ?client_id= when arriving from a
  // client's own workspace. This page already starts on "Select a client…"
  // otherwise (useClientPicker does not auto-select), and that stays
  // unchanged. Keyed on `clients` rather than run-once, since the list
  // arrives asynchronously after this effect would first run.
  useEffect(() => {
    if (fixedClientId || clients.length === 0) return;
    const presetId = new URLSearchParams(window.location.search).get("client_id");
    if (presetId && clients.some((c) => c.id === presetId)) setClientId(presetId);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [clients]);

  useEffect(() => {
    api.ais.meta()
      .then((r) => setTypes(r.data?.transaction_types ?? []))
      .catch(() => setTypes([]));
  }, []);

  /** Load the whole statement — lines, workings and summary in one call, so
   *  the table and the totals can never describe different data. */
  const load = useCallback(async () => {
    if (!clientId || !assessmentYear) { setStatement(null); return; }
    setLoading(true);
    setError(null);
    try {
      const res = await api.ais.statement(clientId, assessmentYear);
      setStatement(objectWithLists<AISStatement>(res.data, "uploads"));
      const nextBooks: Record<string, string> = {};
      const nextNotes: Record<string, string> = {};
      for (const line of res.data?.records ?? []) {
        nextBooks[line.id] = line.books_amount_paise === null
          ? "" : (line.books_amount_paise / 100).toFixed(2);
        nextNotes[line.id] = line.note ?? "";
      }
      setBooks(nextBooks);
      setNotes(nextNotes);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not load the statement.");
      setStatement(null);
    } finally {
      setLoading(false);
    }
  }, [clientId, assessmentYear]);

  useEffect(() => { void load(); }, [load]);

  // ── Upload ───────────────────────────────────────────────────────────────

  const handleFile = useCallback((file: File) => {
    if (!clientId) { setError("Pick the client this statement belongs to first."); return; }
    setError(null);
    setMessage(null);
    const reader = new FileReader();
    reader.onload = async (e) => {
      const raw = String(e.target?.result ?? "");
      setBusy(true);
      try {
        // The browser sends the TEXT. It does not parse it — there is one
        // parser, in domain/income_tax/ais.py, and it is the tested one.
        const res = await api.ais.upload({
          client_id: clientId, assessment_year: assessmentYear,
          raw, file_name: file.name,
        });
        setStatement(objectWithLists<AISStatement>(res.data, "uploads"));
        setMessage(`${res.data?.records?.length ?? 0} lines read from ${file.name}.`);
        await load();
      } catch (err) {
        setError(err instanceof Error ? err.message : "Could not read that file.");
      } finally {
        setBusy(false);
      }
    };
    reader.readAsText(file);
  }, [clientId, assessmentYear, load]);

  // ── One line's working ───────────────────────────────────────────────────

  async function saveWorking(line: AISLine, status?: string | null) {
    const parsed = booksInputToPaise(books[line.id] ?? "");
    if (parsed === "invalid") {
      setError("That is not a rupee amount. Type it like 125000 or 125000.50.");
      return;
    }
    setError(null);
    setBusy(true);
    try {
      await api.ais.saveWorking(line.id, {
        client_id: clientId,
        books_amount_paise: parsed,
        status: status ?? null,
        note: (notes[line.id] ?? "").trim() || null,
      });
      await load();
    } catch (e) {
      // The server's refusals name what to do next, so they are shown as
      // written rather than replaced with a generic message.
      setError(e instanceof Error ? e.message : "Could not save that.");
    } finally {
      setBusy(false);
    }
  }

  async function addManual() {
    if (!statement?.upload) return;
    const amount = paiseFromRupeeInput(manual.amount);
    const tds = manual.tds.trim() === "" ? 0 : paiseFromRupeeInput(manual.tds);
    if (amount === null || tds === null) {
      setError("Amount and TDS must be rupee amounts, like 125000 or 125000.50.");
      return;
    }
    setBusy(true);
    try {
      await api.ais.addRecord({
        client_id: clientId,
        upload_id: statement.upload.id,
        transaction_type: manual.transaction_type,
        payer: manual.payer.trim(),
        amount_paise: amount,
        tds_deducted_paise: tds,
      });
      setManual(BLANK_MANUAL);
      setError(null);
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not add that line.");
    } finally {
      setBusy(false);
    }
  }

  async function removeLine(line: AISLine) {
    setBusy(true);
    try {
      await api.ais.deleteRecord(line.id);
      setError(null);
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not remove that line.");
    } finally {
      setBusy(false);
    }
  }

  // ── Export ───────────────────────────────────────────────────────────────

  const exportRows = useMemo(() => (statement?.records ?? []).map((r) => ({
    Client: client?.client_name ?? "",
    "Assessment Year": assessmentYear,
    "Information category": r.information_label ?? "",
    Type: r.transaction_type,
    "Payer / Deductor": r.payer ?? "",
    Source: r.source === "json" ? "AIS (published)" : "Added by the firm",
    "AIS Amount (₹)": (r.amount_paise / 100).toFixed(2),
    "TDS Deducted (₹)": (r.tds_deducted_paise / 100).toFixed(2),
    // "Not reviewed" is written out as words, never as a zero: a zero in this
    // column is a claim about the books.
    "Amount in Books (₹)": r.books_amount_paise === null
      ? "Not reviewed" : (r.books_amount_paise / 100).toFixed(2),
    "Difference (₹)": r.books_amount_paise === null
      ? "" : ((r.amount_paise - r.books_amount_paise) / 100).toFixed(2),
    Status: STATUS_LABEL[r.status],
    Note: r.note ?? "",
  })), [statement, client, assessmentYear]);

  function exportCSV() {
    if (!exportRows.length) return;
    const header = Object.keys(exportRows[0]);
    // The byte-order mark used to be a LITERAL U+FEFF typed into the source,
    // invisible in every editor and one stray keystroke from being deleted
    // without anyone seeing. `downloadCsv` prepends it by escape.
    const csv = toCsvRows([
      header,
      ...exportRows.map((row) => header.map((h) => (row as Record<string, string>)[h])),
    ]);
    downloadCsv(
      `AIS_${client?.client_name ?? "Client"}_AY${assessmentYear}_${todayIstISO()}.csv`,
      csv);
  }

  async function exportXLSX() {
    if (!exportRows.length) return;
    let XLSX: typeof import("xlsx");
    try {
      XLSX = await import("xlsx");
    } catch {
      setError("Could not load the Excel writer. Check your connection and try again.");
      return;
    }
    // THE CSV AND THE WORKBOOK WANT DIFFERENT THINGS and `exportRows` is shared.
    // A CSV cell must be a bare string with no grouping and no ₹; a workbook
    // cell must be a NUMBER or `=SUM()` returns 0. So the money columns are
    // re-typed here, on the way into the sheet, and `exportRows` is left as the
    // CSV's. "Not reviewed" stays the word it is — a zero in that column would
    // be a claim about the books.
    const MONEY = ["AIS Amount (₹)", "TDS Deducted (₹)", "Amount in Books (₹)",
                   "Difference (₹)"];
    const sheetRows = exportRows.map((row) => {
      const out: Record<string, string | number | null> = { ...row };
      for (const h of MONEY) {
        const v = row[h as keyof typeof row];
        if (typeof v === "string" && /^-?\d+(\.\d+)?$/.test(v)) out[h] = Number(v);
      }
      return out;
    });
    const wb = buildWorkbook(XLSX, { rows: sheetRows, moneyColumns: MONEY,
                                     sheetName: "AIS review" });
    XLSX.writeFile(wb, `AIS_${client?.client_name ?? "Client"}_AY${assessmentYear}_${todayIstISO()}.xlsx`);
  }

  const summary = statement?.summary;
  const lines = statement?.records ?? [];

  const exports = lines.length > 0 ? (
    <div className="flex gap-2">
      <button onClick={exportCSV} className="flex items-center gap-2 px-4 py-2 bg-white border border-ps-border text-ps-body text-sm font-medium rounded-lg hover:bg-ps-bg transition-colors">
        <Download className="w-4 h-4" /> CSV
      </button>
      <button onClick={exportXLSX} className="flex items-center gap-2 px-4 py-2 bg-white border border-ps-border text-ps-body text-sm font-medium rounded-lg hover:bg-ps-bg transition-colors">
        <Download className="w-4 h-4" /> Excel
      </button>
    </div>
  ) : null;

  return (
    <div className={fixedClientId ? "space-y-6" : "p-4 sm:p-6 max-w-ps-data mx-auto space-y-6"}>
      {!fixedClientId && (
      <PageHeader
        back={{ href: "/income-tax", label: "Income Tax" }}
        title="AIS review"
        subtitle="Annual Information Statement — IT Act §285BB"
        actions={exports}
      />
      )}
      {fixedClientId && lines.length > 0 && <div className="flex justify-end">{exports}</div>}

      {/* Client and assessment year */}
      <div className={`bg-white rounded-xl border border-ps-border px-5 py-4 grid grid-cols-1 gap-4 shadow-sm ${fixedClientId ? "" : "md:grid-cols-2"}`}>
        {!fixedClientId && (
        <div>
          <label className="block text-xs font-medium text-ps-body mb-1.5">Client</label>
          <ClientLookup ariaLabel="Client"
            clients={clients}
            value={clientId}
            onChange={setClientId}
            placeholder="Select a client…"
          />
        </div>
        )}
        <div>
          <label className="block text-xs font-medium text-ps-body mb-1.5">
            Assessment year
          </label>
          <select aria-label="Assessment year"
            value={assessmentYear}
            onChange={(e) => setAssessmentYear(e.target.value)}
            className="w-full border border-ps-border rounded-lg px-3 py-2 text-sm text-ps-ink focus:outline-none focus:ring-2 focus:ring-brand"
          >
            {years.map((y) => <option key={y} value={y}>AY {y}</option>)}
          </select>
          {/* The two labels look identical, so the one being reviewed is
              spelled out rather than left to be inferred. */}
          <p className="text-xs text-ps-hint mt-1">
            Income of FY {financialYearForAy(assessmentYear) || "—"}
          </p>
        </div>
      </div>

      {error && <Callout tone="problem">{error}</Callout>}
      {message && !error && (
        <div className="bg-state-ready-surface border border-state-ready-border rounded-xl px-4 py-3 flex items-start gap-2">
          <CheckCircle2 className="w-4 h-4 text-state-ready shrink-0 mt-0.5" />
          <p className="text-xs text-state-ready">{message}</p>
        </div>
      )}

      {/* Upload */}
      {mayCompute && (
      <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
        <div className="px-5 py-4 border-b border-ps-border">
          <h2 className="text-sm font-semibold text-ps-ink">Step 1 — Upload the AIS JSON</h2>
          <p className="text-xs text-ps-hint mt-0.5">
            Download from <span className="font-mono">incometax.gov.in</span> → AIS → Download JSON
          </p>
        </div>
        <div className="px-5 py-6">
          <input aria-label="AIS JSON file to upload"
            ref={fileRef}
            type="file"
            accept=".json,application/json"
            className="hidden"
            onChange={(e) => {
              const file = e.target.files?.[0];
              if (file) handleFile(file);
              e.target.value = "";
            }}
          />
          <div
            onClick={() => { if (clientId) fileRef.current?.click(); }}
            onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => { e.preventDefault(); const f = e.dataTransfer.files[0]; if (f) handleFile(f); }}
            className={`border-2 border-dashed rounded-xl p-8 text-center transition-colors ${
              clientId ? "border-ps-border cursor-pointer hover:border-brand-light hover:bg-brand-surface/40"
                       : "border-ps-border cursor-not-allowed"}`}
          >
            <Upload className="w-8 h-8 text-ps-disabled mx-auto mb-3" />
            <p className="text-sm font-medium text-ps-label">
              {clientId ? "Click to upload or drag & drop the AIS JSON"
                        : "Pick a client first"}
            </p>
            <p className="text-xs text-ps-hint mt-1">
              The file is read on the server and kept against this client and year.
            </p>
          </div>
        </div>
      </div>
      )}

      {/* What the statement itself says */}
      {statement?.upload && (
        <div className="bg-white rounded-xl border border-ps-border px-5 py-4 space-y-3 shadow-sm">
          <div className="flex flex-wrap gap-x-8 gap-y-2 text-xs">
            <div>
              <span className="text-ps-hint">PAN on the statement</span>
              <p className="font-mono text-sm text-ps-ink">
                {statement.upload.pan ?? "—"}
              </p>
            </div>
            <div>
              <span className="text-ps-hint">Name on the statement</span>
              <p className="text-sm text-ps-ink">{statement.upload.taxpayer_name ?? "—"}</p>
            </div>
            <div>
              <span className="text-ps-hint">File</span>
              <p className="text-sm text-ps-ink">{statement.upload.file_name ?? "—"}</p>
            </div>
            <div>
              <span className="text-ps-hint">Lines</span>
              <p className="text-sm text-ps-ink">{statement.upload.record_count}</p>
            </div>
          </div>
          {statement.upload.problems?.length > 0 && (
            <div className="bg-state-attention-surface border border-state-attention-border rounded-lg px-4 py-3">
              <p className="text-xs font-semibold text-state-attention mb-1">
                This file did not read completely
              </p>
              <ul className="text-xs text-state-attention list-disc pl-4 space-y-0.5">
                {statement.upload.problems.map((p, i) => <li key={i}>{p}</li>)}
              </ul>
            </div>
          )}
          {statement.uploads.length > 1 && (
            <p className="text-xs text-ps-label">
              {statement.uploads.length} statements have been uploaded for AY {assessmentYear}.
              The most recent is shown; a line identical to one already worked on keeps its working.
            </p>
          )}
        </div>
      )}

      {/* The lines */}
      {lines.length > 0 && (
        <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
          <div className="px-5 py-4 border-b border-ps-border flex items-center justify-between">
            <div>
              <h2 className="text-sm font-semibold text-ps-ink">Step 2 — What the books carry</h2>
              <p className="text-xs text-ps-hint mt-0.5">
                Leave a line blank until it has been looked at. A blank is not a nil.
              </p>
            </div>
            <span className="text-xs text-ps-label font-medium">
              {lines.length} lines · AIS total {formatRupees(summary?.total_amount_paise ?? 0)}
            </span>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="bg-ps-bg text-xs text-ps-label font-medium uppercase tracking-wider">
                  <th className="px-5 py-2.5 text-left">Information category</th>
                  <th className="px-4 py-2.5 text-left">Payer / Deductor</th>
                  <th className="px-4 py-2.5 text-right">AIS amount</th>
                  <th className="px-4 py-2.5 text-right">TDS</th>
                  <th className="px-4 py-2.5 text-right">In the books</th>
                  <th className="px-4 py-2.5 text-right">Difference</th>
                  <th className="px-4 py-2.5 text-left">Status</th>
                  <th className="px-4 py-2.5 text-left">Note</th>
                  <th className="px-4 py-2.5"></th>
                </tr>
              </thead>
              <tbody className="divide-y divide-ps-border">
                {lines.map((line) => {
                  const diff = line.books_amount_paise === null
                    ? null : line.amount_paise - line.books_amount_paise;
                  return (
                    <tr key={line.id} className="hover:bg-ps-bg/50 transition-colors align-top">
                      <td className="px-5 py-3">
                        <p className="font-medium text-ps-ink text-xs">{line.transaction_type}</p>
                        <p className="text-2xs text-ps-hint max-w-xs truncate">
                          {line.information_label}
                        </p>
                        <span className={`mt-1 inline-block text-3xs px-1.5 py-0.5 rounded-full font-medium ${
                          line.source === "json" ? "bg-brand-surface text-brand"
                                                 : "bg-ps-muted text-ps-label"}`}>
                          {line.source === "json" ? "AIS (published)" : "Added by the firm"}
                        </span>
                      </td>
                      <td className="px-4 py-3 text-ps-label text-xs max-w-xs truncate">{line.payer}</td>
                      <td className="px-4 py-3 text-right text-ps-ink font-medium text-xs">
                        {formatRupees(line.amount_paise)}
                      </td>
                      <td className="px-4 py-3 text-right text-ps-label text-xs">
                        {line.tds_deducted_paise > 0
                          ? formatRupees(line.tds_deducted_paise)
                          : <span className="text-ps-disabled">—</span>}
                      </td>
                      <td className="px-4 py-3 text-right">
                        {!mayCompute ? (
                          <span className="text-xs text-ps-ink">{line.books_amount_paise === null ? <span className="text-ps-disabled">Not reviewed</span> : formatRupees(line.books_amount_paise)}</span>
                        ) : (
                        <input aria-label={`Books figure (₹) — ${line.transaction_type}, ${line.information_label}`}
                          type="text"
                          inputMode="decimal"
                          placeholder="Not reviewed"
                          value={books[line.id] ?? ""}
                          onChange={(e) => setBooks((p) => ({ ...p, [line.id]: e.target.value }))}
                          onBlur={() => { void saveWorking(line); }}
                          className="w-32 border border-ps-border rounded-lg px-2 py-1 text-xs text-ps-ink text-right focus:outline-none focus:ring-2 focus:ring-brand"
                        />
                        )}
                      </td>
                      <td className="px-4 py-3 text-right text-xs font-medium">
                        {diff === null ? <span className="text-ps-disabled">—</span>
                          : diff === 0 ? <span className="text-state-ready">₹0.00</span>
                          : <span className="text-state-attention">{formatRupees(diff)}</span>}
                      </td>
                      <td className="px-4 py-3 space-y-1">
                        <StatusBadge status={line.status} />
                        {mayCompute && (
                        <div>
                          <Button variant="plain" size="none"
                            onClick={() => { setBooks((p) => ({ ...p, [line.id]: "" })); return saveWorking(line, "not_in_books"); }}
                            disabled={busy}
                            className="text-3xs text-state-problem hover:underline disabled:opacity-40"
                          >
                            Mark not in books
                          </Button>
                          {line.status === "amount_mismatch" && (
                            <Button variant="plain" size="none"
                              onClick={() => { return saveWorking(line, "explained"); }}
                              disabled={busy}
                              className="ml-2 text-3xs text-link hover:underline disabled:opacity-40"
                            >
                              Explained
                            </Button>
                          )}
                        </div>
                        )}
                      </td>
                      <td className="px-4 py-3">
                        {!mayCompute ? (
                          <span className="text-xs text-ps-label">{line.note || <span className="text-ps-disabled">—</span>}</span>
                        ) : (
                        <input aria-label={`Why the difference is acceptable — ${line.transaction_type}, ${line.information_label}`}
                          type="text"
                          placeholder="Why the difference is acceptable"
                          value={notes[line.id] ?? ""}
                          onChange={(e) => setNotes((p) => ({ ...p, [line.id]: e.target.value }))}
                          onBlur={() => { void saveWorking(line); }}
                          className="w-44 border border-ps-border rounded-lg px-2 py-1 text-xs text-ps-ink focus:outline-none focus:ring-2 focus:ring-brand"
                        />
                        )}
                      </td>
                      <td className="px-4 py-3">
                        {mayCompute && line.source === "manual" && (
                          <Button variant="plain" size="none" spinner={false}
                            onClick={() => { return removeLine(line); }}
                            disabled={busy}
                            className="text-ps-disabled hover:text-state-problem transition-colors disabled:opacity-40"
                            aria-label="Remove this line"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </Button>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          {/* A line the file does not carry */}
          {mayCompute && (
          <div className="px-5 py-4 border-t border-ps-border">
            <button
              onClick={() => setShowManual((v) => !v)}
              className="inline-flex items-center gap-1.5 text-xs text-brand hover:text-brand-dark font-medium transition-colors"
            >
              <Plus className="w-3.5 h-3.5" /> {showManual ? "Hide" : "Add a line the statement does not carry"}
            </button>
            {showManual && (
              <div className="mt-3 grid grid-cols-2 md:grid-cols-5 gap-3 items-end max-sm:grid-cols-1">
                <div>
                  <label className="block text-xs font-medium text-ps-body mb-1.5">Type</label>
                  <select aria-label="Type"
                    value={manual.transaction_type}
                    onChange={(e) => setManual((p) => ({ ...p, transaction_type: e.target.value }))}
                    className="w-full border border-ps-border rounded-lg px-3 py-2 text-sm"
                  >
                    {types.map((t) => <option key={t} value={t}>{t}</option>)}
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-medium text-ps-body mb-1.5">Payer / Deductor</label>
                  <input aria-label="Payer / Deductor"
                    type="text"
                    value={manual.payer}
                    onChange={(e) => setManual((p) => ({ ...p, payer: e.target.value }))}
                    className="w-full border border-ps-border rounded-lg px-3 py-2 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-ps-body mb-1.5">Amount (₹)</label>
                  <input aria-label="Amount (₹)"
                    type="text"
                    inputMode="decimal"
                    value={manual.amount}
                    onChange={(e) => setManual((p) => ({ ...p, amount: e.target.value }))}
                    className="w-full border border-ps-border rounded-lg px-3 py-2 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-ps-body mb-1.5">TDS (₹)</label>
                  <input aria-label="TDS (₹)"
                    type="text"
                    inputMode="decimal"
                    value={manual.tds}
                    onChange={(e) => setManual((p) => ({ ...p, tds: e.target.value }))}
                    className="w-full border border-ps-border rounded-lg px-3 py-2 text-sm"
                  />
                </div>
                <Button variant="plain" size="none"
                  onClick={() => { return addManual(); }}
                  disabled={busy || !manual.payer.trim() || !manual.amount.trim()}
                  className="px-4 py-2 bg-gold text-brand-dark text-sm font-medium rounded-lg hover:bg-gold-hover disabled:opacity-40 transition-colors"
                >
                  Add
                </Button>
              </div>
            )}
          </div>
          )}
        </div>
      )}

      {/* What is open */}
      {summary && lines.length > 0 && (
        <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
          <div className="px-5 py-4 border-b border-ps-border">
            <h2 className="text-sm font-semibold text-ps-ink">Step 3 — What is still open</h2>
          </div>
          <div className="px-5 py-5 grid grid-cols-2 md:grid-cols-4 gap-4">
            <div className="bg-ps-bg rounded-xl p-4">
              <p className="text-xs text-ps-label font-medium uppercase tracking-wide mb-1">Total on the AIS</p>
              <p className="text-lg font-semibold text-ps-ink">{formatRupees(summary.total_amount_paise)}</p>
              <p className="text-2xs text-ps-hint mt-1">TDS {formatRupees(summary.total_tds_paise)}</p>
            </div>
            <div className="bg-ps-bg rounded-xl p-4">
              <p className="text-xs text-ps-label font-medium uppercase tracking-wide mb-1">Not yet reviewed</p>
              <p className="text-lg font-semibold text-ps-body">
                {summary.not_reviewed_count} of {summary.line_count}
              </p>
              <p className="text-2xs text-ps-hint mt-1">No conclusion is drawn about these.</p>
            </div>
            <div className="bg-state-problem-surface rounded-xl p-4">
              <p className="text-xs text-state-problem font-medium uppercase tracking-wide mb-1">Not in the books</p>
              <p className="text-lg font-semibold text-state-problem">{formatRupees(summary.not_in_books_paise)}</p>
            </div>
            <div className="bg-state-attention-surface rounded-xl p-4">
              <p className="text-xs text-state-attention font-medium uppercase tracking-wide mb-1">Books short by</p>
              <p className="text-lg font-semibold text-state-attention">{formatRupees(summary.shortfall_paise)}</p>
            </div>
          </div>

          {/* The refusal, printed. It is the server's sentence, not this
              screen's — the same words wherever the figure is asked for. */}
          <div className="px-5 pb-5">
            <div className="bg-brand-surface border border-brand-light rounded-xl px-4 py-3 flex items-start gap-2">
              <HelpCircle className="w-4 h-4 text-brand shrink-0 mt-0.5" />
              <p className="text-xs text-brand">{summary.tax_impact_refused}</p>
            </div>
          </div>

          {summary.not_reviewed_count > 0 && (
            <div className="px-5 pb-5">
              <div className="bg-ps-bg border border-ps-border rounded-xl px-4 py-3 text-xs text-ps-label">
                {summary.not_reviewed_count} line{summary.not_reviewed_count === 1 ? "" : "s"} still
                to look at. The two figures above cover only the lines already reviewed.
              </div>
            </div>
          )}
          {summary.not_reviewed_count === 0 && summary.open_paise === 0 && (
            <div className="px-5 pb-5">
              <div className="bg-state-ready-surface border border-state-ready-border rounded-xl px-4 py-3 flex items-start gap-3">
                <CheckCircle2 className="w-4 h-4 text-state-ready shrink-0 mt-0.5" />
                <p className="text-xs text-state-ready">
                  Every line on this statement has been reviewed and agrees with the books
                  or is explained. AIS is not the only source of income — this says nothing
                  about receipts no one reported.
                </p>
              </div>
            </div>
          )}
        </div>
      )}

      {!loading && lines.length === 0 && (
        <div className="bg-white rounded-xl border border-ps-border px-5 py-14 text-center space-y-3 shadow-sm">
          <FileText className="w-10 h-10 text-ps-disabled mx-auto" />
          <p className="text-sm font-medium text-ps-label">
            {clientId ? `No AIS uploaded for AY ${assessmentYear}` : "Pick a client to begin"}
          </p>
          <p className="text-xs text-ps-hint max-w-sm mx-auto">
            {mayCompute
              ? "Upload the AIS JSON downloaded from the income-tax portal. Everything read from it is kept against this client and year."
              : "Nothing has been uploaded for this client and year."}
          </p>
        </div>
      )}

      <div className="bg-brand-surface border border-brand-light rounded-xl px-5 py-3">
        <p className="text-xs text-brand">
          <span className="font-semibold">Note:</span> the statement and this review are kept
          on your firm&apos;s own database and can be re-opened later. Nothing is transmitted
          to the income-tax portal from here — where an AIS line itself is wrong, submit
          feedback on it at <span className="font-mono">incometax.gov.in</span>.
        </p>
      </div>
    </div>
  );
}
