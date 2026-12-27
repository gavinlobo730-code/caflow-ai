"use client";

import { useEffect, useState } from "react";
import Link from "next/link";

import { Can } from "@/components/Can";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { objectOrNull } from "@/lib/api/shape";
import { draftsInWords, isOne, type Drafts } from "@/lib/migration/drafts";

/**
 * The invoices and bills a Tally import brought in as drafts, and the button that puts them in the books (POST-B-175).
 *
 * A year of somebody else's typing is looked at before it reaches the ledger and the returns, so the import stops at drafts and this is a step of its own,
 * confirmed. How many are left is the server's count, asked again after each run: some may be refused and stay drafts, each with why.
 */
export function PutInTheBooks({ jobId, clientId, busy, read, onConfirm }: {
  jobId: string; clientId: string | null; busy: boolean; read: (path: string) => Promise<unknown>; onConfirm: () => void;
}) {
  const [drafts, setDrafts] = useState<Drafts | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let live = true;
    read(`/api/tally-migration/jobs/${jobId}/drafts`)
      .then((d) => { if (live) { setDrafts(objectOrNull<Drafts>(d)); setFailed(false); } })
      .catch(() => { if (live) setFailed(true); });
    return () => { live = false; };
    // `read` is the page's own function and is new on every render; the job is what decides the question.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [jobId]);

  if (failed) return <p role="alert" className="text-xs text-state-problem">Couldn&apos;t read whether any of its invoices and bills are still drafts. Open the job again.</p>;
  const words = draftsInWords(drafts);
  if (!words) return null;

  async function ask() {
    const ok = await confirmDialog({
      title: `Put ${words} in the books?`,
      message: "Each invoice is issued and each bill is received on its own date, then what was received and paid is set against them. They post to the ledger, and " +
        "the invoices and bills count in GSTR-1 and GSTR-3B. After that an invoice or a bill is cancelled, not deleted. Look at the drafts first.",
      confirmLabel: "Put them in the books",
    });
    if (ok) onConfirm();
  }

  return (
    <div className="border border-ps-border rounded-lg p-4 space-y-2">
      <p className="text-xs font-semibold text-ps-ink">{words} {isOne(drafts) ? "waits" : "wait"} to go in the books</p>
      <p className="text-2xs text-ps-label">Nothing of them is in the ledger, on a return or in anybody&apos;s balance yet.</p>
      <div className="flex flex-wrap items-center gap-3">
        {clientId && drafts!.invoices > 0 && <Link href={`/clients/${clientId}/sales`} className="text-xs text-link hover:underline">Look at the invoices</Link>}
        {clientId && drafts!.bills > 0 && <Link href={`/clients/${clientId}/purchases`} className="text-xs text-link hover:underline">Look at the bills</Link>}
        <Can resource="accounting" action="approve" fallback={<p className="text-2xs text-ps-label">Putting them in the books needs approval rights in Accounting.</p>}>
          <button type="button" onClick={() => void ask()} disabled={busy}
            className="text-xs px-4 py-2 bg-gold text-brand-dark rounded-lg hover:bg-gold-hover disabled:opacity-50">Put them in the books</button>
        </Can>
      </div>
    </div>
  );
}
