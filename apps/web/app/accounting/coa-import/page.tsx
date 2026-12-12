"use client";

import { Button } from "@/components/ui/button";
import { useState, useRef, useEffect } from "react";
import Link from "next/link";
import { Upload, CheckCircle, AlertCircle, X, FileText } from "lucide-react";
import { PageHeader } from "@/components/ui/page-header";
import { api } from "@/lib/api";
import { forgetAccountLists } from "@/lib/data/accountLists";
import { browserFailureOf, failureSentence, PlainFailure } from "@/lib/api/failureSentence";
import { acceptedMappings, mappingProblem, type CaptionsPayload } from "@/lib/accounting/coaImportMapping";

type AccountType = "Asset" | "Liability" | "Equity" | "Revenue" | "Expense";
const VALID_TYPES = new Set<AccountType>(["Asset", "Liability", "Equity", "Revenue", "Expense"]);

interface ImportRow {
  account_code: string;
  account_name: string;
  account_type: AccountType;
  account_subtype: string;
  parent_group: string;
  sub_group: string;
  tax_category: string;
  schedule_iii_mapping: string;
}

interface ImportError { row: number; message: string; }
/** `inserted` is null when it is not known: the import got no answer, and a request that got no answer may have gone through (POST-A-414). */
interface ImportResult { inserted: number | null; attempted: number; skipped: number; errors: ImportError[]; }


function parseCSV(text: string): string[][] {
  return text.trim().split(/\r?\n/).map(line => {
    const cols: string[] = [];
    let cur = "";
    let inQ = false;
    for (let i = 0; i < line.length; i++) {
      const ch = line[i];
      if (ch === '"') { inQ = !inQ; }
      else if (ch === "," && !inQ) { cols.push(cur.trim()); cur = ""; }
      else { cur += ch; }
    }
    cols.push(cur.trim());
    return cols;
  });
}

// Normalise header names from Tally / Busy / Zoho / QuickBooks / generic
function normaliseHeader(h: string): string {
  const s = h.toLowerCase().replace(/[^a-z0-9]/g, "");
  if (s.includes("code") || s === "ledgerid") return "account_code";
  if (s.includes("name") || s === "ledgername" || s === "account") return "account_name";
  if (s.includes("type") || s === "accounttype" || s === "category") return "account_type";
  if (s.includes("subtype") || s === "subcategory" || s === "accountsubtype") return "account_subtype";
  if (s.includes("parentgroup") || s === "group" || s === "maingroup") return "parent_group";
  if (s.includes("subgroup") || s === "undergroup") return "sub_group";
  if (s.includes("tax") || s === "taxcategory" || s === "gsttax") return "tax_category";
  if (s.includes("schedule") || s.includes("s3") || s.includes("iii")) return "schedule_iii_mapping";
  return s;
}

function normaliseType(raw: string): AccountType | null {
  const s = raw.trim().toLowerCase();
  if (s.includes("asset")) return "Asset";
  if (s.includes("liabilit")) return "Liability";
  if (s.includes("equit") || s.includes("capital")) return "Equity";
  if (s.includes("reven") || s.includes("income") || s.includes("sales")) return "Revenue";
  if (s.includes("expens") || s.includes("cost")) return "Expense";
  const t = raw.trim() as AccountType;
  return VALID_TYPES.has(t) ? t : null;
}

