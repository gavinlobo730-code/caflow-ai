"use client";

/**
 * Recipes: what each of a client's finished goods is made of (POST-B-217, migration 812).
 *
 * A recipe (a bill of materials) names a finished item, how much of it the recipe makes, and each component with the quantity of
 * it that goes in, every quantity in the item's own stock unit. It values nothing and posts nothing: what a production run costs
 * is decided when it runs, from the client's cost formula and the conversion costs recorded on the run.
 *
 * THIS SCREEN DECIDES NOTHING. Every rule is the server's and comes back in its own words: that an item is the client's goods and
 * not a service, that a component is not the item it makes, that one item is not on two lines, that a recipe does not loop through
 * other recipes, and that a quantity is more than zero. The only thing read here is whether a typed quantity is a number at all
 * (`parseQuantity`, three decimals, the column's own rule), because a box that cannot be read cannot be sent.
 *
 * The goods offered are the register the page has already loaded, passed down rather than fetched again.
 */
import { useCallback, useEffect, useState } from "react";
import { Archive, ListTree, Pencil, Plus, Trash2 } from "lucide-react";
import { api, type BillOfMaterials, type BillOfMaterialsIn } from "@/lib/api";
import { arrayOrEmpty, objectOrNull } from "@/lib/api/shape";
import { useFirstRead } from "@/lib/loading/firstRead";
import { parseQuantity } from "@/lib/money/rupeeInput";
import { TableSkeleton } from "@/components/ui/skeleton";
import { Callout } from "@/components/ui/callout";
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/modal";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { EmptyState } from "@/components/ui/states";
import { ListSearch, NoMatchRow, SortTh } from "@/components/ui/list-tools";
import { useList } from "@/lib/table/useList";

export interface RecipeGood { id: string; name: string; unit: string | null; is_active?: boolean | null }

const INPUT = "w-full px-2.5 py-1.5 border border-ps-border rounded-lg text-xs";
const PAGE = 100;

interface Line { key: number; itemId: string; quantity: string; notes: string }

