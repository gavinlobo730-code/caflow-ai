"use client";

import { getTeamMembers } from "@/lib/data/tasks";
import type { FirmUser } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/modal";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { useState, useEffect } from "react";
import {
  Plus,
  X,
  AlertCircle,
  Users,
  TrendingUp,
  Phone,
  Mail,
  Calendar,
  ArrowRight,
  UserCheck,
  FileText,
  Loader2,
} from "lucide-react";
import Link from "next/link";
import { Skeleton, LoadingRegion } from "@/components/ui/skeleton";
import { getSupabaseClient } from "@/lib/supabase/client";
import { useToast } from "@/components/ui/use-toast";
import { formatDate, todayIstISO } from "@/lib/dates/format";
import { paiseFromRupeeInput, rupeeInputFromPaise } from "@/lib/money/rupeeInput";
import { formatPaise } from "@/lib/money/format";


import { Callout } from "@/components/ui/callout";
import { PageHeader } from "@/components/ui/page-header";
import { ProposalsPanel } from "@/components/pipeline/ProposalsPanel";
import { DateInput } from "@/components/ui/date-input";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { readWindow } from "@/lib/lists/readWindow";
import { LEAD_REGISTER_WINDOW_MAX } from "@/lib/lists/window";
import { doingOf, fetchBounded, jsonPlain, type UntypedJson } from "@/lib/api/failureSentence";
import { errorMessage } from "@/lib/api";
import { useAuth } from "@/lib/auth/AuthContext";
import { isPartnerOnlyAllowed } from "@/lib/auth/permissions";
import { ListSearch } from "@/components/ui/list-tools";
import { useList } from "@/lib/table/useList";
const API = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

async function apiFetch(path: string, opts?: RequestInit) {
  const { data: { session } } = await getSupabaseClient().auth.getSession();
  const token = session?.access_token ?? "";
  const doing = doingOf(opts?.method);
  const res = await fetchBounded(`${API}${path}`, {
    ...opts,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(opts?.headers ?? {}),
    },
  }, doing);
  // A refusal is read by `errorMessage`, the one reader of it: `body.error ?? body.detail` made a validation list into "[object Object]" and a gateway's page into "HTTP 502".
  if (!res.ok) throw new Error(await errorMessage(res));
  return jsonPlain<UntypedJson>(res, doing);
}

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

type Stage =
  | "Lead"
  | "Engagement Drafted"
  | "Engagement Sent"
  | "Engagement Signed"
  | "Proposal Accepted"
  | "Onboarding";

type Source = "Referral" | "Website" | "Cold Call" | "Event" | "Other";
type EntityType =
  | "Proprietorship"
  | "Partnership"
  | "LLP"
  | "Private Limited"
  | "Public Limited"
  | "Trust"
  | "Society"
  | "Individual"
  | "HUF"
  | "AOP"
  | "BOI";

interface Lead {
  id: string;
  name: string;
  phone: string;
  email: string;
  businessName: string;
  entityType: EntityType;
  estimatedMonthlyFee: number; // stored in paise (integer arithmetic — CGST Act compliance)
  source: Source;
  notes: string;
  stage: Stage;
  lastContactDate: string; // ISO date string
  nextFollowUpDate: string; // ISO date string
  createdAt: string;
  /** The sign-in id of the member the lead is with, or "" when nobody is. */
  assignedTo: string;
}

// ---------------------------------------------------------------------------
// Constants
// ---------------------------------------------------------------------------

// Note: "Proposal Accepted" excluded from STAGES (still in Stage type for DB compat)
const STAGES: Stage[] = [
  "Lead",
  "Engagement Drafted",
  "Engagement Sent",
  "Engagement Signed",
  "Onboarding",
];

const SOURCES: Source[] = ["Referral", "Website", "Cold Call", "Event", "Other"];

// Maps between human-readable Source labels and DB CHECK values
const SOURCE_TO_DB: Record<Source, string> = {
  Referral: "referral",
  Website: "website",
  "Cold Call": "cold",
  Event: "event",
  Other: "other",
};
const DB_TO_SOURCE: Record<string, Source> = {
  referral: "Referral",
  website: "Website",
  cold: "Cold Call",
  event: "Event",
  other: "Other",
};
const ENTITY_TYPES: EntityType[] = [
  "Proprietorship",
  "Partnership",
  "LLP",
  "Private Limited",
  "Public Limited",
  "Trust",
  "Society",
  "Individual",
  "HUF",
  "AOP",
  "BOI",
];

const STAGE_COLORS: Record<Stage, { bg: string; header: string; badge: string }> = {
  Lead: {
    bg: "bg-ps-bg",
    header: "bg-ps-muted border-ps-border",
    badge: "bg-ps-border text-ps-body",
  },
  "Engagement Drafted": {
    bg: "bg-ps-bg",
    header: "bg-ps-muted border-ps-border",
    badge: "bg-ps-border text-ps-body",
  },
  "Engagement Sent": {
    bg: "bg-ps-bg",
    header: "bg-brand-surface border-brand-light",
    badge: "bg-brand-light text-brand-dark",
  },
  "Engagement Signed": {
    bg: "bg-ps-bg",
    header: "bg-state-working-surface border-state-working-border",
    badge: "bg-state-working-hover text-state-working",
  },
  "Proposal Accepted": {
    bg: "bg-ps-bg",
    header: "bg-state-working-surface border-state-working-border",
    badge: "bg-state-working-hover text-state-working",
  },
  Onboarding: {
    bg: "bg-ps-bg",
    header: "bg-state-ready-surface border-state-ready-border",
    badge: "bg-state-ready-hover text-state-ready",
  },
};

// ---------------------------------------------------------------------------
// API helpers — leads CRUD via /api/lifecycle/leads
// ---------------------------------------------------------------------------

