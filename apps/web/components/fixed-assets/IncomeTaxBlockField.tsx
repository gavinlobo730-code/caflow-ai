"use client";

import { useEffect, useState } from "react";
import { fetchIncomeTaxBlocks } from "@/lib/fixedAssets/fetchIncomeTaxBlocks";
import { blockOptions, type IncomeTaxBlocks } from "@/lib/fixedAssets/incomeTaxBlocks";

const INPUT = "w-full border border-ps-border rounded-lg px-3 py-2 text-xs text-ps-ink focus:outline-none focus:ring-2 focus:ring-brand-light bg-white";

/** The Income-tax block an asset is in (s.32, not Schedule II): chosen from the server's list, because an asset and its block are matched by name. */
export function IncomeTaxBlockField({ clientId, value, onFile, onChange }:
    { clientId: string; value: string; onFile: string; onChange: (v: string) => void }) {
  const [blocks, setBlocks] = useState<IncomeTaxBlocks | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let live = true;
    fetchIncomeTaxBlocks(clientId).then((b) => { if (live) { setBlocks(b); setFailed(b === null); } });
    return () => { live = false; };
  }, [clientId]);

  return (
    <label className="block space-y-1">
      <span className="block text-2xs font-medium text-ps-label">Income-tax block (s.32)</span>
      <select aria-label="Income-tax block (s.32)" className={INPUT} value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">Not recorded</option>
        {blockOptions(blocks, onFile).map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
      </select>
      <span className="block text-3xs text-ps-hint">
        {failed ? "The list of blocks could not be read. Close this and open it again to choose one."
          : "Which block the asset belongs to is your decision. It does not change the depreciation in the books."}
      </span>
    </label>
  );
}
