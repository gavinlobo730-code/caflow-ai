"use client";

/**
 * Says so when an invoice's supply type, invoice type and place of supply disagree (POST-A-854). The sentence is the server's and nothing
 * is blocked. It is asked as the invoice is typed, because the boxes are frozen once the invoice is issued.
 */
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { Callout } from "@/components/ui/callout";

export function ClassificationNotice({ question }: { question: string | null }) {
  const [answer, setAnswer] = useState<{ question: string; notice: string | null } | null>(null);

  useEffect(() => {
    if (!question) return;
    let cancelled = false;
    const timer = setTimeout(async () => {
      let notice: string | null = null;
      try {
        const res = await api.salesInvoices.classificationNotice(question);
        notice = res.success ? res.data?.notice ?? null : null;
      } catch {
        notice = null; // Advice that could not be fetched is silence, never a blocked save. The saved invoice says it again.
      }
      if (!cancelled) setAnswer({ question, notice });
    }, 400);
    return () => { cancelled = true; clearTimeout(timer); };
  }, [question]);

  // An answer to another question is not shown while the next one is on its way.
  return <SavedClassificationNotice notice={question && answer?.question === question ? answer.notice : null} />;
}

/** The same sentence on a saved invoice, already in the server's answer. */
export function SavedClassificationNotice({ notice }: { notice: string | null | undefined }) {
  if (!notice) return null;
  return <div className="mt-3" data-classification-notice><Callout tone="attention" title="Check the supply type">{notice}</Callout></div>;
}
