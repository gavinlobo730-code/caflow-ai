"use client";

import { useEffect, useMemo, useState } from "react";
import { FileText, Plus } from "lucide-react";
import { Card, CardContent } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Callout, StatutoryNotes } from "@/components/ui/callout";
import { EmptyState } from "@/components/ui/states";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { formatDate } from "@/lib/dates/format";
import { formatPaise, NO_FIGURE } from "@/lib/money/format";
import { api } from "@/lib/api";
import type { RelatedParty, RelatedPartyDisclosure } from "@/lib/api";
import { objectWithLists } from "@/lib/api/shape";

/**
 * A client's AS 18 related party disclosure (apps/api/domain/related_party/disclosure.py, served by
 * GET /api/relationships/related-party-report): the client's Related Parties page draws it above the roles it is built from,
 * and Reports draws it to read, with the loans flagged under Companies Act s.185 listed (the owner's rule of 11-12-2026, IST,
 * that a report opens inside Reports). Every figure and every sentence is the server's; this draws them.
 */
const STANDING_STYLE: Record<string, string> = {
  included: "bg-state-ready-surface text-state-ready",
  excluded: "bg-ps-muted text-ps-label",
  undetermined: "bg-state-attention-surface text-state-attention",
};

export function RelatedPartyDisclosureCard({ note, onLinkEntity, couldNotLoad = "The disclosure could not be loaded. The roles below are still current." }: {
  note: RelatedPartyDisclosure | null;
  /** The page's Link Entity, offered where the note is empty; Reports, which reads, passes none. */
  onLinkEntity?: () => void;
  couldNotLoad?: string;
}) {
  const included = useMemo(
    () => (note?.parties ?? []).filter((p) => p.standing === "included"),
    [note]
  );
  const undetermined = useMemo(
    () => (note?.parties ?? []).filter((p) => p.standing === "undetermined"),
    [note]
  );

  return (
      <Card>
        <CardContent className="p-5 space-y-4">
          <div className="flex items-center justify-between gap-3">
            <h2 className="flex items-center gap-2 text-sm font-semibold text-brand">
              <FileText size={13} /> AS 18 related party disclosure
            </h2>
            {note && (
              <Badge className={note.disclosure_required
                ? "bg-state-attention-surface text-state-attention text-3xs"
                : "bg-ps-muted text-ps-label text-3xs"}>
                {note.disclosure_required ? "Disclosure required" : "No related party identified"}
              </Badge>
            )}
          </div>

          {!note ? (
            <p className="text-xs text-ps-hint">
              {couldNotLoad}
            </p>
          ) : included.length === 0 ? (
            <EmptyState
              className="py-6"
              title="No related party has been identified for this client yet"
              description="Link the directors, partners or shareholders with Link Entity and the note builds itself."
              action={
                onLinkEntity ? (
                  <EmptyStateActions>
                    <EmptyStateAction requires={["client", "write"]} icon={<Plus size={14} />} label="Link Entity" onClick={onLinkEntity} />
                  </EmptyStateActions>
                ) : undefined
              }
            />
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-xs">
                <thead>
                  <tr className="text-left text-3xs uppercase tracking-wide text-ps-label border-b border-ps-border bg-ps-bg">
                    <th className="pb-2 pr-3 font-medium">Party</th>
                    <th className="pb-2 pr-3 font-medium">Relationship</th>
                    <th className="pb-2 pr-3 font-medium text-right">Sales</th>
                    <th className="pb-2 pr-3 font-medium text-right">Purchases</th>
                    <th className="pb-2 pr-3 font-medium text-right">Receivable</th>
                    <th className="pb-2 font-medium text-right">Payable</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-ps-border">
                  {included.map((p) => <PartyRow key={p.entity_id + p.role} party={p} />)}
                </tbody>
              </table>
            </div>
          )}

          {undetermined.length > 0 && (
            <div className="rounded-lg border border-state-attention-border bg-state-attention-surface p-3">
              <p className="text-3xs font-semibold uppercase tracking-wide text-state-attention mb-1.5">
                Not decided — held out of the note above
              </p>
              <ul className="space-y-1">
                {undetermined.map((p) => (
                  <li key={p.entity_id + p.role} className="text-2xs text-ps-label">
                    <span className="font-medium text-ps-ink">{p.name}</span>
                    {" · "}{p.role}{" — "}{p.reason}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {note && (note.section_185_loans ?? []).length > 0 && (
            <div className="flex flex-wrap gap-2">
              <Badge className="bg-state-problem-surface text-state-problem text-3xs">
                {note.section_185_loans.length} loan(s) flagged under Companies Act s.185
              </Badge>
            </div>
          )}

          {(note?.transfer_pricing ?? []).filter((t) => t.sentences.length > 0).map((t) => (
            <Callout key={t.financial_year} tone={t.above_documentation_threshold ? "attention" : "note"} title={`Transfer pricing, FY ${t.financial_year}`}>
              {t.sentences.map((line, i) => <p key={i}>{line}</p>)}
            </Callout>
          ))}

          {note && <StatutoryNotes gaps={note.gaps} caveats={note.notes} />}
        </CardContent>
      </Card>
  );
}

/** The loans the disclosure flags under Companies Act s.185, each with the party it was made to, where the note names it. */
export function Section185Loans({ note }: { note: RelatedPartyDisclosure }) {
  const loans = note.section_185_loans ?? [];
  const nameOf = (id: unknown) => note.parties.find((p) => p.entity_id === id)?.name ?? "A party not in the note";
  if (loans.length === 0) {
    return <p className="rounded-xl border border-ps-border bg-white px-5 py-10 text-center text-sm text-ps-label">No loan to this client&apos;s related parties is flagged under Companies Act s.185.</p>;
  }
  return (
    <div className="overflow-x-auto rounded-xl border border-ps-border bg-white shadow-sm">
      <table className="w-full text-sm">
        <thead>
          <tr className="bg-ps-bg text-left text-xs font-medium text-ps-label">
            <th className="px-4 py-2.5">Made to</th>
            <th className="px-4 py-2.5">Kind</th>
            <th className="px-4 py-2.5 text-right">Principal</th>
            <th className="px-4 py-2.5 text-right max-sm:hidden">Interest</th>
            <th className="px-4 py-2.5 max-sm:hidden">Sanctioned</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-ps-border">
          {loans.map((l, i) => (
            <tr key={String(l.id ?? i)}>
              <td className="px-4 py-2.5 text-ps-ink">{nameOf(l.entity_id)}</td>
              <td className="px-4 py-2.5 text-xs text-ps-label">{String(l.loan_type ?? "—")}</td>
              <td className="px-4 py-2.5 text-right tabular-nums">{typeof l.principal_paise === "number" ? formatPaise(l.principal_paise) : NO_FIGURE}</td>
              <td className="px-4 py-2.5 text-right tabular-nums max-sm:hidden">{typeof l.interest_rate === "number" ? `${l.interest_rate}%` : NO_FIGURE}</td>
              <td className="px-4 py-2.5 text-xs text-ps-label max-sm:hidden">{formatDate(typeof l.sanction_date === "string" ? l.sanction_date : null)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Reports' related party transactions or s.185 loans for one client: the disclosure, read once, drawn to read. */
export default function RelatedPartyReport({ clientId, part }: { clientId: string; part: "transactions" | "section-185" }) {
  const [note, setNote] = useState<RelatedPartyDisclosure | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    setNote(null); setFailed(null);
    api.relatedParties.disclosure(clientId)
      .then((res) => {
        if (!live) return;
        if (!res.success || !res.data) { setFailed(res.error || "The disclosure could not be read."); return; }
        setNote(objectWithLists<RelatedPartyDisclosure>(res.data, "parties", "section_185_loans", "gaps", "notes"));
      })
      .catch((e) => { if (live) setFailed(e instanceof Error ? e.message : "The disclosure could not be read."); });
    return () => { live = false; };
  }, [clientId]);
  if (failed) return <Callout tone="problem">{failed}</Callout>;
  if (!note) return <LoadingRegion label="Reading the related party disclosure"><SkeletonText lines={4} /></LoadingRegion>;
  return part === "transactions"
    ? <RelatedPartyDisclosureCard note={note} couldNotLoad="The disclosure could not be read." />
    : <Section185Loans note={note} />;
}

function PartyRow({ party }: { party: RelatedParty }) {
  const d = party.dealings;
  // NULL dealings means the party carries no PAN, so nothing could be matched
  // — that is UNKNOWN, not nil, and a zero here would read as "no dealings".
  const cell = (v: number | undefined) =>
    d ? formatPaise(v ?? 0) : NO_FIGURE;
  return (
    <tr className="hover:bg-ps-bg">
      <td className="py-2.5 pr-3">
        <span className="font-medium text-ps-ink">{party.name}</span>
        {party.pan && <span className="ml-2 font-mono text-3xs text-ps-hint">{party.pan}</span>}
      </td>
      <td className="py-2.5 pr-3">
        <Badge className={`${STANDING_STYLE[party.standing] ?? "bg-ps-muted text-ps-label"} text-3xs`}>
          {party.role}
        </Badge>
        {party.ownership_percent !== null && (
          <span className="ml-2 text-3xs text-ps-hint">{party.ownership_percent}%</span>
        )}
      </td>
      <td className="py-2.5 pr-3 text-right tabular-nums text-ps-body">{cell(d?.sales_paise)}</td>
      <td className="py-2.5 pr-3 text-right tabular-nums text-ps-body">{cell(d?.purchases_paise)}</td>
      <td className="py-2.5 pr-3 text-right tabular-nums text-ps-body">{cell(d?.receivable_paise)}</td>
      <td className="py-2.5 text-right tabular-nums text-ps-body">{cell(d?.payable_paise)}</td>
    </tr>
  );
}
