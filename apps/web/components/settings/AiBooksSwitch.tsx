"use client";

/**
 * Whether the firm's AI may read its clients' books (POST-B-082): one switch for the whole firm, on until a Partner turns it off. What it says is the
 * server's answer, a reading that failed is said and never shown as on or off, and turning it OFF needs no second question, because it only takes away.
 */
import { useCallback, useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { SkeletonText, LoadingRegion } from "@/components/ui/skeleton";
import { api, type AiBooksSwitchState } from "@/lib/api/index";
import { objectOrNull } from "@/lib/api/shape";
import { formatIstLabelled } from "@/lib/dates/formatIst";

export function AiBooksSwitch() {
  const [state, setState] = useState<AiBooksSwitchState | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const take = useCallback((data: unknown) => {
    const next = objectOrNull<AiBooksSwitchState>(data);
    if (next) { setState(next); setError(null); } else setError("The server answered with something unreadable.");
  }, []);

  useEffect(() => {
    api.aiStatus.booksSwitch().then((r) => take(r.data)).catch((e) => setError(e instanceof Error ? e.message : "This setting could not be read."));
  }, [take]);

  async function turn(on: boolean) {
    if (saving) return;
    setSaving(true);
    try {
      take((await api.aiStatus.setBooksSwitch(on)).data);
    } catch (e) {
      setError(e instanceof Error ? e.message : "This setting could not be saved.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <section aria-label="AI and client books" className="rounded-xl border border-ps-border bg-white px-5 py-4 shadow-sm">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <h2 className="text-sm font-semibold text-ps-ink">AI and client books</h2>
          <p className="mt-1 text-xs text-ps-body">
            Inside a client, the assistant is given that client&apos;s totals for the year so it can answer about them. It only reads, and it never
            changes an entry. Turn this off and no figure from any client&apos;s books goes to the AI.
          </p>
        </div>
        {state && (
          <Button type="button" variant={state.reads_books ? "outline" : "default"} size="sm" disabled={saving} onClick={() => turn(!state.reads_books)}>
            {saving ? "Saving…" : state.reads_books ? "Turn off" : "Turn on"}
          </Button>
        )}
      </div>
      {error && <Callout tone="problem" className="mt-3">{error}</Callout>}
      {!state && !error && <LoadingRegion label="Reading the setting" className="mt-3"><SkeletonText lines={1} /></LoadingRegion>}
      {state && (
        <p className="mt-3 text-xs text-ps-label" role="status">
          {state.reads_books
            ? <>On for every client. {state.looks_figures_up
                ? "It also looks up the GST, receivable, payable and TDS figures a question asks for."
                : "Looking up single figures, such as one month's GST or who owes the most, is not switched on for your firm yet."}</>
            : <>Off{state.off_by ? `, turned off by ${state.off_by}` : ""}{state.off_at ? ` on ${formatIstLabelled(state.off_at)}` : ""}.</>}
        </p>
      )}
    </section>
  );
}
