"use client";

import { useState, useEffect, useCallback } from "react";
import { arrayOrEmpty, objectOrNull } from "@/lib/api/shape";
import { Users, UserPlus, Shield, Mail, MoreVertical, AlertCircle, Lock, SlidersHorizontal, Smartphone, Send, Trash2 } from "lucide-react";
import { RowMenu } from "@/components/ui/row-menu";
import { rowMenuAt, type RowMenuPlace } from "@/lib/ui/rowMenuPosition";
import MemberAccessDrawer from "@/components/team/MemberAccessDrawer";
import ResetAuthenticatorModal from "@/components/team/ResetAuthenticatorModal";
import { useAuth, usePermissions } from "@/lib/auth/AuthContext";
import { StaffLinksPanel } from "@/components/payroll/StaffLinksPanel";
import { LazyAddEmployeeModal } from "@/components/payroll/LazyAddEmployeeModal";
import { useStaffLinks } from "@/lib/payroll/useStaffLinks";
import { employeeOfMember } from "@/lib/payroll/staffLinks";
import { getSupabaseClient } from "@/lib/supabase/client";
import { api, type BeforeRemoval } from "@/lib/api";
import { formatDate, formatDateTime } from "@/lib/dates/format";
import {
  countsAsActive, hasJoined, memberBadge, offersRemove, offersResend, removalQuestion, resendNotice, switchActionLabel,
  type MemberBadge, type TeamNotice,
} from "@/lib/team/memberState";
import { inviteEmailNotSentMessage } from "@/lib/auth/authErrorMessage";
import { PageHeader } from "@/components/ui/page-header";
import { Modal } from "@/components/ui/modal";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { EmptyState } from "@/components/ui/states";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { SectionPlaceholder } from "@/components/ui/page-frame";
import { ListSearch, NoMatchRow, SortTh } from "@/components/ui/list-tools";
import { useList } from "@/lib/table/useList";

// Module 9.0 / M1 — canonical staff roles (single source of truth = backend Role enum).
// Client is external (uses the portal) and is not a team member here.
type Role = "Partner" | "Manager" | "Executive" | "Reviewer";

// The modules this screen names, and the backend resource each one IS.
//
// A LABEL, NOT A MATRIX. What each role can reach comes from
// GET /api/identity/role-matrix, served straight out of core/permissions.py's
// PERMISSIONS. This file used to hold its own ROLE_DEFAULTS — eleven modules
// by four roles, "mirrors permissions.ts logic" said the comment — and it had
// drifted in the direction that matters most: it showed an Executive as having
// Clients and Tasks only, when the backend grants them Accounting, GST, Income
// Tax, MCA, Reports and TDS too, and it showed a Manager with Billing they do
// not have and without the Reports and Settings they do.
const MODULES: { label: string; resource: string }[] = [
  { label: "Accounting", resource: "accounting" },
  { label: "GST", resource: "gst" },
  { label: "Income Tax", resource: "income_tax" },
  { label: "TDS", resource: "tds" },
  { label: "MCA", resource: "mca" },
  { label: "Payroll", resource: "payroll" },
  { label: "Billing", resource: "billing" },
  { label: "Reports", resource: "report" },
  { label: "Settings", resource: "settings" },
  { label: "Clients", resource: "client" },
  { label: "Tasks", resource: "task" },
];

/** The served matrix: role → resource → the actions that role may take. */
type RoleMatrix = Record<string, Record<string, string[]>>;

/** Whether `role` may reach `resource` at all, per the server. */
function roleReaches(matrix: RoleMatrix, role: string, resource: string): boolean {
  return (matrix[role]?.[resource]?.length ?? 0) > 0;
}

/**
 * The per-member override store, kept ONLY to clear it.
 *
 * This screen used to write a member→module→boolean map into
 * localStorage["practicesync_permissions_<firm>"] and render it as an access
 * matrix whose header read "Toggle access per member per module. Changes are
 * saved instantly. Overrides the role default for that individual."
 *
 * Every clause of that was false. The map reached no other user, no other
 * device and no server; `core/permissions.py` has no per-member override
 * concept, so nothing could have honoured it; and `rbac()` decides every
 * request from the ROLE alone. A Partner who unticked Payroll for an Executive
 * believed they had removed access. They had not, anywhere.
 *
 * The grid is REAL now — migration 403 gave `rbac()` a per-person answer and
 * `user_permissions` stores it, so a tick reaches the server, every other
 * device and every request. What survives from the read-only era is this
 * purge: the browser-local map is still cleared on load, because a member it
 * marks "custom" was never restricted anywhere, and carrying it forward into a
 * screen that now MEANS something would silently reassert a decision the firm
 * made against a control that did nothing. It is deliberately not migrated
 * into `user_permissions` for the same reason — nobody can tell, at this
 * distance, which of those ticks was a real intention and which was somebody
 * finding out what the control did.
 */
const LEGACY_OVERRIDE_KEY = (firmId: string) => `practicesync_permissions_${firmId}`;

function purgeLegacyOverrides(firmId: string): void {
  if (typeof window === "undefined") return;
  try { localStorage.removeItem(LEGACY_OVERRIDE_KEY(firmId)); } catch { /* private window */ }
}

interface TeamMember {
  id: string;
  full_name: string;
  email: string;
  role: Role;
  is_active?: boolean;
  /** The server's word for the member (PRE-A-020): active, invited, invite_expired or inactive. */
  member_state?: string;
  invite_expires_at?: string | null;
  created_at?: string;
  auth_user_id?: string;
  firm_id?: string;
}

/** The badge's colours by tone; the words come from `lib/team/memberState`. */
const BADGE_TONE: Record<MemberBadge["tone"], string> = {
  ready: "bg-state-ready-surface text-state-ready",
  attention: "bg-state-attention-surface text-state-attention",
  muted: "bg-ps-muted text-ps-label",
  unknown: "bg-ps-muted text-ps-label",
};

const ROLES: Role[] = ["Partner", "Manager", "Executive", "Reviewer"];

const ROLE_COLORS: Record<Role, string> = {
  Partner: "bg-ps-muted text-ps-body",
  Manager: "bg-ps-muted text-ps-body",
  Executive: "bg-ps-muted text-ps-body",
  Reviewer: "bg-ps-muted text-ps-body",
};

// ---- Invite Modal ----
/** What became of an invitation's email, from the SERVER's answer (POST-A-445): `problem` is null when it went. */
interface InviteOutcome {
  problem: string | null;
  /** When the invitation's link stops working, as stored. */
  expiresAt: string | null;
  /** The new member's id, for the offer to add them to the firm's own payroll (POST-A-540). */
  memberId: string | null;
  /** The address was somebody's who had been removed from this team: they are back at once, with nothing to accept (POST-A-924). */
  broughtBack: boolean;
}

