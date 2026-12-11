"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { SlidersHorizontal } from "lucide-react";
import { api, type DocumentRegister, type DocumentRegisterRow } from "@/lib/api";
import { arrayOrEmpty, objectOrNull } from "@/lib/api/shape";
import { formatPaise } from "@/lib/money/format";
import { formatMonthYear } from "@/lib/dates/format";
import { shiftFY } from "@/lib/dates/periods";
import {
  REGISTER_COLUMNS, fyMonths, readRegisterShape, showsColumn, writeRegisterShape,
  type RegisterColumn, type RegisterShape,
} from "@/lib/reports/registerShape";
import FinancialYearPicker from "@/components/FinancialYearPicker";
import { Callout } from "@/components/ui/callout";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";

const COLUMN_LABEL: Record<RegisterColumn, string> = {
  documents: "Count", taxable: "Taxable value", cgst: "CGST", sgst: "SGST", igst: "IGST", cess: "Cess",
};
const FIGURE: Record<RegisterColumn, keyof DocumentRegisterRow> = {
  documents: "documents", taxable: "taxable_paise", cgst: "cgst_paise", sgst: "sgst_paise", igst: "igst_paise", cess: "cess_paise",
};

/** Read one register: the server's answer with its lists and totals checked, or the sentence why it could not be read. */
function useRegister(kind: "sales" | "purchases", clientId: string, fy: string | null) {
  const [register, setRegister] = useState<DocumentRegister | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (!fy) { setRegister(null); setError(null); return; }
    let live = true;
    setRegister(null); setError(null);
    api.accounting.documentRegister(kind, clientId, fy)
      .then((res) => {
        if (!live) return;
        const data = objectOrNull<DocumentRegister>(res.data);
        // The year's totals are the register's own line: an answer without them is not a register, and is said, never drawn
        // as nils.
        const totals = objectOrNull<DocumentRegisterRow>(data?.totals);
        if (!res.success || !data || !totals) { setError(res.error || "The register could not be read."); return; }
        setRegister({ ...data, totals, by_month: arrayOrEmpty(data.by_month), by_party: arrayOrEmpty(data.by_party) });
      })
      .catch((e) => { if (live) setError(e instanceof Error ? e.message : "The register could not be read."); });
    return () => { live = false; };
  }, [clientId, kind, fy]);
  return { register, error };
}

/** A client's sales register (its invoices) or purchase register (its bills) for a financial year: by month or by customer or
 *  supplier, with the year's totals, shaped by its address ("Shape this report", POST-A-707: the columns, the grouping, the
 *  year before beside it). Every figure, every total and the sentence saying which documents are in it are the server's
 *  (`public.document_register`, migration 820); nothing here adds up or writes. */
