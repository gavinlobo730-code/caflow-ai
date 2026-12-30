"use client";

/**
 * What else the goods cost to get here — freight inward, insurance in transit,
 * a clearing agent's fee, non-creditable customs duty (INV-05, migration 396).
 *
 * WHY THIS SCREEN EXISTS
 *   AS-2 paragraph 6 puts "freight inwards and other expenditure directly
 *   attributable to the acquisition" in the cost of purchase. The receipt used
 *   to cost a line at its taxable value plus its §17(5)-blocked tax and nothing
 *   else, so a consignment that cost money to bring in was carried at less than
 *   it cost — and because the cost formula runs off the same figure, every
 *   later COGS was wrong with it.
 *
 * THIS SCREEN DECIDES NOTHING (CLAUDE.md). The basis in force, the split, what
 * is refused and why, the sentence on a charge recorded after the receipt — all
 * of it is `domain/inventory/landed_cost.py`'s answer served by
 * GET /api/purchase-bills/{id}/landed-costs. In particular the browser does NOT
 * know that value is the basis when nobody recorded one, does not compute a
 * share, and does not hold the two basis labels: a second copy of any of those
 * is a second place for them to be wrong.
 *
 * THE PREVIEW IS THE POINT. A posted journal cannot be rewritten (migration
 * 251), so the split has to be visible BEFORE the bill is received. The server
 * runs the same `apportion_many` the receipt runs, over the same goods lines.
 */
import { useCallback, useEffect, useState } from "react";
import { Truck, Trash2, Lock } from "lucide-react";
import { apiGet, apiCall, getAuthToken, fmt, HELD_DIALOG_MS } from "@/lib/invoices/shared";
import { AMOUNT_MAY_LOOK_LIKE, paiseFromRupeeInput } from "@/lib/money/rupeeInput";
import { Callout, GapList } from "@/components/ui/callout";
import { objectWithLists } from "@/lib/api/shape";
import { ItemMeasures, type Measure } from "@/components/purchases/ItemMeasures";
import { Button } from "@/components/ui/button";
import { Drawer } from "@/components/ui/drawer";
import { Input, Select } from "@/components/ui/field";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import type { Body } from "@/lib/api/contract";
import { AccountLookup, type AccountLike } from "@/components/lookups/AccountLookup";
import { LineCentreName, LineCostCentre, useCostCentres } from "@/components/journal/LineCostCentre";
import { readBillAccounts } from "@/lib/purchases/editorContext";

interface Charge {
  id: string;
  description: string;
  amount_paise: number;
  expense_account_id: string | null;
  cost_centre_id?: string | null;
  source: string;
  bill_of_entry_id: string | null;
  applied_at: string | null;
  notes: string | null;
  is_applied: boolean;
  why_not_in_cost: string | null;
}

interface SplitLine {
  line_id: string;
  item_id: string;
  item_name: string;
  /** What one unit weighs or takes up, on a basis that asks for it. */
  measure: string | null;
  own_cost_paise: number;
  quantity: string;
  landed_cost_paise: number;
  total_cost_paise: number;
}

interface LandedCosts {
  found: boolean;
  bill_no?: string | null;
  bill_status?: string | null;
  basis: string;
  basis_label: string;
  client_basis: string | null;
  bill_basis: string | null;
  basis_is_recorded: boolean;
  bases: { value: string; label: string }[];
  charges: Charge[];
  lines: SplitLine[];
  total_paise: number;
  unapportioned_paise: number;
  gaps: string[];
  notes: string[];
  measure: Measure | null;
  freight_outward_is_not_cost: string;
}

