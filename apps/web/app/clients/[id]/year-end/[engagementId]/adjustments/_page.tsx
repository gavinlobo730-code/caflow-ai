"use client";

import { useEffect, useState, useCallback, useRef } from "react";
import { Plus, X, Loader2 } from "lucide-react";
import { yearEndApi, type Adjustment, type AdjustmentType, type AdjustmentStatus } from "@/lib/api/yearEnd";
import { getSupabaseClient } from "@/lib/supabase/client";
import { selectAll } from "@/lib/supabase/selectAll";
import { paiseFromRupeeInput, rupeeInputFromPaise } from "@/lib/money/rupeeInput";
import { TableSkeleton } from "@/components/ui/skeleton";
import { useEngagementId } from "../_engagementId";
import { useEngagementFinancialYear } from "../_engagementYear";

import { Callout } from "@/components/ui/callout";
import { EmptyState } from "@/components/ui/states";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { Button } from "@/components/ui/button";
import { promptDialog } from "@/components/ui/confirm-dialog";
import { DateInput } from "@/components/ui/date-input";
import { Input, Select } from "@/components/ui/field";
import { AccountLookup, type AccountLike } from "@/components/lookups/AccountLookup";
import { useClientNav } from "@/lib/workspace/ClientNavContext";
import { fyRangeFor } from "@/lib/dates/periods";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { formatDate } from "@/lib/dates/format";
import { objectOrNull } from "@/lib/api/shape";
import { openedAt } from "@/lib/accounting/sourceDocument";
import { usePermissions } from "@/lib/auth/AuthContext";
/** Format paise → ₹ Indian number format */
function fmt(paise: number): string {
  if (paise === 0) return "₹0";
  return (
    "₹" +
    new Intl.NumberFormat("en-IN", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    }).format(paise / 100)
  );
}

const TYPE_LABELS: Record<AdjustmentType, string> = {
  accrual: "Accrual",
  prepayment: "Prepayment",
  provision: "Provision",
  reclassification: "Reclassification",
  depreciation_adj: "Depreciation Adj",
  manual: "Manual",
};

const TYPE_BADGE: Record<AdjustmentType, string> = {
  accrual: "bg-ps-muted text-ps-body",
  prepayment: "bg-ps-muted text-ps-body",
  provision: "bg-ps-muted text-ps-body",
  reclassification: "bg-ps-muted text-ps-body",
  depreciation_adj: "bg-ps-muted text-ps-body",
  manual: "bg-ps-muted text-ps-body",
};

const STATUS_BADGE: Record<AdjustmentStatus, string> = {
  draft: "bg-ps-muted text-ps-label",
  pending_review: "bg-state-attention-surface text-state-attention",
  approved: "bg-state-ready-surface text-state-ready",
  posted: "bg-state-ready-surface text-state-ready",
  rejected: "bg-state-problem-surface text-state-problem",
};

const STATUS_LABEL: Record<AdjustmentStatus, string> = {
  draft: "Draft",
  pending_review: "Pending Review",
  approved: "Approved",
  posted: "Posted",
  rejected: "Rejected",
};

const ADJ_TYPES: AdjustmentType[] = [
  "accrual", "prepayment", "provision", "reclassification", "depreciation_adj", "manual",
];

