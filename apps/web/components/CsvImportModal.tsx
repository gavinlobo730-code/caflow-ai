"use client";
import { FigureTile } from "@/components/ui/figure-tile";

/**
 * Generic CSV import modal with:
 * - Downloadable template
 * - File upload + parse
 * - Row-level validation
 * - Preview before import
 * - Bulk insert via callback
 */

import { useState, useRef, useEffect, useCallback, type ReactNode } from "react";
import { Download, Upload, AlertCircle, CheckCircle, Plus } from "lucide-react";
import { LogoIcon } from "@/components/LogoIcon";
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/modal";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { downloadCsv, toCsvRows } from "@/lib/export/csv";
import { sheetToCsvWithIsoDates } from "@/lib/spreadsheet/xlsxCsv";
import { parseCsv } from "@/lib/spreadsheet/parseCsv";
import { checkCounts, verdictsByRow, type CheckedRow, type ImportCheck } from "@/lib/spreadsheet/importCheck";
import { Callout } from "@/components/ui/callout";
import { LoadingRegion } from "@/components/ui/skeleton";
import { failureSentence } from "@/lib/api/failureSentence";
import {
  heldBackHeading, heldBackRows, templateInstructions, templateNote, templateSheetRows,
} from "@/lib/spreadsheet/importTemplate";

// THE SPREADSHEET LIBRARY IS NEVER IMPORTED AT THE TOP OF THIS FILE. SheetJS is
// 404 KB raw / ~135 KB gzip, and ten screens import this modal — the client
// list, client Sales and Purchases, Payroll, onboarding, /tds — so a static
// `import * as XLSX from "xlsx"` here put it in the FIRST LOAD of every one of
// them, for a file most visits never pick. It is fetched by `import("xlsx")`
// inside the two handlers that need it (the workbook template and reading a
// chosen .xlsx), which is also what `lib/export/xlsx.ts` and the accounting
// screen's exports already do. A CSV never touches it.
//
// It must be the NAMESPACE object, never `.default` — see
// scripts/a-dynamic-xlsx-import-has-no-default.test.ts — and the rule that no
// file under app/, components/ or lib/ imports it statically is
// scripts/the-spreadsheet-library-is-not-in-the-first-load.test.ts.
const XLSX_UNAVAILABLE =
  "Could not load the Excel reader. Check your connection and try again, or use a CSV file — it does not need it.";

export interface CsvColumn {
  key: string;          // CSV header name (must match template)
  label: string;        // display label
  required: boolean;
  hint?: string;        // shown in template header row comment
}

export interface ImportRow {
  [key: string]: string;
}

export interface ParsedRow {
  index: number;
  data: ImportRow;
  errors: string[];     // field-level validation errors
}

/** Outcome of a bulk import. `imported` = new records created. `skipped` /
 *  `skippedDetail` are optional: importers with duplicate detection (e.g.
 *  customers) report records that already existed and were intentionally not
 *  re-created, so the summary never looks like a silent failure. */
export interface ImportResult {
  imported: number;
  errors: string[];
  skipped?: number;
  skippedDetail?: string[];
  /** Things the import did that the person should read but that are not errors, such as a rate worked back from a price
   *  including GST that no rate reaches exactly (POST-A-587). */
  notes?: string[];
}

/**
 * Optional "resolve missing references" step (Sales Invoice Import
 * Alignment): before Preview, surface every DISTINCT value in `column`
 * across the parsed file that doesn't yet exist (per `isKnown`), grouped
 * under `label`, each with a "+ Add" action that opens the SAME creation
 * dialog the app uses everywhere else (ProductServiceFormModal,
 * CustomerFormModal — one creation workflow, not a separate import-only
 * path). Nothing is imported during this step; it only lets the CA create
 * missing master data up front instead of discovering it row-by-row in
 * Preview's error list (which remains the backstop for anything left
 * unresolved — this step is a courtesy staging area, not a hard gate).
 */
