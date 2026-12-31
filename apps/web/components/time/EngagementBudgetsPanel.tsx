"use client";

import { todayIstISO } from "@/lib/dates/format";
import { useCallback, useEffect, useState } from "react";
import { api, type EngagementBudget } from "@/lib/api";
import { arrayOrEmpty, objectOrNull } from "@/lib/api/shape";
import { formatPaise } from "@/lib/money/format";
import { parseQuantity, rupeeInputFromPaise } from "@/lib/money/rupeeInput";
import { readRateInput } from "@/lib/time/rateInput";
import type { Client } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/field";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";

function hoursText(minutes: number): string {
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return m ? `${h}h ${m}m` : `${h}h`;
}

function pct(bps: number | null): string {
  return bps === null ? "" : ` (${Math.floor(bps / 100)}%)`;
}

type Typed = { hours: string; fee: string; alert: string };

const ENDED = ["Completed", "Closed", "Inactive"];

/** Each engagement's hour and fee budget and what of it is used (POST-B-325). The used figures, the shares, whether the alert level
 *  is reached and the sentence are the server's, worked out from the time entries on each read; the boxes set the budget. */
export function EngagementBudgetsPanel({ clients, canEdit }: { clients: Client[]; canEdit: boolean }) {
  const [rows, setRows] = useState<EngagementBudget[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [typed, setTyped] = useState<Record<string, Typed>>({});
  const [saving, setSaving] = useState<string | null>(null);
  const [rowError, setRowError] = useState<Record<string, string>>({});
  const clientName = new Map(clients.map((c) => [c.id, c.client_name]));

  const load = useCallback(async () => {
    try {
      const res = await api.engagements.budgets();
      const d = objectOrNull<{ budgets: EngagementBudget[] }>(res.data);
      if (!res.success || !d) { setError(res.error || "The budgets could not be read."); return; }
      const list = arrayOrEmpty<EngagementBudget>(d.budgets);
      setRows(list);
      setTyped(Object.fromEntries(list.map((b) => [b.engagement_id, {
        hours: b.budget_minutes === null ? "" : String(b.budget_minutes / 60),
        fee: b.budget_fee_paise === null ? "" : rupeeInputFromPaise(b.budget_fee_paise),
        alert: b.budget_alert_percent === null ? "" : String(b.budget_alert_percent),
      }])));
    } catch (e) {
      setError(e instanceof Error ? e.message : "The budgets could not be read.");
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  async function save(b: EngagementBudget) {
    const t = typed[b.engagement_id] ?? { hours: "", fee: "", alert: "" };
    const hours = t.hours.trim() === "" ? null : parseQuantity(t.hours);
    // The time screen's one amount reader: a blank is "no fee budget", never 0 (the rule its rate boxes follow).
    const feeRead = readRateInput(t.fee);
    const fee = feeRead.kind === "rate" ? feeRead.paise : null;
    const alert = t.alert.trim() === "" ? null : parseQuantity(t.alert);
    if ((t.hours.trim() && hours === null) || feeRead.kind === "invalid" || (t.alert.trim() && (alert === null || !Number.isInteger(alert)))) {
      setRowError((r) => ({ ...r, [b.engagement_id]: "Hours, the fee and the alert level must each be a number, or left empty for none." }));
      return;
    }
    setSaving(b.engagement_id);
    setRowError((r) => ({ ...r, [b.engagement_id]: "" }));
    try {
      const res = await api.engagements.setBudget(b.engagement_id, {
        budget_minutes: hours === null ? null : Math.round(hours * 60), budget_fee_paise: fee, budget_alert_percent: alert,
      });
      if (!res.success) { setRowError((r) => ({ ...r, [b.engagement_id]: res.error || "The budget was not saved." })); return; }
      await load();
    } catch (e) {
      setRowError((r) => ({ ...r, [b.engagement_id]: e instanceof Error ? e.message : "The budget was not saved." }));
    } finally {
      setSaving(null);
    }
  }

  /** Says the work has ended, or has started again (POST-A-162). An engagement that has ended adds no more dates to the client's calendar. */
  async function setEnded(b: EngagementBudget, ended: boolean) {
    if (saving) return;
    setSaving(b.engagement_id);
    setRowError((r) => ({ ...r, [b.engagement_id]: "" }));
    try {
      const res = await api.engagements.update(b.engagement_id, ended ? { status: "Completed", end_date: todayIstISO() } : { status: "Active" });
      if (!res.success) { setRowError((r) => ({ ...r, [b.engagement_id]: res.error || "That was not saved." })); return; }
      await load();
    } catch (e) {
      setRowError((r) => ({ ...r, [b.engagement_id]: e instanceof Error ? e.message : "That was not saved." }));
    } finally {
      setSaving(null);
    }
  }

  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="text-sm font-semibold">Billing engagement budgets: hours and fee, and the level that alerts</CardTitle>
      </CardHeader>
      <CardContent className="divide-y p-0">
        {error && <p role="alert" className="px-5 py-4 text-sm text-state-problem">{error}</p>}
        {!rows && !error && <div className="px-5 py-4"><LoadingRegion label="Loading the budgets"><SkeletonText lines={3} /></LoadingRegion></div>}
        {rows && rows.length === 0 && (
          <p className="px-5 py-4 text-sm text-ps-hint">An engagement appears here once it is created on the client&apos;s Engagements; its budget is set here.</p>
        )}
        {rows?.map((b) => {
          const t = typed[b.engagement_id] ?? { hours: "", fee: "", alert: "" };
          const set = (k: keyof Typed) => (e: React.ChangeEvent<HTMLInputElement>) =>
            setTyped((all) => ({ ...all, [b.engagement_id]: { ...t, [k]: e.target.value } }));
          return (
            <div key={b.engagement_id} className="space-y-2 px-5 py-3">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div className="min-w-[10rem] flex-1">
                  <p className="text-sm text-ps-ink">{b.service_type ?? "Engagement"}</p>
                  <p className="text-2xs text-ps-hint">{clientName.get(b.client_id ?? "") ?? "Unknown client"} · {b.status ?? ""}</p>
                </div>
                {(b.over_budget || b.alert_reached) && (
                  <span className={`rounded-full px-2 py-0.5 text-2xs font-medium ${b.over_budget ? "bg-state-problem-surface text-state-problem" : "bg-state-attention-surface text-state-attention"}`}>
                    {b.over_budget ? "Over budget" : "Nearing budget"}
                  </span>
                )}
              </div>
              <p className="text-xs text-ps-body">
                Hours used: {hoursText(b.used_minutes)}{b.budget_minutes !== null ? ` of ${hoursText(b.budget_minutes)}${pct(b.hours_used_bps)}` : ""}
                {" · "}Fee used: {formatPaise(b.used_fee_paise)}{b.budget_fee_paise !== null ? ` of ${formatPaise(b.budget_fee_paise)}${pct(b.fee_used_bps)}` : ""}
              </p>
              <p className="text-2xs text-ps-label">{b.sentence}</p>
              {canEdit && (
                <div className="flex flex-wrap items-end gap-2 text-xs">
                  <label className="flex flex-col gap-1 text-ps-label">Budget hours
                    <Input inputMode="decimal" value={t.hours} onChange={set("hours")} size="sm" className="w-24 text-right px-2 py-1" />
                  </label>
                  <label className="flex flex-col gap-1 text-ps-label">Budget fee (₹)
                    <Input inputMode="decimal" value={t.fee} onChange={set("fee")} size="sm" className="w-32 text-right px-2 py-1" />
                  </label>
                  <label className="flex flex-col gap-1 text-ps-label">Alert at (%)
                    <Input inputMode="numeric" value={t.alert} onChange={set("alert")} size="sm" className="w-20 text-right px-2 py-1" />
                  </label>
                  <Button variant="plain" size="none" disabled={saving === b.engagement_id} onClick={() => save(b)}
                    className="rounded-lg border border-brand-light bg-white px-3 py-1.5 font-medium text-brand hover:bg-brand-surface disabled:opacity-50">
                    {saving === b.engagement_id ? "Saving…" : "Save"}
                  </Button>
                  <Button variant="plain" size="none" disabled={saving !== null} onClick={() => setEnded(b, !ENDED.includes(b.status ?? ""))}
                    className="px-1 py-1.5 text-ps-label underline disabled:opacity-50">
                    {ENDED.includes(b.status ?? "") ? "The work has started again" : "The work has ended"}
                  </Button>
                </div>
              )}
              {rowError[b.engagement_id] && <p role="alert" className="text-xs text-state-problem">{rowError[b.engagement_id]}</p>}
            </div>
          );
        })}
      </CardContent>
    </Card>
  );
}
