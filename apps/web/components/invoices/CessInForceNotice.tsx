"use client";

/**
 * Says so when a compensation cess is typed on a document dated after the rate went Nil (POST-A-764). The sentence is the server's and
 * nothing is blocked: a supply made before that day can still carry the old rate, and only the CA knows which day it was made. Asked
 * only while a line carries a cess, which is almost never, and again when the date or those lines' codes change.
 */
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { Callout } from "@/components/ui/callout";
import { cessBearingCodes, cessNoticeOf, cessQuestion, type CessTypedLine } from "@/lib/gst/cessInForce";

export function CessInForceNotice({ on, lines, side }: { on: string; lines: readonly CessTypedLine[]; side: "sale" | "purchase" }) {
  const question = cessQuestion(on, cessBearingCodes(lines), side);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    if (!question) { setNotice(null); return; }
    let cancelled = false;
    const timer = setTimeout(async () => {
      let said: string | null;
      try {
        const res = await api.hsn.cessInForce(question);
        said = res.success ? cessNoticeOf(res.data) : null;
      } catch {
        said = null; // Advice that could not be fetched is silence, never a blocked save. The saved document asks again.
      }
      if (!cancelled) setNotice(said);
    }, 500);
    return () => { cancelled = true; clearTimeout(timer); };
  }, [question]);

  if (!question || !notice) return null;
  return <div className="mt-2" data-cess-notice><Callout tone="attention" title="Is this cess still charged?">{notice}</Callout></div>;
}

/** The same sentence on a saved document, already in the server's answer. */
export function SavedCessNotice({ notice }: { notice: string | null | undefined }) {
  if (!notice) return null;
  return <div data-cess-notice><Callout tone="attention" title="Is this cess still charged?">{notice}</Callout></div>;
}
