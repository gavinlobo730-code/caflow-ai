"use client";

/**
 * HOW AN ANNUAL MCA FORM IS FILED (POST-A-476, POST-A-734 (3)). No source read describes a way for software to file an MCA form, so
 * the walk-throughs were retired on the owner's decision of 16-12-2026 and this panel takes their place: what the form files, its
 * period, the additional fee and the penalties kept apart, who signs and certifies, the steps and the Registrar's windows, each the
 * server's sentence (`domain/mca/annual_filing_pack`). The row beside it already shows the due date the AGM gives, so none is asked.
 */
import { useEffect, useState } from "react";

import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { XbrlFilingClass } from "@/components/year-end/XbrlFilingClass";
import { api, type McaFilingPack as Pack } from "@/lib/api";
import { usePermissions } from "@/lib/auth/AuthContext";

export function McaFilingPack({ clientId, form, financialYear }: { clientId: string; form: string; financialYear: string }) {
  const mayReadYearEnd = usePermissions().can("year_end", "read");
  const [pack, setPack] = useState<Pack | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    setPack(null);
    setError(null);
    api.mca.annualFilingPack(form, financialYear)
      .then((r) => {
        if (!live) return;
        const d = r?.data;
        if (r?.success && d && Array.isArray(d.steps)) setPack(d);
        else setError(r?.error ?? "The pack came back in a shape this screen cannot read.");
      })
      .catch((e: unknown) => { if (live) setError(e instanceof Error ? e.message : "Could not read how this form is filed."); });
    return () => { live = false; };
  }, [form, financialYear]);

  if (error) {
    return (
      <p className="text-xs text-ps-label">
        <strong className="text-ps-body">How to file this form could not be read.</strong> {error}
      </p>
    );
  }
  if (!pack) return <LoadingRegion label="Reading how this form is filed"><SkeletonText lines={3} /></LoadingRegion>;
  return (
    <section aria-label={`How to file ${pack.form}`} className="rounded border border-ps-border bg-ps-bg px-3 py-3 text-sm space-y-2">
      <h4 className="font-semibold text-ps-ink">How to file {pack.form} for FY {pack.financial_year}</h4>
      <p className="text-ps-body">{pack.what}</p>
      <p className="text-ps-body">{pack.period}</p>
      {/* The XBRL form is another form with the same date, so which of the two it is comes before how to file it. */}
      {form === "AOC-4" && mayReadYearEnd && <XbrlFilingClass clientId={clientId} year={financialYear} />}
      <p className="text-xs text-ps-body">{pack.late_fee} {pack.penalty}</p>
      <p className="text-xs text-ps-body">{pack.who}</p>
      <ol className="list-decimal pl-5 space-y-1 text-ps-body">
        {pack.steps.map((s) => (
          <li key={s.text}>
            {s.text} <span className="text-xs text-ps-label">({s.source})</span>
          </li>
        ))}
      </ol>
      <p className="text-xs text-ps-body">{pack.payment}</p>
      <p className="text-xs text-ps-body">{pack.registrar}</p>
      {pack.notes.map((n) => <p key={n} className="text-xs text-ps-label">{n}</p>)}
      <p className="text-xs text-ps-label">{pack.not_confirmed}</p>
    </section>
  );
}