interface InviteModalProps {
  onClose: () => void;
  onInvite: (name: string, email: string, role: Role) => Promise<InviteOutcome>;
  /** Present only for a Partner whose firm runs its own payroll here (POST-A-540): once somebody is invited, the result
   *  offers to add them to that payroll, linked to the sign-in just made. The Team record is already written either way. */
  onAddToPayroll?: (member: { id: string; name: string }) => void;
}

function InviteModal({ onClose, onInvite, onAddToPayroll }: InviteModalProps) {
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<Role>("Executive");
  const [saving, setSaving] = useState(false);
  const [success, setSuccess] = useState(false);
  const [emailProblem, setEmailProblem] = useState<string | null>(null);
  const [expiresAt, setExpiresAt] = useState<string | null>(null);
  const [memberId, setMemberId] = useState<string | null>(null);
  const [broughtBack, setBroughtBack] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const payrollOffer = onAddToPayroll && memberId ? (
    <div data-payroll-offer className="border-t border-ps-border pt-3 text-left">
      <p className="text-xs text-ps-label mb-2">
        {name} now has a sign-in. If the firm also pays them here, add them to the firm&apos;s own payroll: the two records are kept
        separate and linked.
      </p>
      <button type="button" onClick={() => onAddToPayroll({ id: memberId, name: name.trim() })}
        className="w-full border border-ps-border text-ps-body text-sm py-2 rounded-lg hover:bg-ps-bg">
        Add to the firm&apos;s payroll
      </button>
    </div>
  ) : null;

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!name.trim() || !email.trim()) return;
    setSaving(true);
    setError(null);
    try {
      const outcome = await onInvite(name.trim(), email.trim(), role);
      setEmailProblem(outcome.problem);
      setExpiresAt(outcome.expiresAt);
      setMemberId(outcome.memberId);
      setBroughtBack(outcome.broughtBack);
      setSuccess(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to send invitation");
    } finally {
      setSaving(false);
    }
  }

  // Each of the three states is a dialog of the shared Modal, which names it, closes it on Escape, moves focus in and gives it back, and keeps
  // Tab inside it. While the invitation is being sent neither Escape, a click outside nor Cancel closes it, so a request in flight is not
  // abandoned behind the person. The three states are ONE Modal instance (same element type in the same place), so its focus-in runs once, when
  // the form opens; the form is gone by the time a result is shown, so the button that replaces it takes focus itself (`autoFocus`).
  const closeUnlessSaving = () => { if (!saving) onClose(); };

  if (success && broughtBack) {
    return (
      <Modal title={`${name} is back on the team`} onClose={onClose}>
        <p className="text-xs text-ps-label">
          {name} was on this team before, so there is no invitation to accept: they sign in as they did, as {role}. Assign their clients again;
          what they had before was taken away when they left.
        </p>
        {emailProblem && <p role="alert" className="text-xs text-state-attention">{emailProblem}</p>}
        <button onClick={onClose} autoFocus className="w-full bg-gold text-brand-dark text-sm py-2 rounded-lg hover:bg-gold-hover">Done</button>
        {payrollOffer}
      </Modal>
    );
  }

  if (success && emailProblem) {
    return (
      <Modal title="Invite created — email not sent" onClose={onClose}>
        <div role="alert" className="bg-state-attention-surface border border-state-attention-border rounded-lg px-3 py-2 flex gap-2 text-xs text-ps-body">
          <AlertCircle className="w-3.5 h-3.5 shrink-0 mt-0.5" />
          <span>{inviteEmailNotSentMessage(name, email, emailProblem)}</span>
        </div>
        <button onClick={onClose} autoFocus className="w-full bg-gold text-brand-dark text-sm py-2 rounded-lg hover:bg-gold-hover">
          Close
        </button>
        {payrollOffer}
      </Modal>
    );
  }

  if (success) {
    return (
      <Modal title="Invitation Sent" onClose={onClose}>
        <div className="space-y-4 text-center">
          <div className="w-12 h-12 rounded-full bg-state-ready-surface flex items-center justify-center mx-auto">
            <Mail className="w-6 h-6 text-state-ready" />
          </div>
          <p className="text-xs text-ps-label">
            The invitation went to {email}. Its link signs {name} in
            {expiresAt ? ` until ${formatDateTime(expiresAt)}` : ""}. They will be added as {role} once they accept.
            If it does not arrive, use Resend invite on their row.
          </p>
          <button onClick={onClose} autoFocus className="w-full bg-gold text-brand-dark text-sm py-2 rounded-lg hover:bg-gold-hover">
            Done
          </button>
          {payrollOffer}
        </div>
      </Modal>
    );
  }

  return (
    <Modal title="Invite Team Member" onClose={closeUnlessSaving}>
      {error && (
        <div role="alert" className="bg-state-problem-surface border border-state-problem-border rounded-lg px-3 py-2 flex gap-2 text-xs text-state-problem">
          <AlertCircle className="w-3.5 h-3.5 shrink-0 mt-0.5" />
          <span>{error}</span>
        </div>
      )}

      <form onSubmit={handleSubmit} className="space-y-3">
        <div>
          <label className="text-xs font-medium text-ps-body block mb-1">Full Name</label>
          <input aria-label="Full Name"
            className="w-full border border-ps-border rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-brand"
            placeholder="e.g. Priya Sharma"
            value={name}
            onChange={e => setName(e.target.value)}
            required
          />
        </div>
        <div>
          <label className="text-xs font-medium text-ps-body block mb-1">Email Address</label>
          <input aria-label="Email Address"
            type="email"
            className="w-full border border-ps-border rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-brand"
            placeholder="priya@firm.com"
            value={email}
            onChange={e => setEmail(e.target.value)}
            required
          />
        </div>
        <div>
          <label className="text-xs font-medium text-ps-body block mb-1">Role</label>
          <select aria-label="Role"
            className="w-full border border-ps-border rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-brand"
            value={role}
            onChange={e => setRole(e.target.value as Role)}
          >
            {ROLES.map(r => <option key={r} value={r}>{r}</option>)}
          </select>
        </div>
        <div className="flex gap-2 pt-2">
          <button type="button" onClick={onClose} disabled={saving} className="flex-1 border border-ps-border text-ps-label text-sm py-2 rounded-lg hover:bg-ps-bg disabled:opacity-50">
            Cancel
          </button>
          <button
            type="submit"
            disabled={saving || !name.trim() || !email.trim()}
            className="flex-1 bg-gold text-brand-dark text-sm py-2 rounded-lg hover:bg-gold-hover disabled:opacity-50"
          >
            {saving ? "Saving…" : "Send Invitation"}
          </button>
        </div>
      </form>
    </Modal>
  );
}

