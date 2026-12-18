"use client";

// The GSTR-9 tab of the GST workspace, loaded when it is opened (POST-A-133).
import { useState, useEffect, useCallback, useContext } from "react";
import { TableSkeleton } from "@/components/ui/skeleton";
import FilingDemoWizard, { fetchFilingDemoCapabilities } from "@/components/FilingDemoWizard";
import GSTR9Working from "@/components/gst/GSTR9Working";
import Gstr9cWorking from "@/components/gst/Gstr9cWorking";
import { istToday } from "@/lib/dateMath";
import { GstReadOnly, apiFetch, rupees, STATUS_COLORS } from "@/components/gst/gstWorkspaceShared";
import { failureSentence } from "@/lib/api/failureSentence";
import { Button } from "@/components/ui/button";

// ── GSTR-9 ─────────────────────────────────────────────────────────────────

// FY strings the picker offers: from GST's first full year up to the last
// COMPLETED financial year — the one a GSTR-9 is actually due for (CGST Act
// §44: due 31 December following the FY; the due-date arithmetic itself lives
// in services/compliance_engine.py, not here).
function completedFinancialYears(): string[] {
  const now = istToday();
  const lastCompletedStart =
    now.getMonth() + 1 >= 4 ? now.getFullYear() - 1 : now.getFullYear() - 2;
  const out: string[] = [];
  for (let y = lastCompletedStart; y >= 2017; y--) {
    out.push(`${y}-${String((y + 1) % 100).padStart(2, "0")}`);
  }
  return out;
}

