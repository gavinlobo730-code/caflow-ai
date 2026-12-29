"use client";

/**
 * Above a client's products or the firm's code library: the ones whose GST rate is not a rate the list gives their code today (POST-B-107).
 * Each opens for editing; nothing is changed for them together, because what the goods are decides between two rates of one code.
 */
import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import type { ApiResp } from "@/lib/api";
import { arrayOrEmpty } from "@/lib/api/shape";
import { gstRateToPercent } from "@/lib/invoices/gst";

export interface OutOfDateRate { id: string; hsn: string; rate_bps: number; warning: string }

/** `load` asks the server; `asked` changes when the list has, so a corrected row leaves the box. */
export function RatesOutOfDate({ load, asked, nameOf, onOpen }: {
  load: () => Promise<ApiResp<{ rows: OutOfDateRate[] }>>;
  asked: unknown;
  nameOf: (id: string) => string | null;
  onOpen?: (id: string) => void;
}) {
  const [rows, setRows] = useState<OutOfDateRate[]>([]);
  useEffect(() => {
    let live = true;
    load()
      .then((res) => { if (live) setRows(res.success ? arrayOrEmpty<OutOfDateRate>(res.data?.rows) : []); })
      .catch(() => { /* advice beside the list; the list itself says when it could not be read */ });
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `load` is written at the call and is new on every render; `asked` is what it depends on
  }, [asked]);
  const named = rows.flatMap((r) => { const name = nameOf(r.id); return name === null ? [] : [{ ...r, name }]; });
  if (named.length === 0) return null;
  return (
    <div data-rate-list>
      <Callout tone="attention" title={named.length === 1 ? "One GST rate to check" : `${named.length} GST rates to check`}>
        <ul className="space-y-1.5">
          {named.slice(0, 10).map((r) => (
            <li key={r.id}>
              {onOpen
                ? <Button type="button" variant="link" size="none" spinner={false} className="text-xs font-medium" onClick={() => onOpen(r.id)}>{r.name} ({gstRateToPercent(r.rate_bps)}%)</Button>
                : <span className="font-medium">{r.name} ({gstRateToPercent(r.rate_bps)}%)</span>}
              <span className="block">{r.warning}</span>
            </li>
          ))}
        </ul>
        {named.length > 10 && <p className="mt-2">{named.length - 10} more: correct these and the next ones are shown.</p>}
      </Callout>
    </div>
  );
}