// ---- Edit Role Modal ----
interface EditRoleModalProps {
  member: TeamMember;
  onClose: () => void;
  onSave: (id: string, role: Role) => Promise<void>;
}

function EditRoleModal({ member, onClose, onSave }: EditRoleModalProps) {
  const [role, setRole] = useState<Role>(member.role);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSave() {
    setSaving(true);
    setError(null);
    try {
      await onSave(member.id, role);
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update role");
    } finally {
      // The success path relied on onClose() unmounting this modal to retire
      // the flag. One release covers both exits and does not depend on that.
      setSaving(false);
    }
  }

  return (
    <Modal title="Edit Role" note={`${member.full_name} · ${member.email}`} onClose={() => { if (!saving) onClose(); }}>
      {error && (
        <div role="alert" className="bg-state-problem-surface border border-state-problem-border rounded-lg px-3 py-2 flex gap-2 text-xs text-state-problem">
          <AlertCircle className="w-3.5 h-3.5 shrink-0 mt-0.5" />
          <span>{error}</span>
        </div>
      )}

      <div>
        <label className="text-xs font-medium text-ps-body block mb-1">Role</label>
        <select aria-label="Role"
          className="w-full border border-ps-border rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-brand"
          value={role}
          onChange={e => setRole(e.target.value as Role)}
        >
          {ROLES.map(r => <option key={r} value={r}>{r}</option>)}
        </select>
      </div>
      <div className="flex gap-2 pt-2">
        <button onClick={onClose} disabled={saving} className="flex-1 border border-ps-border text-ps-label text-sm py-2 rounded-lg hover:bg-ps-bg disabled:opacity-50">Cancel</button>
        <button
          disabled={saving || role === member.role}
          onClick={handleSave}
          className="flex-1 bg-gold text-brand-dark text-sm py-2 rounded-lg hover:bg-gold-hover disabled:opacity-50"
        >
          {saving ? "Saving…" : "Save"}
        </button>
      </div>
    </Modal>
  );
}

// ---- Actions Dropdown ----
interface ActionsMenuProps {
  member: TeamMember;
  onEdit: () => void;
  onDeactivate: () => void;
  /** Present only for somebody still waiting to join (`offersResend`). */
  onResend?: () => void;
  /** Present only for a Partner and a member who has signed in: someone who never has no authenticator to reset. */
  onResetAuthenticator?: () => void;
  /** Present for whoever the server says is on the list (`offersRemove`). */
  onRemove?: () => void;
}

function ActionsMenu({ member, onEdit, onDeactivate, onResend, onResetAuthenticator, onRemove }: ActionsMenuProps) {
  // The shared row menu (POST-A-130): no layer over the window behind it, so it opens from the keyboard, takes focus, closes on Escape
  // and gives focus back, and a click on another row's button opens that row's menu at once.
  const [place, setPlace] = useState<RowMenuPlace | null>(null);
  const setOpen = (open: false) => { if (!open) setPlace(null); };
  const isActive = member.is_active !== false;
  const switchLabel = switchActionLabel(member);

  return (
    <div className="relative">
      <button
        onClick={(e) => setPlace(rowMenuAt(e, 192))}
        aria-haspopup="true" aria-expanded={place !== null}
        aria-label={`Actions for ${member.full_name}`}
        className="p-1 rounded hover:bg-ps-muted text-ps-hint hover:text-ps-label"
      >
        <MoreVertical className="w-4 h-4" />
      </button>
      {place && (
          <RowMenu place={place} widthClass="w-48" onClose={() => setPlace(null)}>
            <button
              onClick={() => { setOpen(false); onEdit(); }}
              className="w-full text-left px-3 py-2 text-xs text-ps-body hover:bg-ps-bg flex items-center gap-2"
            >
              <Shield className="w-3.5 h-3.5" />
              Edit Role
            </button>
            {onResend && (
              <button
                onClick={() => { setOpen(false); onResend(); }}
                className="w-full text-left px-3 py-2 text-xs text-ps-body hover:bg-ps-bg flex items-center gap-2"
              >
                <Send className="w-3.5 h-3.5" />
                Resend invite
              </button>
            )}
            {onResetAuthenticator && (
              <button
                onClick={() => { setOpen(false); onResetAuthenticator(); }}
                className="w-full text-left px-3 py-2 text-xs text-ps-body hover:bg-ps-bg flex items-center gap-2"
              >
                <Smartphone className="w-3.5 h-3.5" />
                Reset authenticator
              </button>
            )}
            <button
              onClick={() => { setOpen(false); onDeactivate(); }}
              className={`w-full text-left px-3 py-2 text-xs flex items-center gap-2 hover:bg-ps-bg ${
                isActive ? "text-state-problem" : "text-state-ready"
              }`}
            >
              <Users className="w-3.5 h-3.5" />
              {switchLabel}
            </button>
            {onRemove && (
              <button
                onClick={() => { setOpen(false); onRemove(); }}
                className="w-full text-left px-3 py-2 text-xs text-state-problem hover:bg-ps-bg flex items-center gap-2"
              >
                <Trash2 className="w-3.5 h-3.5" />
                Remove from team
              </button>
            )}
          </RowMenu>
      )}
    </div>
  );
}

