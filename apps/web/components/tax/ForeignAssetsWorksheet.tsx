"use client";

import { useCallback, useEffect, useState } from "react";
import { Plus, Trash2 } from "lucide-react";
import { getWorksheet, saveWorksheet, type ForeignAssetField, type ForeignAssetsResult, type ForeignAssetTable, type WorksheetChoices, type WorksheetResponse } from "@/lib/data/income-tax";
import { arrayOrEmpty, objectOrNull } from "@/lib/api/shape";
import { shiftFY } from "@/lib/dates/periods";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { actWords } from "@/lib/incomeTax/actWords";
import { paiseFromRupeeInput, rupeeInputFromPaise, unreadableBoxesSentence, type TypedBox } from "@/lib/money/rupeeInput";
import { Button } from "@/components/ui/button";
import { GapList } from "@/components/ui/callout";
import { DateInput } from "@/components/ui/date-input";
import { Field, Input, Select } from "@/components/ui/field";

interface AssetRow { key: string; table: string; values: Record<string, string> }

let _seq = 0;
const nextKey = () => { _seq += 1; return `a${Date.now().toString(36)}${_seq}`; };

function rowsFrom(payload: unknown): AssetRow[] {
  return arrayOrEmpty<Record<string, unknown>>(objectOrNull<{ rows?: unknown }>(payload)?.rows).map(o => ({
    key: typeof o.key === "string" ? o.key : nextKey(), table: typeof o.table === "string" ? o.table : "",
    // Money is held in paise and everything else is text, so the type of the stored value says which it is.
    values: Object.fromEntries(Object.entries(objectOrNull<Record<string, unknown>>(o.values) ?? {}).map(([k, v]) =>
      [k, typeof v === "number" ? rupeeInputFromPaise(v) : typeof v === "string" ? v : ""])),
  }));
}

/** Last year's row as a start for this one: what the asset is, without a figure or what was said of its income. */
function carriedForward(row: AssetRow, table: ForeignAssetTable | undefined): AssetRow {
  const asked = new Set(arrayOrEmpty<ForeignAssetField>(table?.fields).filter(f => f.kind !== "money").map(f => f.key));
  return { key: nextKey(), table: row.table, values: Object.fromEntries(Object.entries(row.values).filter(([k]) => asked.has(k) && !/^(Inc|NatureOf(Inc|Amount)$)/.test(k))) };
}

/**
 * Schedule FA: what a resident holds outside India (POST-C-103).
 *
 * THE TABLES AND THEIR BOXES ARE THE SERVER'S, read off the Department's schema, so this screen holds no list of its own. It keeps the register, shows what each row still
 * lacks, and gives each row back as the return takes it.
 */