export default function CoaImportPage() {
  const fileRef = useRef<HTMLInputElement>(null);
  const [fileName, setFileName] = useState<string | null>(null);
  const [preview, setPreview] = useState<ImportRow[]>([]);
  const [parseErrors, setParseErrors] = useState<ImportError[]>([]);
  const [importing, setImporting] = useState(false);
  const [result, setResult] = useState<ImportResult | null>(null);
  const [step, setStep] = useState<"upload" | "preview" | "done">("upload");
  // The Schedule III vocabulary the SERVER reads (the menu plus the older spellings), null until it arrives or if it cannot.
  const [accepted, setAccepted] = useState<ReadonlySet<string> | null>(null);

  useEffect(() => {
    let live = true;
    (async () => {
      try {
        const res = (await api.accounting.scheduleIiiCaptions()) as { success: boolean; data?: CaptionsPayload };
        if (live && res.success) setAccepted(acceptedMappings(res.data));
      } catch {
        // Left null: a row that names a mapping then says it could not be checked, which is the honest answer.
      }
    })();
    return () => { live = false; };
  }, []);

  function handleFile(file: File) {
    setFileName(file.name);
    setResult(null);
    setStep("upload");
    const reader = new FileReader();
    reader.onload = (e) => {
      const text = e.target?.result as string;
      const rows = parseCSV(text);
      if (rows.length < 2) { setParseErrors([{ row: 0, message: "File is empty or has only headers" }]); return; }

      const rawHeaders = rows[0].map(normaliseHeader);
      const errors: ImportError[] = [];
      const parsed: ImportRow[] = [];

      for (let i = 1; i < rows.length; i++) {
        const cols = rows[i];
        if (cols.every(c => !c)) continue; // skip blank rows
        const obj: Record<string, string> = {};
        rawHeaders.forEach((h, idx) => { obj[h] = cols[idx] ?? ""; });

        if (!obj.account_code?.trim()) { errors.push({ row: i + 1, message: "Missing account code" }); continue; }
        if (!obj.account_name?.trim()) { errors.push({ row: i + 1, message: `Row ${i + 1}: Missing account name` }); continue; }

        const type = normaliseType(obj.account_type ?? "");
        if (!type) { errors.push({ row: i + 1, message: `Row ${i + 1}: Invalid account type "${obj.account_type}"` }); continue; }

        // The database refuses a mapping the engine cannot read (migration 520), so name the row here instead of failing a batch.
        const problem = mappingProblem(i + 1, obj.schedule_iii_mapping?.trim() ?? "", accepted);
        if (problem) { errors.push({ row: i + 1, message: problem }); continue; }

        parsed.push({
          account_code: obj.account_code.trim(),
          account_name: obj.account_name.trim(),
          account_type: type,
          account_subtype: obj.account_subtype?.trim() ?? "",
          parent_group: obj.parent_group?.trim() ?? "",
          sub_group: obj.sub_group?.trim() ?? "",
          tax_category: obj.tax_category?.trim() ?? "",
          schedule_iii_mapping: obj.schedule_iii_mapping?.trim() ?? "",
        });
      }

      // Duplicate code check within file
      const codeSeen = new Map<string, number>();
      for (let i = 0; i < parsed.length; i++) {
        const code = parsed[i].account_code.toUpperCase();
        if (codeSeen.has(code)) {
          errors.push({ row: i + 2, message: `Duplicate account code "${code}" (also on row ${codeSeen.get(code)})` });
        } else {
          codeSeen.set(code, i + 2);
        }
      }

      setParseErrors(errors);
      setPreview(parsed);
      if (parsed.length > 0) setStep("preview");
    };
    reader.readAsText(file);
  }

  async function runImport() {
    if (!preview.length) return;
    setImporting(true);
    try {
      // THROUGH THE SERVER (POST-A-619, 12-12-2026, IST). This screen used to read the firm's chart and insert the new rows
      // itself over PostgREST, so rbac() and the person's own grid never ran. The server now reads every firm-level code
      // (paged, so a code past PostgREST's cut is still seen), skips and counts the ones already held, refuses a code given
      // twice before writing anything, and inserts the rest in ONE statement, so a refusal added nothing.
      const errors: ImportError[] = [];
      let inserted: number | null = 0;
      let attempted = 0;
      let skipped = 0;
      try {
        const sent = api.accounting.importAccounts(preview.map((r) => ({
          account_code: r.account_code,
          account_name: r.account_name,
          account_type: r.account_type,
          account_subtype: r.account_subtype || null,
          parent_group: r.parent_group || null,
          sub_group: r.sub_group || null,
          tax_category: r.tax_category || null,
          schedule_iii_mapping: r.schedule_iii_mapping || null,
        })));
        // A request with no answer may still have landed (POST-A-414), so the cached charts are forgotten either way.
        const res = await sent.finally(() => forgetAccountLists());
        inserted = res.data?.inserted ?? 0;
        attempted = res.data?.attempted ?? 0;
        skipped = res.data?.skipped ?? 0;
      } catch (err) {
        errors.push({ row: 0, message: failureSentence(err, "The chart was not imported.", "write") });
        // A request that got no answer may have gone through, so its count is not known (POST-A-414); a refusal added nothing.
        inserted = (err instanceof PlainFailure && err.kind === "no_answer") || browserFailureOf(err) === "no_answer" ? null : 0;
      }

      setResult({ inserted, attempted, skipped, errors });
      setStep("done");
    } catch (e) {
      setResult({ inserted: 0, attempted: 0, skipped: 0, errors: [{ row: 0, message: failureSentence(e, "Import failed", "write") }] });
      setStep("done");
    } finally {
      setImporting(false);
    }
  }

  return (
    <div className="p-4 sm:p-6 max-w-ps-data mx-auto space-y-5">
      <PageHeader
        back={{ href: "/accounting", label: "Accounting" }}
        title="Import Chart of Accounts"
        subtitle="Import from Tally, Busy, Zoho Books, QuickBooks or any Excel/CSV"
      />

      {/* Format guide */}
      <div className="bg-brand-surface border border-ps-border rounded-xl p-4 text-xs text-ps-body space-y-1">
        <p className="font-semibold">Expected columns (CSV/Excel):</p>
        <p className="font-mono text-3xs text-brand">account_code, account_name, account_type, account_subtype, parent_group, sub_group, tax_category, schedule_iii_mapping</p>
        <p className="mt-1">• <strong>account_type</strong> must be one of: Asset, Liability, Equity, Revenue, Expense</p>
        <p>• Tally exports (Ledger Name, Under, Account Type) are auto-detected</p>
        <p>• Duplicate codes are skipped — safe to re-import</p>
      </div>

      {/* Upload zone */}
      {step === "upload" && (
        <div
          onClick={() => fileRef.current?.click()}
          className="border-2 border-dashed border-ps-border-strong rounded-xl p-10 text-center cursor-pointer hover:border-brand hover:bg-brand-surface transition-colors"
        >
          <Upload size={28} className="mx-auto text-ps-hint mb-3" />
          <p className="text-sm font-medium text-ps-body">Click to upload CSV or Excel file</p>
          <p className="text-xs text-ps-hint mt-1">Supports .csv, .txt (Excel paste)</p>
          <input aria-label="Chart of accounts file to upload" ref={fileRef} type="file" accept=".csv,.txt,.tsv" className="hidden" onChange={e => { if (e.target.files?.[0]) handleFile(e.target.files[0]); }} />
        </div>
      )}

      {/* Parse errors */}
      {parseErrors.length > 0 && (
        <div className="bg-state-problem-surface border border-state-problem-border rounded-xl p-4 space-y-1">
          <p className="text-xs font-semibold text-state-problem">{parseErrors.length} validation error{parseErrors.length !== 1 ? "s" : ""} found</p>
          {parseErrors.slice(0, 10).map((e, i) => (
            <p key={i} className="text-xs text-state-problem">Row {e.row}: {e.message}</p>
          ))}
          {parseErrors.length > 10 && <p className="text-xs text-state-problem">…and {parseErrors.length - 10} more</p>}
        </div>
      )}

      {/* Preview */}
      {step === "preview" && preview.length > 0 && (
        <div className="space-y-3">
          <div className="flex items-center justify-between">
            <p className="text-sm font-medium text-ps-body">
              <FileText size={14} className="inline mr-1.5" />{fileName} — {preview.length} rows ready to import
            </p>
            <button onClick={() => { setStep("upload"); setPreview([]); setFileName(null); setParseErrors([]); }} className="text-xs text-ps-hint hover:text-ps-label flex items-center gap-1">
              <X size={12} /> Clear
            </button>
          </div>
          <div className="bg-white rounded-xl border border-ps-border overflow-hidden max-h-72 overflow-y-auto shadow-sm">
            <table className="w-full text-xs">
              <thead className="sticky top-0 bg-ps-bg">
                <tr className="text-3xs text-ps-label border-b border-ps-border">
                  <th className="px-4 py-2 text-left font-medium w-16">Code</th>
                  <th className="px-3 py-2 text-left font-medium">Name</th>
                  <th className="px-3 py-2 text-left font-medium">Type</th>
                  <th className="px-3 py-2 text-left font-medium">Group</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-ps-border">
                {preview.map((row, i) => (
                  <tr key={i} className="hover:bg-ps-bg">
                    <td className="px-4 py-2 font-mono text-3xs text-ps-hint">{row.account_code}</td>
                    <td className="px-3 py-2 font-medium text-ps-ink">{row.account_name}</td>
                    <td className="px-3 py-2 text-ps-label">{row.account_type}</td>
                    <td className="px-3 py-2 text-ps-label">{row.parent_group || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="flex gap-2">
            <button onClick={() => { setStep("upload"); setPreview([]); setFileName(null); }} className="text-sm text-ps-label border border-ps-border px-4 py-2 rounded-md hover:bg-ps-bg">
              Cancel
            </button>
            <Button variant="plain" size="none" spinner={false} onClick={runImport} disabled={importing} className="text-sm bg-gold text-brand-dark px-5 py-2 rounded-md hover:bg-gold-hover disabled:opacity-50">
              {importing ? "Importing…" : `Import ${preview.length} Accounts`}
            </Button>
          </div>
        </div>
      )}

      {/* Result */}
      {step === "done" && result && (
        <div className="space-y-4">
          <div className={`rounded-xl border p-5 ${result.errors.length === 0 ? "bg-state-ready-surface border-state-ready-border" : "bg-state-attention-surface border-state-attention-border"}`}>
            <div className="flex items-center gap-2 mb-3">
              {result.errors.length === 0
                ? <CheckCircle size={18} className="text-state-ready" />
                : <AlertCircle size={18} className="text-state-attention" />
              }
              <span className="text-sm font-semibold text-ps-body">
                {result.errors.length === 0 ? "Import Complete" : result.inserted === null ? "Import result not known" : "Import did not complete"}
              </span>
            </div>
            <div className="text-xs space-y-1 text-ps-label">
              {result.inserted === null
                ? <p>⚠ Whether the {result.attempted} account{result.attempted !== 1 ? "s were" : " was"} imported is not known. Open the chart of accounts to see before you import again: a second import would skip the codes that are already there.</p>
                : <p>✅ {result.inserted} account{result.inserted !== 1 ? "s" : ""} imported</p>}
              {result.skipped > 0 && <p>⏭ {result.skipped} skipped (duplicate codes already exist)</p>}
              {result.errors.length > 0 && <p>❌ {result.errors.length} error{result.errors.length !== 1 ? "s" : ""}</p>}
            </div>
          </div>
          {result.errors.length > 0 && (
            <div className="bg-state-problem-surface border border-state-problem-border rounded-xl p-4 space-y-1">
              {result.errors.map((e, i) => <p key={i} className="text-xs text-state-problem">{e.message}</p>)}
            </div>
          )}
          <div className="flex gap-2">
            <Link href="/accounting/account-groups" className="text-sm bg-gold text-brand-dark px-4 py-2 rounded-md hover:bg-gold-hover">
              View Chart of Accounts
            </Link>
            <button onClick={() => { setStep("upload"); setPreview([]); setFileName(null); setResult(null); setParseErrors([]); }} className="text-sm text-ps-label border border-ps-border px-4 py-2 rounded-md hover:bg-ps-bg">
              Import Another File
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