// ---- Role Permissions Info Card ----
//
// SERVED, like the matrix below it and for the same reason. This rendered
// ROLE_DEFAULTS, the browser's own copy of core/permissions.py, and told a
// Partner an Executive could reach Clients and Tasks only — when the backend
// grants them Accounting, GST, Income Tax, MCA, Reports and TDS besides. It
// also carried the line "Admins can override these per person in the matrix
// above", which described a capability that had never existed. It exists now
// (migration 403), and for a while after it did this card's own header still
// read "there is no per-person override": the card describes the TEMPLATE a
// role gives, and the sentence about the override has to agree with the grid
// beside it. What a block reaches is the drawer's notice, served by the API.
function RolePermissionsCard() {
  const [matrix, setMatrix] = useState<RoleMatrix | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    api.identity.roleMatrix()
      .then((r) => {
        if (cancelled) return;
        if (r.success && r.data) { setMatrix(r.data.matrix); setError(null); }
        else { setMatrix(null); setError(r.error ?? "Couldn't load role permissions."); }
      })
      .catch(() => { if (!cancelled) { setMatrix(null); setError("Couldn't load role permissions."); } });
    return () => { cancelled = true; };
  }, []);

  return (
    <div className="bg-white rounded-xl border border-ps-border p-5 space-y-4 shadow-sm">
      <div className="flex items-center gap-2">
        <div className="w-7 h-7 rounded-lg bg-brand-surface flex items-center justify-center">
          <Lock className="w-3.5 h-3.5 text-brand" />
        </div>
        <div>
          <h3 className="text-sm font-semibold text-ps-ink">Role Permissions</h3>
          <p className="text-xs text-ps-hint">
            Read from the server. A role is the starting point for each member; a Partner can
            allow or block any of these for one person: select a member in Module Access above.
          </p>
        </div>
      </div>

      {error && <p className="text-xs text-state-problem">{error}</p>}
      {!matrix && !error && <SectionPlaceholder label="Loading the role permissions" shape="table" cols={6} />}

      {matrix && (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
          {ROLES.map(role => {
            const allowed = MODULES.filter(m => roleReaches(matrix, role, m.resource));
            const denied = MODULES.filter(m => !roleReaches(matrix, role, m.resource));
            return (
              <div key={role} className="border border-ps-border rounded-lg p-3 space-y-2">
                <span className={`text-xs px-2 py-0.5 rounded-full font-medium ${ROLE_COLORS[role]}`}>
                  {role}
                </span>
                <div className="space-y-1">
                  {allowed.map(m => (
                    <div key={m.resource} className="flex items-center gap-1.5 text-xs text-state-ready">
                      <span className="w-1.5 h-1.5 rounded-full bg-state-ready-solid shrink-0" />
                      {m.label}
                    </div>
                  ))}
                  {denied.map(m => (
                    <div key={m.resource} className="flex items-center gap-1.5 text-xs text-ps-hint">
                      <span className="w-1.5 h-1.5 rounded-full bg-ps-border shrink-0" />
                      {m.label}
                    </div>
                  ))}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

// ---- Permissions Matrix Tab ----
interface PermissionsMatrixProps {
  members: TeamMember[];
  firmId: string;
}

function PermissionsMatrix({ members, firmId }: PermissionsMatrixProps) {
  // Changing a person's access is `team` `write` on the server, a Partner's by default. A Manager reads this tab and was
  // offered Edit and a Save that the server then refused (POST-A-543): the button is behind the permission the save asks.
  const { can } = usePermissions();
  const mayEditAccess = can("team", "write");
  // THE MATRIX IS SERVED, AND THE GRID IS READ-ONLY.
  //
  // It used to be a per-member toggle grid backed by localStorage, under a
  // header that read "Toggle access per member per module. Changes are saved
  // instantly. Overrides the role default for that individual." None of that
  // was true — see LEGACY_OVERRIDE_KEY at the top of this file. A control that
  // does nothing is the dead-control fault; one that does nothing while
  // looking like access control is worse, because a Partner acts on it.
  const [matrix, setMatrix] = useState<RoleMatrix | null>(null);
  const [matrixError, setMatrixError] = useState<string | null>(null);
  // Per-member EFFECTIVE access, keyed by user id. The matrix used to render
  // `roleReaches(matrix, member.role, …)` — the role's own template — which is
  // now only half the answer: an Executive granted payroll would have shown as
  // having none. Missing means "not loaded yet", which falls back to the role
  // template rather than to an empty row, because every box unticked reads as
  // "this person can reach nothing" and that is a statement.
  const [effective, setEffective] = useState<Record<string, Record<string, string[]>>>({});
  // The members whose own answer did not come: their row is their role's template, which may not be what they actually have.
  const [unreadMembers, setUnreadMembers] = useState<string[]>([]);
  const [accessFor, setAccessFor] = useState<string | null>(null);

  useEffect(() => {
    // Any overrides this browser is still carrying are removed, so nobody sees
    // a member marked "custom" for a restriction that never existed anywhere.
    purgeLegacyOverrides(firmId);
  }, [firmId]);

  useEffect(() => {
    let cancelled = false;
    api.identity.roleMatrix()
      .then((r) => {
        if (cancelled) return;
        if (r.success && r.data) { setMatrix(r.data.matrix); setMatrixError(null); }
        // Shown, never replaced by an empty grid: every box unticked reads as
        // "nobody can reach anything", which is a statement and a false one.
        else { setMatrix(null); setMatrixError(r.error ?? "Couldn't load the access matrix."); }
      })
      .catch(() => { if (!cancelled) { setMatrix(null); setMatrixError("Couldn't load the access matrix."); } });
    return () => { cancelled = true; };
  }, []);

  const activeMembers = members.filter(countsAsActive);

  // One request per active member. A firm has a handful of staff, so this is
  // proportional to the ANSWER rather than to anything that grows — the rule
  // this codebase applies to reports, applied to a screen. A member whose
  // request fails is absent from the map and renders against their role
  // template. That is NOT "what they had before anybody overrode anything":
  // overrides are real now, so the template can show access the person does
  // not have (or hide access they do), and the grid says whose row it is
  // (POST-A-515 (d); `unreadMembers` below).
  const loadEffective = useCallback(async () => {
    const ids = activeMembers.map(m => m.id);
    if (ids.length === 0) return;
    const answers = await Promise.all(ids.map(async (id) => {
      try {
        const r = await api.identity.memberPermissions(id);
        return r.success && r.data ? ([id, r.data.effective] as const) : null;
      } catch { return null; /* null is "not read": the member is listed as unread below, never drawn as read */ }
    }));
    setUnreadMembers(ids.filter((_, i) => answers[i] === null));
    setEffective(Object.fromEntries(answers.filter(Boolean) as [string, Record<string, string[]>][]));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeMembers.map(m => m.id).join(",")]);

  useEffect(() => { void loadEffective(); }, [loadEffective]);

  /** What this member may ACTUALLY reach — their own answer where we have it,
   *  their role's template where we do not. */
  const reaches = useCallback((member: TeamMember, resource: string): boolean => {
    const own = effective[member.id];
    if (own) return (own[resource]?.length ?? 0) > 0;
    return matrix ? roleReaches(matrix, member.role, resource) : false;
  }, [effective, matrix]);

  /** True where this member's access differs from what their role alone gives.
   *  Rendered differently, because an inherited permission and a decision
   *  should not look the same — that is the whole point of the grid. */
  const differsFromRole = useCallback((member: TeamMember, resource: string): boolean => {
    if (!matrix || !effective[member.id]) return false;
    return reaches(member, resource) !== roleReaches(matrix, member.role, resource);
  }, [effective, matrix, reaches]);

  if (activeMembers.length === 0) {
    return (
      <div className="bg-white rounded-xl border border-ps-border p-10 text-center shadow-sm">
        <Users className="w-8 h-8 text-ps-border mx-auto mb-2" />
        <p className="text-sm text-ps-hint">No active team members to configure</p>
      </div>
    );
  }

  if (matrixError) {
    return (
      <div className="bg-white rounded-xl border border-ps-border p-4 sm:p-6 text-center shadow-sm">
        <p className="text-sm text-state-problem">{matrixError}</p>
      </div>
    );
  }
  if (!matrix) {
    return (
      <SectionPlaceholder label="Loading the access matrix" shape="table" cols={6} />
    );
  }

  return (
    <div className="space-y-4">
      {/* Matrix table */}
      <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
        <div className="px-5 py-4 border-b border-ps-border">
          <h2 className="text-sm font-semibold text-ps-ink">Module Access</h2>
          <p className="text-xs text-ps-hint mt-0.5">
            What each member can actually reach, read from the server. A role sets
            the starting point; select a member to allow or block anything for
            that person alone. An <span className="text-state-attention font-medium">amber</span> cell
            differs from what their role gives them.
          </p>
          {unreadMembers.length > 0 && (
            <p role="status" className="mt-2 text-xs text-state-attention bg-state-attention-surface border border-state-attention-border rounded px-3 py-2">
              Access that could not be read, so the row shows only what the member&apos;s role gives, which may differ from
              what has been allowed or blocked for that person: {unreadMembers.map(id => members.find(m => m.id === id)?.full_name).filter(Boolean).join(", ")}.
              Reload this page to read it again.
            </p>
          )}
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead>
              <tr className="border-b border-ps-border bg-ps-bg/50">
                <th className="text-left text-xs font-medium text-ps-label px-4 py-3 min-w-[180px] sticky left-0 bg-ps-bg/80 backdrop-blur-sm z-10">
                  Member
                </th>
                {MODULES.map(mod => (
                  <th
                    key={mod.resource}
                    className="text-center text-xs font-medium text-ps-label px-2 py-3 min-w-[70px]"
                  >
                    <span className="block">{mod.label.split(" ")[0]}</span>
                    {mod.label.includes(" ") && (
                      <span className="block text-ps-label">{mod.label.split(" ").slice(1).join(" ")}</span>
                    )}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-ps-border">
              {activeMembers.map(member => {
                const initials = member.full_name
                  .split(" ")
                  .filter(Boolean)
                  .slice(0, 2)
                  .map(n => n[0])
                  .join("")
                  .toUpperCase();

                return (
                  <tr key={member.id} className="hover:bg-ps-bg/40">
                    {/* Sticky member name column */}
                    <td className="px-4 py-3 sticky left-0 bg-white hover:bg-ps-bg/40 z-10">
                      <div className="flex items-center gap-2">
                        <div className="w-7 h-7 rounded-full bg-brand text-white flex items-center justify-center text-xs font-semibold shrink-0">
                          {initials}
                        </div>
                        <div className="min-w-0">
                          <p className="text-xs font-medium text-ps-ink truncate max-w-[110px]">
                            {member.full_name}
                          </p>
                          <div className="flex items-center gap-1 mt-0.5">
                            <span className={`text-xs px-1.5 py-px rounded-full font-medium ${ROLE_COLORS[member.role]}`}>
                              {member.role}
                            </span>
                            {mayEditAccess && (
                              <button
                                type="button"
                                onClick={() => setAccessFor(member.id)}
                                title={`Set what ${member.full_name} sees on the menu and can open`}
                                className="inline-flex items-center gap-0.5 text-xs text-link hover:underline"
                              >
                                <SlidersHorizontal className="w-3 h-3" />
                                Edit
                              </button>
                            )}
                          </div>
                        </div>
                      </div>
                    </td>

                    {/* What this member ACTUALLY reaches. Still a dot rather
                        than a checkbox, and deliberately: a module has several
                        actions (GST has read, compute and approve) and one tick
                        cannot express "may compute, may not approve". The
                        toggles live in the drawer, at the action level, where
                        they can say what they mean. */}
                    {MODULES.map(mod => {
                      const enabled = reaches(member, mod.resource);
                      const overridden = differsFromRole(member, mod.resource);
                      const actions = (effective[member.id]?.[mod.resource]
                        ?? matrix[member.role]?.[mod.resource] ?? []);
                      return (
                        <td key={mod.resource} className="px-2 py-3 text-center">
                          <span
                            title={[
                              enabled
                                ? `Can reach ${mod.label} (${actions.join(", ")})`
                                : `Cannot reach ${mod.label}`,
                              overridden ? "— set for this person, not by their role" : "",
                            ].filter(Boolean).join(" ")}
                            className={[
                              "inline-flex w-5 h-5 rounded items-center justify-center border",
                              enabled
                                ? overridden
                                  ? "bg-state-attention border-state-attention"
                                  : "bg-brand border-brand"
                                : overridden
                                  ? "border-state-attention border-dashed bg-white"
                                  : "border-ps-border bg-white",
                            ].join(" ")}
                          >
                            {enabled && (
                              <svg className="w-3 h-3 text-white" fill="none" viewBox="0 0 12 12">
                                <path d="M2 6l3 3 5-5" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
                              </svg>
                            )}
                          </span>
                        </td>
                      );
                    })}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>

        {/* Legend */}
        <div className="px-5 py-3 border-t border-ps-border bg-ps-bg/30 flex items-center gap-4 flex-wrap">
          <div className="flex items-center gap-1.5 text-xs text-ps-label">
            <span className="w-4 h-4 rounded bg-brand inline-block" />
            Access granted (role default)
          </div>
          <div className="flex items-center gap-1.5 text-xs text-ps-label">
            <span className="w-4 h-4 rounded bg-state-attention inline-block" />
            Allowed for this person
          </div>
          <div className="flex items-center gap-1.5 text-xs text-ps-label">
            <span className="w-4 h-4 rounded border border-dashed border-state-attention bg-white inline-block" />
            Blocked for this person
          </div>
          <div className="flex items-center gap-1.5 text-xs text-ps-label">
            <span className="w-4 h-4 rounded border border-ps-border bg-white inline-block" />
            No access
          </div>
        </div>
      </div>

      {/* Role defaults info card */}
      <RolePermissionsCard />

      {accessFor && (
        <MemberAccessDrawer
          userId={accessFor}
          onClose={() => setAccessFor(null)}
          // Re-read from the SERVER's answer rather than patching local state
          // from what was sent: the resolver applies a Partner floor, so what
          // was asked for and what took effect are not always the same, and a
          // screen that showed the request would be showing a change that did
          // not happen.
          onSaved={(grid) => {
            setEffective(e => ({ ...e, [grid.user_id]: grid.effective }));
            setUnreadMembers(u => u.filter(id => id !== grid.user_id));
          }}
        />
      )}
    </div>
  );
}

// ---- Main Page ----
export default function TeamPage() {
  const [members, setMembers] = useState<TeamMember[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [currentUserId, setCurrentUserId] = useState<string | null>(null);
  const [firmId, setFirmId] = useState<string | null>(null);
  const [showInvite, setShowInvite] = useState(false);
  const [editMember, setEditMember] = useState<TeamMember | null>(null);
  const [resetMember, setResetMember] = useState<TeamMember | null>(null);
  /** What the last resend came to, in the server's words (POST-A-445). */
  const [notice, setNotice] = useState<TeamNotice | null>(null);
  /** The member whose invitation is being sent again: a second press while it is in flight sends nothing. */
  const [resending, setResending] = useState<string | null>(null);
  const [removing, setRemoving] = useState<string | null>(null);
  // Asking for another person's authenticator to be reset is a Partner's act; the server enforces it, this only
  // decides whether to offer it. approval:approve is held by Partners alone.
  const { can } = usePermissions();
  const canResetAuthenticators = can("approval", "approve");
  // POST-A-540. Who is in the firm's own payroll is a Partner's alone to read (guardrail G4), so the two reads are made for a
  // Partner only; the server refuses them to anybody else whatever this screen does.
  const { userRole } = useAuth();
  const { links: staffLinks, reload: reloadStaffLinks } = useStaffLinks(userRole === "Partner");
  const staffRoster = staffLinks.state === "ready" ? staffLinks.roster : null;
  // The offer made when somebody is invited: only where the firm has a payroll of its own that is switched on.
  const practicePayrollId = staffRoster?.payroll_enabled === true ? staffRoster.practice_client_id : null;
  const [payrollFor, setPayrollFor] = useState<{ id: string; name: string } | null>(null);
  // Inviting is team:write, a Partner's. The header's button was drawn for everybody, so a Manager (who reads this screen
  // and cannot invite) was offered a form the server refuses. `can()` answers false until the permissions are known.
  const canInvite = can("team", "write");
  // True when the list of members could not be read. Kept apart from an empty list: "No team members yet" and four tiles
  // reading 0 are statements about the firm, and after a failed read nothing is known about the firm.
  const [listUnread, setListUnread] = useState(false);
  const [activeTab, setActiveTab] = useState<"members" | "permissions">("members");

  const loadTeam = useCallback(async () => {
    try {
      setLoading(true);
      setError(null);
      setListUnread(false);
      const supabase = getSupabaseClient();

      // Get current session
      const { data: sessionData } = await supabase.auth.getSession();
      const session = sessionData?.session;

      if (!session) {
        // No session — show empty state gracefully
        setLoading(false);
        return;
      }

      const authUserId = session.user.id;
      setCurrentUserId(authUserId);

      // Get current user's firm_id
      const { data: currentUserRow, error: userErr } = await supabase
        .from("users")
        .select("id, full_name, email, role, is_active, created_at, firm_id, auth_user_id")
        .eq("auth_user_id", authUserId)
        .maybeSingle();

      if (userErr) throw new Error(userErr.message);
      if (!currentUserRow?.firm_id) {
        // No firm yet — just show current user alone
        if (currentUserRow) {
          setMembers([{
            id: currentUserRow.id,
            full_name: currentUserRow.full_name ?? session.user.email ?? "You",
            email: currentUserRow.email ?? session.user.email ?? "",
            role: (currentUserRow.role as Role) ?? "Reviewer",
            is_active: currentUserRow.is_active !== false,
            // The person reading this is signed in, so they have joined.
            member_state: currentUserRow.is_active === false ? "inactive" : "active",
            created_at: currentUserRow.created_at,
            auth_user_id: authUserId,
            firm_id: currentUserRow.firm_id,
          }]);
        }
        setLoading(false);
        return;
      }

      const fId = currentUserRow.firm_id as string;
      setFirmId(fId);

      // Load all team members for this firm via the audited backend (team:read,
      // Manager+). A direct `.from("users")` select here would be RLS-starved —
      // migration 153 makes `users` SELECT-only for the caller's OWN row.
      const res = await api.identity.listUsers();
      if (!res.success) throw new Error(res.error ?? "Failed to load team");

      // `res.data.users` was read straight off the payload: a backend that
      // has not deployed this shape, or a 200 carrying `{}`, made `members`
      // undefined and the next render threw. `lib/api/shape.ts` exists for
      // this and its docstring counts thirteen screens.
      setMembers(arrayOrEmpty<NonNullable<typeof res.data>["users"][number]>(
        objectOrNull<{ users?: unknown }>(res.data)?.users,
      ).map(r => ({
        id: r.id,
        full_name: r.full_name ?? r.email ?? "—",
        email: r.email ?? "",
        role: (r.role as Role) ?? "Reviewer",
        is_active: r.is_active !== false,
        member_state: r.member_state,
        invite_expires_at: r.invite_expires_at ?? null,
        created_at: r.created_at,
        auth_user_id: r.auth_user_id,
        firm_id: r.firm_id,
      })));
    } catch (e) {
      setListUnread(true);
      setError(e instanceof Error ? e.message : "Failed to load team");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadTeam();
  }, [loadTeam]);

  // M6: identity mutations go through the audited, Partner-only backend (api.identity), never a direct Supabase
  // write from the browser. POST-A-445: the SERVER mails the invitation, naming the practice and the Partner, and
  // answers what the mail service did with it; this screen never holds the invitation's token, so it sends nothing
  // itself. A failed request throws and the modal shows why.
  async function handleInvite(name: string, email: string, role: Role): Promise<InviteOutcome> {
    const created = await api.identity.createUser(name, email, role);
    if (!created.success || !created.data) throw new Error(created.error ?? "The invitation could not be created.");
    await loadTeam();
    reloadStaffLinks();
    const mail = created.data.invite_mail;
    return {
      problem: mail?.sent === true ? null : (mail?.problem ?? "The server did not say whether the email went."),
      expiresAt: created.data.invite_expires_at ?? null,
      memberId: created.data.id ?? null,
      broughtBack: created.data.brought_back === true,
    };
  }

  // Send a member's invitation again (POST-A-445). The server replaces the token, so the earlier link stops
  // working, and says whether the new email went. The list is read again so the badge shows the new expiry.
  async function handleResend(member: TeamMember) {
    if (resending) return;
    setResending(member.id);
    setNotice(null);
    try {
      const res = await api.identity.resendInvite(member.id);
      if (!res.success || !res.data) {
        setNotice({ tone: "problem", text: res.error ?? `The invitation to ${member.email} could not be sent again.` });
        return;
      }
      setNotice(resendNotice(member.full_name, member.email, res.data, formatDate));
      await loadTeam();
    } catch (e) {
      setNotice({ tone: "problem", text: e instanceof Error ? e.message : `The invitation to ${member.email} could not be sent again.` });
    } finally {
      setResending(null);
    }
  }

  async function handleEditRole(id: string, role: Role) {
    await api.identity.changeRole(id, role);   // audited server-side
    setMembers(ms => ms.map(m => m.id === id ? { ...m, role } : m));
  }

  async function handleDeactivate(member: TeamMember) {
    const reactivating = member.is_active === false;
    try {
      if (reactivating) await api.identity.reactivate(member.id);
      else await api.identity.suspend(member.id);   // also revokes the user's sessions
      // Read the list again rather than patching `is_active` here: the badge is the server's `member_state`, and a
      // withdrawn invitation patched locally kept saying Invited until the page was reloaded.
      await loadTeam();
    } catch (e) {
      setError(e instanceof Error ? e.message : `Failed to ${reactivating ? "reactivate" : "deactivate"} team member`);
    }
  }

  // Take a person off the team (POST-A-705, POST-A-924). What is still with them is read first and named in the question; a read that fails
  // asks nothing, because a question that could not say it would read as "nothing is with them". The server refuses in its own words.
  async function handleRemove(member: TeamMember) {
    if (removing) return;
    setRemoving(member.id);
    setNotice(null);
    try {
      const before = await api.identity.beforeRemoval(member.id);
      const said = objectOrNull<BeforeRemoval>(before.data);
      if (!before.success || !said) {
        setNotice({ tone: "problem", text: before.error ?? `What is still with ${member.full_name} could not be read, so nothing was changed. Try again.` });
        return;
      }
      if (said.refused) { setNotice({ tone: "problem", text: said.refused }); return; }
      const ok = await confirmDialog({ ...removalQuestion(member.full_name, { ...said, work: arrayOrEmpty<string>(said.work) }),
        confirmLabel: "Remove from team", danger: true });
      if (!ok) return;
      const res = await api.identity.removeFromTeam(member.id);
      if (!res.success) { setNotice({ tone: "problem", text: res.error ?? `${member.full_name} was not removed.` }); return; }
      setNotice({ tone: "ready", text: `${member.full_name} is off the team.${res.data?.kept_on_records ? " Their name stays on what they did." : ""}` });
      await loadTeam();
      reloadStaffLinks();
    } catch (e) {
      setNotice({ tone: "problem", text: e instanceof Error ? e.message : `${member.full_name} was not removed.` });
    } finally {
      setRemoving(null);
    }
  }

  // Summary counts
  const activeMembers = members.filter(countsAsActive);
  const partners = members.filter(m => m.role === "Partner").length;
  const managers = members.filter(m => m.role === "Manager").length;
  const articlesStaff = members.filter(m => m.role === "Executive" || m.role === "Reviewer").length;

  const SUMMARY_CARDS = [
    {
      label: "Total Members",
      value: members.length,
      icon: Users,
      gradient: "bg-brand",
      // A count is a statement about the firm: while the list is being read, or could not be, it is not made.
      sub: loading || listUnread ? "Active members" : `${activeMembers.length} active`,
    },
    {
      label: "Partners",
      value: partners,
      icon: Shield,
      gradient: "bg-brand",
      sub: "Senior leadership",
    },
    {
      label: "Managers",
      value: managers,
      icon: Users,
      gradient: "bg-brand",
      sub: "Team leads",
    },
    {
      label: "Articles / Staff",
      value: articlesStaff,
      icon: Users,
      gradient: "bg-brand",
      sub: "Support staff",
    },
  ];

  const list = useList(members, {
    name: (m) => m.full_name,
    email: (m) => m.email,
    role: (m) => m.role,
    joined: (m) => (hasJoined(m) ? m.created_at : null),
  });
  return (
    <div className="p-4 sm:p-6 max-w-ps-data mx-auto space-y-6">
      {/* Header */}
      <PageHeader
        title="Team"
        subtitle="Manage your firm&apos;s team members and their roles"
        actions={canInvite ? (
          <button
            onClick={() => setShowInvite(true)}
            className="flex items-center gap-1.5 bg-gold text-brand-dark text-sm px-3 py-2 rounded-lg hover:bg-gold-hover"
          >
            <UserPlus className="w-4 h-4" />
            Invite Member
          </button>
        ) : undefined}
      />

      {error && (
        <div role="alert" className="bg-state-problem-surface border border-state-problem-border rounded-lg px-4 py-3 flex gap-2 text-sm text-state-problem">
          <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
          <span>{error}</span>
        </div>
      )}

      {notice && (
        <div role={notice.tone === "problem" ? "alert" : "status"} data-team-notice=""
          className={`rounded-lg px-4 py-3 flex gap-2 text-sm border ${notice.tone === "problem"
            ? "bg-state-problem-surface border-state-problem-border text-state-problem"
            : "bg-state-ready-surface border-state-ready-border text-ps-body"}`}>
          {notice.tone === "problem" ? <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" /> : <Mail className="w-4 h-4 shrink-0 mt-0.5" />}
          <span>{notice.text}</span>
        </div>
      )}

      {/* Summary Cards */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        {SUMMARY_CARDS.map(card => (
          <div key={card.label} className="bg-white rounded-xl border border-ps-border p-4 shadow-sm">
            <div className="flex items-center gap-2 mb-3">
              <div className={`w-8 h-8 rounded-xl ${card.gradient} flex items-center justify-center shadow-sm`}>
                <card.icon className="w-4 h-4 text-white" />
              </div>
              <span className="text-xs text-ps-label">{card.label}</span>
            </div>
            <p className="text-lg font-semibold text-ps-ink">{loading || listUnread ? "—" : card.value}</p>
            <p className="text-xs text-ps-hint mt-0.5">{card.sub}</p>
          </div>
        ))}
      </div>

      {/* Tabs */}
      <div className="flex gap-1 border-b border-ps-border ps-tabs">
        <button
          onClick={() => setActiveTab("members")}
          className={`px-4 py-2 text-sm font-medium transition-colors border-b-2 -mb-px ${
            activeTab === "members"
              ? "border-brand text-brand"
              : "border-transparent text-ps-label hover:text-ps-body"
          }`}
        >
          Team Members
        </button>
        <button
          onClick={() => setActiveTab("permissions")}
          className={`px-4 py-2 text-sm font-medium transition-colors border-b-2 -mb-px flex items-center gap-1.5 ${
            activeTab === "permissions"
              ? "border-brand text-brand"
              : "border-transparent text-ps-label hover:text-ps-body"
          }`}
        >
          <Lock className="w-3.5 h-3.5" />
          Permissions
        </button>
      </div>

      {/* Tab: Team Members */}
      {activeTab === "members" && (
        <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
          <div className="px-5 py-4 border-b border-ps-border">
            <h2 className="text-sm font-semibold text-ps-ink">Team Members</h2>
            <p className="text-xs text-ps-hint mt-0.5">All staff registered under your firm</p>
          </div>

          {loading ? (
            <SectionPlaceholder label="Loading team members" shape="list" className="p-4" />
          ) : listUnread ? (
            <div className="px-5 py-8 text-sm text-ps-body" data-team-unread="">
              <p>The list of team members could not be read, so nothing is shown here. That is not the same as there being no team members.</p>
              <button type="button" onClick={() => void loadTeam()}
                className="mt-3 rounded-lg border border-ps-border px-3 py-1.5 text-sm font-medium text-ps-ink hover:border-brand focus:outline-none focus-visible:ring-2 focus-visible:ring-brand">
                Try again
              </button>
            </div>
          ) : members.length === 0 ? (
            <EmptyState
              icon={<Users size={32} />}
              className="py-10"
              title="No team members yet"
              description="Invite the people who work in your practice and give each a role. They join from the link in their invitation."
              action={
                <EmptyStateActions>
                  <EmptyStateAction requires={["team", "write"]} icon={<UserPlus size={14} />} label="Invite Member"
                    onClick={() => setShowInvite(true)} />
                </EmptyStateActions>
              }
            />
          ) : (
            <>
              <ListSearch list={list} label="Search the team" />
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b border-ps-border bg-ps-bg">
                      <SortTh list={list} by="name" className="text-left text-xs font-medium text-ps-label px-5 py-3">Name</SortTh>
                      <SortTh list={list} by="email" className="text-left text-xs font-medium text-ps-label px-3 py-3">Email</SortTh>
                      <SortTh list={list} by="role" className="text-left text-xs font-medium text-ps-label px-3 py-3">Role</SortTh>
                      <th className="text-left text-xs font-medium text-ps-label px-3 py-3">Status</th>
                      <SortTh list={list} by="joined" className="text-left text-xs font-medium text-ps-label px-3 py-3">Joined</SortTh>
                      <th className="px-5 py-3 w-10"></th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-ps-border">
                    {list.rows.map(member => {
                      const isCurrentUser = member.auth_user_id === currentUserId;
                      const isActive = member.is_active !== false;
                      const initials = member.full_name
                        .split(" ")
                        .filter(Boolean)
                        .slice(0, 2)
                        .map(n => n[0])
                        .join("")
                        .toUpperCase();
                      const joinedDate = hasJoined(member) ? formatDate(member.created_at) : "—";
                      const badge = memberBadge(member, formatDate);

                      return (
                        <tr key={member.id} className={`hover:bg-ps-bg/50 ${!isActive ? "bg-ps-bg" : ""}`}>
                          <td className="px-5 py-3">
                            <div className="flex items-center gap-2.5">
                              <div className="w-8 h-8 rounded-full bg-brand text-white flex items-center justify-center text-xs font-semibold shrink-0">
                                {initials}
                              </div>
                              <div>
                                <p className="text-sm font-medium text-ps-ink">
                                  {member.full_name}
                                  {isCurrentUser && (
                                    <span className="ml-1.5 text-xs text-ps-hint font-normal">(You)</span>
                                  )}
                                </p>
                                {employeeOfMember(staffRoster, member.id) && (
                                  <p data-on-payroll className="text-2xs text-ps-hint">In the firm&apos;s own payroll</p>
                                )}
                              </div>
                            </div>
                          </td>
                          <td className="px-3 py-3">
                            <div className="flex items-center gap-1.5 text-xs text-ps-label">
                              <Mail className="w-3 h-3 shrink-0 text-ps-disabled" />
                              {member.email}
                            </div>
                          </td>
                          <td className="px-3 py-3">
                            <span className={`text-xs px-2 py-0.5 rounded-full font-medium ${ROLE_COLORS[member.role] ?? "bg-ps-muted text-ps-label"}`}>
                              {member.role}
                            </span>
                          </td>
                          <td className="px-3 py-3">
                            <span className={`text-xs px-2 py-0.5 rounded-full ${BADGE_TONE[badge.tone]}`}>
                              {badge.label}
                            </span>
                          </td>
                          <td className="px-3 py-3 text-xs text-ps-label">{joinedDate}</td>
                          <td className="px-5 py-3">
                            {!isCurrentUser && (
                              <ActionsMenu
                                member={member}
                                onEdit={() => setEditMember(member)}
                                onDeactivate={() => handleDeactivate(member)}
                                onResend={offersResend(member) && resending !== member.id ? () => handleResend(member) : undefined}
                                onResetAuthenticator={canResetAuthenticators && member.auth_user_id
                                  ? () => setResetMember(member) : undefined}
                                onRemove={offersRemove(member) && removing === null ? () => handleRemove(member) : undefined}
                              />
                            )}
                          </td>
                        </tr>
                      );
                    })}

                    <NoMatchRow list={list} span={6} />
                  </tbody>
                </table>
              </div>
            </>
          )}
        </div>
      )}

      {/* Not behind `loading`: the list above is read again after a link is written, and a panel taken off the screen for
          that read would lose the sentence that says what was just done. The panel has its own three states. */}
      {activeTab === "members" && (
        <div className="mt-4">
          <StaffLinksPanel links={staffLinks} side="team" onChanged={() => { void loadTeam(); reloadStaffLinks(); }} />
        </div>
      )}

      {/* Tab: Permissions */}
      {activeTab === "permissions" && (
        loading ? (
          <SectionPlaceholder label="Loading team members" shape="list" />
        ) : (
          <PermissionsMatrix
            members={members}
            firmId={firmId ?? "local"}
          />
        )
      )}

      {/* Modals */}
      {showInvite && (
        <InviteModal
          onClose={() => setShowInvite(false)}
          onInvite={handleInvite}
          onAddToPayroll={practicePayrollId ? (member) => { setShowInvite(false); setPayrollFor(member); } : undefined}
        />
      )}
      {payrollFor && practicePayrollId && (
        <LazyAddEmployeeModal
          clients={[{ id: practicePayrollId, client_name: "The firm's own payroll" }]}
          lockedClientId={practicePayrollId}
          teamMember={payrollFor}
          onClose={() => setPayrollFor(null)}
          onSaved={() => { setPayrollFor(null); reloadStaffLinks(); }}
        />
      )}
      {editMember && (
        <EditRoleModal
          member={editMember}
          onClose={() => setEditMember(null)}
          onSave={handleEditRole}
        />
      )}
      {resetMember && (
        <ResetAuthenticatorModal member={resetMember} onClose={() => setResetMember(null)} />
      )}
    </div>
  );
}