export function ForeignAssetsWorksheet({ clientId, fy, useNewRegime }: { clientId: string; fy: string; useNewRegime: boolean }) {
  const say = actWords(fy);
  const [rows, setRows] = useState<AssetRow[]>([]);
  const [choices, setChoices] = useState<WorksheetChoices>({});
  const [adding, setAdding] = useState("");
  const [result, setResult] = useState<ForeignAssetsResult | null>(null);
  const [saved, setSaved] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [loadSeq, setLoadSeq] = useState(0);
  const dates = useDateProblems();

  const take = useCallback((r: WorksheetResponse<ForeignAssetsResult>) => {
    setLoadSeq(n => n + 1);
    setRows(rowsFrom(r.payload));
    setChoices(objectOrNull<WorksheetChoices>(r.choices) ?? {});
    setResult(objectOrNull<ForeignAssetsResult>(r.result));
    setSaved(Boolean(r.saved));
  }, []);

  useEffect(() => {
    if (!clientId || clientId === "_placeholder" || !fy) return;
    let cancelled = false;
    setErr(null); setNote(null);
    getWorksheet<ForeignAssetsResult>("foreign_assets", clientId, fy, useNewRegime)
      .then(r => { if (!cancelled) take(r); })
      .catch(e => { if (!cancelled) setErr(e instanceof Error ? e.message : "Could not read the register."); });
    return () => { cancelled = true; };
  }, [clientId, fy, useNewRegime, take]);

  const tables = arrayOrEmpty<ForeignAssetTable>(choices.tables);
  const countries = arrayOrEmpty<{ code: string; name: string }>(choices.countries);
  const tableOf = (key: string) => tables.find(t => t.key === key);
  const fieldsOf = (key: string) => arrayOrEmpty<ForeignAssetField>(tableOf(key)?.fields);
  const nameOf = (r: AssetRow) => r.values[tableOf(r.table)?.named_by ?? ""]?.trim() || `A new row of table ${tableOf(r.table)?.item ?? ""}`;
  const set = (key: string, box: string, value: string) => setRows(rs => rs.map(r => (r.key === key ? { ...r, values: { ...r.values, [box]: value } } : r)));

  async function save() {
    if (dates.first) { dates.refuseWith(setErr); return; }
    const money = rows.flatMap(r => fieldsOf(r.table).filter(f => f.kind === "money").map((f): TypedBox => [`${nameOf(r)}: ${f.label.toLowerCase()}`, r.values[f.key] ?? ""]));
    const unread = unreadableBoxesSentence(money);
    if (unread) { setErr(unread); return; }
    setErr(null); setNote(null);
    try {
      const r = await saveWorksheet<ForeignAssetsResult>("foreign_assets", clientId, fy, useNewRegime, {
        rows: rows.map(x => ({ key: x.key, table: x.table, values: Object.fromEntries(fieldsOf(x.table).map(f => {
          const typed = (x.values[f.key] ?? "").trim();
          return [f.key, typed === "" ? null : f.kind === "money" ? paiseFromRupeeInput(typed) : typed];
        })) })),
      });
      setResult(objectOrNull<ForeignAssetsResult>(r.result));
      setSaved(true);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Could not save the register.");
    }
  }

  async function bringOver() {
    const before = shiftFY(fy, -1);
    setErr(null); setNote(null);
    try {
      const last = rowsFrom((await getWorksheet<ForeignAssetsResult>("foreign_assets", clientId, before, useNewRegime)).payload);
      if (!last.length) { setNote(`Nothing is on the register for FY ${before}.`); return; }
      setLoadSeq(n => n + 1);
      setRows(last.map(r => carriedForward(r, tableOf(r.table))));
      setNote(`${last.length} brought over from FY ${before}, without any figure. Nothing is saved until you press Save.`);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Could not read last year's register.");
    }
  }

  return (
    <div className="space-y-3">
      <p className="text-2xs text-ps-label">
        {say("What a resident holds outside India: accounts, shares, insurance, property, trusts and signing powers (§139(1), Schedule FA). It is listed even where it earned nothing.")}
      </p>
      {rows.map(r => (
        <div key={r.key} className="border border-ps-border rounded-lg p-3 space-y-2">
          <div className="flex items-center justify-between gap-2">
            <p className="text-2xs font-semibold text-ps-body">{nameOf(r)} <span className="font-normal text-ps-hint">{tableOf(r.table)?.item}. {tableOf(r.table)?.title}</span></p>
            <button type="button" aria-label={`Remove ${nameOf(r)}`} onClick={() => setRows(rs => rs.filter(x => x.key !== r.key))} className="p-1 text-ps-hint hover:text-state-problem">
              <Trash2 size={14} />
            </button>
          </div>
          <div className="grid grid-cols-3 gap-2 max-sm:grid-cols-1">
            {fieldsOf(r.table).map(f => {
              const value = r.values[f.key] ?? "";
              return (
                <Field key={f.key} size="sm" label={f.kind === "money" ? `${f.label} (₹)` : f.label}>
                  {f.kind === "date" ? (
                    <DateInput key={`${loadSeq}:${r.key}:${f.key}`} aria-label={`${f.label}`} className="w-full text-xs px-2 py-1.5 border border-ps-border rounded-lg" value={value}
                      onChange={v => set(r.key, f.key, v)} onStateChange={dates.watch(`${r.key}-${f.key}`, f.label)} />
                  ) : f.kind === "choice" || f.kind === "country" ? (
                    <Select size="sm" value={value} onChange={e => set(r.key, f.key, e.target.value)}>
                      <option value="">Choose</option>
                      {f.kind === "country" ? countries.map(c => <option key={c.code} value={c.code}>{c.name}</option>)
                        : arrayOrEmpty<{ value: string; label: string }>(f.choices).map(c => <option key={c.value} value={c.value}>{c.label}</option>)}
                    </Select>
                  ) : (
                    <Input size="sm" inputMode={f.kind === "money" ? "decimal" : undefined} maxLength={f.max_length ?? undefined} value={value} onChange={e => set(r.key, f.key, e.target.value)} />
                  )}
                </Field>
              );
            })}
          </div>
        </div>
      ))}
      <div className="flex flex-wrap items-end gap-2">
        <Field label="Add" size="sm">
          <Select size="sm" value={adding} onChange={e => setAdding(e.target.value)}>
            <option value="">Choose what it is</option>
            {tables.map(t => <option key={t.key} value={t.key}>{t.item}. {t.title}</option>)}
          </Select>
        </Field>
        <Button variant="secondary" size="sm" type="button" disabled={!adding} onClick={() => { setRows(rs => [...rs, { key: nextKey(), table: adding, values: {} }]); setAdding(""); }}>
          <Plus size={12} /> Add a row
        </Button>
        {rows.length === 0 && <Button variant="secondary" size="sm" type="button" onClick={bringOver}>Bring over last year&apos;s list</Button>}
        <Button size="sm" type="button" onClick={save}>Save the register</Button>
        {saved && <span className="text-3xs text-ps-hint">Saved for FY {fy}</span>}
      </div>
      {err && <p role="alert" className="text-xs text-state-problem">{err}</p>}
      {note && <p className="text-xs text-ps-body">{note}</p>}
      {result && result.rows > 0 && (
        <div className="space-y-2">
          <GapList gaps={arrayOrEmpty<string>(result.gaps)} title="Still to fill in" />
          {arrayOrEmpty<ForeignAssetsResult["tables"][number]>(result.tables).map(t => (
            <details key={t.key} className="border border-ps-border rounded-lg px-3 py-2">
              <summary className="text-2xs font-semibold text-ps-body cursor-pointer">Table {t.item}, as the return takes it ({arrayOrEmpty(t.rows).length})</summary>
              {arrayOrEmpty<typeof t.rows[number]>(t.rows).map(x => (
                <dl key={x.key} className="grid grid-cols-2 gap-x-3 gap-y-1 border-t border-ps-border mt-2 pt-2 text-2xs max-sm:grid-cols-1">
                  {arrayOrEmpty<typeof x.boxes[number]>(x.boxes).map(b => (
                    <div key={b.key} className="flex justify-between gap-2"><dt className="text-ps-label">{b.label}</dt>
                      <dd className="text-right text-ps-body">{b.value === null ? "—" : b.kind === "money" && typeof b.value === "number" ? b.value.toLocaleString("en-IN") : b.value}</dd></div>
                  ))}
                </dl>
              ))}
            </details>
          ))}
          <GapList gaps={arrayOrEmpty<string>(result.caveats)} tone="note" />
        </div>
      )}
    </div>
  );
}

export default ForeignAssetsWorksheet;
