"use client";

import { useState, useEffect, useCallback } from "react";
import { Mail, Save } from "lucide-react";
import { useAuth } from "@/lib/auth/AuthContext";
import { ChangePart, ReadOnlyNotice } from "@/components/settings/ChangePart";
import { api, type ApiResp } from "@/lib/api/index";
import { Callout } from "@/components/ui/callout";
import { Input, Textarea } from "@/components/ui/field";
import { PageHeader } from "@/components/ui/page-header";
import { SectionPlaceholder } from "@/components/ui/page-frame";

// ── Types ──────────────────────────────────────────────────────────────────
type TemplateType = "invoice" | "engagement" | "document_request";

interface EmailTemplate {
  id?: string;
  template_type: TemplateType;
  subject: string;
  body: string;
  is_active: boolean;
}

// WHICH OF THESE IS ACTUALLY SENT IS THE SERVER'S ANSWER, not a sentence
// here — `status_by_kind` on GET /api/settings/email-templates, measured
// against the email service and its callers (SALES-13). These descriptions say
// what each wording is FOR; the panel below says whether it is used.
const TEMPLATE_TABS: { type: TemplateType; label: string; desc: string }[] = [
  { type: "invoice", label: "Invoice", desc: "Sent when you email the practice's own fee invoice to a client." },
  { type: "engagement", label: "Engagement", desc: "Sent when an engagement letter is ready for client review." },
  { type: "document_request", label: "Document Request", desc: "Sent to the client's portal contact when you create a document request." },
];

/** Whether a kind's mail exists, and why not — served, never spelled here. */
interface KindStatus { kind: string; is_applied: boolean; reason: string | null }

const MERGE_FIELDS = [
  { field: "{{firm_name}}", label: "Firm Name" },
  { field: "{{client_name}}", label: "Client Name" },
  { field: "{{invoice_number}}", label: "Invoice #" },
  { field: "{{invoice_amount}}", label: "Invoice Amount" },
  { field: "{{due_date}}", label: "Due Date" },
  { field: "{{financial_year}}", label: "Financial Year" },
  { field: "{{portal_link}}", label: "Portal Link" },
  { field: "{{engagement_number}}", label: "Engagement #" },
  { field: "{{engagement_title}}", label: "Engagement Title" },
  { field: "{{request_title}}", label: "Request" },
];

// WHERE EACH APPLIED KIND'S WORDING IS USED. Said per kind: the one sentence for all of them said
// "every engagement letter" under a kind that is not one.
const APPLIED_SENTENCE: Partial<Record<TemplateType, string>> = {
  invoice: "This wording is used when you email a fee invoice from My practice. A client's invoice to its own customer goes in the client's name and never carries it. If it uses {{due_date}}, an invoice with no due date goes out in our standard wording.",
  engagement: "This wording is used on every engagement letter you send.",
  document_request: "This wording is used in the email to your client's portal contact when you create a document request. If it uses {{due_date}}, a request with no needed-by date goes out in the built-in wording.",
};

// WHAT THE MAIL ADDS UNDER THE FIRM'S WORDING. The wording replaces the subject and the opening
// paragraph and nothing else, because the rest is what the mail is for. Said where it is written.
const WORDING_NOTE: Partial<Record<TemplateType, string>> = {
  invoice: "The invoice is attached, and its number, dates and amount are listed under your wording.",
  engagement: "The engagement letter itself and the closing note are added under your wording.",
  document_request: "The request, the date it is needed by (where it has one) and the sign-in link are added under your wording.",
};

