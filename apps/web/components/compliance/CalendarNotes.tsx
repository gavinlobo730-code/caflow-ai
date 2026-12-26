"use client";

/**
 * What this client's compliance calendar does not list for the year, or could not decide (POST-A-852).
 *
 * The generator has always said these things and no screen showed one: a return whose dates are not held, a turnover nobody recorded so that
 * a second annual form could not be judged, a due date that is an assumption. EVERY SENTENCE IS THE SERVER'S (`GET
 * /api/compliance/obligations/notes`); this draws them. A read that failed says so, because silence here means "nothing is left out".
 */
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { arrayOrEmpty } from "@/lib/api/shape";
import { GapList } from "@/components/ui/callout";

export function CalendarNotes({ clientId }: { clientId: string }) {
  const [notes, setNotes] = useState<string[]>([]);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let live = true;
    setFailed(false);
    setNotes([]);
    api.complianceOps.obligationNotes(clientId)
      .then((r) => {
        if (!live) return;
        if (!r?.success) setFailed(true);
        else setNotes(arrayOrEmpty<string>(r.data?.notes));
      })
      .catch(() => { if (live) setFailed(true); });
    return () => { live = false; };
  }, [clientId]);

  if (failed) {
    return (
      <p role="alert" className="text-xs text-state-problem">
        What this calendar leaves out could not be read. Reload the page before relying on it as complete.
      </p>
    );
  }
  return <GapList gaps={notes} tone="attention" title="What this calendar does not list, or assumes" bulleted={notes.length > 1} />;
}
