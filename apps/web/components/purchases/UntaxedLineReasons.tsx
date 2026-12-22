"use client";

/**
 * Asks why each 0% line of a purchase bill bears no GST (POST-A-059). FORM GSTR-3B Table 5 needs the answer and nothing else on the bill
 * gives it. It sits outside the lines' own fieldset because a RECEIVED bill takes it too: it moves no amount and no tax.
 */
import { UNTAXED_KINDS, asksWhyUntaxed } from "@/lib/purchases/untaxedKinds";

interface Line { gst_rate: number; description: string; untaxed_kind?: string; unread?: readonly string[] }

export function UntaxedLineReasons({ lines, onChange }: {
  lines: readonly Line[]; onChange: (index: number, kind: string) => void;
}) {
  const asked = lines.map((line, index) => ({ line, index })).filter(({ line }) => asksWhyUntaxed(line));
  if (asked.length === 0) return null;
  return (
    <div className="mt-3 border border-ps-border rounded-lg p-3 space-y-2">
      <p className="text-2xs font-semibold text-ps-ink">Why these lines bear no GST</p>
      <p className="text-3xs text-ps-hint">
        GSTR-3B Table 5 asks for the value of these purchases by reason. No tax turns on it. A line left blank is named on the
        return and not counted.
      </p>
      {asked.map(({ line, index }) => (
        <label key={index} className="flex flex-col gap-1 sm:flex-row sm:items-center sm:justify-between sm:gap-3 text-2xs text-ps-body">
          <span className="min-w-0 break-words">Line {index + 1} · {line.description}</span>
          <select value={line.untaxed_kind ?? ""} aria-label={`Why line ${index + 1} bears no GST`}
            onChange={(e) => onChange(index, e.target.value)}
            className="w-full sm:w-72 shrink-0 px-2 py-1 border border-ps-border rounded text-2xs focus:outline-none focus-visible:ring-2 focus-visible:ring-brand">
            <option value="">Not said</option>
            {UNTAXED_KINDS.map((k) => <option key={k.code} value={k.code}>{k.label}</option>)}
          </select>
        </label>
      ))}
    </div>
  );
}