export function BillsOfMaterialsPanel({ clientId, goods }: { clientId: string; goods: RecipeGood[] }) {
  const [recipes, setRecipes] = useState<BillOfMaterials[]>([]);
  const [hasMore, setHasMore] = useState(false);
  const [showArchived, setShowArchived] = useState(false);
  const { loading, reader: firstRead } = useFirstRead(`${clientId}|${showArchived}`);
  const [error, setError] = useState("");
  const [actionError, setActionError] = useState("");
  const [editing, setEditing] = useState<BillOfMaterials | "new" | null>(null);
  const [opening, setOpening] = useState<string | null>(null);

  const load = useCallback(async () => {
    const read = firstRead.begin();
    try {
      const r = await api.billsOfMaterials.list({ client_id: clientId, include_archived: showArchived, limit: PAGE });
      if (!firstRead.isLatest(read)) return;
      if (!r.success) throw new Error(r.error ?? "Couldn't load the recipes.");
      const data = objectOrNull<{ recipes: BillOfMaterials[]; has_more: boolean }>(r.data);
      setRecipes(arrayOrEmpty<BillOfMaterials>(data?.recipes));
      setHasMore(Boolean(data?.has_more));
      setError("");
      firstRead.landed(read);
    } catch (e) {
      if (!firstRead.isLatest(read)) return;
      firstRead.failed(read);
      setError(e instanceof Error ? e.message : "Couldn't load the recipes.");
    } finally {
      firstRead.settled(read);
    }
  }, [clientId, showArchived, firstRead]);

  useEffect(() => { load(); }, [load]);

  async function more() {
    setActionError("");
    try {
      const r = await api.billsOfMaterials.list({ client_id: clientId, include_archived: showArchived, limit: PAGE,
                                                  offset: recipes.length });
      if (!r.success) throw new Error(r.error ?? "Couldn't load more recipes.");
      const data = objectOrNull<{ recipes: BillOfMaterials[]; has_more: boolean }>(r.data);
      setRecipes((prev) => [...prev, ...arrayOrEmpty<BillOfMaterials>(data?.recipes)]);
      setHasMore(Boolean(data?.has_more));
    } catch (e) {
      setActionError(e instanceof Error ? e.message : "Couldn't load more recipes.");
    }
  }

  async function open(recipe: BillOfMaterials) {
    setActionError("");
    setOpening(recipe.id);
    try {
      const r = await api.billsOfMaterials.get(recipe.id, clientId);
      if (!r.success) throw new Error(r.error ?? "Couldn't open the recipe.");
      const full = objectOrNull<BillOfMaterials>(r.data);
      if (!full) throw new Error("Couldn't open the recipe: the answer was empty.");
      setEditing(full);
    } catch (e) {
      setActionError(e instanceof Error ? e.message : "Couldn't open the recipe.");
    } finally {
      setOpening(null);
    }
  }

  async function archive(recipe: BillOfMaterials) {
    setActionError("");
    if (!(await confirmDialog({
      message: `Archive the recipe ${recipe.name} for ${recipe.finished_item_name ?? "this item"}? It is kept and stays readable, ` +
               "and is offered for nothing new. Its name is free for a new recipe.",
      confirmLabel: "Archive",
    }))) return;
    try {
      const r = await api.billsOfMaterials.archive(recipe.id, clientId);
      if (!r.success) throw new Error(r.error ?? "Couldn't archive the recipe.");
      await load();
    } catch (e) {
      setActionError(e instanceof Error ? e.message : "Couldn't archive the recipe.");
    }
  }

  const activeGoods = goods.filter((g) => g.is_active !== false);

  const list = useList(recipes, {
    recipe: (r) => r.name,
    makes: (r) => r.finished_item_name,
    quantity: (r) => Number(r.output_quantity),
    components: (r) => r.component_count,
  });
  return (
    <section className="bg-ps-surface border border-ps-border rounded-xl overflow-hidden" aria-labelledby="recipes-heading">
      <div className="px-5 py-3 bg-ps-bg border-b border-ps-border flex items-center gap-2 max-sm:flex-wrap">
        <ListTree size={14} className="text-ps-label" />
        <div className="min-w-0 flex-1 max-sm:basis-[calc(100%-1.5rem)]">
          <h3 id="recipes-heading" className="font-semibold text-ps-ink text-sm">Recipes (bills of materials)</h3>
          <p className="text-xs text-ps-label">
            What each finished good is made of. A recipe values nothing and posts nothing.
          </p>
        </div>
        <label className="flex items-center gap-1.5 text-xs text-ps-label whitespace-nowrap">
          <input type="checkbox" checked={showArchived} onChange={(e) => setShowArchived(e.target.checked)} />
          Show archived
        </label>
        <Button variant="plain" size="none" onClick={() => { setActionError(""); setEditing("new"); }}
          disabled={activeGoods.length === 0}
          className="px-3 py-1.5 rounded-lg bg-gold text-brand-dark text-xs disabled:opacity-40 whitespace-nowrap">
          <Plus size={12} className="inline mr-1" />New recipe
        </Button>
      </div>

      {actionError && <div className="px-5 pt-3"><Callout tone="problem">{actionError}</Callout></div>}

      {loading ? (
        <div className="p-4"><TableSkeleton cols={5} rows={3} /></div>
      ) : error ? (
        <div className="px-5 py-4 flex items-center gap-3">
          <p className="text-xs text-state-problem">Couldn&apos;t load the recipes: {error}</p>
          <button type="button" onClick={load} className="text-xs text-brand underline">Try again</button>
        </div>
      ) : recipes.length === 0 ? (
        <EmptyState
          title={showArchived ? "No recipes, live or archived" : "No recipes yet"}
          description={activeGoods.length === 0
            ? "A recipe is made from the client's goods. Mark a Product/Service as a Product (not Service) first, then add a recipe here."
            : "Add a recipe for a finished good: what it is made of and how much of it the components make."}
        />
      ) : (
        <>
          <ListSearch list={list} label="Search the recipes" />
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left text-xs text-ps-label border-b border-ps-border bg-ps-bg">
                <SortTh list={list} by="recipe" scope="col" className="px-5 py-2 font-medium">Recipe</SortTh>
                <SortTh list={list} by="makes" scope="col" className="px-5 py-2 font-medium">Makes</SortTh>
                <SortTh list={list} by="quantity" scope="col" className="px-5 py-2 font-medium text-right">Quantity made</SortTh>
                <SortTh list={list} by="components" scope="col" className="px-5 py-2 font-medium text-right">Components</SortTh>
                <th scope="col" className="px-5 py-2"><span className="sr-only">Actions</span></th>
              </tr>
            </thead>
            <tbody>
              {list.rows.map((r) => (
                <tr key={r.id} className="border-b border-ps-border last:border-0">
                  <td className="px-5 py-2 text-ps-ink">
                    {r.name}
                    {r.archived_at && <span className="ml-2 text-3xs text-ps-hint">Archived</span>}
                  </td>
                  <td className="px-5 py-2 text-ps-body">{r.finished_item_name ?? "—"}</td>
                  <td className="px-5 py-2 text-right font-mono tabular-nums text-ps-body whitespace-nowrap">
                    {r.output_quantity}{r.finished_item_unit ? ` ${r.finished_item_unit}` : ""}
                  </td>
                  <td className="px-5 py-2 text-right font-mono tabular-nums text-ps-label">
                    {/* An absent count is a dash, never a nought. */}
                    {r.component_count ?? "—"}
                  </td>
                  <td className="px-5 py-2 text-right whitespace-nowrap">
                    <Button variant="plain" size="none" onClick={() => open(r)} disabled={opening === r.id}
                      aria-label={`${r.archived_at ? "Open" : "Edit"} the recipe ${r.name}`}
                      className="p-1.5 rounded border border-ps-border hover:bg-ps-bg text-ps-label disabled:opacity-40">
                      <Pencil size={12} />
                    </Button>
                    {!r.archived_at && (
                      <Button variant="plain" size="none" onClick={() => archive(r)} aria-label={`Archive the recipe ${r.name}`}
                        className="ml-1.5 p-1.5 rounded border border-ps-border hover:bg-ps-bg text-ps-label">
                        <Archive size={12} />
                      </Button>
                    )}
                  </td>
                </tr>
              ))}

              <NoMatchRow list={list} span={5} />
            </tbody>
          </table>
          {hasMore && (
            <div className="px-5 py-3 border-t border-ps-border flex items-center gap-3">
              <p className="text-xs text-ps-hint">Showing the first {recipes.length} recipes; there are more.</p>
              <Button variant="plain" size="none" onClick={more} className="text-xs text-brand underline">Show more</Button>
            </div>
          )}
        </>
      )}

      {editing && (
        <RecipeEditor clientId={clientId} goods={activeGoods} recipe={editing === "new" ? null : editing}
          onClose={() => setEditing(null)} onSaved={() => { setEditing(null); load(); }} />
      )}
    </section>
  );
}

