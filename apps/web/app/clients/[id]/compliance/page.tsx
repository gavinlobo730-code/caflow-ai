"use client";

import Link from "next/link";
import { Button } from "@/components/ui/button";
import { useEffect, useState, useCallback } from "react";
import { pruneSelection } from "@/lib/table/pruneSelection";
import { CheckCircle, Download, X } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { TableSkeleton } from "@/components/ui/skeleton";
import { downloadCsv } from "@/components/ui/data-table";
import { toCsv } from "@/lib/table/process";
import { getComplianceCalendarDirect, getObligationNames, getReopenRule, getTdsMonthBooks, markFiled as markObligationFiled, obligationName, reopenObligation, seedComplianceCalendar, setObligationRequired } from "@/lib/data/compliance";
import type { ComplianceEntry, ReopenRule, TdsMonthBooks } from "@/lib/data/compliance";
import { usePermissions } from "@/lib/auth/AuthContext";
import { formatDate } from "@/lib/services/formatting";
import { useClientNav, getCurrentFinancialYear } from "@/lib/workspace/ClientNavContext";
import { writeTimelineEvent } from "@/lib/services/timeline";
import { getSupabaseClient } from "@/lib/supabase/client";
import { todayIstISO } from "@/lib/dates/format";
import { isOverdue } from "@/lib/compliance/overdue";
import { MarkFiledModal } from "@/components/compliance/MarkFiledModal";
import { ReopenObligationModal } from "@/components/compliance/ReopenObligationModal";
import { NO_TAX_DEDUCTED_STATEMENT_TYPES, NO_TAX_DEDUCTED_TYPES, ObligationRequiredModal, taxTaken } from "@/components/compliance/ObligationRequiredModal";
import { EditNoticeReadingModal } from "@/components/compliance/EditNoticeReadingModal";
import type { NoticeReadingForm } from "@/lib/compliance/noticeReading";
import { describeFilingOutcome } from "@/lib/compliance/filingOutcome";
import { useToast } from "@/components/ui/use-toast";
import { formatRangeLabel } from "@/lib/dates/periods";
import { useClientEntityType, offerWhenKnown } from "@/lib/clients/useClientEntityType";
import { hasMcaObligations, mcaRegime } from "@/lib/entityObligations";
import { api, errorMessage, type DueDateExtension } from "@/lib/api";
import { arrayOrEmpty } from "@/lib/api/shape";
import { browserFailureOf, doingOf, failureSentence, fetchBounded, jsonPlain, type UntypedJson, LONG_REQUEST_BOUND_MS } from "@/lib/api/failureSentence";
import { AiDisclosure } from "@/components/ai/AiDisclosure";
import { EmptyState } from "@/components/ui/states";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { Textarea } from "@/components/ui/field";
import { GstFilingBarPanel } from "@/components/gst/GstFilingBarPanel";
import { CalendarNotes } from "@/components/compliance/CalendarNotes";
import { statusWords } from "@/lib/text/statusWords";
import type { Body } from "@/lib/api/contract";

const API = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

/** A refusal comes back in the envelope a caller reads. The notice extractor
 *  refuses with HTTPException (a 502 when the AI read fails, a 503 when it is
 *  not configured), whose body is `{"detail": "..."}` with no `error` key —
 *  and a gateway's 502 may not be JSON at all. `errorMessage` reads both. */
async function apiFetch(path: string, opts?: RequestInit) {
  const { data: { session } } = await getSupabaseClient().auth.getSession();
  const token = session?.access_token ?? "";
  // A request that gets no answer, and a page that is not JSON, are said in the product's words (POST-A-406), by what the request was.
  const doing = doingOf(opts?.method);
  const res = await fetchBounded(`${API}${path}`, {
    ...opts,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(opts?.headers ?? {}),
    },
  }, doing);
  if (!res.ok) return { success: false, data: null, error: await errorMessage(res) };
  return jsonPlain<UntypedJson>(res, doing);
}

type ComplianceSubTab = "all" | "gst" | "tds" | "income_tax" | "mca";

const FILING_STATUS_COLORS: Record<string, string> = {
  pending: "bg-state-attention-surface text-state-attention",
  in_progress: "bg-state-working-surface text-state-working",
  filed: "bg-state-ready-surface text-state-ready",
  overdue: "bg-state-problem-surface text-state-problem",
  na: "bg-ps-muted text-ps-label",
};

interface MarkFiledForm {
  id: string;
  arn: string;
}

// Which sub-tabs are ENGAGEMENT-scoped, and the label to use in the empty-state
// sentence for each. GST is excluded on purpose: generate_default_for_client's
// no-engagement fallback generates GST obligations for any client with a GSTIN
// recorded, engagement or not, so an empty GST tab is never explained by a
// missing engagement.
const ENGAGEMENT_SCOPED_LABEL: Partial<Record<ComplianceSubTab, string>> = {
  income_tax: "Income Tax",
  tds: "TDS",
  mca: "MCA",
};

// ── Notices Section ────────────────────────────────────────────────────────