export default function AdjustmentsPage() {
  // The engagement's year: a short date typed in the adjustment's date box is read inside it (POST-A-126).
  const financialYear = useEngagementFinancialYear();
  // window.location, not useParams(): on the deployed static export every
  // dynamic segment is "_placeholder" (see ../_engagementId.ts).
  const engagementId = useEngagementId();
  const { clientId } = useClientNav();

  // The accounts an adjustment may name: the client's own and the firm-level ones (client_id null), which is exactly what the database accepts
  // (migration 570). The two account columns hold a ledger account's ID (uuid), so the form picks one; it used to take free text ("5001 / Salary
  // Expense") that the database refuses, and the list showed the raw id.
  const [accounts, setAccounts] = useState<AccountLike[]>([]);
  // A chart of accounts that could not be read is not a client with no accounts (POST-A-527): the form says so.
  const [accountsUnread, setAccountsUnread] = useState(false);
  useEffect(() => {
    if (!clientId || clientId === "_placeholder") return;
    let alive = true;
    (async () => {
      const supabase = getSupabaseClient();
      const { data, error } = await selectAll(() => supabase
        .from("chart_of_accounts")
        .select("id, account_code, account_name, account_type, account_subtype, is_active, client_id")
        .or(`client_id.eq.${clientId},client_id.is.null`)
        .eq("is_active", true)
        .order("account_code")
        .order("id"));
      // The pager hands a failure back as `error` and does not throw.
      if (alive) { setAccountsUnread(!!error); setAccounts(error ? [] : (data as AccountLike[]) ?? []); }
    })();
    return () => { alive = false; };
  }, [clientId]);
  const accountLabel = (id: string) => {
    const a = accounts.find((x) => x.id === id);
    return a ? [a.account_code, a.account_name].filter(Boolean).join(" ") : id;
  };

  const [adjustments, setAdjustments] = useState<Adjustment[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [showForm, setShowForm] = useState(false);
  const [editing, setEditing] = useState<Adjustment | null>(null);
  const [actionId, setActionId] = useState<string | null>(null);
  const [toast, setToast] = useState<{ msg: string; ok: boolean } | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      // Plain filtered select (year_end_adjustments, RLS-scoped to the firm)
      // — no server-side computation, so read directly instead of
      // round-tripping through the FastAPI backend. Mirrors
      // routers/year_end_adjustments.py::list_adjustments (same table,
      // engagement_id filter, created_at-ascending ordering).
      const supabase = getSupabaseClient();
      const { data, error: sbError } = await supabase
        .from("year_end_adjustments")
        .select("*")
        .eq("engagement_id", engagementId)
        .order("created_at", { ascending: true });
      if (sbError) throw sbError;
      setAdjustments((data as Adjustment[]) ?? []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load");
    } finally {
      setLoading(false);
    }
  }, [engagementId]);

  useEffect(() => { load(); }, [load]);

  // POST-A-096: a ledger row's adjustment arrives as `?tab=adjustments&doc=<id>` (through the year-end list, which found its engagement)
  // and is ringed and scrolled to, the way the shared table rings a drill-through's row. Read once on mount: this stage mounts when the
  // workspace opens it, and nothing on this page writes `doc`.
  const [ringed, setRinged] = useState<string | null>(null);
  const ringRef = useRef<HTMLTableRowElement | null>(null);
  useEffect(() => { setRinged(openedAt(window.location.search).doc); }, []);
  useEffect(() => {
    if (ringed && !loading) ringRef.current?.scrollIntoView({ block: "center", behavior: "smooth" });
  }, [ringed, loading]);
  const ringedMissing = Boolean(ringed) && !loading && !error && !adjustments.some((a) => a.id === ringed);

  function showToast(msg: string, ok: boolean) {
    setToast({ msg, ok });
    setTimeout(() => setToast(null), 4000);
  }

  async function handleAction(adjId: string, action: "submit" | "approve" | "post" | "reject") {
    let reason = "";
    if (action === "reject") {
      const said = await promptDialog({
        title: "Turn this adjustment down?", message: "It stays on the list as rejected and nothing is posted. Why is it turned down?",
        required: true, confirmLabel: "Turn it down",
      });
      if (said === null) return;
      reason = said;
    }
    setActionId(adjId);
    try {
      let res;
      if (action === "submit") res = await yearEndApi.adjustments.submit(engagementId, adjId);
      else if (action === "approve") res = await yearEndApi.adjustments.approve(engagementId, adjId);
      else if (action === "reject") res = await yearEndApi.adjustments.reject(engagementId, adjId, reason);
      else res = await yearEndApi.adjustments.post(engagementId, adjId);
      if (!res.success) throw new Error(res.error ?? "Action failed");
      const updated = objectOrNull<Adjustment>(res.data);
      if (!updated) throw new Error("The answer came back in a form this screen cannot read. Reload to see the current state.");
      setAdjustments((prev) => prev.map((a) => (a.id === adjId ? updated : a)));
      showToast("Action completed successfully", true);
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Action failed", false);
    } finally {
      setActionId(null);
    }
  }

  const totalPaise = adjustments.reduce((s, a) => s + a.amount_paise, 0);

  if (loading) {
    return (
      <div className="p-4 sm:p-6 space-y-4 max-w-4xl mx-auto">
        <TableSkeleton cols={8} rows={4} />
      </div>
    );
  }

  if (error) {
    return (
      <div className="p-4 sm:p-6">
        <div className="bg-state-problem-surface border border-state-problem-border rounded-xl px-4 py-4 text-sm text-state-problem">
          {error}
          <button onClick={load} className="ml-3 underline text-xs">Retry</button>
        </div>
      </div>
    );
  }

  return (
    <div className="p-4 sm:p-6 space-y-5 max-w-4xl mx-auto">
      {toast && (
        <div className={`rounded-lg px-4 py-3 text-xs font-medium border ${toast.ok ? "bg-state-ready-surface border-state-ready-border text-state-ready" : "bg-state-problem-surface border-state-problem-border text-state-problem"}`}>
          {toast.msg}
        </div>
      )}

      {/* Header */}
      <div className="flex items-center justify-between">
        <p className="text-xs font-semibold text-ps-body">
          {adjustments.length} adjustment{adjustments.length !== 1 ? "s" : ""}
          {adjustments.length > 0 && <span className="text-ps-hint font-normal"> · Total {fmt(totalPaise)}</span>}
        </p>
        <button
          onClick={() => { setEditing(null); setShowForm(true); }}
          className="flex items-center gap-1.5 text-xs bg-gold text-brand-dark px-3 py-1.5 rounded-lg hover:bg-gold-hover"
        >
          <Plus size={12} /> New Adjustment
        </button>
      </div>

      {(showForm || editing) && accountsUnread && (
        <p role="alert" className="text-xs text-state-problem">
          The client&apos;s accounts could not be read, so none can be chosen for an adjustment. That is not a client with no accounts: reload this page to read them.
        </p>
      )}
      {editing && (
        <AdjustmentForm
          key={editing.id}
          engagementId={engagementId}
          financialYear={financialYear}
          accounts={accounts}
          existing={editing}
          onSaved={(adj) => {
            setAdjustments((prev) => prev.map((a) => (a.id === adj.id ? adj : a)));
            setEditing(null);
            showToast("Adjustment saved", true);
          }}
          onCancel={() => setEditing(null)}
        />
      )}
      {/* New Adjustment Form */}
      {showForm && !editing && (
        <AdjustmentForm
          engagementId={engagementId}
          financialYear={financialYear}
          accounts={accounts}
          onSaved={(adj) => {
            setAdjustments((prev) => [adj, ...prev]);
            setShowForm(false);
            showToast("Adjustment created", true);
          }}
          onCancel={() => setShowForm(false)}
        />
      )}

      {ringedMissing && (
        <p role="status" className="text-xs text-ps-label">
          The adjustment the ledger named is not in this engagement&apos;s list.
        </p>
      )}

      {/* Table */}
      {adjustments.length > 0 ? (
        <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="border-b border-ps-border text-ps-label bg-ps-bg">
                  <th className="px-4 py-3 text-left font-semibold">Type</th>
                  <th className="px-3 py-3 text-left font-semibold">Description</th>
                  <th className="px-3 py-3 text-left font-semibold">Debit</th>
                  <th className="px-3 py-3 text-left font-semibold">Credit</th>
                  <th className="px-3 py-3 text-right font-semibold">Amount</th>
                  <th className="px-3 py-3 text-left font-semibold">Date</th>
                  <th className="px-3 py-3 text-left font-semibold">Status</th>
                  <th className="px-4 py-3 text-left font-semibold">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-ps-border">
                {adjustments.map((adj) => (
                  <tr key={adj.id} ref={adj.id === ringed ? ringRef : undefined}
                    data-ringed={adj.id === ringed ? "true" : undefined}
                    className={adj.id === ringed ? "hover:bg-ps-bg bg-state-attention-surface ring-2 ring-inset ring-state-attention-border" : "hover:bg-ps-bg"}>
                    <td className="px-4 py-2.5">
                      <span className={`text-3xs font-medium px-1.5 py-0.5 rounded-full ${TYPE_BADGE[adj.adjustment_type]}`}>
                        {TYPE_LABELS[adj.adjustment_type]}
                      </span>
                    </td>
                    <td className="px-3 py-2.5 text-ps-body max-w-[180px] truncate">{adj.description}</td>
                    <td className="px-3 py-2.5 font-mono text-ps-label text-3xs">
                      {adj.debit_account_name ?? accountLabel(adj.debit_account_id)}
                    </td>
                    <td className="px-3 py-2.5 font-mono text-ps-label text-3xs">
                      {adj.credit_account_name ?? accountLabel(adj.credit_account_id)}
                    </td>
                    <td className="px-3 py-2.5 text-right font-mono font-semibold text-ps-ink">
                      {fmt(adj.amount_paise)}
                    </td>
                    <td className="px-3 py-2.5 text-ps-label whitespace-nowrap">{formatDate(adj.adjustment_date)}</td>
                    <td className="px-3 py-2.5">
                      <span className={`text-3xs font-medium px-1.5 py-0.5 rounded-full ${STATUS_BADGE[adj.status]}`}>
                        {STATUS_LABEL[adj.status]}
                      </span>
                      {adj.status === "rejected" && adj.rejection_reason && (
                        <span className="block mt-1 text-3xs text-ps-label">{adj.rejection_reason}</span>
                      )}
                    </td>
                    <td className="px-4 py-2.5">
                      {actionId === adj.id ? (
                        <Loader2 size={12} className="animate-spin text-ps-hint" />
                      ) : (
                        <AdjActions adj={adj} onAction={(a) => handleAction(adj.id, a)} onEdit={() => { setShowForm(false); setEditing(adj); }} />
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ) : !showForm ? (
        <div className="bg-white rounded-xl border border-ps-border shadow-sm">
          <EmptyState
            title="No adjustments yet"
            description="An adjustment is a year-end entry the ledger does not hold yet: an accrual, a prepayment, a provision, a reclassification. It starts as a draft and is reviewed before it is posted."
            action={
              <EmptyStateActions>
                <EmptyStateAction requires={["year_end", "write"]} icon={<Plus size={14} />} label="New Adjustment"
                  onClick={() => setShowForm(true)} />
              </EmptyStateActions>
            }
          />
        </div>
      ) : null}

      {/* Register totals */}
      {adjustments.length > 0 && (
        <div className="bg-white rounded-xl border border-ps-border px-4 py-3 shadow-sm">
          <p className="text-xs font-semibold text-ps-body mb-2">Adjustment Register — Totals</p>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs">
            <RegisterTotal label="Total" value={fmt(totalPaise)} />
            <RegisterTotal label="Draft" value={fmt(adjustments.filter((a) => a.status === "draft").reduce((s, a) => s + a.amount_paise, 0))} />
            <RegisterTotal label="Pending Review" value={fmt(adjustments.filter((a) => a.status === "pending_review").reduce((s, a) => s + a.amount_paise, 0))} />
            <RegisterTotal label="Posted" value={fmt(adjustments.filter((a) => a.status === "posted").reduce((s, a) => s + a.amount_paise, 0))} />
          </div>
        </div>
      )}
    </div>
  );
}

function RegisterTotal({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <p className="text-3xs text-ps-hint">{label}</p>
      <p className="text-sm font-semibold text-ps-ink font-mono">{value}</p>
    </div>
  );
}

function AdjActions({
  adj,
  onAction,
  onEdit,
}: {
  adj: Adjustment;
  onAction: (action: "submit" | "approve" | "post" | "reject") => void;
  onEdit: () => void;
}) {
  // Approve and Post to Journal ask `year_end` `approve` (a Manager or a Partner) and were offered to an Executive, who was
  // refused (POST-A-455). Submit asks `year_end` `write`, which every member who can open this screen holds.
  const { can, resolved } = usePermissions();
  const mayApprove = can("year_end", "approve");
  if (adj.status === "draft") {
    return (
      <span className="flex gap-3">
        <button onClick={onEdit} className="text-xs text-link hover:underline">Edit</button>
        <button onClick={() => onAction("submit")} className="text-xs text-link hover:underline">
          Submit
        </button>
      </span>
    );
  }
  if ((adj.status === "pending_review" || adj.status === "approved") && !mayApprove) {
    return <span className="text-3xs text-ps-hint">{resolved ? "Awaiting someone who may approve" : "—"}</span>;
  }
  if (adj.status === "pending_review") {
    return (
      <span className="flex gap-3">
        <button onClick={() => onAction("approve")} className="text-xs text-state-ready hover:underline">
          Approve
        </button>
        <button onClick={() => onAction("reject")} className="text-xs text-state-problem hover:underline">Turn down</button>
      </span>
    );
  }
  if (adj.status === "approved") {
    return (
      <button onClick={() => onAction("post")} className="text-xs text-link hover:underline">
        Post to Journal
      </button>
    );
  }
  return <span className="text-3xs text-ps-hint">—</span>;
}

// ── New Adjustment Form ────────────────────────────────────────────────────

function AdjustmentForm({
  engagementId,
  financialYear,
  accounts,
  existing,
  onSaved,
  onCancel,
}: {
  engagementId: string;
  financialYear?: string;
  accounts: AccountLike[];
  /** The draft being corrected; absent for a new one. Its type stands: an entry of another type is another adjustment. */
  existing?: Adjustment;
  onSaved: (adj: Adjustment) => void;
  onCancel: () => void;
}) {
  const [type, setType] = useState<AdjustmentType>(existing?.adjustment_type ?? "accrual");
  const [description, setDescription] = useState(existing?.description ?? "");
  const [debitAccount, setDebitAccount] = useState(existing?.debit_account_id ?? "");
  const [creditAccount, setCreditAccount] = useState(existing?.credit_account_id ?? "");
  const [amountStr, setAmountStr] = useState(existing ? rupeeInputFromPaise(existing.amount_paise) : "");
  // Starts EMPTY and is typed. It used to start as today, and a year-end engagement is worked AFTER its year has closed, so the date offered was
  // in the next year's books: an adjusting entry saved without a second look would post into the wrong year.
  const [adjDate, setAdjDate] = useState(existing?.adjustment_date ?? "");
  // The date the adjusting entry is posted at: text that is not a date read as blank and said "Date is required" about a box that held
  // one; it is refused in the date's own sentence instead (frontend_ux-19).
  const dates = useDateProblems();
  // The box says, as a hint under it, when the date is outside the engagement's own financial year: an entry dated in another year posts into THAT
  // year's books, where this engagement's statements do not read it. A hint and not a refusal, because an entry dated just outside (a reversal on
  // 1 April) is a real thing a CA does and the choice is theirs.
  const fyBounds = financialYear ? fyRangeFor(financialYear) : null;
  const [reference, setReference] = useState(existing?.reference_no ?? "");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSave() {
    if (!description.trim()) { setError("Description is required"); return; }
    if (!debitAccount.trim()) { setError("Debit account is required"); return; }
    if (!creditAccount.trim()) { setError("Credit account is required"); return; }
    // Through the one parser. parseFloat(amountStr) read "1,25,000" as ₹1 and
    // this posts a year-end adjustment to the general ledger, where a wrong
    // figure lands in the audited accounts.
    const amount_paise = paiseFromRupeeInput(amountStr.replace(/[\s₹]/g, ""));
    if (amount_paise === null) { setError("Amount isn't a rupee figure — enter it like 125000 or 125000.50"); return; }
    if (amount_paise <= 0) { setError("Amount must be greater than zero"); return; }
    if (dates.first) { dates.refuseWith(setError); return; }
    if (!adjDate) { setError("Date is required"); return; }

    setSaving(true);
    setError(null);
    try {
      const said = {
        description: description.trim(),
        debit_account_id: debitAccount.trim(),
        credit_account_id: creditAccount.trim(),
        amount_paise,
        adjustment_date: adjDate,
        reference_no: reference.trim(),
      };
      const res = existing
        ? await yearEndApi.adjustments.update(engagementId, existing.id, said)
        : await yearEndApi.adjustments.create(engagementId, { adjustment_type: type, ...said });
      const saved = res.success ? objectOrNull<Adjustment>(res.data) : null;
      if (!saved) throw new Error(res.error ?? "The adjustment was not saved.");
      onSaved(saved);
    } catch (err) {
      setError(err instanceof Error ? err.message : "The adjustment was not saved.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="bg-white rounded-xl border border-ps-border p-5 space-y-4 shadow-sm">
      <div className="flex items-center justify-between">
        <h3 className="text-sm font-semibold text-ps-ink">{existing ? "Edit the adjustment" : "New Year-End Adjustment"}</h3>
        <button aria-label="Close the form" onClick={onCancel} className="text-ps-hint hover:text-ps-label">
          <X size={16} />
        </button>
      </div>

      <div className="grid grid-cols-2 lg:grid-cols-3 gap-3 max-sm:grid-cols-1">
        <div>
          <label className="block text-xs font-medium text-ps-label mb-1">Type *</label>
          <Select aria-label="Type"
            value={type}
            onChange={(e) => setType(e.target.value as AdjustmentType)}
            disabled={!!existing}
            size="sm"
          >
            {ADJ_TYPES.map((t) => (
              <option key={t} value={t}>{TYPE_LABELS[t]}</option>
            ))}
          </Select>
        </div>
        <div className="col-span-2 max-sm:col-span-1">
          <label className="block text-xs font-medium text-ps-label mb-1">Description *</label>
          <Input aria-label="Description"
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="e.g. Accrual for outstanding salary — March"
            size="sm"
          />
        </div>
        <div>
          <label className="block text-xs font-medium text-ps-label mb-1">Debit Account *</label>
          <AccountLookup accounts={accounts} value={debitAccount} onChange={setDebitAccount}
            ariaLabel="Debit Account" placeholder="— Choose account —" />
        </div>
        <div>
          <label className="block text-xs font-medium text-ps-label mb-1">Credit Account *</label>
          <AccountLookup accounts={accounts} value={creditAccount} onChange={setCreditAccount}
            ariaLabel="Credit Account" placeholder="— Choose account —" />
        </div>
        <div>
          <label className="block text-xs font-medium text-ps-label mb-1">Amount (₹) *</label>
          <Input aria-label="Amount (₹)"
            type="text"
            inputMode="decimal"
            value={amountStr}
            onChange={(e) => setAmountStr(e.target.value)}
            placeholder="0.00"
            size="sm" className="text-right font-mono"
          />
        </div>
        <div>
          <label className="block text-xs font-medium text-ps-label mb-1">Date *</label>
          <DateInput
            aria-label="Adjustment date"
            value={adjDate}
            financialYear={financialYear}
            min={fyBounds?.start}
            max={fyBounds?.end}
            onChange={setAdjDate}
            onStateChange={dates.watch("adj", "Date")}
            size="sm"
          />
        </div>
        <div className="col-span-2 max-sm:col-span-1 lg:col-span-3">
          <label className="block text-xs font-medium text-ps-label mb-1">Reference</label>
          <Input aria-label="Reference"
            value={reference}
            onChange={(e) => setReference(e.target.value)}
            placeholder="Optional: a working paper or a voucher number"
            size="sm"
          />
        </div>
      </div>

      {error && <Callout tone="problem">{error}</Callout>}

      <div className="flex gap-3 justify-end">
        <button
          onClick={onCancel}
          className="text-xs px-4 py-2 border border-ps-border rounded-lg hover:bg-ps-bg"
        >
          Cancel
        </button>
        <Button variant="plain" size="none"
          onClick={handleSave}
          disabled={saving}
          className="text-xs px-4 py-2 bg-gold text-brand-dark rounded-lg hover:bg-gold-hover disabled:opacity-50 flex items-center gap-1.5"
        >
          {saving && <Loader2 size={12} className="animate-spin" />}
          {saving ? "Saving…" : existing ? "Save" : "Create Adjustment"}
        </Button>
      </div>
    </div>
  );
}