export default function GSTR9Tab({ clientId }: { clientId: string }) {
  const readOnly = useContext(GstReadOnly);
  const fyOptions = completedFinancialYears();
  const [fy, setFy] = useState(fyOptions[0]);
  const [draft, setDraft] = useState<Record<string, unknown> | null>(null);
  const [loading, setLoading] = useState(true);
  // Distinguishes "fetch failed" from "no GSTR-9 draft for this FY yet".
  const [loadError, setLoadError] = useState<string | null>(null);

  // The filing walk-through (services/filing_demo/gstr9). Offered only where
  // the server says the demo exists — the dead-control rule.
  const [demoFlows, setDemoFlows] = useState<string[]>([]);
  const [demo, setDemo] = useState<{ id: string } | null>(null);
  // Moving the draft along: draft, then validated, then approved, through the return store's own status door (the GSTR-9 is held
  // in the GSTR-1 store), which asks who may approve. Its refusal is shown in its own words.
  const [moving, setMoving] = useState(false);
  const [moveError, setMoveError] = useState("");

  async function moveTo(id: string, status: "validated" | "ca_approved") {
    if (moving) return;
    setMoving(true); setMoveError("");
    try {
      const r = await apiFetch(`/api/gst-workspace/gstr1/${id}/status`, {
        method: "PATCH", body: JSON.stringify({ status, ca_approved: true }),
      });
      if (!r.success) { setMoveError(r.error ?? "The draft's status was not changed."); return; }
      load();
    } catch (e) {
      setMoveError(failureSentence(e, "The draft's status was not changed.", "write"));
    } finally {
      setMoving(false);
    }
  }

  const load = useCallback(() => {
    setLoading(true);
    apiFetch(`/api/gst-workspace/gstr9?client_id=${clientId}&financial_year=${encodeURIComponent(fy)}`)
      .then((r) => {
        if (r.success) {
          setDraft((r.data as Record<string, unknown> | null) ?? null);
          setLoadError(null);
        } else {
          setDraft(null);
          setLoadError(r.error ?? "Couldn't load the GSTR-9 draft.");
        }
      })
      .catch(() => {
        setDraft(null);
        setLoadError("Couldn't load the GSTR-9 draft. Please try again.");
      })
      .finally(() => setLoading(false));
  }, [clientId, fy]);

  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    let cancelled = false;
    fetchFilingDemoCapabilities().then((c) => {
      if (!cancelled) setDemoFlows(c.enabled ? c.flows : []);
    });
    return () => { cancelled = true; };
  }, []);

  return (
    <div className="space-y-4">
      {demo && (
        <FilingDemoWizard
          flow="gstr9"
          clientId={clientId}
          refData={{ return_id: demo.id }}
          onClose={() => setDemo(null)}
        />
      )}
      <div className="flex justify-between items-center">
        <h3 className="font-medium">GSTR-9 Annual Return</h3>
        <select aria-label="Financial year of the GSTR-9" value={fy} onChange={(e) => setFy(e.target.value)}
          className="border rounded px-2 py-1.5 text-sm">
          {fyOptions.map((y) => (
            <option key={y} value={y}>FY {y}</option>
          ))}
        </select>
      </div>

      <div className="rounded border p-4 bg-state-attention-surface text-sm text-state-attention">
        <p className="font-medium">⚠ CA Review Required</p>
        <p className="mt-1">CGST Act §44 — the annual return is due 31 December following the
          financial year, and filing it closes the year&apos;s correction window early
          (§37(3)/§39(9): 30 November or the GSTR-9 filing date, whichever is earlier).</p>
      </div>

      {loading ? (
        <TableSkeleton cols={4} bare />
      ) : loadError ? (
        <div className="space-y-2">
          <p className="text-sm text-state-problem font-medium">{loadError}</p>
          <button onClick={load}
            className="text-xs px-3 py-1 border border-ps-border rounded hover:bg-ps-bg text-ps-body">
            Retry
          </button>
        </div>
      ) : !draft ? (
        <p className="text-sm text-ps-hint">
          No GSTR-9 draft for FY {fy} yet. Drafts are saved from the year&apos;s
          reviewed GSTR-1 and GSTR-3B returns.
        </p>
      ) : (
        <div className="space-y-3">
          <div className="flex items-center gap-3 text-sm">
            <span className="font-mono text-xs">{draft.gstin as string}</span>
            <span className={`text-xs px-2 py-0.5 rounded-full ${STATUS_COLORS[draft.status as string] ?? ""}`}>
              {draft.status as string}
            </span>
          </div>
          <div className="grid grid-cols-2 sm:grid-cols-5 gap-4 text-sm">
            {([
              ["Taxable value", draft.total_taxable_paise],
              ["IGST", draft.total_igst_paise],
              ["CGST", draft.total_cgst_paise],
              ["SGST", draft.total_sgst_paise],
              ["Total tax", draft.total_tax_paise],
            ] as [string, unknown][]).map(([label, paise]) => (
              <div key={label} className="rounded border p-3">
                <p className="text-xs text-ps-label">{label}</p>
                <p className="font-medium">{rupees((paise as number) ?? 0)}</p>
              </div>
            ))}
          </div>
          {!readOnly && (draft.status === "draft" || draft.status === "validated") && (
            <div className="flex flex-wrap items-center gap-2">
              {draft.status === "draft" && (
                <Button type="button" size="sm" variant="outline" disabled={moving} onClick={() => moveTo(draft.id as string, "validated")}>
                  Mark validated
                </Button>
              )}
              {draft.status === "validated" && (
                <Button type="button" size="sm" variant="outline" disabled={moving} onClick={() => moveTo(draft.id as string, "ca_approved")}>
                  Approve the annual return
                </Button>
              )}
              <span className="text-2xs text-ps-label">Approving is the CA&apos;s confirmation; it files nothing.</span>
              {moveError && <span role="alert" className="text-xs text-state-problem">{moveError}</span>}
            </div>
          )}
          {/* Only where the server says the walk-through exists AND a draft
              is loaded — the dead-control rule. */}
          {!readOnly && demoFlows.includes("gstr9") && (
            <button onClick={() => setDemo({ id: draft.id as string })}
              className="text-xs px-3 py-1.5 border border-state-attention-border rounded hover:bg-state-attention-hover text-state-attention">
              Walk through the portal (demo)
            </button>
          )}
        </div>
      )}

      {/* The consolidation itself (GST-10). Offered whether or not a draft has
          been saved: the point is to produce the figures, and until GST-10 the
          tab could only ever show a draft nothing created. */}
      {/* Keyed on the year, so a working (and the figures typed into it) built for one year is never shown, or saved, for another. */}
      <GSTR9Working clientId={clientId} financialYear={fy} canSave={!readOnly} onSaved={load} key={`g9-${fy}`} />

      {/* GSTR-9C — the audited-books reconciliation (GST-25), filed alongside
          GSTR-9 for the same year. Reads the consolidation above rather than
          a second, independent one. */}
      <Gstr9cWorking clientId={clientId} financialYear={fy} />
    </div>
  );
}

// ── Main Page ──────────────────────────────────────────────────────────────

// GSTR-9 was hidden during Closed Beta while GSTR9Tab was a static
// placeholder. It now loads the saved annual draft (GET /gst-workspace/gstr9)
// and offers the filing walk-through (services/filing_demo/gstr9), so it is
// back in TABS. There is still no gstr9 computation builder in
// apps/api/domain/gst — drafts are saved via POST /gst-workspace/gstr9, not
// derived here.
// `requires` is the permission a tab's own first read asks (POST-A-454): the GSTR-9 tab computes GSTR-9 and GSTR-9C on opening,
// through routes that ask `gst` `compute`, so a Reviewer was offered a tab that refused them on arrival.
