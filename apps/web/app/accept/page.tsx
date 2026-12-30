"use client";

// The public document acceptance page (POST-A-202): a client opens the link their CA sent, reads the document and accepts or declines
// it once. No sign-in: the token in the link is the credential, and only the public backend routes are called. No Supabase/auth context
// is imported here. The page says what kind of acceptance this is and what is recorded with it.

import { Button } from "@/components/ui/button";
import { Input, Textarea } from "@/components/ui/field";
import { useEffect, useState } from "react";
import { AlertCircle, CheckCircle2, FileText, Loader2, XCircle } from "lucide-react";
import { formatDate, formatDateTime } from "@/lib/dates/format";
import { FrontDoor } from "@/components/FrontDoor";
import { PlainFailure, failureSentence, fetchBounded, jsonPlain, notOursSentence, type UntypedJson } from "@/lib/api/failureSentence";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import type { Body } from "@/lib/api/contract";

const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

type Acceptance = {
  document_name: string | null;
  recipient_name: string | null;
  firm_name: string;
  status: string | null;
  expires_on: string | null;
  expired: boolean;
  accepted_at: string | null;
  accepted_by_name: string | null;
  declined_at: string | null;
  kind: string;
  view_url?: string | null;
};

export default function AcceptPage() {
  const [token, setToken] = useState<string | null>(null);
  const [proposal, setProposal] = useState<Acceptance | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [couldNotReach, setCouldNotReach] = useState(false);
  const [name, setName] = useState("");
  const [consent, setConsent] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [actionErr, setActionErr] = useState<string | null>(null);
  const [showDecline, setShowDecline] = useState(false);
  const [reason, setReason] = useState("");

  useEffect(() => {
    const t = new URLSearchParams(window.location.search).get("t");
    if (!t) {
      setError("This link is missing its token. Please use the link your CA sent.");
      setLoading(false);
      return;
    }
    setToken(t);
    fetchBounded(`${API}/api/public/document-acceptance/${encodeURIComponent(t)}`, undefined, "read")
      .then(async (r) => {
        const j = await jsonPlain<UntypedJson>(r, "read");
        if (j === null) throw new PlainFailure("not_ours", notOursSentence("read"));
        if (!r.ok || !j?.success) throw new Error(j?.error || j?.detail || "This link is invalid or no longer works.");
        setProposal(j.data as Acceptance);
      })
      .catch((e) => { setCouldNotReach(e instanceof PlainFailure); setError(failureSentence(e, "Unable to load this document.", "read")); })
      .finally(() => setLoading(false));
  }, []);

  async function post(path: string, body: object) {
    if (!token) return;
    setSubmitting(true);
    setActionErr(null);
    try {
      const r = await fetchBounded(`${API}/api/public/document-acceptance/${encodeURIComponent(token)}${path}`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
      }, "write");
      const j = await jsonPlain<UntypedJson>(r, "write");
      if (j === null) throw new PlainFailure("not_ours", notOursSentence("write"));
      if (!r.ok || !j?.success) throw new Error(j?.error || j?.detail || "Something went wrong. Please try again.");
      setProposal(j.data as Acceptance);
    } catch (e) {
      setActionErr(failureSentence(e, "Something went wrong.", "write"));
    } finally {
      setSubmitting(false);
    }
  }

  const answerable = proposal?.status === "sent" && !proposal.expired;

  return (
    <FrontDoor width="letter" card={false} mark={false}>
      <div className="mb-4 flex items-center justify-center gap-2 text-white">
        <FileText size={18} />
        <span className="text-sm font-medium">Document to accept</span>
      </div>

      {loading && (
        <LoadingRegion label="Loading the document" className="rounded-xl border border-ps-border bg-white p-10" noticeClassName="justify-center text-center">
          <SkeletonText lines={3} />
        </LoadingRegion>
      )}

      {!loading && error && (
        <div className="rounded-xl border border-state-problem-border bg-white p-8 text-center">
          <AlertCircle size={32} className="mx-auto mb-3 text-state-problem" />
          <h1 className="text-lg font-semibold text-ps-ink">{couldNotReach ? "The document could not be loaded" : "Link unavailable"}</h1>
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
            <h1 className="text-lg font-semibold text-ps-ink">{proposal.document_name}</h1>
            <p className="mt-0.5 text-sm text-ps-hint">from {proposal.firm_name}{proposal.recipient_name ? `, for ${proposal.recipient_name}` : ""}</p>
          </div>
          <div className="space-y-5 p-4 sm:p-6">
            {proposal.status === "accepted" && (
              <div className="flex items-start gap-3 rounded-lg border border-state-ready-border bg-state-ready-surface px-4 py-3">
                <CheckCircle2 size={20} className="mt-0.5 shrink-0 text-state-ready" />
                <p className="text-sm text-state-ready">
                  Accepted by {proposal.accepted_by_name || "you"}{proposal.accepted_at ? ` on ${formatDateTime(proposal.accepted_at)}` : ""}.
                  {" "}{proposal.firm_name} keeps a signed copy.
                </p>
              </div>
            )}
            {proposal.status === "declined" && (
              <div className="flex items-start gap-3 rounded-lg border border-state-problem-border bg-state-problem-surface px-4 py-3">
                <XCircle size={20} className="mt-0.5 shrink-0 text-state-problem" />
                <p className="text-sm text-state-problem">
                  You declined this document{proposal.declined_at ? ` on ${formatDateTime(proposal.declined_at)}` : ""}. If this was a mistake,
                  please contact {proposal.firm_name}.
                </p>
              </div>
            )}
            {proposal.status === "withdrawn" && (
              <p className="text-sm text-ps-label">{proposal.firm_name} has withdrawn this request.</p>
            )}
            {proposal.expired && proposal.status === "sent" && (
              <div className="flex items-start gap-3 rounded-lg border border-state-attention-border bg-state-attention-surface px-4 py-3">
                <AlertCircle size={20} className="mt-0.5 shrink-0 text-state-attention" />
                <p className="text-sm text-state-attention">
                  This link worked until {proposal.expires_on ? formatDate(proposal.expires_on) : "an earlier date"}. Please ask {proposal.firm_name} for a new one.
                </p>
              </div>
            )}
            {proposal.view_url && (
              <a href={proposal.view_url} target="_blank" rel="noopener noreferrer"
                className="inline-flex items-center gap-1.5 rounded-lg border border-ps-border-strong px-4 py-2 text-sm font-medium text-link hover:bg-ps-bg">
                <FileText size={14} /> Open the document to read it
              </a>
            )}
            <p className="text-xs text-ps-label">{proposal.kind}</p>

            {answerable && (
              <div className="space-y-4 border-t border-ps-border pt-5">
                {!showDecline ? (
                  <>
                    <div>
                      <label htmlFor="accept-name" className="mb-1 block text-sm font-medium text-ps-body">Your full name</label>
                      <Input id="accept-name" value={name} onChange={(e) => setName(e.target.value)} maxLength={200}
                        className="border-ps-border-strong" />
                    </div>
                    <label className="flex items-start gap-2 text-sm text-ps-body">
                      <input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)}
                        className="mt-0.5 h-4 w-4 rounded border-ps-border-strong text-brand focus:ring-brand" />
                      <span>I have read this document and <strong>accept it</strong>.</span>
                    </label>
                    {actionErr && (
                      <div role="alert" className="flex items-start gap-2 rounded-lg border border-state-problem-border bg-state-problem-surface px-3 py-2 text-sm text-state-problem">
                        <AlertCircle size={14} className="mt-0.5 shrink-0" />{actionErr}
                      </div>
                    )}
                    <div className="flex flex-wrap gap-2">
                      <Button variant="plain" size="none" spinner={false} disabled={submitting || !name.trim() || !consent}
                        onClick={() => post("/accept", { name: name.trim(), consent } satisfies Body<"POST /api/public/document-acceptance/{token}/accept">)}
                        className="flex items-center gap-1.5 rounded-lg bg-gold px-5 py-2.5 text-sm font-medium text-brand-dark hover:bg-gold-hover disabled:opacity-50">
                        {submitting ? <Loader2 size={14} className="animate-spin" /> : <CheckCircle2 size={14} />}
                        Accept the document
                      </Button>
                      <button disabled={submitting} onClick={() => { setShowDecline(true); setActionErr(null); }}
                        className="rounded-lg border border-ps-border-strong px-4 py-2.5 text-sm font-medium text-ps-label hover:bg-ps-bg disabled:opacity-50">
                        Decline
                      </button>
                    </div>
                    <p className="text-xs text-ps-hint">Your name, the date and time, your IP address and your browser are recorded with the acceptance.</p>
                  </>
                ) : (
                  <div className="space-y-3">
                    <label htmlFor="accept-reason" className="block text-sm font-medium text-ps-body">Reason (optional)</label>
                    <Textarea id="accept-reason" value={reason} onChange={(e) => setReason(e.target.value)} rows={3} maxLength={2000}
                      className="border-ps-border-strong" />
                    {actionErr && <p role="alert" className="text-sm text-state-problem">{actionErr}</p>}
                    <div className="flex flex-wrap gap-2">
                      <Button variant="plain" size="none" spinner={false} disabled={submitting}
                        onClick={() => post("/decline", { reason: reason.trim() || null } satisfies Body<"POST /api/public/document-acceptance/{token}/decline">)}
                        className="rounded-lg border border-state-problem-border bg-white px-4 py-2.5 text-sm font-medium text-state-problem hover:bg-state-problem-surface disabled:opacity-50">
                        Decline the document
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
