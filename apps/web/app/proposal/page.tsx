"use client";

// The public proposal page (POST-A-201): a client opens the link their CA sent, reads the proposal and accepts or declines it once.
// No sign-in: the token in the link is the credential, and only the public backend routes are called. No Supabase/auth context is
// imported here. What the server keeps on acceptance (name, time, address, browser) is said beside the button.

import { Button } from "@/components/ui/button";
import { Input, Textarea } from "@/components/ui/field";
import { useEffect, useState } from "react";
import { AlertCircle, CheckCircle2, FileText, Loader2, XCircle } from "lucide-react";
import { formatDate, formatDateTime } from "@/lib/dates/format";
import { formatPaise } from "@/lib/money/format";
import { FrontDoor } from "@/components/FrontDoor";
import { PlainFailure, failureSentence, fetchBounded, jsonPlain, notOursSentence, type UntypedJson } from "@/lib/api/failureSentence";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import type { Body } from "@/lib/api/contract";

const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

type Proposal = {
  proposal_no: string | null;
  title: string | null;
  scope_of_work: string | null;
  fee_paise: number | null;
  valid_until: string | null;
  status: string | null;
  firm_name: string;
  accepted_at: string | null;
  accepted_by_name: string | null;
  rejected_at: string | null;
  expired: boolean;
  /** Each price with how often it is charged, in the server's words; one where the proposal has a single fee. */
  options?: { id: string; name: string | null; detail: string | null; fee_words: string }[];
  accepted_option?: string | null;
  gst_note?: string | null;
};