export interface ReferenceResolver {
  /** Row column (matches a CsvColumn.key, case-insensitive) naming this entity. */
  column: string;
  /** Group heading, e.g. "Customers", "Products & Services". */
  label: string;
  /** True when `name` already exists — no action needed. Re-evaluated on
   * every render, so it should close over the caller's live entity list
   * (e.g. `customers.some(c => c.name === name)`) rather than a snapshot —
   * that's what makes a newly-created entity disappear from "missing"
   * immediately, without CsvImportModal tracking resolution itself. */
  isKnown: (name: string) => boolean;
  /** Renders the creation dialog seeded with `name`. Call `onDone()` when it
   * closes, whether saved or cancelled — wire BOTH the dialog's onSaved and
   * onClose/onCancel to it. A save should update whatever `isKnown` closes
   * over; CsvImportModal never inspects the created record itself. */
  renderCreate: (name: string, onDone: () => void) => React.ReactNode;
}

/** What the modal knows about the rows it hands over, beside the rows. */
export interface ImportMeta {
  /** For each row passed, the number the preview showed beside it. The modal
   *  hands over only the rows that passed ITS checks, so a row's position in
   *  the array is not its number in the file — an importer that reports a
   *  problem "on row 3" has to be able to say the row the person can find. */
  rowNumbers: number[];
}

interface Props {
  title: string;
  columns: CsvColumn[];
  templateFilename: string;
  onImport: (rows: ImportRow[], meta?: ImportMeta) => Promise<ImportResult>;
  /** Ask the server about the rows without writing anything, when the preview opens (POST-B-300; `lib/spreadsheet/importCheck`). */
  onCheck?: (rows: ImportRow[], meta?: ImportMeta) => Promise<ImportCheck>;
  onClose: () => void;
  /** Optional extra validation per row, returns error strings */
  validateRow?: (row: ImportRow) => string[];
  /** Optional "resolve missing references" step — see ReferenceResolver. */
  resolvers?: ReferenceResolver[];
  /** The heading over the "already there" list in the done step. The default
   *  speaks of a customer list because that is the importer that wrote it; an
   *  importer of something else says what it skipped. */
  skippedHeading?: string;
  /** A choice the importer offers before the file is read, drawn in the upload step (POST-A-587: whether the file's rates
   *  include GST). The importer keeps the value; this only places it. */
  uploadOptions?: ReactNode;
  /** For a file that is one thing and not a list of them (a loan's schedule): the sentence shown where a row cannot be read, and then nothing is imported. */
  everyRowOrNone?: string;
}

/** Distinct, non-blank values per resolver's column that fail isKnown, in
 * first-seen order. Recomputed on every call (cheap for typical import
 * sizes) so it reflects entities created during the resolve step. */
function computeMissing(
  rows: ParsedRow[], resolvers: ReferenceResolver[],
): { resolver: ReferenceResolver; missing: string[] }[] {
  return resolvers
    .map((resolver) => {
      const seen = new Set<string>();
      const missing: string[] = [];
      for (const row of rows) {
        const name = (row.data[resolver.column.toLowerCase()] ?? "").trim();
        if (!name || seen.has(name)) continue;
        seen.add(name);
        if (!resolver.isKnown(name)) missing.push(name);
      }
      return { resolver, missing };
    })
    .filter((g) => g.missing.length > 0);
}

/** What is said beside a row that passed the dialog's own checks: the server's word where it was asked, and "OK" only where it was not. */
function RowSays({ verdict, asking }: { verdict: CheckedRow | undefined; asking: boolean }) {
  if (asking) return <span className="text-ps-hint" aria-hidden="true">…</span>;      // said once, above the table
  if (!verdict) return <span className="text-state-ready">✓ OK</span>;
  if (verdict.verdict === "refused") return <span className="block min-w-[14rem] text-state-problem">⚠ {verdict.says}</span>;
  if (verdict.verdict === "there") return <span className="text-ps-label">{verdict.says}</span>;
  return <span className="text-state-ready">✓ Will be added{verdict.says && <span className="block min-w-[14rem] text-ps-label">{verdict.says}</span>}</span>;
}

