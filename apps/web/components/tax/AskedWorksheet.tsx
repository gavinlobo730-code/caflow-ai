"use client";

import { useCallback, useEffect, useState } from "react";
import { arrayOrEmpty, objectOrNull } from "@/lib/api/shape";
import { getWorksheet, saveWorksheet, type AskedBox, type AskedBoxGroup, type AskedResult, type WorksheetResponse } from "@/lib/data/income-tax";
import { formatPaise } from "@/lib/money/format";
import { paiseFromRupeeInput, rupeeInputFromPaise } from "@/lib/money/rupeeInput";
import { Button } from "@/components/ui/button";
import { Callout, GapList } from "@/components/ui/callout";
import { Input, Select } from "@/components/ui/field";

type Boxes = Record<string, string>;

/** A saved payload into the text each box shows. `income.marketing` is the key `marketing` inside `income`. */
function textOf(payload: Record<string, unknown>, box: AskedBox): string {
  const [outer, inner] = box.key.split(".");
  const v = inner ? objectOrNull<Record<string, unknown>>(payload[outer])?.[inner] : payload[outer];
  if (typeof v === "boolean") return v ? "yes" : "no";
  if (typeof v === "number") return v === 0 && !box.asked_only ? "" : rupeeInputFromPaise(v);
  return typeof v === "string" ? v : "";
}

/** The boxes into the payload the server validates, or the first one that is not an amount. A box left empty is not sent, so the server's own default stands. */
function payloadOf(groups: AskedBoxGroup[], boxes: Boxes): { payload: Record<string, unknown>; error?: string } {
  const payload: Record<string, unknown> = {};
  for (const box of groups.flatMap(g => g.boxes)) {
    const text = (boxes[box.key] ?? "").trim();
    if (!text) continue;
    let value: unknown = text;
    if (box.kind === "yes_no") value = text === "yes";
    if (box.kind === "amount") {
      value = paiseFromRupeeInput(text);
      if (value === null) return { payload, error: `${box.label}: this is not an amount.` };
    }
    const [outer, inner] = box.key.split(".");
    if (inner) payload[outer] = { ...(payload[outer] as Record<string, unknown> | undefined), [inner]: value };
    else payload[outer] = value;
  }
  return { payload };
}

/**
 * A worksheet whose boxes, words and answer are all the server's (POST-C-104): a charitable trust's income, and a co-operative society's section 80P.
 *
 * Both turn on facts the books do not hold, and the two Acts ask for different ones, so the list of boxes comes with the year. A fact the figure needs and
 * nobody gave comes back as a question, and until it is answered there is no figure to use. Prepare-only: "Use" fills the computation's own boxes and nothing else.
 */
