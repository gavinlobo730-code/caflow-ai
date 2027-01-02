"use client";

/** Under the lines of a sales invoice: where a line's GST rate is not the one the firm has recorded for that code on the invoice's date (POST-B-200).
 *  The rate changes only on the click. */
import { useEffect, useMemo, useState } from "react";
import { api } from "@/lib/api";
import { formatDate } from "@/lib/dates/format";
import { codesOf, rateHints, type RecordedForCode } from "@/lib/invoices/recordedRates";

export function RecordedRateHint({ lines, invoiceDate, onUse }: {
  lines: readonly { hsn_sac: string; gst_rate: number | null; chargeKind?: unknown }[];
  invoiceDate: string;
  onUse: (line: number, rate: number) => void;
}) {
  const [recorded, setRecorded] = useState<{ asked: string; codes: RecordedForCode[] } | null>(null);
  const asked = useMemo(() => (invoiceDate ? `${invoiceDate}|${codesOf(lines).join(",")}` : ""), [lines, invoiceDate]);
  useEffect(() => {
    const [day, codes] = asked.split("|");
    if (!codes) return;
    let live = true;
    const t = setTimeout(() => {
      api.firmHsnRateHistory.resolve(codes.split(","), day)
        .then((r) => { if (live) setRecorded({ asked, codes: (r.success && r.data?.codes) || [] }); })
        .catch(() => { /* a hint that could not be read is not shown */ });
    }, 500);
    return () => { live = false; clearTimeout(t); };
  }, [asked]);

  const hints = recorded && recorded.asked === asked ? rateHints(lines, recorded.codes) : [];
  if (!hints.length) return null;
  return (
    <ul className="mt-2 space-y-1 text-xs text-ps-label" role="status">
      {hints.map((h) => (
        <li key={h.line}>
          Line {h.line + 1}: your HSN library has {h.recorded.map((r) => `${r}%`).join(" and ")} for {h.code} from {formatDate(h.from)}. This line is at {h.typed}%.{" "}
          {h.recorded.map((r) => (
            <button key={r} type="button" onClick={() => onUse(h.line, r)} className="mr-2 font-medium text-link hover:text-link-hover">Use {r}%</button>
          ))}
        </li>
      ))}
    </ul>
  );
}
