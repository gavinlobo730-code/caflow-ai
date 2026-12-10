"use client";

/**
 * Production runs: goods made from their components (POST-B-217, migration 813).
 *
 * A run takes components out of stock at the client's own cost formula and puts the finished good in at their value plus the
 * conversion costs the CA records (AS-2 paragraphs 6, 8, 9 and 16), and posts one journal for the conversion. A draft moves
 * nothing; posting is the server's and is said in its words.
 *
 * THIS SCREEN DECIDES NOTHING. It does not scale a recipe (the server answers the scaled lines), price anything, judge whether
 * the stock is there, or work out what the goods cost: every figure on a posted run is the server's. What it reads itself is
 * whether a typed quantity, amount or date can be read at all, because a box that cannot be read cannot be sent.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { Factory, Pencil, Plus, RotateCcw, Send, Trash2 } from "lucide-react";
import { api, type BillOfMaterials, type ProductionRun, type ProductionRunIn } from "@/lib/api";
import { arrayOrEmpty, objectOrNull } from "@/lib/api/shape";
import { useFirstRead } from "@/lib/loading/firstRead";
import { paiseFromRupeeInput, parseQuantity, rupeeInputFromPaise, unreadableBoxesSentence } from "@/lib/money/rupeeInput";
import { formatPaise } from "@/lib/services/formatting";
import { formatDate, todayIstISO } from "@/lib/dates/format";
import { useDateProblems, useDateRefusal } from "@/lib/dates/useDateProblems";
import { DateInput } from "@/components/ui/date-input";
import { TableSkeleton } from "@/components/ui/skeleton";
import { Callout } from "@/components/ui/callout";
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/modal";
import { confirmDialog, promptDialog } from "@/components/ui/confirm-dialog";
import { EmptyState } from "@/components/ui/states";
import type { RecipeGood } from "@/components/inventory/BillsOfMaterialsPanel";

const INPUT = "w-full px-2.5 py-1.5 border border-ps-border rounded-lg text-xs";
const PAGE = 50;

const STATUS_WORDS: Record<ProductionRun["status"], string> = {
  draft: "Draft",
  posting: "Posting stopped",
  posted: "Posted",
  reversing: "Reversal stopped",
  reversed: "Reversed",
};

export function ProductionRunsPanel({ clientId, goods, onPosted, openRunId }: {
  clientId: string; goods: RecipeGood[]; onPosted?: () => void;
  /** A run the page's address names (a ledger row's link): opened once when it arrives. */
  openRunId?: string | null;
}) {
  const [runs, setRuns] = useState<ProductionRun[]>([]);
  const [hasMore, setHasMore] = useState(false);
  const { loading, reader: firstRead } = useFirstRead(clientId);
  const [error, setError] = useState("");
  const [actionError, setActionError] = useState("");
  const [editing, setEditing] = useState<ProductionRun | "new" | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const load = useCallback(async () => {
    const read = firstRead.begin();
    try {
      const r = await api.productionRuns.list({ client_id: clientId, limit: PAGE });
      if (!firstRead.isLatest(read)) return;
      if (!r.success) throw new Error(r.error ?? "Couldn't load the production runs.");
      const data = objectOrNull<{ runs: ProductionRun[]; has_more: boolean }>(r.data);
      setRuns(arrayOrEmpty<ProductionRun>(data?.runs));
      setHasMore(Boolean(data?.has_more));
      setError("");
      firstRead.landed(read);
    } catch (e) {
      if (!firstRead.isLatest(read)) return;
      firstRead.failed(read);
      setError(e instanceof Error ? e.message : "Couldn't load the production runs.");
    } finally {
      firstRead.settled(read);
    }
  }, [clientId, firstRead]);

  useEffect(() => { load(); }, [load]);

  // The run the page's address names opens once per address (the page reads the link and validates its tab).
  const opened = useRef<string | null>(null);
  useEffect(() => {
    if (!openRunId || opened.current === openRunId) return;
    opened.current = openRunId;
    void open({ id: openRunId } as ProductionRun);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [openRunId]);

  async function more() {
    setActionError("");
    try {
      const r = await api.productionRuns.list({ client_id: clientId, limit: PAGE, offset: runs.length });
      if (!r.success) throw new Error(r.error ?? "Couldn't load more runs.");
      const data = objectOrNull<{ runs: ProductionRun[]; has_more: boolean }>(r.data);
      setRuns((prev) => [...prev, ...arrayOrEmpty<ProductionRun>(data?.runs)]);
      setHasMore(Boolean(data?.has_more));
    } catch (e) {
      setActionError(e instanceof Error ? e.message : "Couldn't load more runs.");
    }
  }

  async function open(run: ProductionRun) {
    setActionError("");
    setBusy(run.id);
    try {
      const r = await api.productionRuns.get(run.id, clientId);
      if (!r.success) throw new Error(r.error ?? "Couldn't open the run.");
      const full = objectOrNull<ProductionRun>(r.data);
      if (!full) throw new Error("Couldn't open the run: the answer was empty.");
      setEditing(full);
    } catch (e) {
      setActionError(e instanceof Error ? e.message : "Couldn't open the run.");
    } finally {
      setBusy(null);
    }
  }

  async function post(run: ProductionRun) {
    setActionError("");
    const finishing = run.status === "posting";
    if (!(await confirmDialog({
      message: finishing
        ? `Finish posting ${run.voucher_no}? What was recorded before it stopped is not recorded again.`
        : `Post ${run.voucher_no}? The components come out of stock at this client's cost formula and ` +
          `${run.finished_item_name ?? "the finished good"} goes in at their value plus the conversion costs. A posted run is not edited.`,
      confirmLabel: finishing ? "Finish posting" : "Post",
    }))) return;
    setBusy(run.id);
    try {
      const r = await api.productionRuns.post(run.id, clientId);
      if (!r.success) throw new Error(r.error ?? "Couldn't post the run.");
      await load();
      onPosted?.();
    } catch (e) {
      setActionError(e instanceof Error ? e.message : "Couldn't post the run.");
      await load();
    } finally {
      setBusy(null);
    }
  }

  async function reverse(run: ProductionRun) {
    setActionError("");
    const finishing = run.status === "reversing";
    let reason: string | null = null;
    if (!finishing) {
      reason = await promptDialog({
        message: `Reverse ${run.voucher_no}? On ${formatDate(run.production_date)} the goods it made go back out and the components come ` +
                 "back in, at exactly the values they moved at, and its conversion journal is reversed. Say why; the reason is kept with the run.",
        label: "Reason", required: true, multiline: true, confirmLabel: "Reverse",
      });
      if (reason === null) return;
    } else if (!(await confirmDialog({ message: `Finish reversing ${run.voucher_no}? What was undone before it stopped is not undone again.`,
                                       confirmLabel: "Finish reversing" }))) {
      return;
    }
    setBusy(run.id);
    try {
      const r = await api.productionRuns.reverse(run.id, clientId, reason ?? "");
      if (!r.success) throw new Error(r.error ?? "Couldn't reverse the run.");
      await load();
      onPosted?.();
    } catch (e) {
      setActionError(e instanceof Error ? e.message : "Couldn't reverse the run.");
      await load();
    } finally {
      setBusy(null);
    }
  }

  async function remove(run: ProductionRun) {
    setActionError("");
    if (!(await confirmDialog({ message: `Delete the draft ${run.voucher_no}? It has moved no stock.`, confirmLabel: "Delete", danger: true }))) return;
    setBusy(run.id);
    try {
      const r = await api.productionRuns.remove(run.id, clientId);
      if (!r.success) throw new Error(r.error ?? "Couldn't delete the draft.");
      await load();
    } catch (e) {
      setActionError(e instanceof Error ? e.message : "Couldn't delete the draft.");
    } finally {
      setBusy(null);
    }
  }

  const activeGoods = goods.filter((g) => g.is_active !== false);

  return (
    <section className="bg-ps-surface border border-ps-border rounded-xl overflow-hidden" aria-labelledby="production-heading">
      <div className="px-5 py-3 bg-ps-bg border-b border-ps-border flex items-center gap-2 max-sm:flex-wrap">
        <Factory size={14} className="text-ps-label" />
        <div className="min-w-0 flex-1 max-sm:basis-[calc(100%-1.5rem)]">
          <h3 id="production-heading" className="font-semibold text-ps-ink text-sm">Production runs</h3>
          <p className="text-xs text-ps-label">
            Goods made from their components, at the components&apos; cost plus the conversion costs recorded.
          </p>
        </div>
        <Button variant="plain" size="none" onClick={() => { setActionError(""); setEditing("new"); }}
          disabled={activeGoods.length === 0}
          className="px-3 py-1.5 rounded-lg bg-gold text-brand-dark text-xs disabled:opacity-40 whitespace-nowrap">
          <Plus size={12} className="inline mr-1" />New run
        </Button>
      </div>

      {actionError && <div className="px-5 pt-3"><Callout tone="problem">{actionError}</Callout></div>}

      {loading ? (
        <div className="p-4"><TableSkeleton cols={6} rows={3} /></div>
      ) : error ? (
        <div className="px-5 py-4 flex items-center gap-3">
          <p className="text-xs text-state-problem">Couldn&apos;t load the production runs: {error}</p>
          <button type="button" onClick={load} className="text-xs text-brand underline">Try again</button>
        </div>
      ) : runs.length === 0 ? (
        <EmptyState
          title="No production runs yet"
          description={activeGoods.length === 0
            ? "A run makes the client's goods. Mark a Product/Service as a Product (not Service) first, then record a run here."
            : "Record a run when goods are made: what was used, how much was made, and the conversion costs it absorbed."}
        />
      ) : (
        <>
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left text-xs text-ps-label border-b border-ps-border bg-ps-bg">
                <th scope="col" className="px-5 py-2 font-medium">Run</th>
                <th scope="col" className="px-5 py-2 font-medium">Date</th>
                <th scope="col" className="px-5 py-2 font-medium">Makes</th>
                <th scope="col" className="px-5 py-2 font-medium text-right">Quantity</th>
                <th scope="col" className="px-5 py-2 font-medium text-right">Value</th>
                <th scope="col" className="px-5 py-2 font-medium">Status</th>
                <th scope="col" className="px-5 py-2"><span className="sr-only">Actions</span></th>
              </tr>
            </thead>
            <tbody>
              {runs.map((r) => (
                <tr key={r.id} className="border-b border-ps-border last:border-0">
                  <td className="px-5 py-2 font-mono text-ps-ink">{r.voucher_no}</td>
                  <td className="px-5 py-2 text-ps-body whitespace-nowrap">{formatDate(r.production_date)}</td>
                  <td className="px-5 py-2 text-ps-body">{r.finished_item_name ?? "—"}</td>
                  <td className="px-5 py-2 text-right font-mono tabular-nums text-ps-body whitespace-nowrap">
                    {r.quantity_produced}{r.finished_item_unit ? ` ${r.finished_item_unit}` : ""}
                  </td>
                  <td className="px-5 py-2 text-right font-mono tabular-nums text-ps-body whitespace-nowrap">
                    {/* Not valued until posted: a dash, never a nought. */}
                    {r.output_value_paise === null ? "—" : formatPaise(r.output_value_paise)}
                  </td>
                  <td className={`px-5 py-2 text-xs ${r.status === "posting" || r.status === "reversing" ? "text-state-attention" : "text-ps-label"}`}>
                    {STATUS_WORDS[r.status] ?? r.status}
                  </td>
                  <td className="px-5 py-2 text-right whitespace-nowrap">
                    <Button variant="plain" size="none" onClick={() => open(r)} disabled={busy === r.id}
                      aria-label={`${r.status === "draft" ? "Edit" : "Open"} ${r.voucher_no}`}
                      className="p-1.5 rounded border border-ps-border hover:bg-ps-bg text-ps-label disabled:opacity-40">
                      <Pencil size={12} />
                    </Button>
                    {(r.status === "posted" || r.status === "reversing") && (
                      <Button variant="plain" size="none" onClick={() => reverse(r)} disabled={busy === r.id}
                        aria-label={`${r.status === "reversing" ? "Finish reversing" : "Reverse"} ${r.voucher_no}`}
                        className="ml-1.5 p-1.5 rounded border border-ps-border hover:bg-ps-bg text-ps-label disabled:opacity-40">
                        <RotateCcw size={12} />
                      </Button>
                    )}
                    {(r.status === "draft" || r.status === "posting") && (
                      <Button variant="plain" size="none" onClick={() => post(r)} disabled={busy === r.id}
                        aria-label={`${r.status === "posting" ? "Finish posting" : "Post"} ${r.voucher_no}`}
                        className="ml-1.5 p-1.5 rounded border border-ps-border hover:bg-ps-bg text-ps-label disabled:opacity-40">
                        <Send size={12} />
                      </Button>
                    )}
                    {r.status === "draft" && (
                      <Button variant="plain" size="none" onClick={() => remove(r)} disabled={busy === r.id}
                        aria-label={`Delete the draft ${r.voucher_no}`}
                        className="ml-1.5 p-1.5 rounded border border-ps-border hover:bg-ps-bg text-ps-label disabled:opacity-40">
                        <Trash2 size={12} />
                      </Button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {hasMore && (
            <div className="px-5 py-3 border-t border-ps-border flex items-center gap-3">
              <p className="text-xs text-ps-hint">Showing the latest {runs.length} runs; there are more.</p>
              <Button variant="plain" size="none" onClick={more} className="text-xs text-brand underline">Show more</Button>
            </div>
          )}
        </>
      )}

      {editing && (
        <RunEditor clientId={clientId} goods={activeGoods} run={editing === "new" ? null : editing}
          onClose={() => setEditing(null)} onSaved={() => { setEditing(null); load(); }} />
      )}
    </section>
  );
}

interface ComponentLine { key: number; itemId: string; quantity: string }
interface CostLine { key: number; accountId: string; description: string; amount: string }
interface OutputLine { key: number; itemId: string; kind: string; quantity: string; value: string; basis: string }

/** AS-2 paragraph 10's three kinds, as the server takes them. */
const OUTPUT_KINDS: { value: string; label: string }[] = [
  { value: "by_product", label: "By-product" },
  { value: "scrap", label: "Scrap" },
  { value: "joint_product", label: "Joint product" },
];
interface Account { id: string; account_name: string; account_type: string | null; is_active: boolean | null }

let nextKey = 1;

function RunEditor({ clientId, goods, run, onClose, onSaved }: {
  clientId: string; goods: RecipeGood[]; run: ProductionRun | null; onClose: () => void; onSaved: () => void;
}) {
  const readOnly = Boolean(run && run.status !== "draft");
  const [date, setDate] = useState(run?.production_date ?? todayIstISO());
  const [finished, setFinished] = useState(run?.finished_item_id ?? "");
  const [made, setMade] = useState(run?.quantity_produced ?? "1");
  const [recipeId, setRecipeId] = useState(run?.bill_of_materials_id ?? "");
  const [notes, setNotes] = useState(run?.notes ?? "");
  const [lines, setLines] = useState<ComponentLine[]>(() => {
    const existing = arrayOrEmpty<NonNullable<ProductionRun["components"]>[number]>(run?.components);
    return existing.length ? existing.map((c) => ({ key: nextKey++, itemId: c.component_item_id, quantity: c.quantity }))
                           : [{ key: nextKey++, itemId: "", quantity: "" }];
  });
  const [costs, setCosts] = useState<CostLine[]>(() =>
    arrayOrEmpty<NonNullable<ProductionRun["costs"]>[number]>(run?.costs).map((c) => ({
      key: nextKey++, accountId: c.account_id, description: c.description, amount: rupeeInputFromPaise(c.amount_paise) })));
  const [outputs, setOutputs] = useState<OutputLine[]>(() =>
    arrayOrEmpty<NonNullable<ProductionRun["outputs"]>[number]>(run?.outputs).map((o) => ({
      key: nextKey++, itemId: o.output_item_id, kind: o.kind, quantity: o.quantity, value: rupeeInputFromPaise(o.value_paise),
      basis: o.basis })));
  const [recipes, setRecipes] = useState<BillOfMaterials[]>([]);
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [note, setNote] = useState("");
  const dates = useDateProblems();
  const refusal = useDateRefusal(dates.first);

  useEffect(() => {
    if (readOnly) return;
    api.productionRuns.accounts(clientId).then((r) => {
      if (r.success) setAccounts(arrayOrEmpty<Account>(r.data).filter((a) => a.account_type === "Expense" && a.is_active !== false));
      else setError(r.error ?? "Couldn't load the expense accounts.");
    }).catch((e) => setError(e instanceof Error ? e.message : "Couldn't load the expense accounts."));
  }, [clientId, readOnly]);

  useEffect(() => {
    if (!finished || readOnly) { setRecipes([]); return; }
    api.billsOfMaterials.list({ client_id: clientId, finished_item_id: finished, limit: 100 }).then((r) => {
      if (r.success) setRecipes(arrayOrEmpty<BillOfMaterials>(objectOrNull<{ recipes: BillOfMaterials[] }>(r.data)?.recipes));
      else setError(r.error ?? "Couldn't load the recipes.");
    }).catch((e) => setError(e instanceof Error ? e.message : "Couldn't load the recipes."));
  }, [clientId, finished, readOnly]);

  async function fillFromRecipe() {
    setError("");
    setNote("");
    if (parseQuantity(made) === null) { setError("Type the quantity made as a number first, with up to three decimals."); return; }
    try {
      const r = await api.productionRuns.recipeLines(clientId, recipeId, made);
      if (!r.success) throw new Error(r.error ?? "Couldn't read the recipe.");
      const data = r.data;
      setLines(arrayOrEmpty<typeof data.components[number]>(data?.components).map((c) => ({
        key: nextKey++, itemId: c.component_item_id, quantity: c.quantity })));
      setNote(data?.rounded_note ?? "");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't read the recipe.");
    }
  }

  async function save() {
    setError("");
    if (dates.first) { refusal.refuse(); return; }
    const unreadable = unreadableBoxesSentence([
      ["Quantity made", made, "quantity"],
      ...lines.map((l, i) => [`Component line ${i + 1}'s quantity`, l.quantity, "quantity"] as const),
      ...costs.map((c, i) => [`Conversion cost ${i + 1}'s amount`, c.amount, "amount"] as const),
      ...outputs.map((o, i) => [`Other output ${i + 1}'s quantity`, o.quantity, "quantity"] as const),
      ...outputs.map((o, i) => [`Other output ${i + 1}'s value`, o.value, "amount"] as const),
    ]);
    if (unreadable) { setError(unreadable); return; }
    const body: ProductionRunIn = {
      client_id: clientId, production_date: date, finished_item_id: finished,
      quantity_produced: parseQuantity(made) ?? 0, bill_of_materials_id: recipeId || null, notes: notes.trim() || null,
      components: lines.map((l) => ({ component_item_id: l.itemId, quantity: parseQuantity(l.quantity) ?? 0 })),
      costs: costs.map((c) => ({ account_id: c.accountId, description: c.description.trim(), amount_paise: paiseFromRupeeInput(c.amount) ?? 0 })),
      outputs: outputs.map((o) => ({ output_item_id: o.itemId, kind: o.kind, quantity: parseQuantity(o.quantity) ?? 0,
                                     value_paise: paiseFromRupeeInput(o.value) ?? 0, basis: o.basis.trim() })),
    };
    setSaving(true);
    try {
      const r = run ? await api.productionRuns.update(run.id, body) : await api.productionRuns.create(body);
      if (!r.success) throw new Error(r.error ?? "Couldn't save the run.");
      onSaved();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't save the run.");
    } finally {
      setSaving(false);
    }
  }

  const named = (id: string) => goods.find((g) => g.id === id)?.name
    ?? run?.components?.find((c) => c.component_item_id === id)?.component_item_name
    ?? (run?.finished_item_id === id ? run.finished_item_name : null) ?? id;
  const choices = [...goods.map((g) => ({ id: g.id, name: g.unit ? `${g.name} (${g.unit})` : g.name })),
                   ...[run?.finished_item_id, ...(run?.components ?? []).map((c) => c.component_item_id)]
                     .filter((id): id is string => Boolean(id) && !goods.some((g) => g.id === id))
                     .map((id) => ({ id, name: named(id) }))];
  const title = run ? `${run.voucher_no}${readOnly ? ` (${STATUS_WORDS[run.status].toLowerCase()})` : ""}` : "New production run";

  return (
    <Modal title={title} maxWidthClass="max-w-3xl" onClose={() => { if (!saving) onClose(); }}
      footer={<>
        <button type="button" onClick={onClose} disabled={saving}
          className="px-3 py-1.5 rounded-lg border border-ps-border text-xs text-ps-label disabled:opacity-50">
          {readOnly ? "Close" : "Cancel"}
        </button>
        {!readOnly && (
          <Button variant="plain" size="none" onClick={save} disabled={saving || !finished}
            className="px-3 py-1.5 rounded-lg bg-gold text-brand-dark text-xs disabled:opacity-40">
            {run ? "Save draft" : "Save as draft"}
          </Button>
        )}
      </>}>
      <div className="space-y-3">
        {(refusal.shown ?? error) && <Callout tone="problem">{refusal.shown ?? error}</Callout>}
        {note && <Callout tone="attention">{note}</Callout>}
        {run?.posting_stopped && <Callout tone="attention">{run.posting_stopped}</Callout>}
        {run?.reversal_reason && (
          <Callout tone="note">
            {run.status === "reversed" ? "Reversed" : "Being reversed"}: {run.reversal_reason}
          </Callout>
        )}
        {run && run.output_value_paise !== null && (
          <Callout tone="note">
            Components {formatPaise(run.components_value_paise ?? 0)} + conversion {formatPaise(run.conversion_paise)}
            {(run.other_outputs_value_paise ?? 0) > 0 && <> − other outputs {formatPaise(run.other_outputs_value_paise ?? 0)}</>} ={" "}
            {formatPaise(run.output_value_paise ?? 0)}
            {run.unit_cost_paise !== null && <> ({formatPaise(run.unit_cost_paise)} a unit)</>}.
          </Callout>
        )}
        <div className="grid grid-cols-3 gap-3 max-sm:grid-cols-1">
          <label className="block text-xs">
            <span className="block text-ps-hint mb-1">Date made</span>
            <DateInput aria-label="Date made" notAfter={todayIstISO()} value={date} onChange={setDate} disabled={readOnly}
              onStateChange={dates.watch("date", "Date made", { afterMax: true })} className={INPUT} />
          </label>
          <label className="block text-xs">
            <span className="block text-ps-hint mb-1">Makes</span>
            <select value={finished} onChange={(e) => { setFinished(e.target.value); setRecipeId(""); }} disabled={readOnly}
              className={INPUT}>
              <option value="">Choose a finished good…</option>
              {choices.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </select>
          </label>
          <label className="block text-xs">
            <span className="block text-ps-hint mb-1">Quantity made</span>
            <input value={made} onChange={(e) => setMade(e.target.value)} disabled={readOnly} inputMode="decimal"
              className={`${INPUT} font-mono`} />
          </label>
        </div>

        {!readOnly && recipes.length > 0 && (
          <div className="flex items-end gap-2">
            <label className="block text-xs flex-1">
              <span className="block text-ps-hint mb-1">Recipe (optional)</span>
              <select value={recipeId} onChange={(e) => setRecipeId(e.target.value)} className={INPUT}>
                <option value="">None</option>
                {recipes.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}
              </select>
            </label>
            <Button variant="plain" size="none" onClick={fillFromRecipe} disabled={!recipeId}
              className="px-3 py-1.5 rounded-lg border border-ps-border text-xs text-ps-body disabled:opacity-40 whitespace-nowrap">
              Fill the components from it
            </Button>
          </div>
        )}

        <div>
          <span className="block text-xs text-ps-hint mb-1">Components used, each in its own stock unit</span>
          <div className="ps-table-scroll">
            <table className="w-full text-xs">
              <thead>
                <tr className="text-left text-ps-label bg-ps-bg">
                  <th scope="col" className="py-1 pr-2 font-medium w-8">#</th>
                  <th scope="col" className="py-1 pr-2 font-medium">Item</th>
                  <th scope="col" className="py-1 pr-2 font-medium w-28">Quantity</th>
                  {run && run.output_value_paise !== null && <th scope="col" className="py-1 pr-2 font-medium w-28 text-right">Value</th>}
                  <th scope="col" className="py-1 w-8"><span className="sr-only">Remove</span></th>
                </tr>
              </thead>
              <tbody>
                {lines.map((l, i) => (
                  <tr key={l.key}>
                    <td className="py-1 pr-2 text-ps-label">{i + 1}</td>
                    <td className="py-1 pr-2">
                      <select value={l.itemId} disabled={readOnly} aria-label={`Component line ${i + 1} item`} className={INPUT}
                        onChange={(e) => setLines((prev) => prev.map((x) => (x.key === l.key ? { ...x, itemId: e.target.value } : x)))}>
                        <option value="">Choose…</option>
                        {choices.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
                      </select>
                    </td>
                    <td className="py-1 pr-2">
                      <input value={l.quantity} disabled={readOnly} inputMode="decimal" aria-label={`Component line ${i + 1} quantity`}
                        className={`${INPUT} font-mono`}
                        onChange={(e) => setLines((prev) => prev.map((x) => (x.key === l.key ? { ...x, quantity: e.target.value } : x)))} />
                    </td>
                    {run && run.output_value_paise !== null && (
                      <td className="py-1 pr-2 text-right font-mono tabular-nums">
                        {run.components?.[i]?.value_paise == null ? "—" : formatPaise(run.components[i].value_paise as number)}
                      </td>
                    )}
                    <td className="py-1">
                      {!readOnly && lines.length > 1 && (
                        <button type="button" aria-label={`Remove component line ${i + 1}`} className="p-1 rounded text-ps-label hover:bg-ps-bg"
                          onClick={() => setLines((prev) => prev.filter((x) => x.key !== l.key))}>
                          <Trash2 size={12} />
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {!readOnly && (
            <button type="button" onClick={() => setLines((prev) => [...prev, { key: nextKey++, itemId: "", quantity: "" }])}
              className="mt-2 text-xs text-brand underline">
              Add a component
            </button>
          )}
          <p className="mt-1 text-3xs text-ps-hint">
            Stock lost abnormally is not a component: write it off with a stock adjustment, so it stays out of what the goods cost
            (AS-2 paragraph 13).
          </p>
        </div>

        <div>
          <span className="block text-xs text-ps-hint mb-1">
            Conversion costs absorbed: labour and production overheads, each against the expense account it was booked to
          </span>
          {costs.length === 0 && readOnly && <p className="text-xs text-ps-label">None recorded.</p>}
          {costs.map((c, i) => (
            <div key={c.key} className="grid grid-cols-[1fr_1fr_8rem_2rem] gap-2 mb-1">
              <select value={c.accountId} disabled={readOnly} aria-label={`Conversion cost ${i + 1} account`} className={INPUT}
                onChange={(e) => setCosts((prev) => prev.map((x) => (x.key === c.key ? { ...x, accountId: e.target.value } : x)))}>
                <option value="">Choose an expense account…</option>
                {[...accounts, ...((run?.costs ?? []).filter((rc) => !accounts.some((a) => a.id === rc.account_id))
                  .map((rc) => ({ id: rc.account_id, account_name: rc.account_name ?? rc.account_id, account_type: null, is_active: null })))]
                  .map((a) => <option key={a.id} value={a.id}>{a.account_name}</option>)}
              </select>
              <input value={c.description} disabled={readOnly} placeholder="Direct labour" aria-label={`Conversion cost ${i + 1} description`}
                className={INPUT}
                onChange={(e) => setCosts((prev) => prev.map((x) => (x.key === c.key ? { ...x, description: e.target.value } : x)))} />
              <input value={c.amount} disabled={readOnly} inputMode="decimal" aria-label={`Conversion cost ${i + 1} amount in rupees`}
                className={`${INPUT} font-mono text-right`}
                onChange={(e) => setCosts((prev) => prev.map((x) => (x.key === c.key ? { ...x, amount: e.target.value } : x)))} />
              {!readOnly ? (
                <button type="button" aria-label={`Remove conversion cost ${i + 1}`} className="p-1 rounded text-ps-label hover:bg-ps-bg"
                  onClick={() => setCosts((prev) => prev.filter((x) => x.key !== c.key))}>
                  <Trash2 size={12} />
                </button>
              ) : <span />}
            </div>
          ))}
          {!readOnly && (
            <button type="button" onClick={() => setCosts((prev) => [...prev, { key: nextKey++, accountId: "", description: "", amount: "" }])}
              className="text-xs text-brand underline">
              Add a conversion cost
            </button>
          )}
        </div>

        <div>
          <span className="block text-xs text-ps-hint mb-1">
            Other outputs: a by-product, scrap or a joint product, at the value you state and its basis (AS-2 paragraph 10). The
            finished item takes what is left of the run&apos;s cost.
          </span>
          {outputs.length === 0 && readOnly && <p className="text-xs text-ps-label">None recorded.</p>}
          {outputs.map((o, i) => (
            <div key={o.key} className="grid grid-cols-[1fr_8rem_6rem_7rem_2rem] gap-2 mb-1">
              <select value={o.itemId} disabled={readOnly} aria-label={`Other output ${i + 1} item`} className={INPUT}
                onChange={(e) => setOutputs((prev) => prev.map((x) => (x.key === o.key ? { ...x, itemId: e.target.value } : x)))}>
                <option value="">Choose…</option>
                {choices.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
              </select>
              <select value={o.kind} disabled={readOnly} aria-label={`Other output ${i + 1} kind`} className={INPUT}
                onChange={(e) => setOutputs((prev) => prev.map((x) => (x.key === o.key ? { ...x, kind: e.target.value } : x)))}>
                {OUTPUT_KINDS.map((k) => <option key={k.value} value={k.value}>{k.label}</option>)}
              </select>
              <input value={o.quantity} disabled={readOnly} inputMode="decimal" placeholder="Quantity"
                aria-label={`Other output ${i + 1} quantity`} className={`${INPUT} font-mono`}
                onChange={(e) => setOutputs((prev) => prev.map((x) => (x.key === o.key ? { ...x, quantity: e.target.value } : x)))} />
              <input value={o.value} disabled={readOnly} inputMode="decimal" placeholder="Value ₹"
                aria-label={`Other output ${i + 1} value in rupees`} className={`${INPUT} font-mono text-right`}
                onChange={(e) => setOutputs((prev) => prev.map((x) => (x.key === o.key ? { ...x, value: e.target.value } : x)))} />
              {!readOnly ? (
                <button type="button" aria-label={`Remove other output ${i + 1}`} className="p-1 rounded text-ps-label hover:bg-ps-bg"
                  onClick={() => setOutputs((prev) => prev.filter((x) => x.key !== o.key))}>
                  <Trash2 size={12} />
                </button>
              ) : <span />}
              <input value={o.basis} disabled={readOnly} placeholder="Basis of the value, e.g. net realisable value at ₹8 a kg"
                aria-label={`Other output ${i + 1} basis`} className={`${INPUT} col-span-4`}
                onChange={(e) => setOutputs((prev) => prev.map((x) => (x.key === o.key ? { ...x, basis: e.target.value } : x)))} />
            </div>
          ))}
          {!readOnly && (
            <button type="button" className="text-xs text-brand underline"
              onClick={() => setOutputs((prev) => [...prev, { key: nextKey++, itemId: "", kind: "by_product", quantity: "", value: "", basis: "" }])}>
              Add another output
            </button>
          )}
        </div>

        <label className="block text-xs">
          <span className="block text-ps-hint mb-1">Notes (optional)</span>
          <textarea value={notes} onChange={(e) => setNotes(e.target.value)} disabled={readOnly} rows={2} className={INPUT} />
        </label>
      </div>
    </Modal>
  );
}
