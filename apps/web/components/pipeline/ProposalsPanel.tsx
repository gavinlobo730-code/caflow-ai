"use client";

/**
 * Fee proposals on the Pipeline (POST-A-201): the firm writes a proposal for a lead, makes the link the client accepts it through,
 * and sees what became of it. The link is shown once, in the answer that made it: the server keeps only its hash, so it cannot be
 * shown again, and making a new one stops the earlier link working. The amount is read by the one rupee reader; the validity is a
 * number of days the server turns into the Indian day.
 */
import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { Copy, FileText, Link2, Plus } from "lucide-react";
import { api, type Proposal } from "@/lib/api";
import { arrayOrEmpty } from "@/lib/api/shape";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Modal } from "@/components/ui/modal";
import { Field, Input } from "@/components/ui/field";
import { NewProposalDialog } from "@/components/pipeline/NewProposalDialog";
import { ProposalAnswerDialog } from "@/components/pipeline/ProposalAnswerDialog";
import { feeWords } from "@/lib/practice/proposalOffer";
import { failureSentence } from "@/lib/api/failureSentence";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { formatDate } from "@/lib/dates/format";
import { usePermissions } from "@/lib/auth/AuthContext";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { statusWords } from "@/lib/text/statusWords";

const STATUS_CLASS: Record<Proposal["status"], string> = {
  Draft: "bg-ps-muted text-ps-label",
  Sent: "bg-ps-muted text-ps-body",
  Accepted: "bg-state-ready-surface text-state-ready",
  Rejected: "bg-state-problem-surface text-state-problem",
  Expired: "bg-state-attention-surface text-state-attention",
};

/** What was accepted, or the fee, or how many prices the client chooses from. */
function whatItAsks(p: Proposal): string {
  if (p.accepted_option) return feeWords(p.accepted_option.fee_paise, p.accepted_option.how_often);
  const options = p.options ?? [];
  if (options.length > 1) return `${options.length} options, from ${feeWords(Math.min(...options.map((o) => o.fee_paise)), null)}`;
  return feeWords(p.fee_paise ?? p.total_value_paise ?? 0, options[0]?.how_often ?? p.how_often);
}