export function LandedCostPanel({
  clientId, billId, onClose, onChanged,
}: {
  clientId: string;
  billId: string;
  onClose: () => void;
  onChanged?: () => void;
}) {
  const [data, setData] = useState<LandedCosts | null>(null);
  const [busy, setBusy] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [description, setDescription] = useState("");
  const [amount, setAmount] = useState("");

  const [accounts, setAccounts] = useState<AccountLike[]>([]);
  const [bookedTo, setBookedTo] = useState("");
  const [centre, setCentre] = useState("");
  const costCentres = useCostCentres(clientId);
  useEffect(() => {
    let current = true;
    readBillAccounts(clientId).then((res) => { if (current) setAccounts((res.data as AccountLike[]) ?? []); })
      .catch(() => { /* the ledger is optional and the box says what an empty one means */ });
    return () => { current = false; };
  }, [clientId]);

  const load = useCallback(async () => {
    setBusy(true);
    try {
      const token = await getAuthToken();
      const res = await apiGet(
        `/api/purchase-bills/${billId}/landed-costs?client_id=${encodeURIComponent(clientId)}`,
        token);
      if (!res.success || !res.data) throw new Error(res.error ?? "Couldn't read the charges.");
      setData(objectWithLists<LandedCosts>(res.data, "bases", "charges", "lines", "notes"));
      setError("");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't read the charges.");
    } finally {
      setBusy(false);
    }
  }, [billId, clientId]);

  useEffect(() => { load(); }, [load]);

  async function add() {
    // One parser for a typed rupee amount (lib/money/rupeeInput) — null for
    // anything that is not an amount, so "1,25,000" is not one rupee.
    const paise = paiseFromRupeeInput(amount);
    // Each refusal names its own box (POST-A-567): one sentence for both said "what the charge is and what it came to" to a person whose
    // description was fine and whose amount had a comma in the wrong place, and so never said which box was wrong.
    if (!description.trim()) {
      setError("Say what the charge is, for example Freight inward.");
      return;
    }
    if (paise === null) {
      setError(`The amount is not readable. ${AMOUNT_MAY_LOOK_LIKE}`);
      return;
    }
    if (paise <= 0) {
      setError("The amount must be more than nothing.");
      return;
    }
    // The panel is held while the WRITE is out and let go when it returns; the re-read that follows is not a write (POST-A-395).
    setSaving(true); setError("");
    let written = false;
    try {
      const token = await getAuthToken();
      const res = await apiCall(`/api/purchase-bills/${billId}/landed-costs`, "POST", {
        client_id: clientId, description: description.trim(), amount_paise: paise, expense_account_id: bookedTo || null, cost_centre_id: centre || null,
      } satisfies Body<"POST /api/purchase-bills/{bill_id}/landed-costs">, token, { timeoutMs: HELD_DIALOG_MS });
      if (!res.success) throw new Error(res.error ?? "Couldn't record the charge.");
      setDescription(""); setAmount(""); setBookedTo(""); setCentre("");
      written = true;
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't record the charge.");
    } finally {
      setSaving(false);
    }
    if (written) { await load(); onChanged?.(); }
  }

  async function remove(charge: Charge) {
    // The panel is held while the WRITE is out and let go when it returns; the re-read that follows is not a write (POST-A-395).
    setSaving(true); setError("");
    let written = false;
    try {
      const token = await getAuthToken();
      const res = await apiCall(
        `/api/purchase-bills/${billId}/landed-costs/${charge.id}?client_id=${encodeURIComponent(clientId)}`,
        "DELETE", undefined, token, { timeoutMs: HELD_DIALOG_MS });
      if (!res.success) throw new Error(res.error ?? "Couldn't remove the charge.");
      written = true;
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't remove the charge.");
    } finally {
      setSaving(false);
    }
    if (written) { await load(); onChanged?.(); }
  }

  /** `scope` says which row is being written: the client's accounting policy,
   *  or this one consignment. An empty basis clears the BILL override only —
   *  the server refuses to un-record a client policy, and says why. */
  async function setBasis(basis: string, scope: "client" | "bill") {
    // The panel is held while the WRITE is out and let go when it returns; the re-read that follows is not a write (POST-A-395).
    setSaving(true); setError("");
    let written = false;
    try {
      const token = await getAuthToken();
      const res = await apiCall(`/api/purchase-bills/landed-cost-basis`, "PUT", {
        client_id: clientId,
        basis: basis || null,
        bill_id: scope === "bill" ? billId : null,
      } satisfies Body<"PUT /api/purchase-bills/landed-cost-basis">, token, { timeoutMs: HELD_DIALOG_MS });
      if (!res.success) throw new Error(res.error ?? "Couldn't record the basis.");
      written = true;
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't record the basis.");
    } finally {
      setSaving(false);
    }
    if (written) await load();
  }

  const received = data?.bill_status === "received"
    || data?.bill_status === "partially_paid" || data?.bill_status === "paid";

  return (
    // The shared side sheet (POST-A-130): named, modal, Tab kept inside, focus given back. Its close (Escape, a click beside it, its ×) is
    // held while a charge is being saved.
    <Drawer open ariaLabel="Landed costs" widthClass="sm:max-w-2xl" onClose={() => { if (!saving) onClose(); }}
      title={<span className="font-sans flex items-center gap-2"><Truck size={15} className="text-brand" />Landed costs</span>}>
      <div className="flex min-h-[calc(100%-3rem)] flex-col">
        <div className="flex-1 px-5 py-4 space-y-4">
          <p className="text-2xs text-ps-hint">
            AS-2 par. 6 · {data?.bill_no ? `Bill ${data.bill_no}` : "This bill"}
          </p>
          {error && <Callout tone="problem">{error}</Callout>}

          {busy && !data && <LoadingRegion label="Loading the landed cost"><SkeletonText lines={3} /></LoadingRegion>}

          {data && (
            <>
              {/* THE BASIS. Two rows, because they are two different
                  statements: the client's accounting policy, applied
                  consistently, and an override for this one consignment. */}
              <div className="border border-ps-border rounded-lg p-3 space-y-3">
                <p className="text-xs font-semibold text-ps-body">
                  How the charges are split — {data.basis_label}
                </p>
                <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
                  <label className="text-xs">
                    <span className="block text-ps-hint mb-1">This client&apos;s policy</span>
                    <Select value={data.client_basis ?? ""}
                      onChange={(e) => setBasis(e.target.value, "client")}
                      disabled={saving}
                      size="sm">
                      <option value="">Not recorded</option>
                      {data.bases.map((b) => (
                        <option key={b.value} value={b.value}>{b.label}</option>
                      ))}
                    </Select>
                  </label>
                  <label className="text-xs">
                    <span className="block text-ps-hint mb-1">This bill only</span>
                    <Select value={data.bill_basis ?? ""}
                      onChange={(e) => setBasis(e.target.value, "bill")}
                      disabled={saving}
                      size="sm">
                      <option value="">Follow the client&apos;s policy</option>
                      {data.bases.map((b) => (
                        <option key={b.value} value={b.value}>{b.label}</option>
                      ))}
                    </Select>
                  </label>
                </div>
                {data.measure && data.lines.length > 0 && <ItemMeasures key={data.measure.name} clientId={clientId} billId={billId} measure={data.measure} lines={data.lines} onSaved={load} />}
              </div>

              {/* WHAT COULD NOT BE DECIDED — actionable, so it is separated
                  from the notes below the same way the RCM panel separates
                  gaps from settled reasons. */}
              <GapList gaps={data.gaps} tone="attention" title="Not decided yet" />

              {/* The charges. */}
              <div>
                <p className="text-xs font-semibold text-ps-body mb-2">Charges on this consignment</p>
                {data.charges.length === 0 ? (
                  <p className="text-xs text-ps-hint">
                    Nothing recorded. {data.freight_outward_is_not_cost}
                  </p>
                ) : (
                  <div className="ps-table-scroll">
                    <table className="w-full text-xs">
                      <thead>
                        <tr className="border-b border-ps-border text-ps-label bg-ps-bg">
                          <th className="py-1.5 text-left font-semibold">Charge</th>
                          <th className="py-1.5 text-right font-semibold">Amount</th>
                          <th className="py-1.5 text-right font-semibold w-16"></th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-ps-border">
                        {data.charges.map((c) => (
                          <tr key={c.id}>
                            <td className="py-1.5 text-ps-ink">
                              {c.description}
                              {c.expense_account_id && accounts.some((a) => a.id === c.expense_account_id) && (
                                <span className="block text-3xs text-ps-hint">Booked to {accounts.find((a) => a.id === c.expense_account_id)?.account_name}</span>
                              )}
                              <LineCentreName centres={costCentres} id={c.cost_centre_id} />
                              {c.source === "bill_of_entry" && (
                                <span className="ml-1.5 text-3xs text-ps-label">
                                  from the bill of entry
                                </span>
                              )}
                              {c.why_not_in_cost && (
                                <p className="text-2xs text-state-attention mt-0.5">{c.why_not_in_cost}</p>
                              )}
                            </td>
                            <td className="py-1.5 text-right tabular-nums">{fmt(c.amount_paise)}</td>
                            <td className="py-1.5 text-right">
                              {c.is_applied ? (
                                <span title="Already in the cost of the stock"
                                  className="inline-flex text-ps-hint"><Lock size={12} /></span>
                              ) : (
                                <Button variant="plain" size="none" spinner={false} onClick={() => remove(c)} disabled={saving || busy}
                                  aria-label={`Remove ${c.description}`}
                                  className="p-1 rounded hover:bg-state-problem-hover text-state-problem disabled:opacity-40">
                                  <Trash2 size={12} />
                                </Button>
                              )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>

              {/* Recording one is allowed AFTER the receipt too — the charge is
                  a fact, and the row's own sentence says it is not in the cost. */}
              <div className="border border-ps-border rounded-lg p-3 space-y-2">
                <p className="text-xs font-semibold text-ps-body">Add a charge</p>
                <div className="grid grid-cols-[1fr_140px_auto] gap-2 items-end">
                  <label className="text-xs">
                    <span className="block text-ps-hint mb-1">What it is</span>
                    <Input value={description} onChange={(e) => setDescription(e.target.value)}
                      placeholder="Freight inward"
                      size="sm" />
                  </label>
                  <label className="text-xs">
                    <span className="block text-ps-hint mb-1">Amount (₹)</span>
                    <Input value={amount} onChange={(e) => setAmount(e.target.value)}
                      inputMode="decimal"
                      size="sm" className="text-right tabular-nums" />
                  </label>
                  <Button variant="plain" size="none" onClick={add} disabled={saving}
                    className="px-3 py-1.5 rounded-lg bg-gold text-brand-dark text-xs disabled:opacity-40">
                    Add
                  </Button>
                </div>
                <div className="text-xs">
                  <span className="block text-ps-hint mb-1">Booked to</span>
                  <AccountLookup accounts={accounts} value={bookedTo} onChange={setBookedTo} disabled={saving} size="sm" placeholder="— Purchases —" ariaLabel="The ledger the charge was booked to" />
                  <LineCostCentre centres={costCentres} value={centre} disabled={saving} onChange={setCentre} ariaLabel="The cost centre the charge was booked under" inAForm="sm" />
                  <p className="mt-1 text-2xs text-ps-hint">The ledger the transporter&apos;s bill put it on. Receiving the goods takes it out of that ledger and into the stock.</p>
                </div>
                {received && (
                  <p className="text-2xs text-ps-hint">
                    This bill is already received. A charge added now is recorded but
                    does not enter the cost of the stock — the receipt journal is posted.
                  </p>
                )}
              </div>

              {/* THE PREVIEW — what each line will carry. */}
              {data.lines.length > 0 && (
                <div>
                  <p className="text-xs font-semibold text-ps-body mb-2">
                    {received ? "What each line carries" : "What each line will carry"}
                  </p>
                  <div className="ps-table-scroll">
                    <table className="w-full text-xs">
                      <thead>
                        <tr className="border-b border-ps-border text-ps-label bg-ps-bg">
                          <th className="py-1.5 text-left font-semibold">Item</th>
                          <th className="py-1.5 text-right font-semibold">Qty</th>
                          <th className="py-1.5 text-right font-semibold">Own cost</th>
                          <th className="py-1.5 text-right font-semibold">+ Landed</th>
                          <th className="py-1.5 text-right font-semibold">Cost of stock</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-ps-border">
                        {data.lines.map((l) => (
                          <tr key={l.line_id}>
                            <td className="py-1.5 text-ps-ink">{l.item_name || "—"}</td>
                            <td className="py-1.5 text-right tabular-nums text-ps-label">{l.quantity}</td>
                            <td className="py-1.5 text-right tabular-nums">{fmt(l.own_cost_paise)}</td>
                            {/* The brand, not a state: this column is the
                                DERIVED part of the cost and nobody has to act
                                on it, so `working` would be wrong; the brand
                                marks it apart from the figures beside it. */}
                            <td className="py-1.5 text-right tabular-nums text-brand">
                              {fmt(l.landed_cost_paise)}
                            </td>
                            <td className="py-1.5 text-right tabular-nums font-medium">
                              {fmt(l.total_cost_paise)}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  {data.unapportioned_paise > 0 && (
                    <p className="text-2xs text-state-attention mt-1.5">
                      {fmt(data.unapportioned_paise)} could not be apportioned.
                    </p>
                  )}
                </div>
              )}

              {/* SETTLED NOTES — why the answer is what it is. */}
              {data.notes.length > 0 && (
                <div className="bg-ps-bg border border-ps-border rounded-lg px-3 py-2 text-xs text-ps-body space-y-1">
                  {data.notes.map((n, i) => <p key={i}>{n}</p>)}
                </div>
              )}
            </>
          )}
        </div>

        <div className="sticky bottom-0 bg-white px-5 py-3 border-t border-ps-border flex justify-end">
          <button disabled={saving} onClick={onClose}
            className="px-3 py-1.5 rounded-lg border border-ps-border text-xs text-ps-label hover:bg-ps-bg disabled:opacity-50">
            Close
          </button>
        </div>
      </div>
    </Drawer>
  );
}
