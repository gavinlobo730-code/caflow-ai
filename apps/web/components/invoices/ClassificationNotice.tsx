"use client";

/**
 * Says so when an invoice's supply type, invoice type and place of supply disagree (POST-A-854). The sentence is the server's and nothing
 * is blocked. It is asked as the invoice is typed, because the boxes are frozen once the invoice is issued.
 */
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { Callout } from "@/components/ui/callout";

export function ClassificationNotice({ question }: { question: string | null }) {
  const [answer, setAnswer] = useState<{ question: string; notice: string | null; operator: string | null } | null>(null);

  useEffect(() => {
    if (!question) return;
    let cancelled = false;
    const timer = setTimeout(async () => {
      let notice: string | null = null;
      let operator: string | null = null;
      try {
        const res = await api.salesInvoices.classificationNotice(question);
        notice = res.success ? res.data?.notice ?? null : null;
        operator = res.success ? res.data?.operator_notice ?? null : null;
      } catch {
        notice = null; // Advice that could not be fetched is silence, never a blocked save. The saved invoice says it again.
      }
      if (!cancelled) setAnswer({ question, notice, operator });
    }, 400);
    return () => { cancelled = true; clearTimeout(timer); };
  }, [question]);

  // An answer to another question is not shown while the next one is on its way.
  const current = question && answer?.question === question ? answer : null;
  return <><SavedClassificationNotice notice={current?.notice} /><SavedOperatorNotice notice={current?.operator} /></>;
}

/** What to know of a sale through an e-commerce platform that pays its tax (POST-B-094): the server's sentence, as typed or as saved. */
export function SavedOperatorNotice({ notice }: { notice: string | null | undefined }) {
  if (!notice) return null;
  return <div className="mt-3" data-operator-notice><Callout tone="note" title="Sold through an e-commerce platform">{notice}</Callout></div>;
}

/** The same sentence on a saved invoice, already in the server's answer. */
export function SavedClassificationNotice({ notice }: { notice: string | null | undefined }) {
  if (!notice) return null;
  return <div className="mt-3" data-classification-notice><Callout tone="attention" title="Check the supply type">{notice}</Callout></div>;
}

/** Whether this sale should print as a tax invoice or a bill of supply, where what is recorded disagrees with itself (POST-A-919): the server's sentence. */
export function SavedDocumentNotice({ notice }: { notice: string | null | undefined }) {
  if (!notice) return null;
  return <div className="mt-3" data-document-notice><Callout tone="attention" title="Tax invoice or bill of supply">{notice}</Callout></div>;
}
