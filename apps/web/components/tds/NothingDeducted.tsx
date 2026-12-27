// A payment on the statement that no tax was deducted from (POST-A-940). Which ones, their letter and every word are the server's
// (`domain/tds/nothing_deducted.py`, `services/tds_nothing_deducted_service.py`); this draws them.
import type { TDSDeductee } from "@/lib/data/tds";

/** Under a payee's name: why nothing was deducted, the letter the statement gives for it, and the declaration's number where it has one. */
export function NothingDeducted({ d }: { d: TDSDeductee }) {
  if (!d.remark_flag) return null;
  return (
    <span className="block text-2xs text-ps-label">
      {d.nothing_deducted_because} Reason code {d.remark_flag}{d.declaration_number ? <>, number <span className="font-mono">{d.declaration_number}</span></> : null}
    </span>
  );
}

/** The statement's own sentence about these payments. A statement saved before it existed sends none and gets no note. */
export function NothingDeductedNote({ raw }: { raw: unknown }) {
  const sentence = (raw as { sentence?: unknown } | null | undefined)?.sentence;
  if (typeof sentence !== "string" || !sentence) return null;
  return <p className="text-xs text-ps-body bg-brand-surface border border-brand-light rounded px-3 py-2">{sentence}</p>;
}
