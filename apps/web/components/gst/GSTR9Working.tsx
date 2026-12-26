"use client";

/**
 * The annual return, consolidated from the year's own returns (GST-10).
 *
 * WHAT WAS MISSING
 *   The GSTR-9 tab loaded a saved draft and nothing produced one. CGST Act
 *   s.44 with Rule 80(1) makes the annual return a consolidation of the
 *   financial year's GSTR-1 and GSTR-3B — the portal opens FORM GSTR-9 once
 *   every one of them is furnished and auto-populates it from them — so the
 *   figures were all there and nothing added them up.
 *
 * THIS SCREEN DECIDES NOTHING (CLAUDE.md). Which figure belongs on which row,
 * which rows cannot be derived and why, and every sentence below the tables are
 * `domain/gst/gstr9_builder.py`'s answers. Nothing is filed and nothing is
 * saved: this is a working for a CA to check the portal's own auto-population
 * against.
 */
import { useCallback, useState } from "react";
import { AlertTriangle, Check, Calculator } from "lucide-react";
import { api, type GSTR9Figures, type GSTR9Working as Working } from "@/lib/api";
import { GSTR9AnnualFigures } from "@/components/gst/GSTR9AnnualFigures";
import { Callout, GapList } from "@/components/ui/callout";
import { objectWithLists } from "@/lib/api/shape";
import { Button } from "@/components/ui/button";
import { failureSentence } from "@/lib/api/failureSentence";

const TABLE_TITLES: Record<string, string> = {
  "4": "Table 4 — supplies on which tax is payable",
  "5": "Table 5 — supplies on which tax is not payable",
  "6": "Table 6 — input tax credit availed",
  "7": "Table 7 — input tax credit reversed and ineligible",
  "8": "Table 8 — other input tax credit information",
  "9": "Table 9 — tax paid as declared in the year's returns",
  "10": "Tables 10 to 13 — this year's transactions declared in the next year's returns",
  "14": "Table 14 — differential tax on Tables 10 and 11",
  "19": "Table 19 — late fee payable and paid",
};

