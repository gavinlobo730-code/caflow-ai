/**
 * The disallowances of a year on the Tax Computation screen (POST-A-133): the list, who may accept one, and the form that records one.
 */
import { useState } from "react";
import { ChevronDown, ChevronUp, Loader2, Plus } from "lucide-react";
import { apiFetch, paise, type Disallowance } from "@/components/tax/computationShared";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Input, Select } from "@/components/ui/field";
import { EmptyState } from "@/components/ui/states";
import { toast } from "@/components/ui/use-toast";
import { paiseFromRupeeInput } from "@/lib/money/rupeeInput";
import { statusWords } from "@/lib/text/statusWords";
import { actWords } from "@/lib/incomeTax/actWords";
import type { Body } from "@/lib/api/contract";

const SECTION_OPTIONS = ["40A(3)", "43B_pf", "43B_gst", "43B_bonus", "43B_leave", "other"];

export function DisallowancesSection({ clientId, fy, rows, open, onToggle, mayAccept, inFlight, onBusy, reload }: {
  clientId: string | null;
  fy: string;
  rows: Disallowance[];
  open: boolean;
  onToggle: () => void;
  /** Whether this person may accept one: the server's answer, asked by the screen. */
  mayAccept: boolean;
  /** Another action of the screen is running, and this section's own saving is told to the screen so that one waits for this. */
  inFlight: boolean;
  onBusy: (busy: boolean) => void;
  reload: () => Promise<void>;
}) {
  const say = actWords(fy);
  // A DISALLOWANCE IS RECORDED `pending` AND ONLY AN `accepted` ONE REACHES
  // THE COMPUTATION — the filter in the screen's own compute says so, and its
  // comment records that this total "used to be computed after the compute
  // call ... so accepting a disallowance changed the tax by exactly ₹0". That
  // fix moved the filter to the right side of the call and left the state it
  // filters on unreachable: PATCH /api/itr/disallowances/{id}/status had no
  // caller, so nothing could ever be accepted. Every §40A(3) cash disallowance
  // and every §43B unpaid liability a CA recorded sat amber and was silently
  // left out of the return — and §40A(3) ADDS to income, so the tax came out
  // too low.
  const [statusBusy, setStatusBusy] = useState<string | null>(null);
  const [statusError, setStatusError] = useState<string | null>(null);
  const [showForm, setShowForm] = useState(false);
  const [section, setSection] = useState("40A(3)");
  const [description, setDescription] = useState("");
  const [amount, setAmount] = useState("");
  const [saving, setSaving] = useState(false);
  // Beside the form: it was set on the screen's compute error, which is drawn in another section and out of sight while that one is closed.
  const [formError, setFormError] = useState<string | null>(null);

  const setStatus = async (id: string, status: "accepted" | "rejected") => {
    setStatusError(null);
    setStatusBusy(id);
    try {
      const res = await apiFetch(`/api/itr/disallowances/${id}/status`, {
        method: "PATCH",
        body: JSON.stringify({ status } satisfies Body<"PATCH /api/itr/disallowances/{disallowance_id}/status">),
      });
      if (res?.success) await reload();
      else setStatusError(res?.error ?? "The status was not changed.");
    } catch (e) {
      setStatusError(e instanceof Error ? e.message : "The status was not changed.");
    } finally {
      setStatusBusy(null);
    }
  };

  // Lists the cash payments the books show above the limit, each pending until the CA accepts or rejects it. One already listed is not added again.
  const [finding, setFinding] = useState(false);
  const [found, setFound] = useState<string | null>(null);
  async function findCashPayments() {
    if (!clientId || finding) return;
    setFinding(true);
    onBusy(true);
    setFound(null);
    setStatusError(null);
    try {
      const res = await apiFetch(`/api/itr/disallowances/auto-detect-40a3?client_id=${encodeURIComponent(clientId)}&financial_year=${encodeURIComponent(fy)}`, { method: "POST" });
      if (!res?.success) { setStatusError(res?.error ?? "The books were not searched."); return; }
      const n = Number(res.data?.detected ?? 0);
      setFound(n === 0 ? "Nothing new was found in this year's cash payments." : `${n} added below for you to accept or reject.`);
      await reload();
    } catch (e) {
      setStatusError(e instanceof Error ? e.message : "The books were not searched.");
    } finally {
      setFinding(false);
      onBusy(false);
    }
  }

  async function save() {
    if (!clientId) return;            // the page draws this section once it knows the client
    // A disallowance is an ADD-BACK to business income, so a mis-read amount
    // moves the tax directly.
    const amountPaise = paiseFromRupeeInput(amount);
    if (amountPaise === null) {
      setFormError("The disallowance amount must be in rupees, e.g. 50000 or "
                      + "50000.50 (commas only where an amount is usually grouped, as in 1,25,000).");
      return;
    }
    setSaving(true);
    onBusy(true);
    setFormError(null);
    try {
      const res = await apiFetch("/api/itr/disallowances", {
        method: "POST",
        body: JSON.stringify({
          client_id: clientId,
          financial_year: fy,
          section,
          description,
          amount_paise: amountPaise,
        } satisfies Body<"POST /api/itr/disallowances">),
      });
      if (!res.success) throw new Error(res.error);
      setShowForm(false);
      setDescription("");
      setAmount("");
      await reload();
    } catch (err) {
      toast({ title: err instanceof Error ? err.message : "Failed", variant: "destructive" });
    } finally {
      setSaving(false);
      onBusy(false);
    }
  }

  return (
    <div className="bg-white border border-ps-border rounded-xl overflow-hidden shadow-sm">
      <button
        onClick={onToggle} aria-expanded={open}
        className="w-full px-5 py-3.5 flex items-center justify-between hover:bg-ps-bg"
      >
        <div className="flex items-center gap-2">
          <p className="text-xs font-semibold text-ps-body">Disallowances</p>
          <span className="text-3xs px-1.5 py-0.5 bg-state-problem-surface text-state-problem rounded-full">
            {rows.length}
          </span>
        </div>
        {open ? <ChevronUp size={14} className="text-ps-hint" /> : <ChevronDown size={14} className="text-ps-hint" />}
      </button>

      {open && (
        <div className="px-5 pb-5 border-t border-ps-border pt-4 space-y-3">
          <p className="text-2xs text-ps-label">
            {say("IT Act §40A(3): Cash payments >₹10,000 | §43B: Unpaid statutory liabilities")}
          </p>
          <div className="flex flex-wrap items-center gap-3">
            <Button variant="secondary" size="sm" onClick={findCashPayments} disabled={finding || inFlight}>{finding ? "Searching…" : "Find cash payments above ₹10,000"}</Button>
            {found && <p role="status" className="text-xs text-ps-label">{found}</p>}
          </div>

          {rows.length === 0 ? (
            <EmptyState
              className="py-4"
              title="No disallowances recorded"
              description="Record a cash payment over the limit or an unpaid statutory liability with Add Disallowance below; it is added back to business income."
            />
          ) : (
            <div className="space-y-2">
              {rows.map(d => (
                <div key={d.id} className="flex items-center justify-between p-3 bg-ps-bg rounded-lg">
                  <div>
                    <p className="text-xs font-medium text-ps-ink">{d.description}</p>
                    <p className="text-3xs text-ps-hint">§{d.section} · {d.auto_detected ? "Auto-detected" : "Manual"}</p>
                  </div>
                  <div className="text-right">
                    <p className="text-xs font-semibold text-state-problem">{paise(d.amount_paise)}</p>
                    <span className={`text-3xs ${d.status === "accepted" ? "text-state-ready" : d.status === "rejected" ? "text-state-problem" : "text-state-attention"}`}>
                      {statusWords(d.status)}
                      {d.status !== "accepted" && <span className="text-ps-hint"> · not in the computation</span>}
                    </span>
                    {/* ACCEPTING IS `income_tax: approve`, which is Manager+.
                        The tier is the server's and is read from
                        GET /api/identity/permissions rather than restated
                        here — the Team screen's own hardcoded ROLE_DEFAULTS
                        had drifted from PERMISSIONS in both directions. An
                        Executive sees who to ask instead of a button that
                        would 403. */}
                    {mayAccept ? (
                      <div className="flex gap-1 justify-end mt-1">
                        {d.status !== "accepted" && (
                          <Button variant="plain" size="none"
                            type="button"
                            onClick={() => setStatus(d.id, "accepted")}
                            disabled={statusBusy === d.id || inFlight}
                            className="text-3xs px-2 py-0.5 rounded border border-state-ready-border text-state-ready hover:bg-state-ready-surface disabled:opacity-40"
                          >
                            {statusBusy === d.id ? "…" : "Accept"}
                          </Button>
                        )}
                        {d.status !== "rejected" && (
                          <Button variant="plain" size="none"
                            type="button"
                            onClick={() => setStatus(d.id, "rejected")}
                            disabled={statusBusy === d.id || inFlight}
                            className="text-3xs px-2 py-0.5 rounded border border-ps-border text-ps-label hover:bg-ps-bg disabled:opacity-40"
                          >
                            {statusBusy === d.id ? "…" : "Reject"}
                          </Button>
                        )}
                      </div>
                    ) : d.status === "pending" ? (
                      <p className="text-3xs text-ps-hint mt-1">a Manager accepts this</p>
                    ) : null}
                  </div>
                </div>
              ))}
            </div>
          )}

          {/* The figure the return will actually carry. A CA looking at four
              amber rows totalling ₹4,00,000 has no way to tell, from the
              rows alone, that the computation is using none of them. */}
          {rows.length > 0 && (
            <p className="text-2xs text-ps-label border-t border-ps-border pt-2">
              Added back to income:{" "}
              <span className="font-mono text-ps-body">
                {paise(rows.filter(d => d.status === "accepted")
                                    .reduce((t, d) => t + d.amount_paise, 0))}
              </span>{" "}
              — only an accepted disallowance reaches the computation.
            </p>
          )}

          {statusError && <Callout tone="problem">{statusError}</Callout>}

          {!showForm ? (
            <button
              onClick={() => setShowForm(true)}
              className="flex items-center gap-1 text-xs text-link hover:underline"
            >
              <Plus size={12} /> Add Disallowance
            </button>
          ) : (
            <div className="border border-ps-border rounded-xl p-4 space-y-3">
              <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
                <div>
                  <label className="text-3xs text-ps-label mb-1 block">Section</label>
                  <Select aria-label="Section" value={section} onChange={e => setSection(e.target.value)}
                    size="sm">
                    {SECTION_OPTIONS.map(s => <option key={s}>{s}</option>)}
                  </Select>
                </div>
                <div>
                  <label className="text-3xs text-ps-label mb-1 block">Amount (₹)</label>
                  <Input aria-label="Amount (₹)" type="number" value={amount} onChange={e => setAmount(e.target.value)}
                    size="sm" placeholder="0" />
                </div>
              </div>
              <div>
                <label className="text-3xs text-ps-label mb-1 block">Description</label>
                <Input aria-label="Description" value={description} onChange={e => setDescription(e.target.value)}
                  size="sm" placeholder="Payment description" />
              </div>
              {formError && <p role="alert" className="text-xs text-state-problem">{formError}</p>}
              <div className="flex gap-2">
                <button onClick={() => { setShowForm(false); setFormError(null); }} className="text-xs px-3 py-1.5 border border-ps-border rounded">Cancel</button>
                <Button variant="plain" size="none" spinner={false}
                  onClick={save}
                  disabled={inFlight || !description || !amount}
                  className="text-xs px-3 py-1.5 bg-gold text-brand-dark rounded disabled:opacity-50 flex items-center gap-1"
                >
                  {saving && <Loader2 size={10} className="animate-spin" />}
                  Save
                </Button>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
