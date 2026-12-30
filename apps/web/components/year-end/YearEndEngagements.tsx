"use client";

import { useEffect, useState, useCallback } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { Plus, Loader2, Calendar, ChevronRight, FileCode } from "lucide-react";
import { getSupabaseClient } from "@/lib/supabase/client";
import { useClientNav } from "@/lib/workspace/ClientNavContext";
import { ListSkeleton } from "@/components/ui/skeleton";
import { HowThisScreenWorks } from "@/components/help/HelpProvider";
import { useClientEntityType, offerWhenKnown } from "@/lib/clients/useClientEntityType";
import { isCompaniesActCompany, usesScheduleIII } from "@/lib/entityObligations";
import { financialYearChoicesAround } from "@/lib/dates/periods";
import { YearPicker } from "@/components/ui/year-picker";
import { formatDate } from "@/lib/services/formatting";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/states";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { doingOf, fetchBounded, jsonPlain, type UntypedJson } from "@/lib/api/failureSentence";
import { errorMessage } from "@/lib/api";
import { openedAt } from "@/lib/accounting/sourceDocument";
import { explainMfaRefusal } from "@/lib/auth/mfaRefusal";
import { usePermissions } from "@/lib/auth/AuthContext";
import { GratuityNotice } from "@/components/year-end/GratuityNotice";
import type { Body } from "@/lib/api/contract";

const BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

// FROM THE CLOCK, NOT A LITERAL. This list ended at a year that is now in the
// past, so the current financial year could not be selected at all — broken on
// 1 April with nothing saying so. `financialYearChoicesAround` is the one
// helper (lib/dates/periods.ts); see
// scripts/a-financial-year-choice-comes-from-the-clock.test.ts.
const FY_OPTIONS = financialYearChoicesAround(null);

// The stages of an engagement a ledger row's drill-through may open from here (POST-A-096). The ledger names a year-end adjustment
// by its own id and not by its engagement, so the row's link lands on this list, which asks the server whose adjustment it is and
// goes on to that engagement's stage. Only an adjustment is a document the ledger names, so it is the only one.
const TABS = [{ id: "adjustments" }] as const;

const STATUS_BADGE: Record<string, string> = {
  draft:     "bg-ps-muted text-ps-label",
  in_review: "bg-state-attention-surface text-state-attention",
  approved:  "bg-state-ready-surface text-state-ready",
  locked:    "bg-state-done-surface text-state-done",
};

interface Engagement {
  id: string;
  financial_year: string;
  status: string;
  engagement_name: string | null;
  created_at: string;
}

async function apiFetch(path: string, opts?: RequestInit) {
  const { supabase } = await import("@/lib/supabase/client");
  const { data: { session } } = await supabase.auth.getSession();
  const token = session?.access_token;
  const doing = doingOf(opts?.method);
  const res = await fetchBounded(`${BASE}${path}`, {
    ...opts,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(opts?.headers ?? {}),
    },
  }, doing);
  // A failed status is read by lib/api's `errorMessage`, the one reader of a refusal: FastAPI's `{detail}` carries no `error`, so the
  // server's sentence was lost and the screen said its own fallback or nothing (POST-A-650).
  if (!res.ok) return { success: false, data: null, error: await errorMessage(res) };
  return jsonPlain<UntypedJson>(res, doing);
}