/** Map backend lead row → frontend Lead shape */
function fromApiLead(row: Record<string, unknown>): Lead {
  const meta = (row.notes as string | null) ?? "";
  let lastContactDate = todayIstISO();
  let nextFollowUpDate = "";
  let notes = meta;
  let entityType: EntityType = "Proprietorship";
  try {
    const parsed = JSON.parse(meta) as Record<string, string>;
    if (parsed.__caflow_meta__) {
      lastContactDate = parsed.lastContactDate ?? lastContactDate;
      nextFollowUpDate = parsed.nextFollowUpDate ?? "";
      notes = parsed.userNotes ?? "";
      if (parsed.entityType) entityType = parsed.entityType as EntityType;
    }
  } catch {
    // plain text notes — leave as-is
  }
  const dbSource = (row.source as string) ?? "";
  return {
    id: row.id as string,
    name: (row.contact_name as string) ?? "",
    phone: (row.phone as string) ?? "",
    email: (row.email as string) ?? "",
    businessName: (row.company_name as string) ?? "",
    entityType,
    estimatedMonthlyFee: (row.estimated_value_paise as number) ?? 0,
    source: DB_TO_SOURCE[dbSource] ?? "Other",
    notes,
    stage: ((row.stage as string) ?? "Lead") as Stage,
    lastContactDate,
    nextFollowUpDate,
    createdAt: (row.created_at as string) ?? new Date().toISOString(),
    assignedTo: (row.assigned_to as string | null) ?? "",
  };
}

/** Map frontend Lead → backend LeadIn body */
function toApiBody(lead: Lead) {
  // Embed frontend-only fields in notes JSON so the round-trip is lossless
  const notesMeta = JSON.stringify({
    __caflow_meta__: true,
    entityType: lead.entityType,
    lastContactDate: lead.lastContactDate,
    nextFollowUpDate: lead.nextFollowUpDate,
    userNotes: lead.notes,
  });
  return {
    company_name: lead.businessName || lead.name,
    contact_name: lead.name,
    email: lead.email || null,
    phone: lead.phone || null,
    source: SOURCE_TO_DB[lead.source] ?? "other",
    stage: lead.stage,
    estimated_value_paise: lead.estimatedMonthlyFee,
    notes: notesMeta,
    assigned_to: lead.assignedTo || null,
  };
}

// The board loads its leads whole and groups them by stage here, so it asks for the most the server allows
// (LEAD_LIST_MAX in routers/lifecycle.py; a test holds the two equal). Whether that was all of them is the server's
// `has_more`, not a guess from the row count.
const LEADS_FETCH_LIMIT = LEAD_REGISTER_WINDOW_MAX;

async function apiLoadLeads(): Promise<{ leads: Lead[]; capped: boolean }> {
  const json = await apiFetch(`/api/lifecycle/leads?limit=${LEADS_FETCH_LIMIT}`);
  if (!json.success) throw new Error(json.error ?? "Failed to load leads");
  const win = readWindow<Record<string, unknown>>(json.data, "leads", LEADS_FETCH_LIMIT);
  if (!win) throw new Error("The pipeline came back in a form this screen cannot read.");
  // Drop soft-deleted rows on the raw stage string before mapping to Lead.
  const leads = win.rows.filter((row) => row.stage !== "_deleted").map(fromApiLead);
  return { leads, capped: win.hasMore };
}

async function apiCreateLead(lead: Lead): Promise<Lead> {
  const json = await apiFetch("/api/lifecycle/leads", {
    method: "POST",
    body: JSON.stringify(toApiBody(lead)),
  });
  if (!json.success) throw new Error(json.error ?? "Failed to create lead");
  return fromApiLead(json.data as Record<string, unknown>);
}

/** The lead as saved, and whether it is still this person's to see: a lead given to somebody else leaves the list of a member who did not add it. */
async function apiUpdateLead(lead: Lead): Promise<{ lead: Lead; yours: boolean }> {
  const json = await apiFetch(`/api/lifecycle/leads/${lead.id}`, {
    method: "PATCH",
    body: JSON.stringify(toApiBody(lead)),
  });
  if (!json.success) throw new Error(json.error ?? "Failed to update lead");
  const row = json.data as Record<string, unknown>;
  return { lead: fromApiLead(row), yours: row.yours !== false };
}