function NoticesSection({ clientId }: { clientId: string }) {
  const [notices, setNotices] = useState<Record<string, unknown>[]>([]);
  // Distinguishes "fetch failed" from "no notices extracted yet".
  const [noticesError, setNoticesError] = useState<string | null>(null);
  const [showExtract, setShowExtract] = useState(false);
  const [noticeText, setNoticeText] = useState("");
  const [extracting, setExtracting] = useState(false);
  // The server's sentence when an extraction is refused. The panel and the
  // pasted text stay put so the CA can retry or enter the notice by hand.
  const [extractError, setExtractError] = useState<string | null>(null);

  const loadNotices = useCallback(async () => {
    // Direct Supabase (RLS-scoped: government_notices carries firm-isolation +
    // assignment-scope + internal-client-guardrail policies, same pattern as
    // sales/page.tsx's load()) — was previously an unconditional apiFetch on
    // mount hitting the FastAPI list_notices handler for no reason beyond a
    // plain .select("*").eq(firm_id).eq(client_id).
    const { data, error } = await getSupabaseClient()
      .from("government_notices")
      .select("*")
      .eq("client_id", clientId)
      .order("created_at", { ascending: false });
    if (error) {
      setNotices([]);
      // The Supabase client hands back a plain object, not an Error: for a request that got no answer its `code` says so (lib/supabase/plainRestFetch) and the sentence is said for what this screen was doing; a database's own message is left as it is.
      setNoticesError(browserFailureOf(error) ? failureSentence(error, "Couldn't load government notices.", "read") : (error.message || "Couldn't load government notices."));
      return;
    }
    setNotices(data ?? []);
    setNoticesError(null);
  }, [clientId]);

  useEffect(() => { loadNotices(); }, [loadNotices]);

  // THE RESULT IS READ, AND ONLY SUCCESS CLOSES THE PANEL. This used to await
  // the POST, ignore what came back, and then close the panel, clear the text
  // and reload an unchanged list — so a refused extraction looked exactly like
  // "nothing happened", and the pasted notice was gone. With no finally, a
  // network throw also left "Extracting…" on the button for good.
  async function extract() {
    setExtracting(true);
    setExtractError(null);
    try {
      const res = await apiFetch("/api/document-intelligence-v2/notices/extract", {
        // A model reads the notice: the long bound, so a slow reading is not cut off and one that never answers still ends (POST-A-470).
        signal: AbortSignal.timeout(LONG_REQUEST_BOUND_MS),
        method: "POST",
        body: JSON.stringify({ client_id: clientId, document_text: noticeText } satisfies Body<"POST /api/document-intelligence-v2/notices/extract">),
      });
      if (!res?.success) {
        setExtractError(res?.error ?? "The notice could not be extracted. Nothing was saved.");
        return;
      }
      setShowExtract(false);
      setNoticeText("");
      await loadNotices();
    } catch (e) {
      setExtractError(failureSentence(e, "The notice could not be extracted.", "write"));
    } finally {
      setExtracting(false);
    }
  }

  // Approving is what CREATES the response task and tells the partners (ai-16):
  // an extracted notice is held for review and nothing is made from it until a CA
  // approves it. So the answer is read — the server's sentence is shown when it
  // refuses — rather than assumed, and the list reloads either way.
  const [approveError, setApproveError] = useState<string | null>(null);
  async function approveNotice(id: string) {
    setApproveError(null);
    try {
      const res = await apiFetch(`/api/document-intelligence-v2/notices/${id}/approve`, { method: "POST" });
      if (!res?.success) {
        setApproveError(res?.error ?? "The notice could not be approved. No task was created.");
      }
    } catch (e) {
      setApproveError(failureSentence(e, "The notice could not be approved.", "write"));
    }
    loadNotices();
  }

  // A CA corrects what the model read BEFORE approving it (the server refuses once approved). Only success closes the modal, and
  // the server's sentence is shown when it refuses a value, so a typo is told to the person and not lost.
  const [editing, setEditing] = useState<Record<string, unknown> | null>(null);
  const [editBusy, setEditBusy] = useState(false);
  const [editError, setEditError] = useState<string | null>(null);
  async function saveCorrection(patch: Partial<NoticeReadingForm>) {
    if (!editing || editBusy) return;
    setEditBusy(true);
    setEditError(null);
    try {
      const res = await apiFetch(`/api/document-intelligence-v2/notices/${editing.id as string}/reading`, {
        method: "PATCH",
        body: JSON.stringify(patch satisfies Body<"PATCH /api/document-intelligence-v2/notices/{notice_id}/reading">),
      });
      if (!res?.success) {
        setEditError(res?.error ?? "The correction could not be saved. Nothing was changed.");
        return;
      }
      setEditing(null);
      await loadNotices();
    } catch (e) {
      setEditError(failureSentence(e, "The correction could not be saved.", "write"));
    } finally {
      setEditBusy(false);
    }
  }

  /** Where a notice's answer goes next (POST-A-162). One in appeal is moved on the income-tax register, which records the appeal. */
  const NEXT_STAGE: Record<string, { to: string; say: string }> = {
    open: { to: "in_progress", say: "Start work" },
    in_progress: { to: "responded", say: "Answer sent" },
    responded: { to: "closed", say: "Close" },
  };

  async function moveNotice(id: string, to: string) {
    setApproveError(null);
    try {
      const res = await apiFetch(`/api/document-intelligence-v2/notices/${id}/status`, {
        method: "PATCH", body: JSON.stringify({ status: to } satisfies Body<"PATCH /api/document-intelligence-v2/notices/{notice_id}/status">),
      });
      if (!res?.success) { setApproveError(res?.error ?? "The notice was not moved."); return; }
      await loadNotices();
    } catch (e) {
      setApproveError(failureSentence(e, "The notice was not moved.", "write"));
    }
  }

  const STATUS_COLORS: Record<string, string> = {
    open: "bg-state-problem-surface text-state-problem",
    in_progress: "bg-state-working-surface text-state-working",
    responded: "bg-state-ready-surface text-state-ready",
    closed: "bg-ps-muted text-ps-label",
    appeal: "bg-brand-surface text-brand",
  };

  return (
    <Card>
      <CardHeader className="pb-2">
        <div className="flex justify-between items-center">
          <CardTitle className="text-sm">Government Notices ({notices.length})</CardTitle>
          <button onClick={() => setShowExtract(!showExtract)}
            className="text-xs px-3 py-1 bg-gold text-brand-dark rounded hover:bg-gold-hover">
            + Extract Notice
          </button>
        </div>
      </CardHeader>
      <CardContent className="space-y-3">
        {showExtract && (
          <div className="border rounded p-4 bg-ps-bg space-y-3">
            <p className="text-xs font-medium text-state-attention">⚠ CA Review Required — AI extraction only. The notice is held for review: no task is created and nobody is alerted until a CA approves it.</p>
            <AiDisclosure surface="notice_extraction" />
            <Textarea aria-label="Government notice text" placeholder="Paste government notice text here…"
              value={noticeText} onChange={(e) => setNoticeText(e.target.value)}
              rows={6} />
            {extractError && (
              <p role="alert" className="text-xs text-state-problem">{extractError}</p>
            )}
            <div className="flex gap-2">
              <Button variant="plain" size="none" spinner={false} onClick={extract} disabled={extracting || !noticeText}
                className="px-3 py-1 bg-gold text-brand-dark rounded text-sm disabled:opacity-50">
                {extracting ? "Extracting…" : "Extract"}
              </Button>
              <button onClick={() => { setShowExtract(false); setExtractError(null); }} className="px-3 py-1 border rounded text-sm">Cancel</button>
            </div>
          </div>
        )}
        {noticesError ? (
          <div className="text-center py-4 space-y-2">
            <p className="text-sm text-state-problem font-medium">{noticesError}</p>
            <button onClick={loadNotices} className="text-xs px-3 py-1 border border-ps-border rounded hover:bg-ps-bg text-ps-body">Retry</button>
          </div>
        ) : notices.length === 0 ? (
          <EmptyState
            className="py-6"
            title="No government notices recorded yet"
            description="Paste the text of a notice the client received and the reading is held here for a CA to check before any task is created."
            action={
              <EmptyStateActions>
                <EmptyStateAction requires={["compliance", "write"]} label="Extract Notice" onClick={() => setShowExtract(true)} />
              </EmptyStateActions>
            }
          />
        ) : (
          <>
          {approveError && (
            <p role="alert" className="text-xs text-state-problem">{approveError}</p>
          )}
          <div className="ps-table-scroll">
            <table className="w-full text-sm border-collapse">
              <thead>
                <tr className="bg-ps-bg text-left text-xs">
                  <th className="px-3 py-2 border-b">Authority</th>
                  <th className="px-3 py-2 border-b">Type</th>
                  <th className="px-3 py-2 border-b">Reference</th>
                  <th className="px-3 py-2 border-b">Response Due</th>
                  <th className="px-3 py-2 border-b">Status</th>
                  <th className="px-3 py-2 border-b">CA Approved</th>
                </tr>
              </thead>
              <tbody>
                {notices.map((n) => (
                  <tr key={n.id as string} className="border-b hover:bg-ps-bg">
                    <td className="px-3 py-2 font-medium text-xs">{n.authority as string}</td>
                    <td className="px-3 py-2 text-xs">{(n.notice_type as string)?.replace(/_/g, " ")}{n.section ? `, s.${n.section as string}` : ""}</td>
                    <td className="px-3 py-2 text-xs font-mono">{n.reference_no as string ?? "—"}</td>
                    <td className="px-3 py-2 text-xs">{formatDate(n.response_due_date as string | null)}</td>
                    <td className="px-3 py-2">
                      <span className={`text-xs px-2 py-0.5 rounded-full ${STATUS_COLORS[n.status as string] ?? ""}`}>
                        {n.status === "appeal" ? "in appeal" : (n.status as string)?.replace(/_/g, " ")}
                      </span>
                      {Boolean(n.ca_approved) && NEXT_STAGE[n.status as string] && (
                        <Button variant="plain" size="none" spinner={false} onClick={() => moveNotice(n.id as string, NEXT_STAGE[n.status as string].to)}
                          className="ml-2 text-xs px-2 py-0.5 border rounded hover:bg-ps-bg text-ps-body">
                          {NEXT_STAGE[n.status as string].say}
                        </Button>
                      )}
                    </td>
                    <td className="px-3 py-2">
                      {n.ca_approved ? (
                        <span className="text-xs text-state-ready">✓ Approved</span>
                      ) : (
                        <div className="flex items-center gap-2">
                          <span className="text-xs text-state-attention">Pending review</span>
                          <button onClick={() => { setEditError(null); setEditing(n); }}
                            className="text-xs px-2 py-0.5 border rounded hover:bg-ps-bg text-ps-body">
                            Correct
                          </button>
                          <Button variant="plain" size="none" spinner={false} onClick={() => approveNotice(n.id as string)}
                            className="text-xs px-2 py-0.5 border rounded hover:bg-state-ready-surface text-state-ready">
                            CA Approve
                          </Button>
                        </div>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          </>
        )}
      </CardContent>
      {editing && (
        <EditNoticeReadingModal
          key={editing.id as string}
          notice={editing}
          busy={editBusy}
          error={editError}
          onSave={saveCorrection}
          onClose={() => { setEditing(null); setEditError(null); }}
        />
      )}
    </Card>
  );
}

export default function CompliancePage() {
  // A timeline event records WHEN SOMETHING HAPPENED, so its financial year is
  // the one we are actually in. It used to be whatever year the client header
  // was set to, which meant browsing back to FY 2024-25 and then marking a
  // filing done today stamped the event into 2024-25 and hid it from this
  // year's feed. Nothing on this page is filtered by year, so there is no
  // picker to move here — only a wrong value to stop reading.
  const { clientId } = useClientNav();
  // Which workspaces this entity can legitimately use. MCA/ROC is the one that
  // is not universal — see lib/entityObligations.ts.
  const entity = useClientEntityType(clientId);
  const entityType = entity.entityType;
  const offerMcaWorkspace = offerWhenKnown(entity, hasMcaObligations);
  const [compliance, setCompliance] = useState<ComplianceEntry[]>([]);
  // POST-B-324: the notification behind each recorded extension, by id, from the central list (read once; empty until one is recorded).
  const [extensions, setExtensions] = useState<Record<string, string>>({});
  useEffect(() => {
    let live = true;
    api.dueDateExtensions.list()
      .then((res) => {
        if (!live || !res?.success) return;
        setExtensions(Object.fromEntries(arrayOrEmpty<DueDateExtension>(res.data?.rows).map((r) => [r.id, r.notification])));
      })
      .catch(() => { /* the note still says the date was extended and from what; it names the notification once the list reads */ });
    return () => { live = false; };
  }, []);
  const [loading, setLoading] = useState(true);
  // Distinguishes "fetch failed" from "no compliance obligations yet".
  const [loadError, setLoadError] = useState<string | null>(null);
  const [subTab, setSubTab] = useState<ComplianceSubTab>("all");
  const [markFiled, setMarkFiled] = useState<MarkFiledForm | null>(null);
  const [filingLoading, setFilingLoading] = useState(false);
  // The server's sentence when the last attempt was refused, shown in the
  // prompt — the old inline form had no catch, so a refusal vanished.
  const [filingError, setFilingError] = useState<string | null>(null);
  // Whether the bulk prompt (ONE filing date for the selection) is open.
  const [bulkPromptOpen, setBulkPromptOpen] = useState(false);
  const { toast } = useToast();
  const [savingCalendar, setSavingCalendar] = useState(false);
  /** This client's obligations as a calendar file (POST-A-142). The server picks and builds it (overdue ones are in it, filed ones are not,
   *  and with no window it is today and a year ahead); this saves it, and says so in words if the server refused. */
  async function saveCalendarFile() {
    setSavingCalendar(true);
    try {
      await api.complianceOps.exportCalendar({ client_id: clientId });
    } catch (e: unknown) {
      toast({ title: "Could not download the calendar file", description: failureSentence(e, "Try again.", "read") });
    } finally {
      setSavingCalendar(false);
    }
  }
  // Reopening a recorded filing (POST-A-267, item 3): offered only to a person who holds compliance.approve and only on the
  // obligation types the SERVER says it will reopen, so the browser holds no list of them.
  const { can } = usePermissions();
  const canReopen = can("compliance", "approve");
  const mayMarkFiled = can("compliance", "write");
  const [reopenRule, setReopenRule] = useState<ReopenRule>({ types: [], maxReasonChars: 500, notRequirableTypes: [] });
  // Each obligation by its name ("GSTR-3B", "TDS deposit — salaries"), the server's one list (POST-A-687); the key where none is held.
  const [names, setNames] = useState<Record<string, string>>({});
  useEffect(() => { let live = true; getObligationNames().then((n) => { if (live) setNames(n); }); return () => { live = false; }; }, []);
  const nameOf = (key: string | null | undefined) => obligationName(names, key);
  // Recording an obligation as NOT REQUIRED of this client, or taking that back (POST-A-267, item 4): the same person and the same
  // server-held list of types, `compliance.approve`.
  const [requiredForm, setRequiredForm] = useState<{ id: string; required: boolean } | null>(null);
  const [requiredSaving, setRequiredSaving] = useState(false);
  const [requiredError, setRequiredError] = useState<string | null>(null);
  const [reopenId, setReopenId] = useState<string | null>(null);
  const [reopening, setReopening] = useState(false);
  const [reopenError, setReopenError] = useState<string | null>(null);
  useEffect(() => {
    if (!canReopen) return;
    let live = true;
    getReopenRule().then((rule) => { if (live) setReopenRule(rule); });
    return () => { live = false; };
  }, [canReopen]);
  // What the books hold for each open monthly TDS deposit whose month has ended (POST-A-674), read again whenever the calendar is: a
  // month whose books hold no tax says so on its row instead of "overdue", and its button records the CA's statement. A read that
  // fails leaves the rows as they were, saying nothing about the books.
  const [tdsBooks, setTdsBooks] = useState<Record<string, TdsMonthBooks>>({});
  useEffect(() => {
    if (!clientId || clientId === "_placeholder" || !compliance.some((c) => NO_TAX_DEDUCTED_TYPES.includes(c.compliance_type))) {
      setTdsBooks({});
      return;
    }
    let live = true;
    getTdsMonthBooks(clientId).then((m) => { if (live) setTdsBooks(m); }).catch(() => { if (live) setTdsBooks({}); });
    return () => { live = false; };
  }, [clientId, compliance]);
  const [selected, setSelected] = useState<Set<string>>(new Set());

  // A selection may only name rows still on screen (see lib/table/pruneSelection).
  useEffect(() => { setSelected((s) => pruneSelection(s, compliance.map((c) => c.id))); }, [compliance]);
  // Whether this client has ANY active service engagement. ITR/TDS/MCA
  // obligations are engagement-scoped by design (generate_default_for_client's
  // own docstring), so an empty list on those sub-tabs can mean "nothing due"
  // or "no engagement recorded to generate anything from" — two different
  // things the CA needs told apart. null while unknown/still loading, so the
  // generic empty-state message shows rather than a wrong claim being made
  // before the read completes.
  const [hasActiveEngagement, setHasActiveEngagement] = useState<boolean | null>(null);
  const [bulkBusy, setBulkBusy] = useState(false);
  // One action at a time: every button that starts work waits for whichever
  // is already running. Guarding each on its own flag alone let two fire at
  // once, and the second could act on what the first was still changing.
  const actionInFlight = bulkBusy || filingLoading;
  const [bulkError, setBulkError] = useState<string | null>(null);

  const today = todayIstISO();

  useEffect(() => {
    if (!clientId || clientId === "_placeholder") return;
    async function load() {
      setLoading(true);
      setLoadError(null);
      try {
        let comp = await getComplianceCalendarDirect(clientId);
        if (comp.length === 0) {
          // Best-effort auto-seed — its own failure doesn't block the page;
          // if seeding didn't run, the re-fetch below just stays empty
          // (a genuine "nothing yet", not a load failure).
          await seedComplianceCalendar(clientId).catch(() => undefined);
          comp = await getComplianceCalendarDirect(clientId);
        }
        setCompliance(comp);
      } catch (e) {
        setCompliance([]);
        setLoadError(failureSentence(e, "Couldn't load the compliance calendar.", "read"));
      } finally {
        setLoading(false);
      }
    }
    load();
  }, [clientId]);

  // Asked of the server, which answers from the engagement's scope and never its fees (the table is a Partner's
  // to read, so a browser read of it would tell a Manager "no engagement" about a client who has one). This only
  // explains an empty tab, it decides nothing.
  useEffect(() => {
    if (!clientId || clientId === "_placeholder") return;
    let cancelled = false;
    (async () => {
      let answer: boolean | null = null;
      try {
        const res = await apiFetch(`/api/compliance/engagement-status?client_id=${encodeURIComponent(clientId)}`);
        // A failed read leaves the question unanswered rather than asserting
        // "no engagement" — the generic empty-state message is the safe default.
        answer = res?.success && typeof res.data?.has_active_engagement === "boolean"
          ? (res.data.has_active_engagement as boolean) : null;
      } catch {
        answer = null;
      }
      if (!cancelled) setHasActiveEngagement(answer);
    })();
    return () => { cancelled = true; };
  }, [clientId]);

  useEffect(() => { setSelected(new Set()); }, [subTab]);

  // If the entity type resolves to one that cannot hold MCA obligations while
  // that sub-tab happens to be selected (a deep link, or a switch of client),
  // there would otherwise be no pill left to get back to "all" from.
  useEffect(() => {
    if (subTab === "mca" && !entity.loading && !offerMcaWorkspace) setSubTab("all");
  }, [subTab, entity.loading, offerMcaWorkspace]);

  async function reloadCompliance() {
    if (!clientId || clientId === "_placeholder") return;
    try {
      const comp = await getComplianceCalendarDirect(clientId);
      setCompliance(comp);
      setLoadError(null);
    } catch (e) {
      setLoadError(failureSentence(e, "Couldn't reload the compliance calendar.", "read"));
    }
  }

  async function handleMarkFiled(v: { filedDate: string; arn: string }) {
    if (!markFiled) return;
    setFilingLoading(true);
    setFilingError(null);
    try {
      const entry = compliance.find((c) => c.id === markFiled.id);
      const result = await markObligationFiled(markFiled.id, {
        arn: v.arn || undefined, filedDate: v.filedDate,
      });
      setCompliance((prev) =>
        prev.map((c) =>
          c.id === markFiled.id
            ? { ...c, filing_status: "filed", filed_date: v.filedDate, arn_number: v.arn || undefined }
            : c
        )
      );
      setMarkFiled(null);
      // What the server did about the period — the answer this used to discard,
      // so a GSTR-3B tick that closed nothing looked like one that closed the
      // month.
      const outcome = describeFilingOutcome(
        result,
        `${entry ? nameOf(entry.compliance_type) : "Filing"}${entry ? ` ${formatRangeLabel(entry.period_start, entry.period_end)}` : ""}`,
      );
      toast({ title: outcome.title, description: outcome.description });

      // Emit timeline event
      try {
        await writeTimelineEvent({
          client_id: clientId,
          financial_year: getCurrentFinancialYear(),
          category: "compliance",
          event_type: "filing_marked_filed",
          severity: "success",
          title: `${entry ? nameOf(entry.compliance_type) : "Filing"} marked as filed`,
          description: [`Filed on ${v.filedDate}`, v.arn ? `ARN: ${v.arn}` : null].filter(Boolean).join(" · "),
          entity_type: "compliance_record",
          entity_id: markFiled.id,
        });
      } catch { /* timeline is non-blocking */ }
    } catch (e) {
      setFilingError(failureSentence(e, "Couldn't mark this filed.", "write"));
    } finally {
      setFilingLoading(false);
    }
  }

  async function handleReopen(reason: string) {
    if (!reopenId) return;
    setReopening(true);
    setReopenError(null);
    try {
      const message = await reopenObligation(reopenId, reason);
      setReopenId(null);
      // Reload rather than patch the row: how an open obligation reads (in progress, overdue) is derived from its status and due
      // date in one place, and a reopened deposit past its date is overdue again.
      await reloadCompliance();
      toast({ title: "Reopened", description: message });
    } catch (e) {
      setReopenError(failureSentence(e, "Couldn't reopen this.", "write"));
    } finally {
      setReopening(false);
    }
  }

  async function handleRequired(reason: string) {
    if (!requiredForm) return;
    setRequiredSaving(true);
    setRequiredError(null);
    try {
      const message = await setObligationRequired(requiredForm.id, requiredForm.required, reason);
      setRequiredForm(null);
      await reloadCompliance();
      toast({ title: requiredForm.required ? "Required again" : "Recorded as not required", description: message });
    } catch (e) {
      setRequiredError(failureSentence(e, "Couldn't change this.", "write"));
    } finally {
      setRequiredSaving(false);
    }
  }

  const filtered = compliance.filter((c) => {
    if (subTab === "all") return true;
    // PMT06 is genuinely a GST-category obligation (the QRMP monthly challan)
    // but carries no "GSTR" substring — obligation_type overwrites the true
    // DB category here (compliance_type: raw.obligation_type ||
    // raw.compliance_type in lib/data/compliance.ts), so a plain /GSTR/ test
    // silently excluded it from this tab.
    if (subTab === "gst") return /GSTR|PMT|CMP08/i.test(c.compliance_type);
    if (subTab === "tds") return /TDS|24Q|26Q/i.test(c.compliance_type);
    if (subTab === "income_tax") return /ITR|ADVANCE_TAX/i.test(c.compliance_type);
    if (subTab === "mca") return /MCA|ROC|DIR/i.test(c.compliance_type);
    return true;
  });

  const complianceExportColumns: { key: string; header: string; accessor: (row: ComplianceEntry) => unknown }[] = [
    { key: "compliance_type", header: "Type", accessor: (row) => nameOf(row.compliance_type) },
    { key: "period_start", header: "Period Start", accessor: (row) => formatDate(row.period_start) },
    { key: "period_end", header: "Period End", accessor: (row) => formatDate(row.period_end) },
    { key: "due_date", header: "Due Date", accessor: (row) => formatDate(row.due_date) },
    { key: "filing_status", header: "Status", accessor: (row) => row.filing_status },
    { key: "arn_number", header: "ARN", accessor: (row) => row.arn_number ?? "" },
  ];

  function toggleRow(id: string) {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id); else next.add(id);
      return next;
    });
  }
  function toggleSelectAll() {
    setSelected((prev) => (prev.size === filtered.length ? new Set() : new Set(filtered.map((c) => c.id))));
  }
  function clearSelection() {
    setSelected(new Set());
    setBulkError(null);
  }
  async function bulkMarkFiled(v: { filedDate: string }) {
    if (selected.size === 0) return;
    setBulkBusy(true);
    setBulkError(null);
    setFilingError(null);
    const ids = Array.from(selected);
    try {
      const results = await Promise.all(
        ids.map(async (id) => {
          const entry = compliance.find((c) => c.id === id);
          if (entry?.filing_status === "filed" || entry?.filing_status === "na") return { kind: "skipped" as const };
          try {
            const res = await markObligationFiled(id, { filedDate: v.filedDate });
            return { kind: "success" as const, locked: describeFilingOutcome(res, "").locked };
          } catch (e) {
            return { kind: "failed" as const, message: failureSentence(e, "Failed", "write") };
          }
        })
      );
      const successCount = results.filter((r) => r.kind === "success").length;
      const lockedCount = results.filter((r) => r.kind === "success" && r.locked).length;
      const skipCount = results.filter((r) => r.kind === "skipped").length;
      const failed = results.filter((r): r is { kind: "failed"; message: string } => r.kind === "failed");

      if (successCount > 0) {
        await reloadCompliance();
        toast({
          title: "Marked filed",
          description: `${successCount} marked filed${lockedCount > 0 ? `, ${lockedCount} period${lockedCount > 1 ? "s" : ""} locked` : ""}.`,
        });
      }

      if (failed.length > 0) {
        setBulkError(
          // "Not confirmed", not "Failed to mark": a request that got no answer says that it is not known whether it went through, and a prefix that asserts failure over that cause contradicts it.
          `${failed.length} of ${ids.length} filing${ids.length === 1 ? "" : "s"} not confirmed as filed: ${failed[0].message}` +
            (skipCount > 0 ? ` ${skipCount} already filed (skipped).` : "")
        );
      } else {
        clearSelection();
      }
      setBulkPromptOpen(false);
    } catch (e) {
      // Each mark converts its own rejection into a result, so reaching here
      // means reloadCompliance() failed after the filings went through: the
      // work is done but the list on screen is stale. Selection is kept so the
      // CA can see which rows were involved.
      setBulkError(failureSentence(e, "Marked as filed, but the list could not be refreshed.", "read"));
      setBulkPromptOpen(false);
    } finally {
      setBulkBusy(false);
    }
  }

  return (
    <div className="p-4 sm:p-6 max-w-ps-data mx-auto space-y-4">
      {/* Workspace Navigation Cards */}
      <div className="grid grid-cols-3 gap-4 max-sm:grid-cols-1">
        {/* ── ONE SURFACE FOR ALL THREE, AND THE TINTS WERE A REAL DEFECT ──
            GST was green, TDS blue and MCA purple — decoration, but in a
            product whose colour vocabulary is STATE it said the GST workspace
            was `ready` and the TDS one `working`. Neither is a fact about
            either module, and a CA reads this screen for state before they
            read it for text. They are navigation, so they wear the navigation
            surface: the same card and the same hover the module grid uses.
            The `color` field is gone rather than made uniform, because a field
            whose three values are identical is an invitation to make them
            differ again. (The purple was also invisible to the named-palette
            ratchet, whose family list has no `purple` — so it could never have
            been counted, only read.) */}
        {[
          { label: "GST Workspace", desc: "GSTR-1, GSTR-3B, 2B Reconciliation", path: "gst" },
          { label: "TDS Workspace", desc: "Challans, Returns, 26AS Reconciliation", path: "tds" },
          // The MCA card is absent, not disabled, for an entity with nothing to
          // file with the Ministry of Corporate Affairs — a proprietorship has
          // no registration with the Registrar of Companies, and a partnership
          // firm is registered with the Registrar of FIRMS (Indian Partnership
          // Act 1932) instead. lib/entityObligations.ts carries the rule and
          // the citations. An LLP keeps the card but is described by what it
          // actually files (LLP Act 2008), never by the company forms.
          ...(offerMcaWorkspace
            ? [{
                label: "MCA Workspace",
                desc: mcaRegime(entityType) === "llp-act"
                  ? "Form 11 & Form 8 (LLP Act 2008)"
                  : "Company Master, Directors, Filings",
                path: "mca",
              }]
            : []),
        ].map(({ label, desc, path }) => (
          <Link href={`/clients/${clientId}/compliance/${path}`} key={path}
            className="border border-ps-border bg-white rounded-lg p-4 text-left transition-colors hover:bg-ps-hover">
            <p className="font-semibold text-sm">{label}</p>
            <p className="text-xs text-ps-label mt-1">{desc}</p>
          </Link>
        ))}
      </div>

      {/* This client's unfiled GST returns at or near the three-year bar (POST-B-095); nothing when none is near it. */}
      {clientId && clientId !== "_placeholder" && <GstFilingBarPanel clientId={clientId} />}

      {/* What the calendar below leaves out or assumes, in the server's words (POST-A-852). */}
      {clientId && clientId !== "_placeholder" && <CalendarNotes clientId={clientId} />}

      {/* Government Notices */}
      {clientId && clientId !== "_placeholder" && <NoticesSection clientId={clientId} />}

      {/* Sub-tab filter. MCA is gated on the SAME offerMcaWorkspace check the
          MCA Workspace card above uses — a Proprietorship or Partnership can
          never have MCA/ROC obligations (lib/entityObligations.ts), and this
          pill used to show for every entity type regardless. */}
      <div className="flex gap-0.5 bg-ps-muted rounded-lg p-1 w-fit">
        {([
          "all", "gst", "tds", "income_tax",
          ...(offerMcaWorkspace ? ["mca"] : []),
        ] as ComplianceSubTab[]).map((id) => (
          <button
            key={id}
            onClick={() => setSubTab(id)}
            className={`px-3 py-1.5 text-xs font-medium rounded-md transition-colors ${
              subTab === id ? "bg-white text-ps-ink shadow-sm" : "text-ps-label hover:text-ps-body"
            }`}
          >
            {id === "income_tax" ? "Income Tax" : id.toUpperCase()}
          </button>
        ))}
      </div>

      {/* The prompt asks for the date the return was filed and shows what the
          server did about the period afterwards. */}
      {markFiled && (
        <MarkFiledModal
          intro={(() => {
            const e = compliance.find((c) => c.id === markFiled.id);
            return e ? `${nameOf(e.compliance_type)}, ${formatRangeLabel(e.period_start, e.period_end)}` : undefined;
          })()}
          initialArn={markFiled.arn}
          busy={filingLoading}
          error={filingError}
          onConfirm={handleMarkFiled}
          onClose={() => { setMarkFiled(null); setFilingError(null); }}
        />
      )}
      {reopenId && (
        <ReopenObligationModal
          intro={(() => {
            const e = compliance.find((c) => c.id === reopenId);
            return e ? `${nameOf(e.compliance_type)}, ${formatRangeLabel(e.period_start, e.period_end)}` : undefined;
          })()}
          maxReasonChars={reopenRule.maxReasonChars}
          busy={reopening}
          error={reopenError}
          onConfirm={handleReopen}
          onClose={() => { setReopenId(null); setReopenError(null); }}
        />
      )}
      {requiredForm && (
        <ObligationRequiredModal
          required={requiredForm.required}
          intro={(() => {
            const e = compliance.find((c) => c.id === requiredForm.id);
            return e ? `${nameOf(e.compliance_type)}, ${formatRangeLabel(e.period_start, e.period_end)}` : undefined;
          })()}
          obligationType={compliance.find((c) => c.id === requiredForm.id)?.compliance_type}
          booksSentence={tdsBooks[requiredForm.id]?.sentence}
          maxReasonChars={reopenRule.maxReasonChars}
          busy={requiredSaving}
          error={requiredError}
          onConfirm={handleRequired}
          onClose={() => { setRequiredForm(null); setRequiredError(null); }}
        />
      )}
      {bulkPromptOpen && (
        <MarkFiledModal
          title={`Mark ${selected.size} filed`}
          intro="One filing date applies to every selected obligation. Mark them separately if they were filed on different days."
          showArn={false}
          busy={bulkBusy}
          error={filingError}
          onConfirm={(v) => bulkMarkFiled(v)}
          onClose={() => { setBulkPromptOpen(false); setFilingError(null); }}
        />
      )}

      <Card>
        <CardHeader className="pb-2">
          <div className="flex justify-between items-center">
            <CardTitle className="text-sm">
              Compliance Calendar ({loading ? "…" : `${filtered.length} deadlines`})
            </CardTitle>
            <div className="flex items-center gap-2">
              <button
                onClick={() => void saveCalendarFile()}
                disabled={savingCalendar}
                title="Save this client's obligations as a calendar file for Outlook, Google Calendar or a phone. Overdue ones are included and filed ones are not; it covers today and the next twelve months."
                className="flex items-center gap-1.5 text-xs border border-ps-border text-ps-label px-2.5 py-1 rounded-md hover:bg-ps-bg disabled:cursor-not-allowed disabled:opacity-50"
              >
                <Download size={12} /> {savingCalendar ? "Preparing…" : "Calendar file (.ics)"}
              </button>
              <button
                onClick={() => downloadCsv("compliance-calendar.csv", toCsv(filtered, complianceExportColumns))}
                // After a failed reload the calendar on screen is the earlier read's (POST-A-464).
                disabled={filtered.length === 0 || !!loadError}
                className="flex items-center gap-1.5 text-xs border border-ps-border text-ps-label px-2.5 py-1 rounded-md hover:bg-ps-bg disabled:cursor-not-allowed disabled:opacity-50"
              >
                <Download size={12} /> Export
              </button>
            </div>
          </div>
        </CardHeader>
        {loading ? (
          <TableSkeleton cols={7} rows={5} bare />
        ) : (
          <>
            {selected.size > 0 && (
              <div className="mx-5 mt-3 flex flex-wrap items-center gap-2 rounded-lg border border-brand-light bg-brand-surface px-3 py-2 text-xs">
                <span className="font-semibold text-brand-dark">{selected.size} selected</span>
                <div className="ml-auto flex flex-wrap items-center gap-2">
                  {mayMarkFiled && (
                    <button
                      onClick={() => { setFilingError(null); setBulkPromptOpen(true); }}
                      disabled={actionInFlight}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-brand-light bg-white px-2.5 py-1.5 font-medium text-brand hover:bg-ps-hover disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      {bulkBusy ? "Marking…" : "Mark Filed"}
                    </button>
                  )}
                  <button onClick={clearSelection} disabled={bulkBusy} className="text-ps-label hover:text-brand disabled:opacity-50" aria-label="Clear selection">
                    <X size={14} />
                  </button>
                </div>
              </div>
            )}
            {bulkError && <p className="mx-5 mt-2 text-2xs text-state-problem">{bulkError}</p>}
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-ps-border text-xs text-ps-label bg-ps-bg">
                  <th className="px-5 py-3 text-left font-semibold w-8">
                    <input
                      type="checkbox"
                      aria-label="Select all visible compliance obligations"
                      checked={filtered.length > 0 && selected.size === filtered.length}
                      ref={(el) => { if (el) el.indeterminate = selected.size > 0 && selected.size < filtered.length; }}
                      onChange={toggleSelectAll}
                      className="h-3.5 w-3.5 rounded border-ps-border-strong"
                    />
                  </th>
                  <th className="px-3 py-3 text-left font-semibold">Type</th>
                  <th className="px-3 py-3 text-left font-semibold">Period</th>
                  <th className="px-3 py-3 text-left font-semibold">Due Date</th>
                  <th className="px-3 py-3 text-left font-semibold">Status</th>
                  <th className="px-3 py-3 text-left font-semibold">ARN</th>
                  <th className="px-5 py-3 text-left font-semibold">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-ps-border">
                {filtered.map((c) => (
                  <tr key={c.id} className="hover:bg-ps-bg">
                    <td className="px-5 py-3">
                      <input
                        type="checkbox"
                        aria-label={`Select ${nameOf(c.compliance_type)} filing`}
                        checked={selected.has(c.id)}
                        onChange={() => toggleRow(c.id)}
                        className="h-3.5 w-3.5 rounded border-ps-border-strong"
                      />
                    </td>
                    <td className="px-3 py-3 text-sm font-medium text-ps-ink">{nameOf(c.compliance_type)}</td>
                    <td className="px-3 py-3 text-xs text-ps-label">
                      {formatDate(c.period_start)} – {formatDate(c.period_end)}
                    </td>
                    <td
                      className={`px-3 py-3 text-xs whitespace-nowrap ${
                        isOverdue(c, today) && tdsBooks[c.id]?.state !== "no_tax"
                          ? "text-state-problem font-medium"
                          : "text-ps-label"
                      }`}
                    >
                      {formatDate(c.due_date)}
                      {c.due_date_extension_id && (
                        // POST-B-324: a date a recorded extension moved says so, with the rule's date and the notification.
                        <span className="block text-3xs text-ps-hint whitespace-normal">
                          Extended from {formatDate(c.statutory_due_date)}{extensions[c.due_date_extension_id] ? ` by ${extensions[c.due_date_extension_id]}` : ""}
                        </span>
                      )}
                    </td>
                    <td className="px-3 py-3">
                      {tdsBooks[c.id]?.state === "no_tax" && c.filing_status !== "filed" && c.filing_status !== "na" ? (
                        <span title={tdsBooks[c.id].sentence}>
                          <Badge className={`text-xs ${FILING_STATUS_COLORS.pending}`}>No TDS in the books — confirm</Badge>
                        </span>
                      ) : (
                        <Badge className={`text-xs ${FILING_STATUS_COLORS[c.filing_status] ?? "bg-ps-muted text-ps-label"}`}>
                          {statusWords(c.filing_status)}
                        </Badge>
                      )}
                    </td>
                    <td className="px-3 py-3 text-xs text-ps-label font-mono">{c.arn_number ?? "—"}</td>
                    <td className="px-5 py-3">
                      {mayMarkFiled && c.filing_status !== "filed" && c.filing_status !== "na" && (
                        <button
                          onClick={() => { setFilingError(null); setMarkFiled({ id: c.id, arn: c.arn_number ?? "" }); }}
                          className="text-xs text-link hover:underline flex items-center gap-1"
                        >
                          <CheckCircle size={12} /> Mark Filed
                        </button>
                      )}
                      {c.filing_status === "filed" && canReopen && reopenRule.types.includes(c.compliance_type) && (
                        <button
                          onClick={() => { setReopenError(null); setReopenId(c.id); }}
                          className="text-xs text-link hover:underline"
                        >
                          Reopen
                        </button>
                      )}
                      {c.filing_status !== "filed" && canReopen && reopenRule.notRequirableTypes.includes(c.compliance_type) && (
                        <button
                          onClick={() => { setRequiredError(null); setRequiredForm({ id: c.id, required: c.filing_status === "na" }); }}
                          className="text-xs text-link hover:underline"
                        >
                          {c.filing_status === "na" ? "Required again"
                            : [...NO_TAX_DEDUCTED_TYPES, ...NO_TAX_DEDUCTED_STATEMENT_TYPES].includes(c.compliance_type) ? `No tax ${taxTaken(c.compliance_type)}` : "Not required"}
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {loadError ? (
              <div className="text-center py-12 space-y-2">
                <p className="text-sm text-state-problem font-medium">{loadError}</p>
                <button onClick={reloadCompliance} className="text-xs px-3 py-1 border border-ps-border rounded hover:bg-ps-bg text-ps-body">Retry</button>
              </div>
            ) : filtered.length === 0 && (
              <div className="text-center py-12 text-ps-hint text-sm">
                {hasActiveEngagement === false && ENGAGEMENT_SCOPED_LABEL[subTab] ? (
                  <>No active service engagement is recorded, so{" "}
                    {ENGAGEMENT_SCOPED_LABEL[subTab]} deadlines are not
                    generated. Add an engagement to start tracking them.</>
                ) : "No compliance entries"}
              </div>
            )}
          </div>
          </>
        )}
      </Card>
    </div>
  );
}