export default function YearEndPage() {
  const router = useRouter();
  // NOT useParams(): under `output: export` plus Cloudflare's
  // rewrite-to-_placeholder hosting, the App Router's params stay anchored to
  // the build-time "_placeholder" segment, so useParams().id never resolves to
  // a real client (see lib/workspace/ClientNavContext.tsx). useClientNav reads
  // the id out of window.location, which is always the real browser URL.
  const { clientId } = useClientNav();
  const entity = useClientEntityType(clientId);
  const offerXbrl = offerWhenKnown(entity, isCompaniesActCompany);

  const [engagements, setEngagements] = useState<Engagement[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [showCreate, setShowCreate] = useState(false);
  const [selectedFY, setSelectedFY] = useState(FY_OPTIONS[0]);
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);
  // A new engagement is a write its route asks year_end write for; inside Reports (ReadOnlyView) it is not offered.
  const mayCreate = usePermissions().can("year_end", "write");

  const load = useCallback(async () => {
    // Never query the static-export placeholder id. clientId is "" only in the
    // build-time render, where no effect runs at all — so if we get here
    // without one, nothing is coming and the skeleton must come down. Leaving
    // `loading` true here is what put three permanent skeleton rows on this
    // screen in production.
    if (!clientId || clientId === "_placeholder") { setLoading(false); return; }
    setLoading(true);
    setError(null);
    try {
      // Plain filtered select (year_end_engagements, RLS-scoped to the firm) —
      // no server-side computation, so read directly instead of round-tripping
      // through the FastAPI backend (which cold-starts on its hosting tier).
      // Mirrors routers/year_end.py::list_engagements: same table, same
      // client_id filter, same created_at-desc ordering.
      const supabase = getSupabaseClient();
      const { data, error: sbError } = await supabase
        .from("year_end_engagements")
        .select("*")
        .eq("client_id", clientId)
        .order("created_at", { ascending: false });
      if (sbError) throw sbError;
      setEngagements((data as Engagement[]) ?? []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load");
    } finally {
      setLoading(false);
    }
  }, [clientId]);

  useEffect(() => { load(); }, [load]);

  // POST-A-096: `?tab=adjustments&doc=<adjustment id>` from a ledger row. The engagement is asked of the server (the row carries only
  // the adjustment's id), and the stage is opened with the adjustment ringed. A refusal is said in its own words and the list stays.
  const [opening, setOpening] = useState<{ doc: string; problem: string | null } | null>(null);
  useEffect(() => {
    if (!clientId || clientId === "_placeholder") return;
    const { tab: t, doc } = openedAt(window.location.search);
    if (!t || !doc || !TABS.some((x) => x.id === t)) return;
    let live = true;
    setOpening({ doc, problem: null });
    apiFetch(`/api/year-end/adjustments/${encodeURIComponent(doc)}/engagement?client_id=${encodeURIComponent(clientId)}`)
      .then((res) => {
        if (!live) return;
        const engagementId = res?.success ? res.data?.engagement_id : null;
        // A refusal arrives as FastAPI's `{detail: "<sentence>"}` with an error status: the server's own words are shown when it gave some.
        const said = typeof res?.error === "string" ? res.error : typeof res?.detail === "string" ? explainMfaRefusal(res.detail) : null;
        if (!engagementId) throw new Error(said ?? "The adjustment the ledger named could not be found for this client.");
        // REPLACE, not push: this list is only a hop, and a pushed hop would answer Back by going forward again, so the CA could never
        // return to the ledger row they came from.
        router.replace(`/clients/${clientId}/year-end/${engagementId}?tab=${t}&doc=${encodeURIComponent(doc)}`);
      })
      .catch((err) => {
        if (live) setOpening({ doc, problem: err instanceof Error ? err.message : "The adjustment the ledger named could not be opened." });
      });
    return () => { live = false; };
  }, [clientId, router]);

  async function handleCreate() {
    setCreating(true);
    setCreateError(null);
    try {
      const res = await apiFetch("/api/year-end/engagements", {
        method: "POST",
        body: JSON.stringify({ client_id: clientId, financial_year: selectedFY } satisfies Body<"POST /api/year-end/engagements">),
      });
      if (!res.success) throw new Error(res.error ?? "Failed to create");
      setShowCreate(false);
      router.push(`/clients/${clientId}/year-end/${res.data.id}`);
    } catch (err) {
      setCreateError(err instanceof Error ? err.message : "Failed to create");
    } finally {
      setCreating(false);
    }
  }

  return (
    <div className="p-4 sm:p-6 max-w-3xl mx-auto space-y-4">
      {opening && (
        opening.problem
          ? <p role="alert" className="text-xs text-state-problem">{opening.problem}</p>
          : <p role="status" className="text-xs text-ps-label">Opening the adjustment the ledger named…</p>
      )}
      <GratuityNotice clientId={clientId} />
      <div className="flex items-center justify-between">
        <div>
          <div className="flex flex-wrap items-baseline gap-x-3">
            <h2 className="text-sm font-semibold text-ps-ink">Year-End Engagements</h2>
            <HowThisScreenWorks />
          </div>
          {/* Year End is for every client — a proprietorship or a firm still
              closes its books and still needs a balance sheet and a P&L, for
              the ITR and for a §44AB tax audit. What is NOT universal is the
              FORM: Schedule III (Companies Act 2013 §129) prescribes it for
              companies only, so the label is claimed only where it binds.
              lib/entityObligations.ts carries the rule. */}
          <p className="text-xs text-ps-hint mt-0.5">
            {usesScheduleIII(entity.entityType) ? "Schedule III financial statements" : "Financial statements"}, notes, and audit pack
          </p>
        </div>
        <div className="flex items-center gap-2">
          {/* AOC-4 XBRL is a filing to the MCA under §137 read with the
              Companies (Filing of Documents and Forms in XBRL) Rules 2015 —
              a company filing. Absent, not disabled, for anyone else. */}
          {offerXbrl && (
            <Link
              href={`/clients/${clientId}/year-end/xbrl`}
              className="flex items-center gap-1.5 text-xs bg-white border border-ps-border text-ps-body px-3 py-1.5 rounded-lg hover:bg-ps-bg"
            >
              <FileCode size={12} /> XBRL Filing
            </Link>
          )}
          {mayCreate && (
          <button
            onClick={() => setShowCreate(true)}
            className="flex items-center gap-1.5 text-xs bg-gold text-brand-dark px-3 py-1.5 rounded-lg hover:bg-gold-hover"
          >
            <Plus size={12} /> New Engagement
          </button>
          )}
        </div>
      </div>

      {showCreate && mayCreate && (
        <div className="bg-white border border-ps-border rounded-xl p-5 space-y-3 shadow-sm">
          <p className="text-xs font-semibold text-ps-body">New Year-End Engagement</p>
          <div>
            <label className="text-xs text-ps-label mb-1 block">Financial Year</label>
            <YearPicker value={selectedFY} onChange={setSelectedFY} size="sm" />
          </div>
          {createError && <p className="text-xs text-state-problem">{createError}</p>}
          <div className="flex gap-2 justify-end">
            <button onClick={() => setShowCreate(false)} className="text-xs px-3 py-1.5 border border-ps-border rounded hover:bg-ps-bg">
              Cancel
            </button>
            <Button variant="plain" size="none" spinner={false}
              onClick={handleCreate}
              disabled={creating}
              className="text-xs px-3 py-1.5 bg-gold text-brand-dark rounded hover:bg-gold-hover disabled:opacity-50 flex items-center gap-1"
            >
              {creating && <Loader2 size={10} className="animate-spin" />}
              Create
            </Button>
          </div>
        </div>
      )}

      {loading ? (
        <ListSkeleton rows={3} />
      ) : error ? (
        <div className="bg-state-problem-surface border border-state-problem-border rounded-xl px-4 py-4 text-sm text-state-problem">
          {error} <button onClick={load} className="ml-2 underline text-xs">Retry</button>
        </div>
      ) : engagements.length === 0 ? (
        <div className="bg-white rounded-xl border border-ps-border shadow-sm">
          <EmptyState
            icon={<Calendar size={28} />}
            title="No year-end engagements yet"
            description="An engagement is one financial year's close: adjustments, Schedule III notes, financial statements and the export pack."
            action={
              <EmptyStateActions>
                <EmptyStateAction requires={["year_end", "write"]} icon={<Plus size={14} />} label="New Engagement"
                  onClick={() => setShowCreate(true)} />
              </EmptyStateActions>
            }
          />
        </div>
      ) : (
        <div className="space-y-2">
          {engagements.map((eng) => (
            <Link href={`/clients/${clientId}/year-end/${eng.id}`}
              key={eng.id}
              className="w-full bg-white rounded-xl border border-ps-border px-4 py-3 flex items-center gap-3 hover:bg-ps-bg text-left">
              <Calendar size={16} className="text-brand flex-shrink-0" />
              <div className="flex-1 min-w-0">
                <p className="text-xs font-semibold text-ps-ink">
                  {eng.engagement_name ?? `FY ${eng.financial_year}`}
                </p>
                <p className="text-3xs text-ps-hint">
                  Created {formatDate(eng.created_at)}
                </p>
              </div>
              <span className={`text-3xs font-medium px-2 py-0.5 rounded-full capitalize ${STATUS_BADGE[eng.status] ?? "bg-ps-muted text-ps-label"}`}>
                {eng.status.replace("_", " ")}
              </span>
              <ChevronRight size={14} className="text-ps-disabled flex-shrink-0" />
            </Link>
          ))}
        </div>
      )}
    </div>
  );
}