async function apiDeleteLead(id: string): Promise<void> {
  // Backend has no DELETE endpoint — use PATCH to mark as deleted via a special stage
  const json = await apiFetch(`/api/lifecycle/leads/${id}`, {
    method: "PATCH",
    body: JSON.stringify({ stage: "_deleted" }),
  });
  if (!json.success) throw new Error(json.error ?? "Failed to delete lead");
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

// The estimated monthly fee crosses the API as integer paise, through the one
// parser. What was here stripped every non-digit and then multiplied by 100,
// so "1234.56" became the digits "123456" and then ₹1,23,456 — a HUNDREDFOLD
// overstatement, and it lands in the pipeline value the firm forecasts on.
function rupeesToPaise(rupees: string): number | null {
  return paiseFromRupeeInput(rupees.replace(/[\s₹]/g, ""));
}


function isOverdueOrToday(dateStr: string): boolean {
  if (!dateStr) return false;
  const today = todayIstISO();
  return dateStr <= today;
}

function nextStage(stage: Stage): Stage | null {
  const idx = STAGES.indexOf(stage);
  if (idx < 0 || idx >= STAGES.length - 1) return null;
  return STAGES[idx + 1];
}

// ---------------------------------------------------------------------------
// Add / Edit Lead Modal
// ---------------------------------------------------------------------------

interface ModalProps {
  open: boolean;
  onClose: () => void;
  onSave: (lead: Lead) => Promise<void>;
  initial?: Lead | null;
  /** The members a lead can be given to; null while the list has not been read. */
  members: FirmUser[] | null;
}

const EMPTY_FORM = {
  assignedTo: "",
  name: "",
  phone: "",
  email: "",
  businessName: "",
  entityType: "Proprietorship" as EntityType,
  estimatedMonthlyFeeRupees: "",
  source: "Referral" as Source, // maps to "referral" in DB
  notes: "",
  lastContactDate: todayIstISO(),
  nextFollowUpDate: "",
};

function AddLeadModal({ open, onClose, onSave, initial, members }: ModalProps) {
  const [form, setForm] = useState(EMPTY_FORM);
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  // Both dates are optional follow-up dates, and the overdue banner and the card's "Overdue!" flag are read from the next one: text that is not a
  // date read as blank, so a lead meant to be chased on a date was saved with none and nothing said (frontend_ux-19).
  const dates = useDateProblems();

  useEffect(() => {
    if (open) {
      setErr(null);
      setSaving(false);
      if (initial) {
        setForm({
          assignedTo: initial.assignedTo,
          name: initial.name,
          phone: initial.phone,
          email: initial.email,
          businessName: initial.businessName,
          entityType: initial.entityType,
          estimatedMonthlyFeeRupees: rupeeInputFromPaise(
            initial.estimatedMonthlyFee
          ),
          source: initial.source,
          notes: initial.notes,
          lastContactDate: initial.lastContactDate,
          nextFollowUpDate: initial.nextFollowUpDate,
        });
      } else {
        setForm({ ...EMPTY_FORM, lastContactDate: todayIstISO() });
      }
    }
  }, [open, initial]);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (saving) return; // guard against duplicate submissions (double-click / Enter)
    if (dates.first) { dates.refuseWith(setErr); return; }
    const feePaise = rupeesToPaise(form.estimatedMonthlyFeeRupees);
    if (feePaise === null) {
      setErr("Estimated monthly fee isn't an amount — enter rupees, like 15000 or 15000.50.");
      return;
    }
    const lead: Lead = {
      id: initial?.id ?? `lead_${Date.now()}`,
      name: form.name.trim(),
      phone: form.phone.trim(),
      email: form.email.trim(),
      businessName: form.businessName.trim(),
      entityType: form.entityType,
      // Integer paise arithmetic — never floating point
      estimatedMonthlyFee: feePaise,
      source: form.source,
      notes: form.notes.trim(),
      stage: initial?.stage ?? "Lead",
      lastContactDate: form.lastContactDate,
      nextFollowUpDate: form.nextFollowUpDate,
      createdAt: initial?.createdAt ?? new Date().toISOString(),
      assignedTo: form.assignedTo,
    };
    setSaving(true);
    setErr(null);
    try {
      // onSave resolves only once the lead actually persists, and throws on
      // failure. We close on success; on failure we keep the modal open so the
      // user sees the error and can retry without re-entering everything.
      await onSave(lead);
      onClose();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to save lead. Please try again.");
    } finally {
      setSaving(false);
    }
  }

  if (!open) return null;

  return (
    // The shared dialog (POST-A-130): named, modal, Tab kept inside, focus given back. Its close is held while the lead is being saved.
    <Modal title={initial ? "Edit Lead" : "Add Lead"} maxWidthClass="max-w-lg" onClose={() => { if (!saving) onClose(); }}>
        <form onSubmit={handleSubmit} className="space-y-4">
          {/* Inline error — shown in-place so the user sees it without the modal closing */}
          {err && (
            <div
              role="alert"
              className="flex items-start gap-2 bg-state-problem-surface border border-state-problem-border rounded-lg px-3 py-2 text-sm text-state-problem"
            >
              <AlertCircle size={14} className="shrink-0 mt-0.5" />
              <span>{err}</span>
            </div>
          )}

          {/* Name */}
          <div>
            <label className="block text-xs font-medium text-ps-body mb-1">
              Contact Name *
            </label>
            <input aria-label="Contact Name"
              required
              value={form.name}
              onChange={(e) => setForm({ ...form, name: e.target.value })}
              placeholder="Full name"
              className="w-full rounded-lg border border-ps-border px-3 py-2 text-sm outline-none focus:border-brand focus:ring-2 focus:ring-brand-light"
            />
          </div>

          {/* Phone + Email */}
          <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
            <div>
              <label className="block text-xs font-medium text-ps-body mb-1">
                Phone *
              </label>
              <input aria-label="Phone"
                required
                type="tel"
                inputMode="numeric"
                maxLength={10}
                value={form.phone}
                onChange={(e) => setForm({ ...form, phone: e.target.value.replace(/\D/g, "").slice(0, 10) })}
                placeholder="10-digit mobile"
                className="w-full rounded-lg border border-ps-border px-3 py-2 text-sm outline-none focus:border-brand focus:ring-2 focus:ring-brand-light"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-ps-body mb-1">
                Email
              </label>
              <input aria-label="Email"
                type="email"
                value={form.email}
                onChange={(e) => setForm({ ...form, email: e.target.value })}
                placeholder="email@example.com"
                className="w-full rounded-lg border border-ps-border px-3 py-2 text-sm outline-none focus:border-brand focus:ring-2 focus:ring-brand-light"
              />
            </div>
          </div>

          {/* Business Name */}
          <div>
            <label className="block text-xs font-medium text-ps-body mb-1">
              Business Name *
            </label>
            <input aria-label="Business Name"
              required
              value={form.businessName}
              onChange={(e) =>
                setForm({ ...form, businessName: e.target.value })
              }
              placeholder="Business / firm name"
              className="w-full rounded-lg border border-ps-border px-3 py-2 text-sm outline-none focus:border-brand focus:ring-2 focus:ring-brand-light"
            />
          </div>

          {/* Entity Type + Source */}
          <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
            <div>
              <label className="block text-xs font-medium text-ps-body mb-1">
                Entity Type *
              </label>
              <select aria-label="Entity Type"
                value={form.entityType}
                onChange={(e) =>
                  setForm({ ...form, entityType: e.target.value as EntityType })
                }
                className="w-full rounded-lg border border-ps-border px-3 py-2 text-sm outline-none focus:border-brand focus:ring-2 focus:ring-brand-light"
              >
                {ENTITY_TYPES.map((t) => (
                  <option key={t}>{t}</option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-xs font-medium text-ps-body mb-1">
                Source *
              </label>
              <select aria-label="Source"
                value={form.source}
                onChange={(e) =>
                  setForm({ ...form, source: e.target.value as Source })
                }
                className="w-full rounded-lg border border-ps-border px-3 py-2 text-sm outline-none focus:border-brand focus:ring-2 focus:ring-brand-light"
              >
                {SOURCES.map((s) => (
                  <option key={s}>{s}</option>
                ))}
              </select>
            </div>
          </div>

          {/* Who the lead is with: one of the two ways a member who is not a Partner sees it (the server's rule, POST-B-035) */}
          <div>
            <label className="block text-xs font-medium text-ps-body mb-1">
              Assigned to
            </label>
            <select aria-label="Assigned to"
              value={form.assignedTo}
              onChange={(e) => setForm({ ...form, assignedTo: e.target.value })}
              className="w-full rounded-lg border border-ps-border px-3 py-2 text-sm outline-none focus:border-brand focus:ring-2 focus:ring-brand-light"
            >
              <option value="">Nobody yet</option>
              {form.assignedTo && !(members ?? []).some((m) => m.auth_user_id === form.assignedTo) && (
                <option value={form.assignedTo}>{members ? "A member who has left" : "The member it is with now"}</option>
              )}
              {(members ?? []).map((m) => (
                <option key={m.id} value={m.auth_user_id ?? ""}>{m.full_name || m.email}</option>
              ))}
            </select>
            <p className="text-2xs text-ps-hint mt-1">
              A lead is seen by the member it is assigned to, the member who added it, and the Partners.
            </p>
          </div>

          {/* Monthly fee */}
          <div>
            <label className="block text-xs font-medium text-ps-body mb-1">
              Estimated Monthly Fee (₹)
            </label>
            <input aria-label="Estimated Monthly Fee (₹)"
              type="number"
              min="0"
              value={form.estimatedMonthlyFeeRupees}
              onChange={(e) =>
                setForm({
                  ...form,
                  estimatedMonthlyFeeRupees: e.target.value,
                })
              }
              placeholder="e.g. 5000"
              className="w-full rounded-lg border border-ps-border px-3 py-2 text-sm outline-none focus:border-brand focus:ring-2 focus:ring-brand-light"
            />
          </div>

          {/* Dates */}
          <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
            <div>
              <label className="block text-xs font-medium text-ps-body mb-1">
                Last Contact Date
              </label>
              <DateInput
                aria-label="Last contact date"
                value={form.lastContactDate}
                onChange={(v) =>
                  setForm({ ...form, lastContactDate: v })
                }
                onStateChange={dates.watch("last", "Last contact date")}
                className="w-full rounded-lg border border-ps-border px-3 py-2 text-sm outline-none focus:border-brand focus:ring-2 focus:ring-brand-light"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-ps-body mb-1">
                Next Follow-up Date
              </label>
              <DateInput
                aria-label="Next follow-up date"
                anchor={form.lastContactDate || null} notBefore={form.lastContactDate || null}
                value={form.nextFollowUpDate}
                onChange={(v) =>
                  setForm({ ...form, nextFollowUpDate: v })
                }
                onStateChange={dates.watch("next", "Next follow-up date")}
                className="w-full rounded-lg border border-ps-border px-3 py-2 text-sm outline-none focus:border-brand focus:ring-2 focus:ring-brand-light"
              />
            </div>
          </div>

          {/* Notes */}
          <div>
            <label className="block text-xs font-medium text-ps-body mb-1">
              Notes
            </label>
            <textarea aria-label="Notes"
              value={form.notes}
              onChange={(e) => setForm({ ...form, notes: e.target.value })}
              rows={3}
              placeholder="Any additional context…"
              className="w-full rounded-lg border border-ps-border px-3 py-2 text-sm outline-none focus:border-brand focus:ring-2 focus:ring-brand-light resize-none"
            />
          </div>

          {/* Actions */}
          <div className="flex gap-3 pt-2">
            <button
              type="button"
              onClick={onClose}
              disabled={saving}
              className="flex-1 rounded-lg border border-ps-border px-4 py-2 text-sm font-medium text-ps-label hover:bg-ps-bg disabled:opacity-50 transition-colors"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={saving}
              className="flex-1 rounded-lg bg-gold px-4 py-2 text-sm font-medium text-brand-dark hover:bg-gold-hover disabled:opacity-60 disabled:cursor-not-allowed transition-colors flex items-center justify-center gap-2"
            >
              {saving && <Loader2 size={14} className="animate-spin" />}
              {saving
                ? initial
                  ? "Saving…"
                  : "Creating Lead…"
                : initial
                  ? "Save Changes"
                  : "Add Lead"}
            </button>
          </div>
        </form>
    </Modal>
  );
}

// ---------------------------------------------------------------------------
// Lead Card
// ---------------------------------------------------------------------------

interface LeadCardProps {
  lead: Lead;
  /** The name of the member the lead is with, or "" when nobody is or the name has not been read. */
  withWhom: string;
  onEdit: (lead: Lead) => void;
  onMoveNext: (lead: Lead) => void;
  onConvert: (lead: Lead) => void;
  onDelete: (id: string) => void;
}

function LeadCard({ lead, withWhom, onEdit, onMoveNext, onConvert, onDelete }: LeadCardProps) {
  const next = nextStage(lead.stage);
  const overdue = isOverdueOrToday(lead.nextFollowUpDate);

  return (
    <div className="bg-white rounded-lg border border-ps-border p-4 space-y-3 shadow-sm hover:shadow-md transition-shadow">
      {/* Header */}
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="text-sm font-semibold text-ps-ink leading-tight">
            {lead.name}
          </p>
          <p className="text-xs text-ps-label truncate mt-0.5">
            {lead.businessName}
          </p>
        </div>
        <div className="flex items-center gap-1 shrink-0">
          <button
            onClick={() => onEdit(lead)}
            className="text-xs text-ps-hint hover:text-ps-label px-1.5 py-0.5 rounded hover:bg-ps-muted transition-colors"
          >
            Edit
          </button>
          <button
            onClick={() => onDelete(lead.id)}
            className="text-ps-hint hover:text-state-problem transition-colors"
            aria-label="Delete lead"
          >
            <X size={14} />
          </button>
        </div>
      </div>

      {/* Meta */}
      <div className="space-y-1.5">
        <div className="flex items-center gap-1.5 text-xs text-ps-label">
          <span className="px-1.5 py-0.5 bg-ps-muted text-ps-body rounded text-3xs font-medium">
            {lead.entityType}
          </span>
          <span className="px-1.5 py-0.5 bg-ps-bg text-ps-label rounded text-3xs font-medium">
            {lead.source}
          </span>
        </div>

        {withWhom && (
          <div className="flex items-center gap-1.5 text-xs text-ps-label">
            <UserCheck size={11} className="shrink-0" />
            <span className="truncate">{withWhom}</span>
          </div>
        )}

        {lead.phone && (
          <div className="flex items-center gap-1.5 text-xs text-ps-label">
            <Phone size={11} className="shrink-0" />
            <span>{lead.phone}</span>
          </div>
        )}

        {lead.email && (
          <div className="flex items-center gap-1.5 text-xs text-ps-label">
            <Mail size={11} className="shrink-0" />
            <span className="truncate">{lead.email}</span>
          </div>
        )}

        {lead.estimatedMonthlyFee > 0 && (
          <div className="flex items-center gap-1.5 text-xs text-ps-ink font-medium">
            <TrendingUp size={11} className="shrink-0" />
            {formatPaise(lead.estimatedMonthlyFee)}/mo
          </div>
        )}

        <div className="flex items-center gap-1.5 text-xs text-ps-hint">
          <Calendar size={11} className="shrink-0" />
          <span>Last: {formatDate(lead.lastContactDate)}</span>
        </div>

        {lead.nextFollowUpDate && (
          <div
            className={`flex items-center gap-1.5 text-xs font-medium ${
              overdue ? "text-state-problem" : "text-ps-label"
            }`}
          >
            <AlertCircle size={11} className="shrink-0" />
            <span>
              Follow-up: {formatDate(lead.nextFollowUpDate)}
              {overdue && " (Overdue!)"}
            </span>
          </div>
        )}
      </div>

      {/* Actions */}
      <div className="pt-1 space-y-2">
        {lead.stage === "Onboarding" ? (
          <button
            onClick={() => onConvert(lead)}
            className="w-full flex items-center justify-center gap-1.5 rounded-lg bg-state-ready px-3 py-1.5 text-xs font-semibold text-white hover:bg-state-ready/90 transition-colors"
          >
            <UserCheck size={12} />
            Convert to Client
          </button>
        ) : lead.stage === "Lead" ? (
          <>
            <Link
              href={`/engagements?new=1&lead_id=${lead.id}&name=${encodeURIComponent(lead.businessName || lead.name || "")}&fee_paise=${lead.estimatedMonthlyFee}&email=${encodeURIComponent(lead.email || "")}`}
              className="w-full flex items-center justify-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium bg-white text-brand hover:bg-brand-surface transition-colors border border-brand-light"
            >
              <FileText size={12} />
              Draft Engagement
            </Link>
          </>
        ) : lead.stage === "Engagement Signed" ? (
          <button
            onClick={() => onMoveNext(lead)}
            className="w-full flex items-center justify-center gap-1.5 rounded-lg bg-gold px-3 py-1.5 text-xs font-semibold text-brand-dark hover:bg-gold-hover transition-colors"
          >
            Start Onboarding
            <ArrowRight size={12} />
          </button>
        ) : next ? (
          <button
            onClick={() => onMoveNext(lead)}
            className="w-full flex items-center justify-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium bg-white text-brand hover:bg-brand-surface transition-colors border border-brand-light"
          >
            Move to {next}
            <ArrowRight size={12} />
          </button>
        ) : null}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Convert to Client modal — creates client + engagement + onboarding via API
// ---------------------------------------------------------------------------

interface ConvertModalProps {
  lead: Lead | null;
  onClose: () => void;
  onConverted: (leadId: string) => void;
}

function ConvertModal({ lead, onClose, onConverted }: ConvertModalProps) {
  const [pan, setPan] = useState("");
  const [gstin, setGstin] = useState("");
  const [converting, setConverting] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const [warnings, setWarnings] = useState<string[]>([]);
  const [started, setStarted] = useState<string[]>([]);
  // What the server offers for billing the new client (POST-B-193): the client and the signed letter's fee, for My practice > Billing.
  const [billingOffer, setBillingOffer] = useState<{ fee_paise: number | null; engagement_letter_id?: string | null; sentence: string } | null>(null);
  const { userRole } = useAuth();

  if (!lead) return null;

  async function handleConvert() {
    setConverting(true);
    setErr(null);
    try {
      const json = await apiFetch(`/api/lifecycle/leads/${lead!.id}/convert`, {
        method: "POST",
        body: JSON.stringify({
          name: lead!.name,
          company_name: lead!.businessName,
          email: lead!.email || null,
          phone: lead!.phone || null,
          entity_type: lead!.entityType,
          pan: pan.trim().toUpperCase() || null,
          gstin: gstin.trim().toUpperCase() || null,
          create_onboarding: true,
        }),
      });
      if (!json.success) throw new Error(json.error ?? "Conversion failed");
      const clientId = json.data?.converted_client_id ?? "";
      setWarnings((json.data?.warnings as string[] | undefined) ?? []);
      setStarted((json.data?.started as string[] | undefined) ?? []);
      const offer = json.data?.billing_offer as { fee_paise?: unknown; sentence?: unknown } | undefined;
      setBillingOffer(offer && typeof offer.sentence === "string"
        ? { fee_paise: typeof offer.fee_paise === "number" ? offer.fee_paise : null, sentence: offer.sentence }
        : null);
      setDone(clientId);
      onConverted(lead!.id);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Conversion failed");
    } finally {
      setConverting(false);
    }
  }

  return (
    // The shared dialog (POST-A-130). Its close (Escape, a click beside it, its ×, Cancel) is held while the conversion is out: the
    // hand-built one could be closed over it, and the client was then created with nothing on the screen to say so.
    <Modal title="Convert to Client" maxWidthClass="max-w-md" note={<>{lead.name} · {lead.businessName}</>}
      onClose={() => { if (!converting) onClose(); }}>
        {done ? (
          <div className="space-y-4">
            <div className="bg-state-ready-surface border border-state-ready-border rounded-lg px-4 py-3 text-sm text-state-ready">
              ✓ Client created successfully. Onboarding workflow started.
            </div>
            {started.map((s) => <p key={s} className="text-xs text-ps-body">{s}</p>)}
            {warnings.length > 0 && (
              <div className="bg-state-attention-surface border border-state-attention-border rounded-lg px-4 py-3 text-xs text-state-attention space-y-1">
                <p className="font-semibold">Completed with warnings:</p>
                <ul className="list-disc list-inside space-y-0.5">
                  {warnings.map((w, i) => (
                    <li key={i}>{w}</li>
                  ))}
                </ul>
              </div>
            )}
            {billingOffer && (
              <div className="rounded-lg border border-ps-border bg-ps-bg px-4 py-3 text-xs text-ps-body space-y-2">
                <p>{billingOffer.sentence}</p>
                {isPartnerOnlyAllowed(userRole) ? (
                  <Link
                    href={`/practice/billing/?client=${encodeURIComponent(done)}${billingOffer.fee_paise !== null ? `&fee_paise=${billingOffer.fee_paise}` : ""}${billingOffer.engagement_letter_id ? `&letter=${encodeURIComponent(billingOffer.engagement_letter_id)}` : ""}`}
                    onClick={onClose}
                    className="inline-block rounded-lg border border-brand px-3 py-1.5 text-xs font-semibold text-brand hover:bg-white"
                  >
                    Set up billing
                  </Link>
                ) : (
                  <p className="text-ps-hint">My practice is a Partner&apos;s, so a Partner sets the billing up.</p>
                )}
              </div>
            )}
            <div className="flex gap-3">
              <button onClick={onClose} className="flex-1 rounded-lg border border-ps-border px-4 py-2 text-sm font-medium text-ps-label hover:bg-ps-bg">Close</button>
              <Link
                href={`/clients/${done}/lifecycle/`}
                onClick={onClose}
                className="flex-1 rounded-lg bg-state-ready px-4 py-2 text-sm font-semibold text-white hover:bg-state-ready/90 text-center"
              >
                View Onboarding
              </Link>
            </div>
          </div>
        ) : (
          <>
            <p className="text-sm text-ps-label">
              Creates a new client, engagement, and onboarding workflow for <strong>{lead.name}</strong>.
            </p>
            <div className="space-y-3">
              <div>
                <label className="text-xs text-ps-label font-medium">PAN (optional)</label>
                <input aria-label="PAN (optional)"
                  value={pan}
                  onChange={(e) => setPan(e.target.value.toUpperCase())}
                  maxLength={10}
                  className="w-full mt-1 px-3 py-2 text-sm border border-ps-border rounded-lg text-ps-ink font-mono focus:outline-none focus:ring-2 focus:ring-brand uppercase"
                  placeholder="AAAAA9999A"
                />
              </div>
              <div>
                <label className="text-xs text-ps-label font-medium">GSTIN (optional)</label>
                <input aria-label="GSTIN (optional)"
                  value={gstin}
                  onChange={(e) => setGstin(e.target.value.toUpperCase())}
                  maxLength={15}
                  className="w-full mt-1 px-3 py-2 text-sm border border-ps-border rounded-lg text-ps-ink font-mono focus:outline-none focus:ring-2 focus:ring-brand uppercase"
                  placeholder="22AAAAA0000A1ZC"
                />
              </div>
            </div>
            {err && <Callout tone="problem">{err}</Callout>}
            <div className="flex gap-3 pt-1">
              <button
                onClick={onClose}
                disabled={converting}
                className="flex-1 rounded-lg border border-ps-border px-4 py-2 text-sm font-medium text-ps-label hover:bg-ps-bg transition-colors disabled:opacity-50"
              >
                Cancel
              </button>
              <Button variant="plain" size="none" spinner={false}
                onClick={handleConvert}
                disabled={converting}
                className="flex-1 rounded-lg bg-state-ready px-4 py-2 text-sm font-semibold text-white hover:bg-state-ready/90 disabled:opacity-50 transition-colors"
              >
                {converting ? "Converting…" : "Convert to Client"}
              </Button>
            </div>
          </>
        )}
    </Modal>
  );
}

// ---------------------------------------------------------------------------
// Main page
// ---------------------------------------------------------------------------

export default function PipelinePage() {
  const { toast } = useToast();
  const [leads, setLeads] = useState<Lead[]>([]);
  const [leadsCapped, setLeadsCapped] = useState(false);
  const [loading, setLoading] = useState(true);
  const [modalOpen, setModalOpen] = useState(false);
  const [editLead, setEditLead] = useState<Lead | null>(null);
  const [convertLead, setConvertLead] = useState<Lead | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [members, setMembers] = useState<FirmUser[] | null>(null);
  const { userRole } = useAuth();
  const nameOf = (authId: string) => {
    const m = authId ? (members ?? []).find((x) => x.auth_user_id === authId) : undefined;
    return m ? m.full_name || m.email || "" : "";
  };

  // Whose name a lead shows: anybody who has signed in, somebody who has left included. The form offers who can be given work. A failed read leaves the list unread, and the form keeps the member it holds.
  useEffect(() => {
    let live = true;
    getTeamMembers()
      .then((rows) => { if (live) setMembers(rows.filter((m) => m.auth_user_id)); })
      .catch(() => { if (live) setMembers(null); });
    return () => { live = false; };
  }, []);

  // Load from API on mount
  useEffect(() => {
    setLoading(true);
    setLoadError(null);
    apiLoadLeads()
      .then(({ leads, capped }) => {
        setLeads(leads);
        setLeadsCapped(capped);
      })
      .catch((e) => {
        setLoadError(e instanceof Error ? e.message : "Failed to load leads");
      })
      .finally(() => {
        setLoading(false);
      });
  }, []);

  // Throws on failure so AddLeadModal can keep itself open, surface the error
  // inline and re-enable its button. On success we update state + toast.
  async function handleSave(lead: Lead) {
    const isNew = !leads.find((l) => l.id === lead.id);
    if (isNew) {
      const created = await apiCreateLead(lead);
      setLeads((prev) => [created, ...prev]);
      toast({ title: "Lead created", description: `${created.name} added to your pipeline.` });
    } else {
      const { lead: updated, yours } = await apiUpdateLead(lead);
      setLeads((prev) => (yours ? prev.map((l) => (l.id === lead.id ? updated : l)) : prev.filter((l) => l.id !== lead.id)));
      toast({
        title: "Lead updated",
        description: yours ? `${updated.name} saved.`
          : `${updated.name} saved. It is with ${nameOf(updated.assignedTo) || "another member"} now, so it has left your list.`,
      });
    }
  }

  async function handleMoveNext(lead: Lead) {
    const next = nextStage(lead.stage);
    if (!next) return;
    const updated = { ...lead, stage: next };
    // Optimistic move — revert and tell the user if the write doesn't persist.
    setLeads((prev) => prev.map((l) => (l.id === lead.id ? updated : l)));
    try {
      await apiUpdateLead(updated);
    } catch (e) {
      setLeads((prev) => prev.map((l) => (l.id === lead.id ? lead : l)));
      toast({
        variant: "destructive",
        title: "Couldn't move lead",
        description: e instanceof Error ? e.message : "Please try again.",
      });
    }
  }

  async function handleDelete(id: string) {
    // Ask first. The delete is one click on a small unlabelled X beside Edit and
    // there is no undo screen, while the Engagements step of this same workflow
    // confirms its own delete (sweep-clients-admin-03).
    const lead = leads.find((l) => l.id === id);
    const ok = await confirmDialog({
      title: "Delete this lead?",
      message: `${lead?.name ?? "This lead"}${lead?.businessName ? ` (${lead.businessName})` : ""} will be removed from the pipeline.`,
      confirmLabel: "Delete lead",
      danger: true,
    });
    if (!ok) return;
    // Optimistic remove — restore on failure so the UI never lies about state.
    const snapshot = leads;
    setLeads((prev) => prev.filter((l) => l.id !== id));
    try {
      await apiDeleteLead(id);
    } catch (e) {
      setLeads(snapshot);
      toast({
        variant: "destructive",
        title: "Couldn't delete lead",
        description: e instanceof Error ? e.message : "Please try again.",
      });
    }
  }

  function openAdd() {
    setEditLead(null);
    setModalOpen(true);
  }

  function openEdit(lead: Lead) {
    setEditLead(lead);
    setModalOpen(true);
  }

  // Pipeline summary
  const list = useList(leads, {
    lead: (l) => `${l.name} ${l.businessName} ${l.phone} ${l.email}`,
    more: (l) => `${l.entityType} ${l.source} ${l.notes} ${nameOf(l.assignedTo) ?? ""}`,
    followUp: (l) => l.nextFollowUpDate,
  });
  const totalLeads = leads.length;
  // Estimated MRR (Monthly Recurring Revenue) — sum of all leads' monthly fees in paise
  const estimatedMRRPaise = leads.reduce(
    (sum, l) => sum + l.estimatedMonthlyFee,
    0
  );

  // Follow-up overdue banner
  const overdueLeads = leads.filter(
    (l) => l.nextFollowUpDate && isOverdueOrToday(l.nextFollowUpDate)
  );

  return (
    <div className="p-4 sm:p-6 max-w-[1400px] mx-auto space-y-4">
      {/* Header */}
      <PageHeader
        breadcrumbs={[{ label: "Clients", href: "/clients" }, { label: "Pipeline" }]}
        title="Prospect Pipeline"
        subtitle={userRole && !isPartnerOnlyAllowed(userRole)
          ? "The prospects assigned to you and the ones you added. A Partner sees them all."
          : "Track and convert prospective clients through your sales funnel"}
        actions={
          <button
            onClick={openAdd}
            className="flex items-center gap-2 rounded-lg bg-gold px-4 py-2 text-sm font-medium text-brand-dark hover:bg-gold-hover transition-colors"
          >
            <Plus size={15} />
            Add Lead
          </button>
        }
      />

      {/* Summary bar */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <div className="bg-white rounded-lg border border-ps-border px-4 py-3">
          <p className="text-xs text-ps-label">Total Leads</p>
          <p className="text-xl font-bold text-ps-ink mt-0.5">
            <Users size={14} className="inline mr-1 text-brand" />
            {totalLeads}{leadsCapped ? "+" : ""}
          </p>
        </div>
        <div className="bg-white rounded-lg border border-ps-border px-4 py-3">
          <p className="text-xs text-ps-label">Est. MRR (if all convert)</p>
          <p className="text-xl font-bold text-ps-ink mt-0.5">
            {formatPaise(estimatedMRRPaise)}
          </p>
        </div>
        {STAGES.slice(0, 2).map((stage) => {
          const count = leads.filter((l) => l.stage === stage).length;
          return (
            <div
              key={stage}
              className="bg-white rounded-lg border border-ps-border px-4 py-3"
            >
              <p className="text-xs text-ps-label">{stage}</p>
              <p className="text-xl font-bold text-ps-ink mt-0.5">{count}</p>
            </div>
          );
        })}
      </div>

      {/* Overdue follow-up banner */}
      {overdueLeads.length > 0 && (
        <div className="flex items-start gap-3 bg-state-problem-surface border border-state-problem-border rounded-lg px-4 py-3">
          <AlertCircle size={16} className="text-state-problem shrink-0 mt-0.5" />
          <div className="text-sm text-state-problem">
            <span className="font-semibold">
              {overdueLeads.length} follow-up
              {overdueLeads.length > 1 ? "s" : ""} overdue or due today:
            </span>{" "}
            {overdueLeads.map((l) => l.name).join(", ")}
          </div>
        </div>
      )}

      {/* Load error banner */}
      {loadError && (
        <div role="alert" className="flex items-start gap-3 bg-state-problem-surface border border-state-problem-border rounded-lg px-4 py-3">
          <AlertCircle size={16} className="text-state-problem shrink-0 mt-0.5" />
          <div className="flex-1 text-sm text-state-problem">
            <span className="font-semibold">Failed to load leads: </span>
            {loadError}
          </div>
          <button
            onClick={() => setLoadError(null)}
            className="text-state-problem shrink-0"
            aria-label="Dismiss"
          >
            <X size={14} />
          </button>
        </div>
      )}

      <ListSearch list={list} label="Search the leads" className="px-0 py-0" />

      {/* Kanban board — skeleton columns while loading, real board otherwise */}
      {loading ? (
        <LoadingRegion label="Loading the pipeline">
          <div className="flex gap-4 overflow-x-auto pb-4">
            {STAGES.map((stage) => (
              <div key={stage} className="min-w-[280px] flex-none">
                <Skeleton className="h-11 w-full rounded-xl" />
                <div className="mt-3 space-y-3">
                  {[0, 1, 2].map((i) => (
                    <Skeleton key={i} className="h-28 w-full rounded-xl" />
                  ))}
                </div>
              </div>
            ))}
          </div>
        </LoadingRegion>
      ) : (
      <div role="region" aria-label="Sales pipeline by stage" tabIndex={0} className="flex gap-4 overflow-x-auto pb-4 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand">
        {STAGES.map((stage) => {
          const stageLeads = list.rows.filter((l) => l.stage === stage);
          const colors = STAGE_COLORS[stage];
          return (
            <div
              key={stage}
              className={`min-w-[280px] flex-none rounded-xl border ${colors.header} overflow-hidden`}
            >
              {/* Column header */}
              <div className={`px-4 py-3 border-b ${colors.header}`}>
                <div className="flex items-center justify-between">
                  <span className="text-sm font-semibold text-ps-ink">
                    {stage}
                  </span>
                  <span
                    className={`text-xs font-bold px-2 py-0.5 rounded-full ${colors.badge}`}
                  >
                    {stageLeads.length}
                  </span>
                </div>
              </div>

              {/* Cards */}
              <div className={`p-3 space-y-3 min-h-[200px] ${colors.bg}`}>
                {stageLeads.length === 0 && (
                  <div className="text-center py-10 text-xs text-ps-label">
                    {list.query ? "No lead here matches the search" : "No leads in this stage"}
                  </div>
                )}
                {stageLeads.map((lead) => (
                  <LeadCard
                    key={lead.id}
                    lead={lead}
                    withWhom={nameOf(lead.assignedTo)}
                    onEdit={openEdit}
                    onMoveNext={handleMoveNext}
                    onConvert={setConvertLead}
                    onDelete={handleDelete}
                  />
                ))}
              </div>
            </div>
          );
        })}
      </div>
      )}

      {/* Fee proposals to the leads (POST-A-201): a link the client accepts or declines once. */}
      <ProposalsPanel leads={leads.map((l) => ({ id: l.id, label: l.businessName || l.name || "Unnamed lead" }))} />

      {/* Modals */}
      <AddLeadModal
        members={members && members.filter((m) => m.can_be_given_work)}
        open={modalOpen}
        onClose={() => {
          setModalOpen(false);
          setEditLead(null);
        }}
        onSave={handleSave}
        initial={editLead}
      />
      <ConvertModal
        lead={convertLead}
        onClose={() => setConvertLead(null)}
        onConverted={(leadId) => {
          setLeads((prev) => prev.filter((l) => l.id !== leadId));
          setConvertLead(null);
        }}
      />
    </div>
  );
}
