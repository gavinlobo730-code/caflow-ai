"use client";

/** The assets of one entry and what is given for each of them (POST-B-222). */
import { Input, Select } from "@/components/ui/field";
import { formatPaise } from "@/lib/money/format";
import { EMPTY_ASSET, namedAsset, offeredFor, type AssetBoxes, type HeldAsset, type ValueChangeForm, type YesNo } from "@/lib/fixedAssets/valueChange";

type Box = { key: keyof AssetBoxes; label: string; hint?: string };

/** The boxes each kind asks of one asset. In a group what selling and using bring is the group's, and an asset's own is optional. */
function boxesFor(form: ValueChangeForm, asset: HeldAsset): Box[] {
  const revised: Box[] = [{ key: "life", label: "Useful life (years)", hint: "If revised" }, { key: "residual", label: "Residual value (₹)", hint: "If revised" },
    ...(asset.depreciation_method === "WDV" ? [{ key: "rate", label: "Rate %", hint: "If you set it yourself" } as Box] : [])];
  if (form.kind === "surplus_transfer") return [{ key: "amount", label: "Amount (₹)", hint: "Empty: what has been used of it" }];
  const without: Box[] = (asset.impairment_paise ?? 0) > 0 && form.kind !== "impairment"
    ? [{ key: "unimpaired", label: "Without the impairment (₹)", hint: "Empty: it is worked out" }] : [];
  if (form.kind === "revaluation") return [{ key: "fair", label: "Fair value (₹)" }, ...without, ...revised];
  return [{ key: "price", label: "Selling it would bring (₹)", hint: form.together ? "Its own, if it has one" : "After the costs of selling" },
    ...(form.together ? [] : [{ key: "use", label: "Using it would bring (₹)", hint: "In today's money" } as Box]), ...without, ...revised];
}

export function ValueChangeAssets({ form, held, onChange }: { form: ValueChangeForm; held: readonly HeldAsset[]; onChange: (assetId: string, next: AssetBoxes) => void }) {
  const offered = offeredFor(form, held);
  const ticks = form.kind !== "revaluation";
  if (offered.length === 0) {
    return <p className="text-xs text-ps-label">{form.kind === "revaluation" ? (form.category ? "No asset of this class is held now." : "Choose a class to see its assets.")
      : form.kind === "impairment_reversal" ? "No asset of this client has been written down for impairment." : form.kind === "surplus_transfer" ? "No asset of this client holds a revaluation surplus."
        : "There is no asset on the register yet."}</p>;
  }
  return (
    <>
    {form.kind !== "surplus_transfer" && (
      <p className="mb-2 text-2xs text-ps-label">Fill the useful life and the residual value only where they are revised. A life is counted in whole years from the day the asset was bought.</p>
    )}
    <ul className="space-y-2">
      {offered.map((a) => {
        const b = form.assets[a.id] ?? EMPTY_ASSET;
        const of = namedAsset(a);
        const open = !ticks || b.chosen;
        const holds = form.kind === "surplus_transfer" ? `Surplus ${formatPaise(a.revaluation_surplus_paise ?? 0)}` : `Now ${formatPaise(a.current_wdv_paise ?? 0)}`;
        return (
          <li key={a.id} className="rounded-lg border border-ps-border bg-white p-3">
            <div className="flex items-center justify-between gap-3 text-xs">
              {ticks
                ? <label className="flex items-center gap-2 text-ps-ink"><input type="checkbox" checked={b.chosen} onChange={(e) => onChange(a.id, { ...b, chosen: e.target.checked })} />{of}</label>
                : <span className="text-ps-ink">{of}</span>}
              <span className="font-mono text-ps-label">{holds}{a.is_disposed ? ", sold" : ""}</span>
            </div>
            {open && (
              <div className="mt-2 grid grid-cols-4 gap-2 max-sm:grid-cols-1">
                {boxesFor(form, a).map((box) => (
                  <label key={box.key} className="block text-2xs text-ps-label">{box.label}
                    <Input size="sm" inputMode="decimal" aria-label={`${box.label.replace(" (₹)", "")} of ${of}`} value={b[box.key] as string} placeholder={box.hint}
                      onChange={(e) => onChange(a.id, { ...b, [box.key]: e.target.value })} />
                  </label>
                ))}
                {a.asset_category === "Intangibles" && (form.kind === "impairment" || form.kind === "impairment_reversal") && (
                  <label className="block text-2xs text-ps-label">Is it goodwill?
                    <Select size="sm" aria-label={`Is ${of} goodwill?`} value={b.goodwill} onChange={(e) => onChange(a.id, { ...b, goodwill: e.target.value as YesNo })}>
                      <option value="">Choose</option><option value="no">No</option><option value="yes">Yes</option>
                    </Select>
                  </label>
                )}
              </div>
            )}
          </li>
        );
      })}
    </ul>
    </>
  );
}
