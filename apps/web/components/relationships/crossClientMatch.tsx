"use client";

/**
 * A person at two of the firm's clients, said one way on the three screens that show it (24-12-2026).
 *
 * WHY IT IS ONE MODULE. The Cross-Client Matches page, the Intelligence page's tab and a person's own page each wrote their own idea of what a match holds, and none of
 * the three was what the server sends: one printed the person's id for their name, one the two clients' ids, one "undefined%", and Confirm and Reject either sent a
 * request the server does not take or never appeared. The type is the server's (`CrossClientMatch`, lib/api) and the words are here.
 */
import { usePermissions } from "@/lib/auth/AuthContext";
import { CheckCircle, XCircle } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import type { CrossClientMatch } from "@/lib/api";

const UNREAD = "whose name could not be read";

/** What the two records have in common. */
export function sharedWords(m: Pick<CrossClientMatch, "match_type">): string {
  return m.match_type === "pan" ? "Same PAN" : m.match_type === "email" ? "Same email address" : `Same ${m.match_type.replaceAll("_", " ")}`;
}

export const personOf = (m: CrossClientMatch): string => m.entity_name ?? `A person ${UNREAD}`;
export const clientsOf = (m: CrossClientMatch): string => `${m.client_a_name ?? `a client ${UNREAD}`} and ${m.client_b_name ?? `a client ${UNREAD}`}`;

const SAID = { pending: "Pending", confirmed: "Confirmed", rejected: "Rejected" } as const;
const COLOUR = {
  pending: "bg-state-attention-surface text-state-attention",
  confirmed: "bg-state-ready-surface text-state-ready",
  rejected: "bg-state-problem-surface text-state-problem",
} as const;

export function MatchStatus({ status }: { status: CrossClientMatch["status"] }) {
  return <Badge className={COLOUR[status] ?? COLOUR.pending}>{SAID[status] ?? SAID.pending}</Badge>;
}

interface MatchReviewProps { match: CrossClientMatch; busy: boolean; onReview: (id: string, confirmed: boolean) => Promise<void> }

/** Confirm and Reject, for a match nobody has reviewed. `onReview` sends the answer and says a failure on the screen. */
export function MatchReview({ match, busy, onReview }: MatchReviewProps) {
  // `PATCH /api/relationships/cross-client-matches/{id}/review` asks `client` `write`.
  const mayReview = usePermissions().can("client", "write");
  if (match.status !== "pending" || !mayReview) return null;
  const about = `${personOf(match)}, at ${clientsOf(match)}`;
  return (
    <div className="flex gap-2 shrink-0">
      <Button variant="plain" size="none" spinner={false} disabled={busy} aria-label={`Confirm: ${about}`} onClick={() => onReview(match.id, true)}
        className="flex items-center gap-1 px-3 py-1.5 rounded-lg bg-state-ready-surface text-state-ready hover:bg-state-ready-hover text-xs font-medium transition-colors disabled:opacity-50 border border-state-ready-border">
        <CheckCircle className="w-3.5 h-3.5" aria-hidden />
        Confirm
      </Button>
      <Button variant="plain" size="none" spinner={false} disabled={busy} aria-label={`Reject: ${about}`} onClick={() => onReview(match.id, false)}
        className="flex items-center gap-1 px-3 py-1.5 rounded-lg bg-state-problem-surface text-state-problem hover:bg-state-problem-hover text-xs font-medium transition-colors disabled:opacity-50 border border-state-problem-border">
        <XCircle className="w-3.5 h-3.5" aria-hidden />
        Reject
      </Button>
    </div>
  );
}