const DEFAULT_TEMPLATES: Record<TemplateType, Omit<EmailTemplate, "id">> = {
  // NO DUE DATE, YEAR OR PORTAL LINK, AND THAT IS NOT A TRIM: an invoice may have no due date, holds no year the work was for, and the figures follow
  // the wording in the mail anyway. The shipped default has to be one that is always used.
  invoice: {
    template_type: "invoice",
    subject: "Invoice {{invoice_number}} from {{firm_name}}",
    body: `Dear {{client_name}},

Please find attached our invoice {{invoice_number}} for {{invoice_amount}}.

For any queries, please reply to this email.

With regards,
{{firm_name}}`,
    is_active: true,
  },
  // NO {{financial_year}} HERE, AND THAT IS NOT A TRIM. `public.engagements`
  // (migration 115) has no financial-year column, so the mail has no value to
  // put there; the server refuses the field on this kind for exactly that
  // reason, and the shipped default has to be one a CA can save.
  engagement: {
    template_type: "engagement",
    subject: "Engagement Letter from {{firm_name}} — Action Required",
    body: `Dear {{client_name}},

Please review and sign the engagement letter from {{firm_name}}.

Access your engagement letter here:
{{portal_link}}

This letter outlines the scope of services, fees, and responsibilities. Kindly review and provide your electronic signature at your earliest convenience.

With regards,
{{firm_name}}`,
    is_active: true,
  },
  // NO {{financial_year}} AND NO UPLOAD PROMISE, AND THAT IS NOT A TRIM. A document request holds no
  // financial year, and the portal cannot take an upload (a client reads a request there and answers
  // by reply). The server refuses the field on this kind and the shipped default has to be one a CA
  // can save. It is only the OPENING: the request, its needed-by date and the sign-in link follow it.
  document_request: {
    template_type: "document_request",
    subject: "{{firm_name}} has asked you for: {{request_title}}",
    body: `Dear {{client_name}},

{{firm_name}} has asked you for the following: {{request_title}}.

The details of the request, and the date it is needed by where there is one, are below.`,
    is_active: true,
  },
};

// ── Toast ──────────────────────────────────────────────────────────────────
function Toast({ message, type, onClose }: { message: string; type: "success" | "error"; onClose: () => void }) {
  useEffect(() => {
    const t = setTimeout(onClose, 4000);
    return () => clearTimeout(t);
  }, [onClose]);
  return (
    <div className={`fixed bottom-6 right-6 z-50 flex items-center gap-3 px-4 py-3 rounded-xl shadow-lg text-sm font-medium ${
      type === "success" ? "bg-state-ready text-white" : "bg-state-problem text-white"
    }`}>
      <span>{message}</span>
      <button onClick={onClose} className="text-lg leading-none">×</button>
    </div>
  );
}

// ── Template Editor ────────────────────────────────────────────────────────
function TemplateEditor({
  templateType,
  initial,
  onSave,
  onForget,
  allowedFields,
}: {
  templateType: TemplateType;
  initial: Omit<EmailTemplate, "id"> | null;
  onSave: (data: Omit<EmailTemplate, "id">) => Promise<void>;
  /** Forgets the practice's saved wording, so the mail goes back to the product's own. Absent where nothing is saved. */
  onForget?: () => Promise<void>;
  /** The merge fields this kind of mail can fill, as the server measured them. Absent for a kind
   *  with no live mail, where every field is offered and the save says it is not applied yet. */
  allowedFields?: string[];
}) {
  const [subject, setSubject] = useState(initial?.subject ?? DEFAULT_TEMPLATES[templateType].subject);
  const [body, setBody] = useState(initial?.body ?? DEFAULT_TEMPLATES[templateType].body);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  async function handleSave() {
    if (!subject.trim()) { setError("Subject is required"); return; }
    if (!body.trim()) { setError("Body is required"); return; }
    setSaving(true);
    setError("");
    try {
      await onSave({ template_type: templateType, subject: subject.trim(), body: body.trim(), is_active: true });
    } catch (e) {
      setError(e instanceof Error ? e.message : "Save failed");
    } finally {
      setSaving(false);
    }
  }

  function insertMergeField(field: string) {
    setBody((b) => b + field);
  }

  function resetToDefault() {
    const def = DEFAULT_TEMPLATES[templateType];
    setSubject(def.subject);
    setBody(def.body);
  }

  return (
    <div className="space-y-4">
      {error && <Callout tone="problem">{error}</Callout>}

      <div>
        <label className="text-xs font-medium text-ps-label block mb-1">Subject <span className="text-state-problem">*</span></label>
        <Input aria-label="Subject"
          type="text"
          value={subject}
          onChange={(e) => setSubject(e.target.value)}
          placeholder="Email subject line"
          className="bg-ps-bg"
        />
      </div>

      <div>
        <div className="flex items-center justify-between mb-1">
          <label className="text-xs font-medium text-ps-label">Body <span className="text-state-problem">*</span></label>
          <button onClick={resetToDefault} className="text-xs text-ps-hint hover:text-ps-label transition-colors">
            Reset to default
          </button>
        </div>
        <Textarea
          aria-label="Email body"
          value={body}
          onChange={(e) => setBody(e.target.value)}
          rows={10}
          className="font-mono bg-ps-bg resize-none"
        />
      </div>

      <div>
        <p className="text-xs font-medium text-ps-label mb-2">Insert merge field</p>
        <div className="flex flex-wrap gap-1.5">
          {MERGE_FIELDS.filter(({ field }) =>
            !allowedFields || allowedFields.includes(field.replace(/[{}]/g, ""))).map(({ field }) => (
            <button
              key={field}
              onClick={() => insertMergeField(field)}
              title={`Insert ${field}`}
              className="px-2.5 py-1 text-xs bg-ps-muted text-ps-label rounded-md hover:bg-brand-surface hover:text-brand border border-transparent hover:border-brand-light transition-colors font-mono"
            >
              {field}
            </button>
          ))}
        </div>
        <p className="text-xs text-ps-hint mt-1.5">Merge fields are replaced with real values when the email is sent.</p>
        {WORDING_NOTE[templateType] && (
          <p className="text-xs text-ps-hint mt-1.5">{WORDING_NOTE[templateType]}</p>
        )}
      </div>

      <div className="flex justify-end gap-3 pt-2">
        {onForget && (
          <button type="button" disabled={saving} className="text-sm text-ps-label underline disabled:opacity-50"
            onClick={async () => {
              if (saving) return;
              setSaving(true);
              setError("");
              try { await onForget(); } catch (e) { setError(e instanceof Error ? e.message : "The saved wording was not removed."); } finally { setSaving(false); }
            }}>
            Stop using this wording
          </button>
        )}
        <button
          onClick={handleSave}
          disabled={saving}
          className="flex items-center gap-2 px-5 py-2 bg-gold text-brand-dark text-sm font-medium rounded-lg hover:bg-gold-hover disabled:opacity-50 transition-colors"
        >
          <Save size={14} />
          {saving ? "Saving…" : "Save Template"}
        </button>
      </div>
    </div>
  );
}

