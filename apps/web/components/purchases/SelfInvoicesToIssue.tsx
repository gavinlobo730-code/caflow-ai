"use client";

/**
 * The reverse-charge bills that still need the client's own invoice, and how long is left (POST-B-109).
 *
 * Which bills, the last day, how many days and every sentence are the server's (`domain/gst/self_invoice_clock.py`, CGST Rule 47A). A bill whose supplier's
 * registration nobody has recorded is listed apart: whether it needs one cannot be said yet. Renders nothing where there is nothing to do; a failed read is
 * said, because an empty panel here means "none".
 */
import { useCallback, useEffect, useState } from "react";
import { FileText } from "lucide-react";
import { api, type SelfInvoicesToIssue as Answer, type SelfInvoiceToIssue } from "@/lib/api";
import { objectWithLists } from "@/lib/api/shape";
import { formatPaise } from "@/lib/money/format";
import { formatDate } from "@/lib/dates/format";

/** The rows drawn before "Show all". */
const FIRST = 5;

export function SelfInvoicesToIssue({ clientId, round, onOpen }: {
  clientId: string;
  /** Changes when a document is issued, a bill is received or a supplier is edited, and the list is read again. */
  round: number;
  onOpen: (billId: string) => void;
}) {
  const [answer, setAnswer] = useState<Answer | null>(null);
  const [failed, setFailed] = useState(false);
  const [all, setAll] = useState(false);

  const load = useCallback(async () => {
    try {
      const res = await api.rcmDocuments.selfInvoicesToIssue(clientId);
      const got = res.success ? objectWithLists<Answer>(res.data, "to_issue", "not_decided") : null;
      setAnswer(got);
      setFailed(got === null);
    } catch {
      // Said below: an empty panel would read as "none to issue".
      setAnswer(null);
      setFailed(true);
    }
  }, [clientId]);

  useEffect(() => { void load(); }, [load, round]);

  if (failed) {
    return <p role="alert" className="text-xs text-state-attention">Couldn&apos;t check which reverse-charge bills still need the client&apos;s own invoice.</p>;
  }
  if (!answer || (answer.to_issue.length === 0 && answer.not_decided.length === 0)) return null;
  const { to_issue: rows, not_decided: undecided } = answer;
  const late = rows.filter((r) => r.state === "late").length;
  const shown = all ? rows : rows.slice(0, FIRST);

  const row = (r: SelfInvoiceToIssue) => (
    <li key={r.bill_id} className="flex flex-wrap items-start justify-between gap-x-4 gap-y-1 border-t border-ps-border py-2 text-xs">
      <div className="min-w-0 flex-1">
        <p className="text-ps-ink">
          <span className="font-mono">{r.bill_no || "—"}</span>{r.supplier ? ` from ${r.supplier}` : ""}, dated {formatDate(r.bill_date)}, tax {formatPaise(r.tax_paise)}
        </p>
        <p className={r.state === "late" ? "text-state-problem" : r.state === "last_day" ? "text-state-attention" : "text-ps-label"}>{r.says}</p>
        {r.stands_in && <p className="text-2xs text-ps-hint">{r.stands_in}</p>}
      </div>
      <button type="button" onClick={() => onOpen(r.bill_id)} className="shrink-0 rounded-lg border border-ps-border px-3 py-1.5 text-xs text-ps-body hover:bg-ps-bg">
        Open self-invoice
      </button>
    </li>
  );

  return (
    <section aria-label="Self-invoices to issue" className="rounded-lg border border-ps-border bg-white px-4 py-3">
      <h3 className="flex items-center gap-2 text-sm font-medium text-ps-ink">
        <FileText size={14} className="text-ps-label" aria-hidden="true" />
        {rows.length > 0
          ? `${rows.length} self-invoice${rows.length === 1 ? "" : "s"} to issue${late > 0 ? `, ${late} past the thirty days` : ""}`
          : "Reverse-charge bills that may need a self-invoice"}
      </h3>
      {rows.length > 0 && (
        <>
          <p className="mt-0.5 text-2xs text-ps-hint">{answer.rests_on_it}</p>
          <ul className="mt-2">{shown.map(row)}</ul>
          {rows.length > FIRST && (
            <button type="button" onClick={() => setAll((v) => !v)} className="text-xs font-medium text-brand hover:underline">
              {all ? "Show fewer" : `Show all ${rows.length}`}
            </button>
          )}
        </>
      )}
      {undecided.map((u) => (
        <p key={u.vendor_id ?? u.supplier} className="border-t border-ps-border py-2 text-xs text-ps-body">
          {u.bills} reverse-charge bill{u.bills === 1 ? "" : "s"}, tax {formatPaise(u.tax_paise)}: {u.why}
        </p>
      ))}
    </section>
  );
}
