"use client";

import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/modal";
import { useEffect, useState } from "react";
import { Globe, Copy } from "lucide-react";
import { useClientNav, getCurrentFinancialYear } from "@/lib/workspace/ClientNavContext";
import { getSupabaseClient } from "@/lib/supabase/client";
import { getClient } from "@/lib/data/clients";
import { writeTimelineEvent } from "@/lib/services/timeline";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { failureSentence } from "@/lib/api/failureSentence";
import { api, type PortalContact } from "@/lib/api";
import type { Client } from "@/lib/types";
import { Callout } from "@/components/ui/callout";
import { Input } from "@/components/ui/field";
import { portalStatusBadge } from "@/lib/portal/badge";
import { portalInviteEmailFailureMessage } from "@/lib/portal/inviteError";
import { formatDate } from "@/lib/dates/format";
import { usePermissions } from "@/lib/auth/AuthContext";
import { statusWords } from "@/lib/text/statusWords";

export default function PortalPage() {
  // A timeline event records WHEN SOMETHING HAPPENED, so its financial year is
  // the one we are actually in. It used to be whatever year the client header
  // was set to, which meant browsing back to FY 2024-25 and then marking a
  // filing done today stamped the event into 2024-25 and hid it from this
  // year's feed. Nothing on this page is filtered by year, so there is no
  // picker to move here — only a wrong value to stop reading.
  const { clientId } = useClientNav();
  // The invite is offered only to someone its route admits (POST-A-447): a Reviewer reads the portal and may not invite
  // to it. Offered while permissions load, because the server is the one that refuses.
  const { can, resolved: permissionsResolved } = usePermissions();
  const mayInvite = !permissionsResolved || can("portal", "write");
  const [client, setClient] = useState<Client | null>(null);
  const [contacts, setContacts] = useState<PortalContact[]>([]);
  const [contactProblem, setContactProblem] = useState<string | null>(null);
  const [showInviteModal, setShowInviteModal] = useState(false);
  const [inviteEmail, setInviteEmail] = useState("");
  const [inviteSent, setInviteSent] = useState(false);
  const [inviteError, setInviteError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  // Distinguishes "fetch failed" from "client genuinely has no invited
  // portal contacts yet" — without this, both the client record fetch and
  // the contacts fetch failing silently rendered the page identically to
  // "not enabled — client cannot log in yet," with no indication anything
  // went wrong.
  const [pageLoadError, setPageLoadError] = useState<string | null>(null);

  // Direct Supabase read (was api.portal.listContacts → backend select("*")
  // on client_portal_users). EXPLICIT column list only — this table also has
  // invite_token (a live, single-use invite secret; see
  // migrations/153_secure_invite_flows.sql) and invite_expires_at. A
  // browser-side query is a different trust boundary than a backend JSON
  // response: never select("*") here, or a live invite token lands on the
  // client's JS heap / devtools / network tab for anyone with portal-page
  // access to this client. Confirmed unused by this page today — the only
  // frontend read of invite_token is the one-time value returned inline by
  // api.portal.inviteContact()'s POST response, used immediately to build
  // the magic-link URL below, never persisted into `contacts` state.
  async function loadContacts(id: string): Promise<PortalContact[] | null> {
    try {
      const supabase = getSupabaseClient();
      const { data, error } = await supabase
        .from("client_portal_users")
        .select("id, client_id, email, name, status, invited_at")
        .eq("client_id", id)
        .order("created_at", { ascending: false });
      if (error) return null;
      return data as PortalContact[];
    } catch {
      // null is "could not be read", and the caller below says so; an empty list is a client with no contacts.
      return null;
    }
  }

  useEffect(() => {
    if (!clientId || clientId === "_placeholder") return;
    async function load() {
      let clientFailed = false;
      const [c, contactsData] = await Promise.all([
        getClient(clientId).catch(() => { clientFailed = true; return null; }),
        loadContacts(clientId),
      ]);
      if (c) setClient(c);
      if (contactsData) {
        setContacts(contactsData);
      }
      setPageLoadError(
        clientFailed || contactsData === null
          ? "Couldn't load the client portal. Please try again."
          : null
      );
    }
    load();
  }, [clientId]);

  function handleOpenInvite() {
    setInviteEmail((client as (Client & { email?: string }) | null)?.email ?? "");
    setInviteSent(false);
    setInviteError(null);
    setShowInviteModal(true);
  }

  // F22 fix: invitations are now created server-side (audited, single-use,
  // expiring token — services/portal_access_service.py:invite_contact) instead
  // of a raw browser-side signInWithOtp + direct `clients` table write. The
  // Supabase magic link still performs the actual authentication; the token it
  // carries is what the client must separately, explicitly redeem (POST
  // /api/portal/accept-invite) to bind that identity to THIS ONE client — no
  // more auto-binding by email match.
  //
  // The link lands on /portal/activate (not /portal/dashboard directly) — that
  // page accepts the invite AND collects a password, so the client can sign
  // in any time afterward at /portal/login instead of needing a fresh email
  // link every visit.
  /** Take a contact's way in away. Their sign-in stops opening this client at once; nothing they sent is removed. */
  async function endAccess(contact: PortalContact) {
    const who = contact.name || contact.email;
    if (!(await confirmDialog({
      title: `Take away ${who}'s access?`,
      message: "They can no longer open this client in the portal. What they sent stays here, and you can invite them again.",
      confirmLabel: "Take it away", danger: true,
    }))) return;
    setContactProblem(null);
    try {
      const res = await api.portal.deactivateContact(contact.id);
      if (!res.success) throw new Error(res.error ?? "The access was not taken away.");
    } catch (e) {
      setContactProblem(failureSentence(e, "The access was not taken away.", "write"));
    }
    const refreshed = await loadContacts(clientId);
    if (refreshed) setContacts(refreshed);
  }

  async function handleSendInvite() {
    if (!clientId || !inviteEmail.trim()) return;
    setLoading(true);
    setInviteError(null);
    // inviteContact() below commits the contact row server-side (already
    // "invited") before the browser ever attempts to send the sign-in email,
    // so that row can exist even when everything after this point fails —
    // tracked here so `finally` knows whether there is anything new to show.
    let contactCreated = false;
    try {
      const email = inviteEmail.trim();
      const res = await api.portal.inviteContact(clientId, { email });
      if (!res.success) throw new Error(res.error ?? "Failed to create the invite");
      contactCreated = true;
      const token = res.data.contact.invite_token;

      const supabase = getSupabaseClient();
      const portalUrl =
        (typeof window !== "undefined" ? window.location.origin : "") +
        "/portal/activate?invite=" + encodeURIComponent(token ?? "");
      const { error: otpErr } = await supabase.auth.signInWithOtp({
        email, options: { emailRedirectTo: portalUrl },
      });
      // The contact above is already committed and "invited" whichever way
      // this goes — only the email send itself can still fail here, most
      // often Supabase Auth's own send-rate limit after a quick run of
      // invites. Say so plainly rather than surfacing Supabase's raw
      // wording, which reads as though the invite had done nothing at all.
      if (otpErr) throw new Error(portalInviteEmailFailureMessage(otpErr.message));

      setInviteSent(true);

      try {
        await writeTimelineEvent({
          client_id: clientId,
          financial_year: getCurrentFinancialYear(),
          category: "portal",
          event_type: "portal_invite_sent",
          severity: "info",
          title: "Portal invite sent",
          description: `Invite sent to ${email}`,
        });
      } catch { /* timeline is non-blocking */ }
    } catch (err) {
      setInviteError(err instanceof Error ? err.message : "Failed to send invite");
    } finally {
      // Refresh even on failure: when the email send is what failed, the
      // contact was still created and is now "invited" in the list below —
      // showing that immediately, instead of only after the next full page
      // load, is the whole point of this refresh.
      if (contactCreated) {
        const refreshed = await loadContacts(clientId);
        if (refreshed) setContacts(refreshed);
      }
      setLoading(false);
    }
  }

  const portalUrl =
    typeof window !== "undefined" ? `${window.location.origin}/portal/login` : "/portal/login";

  const active = contacts.filter((c) => c.status === "active");
  const invited = contacts.filter((c) => c.status === "invited");
  const enabled = active.length > 0 || invited.length > 0;
  const badge = portalStatusBadge(active.length, invited.length);
  const badgeClass =
    badge.tone === "active" ? "bg-state-ready-surface text-state-ready"
      : badge.tone === "invited" ? "bg-state-attention-surface text-state-attention"
      : "bg-ps-muted text-ps-label";
  const mostRecentInvite = [...contacts].sort(
    (a, b) => new Date(b.invited_at ?? 0).getTime() - new Date(a.invited_at ?? 0).getTime()
  )[0];

  return (
    <div className="p-4 sm:p-6 max-w-2xl mx-auto space-y-6">
      {pageLoadError && (
        <div role="alert" className="bg-state-problem-surface border border-state-problem-border rounded-xl px-4 py-2.5">
          <p className="text-xs text-state-problem font-medium">{pageLoadError}</p>
        </div>
      )}
      <div className="bg-white rounded-xl border border-ps-border p-4 sm:p-6 shadow-sm">
        <div className="flex items-start gap-3">
          <Globe className="w-5 h-5 text-brand mt-0.5 shrink-0" />
          <div className="flex-1">
            <h2 className="text-sm font-semibold text-ps-ink">Client Portal</h2>
            <p className="text-xs text-ps-label mt-0.5">
              {enabled
                ? `${active.length} active, ${invited.length} pending · Last invited ${mostRecentInvite?.invited_at ? formatDate(mostRecentInvite.invited_at) : ""}`
                : "Not enabled — client cannot log in yet"}
            </p>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <span className={`text-xs px-2 py-0.5 rounded-full font-medium ${badgeClass}`}>
              {badge.label}
            </span>
            {mayInvite && (
            <button
              onClick={handleOpenInvite}
              disabled={loading}
              className="text-xs bg-gold text-brand-dark px-3 py-1.5 rounded-lg hover:bg-gold-hover disabled:opacity-50"
            >
              {enabled ? "Invite Another Contact" : "Invite to Portal"}
            </button>
            )}
          </div>
        </div>

        {contacts.length > 0 && (
          <div className="mt-4 divide-y divide-ps-border border border-ps-border rounded-lg overflow-hidden">
            {contacts.map((c) => (
              <div key={c.id} className="px-4 py-2.5 flex items-center justify-between gap-3">
                <div className="min-w-0">
                  <p className="text-xs font-medium text-ps-ink truncate">{c.name || c.email}</p>
                  {c.name && <p className="text-2xs text-ps-hint truncate">{c.email}</p>}
                </div>
                <div className="flex shrink-0 items-center gap-3">
                  <span
                    className={`text-2xs px-2 py-0.5 rounded-full font-medium ${
                      c.status === "active" ? "bg-state-ready-surface text-state-ready"
                        : c.status === "invited" ? "bg-state-attention-surface text-state-attention"
                        : "bg-ps-muted text-ps-label"
                    }`}
                  >
                    {statusWords(c.status)}
                  </span>
                  {mayInvite && (c.status === "active" || c.status === "invited") && (
                    <Button size="sm" variant="outline" onClick={() => endAccess(c)}>Take away access</Button>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}

        {contactProblem && <div className="mt-3"><Callout tone="problem">{contactProblem}</Callout></div>}

        <div className="mt-4 bg-ps-bg rounded-lg px-4 py-3 flex items-center gap-3">
          <code className="text-xs text-ps-label flex-1 break-all">{portalUrl}</code>
          <button
            onClick={() => navigator.clipboard.writeText(portalUrl)}
            className="shrink-0 text-ps-hint hover:text-link"
            title="Copy URL"
          >
            <Copy className="w-4 h-4" />
          </button>
        </div>
      </div>

      {/* Invite Modal */}
      {showInviteModal && (
        // The shared dialog (POST-A-130): named, modal, Tab kept inside, focus given back. Its close (Escape, a click beside it, its ×) and its
        // Cancel are held while its own request is out.
        <Modal title="Invite to Portal" maxWidthClass="max-w-md" onClose={() => { if (!loading) setShowInviteModal(false); }}>
        {inviteSent ? (
          <div className="bg-state-ready-surface border border-state-ready-border rounded-lg px-4 py-3">
            <p className="text-sm text-state-ready font-medium">Invite sent!</p>
            <p className="text-xs text-ps-body mt-0.5">
              An invite has been sent to {inviteEmail}. They&apos;ll set a password and can sign in
              any time afterward.
            </p>
          </div>
        ) : (
          <>
            <div>
              <label className="block text-xs font-medium text-ps-body mb-1">Client email *</label>
              <Input aria-label="Client email"
                type="email"
                value={inviteEmail}
                onChange={(e) => setInviteEmail(e.target.value)}
                placeholder="client@example.com"
              />
            </div>
            {inviteError && <Callout tone="problem">{inviteError}</Callout>}
            <div className="flex gap-3 justify-end">
              <button disabled={loading}
                onClick={() => setShowInviteModal(false)}
                className="text-xs px-4 py-2 border border-ps-border rounded-lg hover:bg-ps-bg disabled:opacity-40"
              >
                Cancel
              </button>
              <Button variant="plain" size="none" spinner={false}
                onClick={handleSendInvite}
                disabled={loading || !inviteEmail.trim()}
                className="text-xs px-4 py-2 bg-gold text-brand-dark rounded-lg hover:bg-gold-hover disabled:opacity-40"
              >
                {loading ? "Sending…" : "Send Invite"}
              </Button>
            </div>
          </>
        )}
        </Modal>
      )}
    </div>
  );
}