export default function CsvImportModal({ title, columns, templateFilename, onImport, onCheck, onClose, validateRow, resolvers, skippedHeading, uploadOptions, everyRowOrNone }: Props) {
  const [step, setStep] = useState<"upload" | "resolve" | "preview" | "importing" | "done">("upload");
  const { flight } = useSingleFlight();
  const [rows, setRows] = useState<ParsedRow[]>([]);
  const [result, setResult] = useState<ImportResult | null>(null);
  const [fileError, setFileError] = useState<string | null>(null);
  const [resolveTarget, setResolveTarget] = useState<{ resolver: ReferenceResolver; name: string } | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const [asked, setAsked] = useState<{ check: ImportCheck | null; problem: string | null; asking: boolean }>({ check: null, problem: null, asking: false });
  const latestCheck = useRef(0);
  const onCheckRef = useRef(onCheck);
  onCheckRef.current = onCheck;

  const askTheServer = useCallback(async (parsed: ParsedRow[]) => {
    const good = parsed.filter((r) => r.errors.length === 0);
    if (!onCheckRef.current || good.length === 0) return;
    const run = ++latestCheck.current;
    setAsked({ check: null, problem: null, asking: true });
    try {
      const check = await onCheckRef.current(good.map((r) => r.data), { rowNumbers: good.map((r) => r.index) });
      if (run === latestCheck.current) setAsked({ check, problem: null, asking: false });
    } catch (e) {
      if (run === latestCheck.current) setAsked({ check: null, problem: failureSentence(e, "The server could not be asked about these rows.", "read"), asking: false });
    }
  }, []);
  // Asked each time the preview opens: after a different file, and after the missing customers of this one were added.
  useEffect(() => {
    if (step === "preview") void askTheServer(rows);
    else latestCheck.current++;
  }, [step, rows, askTheServer]);

  // Escape closes the dialog, matching every other modal shell
  // (components/ui/modal.tsx, drawer.tsx, confirm-dialog.tsx) — except while
  // the import itself is in flight, the same guard the Cancel/X controls
  // don't need because they stay visible but this needs to state explicitly.
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape" && step !== "importing") onClose();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose, step]);

  function downloadCsvTemplate() {
    // A plain CSV the user can open in Excel / Google Sheets / Tally export tools.
    // Row 1 = headers, row 2 = a commented hint line (starts with #, skipped on parse).
    // The header row goes through the one writer. The `#` hint line is
    // deliberately ONE field separated by " | " — it is a note to the reader,
    // not data — so it is appended as text rather than escaped into cells.
    const csv = `${toCsvRows([columns.map(c => c.key)])}\n${templateNote(columns)}\n`;
    downloadCsv(
      templateFilename.endsWith(".csv")
        ? templateFilename
        : templateFilename.replace(/\.(xlsx|xls)$/, "") + ".csv",
      csv);
  }

  async function downloadTemplate() {
    // Fetched now, on the click, rather than at import time — see the note at
    // the top of this file. A failed fetch (offline, a stale deploy) says so and
    // points at the CSV template beside it; the button must not just do nothing.
    let XLSX: typeof import("xlsx");
    try {
      XLSX = await import("xlsx");
    } catch {
      setFileError(XLSX_UNAVAILABLE);
      return;
    }
    setFileError(null);

    // Row 1 = the headers, row 2 = ONE note cell that starts with "# " (the same
    // note the CSV template carries, skipped on upload), data from row 3. It used
    // to be a row of hints and a copy of it as an "example", neither marked, so
    // the template as downloaded reported two valid rows (lib/spreadsheet/
    // importTemplate.ts).
    const ws = XLSX.utils.aoa_to_sheet(templateSheetRows(columns));

    // Style header row bold + blue fill using column widths
    ws["!cols"] = columns.map(() => ({ wch: 22 }));

    // Required columns' headers in red, optional ones in blue
    columns.forEach((col, i) => {
      const cell = ws[XLSX.utils.encode_cell({ r: 0, c: i })];
      if (cell) {
        cell.s = {
          font: { bold: true, color: { rgb: col.required ? "C00000" : "1F3864" } },
          fill: { fgColor: { rgb: col.required ? "FFE6E6" : "DCE6F1" } },
        };
      }
    });

    const wb = XLSX.utils.book_new();
    XLSX.utils.book_append_sheet(wb, ws, "Template");

    // Add an Instructions sheet
    const instructions = templateInstructions(columns);
    const wsInfo = XLSX.utils.aoa_to_sheet(instructions);
    wsInfo["!cols"] = [{ wch: 28 }, { wch: 12 }, { wch: 50 }];
    XLSX.utils.book_append_sheet(wb, wsInfo, "Instructions");

    XLSX.writeFile(wb, templateFilename.replace(".csv", ".xlsx"));
  }

  function processText(text: string) {
    let parsed = parseCsv(text, columns);
    // Run custom validation if provided
    if (validateRow) {
      parsed = parsed.map(r => ({
        ...r,
        errors: [...r.errors, ...validateRow(r.data)],
      }));
    }
    if (parsed.length === 0) {
      setFileError("No data rows found. Make sure your file has at least one data row after the header.");
      return;
    }
    setRows(parsed);
    const hasMissing = resolvers && computeMissing(parsed, resolvers).length > 0;
    setStep(hasMissing ? "resolve" : "preview");
  }

  function handleFile(file: File) {
    setFileError(null);
    const name = file.name.toLowerCase();
    const isCsv = name.endsWith(".csv");
    const isXlsx = name.endsWith(".xlsx") || name.endsWith(".xls");
    if (!isCsv && !isXlsx) {
      setFileError("Please upload a .csv, .xlsx or .xls file");
      return;
    }
    const reader = new FileReader();
    reader.onload = async (e) => {
      try {
        if (isXlsx) {
          // The library is fetched only now that somebody has actually chosen
          // a workbook. Its own failure is reported as itself: "could not read
          // the file" would send the CA to re-save a perfectly good workbook
          // when the truth is that the reader never arrived.
          let XLSX: typeof import("xlsx");
          try {
            XLSX = await import("xlsx");
          } catch {
            setFileError(XLSX_UNAVAILABLE);
            return;
          }
          // Parse the first sheet of the workbook into CSV text, then reuse the
          // same CSV pipeline so validation/preview behave identically.
          //
          // `cellNF` makes each cell carry its number format, which is how a
          // DATE cell (a serial number in Excel) is told from a number. The
          // sheet is turned into text by `sheetToCsvWithIsoDates` and not by
          // `sheet_to_csv` directly: that prints a date cell's display text,
          // `3/15/25` for Excel's own default short date, which every importer
          // refuses for its two-digit year. See lib/spreadsheet/xlsxCsv.ts.
          const data = new Uint8Array(e.target?.result as ArrayBuffer);
          const wb = XLSX.read(data, { type: "array", cellNF: true });
          const firstSheet = wb.Sheets[wb.SheetNames[0]];
          if (!firstSheet) { setFileError("The workbook has no sheets."); return; }
          const text = sheetToCsvWithIsoDates(XLSX, wb, firstSheet);
          processText(text);
        } else {
          processText(e.target?.result as string);
        }
      } catch {
        setFileError("Could not read the file. Make sure it is a valid CSV or Excel file.");
      }
    };
    if (isXlsx) reader.readAsArrayBuffer(file);
    else reader.readAsText(file);
  }

  async function handleImport() {
    const valid = rows.filter(r => r.errors.length === 0);
    const validRows = valid.map(r => r.data);
    if (validRows.length === 0) return;
    setStep("importing");
    try {
      const res = await onImport(validRows, { rowNumbers: valid.map(r => r.index) });
      setResult(res);
    } catch (e) {
      // A thrown network/timeout/server error must still land the modal on
      // "done" with a visible message — otherwise it's stuck showing the
      // spinner forever with no way to tell whether the import actually
      // went through server-side (large batches can finish on the backend
      // well after the frontend's own request timeout gives up on them).
      setResult({
        imported: 0,
        errors: [e instanceof Error ? e.message : "Import failed. Check the list before retrying — some rows may have already been created."],
      });
    }
    setStep("done");
  }

  const validCount = rows.filter(r => r.errors.length === 0).length;
  const errorCount = rows.filter(r => r.errors.length > 0).length;
  const verdicts = asked.check ? verdictsByRow(asked.check) : null;
  const counts = verdicts ? checkCounts(rows.filter(r => r.errors.length === 0).map(r => r.index), verdicts) : null;
  // What the button will add: every row that passed the dialog's own checks until the server has answered, then those it would take.
  const refusedWhole = everyRowOrNone !== undefined && errorCount > 0;
  const willAdd = counts ? counts.new + counts.unanswered : validCount;

  return (
    <>
    {/* The shared dialog (POST-A-130): named, modal, Tab kept inside, focus given back.
        HELD WHILE IMPORTING (found while converting it). Its × and its Cancel were live while the rows were being imported, so the dialog
        could be closed with the import still out: the rows go on being created on the server and the person never learns how many
        landed or which were refused, which is the one thing its last step exists to say. Escape, a click beside it, the × and Cancel
        are all held until the answer is on the screen. A read (parsing the file, the preview) writes nothing and can be abandoned. */}
    <Modal title={title} maxWidthClass="max-w-3xl" onClose={() => { if (step !== "importing") onClose(); }}
      footer={<>
        <button onClick={onClose} disabled={step === "importing"} className="mr-auto text-sm text-ps-label hover:text-ps-body disabled:opacity-50">
          {step === "done" ? "Close" : "Cancel"}
        </button>
        {step === "resolve" && (
          <button
            onClick={() => setStep("preview")}
            className="px-5 py-2 bg-gold text-brand-dark text-sm font-medium rounded-lg hover:bg-gold-hover"
          >
            Continue to preview
          </button>
        )}
        {step === "preview" && willAdd > 0 && !refusedWhole && (
          // A second click in the same moment as the first is ignored: `handleImport` moves to "importing" only after the call has started, so
          // without the flight two clicks in one tick started two imports of the same file (POST-A-390). The flight is held until the import settles.
          <Button
            variant="plain"
            size="none"
            flight={flight}
            onClick={handleImport}
            disabled={asked.asking}
            className="px-5 py-2 bg-gold text-brand-dark text-sm font-medium rounded-lg hover:bg-gold-hover disabled:opacity-50"
          >
            {asked.asking ? "Checking with the server…" : `Import ${willAdd} row${willAdd !== 1 ? "s" : ""}`}
          </Button>
        )}
      </>}>
        <div className="space-y-4">

          {/* Step 1 — Upload */}
          {step === "upload" && (
            <div className="space-y-4">
              {uploadOptions}
              {/* Template download */}
              <div className="bg-brand-surface border border-brand-light rounded-xl p-4 flex items-start gap-3">
                <Download className="w-4 h-4 text-brand shrink-0 mt-0.5" />
                <div className="flex-1">
                  <p className="text-sm font-medium text-ps-ink">Step 1 — Download the template</p>
                  <p className="text-xs text-ps-body mt-0.5">Fill in your data, then upload it back as CSV or Excel. Required fields are marked.</p>
                  <div className="mt-2 flex flex-wrap gap-2">
                    <button
                      onClick={downloadTemplate}
                      className="text-xs px-3 py-1.5 bg-gold text-brand-dark rounded-lg hover:bg-gold-hover font-medium"
                    >
                      Download Excel (.xlsx)
                    </button>
                    <button
                      onClick={downloadCsvTemplate}
                      className="text-xs px-3 py-1.5 bg-white text-brand border border-brand-light rounded-lg hover:bg-brand-surface font-medium"
                    >
                      Download CSV (.csv)
                    </button>
                  </div>
                </div>
              </div>

              {/* Template column reference */}
              <div className="bg-ps-bg rounded-xl border border-ps-border overflow-hidden">
                <div className="px-4 py-2 border-b border-ps-border">
                  <p className="text-xs font-semibold text-ps-label uppercase tracking-wide">Template Columns</p>
                </div>
                <table className="w-full text-xs">
                  <thead>
                    <tr className="border-b border-ps-border bg-ps-bg">
                      <th className="px-4 py-2 text-left font-medium text-ps-label">Column</th>
                      <th className="px-4 py-2 text-left font-medium text-ps-label">Required</th>
                      <th className="px-4 py-2 text-left font-medium text-ps-label">Notes</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-ps-border">
                    {columns.map(col => (
                      <tr key={col.key}>
                        <td className="px-4 py-2 font-mono text-ps-ink">{col.key}</td>
                        <td className="px-4 py-2">
                          {col.required
                            ? <span className="text-state-problem font-medium">Required</span>
                            : <span className="text-ps-hint">Optional</span>}
                        </td>
                        <td className="px-4 py-2 text-ps-label">{col.hint ?? col.label}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              {/* Upload area */}
              <div>
                <p className="text-sm font-medium text-ps-body mb-2">Step 2 — Upload your filled file</p>
                <div
                  onClick={() => fileRef.current?.click()}
                  onDragOver={e => e.preventDefault()}
                  onDrop={e => { e.preventDefault(); const f = e.dataTransfer.files[0]; if (f) handleFile(f); }}
                  className="border-2 border-dashed border-ps-border rounded-xl p-8 text-center cursor-pointer hover:border-brand-light hover:bg-brand-surface transition-colors"
                >
                  <Upload className="w-8 h-8 text-ps-disabled mx-auto mb-2" />
                  <p className="text-sm text-ps-label">Click to browse or drag & drop your file</p>
                  <p className="text-xs text-ps-hint mt-1">CSV (.csv) and Excel (.xlsx, .xls) files are supported</p>
                </div>
                <input aria-label="CSV or Excel file to import" ref={fileRef} type="file" accept=".csv,.xlsx,.xls" className="hidden"
                  onChange={e => { const f = e.target.files?.[0]; if (f) handleFile(f); }} />
                {fileError && (
                  <p className="text-xs text-state-problem mt-2 flex items-center gap-1">
                    <AlertCircle className="w-3 h-3" /> {fileError}
                  </p>
                )}
              </div>
            </div>
          )}

          {/* Resolve — missing customers / products / etc. found in the file */}
          {step === "resolve" && resolvers && (() => {
            const groups = computeMissing(rows, resolvers);
            return (
              <div className="space-y-4">
                <div className="bg-state-attention-surface border border-state-attention-border rounded-xl p-4">
                  <p className="text-sm font-medium text-state-attention">Some rows reference records that don&apos;t exist yet</p>
                  <p className="text-xs text-state-attention mt-0.5">
                    Add them now, or continue — rows referencing anything still unresolved will be skipped and listed in the import report.
                  </p>
                </div>
                {groups.map(({ resolver, missing }) => (
                  <div key={resolver.label} className="rounded-xl border border-ps-border overflow-hidden">
                    <div className="px-4 py-2 border-b border-ps-border bg-ps-bg">
                      <p className="text-xs font-semibold text-ps-label uppercase tracking-wide">
                        {resolver.label} ({missing.length} missing)
                      </p>
                    </div>
                    <ul className="divide-y divide-ps-border">
                      {missing.map((name) => (
                        <li key={name} className="flex items-center justify-between gap-3 px-4 py-2">
                          <span className="text-xs text-ps-body truncate">{name}</span>
                          <button
                            onClick={() => setResolveTarget({ resolver, name })}
                            className="flex-shrink-0 flex items-center gap-1 text-xs font-medium text-link hover:text-link-hover"
                          >
                            <Plus className="w-3 h-3" /> Add
                          </button>
                        </li>
                      ))}
                    </ul>
                  </div>
                ))}
              </div>
            );
          })()}

          {/* Step 2 — Preview */}
          {step === "preview" && (
            <div className="space-y-4">
              {/* Summary bar */}
              <div className="flex flex-wrap items-center gap-x-4 gap-y-1 bg-ps-bg rounded-xl px-4 py-3">
                <div className="flex items-center gap-1.5 text-sm text-state-ready">
                  <CheckCircle className="w-4 h-4" />
                  {counts ? <span><strong>{counts.new}</strong> to be added</span> : <span><strong>{validCount}</strong> valid row{validCount !== 1 ? "s" : ""}</span>}
                </div>
                {counts && counts.there > 0 && <span className="text-sm text-ps-label"><strong>{counts.there}</strong> already there</span>}
                {counts && counts.refused > 0 && (
                  <div className="flex items-center gap-1.5 text-sm text-state-problem"><AlertCircle className="w-4 h-4" />
                    <span><strong>{counts.refused}</strong> the server would refuse</span></div>
                )}
                {errorCount > 0 && (
                  <div className="flex items-center gap-1.5 text-sm text-state-problem">
                    <AlertCircle className="w-4 h-4" />
                    <span><strong>{errorCount}</strong> row{errorCount !== 1 ? "s" : ""} with errors{refusedWhole ? "" : " (will be skipped)"}</span>
                  </div>
                )}
              </div>

              {refusedWhole && <Callout tone="problem">{everyRowOrNone}</Callout>}
              {asked.asking && (
                <LoadingRegion label="Checking these rows with the server"><p className="text-xs text-ps-label">Checking these rows with the server. Nothing is written.</p></LoadingRegion>
              )}
              {asked.problem && (
                <Callout tone="attention" title="These rows have not been checked with the server">
                  {asked.problem} You can still import: the server judges every row again, adds the good ones and names the rest.{" "}
                  <button type="button" onClick={() => { void askTheServer(rows); }} className="underline">Check again</button>
                </Callout>
              )}
              {counts && counts.new + counts.unanswered === 0 && <p className="text-sm text-ps-body">Nothing in this file would be added.</p>}
              {asked.check?.notes && asked.check.notes.length > 0 && (
                <Callout tone="note" title="What it would leave to look at">
                  <ul className="max-h-32 space-y-1 overflow-y-auto">{asked.check.notes.map((n, i) => <li key={i}>{n}</li>)}</ul>
                </Callout>
              )}

              {/* Preview table */}
              <div className="overflow-x-auto rounded-xl border border-ps-border">
                <table className="w-full text-xs">
                  <thead>
                    <tr className="bg-ps-bg border-b border-ps-border">
                      <th className="px-3 py-2 text-left text-ps-label">#</th>
                      {columns.map(c => (
                        <th key={c.key} className="px-3 py-2 text-left text-ps-label">{c.label}</th>
                      ))}
                      <th className="px-3 py-2 text-left text-ps-label">Status</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-ps-border">
                    {rows.map(row => (
                      <tr key={row.index} className={row.errors.length > 0 ? "bg-state-problem-surface" : ""}>
                        <td className="px-3 py-2 text-ps-hint tabular-nums">{row.index}</td>
                        {columns.map(c => (
                          <td key={c.key} className="px-3 py-2 text-ps-body max-w-[120px] truncate" title={row.data[c.key.toLowerCase()]}>
                            {row.data[c.key.toLowerCase()] || <span className="text-ps-hint">—</span>}
                          </td>
                        ))}
                        <td className="px-3 py-2">
                          {row.errors.length > 0
                            ? <span className="text-state-problem" title={row.errors.join("; ")}>⚠ {row.errors[0]}</span>
                            : <RowSays verdict={verdicts?.get(row.index)} asking={asked.asking} />
                          }
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <button
                onClick={() => { setRows([]); setStep("upload"); }}
                className="text-xs text-ps-label hover:text-ps-body underline"
              >
                ← Upload a different file
              </button>
            </div>
          )}

          {/* Step 3 — Importing */}
          {step === "importing" && (
            <div className="py-16 text-center space-y-3">
              <div className="mx-auto w-fit">
                <LogoIcon size="lg" spin />
              </div>
              <p className="text-sm text-ps-label">Importing {willAdd} row{willAdd !== 1 ? "s" : ""}…</p>
            </div>
          )}

          {/* Step 4 — Done */}
          {step === "done" && result && (
            <div className="py-8 space-y-4">
              <div className="text-center">
                <CheckCircle className="w-12 h-12 text-state-ready mx-auto mb-3" />
                <p className="text-lg font-semibold text-ps-ink">
                  {result.imported} new {result.imported === 1 ? "record" : "records"} imported
                </p>
                <p className="text-xs text-ps-hint mt-1">Import complete</p>
              </div>

              {/* Summary breakdown — New / Existing (skipped) / Failed */}
              <div className="grid grid-cols-3 gap-2">
                <FigureTile label="New" value={result.imported} tone="ready" className="p-3" />
                <FigureTile label="Already existed" value={result.skipped ?? 0} tone="attention" className="p-3" />
                <FigureTile label="Failed" value={result.errors.length} tone="problem" className="p-3" />
              </div>

              {(() => {
                // Rows the PREVIEW flagged never left the browser, so they are in
                // none of the three tiles above. Said here, not left for the CA to
                // find by counting.
                const held = heldBackRows(rows);
                if (held.count === 0) return null;
                return (
                  <div className="bg-ps-bg border border-ps-border rounded-xl px-4 py-3 space-y-1 max-h-40 overflow-y-auto">
                    <p className="text-xs font-semibold text-ps-label mb-1">{heldBackHeading(held.count)}</p>
                    {held.lines.map((l, i) => (
                      <p key={i} className="text-xs text-ps-label">{l}</p>
                    ))}
                    {held.more > 0 && (
                      <p className="text-xs text-ps-hint">…and {held.more} more.</p>
                    )}
                  </div>
                );
              })()}

              {result.skippedDetail && result.skippedDetail.length > 0 && (
                <div className="bg-state-attention-surface border border-state-attention-border rounded-xl px-4 py-3 space-y-1 max-h-40 overflow-y-auto">
                  <p className="text-xs font-semibold text-state-attention mb-1">
                    {skippedHeading ?? "Skipped (already in your customer list — no duplicates created):"}
                  </p>
                  {result.skippedDetail.map((s, i) => (
                    <p key={i} className="text-xs text-state-attention">{s}</p>
                  ))}
                </div>
              )}

              {result.notes && result.notes.length > 0 && (
                <div className="bg-ps-bg border border-ps-border rounded-xl px-4 py-3 space-y-1 max-h-40 overflow-y-auto" data-import-notes="">
                  <p className="text-xs font-semibold text-ps-body mb-1">Worth checking:</p>
                  {result.notes.map((n, i) => (
                    <p key={i} className="text-xs text-ps-body">{n}</p>
                  ))}
                </div>
              )}

              {result.errors.length > 0 && (
                <div className="bg-state-problem-surface border border-state-problem-border rounded-xl px-4 py-3 space-y-1 max-h-40 overflow-y-auto">
                  {result.errors.map((e, i) => (
                    <p key={i} className="text-xs text-state-problem">{e}</p>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>

    </Modal>
    {resolveTarget && resolveTarget.resolver.renderCreate(resolveTarget.name, () => setResolveTarget(null))}
    </>
  );
}