export default function DocumentRegisterReport({ clientId, kind, financialYear, onFinancialYearChange }: {
  clientId: string;
  kind: "sales" | "purchases";
  financialYear: string;
  onFinancialYearChange: (fy: string) => void;
}) {
  const params = useSearchParams();
  const router = useRouter();
  const shape = readRegisterShape(params);
  const setShape = (next: RegisterShape) =>
    router.replace(`?${writeRegisterShape(new URLSearchParams(params.toString()), next).toString()}`, { scroll: false });
  const [shaping, setShaping] = useState(false);
  const previousYear = shiftFY(financialYear, -1);
  const { register, error } = useRegister(kind, clientId, financialYear);
  const before = useRegister(kind, clientId, shape.compare ? previousYear : null);
  const partyWord = kind === "sales" ? "customer" : "supplier";
  const yearHasCess = (register?.totals?.cess_paise ?? 0) !== 0;
  const cols = REGISTER_COLUMNS.filter((c) => showsColumn(shape, c, yearHasCess));

  return (
    <div className="flex flex-col gap-4 lg:flex-row-reverse lg:items-start">
      <aside className={`rounded-xl border border-ps-border bg-white p-4 shadow-sm lg:w-64 lg:shrink-0 ${shaping ? "" : "hidden"}`}
        aria-label="Shape this report">
        <p className="flex items-center gap-1.5 text-xs font-semibold text-ps-ink"><SlidersHorizontal size={13} aria-hidden /> Shape this report</p>
        <fieldset className="mt-3">
          <legend className="text-3xs font-medium uppercase tracking-wide text-ps-hint">Read it</legend>
          {(["month", "party"] as const).map((g) => (
            <label key={g} className="mt-1.5 flex items-center gap-2 text-xs text-ps-body">
              <input type="radio" name={`${kind}-group`} checked={shape.group === g} onChange={() => setShape({ ...shape, group: g })} />
              {g === "month" ? "By month" : `By ${partyWord}`}
            </label>
          ))}
        </fieldset>
        <fieldset className="mt-3">
          <legend className="text-3xs font-medium uppercase tracking-wide text-ps-hint">Columns</legend>
          <p className="mt-1 text-3xs text-ps-hint">The total always shows.</p>
          {REGISTER_COLUMNS.map((c) => (
            <label key={c} className="mt-1.5 flex items-center gap-2 text-xs text-ps-body">
              <input type="checkbox" checked={cols.includes(c)} disabled={shape.compare}
                onChange={(e) => setShape({ ...shape, cols: e.target.checked ? REGISTER_COLUMNS.filter((x) => x === c || cols.includes(x)) : cols.filter((x) => x !== c) })} />
              {c === "documents" ? (kind === "sales" ? "Invoices" : "Bills") : COLUMN_LABEL[c]}
            </label>
          ))}
        </fieldset>
        <label className="mt-3 flex items-start gap-2 text-xs text-ps-body">
          <input type="checkbox" className="mt-0.5" checked={shape.compare} onChange={(e) => setShape({ ...shape, compare: e.target.checked })} />
          <span>Set FY {previousYear} beside it<span className="block text-3xs text-ps-hint">Each year&apos;s total, side by side.</span></span>
        </label>
        {(shape.cols !== null || shape.group !== "month" || shape.compare) && (
          <Link replace scroll={false} className="mt-3 block text-xs text-link hover:underline"
            href={`?${writeRegisterShape(new URLSearchParams(params.toString()), { group: "month", cols: null, compare: false }).toString()}`}>
            Back to the register&apos;s own shape
          </Link>
        )}
      </aside>

      <div className="min-w-0 flex-1 space-y-4">
        <div className="flex flex-wrap items-center gap-3">
          <FinancialYearPicker value={financialYear} onChange={onFinancialYearChange}
            ariaLabel={`${kind === "sales" ? "Sales" : "Purchase"} register financial year`} />
          {/* The panel opens beside the report when asked for, so the figures change as it is set and the register keeps its
              width the rest of the time; a shape already set is said, so a narrowed register is never mistaken for the whole. */}
          <button type="button" onClick={() => setShaping((v) => !v)} aria-expanded={shaping}
            className="inline-flex items-center gap-1.5 rounded border border-ps-border bg-white px-3 py-1 text-xs font-medium text-ps-body hover:bg-ps-bg">
            <SlidersHorizontal size={13} aria-hidden /> {shaping ? "Close the shaping" : "Shape this report"}
          </button>
          {!shaping && (shape.cols !== null || shape.group !== "month" || shape.compare) && (
            <span className="text-xs text-ps-label">Shaped: {[
              shape.group === "party" ? `by ${partyWord}` : null,
              shape.cols !== null && !shape.compare ? "some columns" : null,
              shape.compare ? `beside FY ${previousYear}` : null,
            ].filter(Boolean).join(", ")}</span>
          )}
        </div>

        {error ? (
          <Callout tone="problem">{error}</Callout>
        ) : !register ? (
          <LoadingRegion label="Adding up the register"><SkeletonText lines={4} /></LoadingRegion>
        ) : (
          <>
            <p className="text-xs text-ps-label">{register.covers}</p>
            {shape.compare ? (
              <Comparison register={register} before={before.register} beforeError={before.error} group={shape.group}
                partyWord={partyWord} />
            ) : (
              <Register register={register} group={shape.group} cols={cols} kind={kind} partyWord={partyWord} />
            )}
          </>
        )}
      </div>
    </div>
  );
}

function Register({ register, group, cols, kind, partyWord }: {
  register: DocumentRegister; group: "month" | "party"; cols: RegisterColumn[]; kind: "sales" | "purchases"; partyWord: string;
}) {
  const rows = group === "month"
    ? register.by_month.map((m) => ({ key: m.month, label: formatMonthYear(`${m.month}-01`), figures: m as DocumentRegisterRow }))
    : register.by_party.map((p) => ({ key: p.party_id ?? "none", label: p.party_name ?? `No ${partyWord} named`, figures: p as DocumentRegisterRow }));
  if (rows.length === 0) {
    return (
      <p className="rounded-xl border border-ps-border bg-white px-5 py-10 text-center text-sm text-ps-label">
        No {kind === "sales" ? "invoice" : "bill"} is in the register for FY {register.financial_year}.
      </p>
    );
  }
  const head = (c: RegisterColumn) => (c === "documents" ? (kind === "sales" ? "Invoices" : "Bills") : COLUMN_LABEL[c]);
  return (
    <div className="overflow-x-auto rounded-xl border border-ps-border bg-white shadow-sm">
      <table className="w-full text-sm">
        <thead>
          <tr className="bg-ps-bg text-left text-xs font-medium text-ps-label">
            <th className="px-3 py-2.5">{group === "month" ? "Month" : partyWord[0].toUpperCase() + partyWord.slice(1)}</th>
            {cols.map((c) => <th key={c} className="px-3 py-2.5 text-right max-sm:hidden">{head(c)}</th>)}
            <th className="px-3 py-2.5 text-right">Total</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-ps-border">
          {rows.map((r) => <FigureRow key={r.key} label={r.label} f={r.figures} cols={cols} />)}
        </tbody>
        <tfoot className="border-t border-ps-border-strong bg-ps-bg font-semibold">
          <FigureRow label={`FY ${register.financial_year}`} f={register.totals} cols={cols} />
        </tfoot>
      </table>
    </div>
  );
}