export function AskedWorksheet({ kind, clientId, fy, useNewRegime, intro, onUse }: {
  kind: "trust_income" | "section_80p"; clientId: string; fy: string; useNewRegime: boolean; intro: string;
  onUse: (figures: Record<string, number>) => void;
}) {
  const [groups, setGroups] = useState<AskedBoxGroup[]>([]);
  const [purposes, setPurposes] = useState<{ key: string; label: string }[]>([]);
  const [boxes, setBoxes] = useState<Boxes>({});
  const [result, setResult] = useState<AskedResult | null>(null);
  const [open, setOpen] = useState<Record<string, boolean>>({});
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const take = useCallback((r: WorksheetResponse<AskedResult>) => {
    const asked = arrayOrEmpty<AskedBoxGroup>(r.choices?.groups).map(g => ({ ...g, boxes: arrayOrEmpty<AskedBox>(g.boxes) }));
    const payload = objectOrNull<Record<string, unknown>>(r.payload) ?? {};
    setGroups(asked);
    setPurposes(arrayOrEmpty<{ key: string; label: string }>(r.choices?.purposes));
    setBoxes(Object.fromEntries(asked.flatMap(g => g.boxes).map(b => [b.key, textOf(payload, b)])));
    setResult(objectOrNull<AskedResult>(r.result));
    setSaved(Boolean(r.saved));
  }, []);

  useEffect(() => {
    if (!clientId || clientId === "_placeholder" || !fy) return;
    let cancelled = false;
    setErr(null);
    getWorksheet<AskedResult>(kind, clientId, fy, useNewRegime)
      .then(r => { if (!cancelled) take(r); })
      .catch(e => { if (!cancelled) setErr(e instanceof Error ? e.message : "Could not read the worksheet."); });
    return () => { cancelled = true; };
  }, [kind, clientId, fy, useNewRegime, take]);

  async function workOut() {
    const built = payloadOf(groups, boxes);
    if (built.error) { setErr(built.error); return; }
    setBusy(true); setErr(null);
    try {
      const r = await saveWorksheet<AskedResult>(kind, clientId, fy, useNewRegime, built.payload);
      setResult(objectOrNull<AskedResult>(r.result));
      setSaved(true);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Could not save the worksheet.");
    } finally {
      setBusy(false);
    }
  }

  const questions = arrayOrEmpty<AskedResult["questions"][number]>(result?.questions);
  const asked = new Set(questions.map(q => q.key));
  const answers = arrayOrEmpty<AskedResult["answers"][number]>(result?.answers);
  const lines = arrayOrEmpty<AskedResult["lines"][number]>(result?.lines);
  const titles = Object.entries(objectOrNull<Record<string, string>>(result?.titles) ?? {});
  const drawn = (b: AskedBox) => !b.asked_only || asked.has(b.key) || Boolean((boxes[b.key] ?? "").trim());
  const set = (key: string, text: string) => setBoxes(b => ({ ...b, [key]: text }));

  return (
    <div className="space-y-3">
      <p className="text-2xs text-ps-label">{intro}</p>
      {groups.map(g => {
        const filled = g.boxes.some(b => (boxes[b.key] ?? "").trim());
        const shown = !g.folded || filled || open[g.title];
        return (
          <fieldset key={g.title} className="border border-ps-border rounded-lg p-3">
            <legend className="text-2xs font-semibold text-ps-body px-1">{g.title}</legend>
            {!shown ? (
              <Button variant="ghost" size="sm" type="button" onClick={() => setOpen(o => ({ ...o, [g.title]: true }))}>Enter these</Button>
            ) : (
              <div className="grid grid-cols-3 gap-3 max-lg:grid-cols-2 max-sm:grid-cols-1">
                {g.boxes.filter(drawn).map(b => (
                  <div key={b.key} className="flex flex-col justify-end">
                    <label className="text-3xs text-ps-label mb-1 block" htmlFor={`${kind}-${b.key}`}>{b.label}{b.kind === "amount" ? " (₹)" : ""}</label>
                    {b.kind === "amount" ? (
                      <Input id={`${kind}-${b.key}`} size="sm" inputMode="decimal" value={boxes[b.key] ?? ""} onChange={e => set(b.key, e.target.value)} />
                    ) : (
                      <Select id={`${kind}-${b.key}`} size="sm" value={boxes[b.key] ?? ""} onChange={e => set(b.key, e.target.value)}>
                        {b.kind === "purpose"
                          ? purposes.map(p => <option key={p.key} value={p.key}>{p.label}</option>)
                          : <><option value="">Not answered</option><option value="yes">Yes</option><option value="no">No</option></>}
                      </Select>
                    )}
                    {b.note && <p className="text-3xs text-ps-hint mt-0.5">{b.note}</p>}
                  </div>
                ))}
              </div>
            )}
          </fieldset>
        );
      })}
      {err && <Callout tone="problem">{err}</Callout>}
      <Button variant="secondary" size="sm" type="button" onClick={() => workOut()} disabled={busy || groups.length === 0}>
        {busy ? "Working it out" : saved ? "Work out again and save" : "Work out and save"}
      </Button>
      <GapList gaps={questions.map(q => q.text)} title="Answer these before there is a figure" />
      {titles.map(([group, title]) => {
        const of = lines.filter(l => l.group === group);
        return of.length === 0 ? null : (
          <div key={group} className="bg-ps-bg rounded-lg p-3 space-y-1.5">
            <p className="text-2xs font-semibold text-ps-body">{title}</p>
            {of.map((l, i) => (
              <div key={i} className="flex justify-between gap-3 text-xs">
                <span>
                  {l.label}
                  {typeof l.income_paise === "number" && <span className="text-ps-label"> · income {formatPaise(l.income_paise)}</span>}
                  <span className="block text-3xs text-ps-hint">{[l.where, l.note].filter(Boolean).join(" · ")}</span>
                </span>
                <span className="font-mono whitespace-nowrap">{formatPaise(l.amount_paise)}</span>
              </div>
            ))}
          </div>
        );
      })}
      {answers.length > 0 && result?.figures && (
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-ps-border pt-2">
          <div className="space-y-0.5">
            {answers.map(a => <p key={a.key} className="text-xs font-semibold">{a.label}: {formatPaise(a.amount_paise)}</p>)}
          </div>
          <Button variant="secondary" size="sm" type="button" onClick={() => onUse(result.figures ?? {})}>Use this in the computation</Button>
        </div>
      )}
      <GapList gaps={arrayOrEmpty<string>(result?.notes)} tone="note" />
    </div>
  );
}