export function ProposalsPanel({ leads }: { leads: { id: string; label: string }[] }) {
  const { can } = usePermissions();
  const mayWrite = can("client", "write");
  const [rows, setRows] = useState<Proposal[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const [shownLink, setShownLink] = useState<{ id: string; link: string | null; note: string } | null>(null);
  const [linking, setLinking] = useState<Proposal | null>(null);
  const [answering, setAnswering] = useState<Proposal | null>(null);
  const [mailTo, setMailTo] = useState("");
  const { flight } = useSingleFlight();

  const load = useCallback(async () => {
    try {
      const res = await api.proposals.list();
      if (res && res.success === false) throw new Error(res.error || "The proposals could not be read.");
      setRows(arrayOrEmpty<Proposal>(res?.data));
      setError(null);
    } catch (e) {
      setRows([]);
      setError(e instanceof Error ? e.message : "The proposals could not be read.");
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  const makeLink = async (p: Proposal) => {
    setError(null);
    try {
      const res = await api.proposals.makeLink(p.id, mailTo.trim());
      if (!res?.success || !res.data) throw new Error(res?.error || "The link could not be made.");
      setShownLink({ id: p.id, link: res.data.link, note: res.data.note });
      setLinking(null);
      await load();
    } catch (e) {
      setLinking(null);
      setError(failureSentence(e, "The link could not be made.", "write"));
    }
  };

  const writeLetter = async (p: Proposal) => {
    setError(null);
    try {
      const res = await api.proposals.writeLetter(p.id);
      if (!res?.success) throw new Error(res?.error || "The letter could not be drafted.");
      await load();
    } catch (e) {
      setError(failureSentence(e, "The letter could not be drafted.", "write"));
    }
  };

  const leadName = (id: string | null) => leads.find((l) => l.id === id)?.label ?? null;

  return (
    <section className="rounded-xl border border-ps-border bg-white shadow-sm" data-proposals="">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-ps-border px-4 py-3">
        <div>
          <p className="text-sm font-semibold text-ps-ink">Proposals</p>
          <p className="text-xs text-ps-label">A fee proposal goes to the client as a link they accept or decline once.</p>
        </div>
        {mayWrite && (
          <Button size="sm" onClick={() => setCreating(true)} className="gap-1.5"><Plus size={14} /> New proposal</Button>
        )}
      </div>
      {error && <div className="px-4 pt-3"><Callout tone="problem">{error}</Callout></div>}
      {shownLink && (
        <div className="m-4 rounded-lg border border-ps-border bg-ps-bg p-3" role="status">
          {shownLink.link ? (
            <>
              <p className="text-xs font-semibold text-ps-body">The link for the client</p>
              <div className="mt-1 flex flex-wrap items-center gap-2">
                <code className="min-w-0 flex-1 break-all rounded bg-white px-2 py-1 text-xs text-ps-ink">{shownLink.link}</code>
                <Button size="sm" variant="outline" className="gap-1"
                  onClick={() => navigator.clipboard.writeText(shownLink.link ?? "").catch((e) => setError(e instanceof Error ? e.message : "The link could not be copied; select it and copy it by hand."))}>
                  <Copy size={12} /> Copy
                </Button>
              </div>
            </>
          ) : null}
          <p className="mt-1 text-xs text-ps-label">{shownLink.note}</p>
          <button onClick={() => setShownLink(null)} className="mt-1 text-xs text-link hover:underline">I have copied it</button>
        </div>
      )}
      {rows === null ? (
        <LoadingRegion label="Reading the proposals" className="px-4 py-6"><SkeletonText lines={3} /></LoadingRegion>
      ) : rows.length === 0 ? (
        <p className="px-4 py-6 text-sm text-ps-hint">Proposals the firm writes are listed here with what became of each.</p>
      ) : (
        <ul className="divide-y divide-ps-border">
          {rows.map((p) => (
            <li key={p.id} className="flex flex-col gap-2 px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
              <div className="min-w-0">
                <p className="text-sm font-medium text-ps-ink">{p.title}</p>
                <p className="text-xs text-ps-label">
                  {[p.proposal_no, leadName(p.lead_id), whatItAsks(p),
                    p.valid_until ? `valid until ${formatDate(p.valid_until)}` : null].filter(Boolean).join(" · ")}
                </p>
                <div className="mt-1 flex flex-wrap items-center gap-2">
                  <span className={`rounded-full px-2 py-0.5 text-3xs font-semibold ${STATUS_CLASS[p.status] ?? STATUS_CLASS.Draft}`}>{statusWords(p.status)}</span>
                  {p.status === "Sent" && <span className="text-3xs text-ps-hint">{p.viewed_at ? "Opened by the client" : "Not opened yet"}</span>}
                  {p.status === "Accepted" && p.accepted_by_name && <span className="text-3xs text-ps-hint">Accepted by {p.accepted_by_name}</span>}
                  {p.letter && (
                    <Link href="/engagements/" className="text-3xs text-link hover:underline">Letter {p.letter.number}: {p.letter.status.toLowerCase()}</Link>
                  )}
                  {p.billing && <span className="text-3xs text-ps-hint">{p.billing.started_at ? "Billing has started" : "Billing starts when the letter is signed"}</span>}
                </div>
              </div>
              {can("engagement", "write") && p.status === "Accepted" && !p.letter && (
                <Button size="sm" variant="outline" className="gap-1" flight={flight} onClick={() => writeLetter(p)}><FileText size={12} /> Draft the letter</Button>
              )}
              {mayWrite && p.status === "Sent" && <Button size="sm" variant="outline" onClick={() => setAnswering(p)}>Record their answer</Button>}
              {mayWrite && (p.status === "Draft" || p.status === "Sent") && (
                <Button size="sm" variant="outline" className="gap-1" onClick={() => { setMailTo(p.link_emailed_to ?? ""); setLinking(p); }}>
                  <Link2 size={12} /> {p.status === "Draft" ? "Make the link" : "Make a new link"}
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}
      {linking && (
        <Modal title={linking.status === "Draft" ? "Send the proposal" : "Make a new link"} onClose={() => setLinking(null)} maxWidthClass="max-w-md"
          footer={<div className="flex flex-wrap justify-end gap-2"><Button variant="outline" onClick={() => setLinking(null)}>Cancel</Button>
            <Button flight={flight} onClick={() => makeLink(linking)}>{mailTo.trim() ? "Make the link and mail it" : "Make the link"}</Button></div>}>
          <div className="grid gap-3 text-sm text-ps-body">
            <p>The client opens the link to read the proposal and accepts or declines it once.{linking.status === "Sent" ? " A new link stops the one sent before." : ""}</p>
            <Field label="Mail it to (optional)" hint="Leave it empty to copy the link and send it yourself.">
              <Input type="email" value={mailTo} onChange={(e) => setMailTo(e.target.value)} maxLength={254} />
            </Field>
          </div>
        </Modal>
      )}
      {answering && <ProposalAnswerDialog proposal={answering} onClose={() => setAnswering(null)} onSaved={() => { setAnswering(null); load(); }} />}
      {creating && <NewProposalDialog leads={leads} onClose={() => setCreating(false)} onSaved={() => { setCreating(false); load(); }} />}
    </section>
  );
}