function FigureRow({ label, f, cols }: { label: string; f: DocumentRegisterRow; cols: RegisterColumn[] }) {
  return (
    <tr>
      <td className="px-3 py-2.5 text-ps-ink whitespace-nowrap">{label}</td>
      {cols.map((c) => (
        <td key={c} className="px-3 py-2.5 text-right tabular-nums whitespace-nowrap max-sm:hidden">
          {c === "documents" ? f.documents : formatPaise(f[FIGURE[c]])}
        </td>
      ))}
      <td className="px-3 py-2.5 text-right tabular-nums whitespace-nowrap text-ps-ink">
        {formatPaise(f.total_paise)}
        {/* On a phone the other columns are hidden, so the taxable value is said under the total. */}
        <span className="block text-2xs font-normal text-ps-hint sm:hidden">Taxable {formatPaise(f.taxable_paise)}</span>
      </td>
    </tr>
  );
}

/** Two years' totals side by side, the same month of each year (or the same party) on one row. Each figure is its own year's
 *  server total; no difference is worked out here. */
function Comparison({ register, before, beforeError, group, partyWord }: {
  register: DocumentRegister; before: DocumentRegister | null; beforeError: string | null; group: "month" | "party"; partyWord: string;
}) {
  if (beforeError) return <Callout tone="problem">FY {shiftFY(register.financial_year, -1)}: {beforeError}</Callout>;
  if (!before) return <LoadingRegion label="Reading the year before"><SkeletonText lines={4} /></LoadingRegion>;
  const rows: { key: string; label: string; also?: string; now?: number; then?: number }[] = [];
  if (group === "month") {
    // The same month of each year on one row: the n-th month of this year beside the n-th month of the year before.
    const now = new Map(register.by_month.map((m) => [m.month, m.total_paise]));
    const then = new Map(before.by_month.map((m) => [m.month, m.total_paise]));
    const nowMonths = fyMonths(register.financial_year);
    const thenMonths = fyMonths(before.financial_year);
    nowMonths.forEach((m, i) => {
      const b = thenMonths[i];
      if (now.has(m) || then.has(b)) {
        rows.push({ key: m, label: formatMonthYear(`${m}-01`), also: formatMonthYear(`${b}-01`), now: now.get(m), then: then.get(b) });
      }
    });
  } else {
    const names = new Map<string, string>();
    const now = new Map<string, number>();
    const then = new Map<string, number>();
    for (const p of register.by_party) { const k = p.party_id ?? "none"; now.set(k, p.total_paise); if (p.party_name) names.set(k, p.party_name); }
    for (const p of before.by_party) { const k = p.party_id ?? "none"; then.set(k, p.total_paise); if (p.party_name && !names.has(k)) names.set(k, p.party_name); }
    for (const k of new Set([...now.keys(), ...then.keys()])) {
      rows.push({ key: k, label: names.get(k) ?? `No ${partyWord} named`, now: now.get(k), then: then.get(k) });
    }
  }
  const cell = (v?: number) => (v === undefined ? <span className="text-ps-hint">None</span> : formatPaise(v));
  return (
    <div className="overflow-x-auto rounded-xl border border-ps-border bg-white shadow-sm">
      <table className="w-full text-sm">
        <thead>
          <tr className="bg-ps-bg text-left text-xs font-medium text-ps-label">
            <th className="px-3 py-2.5">{group === "month" ? "Month" : partyWord[0].toUpperCase() + partyWord.slice(1)}</th>
            <th className="px-3 py-2.5 text-right">FY {register.financial_year}</th>
            <th className="px-3 py-2.5 text-right">FY {before.financial_year}</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-ps-border">
          {rows.map((r) => (
            <tr key={r.key}>
              <td className="px-3 py-2.5 text-ps-ink">
                {r.label}
                {r.also && <span className="block text-2xs text-ps-hint">beside {r.also}</span>}
              </td>
              <td className="px-3 py-2.5 text-right tabular-nums whitespace-nowrap">{cell(r.now)}</td>
              <td className="px-3 py-2.5 text-right tabular-nums whitespace-nowrap">{cell(r.then)}</td>
            </tr>
          ))}
        </tbody>
        <tfoot className="border-t border-ps-border-strong bg-ps-bg font-semibold">
          <tr>
            <td className="px-3 py-2.5 text-ps-ink">Total</td>
            <td className="px-3 py-2.5 text-right tabular-nums whitespace-nowrap">{formatPaise(register.totals.total_paise)}</td>
            <td className="px-3 py-2.5 text-right tabular-nums whitespace-nowrap">{formatPaise(before.totals.total_paise)}</td>
          </tr>
        </tfoot>
      </table>
    </div>
  );
}