let nextKey = 1;
function blankLine(): Line { return { key: nextKey++, itemId: "", quantity: "", notes: "" }; }

function RecipeEditor({ clientId, goods, recipe, onClose, onSaved }: {
  clientId: string; goods: RecipeGood[]; recipe: BillOfMaterials | null; onClose: () => void; onSaved: () => void;
}) {
  const readOnly = Boolean(recipe?.archived_at);
  const [finished, setFinished] = useState(recipe?.finished_item_id ?? "");
  const [name, setName] = useState(recipe?.name ?? "Standard");
  const [made, setMade] = useState(recipe?.output_quantity ?? "1");
  const [notes, setNotes] = useState(recipe?.notes ?? "");
  const [lines, setLines] = useState<Line[]>(() => {
    const existing = arrayOrEmpty<NonNullable<BillOfMaterials["components"]>[number]>(recipe?.components);
    return existing.length
      ? existing.map((c) => ({ key: nextKey++, itemId: c.component_item_id, quantity: c.quantity, notes: c.notes ?? "" }))
      : [blankLine()];
  });
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  // An item a saved recipe names stays in its picker even when it is no longer an active good, so the line shows what it holds.
  const named = new Map<string, string>();
  for (const c of arrayOrEmpty<NonNullable<BillOfMaterials["components"]>[number]>(recipe?.components)) {
    named.set(c.component_item_id, c.component_item_name ?? c.component_item_id);
  }
  if (recipe) named.set(recipe.finished_item_id, recipe.finished_item_name ?? recipe.finished_item_id);
  const choices = [...goods.map((g) => ({ id: g.id, name: g.unit ? `${g.name} (${g.unit})` : g.name })),
                   ...[...named].filter(([id]) => !goods.some((g) => g.id === id)).map(([id, n]) => ({ id, name: n }))];

  function setLine(key: number, patch: Partial<Line>) {
    setLines((prev) => prev.map((l) => (l.key === key ? { ...l, ...patch } : l)));
  }

  async function save() {
    setError("");
    // The one thing read here: whether each typed quantity is a number at all. Every other rule is the server's.
    const madeQty = parseQuantity(made);
    const unreadable: string[] = [];
    if (madeQty === null) unreadable.push("the quantity the recipe makes");
    const parts = lines.map((l, i) => {
      const q = parseQuantity(l.quantity);
      if (q === null) unreadable.push(`line ${i + 1}'s quantity`);
      return { component_item_id: l.itemId, quantity: q ?? 0, notes: l.notes.trim() || null };
    });
    if (unreadable.length) {
      setError(`Type ${unreadable.join(", ")} as a number, with at most three decimals.`);
      return;
    }
    const body: BillOfMaterialsIn = {
      client_id: clientId, finished_item_id: finished, name: name.trim(), output_quantity: madeQty ?? 0,
      notes: notes.trim() || null, components: parts,
    };
    setSaving(true);
    try {
      const r = recipe ? await api.billsOfMaterials.update(recipe.id, body) : await api.billsOfMaterials.create(body);
      if (!r.success) throw new Error(r.error ?? "Couldn't save the recipe.");
      onSaved();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't save the recipe.");
    } finally {
      setSaving(false);
    }
  }

  const title = readOnly ? `Recipe ${recipe?.name ?? ""} (archived)` : recipe ? `Edit the recipe ${recipe.name}` : "New recipe";

  return (
    <Modal title={title} maxWidthClass="max-w-2xl" onClose={() => { if (!saving) onClose(); }}
      footer={<>
        <button type="button" onClick={onClose} disabled={saving}
          className="px-3 py-1.5 rounded-lg border border-ps-border text-xs text-ps-label disabled:opacity-50">
          {readOnly ? "Close" : "Cancel"}
        </button>
        {!readOnly && (
          <Button variant="plain" size="none" onClick={save} disabled={saving || !finished}
            className="px-3 py-1.5 rounded-lg bg-gold text-brand-dark text-xs disabled:opacity-40">
            {recipe ? "Save" : "Create"}
          </Button>
        )}
      </>}>
      <div className="space-y-3">
        {error && <Callout tone="problem">{error}</Callout>}
        {readOnly && <Callout tone="attention">An archived recipe is kept and readable, and is not edited.</Callout>}
        <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
          <label className="block text-xs">
            <span className="block text-ps-hint mb-1">Makes</span>
            <select value={finished} onChange={(e) => setFinished(e.target.value)} disabled={Boolean(recipe)} className={INPUT}>
              <option value="">Choose a finished good…</option>
              {choices.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </select>
            {recipe && !readOnly && (
              <span className="block text-3xs text-ps-hint mt-1">
                What a recipe makes does not change. For another item, make a new recipe.
              </span>
            )}
          </label>
          <label className="block text-xs">
            <span className="block text-ps-hint mb-1">Recipe name</span>
            <input value={name} onChange={(e) => setName(e.target.value)} disabled={readOnly} className={INPUT} />
          </label>
        </div>
        <label className="block text-xs">
          <span className="block text-ps-hint mb-1">Quantity the recipe makes, in the item&apos;s own unit</span>
          <input value={made} onChange={(e) => setMade(e.target.value)} disabled={readOnly} inputMode="decimal"
            className={`${INPUT} max-w-[10rem] font-mono`} />
        </label>

        <div>
          <span className="block text-xs text-ps-hint mb-1">
            Components: the quantity of each that goes into the quantity above, in the component&apos;s own unit
          </span>
          <div className="ps-table-scroll">
            <table className="w-full text-xs">
              <thead>
                <tr className="text-left text-ps-label bg-ps-bg">
                  <th scope="col" className="py-1 pr-2 font-medium w-8">#</th>
                  <th scope="col" className="py-1 pr-2 font-medium">Item</th>
                  <th scope="col" className="py-1 pr-2 font-medium w-28">Quantity</th>
                  <th scope="col" className="py-1 pr-2 font-medium">Note</th>
                  <th scope="col" className="py-1 w-8"><span className="sr-only">Remove</span></th>
                </tr>
              </thead>
              <tbody>
                {lines.map((l, i) => (
                  <tr key={l.key}>
                    <td className="py-1 pr-2 text-ps-label">{i + 1}</td>
                    <td className="py-1 pr-2">
                      <select value={l.itemId} onChange={(e) => setLine(l.key, { itemId: e.target.value })} disabled={readOnly}
                        aria-label={`Line ${i + 1} item`} className={INPUT}>
                        <option value="">Choose…</option>
                        {choices.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
                      </select>
                    </td>
                    <td className="py-1 pr-2">
                      <input value={l.quantity} onChange={(e) => setLine(l.key, { quantity: e.target.value })} disabled={readOnly}
                        inputMode="decimal" aria-label={`Line ${i + 1} quantity`} className={`${INPUT} font-mono`} />
                    </td>
                    <td className="py-1 pr-2">
                      <input value={l.notes} onChange={(e) => setLine(l.key, { notes: e.target.value })} disabled={readOnly}
                        aria-label={`Line ${i + 1} note`} className={INPUT} />
                    </td>
                    <td className="py-1">
                      {!readOnly && lines.length > 1 && (
                        <button type="button" onClick={() => setLines((prev) => prev.filter((x) => x.key !== l.key))}
                          aria-label={`Remove line ${i + 1}`} className="p-1 rounded text-ps-label hover:bg-ps-bg">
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
            <button type="button" onClick={() => setLines((prev) => [...prev, blankLine()])}
              className="mt-2 text-xs text-brand underline">
              Add a component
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
