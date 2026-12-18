"use client";

/**
 * A person's rights over their data, on a portal (POST-B-261; DPDP Rules 2025, rules 9 and 14).
 *
 * Shows what the firm publishes, in the firm's own words (how to make a request, the details that identify the person, who answers
 * questions about how their data is used, and the period in which a grievance is answered), or the server's sentence that the firm
 * has published nothing yet. On the client portal it also lets the person send a request, which lands in the firm's register; the
 * employee portal is read-only but for the tax declaration (the owner's decision of 14-09-2026), so there the panel shows the notice,
 * which names the firm's means, and no form. NO IDS ARE SENT for who is asking: the server takes the person, their company and the
 * address they sign in with from the session.
 */
import { useCallback, useEffect, useState } from "react";
import { ShieldCheck } from "lucide-react";
import type { ApiResp, DataPrincipalRequestKind, PortalDataRequestBody, PortalDataRequestSent, PortalDataRights } from "@/lib/api";
import { objectOrNull } from "@/lib/api/shape";
import { formatDate } from "@/lib/dates/format";
import { Button } from "@/components/ui/button";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";

export const PORTAL_REQUEST_KINDS: { kind: DataPrincipalRequestKind; label: string }[] = [
  { kind: "access", label: "See the data held about me" },
  { kind: "correction", label: "Correct or update my data" },
  { kind: "erasure", label: "Erase my data" },
  { kind: "grievance", label: "Make a complaint (a grievance)" },
  { kind: "consent_withdrawn", label: "Withdraw my consent" },
  { kind: "nomination", label: "Nominate someone to act for me" },
];

export function DataRightsTab({ load, send }: {
  load: () => Promise<ApiResp<PortalDataRights>>;
  /** Absent on the employee portal, which takes no request: the notice names the firm's means instead. */
  send?: (body: PortalDataRequestBody) => Promise<ApiResp<PortalDataRequestSent>>;
}) {
  const [view, setView] = useState<PortalDataRights | null>(null);
  // A notice that could not be read is not an unpublished one: it says so, with a way to try again.
  const [failed, setFailed] = useState("");
  const [kind, setKind] = useState<DataPrincipalRequestKind>("access");
  const [about, setAbout] = useState("");
  const [sending, setSending] = useState(false);
  const [sendError, setSendError] = useState("");
  const [sent, setSent] = useState<PortalDataRequestSent | null>(null);

  const read = useCallback(async () => {
    setFailed("");
    try {
      const res = await load();
      const got = res?.success ? objectOrNull<PortalDataRights>(res.data) : null;
      if (!got) throw new Error(res?.error ?? "What your firm publishes about your data did not load.");
      setView(got);
    } catch (e) {
      setView(null);
      setFailed(e instanceof Error ? e.message : "What your firm publishes about your data did not load.");
    }
  }, [load]);

  useEffect(() => { void read(); }, [read]);

  async function submit() {
    if (sending || !send) return;
    if (!about.trim()) { setSendError("Tell your firm what you are asking for."); return; }
    setSending(true); setSendError("");
    try {
      const res = await send({ kind, about: about.trim() });
      const got = res?.success ? objectOrNull<PortalDataRequestSent>(res.data) : null;
      if (!got) { setSendError(res?.error ?? "Your request was not sent. Try again."); return; }
      setSent(got); setAbout("");
    } catch (e) {
      setSendError(e instanceof Error ? e.message : "Your request was not sent. Try again.");
    } finally {
      setSending(false);
    }
  }

  return (
    <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
      <div className="px-5 py-4 border-b border-ps-border">
        <h2 className="text-sm font-semibold text-ps-ink flex items-center gap-2">
          <ShieldCheck size={15} className="text-ps-label" />
          Your data
        </h2>
        <p className="text-2xs text-ps-hint mt-0.5">
          How to ask your firm to show, correct or erase the personal data it holds about you, or to make a complaint about it.
        </p>
      </div>
      {failed ? (
        <div className="px-5 py-4">
          <p role="alert" className="text-sm text-state-problem">{failed}</p>
          <Button type="button" size="sm" variant="outline" className="mt-2" onClick={() => { void read(); }}>Try again</Button>
        </div>
      ) : view === null ? (
        <LoadingRegion label="Loading what your firm publishes about your data" noticeClassName="justify-center text-center px-5">
          <SkeletonText lines={3} className="p-5" />
        </LoadingRegion>
      ) : (
        <>
          <div className="px-5 py-4 space-y-3 text-sm border-b border-ps-border">
            {view.published ? (
              <dl className="space-y-3">
                <div>
                  <dt className="text-2xs uppercase tracking-wide text-ps-hint">How to make a request</dt>
                  <dd className="mt-0.5 text-ps-body whitespace-pre-line">{view.request_means}</dd>
                </div>
                {view.identifying_particulars && (
                  <div>
                    <dt className="text-2xs uppercase tracking-wide text-ps-hint">Details that identify you</dt>
                    <dd className="mt-0.5 text-ps-body whitespace-pre-line">{view.identifying_particulars}</dd>
                  </div>
                )}
                <div>
                  <dt className="text-2xs uppercase tracking-wide text-ps-hint">Questions about how your data is used</dt>
                  <dd className="mt-0.5 text-ps-body whitespace-pre-line">{view.questions_contact}</dd>
                </div>
                <p className="text-ps-body">{view.sentence}</p>
              </dl>
            ) : (
              <p className="text-ps-body">{view.sentence}</p>
            )}
          </div>
          {!send ? (
            <p className="px-5 py-4 text-sm text-ps-body">
              To ask about your data, use the way your firm names above{view.published ? "" : ", or ask your employer"}.
            </p>
          ) : (
          <div className="px-5 py-4 space-y-3">
            <h3 className="text-sm font-semibold text-ps-ink">Send your firm a request</h3>
            <label className="block text-xs text-ps-label">What you are asking for
              <select value={kind} onChange={(e) => setKind(e.target.value as DataPrincipalRequestKind)}
                      className="mt-1 block w-full text-sm border border-ps-border rounded-md px-2 py-1.5">
                {PORTAL_REQUEST_KINDS.map((k) => <option key={k.kind} value={k.kind}>{k.label}</option>)}
              </select>
            </label>
            <label className="block text-xs text-ps-label">Tell your firm what it is about
              <textarea value={about} onChange={(e) => setAbout(e.target.value)} maxLength={2000} rows={3}
                        className="mt-1 block w-full text-sm border border-ps-border rounded-md px-2 py-1.5" />
            </label>
            <p className="text-2xs text-ps-hint">Your firm answers at the email address you sign in with.</p>
            <Button type="button" disabled={sending} onClick={() => submit()}>
              {sending ? "Sending…" : "Send the request"}
            </Button>
            {sendError && <p role="alert" className="text-xs text-state-problem">{sendError}</p>}
            {sent && (
              <p role="status" className="text-sm text-state-ready">
                Your request was sent on {formatDate(sent.received_on)}.
                {sent.kind === "grievance" && sent.respond_by ? ` Your firm is to answer it by ${formatDate(sent.respond_by)}.` : ""}
              </p>
            )}
          </div>
          )}
        </>
      )}
    </div>
  );
}