// ── Main Page ──────────────────────────────────────────────────────────────
export default function EmailTemplatesPage() {
  const { user } = useAuth();
  const [activeTab, setActiveTab] = useState<TemplateType>("invoice");
  const [templates, setTemplates] = useState<Record<TemplateType, EmailTemplate | null>>({
    invoice: null,
    engagement: null,
    document_request: null,
  });
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  // Whether each kind's mail actually exists. The SERVER's answer — see
  // `domain/branding/email_template.KIND_IS_LIVE`, measured against the email
  // service and its callers. Three of the four are not sent today, and a CA
  // rewriting one of those is writing into a void unless the screen says so.
  const [kindStatus, setKindStatus] = useState<Record<string, KindStatus>>({});
  // The merge fields each LIVE kind can fill, as the server measured them at the sender. A kind with
  // no entry is one whose mail does not exist, and offers every field.
  const [fieldsByKind, setFieldsByKind] = useState<Record<string, string[]>>({});
  const [toast, setToast] = useState<{ message: string; type: "success" | "error" } | null>(null);

  const showToast = (message: string, type: "success" | "error") => setToast({ message, type });

  const load = useCallback(async () => {
    if (!user) return;
    setLoading(true);
    try {
      const res = await api.emailTemplates.list() as ApiResp<{
        templates: EmailTemplate[];
        status_by_kind?: Record<string, KindStatus>;
        by_kind?: Record<string, string[]>;
      }>;
      if (res.success) {
        const map: Record<TemplateType, EmailTemplate | null> = {
          invoice: null, engagement: null, document_request: null,
        };
        for (const t of res.data.templates ?? []) {
          map[t.template_type] = t;
        }
        setTemplates(map);
        setKindStatus(res.data.status_by_kind ?? {});
        setFieldsByKind(res.data.by_kind ?? {});
      }
      setLoadError(null);
    } catch (e) {
      const msg = e instanceof Error ? e.message : "Failed to load email templates";
      showToast(msg, "error");
      setLoadError(msg);
    } finally {
      setLoading(false);
    }
  }, [user]);

  useEffect(() => { load(); }, [load]);

  async function handleSave(data: Omit<EmailTemplate, "id">) {
    await api.emailTemplates.upsert(data);
    showToast("Email template saved", "success");
    await load();
  }

  async function handleForget(id: string) {
    const res = await api.emailTemplates.delete(id) as ApiResp<unknown>;
    if (!res?.success) throw new Error(res?.error || "The saved wording was not removed.");
    showToast("This email goes back to its standard wording", "success");
    await load();
  }

  const activeTabInfo = TEMPLATE_TABS.find((t) => t.type === activeTab)!;
  const activeStatus = kindStatus[activeTab];

  return (
    <>
      <div className="p-4 sm:p-6 max-w-3xl mx-auto space-y-5">
        {toast && <Toast message={toast.message} type={toast.type} onClose={() => setToast(null)} />}

        <PageHeader
          back={{ href: "/settings", label: "Settings" }}
          title="Email Templates"
          subtitle="Customize the wording of the emails your practice sends to clients. Each tab says whether that email is sent today."
        />

        <ReadOnlyNotice resource="branding" action="write" page="Email Templates" />

        {loadError && !loading && (
          <div className="flex items-center justify-between gap-3 bg-state-problem-surface border border-state-problem-border rounded-xl px-4 py-3">
            <p className="text-xs text-state-problem">
              Couldn&apos;t load your saved templates — showing defaults. {loadError}
            </p>
            <button onClick={load} className="text-xs px-3 py-1.5 border border-state-problem-border rounded-lg hover:bg-state-problem-hover text-state-problem shrink-0">
              Retry
            </button>
          </div>
        )}

        <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
          {/* Tabs */}
          <div className="border-b border-ps-border overflow-x-auto">
            <div className="flex px-2 pt-2 gap-1 min-w-max">
              {TEMPLATE_TABS.map((tab) => (
                <button
                  key={tab.type}
                  onClick={() => setActiveTab(tab.type)}
                  className={`flex items-center gap-1.5 px-4 py-2.5 text-sm font-medium rounded-t-lg transition-colors whitespace-nowrap ${
                    activeTab === tab.type
                      ? "bg-ps-bg border border-b-0 border-ps-border text-ps-ink"
                      : "text-ps-label hover:text-ps-body"
                  }`}
                >
                  <Mail size={13} />
                  {tab.label}
                  {templates[tab.type] ? (
                    <span className="w-1.5 h-1.5 rounded-full bg-state-ready-solid ml-0.5" title="Saved" />
                  ) : (
                    <span className="w-1.5 h-1.5 rounded-full bg-ps-border-strong ml-0.5" title="Using default" />
                  )}
                </button>
              ))}
            </div>
          </div>

          <div className="px-5 py-4">
            <p className="text-xs text-ps-hint mb-2">{activeTabInfo.desc}</p>
            {/* WHETHER THIS WORDING IS EVER SENT. The server's answer, rendered
                where the CA is about to type — the alternative is four tabs
                offered as equals with three of them inert, which is exactly the
                shape `BrowserOnlyNotice` was deleted for. */}
            {activeStatus && !activeStatus.is_applied && activeStatus.reason && (
              <p className="text-xs text-state-attention bg-state-attention-surface border border-state-attention-border rounded-lg px-3 py-2 mb-4">
                {activeStatus.reason}
              </p>
            )}
            {activeStatus?.is_applied && (
              <p className="text-xs text-state-ready bg-state-ready-surface border border-state-ready-border rounded-lg px-3 py-2 mb-4">
                {APPLIED_SENTENCE[activeTab] ?? "This wording is used on the email it is written for."}
              </p>
            )}
            {loading ? (
              <SectionPlaceholder label="Loading the template" shape="table" rows={4} />
            ) : (
              <ChangePart resource="branding" action="write">
                <TemplateEditor
                  key={`${activeTab}-${templates[activeTab]?.id ?? "standard"}`}
                  templateType={activeTab}
                  initial={templates[activeTab]}
                  onSave={handleSave}
                  onForget={templates[activeTab]?.id ? () => handleForget(templates[activeTab]!.id!) : undefined}
                  allowedFields={fieldsByKind[activeTab]}
                />
              </ChangePart>
            )}
          </div>
        </div>
      </div>
    </>
  );
}
