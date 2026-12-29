"use client";

/**
 * The figures a year's GSTR-9 asks the CA for because the monthly returns do not carry them (POST-A-630): Table 6B's split into
 * inputs, capital goods and input services; 8C, this year's credit availed in the next year; from FY 2024-25 6A1 and 8H1; the parts of
 * 6C and 6D in a year with reverse-charge credit (POST-B-103); Table 15's refunds and demands (POST-B-098); and Table 19's late fee paid (POST-B-110). Which
 * rows the year's form asks for is the server's list; every figure is checked and placed by the server's builder. A row with every
 * box blank is not stated, and the working names it as a gap; a row with any amount in it is stated, and a blank box in it is nil.
 */
import { useReportDirty } from "@/lib/forms/useDirtyFields";
import { useEffect, useState } from "react";
import type { GSTR9FigureRow, GSTR9Figures, GSTR9Heads } from "@/lib/api";
import { paiseFromRupeeInput } from "@/lib/money/rupeeInput";
import { formatPaiseBare } from "@/lib/money/format";
import { Button } from "@/components/ui/button";

const HEADS: { key: keyof GSTR9Heads; label: string }[] = [
  { key: "igst_paise", label: "IGST" },
  { key: "cgst_paise", label: "CGST" },
  { key: "sgst_paise", label: "SGST" },
  { key: "cess_paise", label: "Cess" },
];
/** A demand's other heads: a column of their own only where a row asks for them. */
const DEMAND_HEADS: { key: keyof GSTR9Heads; label: string }[] = [
  { key: "interest_paise", label: "Interest" },
  { key: "penalty_paise", label: "Penalty" },
  { key: "late_fee_paise", label: "Late fee" },
];
const ALL_HEADS = [...HEADS, ...DEMAND_HEADS];

type Typed = Record<string, Record<string, string>>;

/** The heads a row takes an amount under: a late fee has no integrated-tax box, because section 47(2) charges it under two Acts. */
const headsOf = (row: GSTR9FigureRow) => (row.heads ? ALL_HEADS.filter((h) => row.heads!.includes(h.key)) : HEADS);

/** What the boxes say, read back: the figures to send, or the boxes that are not amounts. */
export function figuresFromTyped(rows: GSTR9FigureRow[], typed: Typed): { figures: GSTR9Figures; unreadable: string[] } {
  const figures: GSTR9Figures = {};
  const unreadable: string[] = [];
  for (const row of rows) {
    const boxes = typed[row.key] ?? {};
    if (!headsOf(row).some((h) => (boxes[h.key] ?? "").trim() !== "")) continue;
    const heads: GSTR9Heads = { igst_paise: 0, cgst_paise: 0, sgst_paise: 0, cess_paise: 0 };
    for (const h of headsOf(row)) {
      const paise = paiseFromRupeeInput(boxes[h.key] ?? "");
      if (paise === null || paise < 0) unreadable.push(`${row.code} ${h.label}`);
      else heads[h.key] = paise;
    }
    figures[row.key] = heads;
  }
  return { figures, unreadable };
}

/** Whether two sets of the form's figures are the same, row by row and head by head (a row absent from both is the same). */
export function sameFigures(rows: GSTR9FigureRow[], a: GSTR9Figures, b: GSTR9Figures): boolean {
  return rows.every((row) => {
    const x = a[row.key]; const y = b[row.key];
    if (!x || !y) return !x && !y;
    return ALL_HEADS.every((h) => (x[h.key] ?? 0) === (y[h.key] ?? 0));
  });
}

/** The reader of "has this been typed into?" where the panel is drawn alone. */
const nobody = () => {};

export function GSTR9AnnualFigures({ rows, figures, from, busy, onWork, onDirtyChange }: {
  rows: GSTR9FigureRow[];
  /** The figures the working was built with, to fill the boxes. */
  figures: GSTR9Figures;
  from: "sent" | "saved draft" | "none";
  busy: boolean;
  /** Returns the request, so the button ignores a second click while it runs. */
  onWork: (figures: GSTR9Figures) => Promise<unknown>;
  /** Told whether the boxes now differ from the figures the working was built with, so the save can wait for "Work". */
  onDirtyChange?: (dirty: boolean) => void;
}) {
  const [typed, setTyped] = useState<Typed>({});
  useEffect(() => {
    const next: Typed = {};
    for (const row of rows) {
      const f = figures[row.key];
      // A stated row shows its amounts, nil included; a row not stated stays blank.
      next[row.key] = Object.fromEntries(ALL_HEADS.map((h) => [h.key, f ? formatPaiseBare(f[h.key] ?? 0) : ""]));
    }
    setTyped(next);
  }, [rows, figures]);
  const { figures: toSend, unreadable } = figuresFromTyped(rows, typed);
  // The boxes differ from the working's figures when a box is unreadable or what they would send is not what was worked.
  const dirty = unreadable.length > 0 || !sameFigures(rows, toSend, figures);
  useReportDirty(onDirtyChange ?? nobody, dirty);
  const columns = rows.some((r) => headsOf(r).some((h) => DEMAND_HEADS.includes(h))) ? ALL_HEADS : HEADS;
  const box = "w-full px-2 py-1 text-xs text-right border border-ps-border rounded-md bg-white text-ps-body";

  return (
    <div className="space-y-2 rounded-lg border border-ps-border p-3">
      <div>
        <p className="text-xs font-semibold text-ps-body">Figures the monthly returns do not carry</p>
        <p className="text-2xs text-ps-label mt-0.5 max-w-2xl">
          Rupees, by head. A row left blank is not stated and stays a gap below; a row with any amount is stated, and a blank box in
          it is nil. {from === "saved draft" ? "Filled from the year's saved draft." : null}
        </p>
      </div>
      <div className="overflow-x-auto">
        {/* Wide enough for a crore figure in every box; on a phone the box scrolls sideways rather than cutting figures off. */}
        <table className="w-full min-w-[44rem] text-xs">
          <thead>
            <tr className="border-b border-ps-border text-ps-label text-left bg-ps-bg">
              <th className="py-1.5 font-semibold w-16">Row</th>
              <th className="py-1.5 font-semibold">Particulars</th>
              {columns.map((h) => <th key={h.key} className="py-1.5 font-semibold text-right w-28">{h.label}</th>)}
            </tr>
          </thead>
          <tbody className="divide-y divide-ps-border">
            {rows.map((row) => (
              <tr key={row.key} className="align-top">
                <td className="py-1.5 font-mono text-ps-label">{row.code}</td>
                <td className="py-1.5 text-ps-ink pr-2">{row.label}{row.books_say && <span className="block text-2xs text-ps-label">{row.books_say}</span>}</td>
                {columns.map((h) => (
                  <td key={h.key} className="py-1 pl-1">
                    {headsOf(row).includes(h) && <input inputMode="decimal" className={box} aria-label={`${row.code} ${h.label}`}
                           aria-invalid={unreadable.includes(`${row.code} ${h.label}`)}
                           value={typed[row.key]?.[h.key] ?? ""}
                           onChange={(e) => setTyped({ ...typed, [row.key]: { ...(typed[row.key] ?? {}), [h.key]: e.target.value } })} />}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {unreadable.length > 0 && (
        <p className="text-2xs text-state-problem">Not an amount: {unreadable.join(", ")}. Type an amount, as 1,25,000.</p>
      )}
      <Button type="button" size="sm" variant="outline" disabled={busy || unreadable.length > 0} onClick={() => onWork(toSend)}>
        {busy ? "Working…" : "Work the year with these figures"}
      </Button>
    </div>
  );
}
