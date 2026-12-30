"use client";

/** A client's answers beside the work they are for (POST-A-207): the income tax page shows the income-tax lists, the GST screen the month's. To send a list, or ask again,
 *  a person goes to the client's portal page. Nothing is drawn for somebody who may not read the portal. */
import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { questionsApi, type SentQuestions } from "@/lib/api/questions";
import { failureSentence } from "@/lib/api/failureSentence";
import { objectWithLists } from "@/lib/api/shape";
import { usePermissions } from "@/lib/auth/AuthContext";
import { AnsweredQuestions } from "@/components/client-portal/AnsweredQuestions";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { EmptyState } from "@/components/ui/states";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";

export function ClientAnswers({ clientId, purpose }: { clientId: string; purpose: "itr" | "gst" }) {
  const { can } = usePermissions();
  const mayRead = can("portal", "read");
  const [rows, setRows] = useState<SentQuestions[] | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const load = useCallback(async () => {
    setProblem(null);
    try {
      const res = await questionsApi.ofClient(clientId, purpose);
      const read = objectWithLists<{ questionnaires: SentQuestions[] }>(res.data, "questionnaires");
      if (!read) throw new Error(res.error ?? "The client's answers could not be read.");
      setRows(read.questionnaires);
    } catch (e) {
      setProblem(failureSentence(e, "The client's answers could not be read. Please try again.", "read"));
    }
  }, [clientId, purpose]);
  useEffect(() => { if (mayRead) void load(); }, [mayRead, load]);

  if (!mayRead) return <p className="text-sm text-ps-label">Your access does not include the client portal, where a client answers questions.</p>;
  const page = `/client-portal/?client=${encodeURIComponent(clientId)}&tab=questions`;
  if (problem) return <div className="space-y-3"><Callout tone="problem">{problem}</Callout><Button variant="outline" size="sm" onClick={() => load()}>Try again</Button></div>;
  if (!rows) return <LoadingRegion label="Loading the client's answers"><SkeletonText lines={4} /></LoadingRegion>;
  if (!rows.length) return <EmptyState title="No questions sent yet" description={purpose === "itr" ? "Send the client the income-tax season list and their answers appear here." : "Send the client the month's GST list and their answers appear here."} action={<EmptyStateActions><EmptyStateAction label="Send questions" href={page} requires={["portal", "write"]} /></EmptyStateActions>} />;
  return (
    <div className="space-y-4">
      <div className="flex justify-end"><Link href={page} className="text-xs text-link hover:underline">Send questions, or ask again</Link></div>
      {rows.map((r) => <AnsweredQuestions key={r.id} one={r} canTick={can("task", "write")} onChanged={() => { void load(); }} />)}
    </div>
  );
}