function money(paise: number): string {
  return (paise / 100).toLocaleString("en-IN", {
    minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

export default function GSTR9Working({
  clientId, financialYear, gstin, canSave = false, onSaved,
}: {
  clientId: string; financialYear: string;
  /** The registration the tab chose (POST-A-756); absent means the server's main registration. */
  gstin?: string;
  /** Offer "Save as the year's draft" (the person may compute GST, and the workspace is not read-only). */
  canSave?: boolean;
  /** Called once the server has saved the draft, so the tab reads it back. */
  onSaved?: () => void;
}) {
  const [working, setWorking] = useState<Working | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState("");
  // The annual figures' boxes differ from the figures this working was built with: the save waits for "Work the year with these
  // figures", so the draft saved is always the working on screen.
  const [figuresDirty, setFiguresDirty] = useState(false);
  const [saved, setSaved] = useState(false);

  // The server builds the draft itself from the year's returns. Where the CA typed the working's annual figures (POST-A-630) they
  // are sent, so the draft is the working on screen; otherwise the server keeps the draft's own, which the working was built with.
  async function saveDraft() {
    if (saving) return;
    setSaving(true); setSaveError(""); setSaved(false);
    try {
      const typed = working?.figures_from === "sent" ? working.figures ?? {} : undefined;
      const r = await api.gstr9Draft.save(clientId, financialYear, typed, gstin);
      if (!r.success) { setSaveError(r.error ?? "The draft was not saved."); return; }
      setSaved(true);
      onSaved?.();
    } catch (e) {
      setSaveError(failureSentence(e, "The draft was not saved.", "write"));
    } finally {
      setSaving(false);
    }
  }

  // The button reads the year's working, with the draft's own annual figures if it holds any (POST-A-630), so a figure typed once
  // is there on the next visit; "Work the year with these figures" sends the typed ones.
  const run = useCallback(async (figures?: GSTR9Figures) => {
    setBusy(true);
    setError("");
    try {
      const r = figures
        ? await api.gstr9WithFigures.working(clientId, financialYear, figures, gstin)
        : await api.gstr9.compute(clientId, financialYear, gstin);
      if (!r.success || !r.data) throw new Error(r.error ?? "Couldn't consolidate the year.");
      setWorking(objectWithLists<Working>(r.data, "hsn", "figure_rows"));
    } catch (e) {
      setWorking(null);
      setError(e instanceof Error ? e.message : "Couldn't consolidate the year.");
    } finally {
      setBusy(false);
    }
  }, [clientId, financialYear, gstin]);
  // The button's: the year's working with the figures the draft holds, if any.
  const compute = useCallback(() => run(), [run]);

  return (
    <div className="space-y-4 border-t border-ps-border pt-4">
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div>
          <h4 className="text-sm font-semibold text-ps-ink">
            Consolidate FY {financialYear} from the year&apos;s returns
          </h4>
          <p className="text-2xs text-ps-label mt-1 max-w-2xl">
            CGST Act s.44 with Rule 80(1): the annual return consolidates this
            year&apos;s GSTR-1 and GSTR-3B. This adds them up and says which rows
            it could not derive. Nothing is filed; once every month is furnished,
            the year&apos;s working can be saved as its draft.
          </p>
        </div>
        <Button variant="plain" size="none" onClick={compute} disabled={busy}
          className="px-3 py-1.5 text-xs bg-gold text-brand-dark rounded-lg hover:bg-gold-hover disabled:opacity-50 flex items-center gap-1.5">
          <Calculator size={13} /> {busy ? "Consolidating…" : "Compute from filed returns"}
        </Button>
      </div>

      {error && <Callout tone="problem">{error}</Callout>}

      {working && (
        <>
          {working.is_complete ? (
            <div className="bg-state-ready-surface border border-state-ready-border rounded-lg px-3 py-2 text-xs text-state-ready flex gap-2">
              <Check size={13} className="shrink-0 mt-0.5" />
              <span>
                Every month of FY {working.financial_year} has a filed GSTR-1 and
                GSTR-3B, which is the condition the portal opens FORM GSTR-9 on.
              </span>
            </div>
          ) : null}
          {working.is_complete && canSave ? (
            <div className="flex flex-wrap items-center gap-3">
              {/* Held while the year is being worked again, so the draft saved is the working the screen will show. */}
              <Button type="button" size="sm" onClick={() => saveDraft()} disabled={saving || busy || figuresDirty}>
                {saving ? "Saving…" : "Save as the year's draft"}
              </Button>
              <span className="text-2xs text-ps-label">The server builds the draft again from the year&apos;s returns; nothing is filed.</span>
              {figuresDirty && (
                <span className="text-2xs text-state-attention">
                  The figures typed below are not yet in this working: press &ldquo;Work the year with these figures&rdquo; before saving.
                </span>
              )}
              {saved && <span role="status" className="text-xs text-state-ready">Saved as the draft for FY {financialYear}.</span>}
              {saveError && <span role="alert" className="text-xs text-state-problem">{saveError}</span>}
            </div>
          ) : null}
          {working.is_complete ? null : (
            <div className="bg-state-attention-surface border border-state-attention-border rounded-lg px-3 py-2 text-xs text-state-attention flex gap-2">
              <AlertTriangle size={13} className="shrink-0 mt-0.5" />
              <span>
                This is a consolidation of <strong>part</strong> of the year — not
                every monthly return is filed. The rows below are short by
                whatever the outstanding months carry.
              </span>
            </div>
          )}

          {working.figure_rows && working.figure_rows.length > 0 && (
            <GSTR9AnnualFigures rows={working.figure_rows} figures={working.figures ?? {}} from={working.figures_from ?? "none"}
                                busy={busy} onWork={(f) => run(f)} onDirtyChange={setFiguresDirty} />
          )}

          {/* WHAT COULD NOT BE DERIVED, verbatim. A nil on an annual return is
              a positive declaration that nothing was owed, so a row the server
              could not derive must never read as one. */}
          <GapList gaps={working.gaps} tone="withheld"
                   title="What this working does not answer" />

          {Object.entries(TABLE_TITLES).map(([key, title]) => {
            const rows = working.tables[key] ?? [];
            if (rows.length === 0) return null;
            return (
              <div key={key} className="space-y-1">
                <p className="text-xs font-semibold text-ps-body">{title}</p>
                <div className="overflow-x-auto">
                  <table className="w-full text-xs">
                    <thead>
                      <tr className="border-b border-ps-border text-ps-label text-left bg-ps-bg">
                        <th className="py-1.5 font-semibold w-16">Row</th>
                        <th className="py-1.5 font-semibold">Particulars</th>
                        <th className="py-1.5 font-semibold text-right">Taxable value</th>
                        <th className="py-1.5 font-semibold text-right">IGST</th>
                        <th className="py-1.5 font-semibold text-right">CGST</th>
                        <th className="py-1.5 font-semibold text-right">SGST</th>
                        <th className="py-1.5 font-semibold text-right">Cess</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-ps-border">
                      {rows.map((r) => (
                        <tr key={r.code} className="align-top">
                          <td className="py-1.5 font-mono text-ps-label">{r.code}</td>
                          <td className="py-1.5 text-ps-ink">
                            {r.label}
                            {/* A row the server could not derive says so HERE,
                                beside its own figure — a note in a list at the
                                bottom is read as being about some other row. */}
                            {r.note && (
                              <span className="block text-3xs text-state-attention mt-0.5 max-w-xl">
                                {r.note}
                              </span>
                            )}
                          </td>
                          {([r.txval_paise, r.igst_paise, r.cgst_paise, r.sgst_paise,
                             r.cess_paise]).map((v, i) => (
                            <td key={i} className={`py-1.5 text-right tabular-nums ${
                              r.note ? "text-ps-hint" : ""}`}>
                              {r.note && v === 0 ? "—" : money(v)}
                            </td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            );
          })}

          {working.hsn.length > 0 && (
            <div className="space-y-1">
              <p className="text-xs font-semibold text-ps-body">
                Table 17 — HSN summary of outward supplies
              </p>
              <div className="overflow-x-auto">
                <table className="w-full text-xs">
                  <thead>
                    <tr className="border-b border-ps-border text-ps-label text-left bg-ps-bg">
                      <th className="py-1.5 font-semibold">HSN / SAC</th>
                      <th className="py-1.5 font-semibold">Description</th>
                      <th className="py-1.5 font-semibold">UQC</th>
                      <th className="py-1.5 font-semibold text-right">Quantity</th>
                      <th className="py-1.5 font-semibold text-right">Taxable value</th>
                      <th className="py-1.5 font-semibold text-right">IGST</th>
                      <th className="py-1.5 font-semibold text-right">CGST</th>
                      <th className="py-1.5 font-semibold text-right">SGST</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-ps-border">
                    {working.hsn.map((h) => (
                      <tr key={h.hsn_sc}>
                        <td className="py-1.5 font-mono text-ps-ink">{h.hsn_sc}</td>
                        <td className="py-1.5 text-ps-body">{h.desc ?? "—"}</td>
                        <td className="py-1.5 text-ps-label">{h.uqc ?? "—"}</td>
                        <td className="py-1.5 text-right tabular-nums">{h.qty}</td>
                        <td className="py-1.5 text-right tabular-nums">{money(h.txval_paise)}</td>
                        <td className="py-1.5 text-right tabular-nums">{money(h.igst_paise)}</td>
                        <td className="py-1.5 text-right tabular-nums">{money(h.cgst_paise)}</td>
                        <td className="py-1.5 text-right tabular-nums">{money(h.sgst_paise)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* The parts of the FORM this working does not build, each with the
              server's own reason — so the screen never implies the working is
              the whole return. */}
          {working.not_built && Object.keys(working.not_built).length > 0 && (
            <div className="space-y-1">
              <p className="text-xs font-semibold text-ps-body">
                Still to be completed on the portal
              </p>
              <dl className="text-2xs text-ps-label space-y-1">
                {Object.entries(working.not_built).map(([table, why]) => (
                  <div key={table} className="flex gap-2">
                    <dt className="font-mono text-ps-hint shrink-0">Table {table}</dt>
                    <dd className="max-w-2xl">{why}</dd>
                  </div>
                ))}
              </dl>
            </div>
          )}

          <p className="text-3xs text-ps-hint">{working.source}</p>
        </>
      )}
    </div>
  );
}