export default function ProposalPage() {
  const [token, setToken] = useState<string | null>(null);
  const [proposal, setProposal] = useState<Proposal | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [couldNotReach, setCouldNotReach] = useState(false);
  const [name, setName] = useState("");
  const [consent, setConsent] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [actionErr, setActionErr] = useState<string | null>(null);
  const [showDecline, setShowDecline] = useState(false);
  const [reason, setReason] = useState("");
  const [option, setOption] = useState("");

  useEffect(() => {
    const t = new URLSearchParams(window.location.search).get("t");
    if (!t) {
      setError("This proposal link is missing its token. Please use the link your CA sent.");
      setLoading(false);
      return;
    }
    setToken(t);
    fetchBounded(`${API}/api/public/proposals/${encodeURIComponent(t)}`, undefined, "read")
      .then(async (r) => {
        const j = await jsonPlain<UntypedJson>(r, "read");
        if (j === null) throw new PlainFailure("not_ours", notOursSentence("read"));
        if (!r.ok || !j?.success) throw new Error(j?.error || j?.detail || "This proposal link is invalid or no longer works.");
        setProposal(j.data as Proposal);
      })
      .catch((e) => { setCouldNotReach(e instanceof PlainFailure); setError(failureSentence(e, "Unable to load this proposal.", "read")); })
      .finally(() => setLoading(false));
  }, []);

  async function post(path: string, body: object) {
    if (!token) return;
    setSubmitting(true);
    setActionErr(null);
    try {
      const r = await fetchBounded(`${API}/api/public/proposals/${encodeURIComponent(token)}${path}`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
      }, "write");
      const j = await jsonPlain<UntypedJson>(r, "write");
      if (j === null) throw new PlainFailure("not_ours", notOursSentence("write"));
      if (!r.ok || !j?.success) throw new Error(j?.error || j?.detail || "Something went wrong. Please try again.");
      setProposal(j.data as Proposal);
    } catch (e) {
      setActionErr(failureSentence(e, "Something went wrong.", "write"));
    } finally {
      setSubmitting(false);
    }
  }

  const answerable = proposal?.status === "Sent" && !proposal.expired;
  const options = proposal?.options ?? [];
  const several = options.length > 1;
  const agreed = options.find((o) => o.id === proposal?.accepted_option);

  return (
    <FrontDoor width="letter" card={false} mark={false}>
      <div className="mb-4 flex items-center justify-center gap-2 text-white">
        <FileText size={18} />
        <span className="text-sm font-medium">Fee proposal</span>
      </div>

      {loading && (
        <LoadingRegion label="Loading the proposal" className="rounded-xl border border-ps-border bg-white p-10" noticeClassName="justify-center text-center">
          <SkeletonText lines={3} />
        </LoadingRegion>
      )}

      {!loading && error && (
        <div className="rounded-xl border border-state-problem-border bg-white p-8 text-center">
          <AlertCircle size={32} className="mx-auto mb-3 text-state-problem" />
          <h1 className="text-lg font-semibold text-ps-ink">{couldNotReach ? "The proposal could not be loaded" : "Link unavailable"}</h1>
          <p className="mt-1 text-sm text-ps-label">{error}</p>
          {couldNotReach && (
            <button onClick={() => window.location.reload()}
              className="mt-4 rounded-lg border border-ps-border-strong px-4 py-2 text-sm font-medium text-ps-label hover:bg-ps-bg">
              Try again
            </button>
          )}
        </div>
      )}

      {!loading && proposal && (
        <div className="rounded-xl border border-ps-border bg-white shadow-sm">
          <div className="border-b border-ps-border px-4 py-4 sm:px-6">
            {proposal.proposal_no && <p className="font-mono text-2xs text-ps-hint">{proposal.proposal_no}</p>}
            <h1 className="text-lg font-semibold text-ps-ink">{proposal.title}</h1>
            <p className="mt-0.5 text-sm text-ps-hint">from {proposal.firm_name}</p>
          </div>
          <div className="space-y-5 p-4 sm:p-6">
            {proposal.status === "Accepted" && (
              <div className="flex items-start gap-3 rounded-lg border border-state-ready-border bg-state-ready-surface px-4 py-3">
                <CheckCircle2 size={20} className="mt-0.5 shrink-0 text-state-ready" />
                <p className="text-sm text-state-ready">
                  Accepted by {proposal.accepted_by_name || "you"}{proposal.accepted_at ? ` on ${formatDateTime(proposal.accepted_at)}` : ""}.
                  {" "}{proposal.firm_name} has been told and will send you the engagement letter to sign.
                </p>
              </div>
            )}
            {proposal.status === "Rejected" && (
              <div className="flex items-start gap-3 rounded-lg border border-state-problem-border bg-state-problem-surface px-4 py-3">
                <XCircle size={20} className="mt-0.5 shrink-0 text-state-problem" />
                <p className="text-sm text-state-problem">
                  You declined this proposal{proposal.rejected_at ? ` on ${formatDateTime(proposal.rejected_at)}` : ""}. If this was a
                  mistake, please contact {proposal.firm_name}.
                </p>
              </div>
            )}
            {proposal.expired && proposal.status === "Sent" && (
              <div className="flex items-start gap-3 rounded-lg border border-state-attention-border bg-state-attention-surface px-4 py-3">
                <AlertCircle size={20} className="mt-0.5 shrink-0 text-state-attention" />
                <p className="text-sm text-state-attention">
                  This proposal was valid until {proposal.valid_until ? formatDate(proposal.valid_until) : "an earlier date"} and can no
                  longer be accepted online. Please ask {proposal.firm_name} for a fresh one.
                </p>
              </div>
            )}

            <dl className="grid gap-3 text-sm sm:grid-cols-2">
              <div>
                <dt className="text-xs text-ps-label">{agreed ? "Fee accepted" : several ? "Fees proposed" : "Fee proposed"}</dt>
                <dd className="font-semibold text-ps-ink">
                  {agreed ? agreed.fee_words : several ? `Choose one of the ${options.length} below`
                    : options[0]?.fee_words ?? (proposal.fee_paise !== null ? formatPaise(proposal.fee_paise) : "—")}
                </dd>
                {proposal.gst_note && <dd className="text-2xs text-ps-hint">{proposal.gst_note}</dd>}
              </div>
              <div>
                <dt className="text-xs text-ps-label">Valid until</dt>
                <dd className="text-ps-ink">{proposal.valid_until ? formatDate(proposal.valid_until) : "No date given"}</dd>
              </div>
            </dl>
            {proposal.scope_of_work && (
              <div>
                <p className="text-xs text-ps-label">What the work covers</p>
                <p className="mt-1 whitespace-pre-wrap text-sm text-ps-body">{proposal.scope_of_work}</p>
              </div>
            )}

            {several && (
              <fieldset disabled={!answerable} className="space-y-2">
                <legend className="text-xs text-ps-label">{answerable ? "Choose one" : "What was offered"}</legend>
                {options.map((o) => (
                  <label key={o.id} className={`flex items-start gap-3 rounded-lg border px-4 py-3 text-sm ${(answerable ? option : proposal.accepted_option) === o.id ? "border-brand bg-brand-light" : "border-ps-border"}`}>
                    <input type="radio" name="proposal-option" value={o.id} checked={(answerable ? option : proposal.accepted_option) === o.id} onChange={() => setOption(o.id)} className="mt-0.5 h-4 w-4 text-brand" />
                    <span className="min-w-0">
                      <span className="block font-medium text-ps-ink">{o.name}</span>
                      <span className="block text-ps-body">{o.fee_words}</span>
                      {o.detail && <span className="mt-1 block whitespace-pre-wrap text-xs text-ps-label">{o.detail}</span>}
                    </span>
                  </label>
                ))}
              </fieldset>
            )}

            {answerable && (
              <div className="space-y-4 border-t border-ps-border pt-5">
                {!showDecline ? (
                  <>
                    <div>
                      <label htmlFor="proposal-name" className="mb-1 block text-sm font-medium text-ps-body">Your full name</label>
                      <Input id="proposal-name" value={name} onChange={(e) => setName(e.target.value)} maxLength={200}
                        className="border-ps-border-strong" />
                    </div>
                    <label className="flex items-start gap-2 text-sm text-ps-body">
                      <input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)}
                        className="mt-0.5 h-4 w-4 rounded border-ps-border-strong text-brand focus:ring-brand" />
                      <span>I have read this proposal and <strong>accept it and its fee</strong>.</span>
                    </label>
                    {actionErr && (
                      <div role="alert" className="flex items-start gap-2 rounded-lg border border-state-problem-border bg-state-problem-surface px-3 py-2 text-sm text-state-problem">
                        <AlertCircle size={14} className="mt-0.5 shrink-0" />{actionErr}
                      </div>
                    )}
                    <div className="flex flex-wrap gap-2">
                      <Button variant="plain" size="none" spinner={false} disabled={submitting || !name.trim() || !consent || (several && !option)}
                        onClick={() => post("/accept", { name: name.trim(), consent, option_id: several ? option : null } satisfies Body<"POST /api/public/proposals/{token}/accept">)}
                        className="flex items-center gap-1.5 rounded-lg bg-gold px-5 py-2.5 text-sm font-medium text-brand-dark hover:bg-gold-hover disabled:opacity-50">
                        {submitting ? <Loader2 size={14} className="animate-spin" /> : <CheckCircle2 size={14} />}
                        Accept the proposal
                      </Button>
                      <button disabled={submitting} onClick={() => { setShowDecline(true); setActionErr(null); }}
                        className="rounded-lg border border-ps-border-strong px-4 py-2.5 text-sm font-medium text-ps-label hover:bg-ps-bg disabled:opacity-50">
                        Decline
                      </button>
                    </div>
                    {several && !option && <p className="text-xs text-ps-label">Choose one of the options above first.</p>}
                    <p className="text-xs text-ps-hint">Your name, the date and time, your IP address and your browser are recorded with the acceptance.</p>
                  </>
                ) : (
                  <div className="space-y-3">
                    <label htmlFor="proposal-reason" className="block text-sm font-medium text-ps-body">Reason (optional)</label>
                    <Textarea id="proposal-reason" value={reason} onChange={(e) => setReason(e.target.value)} rows={3} maxLength={2000}
                      className="border-ps-border-strong" />
                    {actionErr && <p role="alert" className="text-sm text-state-problem">{actionErr}</p>}
                    <div className="flex flex-wrap gap-2">
                      <Button variant="plain" size="none" spinner={false} disabled={submitting}
                        onClick={() => post("/decline", { reason: reason.trim() || null } satisfies Body<"POST /api/public/proposals/{token}/decline">)}
                        className="rounded-lg border border-state-problem-border bg-white px-4 py-2.5 text-sm font-medium text-state-problem hover:bg-state-problem-surface disabled:opacity-50">
                        Decline the proposal
                      </Button>
                      <button disabled={submitting} onClick={() => setShowDecline(false)}
                        className="rounded-lg border border-ps-border-strong px-4 py-2.5 text-sm font-medium text-ps-label hover:bg-ps-bg">
                        Back
                      </button>
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>
        </div>
      )}
    </FrontDoor>
  );
}
