"use client";

import { useEffect, useState, useCallback } from "react";
import { Plus, Loader2, AlertTriangle, CheckCircle, XCircle, Code } from "lucide-react";
import { useClientNav } from "@/lib/workspace/ClientNavContext";
import { ListSkeleton } from "@/components/ui/skeleton";
import Link from "next/link";
import { useClientEntityType } from "@/lib/clients/useClientEntityType";
import { isCompaniesActCompany } from "@/lib/entityObligations";
import { financialYearChoicesAround } from "@/lib/dates/periods";
import { YearPicker } from "@/components/ui/year-picker";
import { arrayOrEmpty, objectOrNull } from "@/lib/api/shape";
import { Button } from "@/components/ui/button";
import { formatDate } from "@/lib/dates/format";
import { EmptyState } from "@/components/ui/states";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { failureSentence } from "@/lib/api/failureSentence";
import { api, type XbrlPackage, type XbrlPackageRow } from "@/lib/api";
import { XbrlPackageWork } from "@/components/year-end/XbrlPackage";
import { XbrlFilingClass } from "@/components/year-end/XbrlFilingClass";
import { PRODUCT_NAME } from "@/lib/brand";

// FROM THE CLOCK, NOT A LITERAL. This list ended at a year that is now in the
// past, so the current financial year could not be selected at all — broken on
// 1 April with nothing saying so. `financialYearChoicesAround` is the one
// helper (lib/dates/periods.ts); see
// scripts/a-financial-year-choice-comes-from-the-clock.test.ts.
const FY_OPTIONS = financialYearChoicesAround(null);

const STATUS_COLOR: Record<string, string> = {
  draft: "bg-ps-muted text-ps-label",
  validation_pending: "bg-state-attention-surface text-state-attention",
  validation_failed: "bg-state-problem-surface text-state-problem",
  validated: "bg-state-working-surface text-state-working",
  reviewed: "bg-state-working-surface text-state-working",
  filed: "bg-state-ready-surface text-state-ready",
};

// WHAT THE STORED STATUS IS CALLED ON SCREEN. The stored value stays
// `validated` / `validation_pending` / `validation_failed`: the server gates
// XBRL generation on `validated`, so changing the value would change what is
// allowed. But the check that sets it is PracticeSync's OWN
// (domain/income_tax/xbrl_instance: what the file must have and lacks, and what
// does not add up), and MCA's pre-scrutiny is a separate step run only in MCA's desktop XBRL Validation Tool
// (docs/compliance/04-mca-epfo-esic.md section 1, XBRL). A bare "validated"
// reads as "MCA's validator passed", so a CA shown this screen could file on
// it. The words below say whose check it is.
const STATUS_LABEL: Record<string, string> = {
  validation_pending: `${PRODUCT_NAME} check pending`,
  validation_failed: `${PRODUCT_NAME} check failed`,
  validated: `Passed ${PRODUCT_NAME} check`,
};

// Said wherever a package is shown as having passed. MCA's own tool and
// pre-scrutiny are not run by this product and cannot be (pre-scrutiny is a
// server-side MCA step exposed only through MCA's desktop tool).
const PRACTICESYNC_CHECK_ONLY =
  `This is ${PRODUCT_NAME}'s own check of the two statements: every line MCA's rules ` +
  "make mandatory, last year's figures, the totals and the company's particulars. MCA's XBRL Validation Tool and " +
  "pre-scrutiny have not been run on this package; run both before filing.";

export default function XBRLPage() {
  // NOT useParams(): under `output: export` plus Cloudflare's
  // rewrite-to-_placeholder hosting, the App Router's params stay anchored to
  // the build-time "_placeholder" segment, so useParams().id never resolves to
  // a real client (see lib/workspace/ClientNavContext.tsx). useClientNav reads
  // the id out of window.location, which is always the real browser URL.
  const { clientId } = useClientNav();
  // AOC-4 XBRL is a filing to the MCA under Companies Act 2013 §137 read with
  // the Companies (Filing of Documents and Forms in XBRL) Rules 2015, and the
  // package is tagged against Schedule III (§129) — both bind companies. An
  // LLP files Form 8 under the LLP Act 2008, which is not XBRL and not this.
  const entity = useClientEntityType(clientId);

  const [packages, setPackages] = useState<XbrlPackageRow[]>([]);
  const [loading, setLoading] = useState(true);
  // Distinguishes "fetch failed" from "no XBRL packages yet".
  const [loadError, setLoadError] = useState<string | null>(null);
  const [selected, setSelected] = useState<XbrlPackage | null>(null);
  const [showCreate, setShowCreate] = useState(false);
  const [fy, setFy] = useState(FY_OPTIONS[0]);
  // The accounts a company files next are the last closed year's.
  const [classYear, setClassYear] = useState(FY_OPTIONS[1] ?? FY_OPTIONS[0]);
  const [creating, setCreating] = useState(false);
  const [working, setWorking] = useState(false);
  // One action at a time: every button that starts work waits for whichever
  // is already running. Guarding each on its own flag alone let two fire at
  // once, and the second could act on what the first was still changing.
  const actionInFlight = creating || working;

  const load = useCallback(async () => {
    // Never query the static-export placeholder id — but do clear the
    // skeleton. clientId is "" only in the build-time render, where no effect
    // runs, so arriving here without one means nothing is coming; returning
    // with `loading` still true left this page on its skeleton forever.
    if (!clientId || clientId === "_placeholder") { setLoading(false); return; }
    setLoading(true);
    // Through the API and not the table: the server adds whether MCA's tool has been run on a file made here, which no column holds.
    try {
      const res = await api.xbrl.list(clientId);
      if (!res?.success) throw new Error(res?.error ?? "Couldn't load XBRL packages.");
      setPackages(arrayOrEmpty<XbrlPackageRow>(res.data));
      setLoadError(null);
    } catch (e) {
      setPackages([]);
      setLoadError(failureSentence(e, "Couldn't load XBRL packages.", "read"));
    } finally {
      setLoading(false);
    }
  }, [clientId]);

  useEffect(() => { load(); }, [load]);

  // A request that never answers ends at the bound and THROWS: these two used to set their flag, await and reset it with no `finally`, so a
  // timeout left every button of the page disabled until a reload and said nothing, though the package may have been made (found by the
  // independent review). The flag is let go in a finally, and a write that did not answer says that it is not known whether it went through.
  const [actionError, setActionError] = useState<string | null>(null);

  async function handleCreate() {
    setCreating(true);
    setActionError(null);
    try {
      const res = await api.xbrl.create({ client_id: clientId, financial_year: fy });
      if (!res?.success) throw new Error(res?.error ?? "Couldn't create the package.");
      setShowCreate(false);
      setSelected(objectOrNull<XbrlPackage>(res.data));
      await load();
    } catch (e) {
      setActionError(failureSentence(e, "Couldn't create the package.", "write"));
    } finally {
      setCreating(false);
    }
  }

  async function open(id: string) {
    setWorking(true);
    setActionError(null);
    try {
      const res = await api.xbrl.get(id);
      if (!res?.success) throw new Error(res?.error ?? "Couldn't open the package.");
      setSelected(objectOrNull<XbrlPackage>(res.data));
    } catch (e) {
      setActionError(failureSentence(e, "Couldn't open the package.", "read"));
    } finally {
      setWorking(false);
    }
  }

  // Reached by URL for a non-company: say so rather than offering a New
  // Package button that would build a Companies Act filing the client cannot
  // make. On a failed entity read we fall through — the gate is an affordance,
  // not an access control.
  if (entity.loading) {
    return <div className="p-4 sm:p-6 max-w-3xl mx-auto"><ListSkeleton rows={3} /></div>;
  }
  if (entity.error === null && !isCompaniesActCompany(entity.entityType)) {
    const name = (entity.entityType ?? "").trim();
    return (
      <div className="p-4 sm:p-6 max-w-3xl mx-auto space-y-4">
        <h2 className="text-sm font-semibold text-ps-ink">XBRL Engine</h2>
        <div className="space-y-3 rounded-xl border border-ps-border bg-ps-bg p-5">
          <p className="text-sm font-medium text-ps-ink">XBRL filing does not apply to this client.</p>
          <p className="text-xs leading-relaxed text-ps-label">
            {name ? `This client is a ${name}. ` : "This client's entity type is not recorded. "}
            An XBRL package tags financial statements against Schedule III to the Companies Act 2013
            (§129) for filing with AOC-4 under §137, read with the Companies (Filing of Documents and
            Forms in XBRL) Rules 2015. Both bind companies, so there is nothing here to prepare.
            Year-end statements, notes and the audit pack are unaffected.
          </p>
          <Link
            href={`/clients/${clientId}/year-end/`}
            className="inline-block text-xs font-medium text-link hover:underline"
          >
            Back to Year End
          </Link>
        </div>
      </div>
    );
  }

  return (
    <div className="p-4 sm:p-6 max-w-3xl mx-auto space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-sm font-semibold text-ps-ink">XBRL Engine</h2>
          <p className="text-xs text-ps-hint mt-0.5">A company&apos;s balance sheet and profit and loss in MCA&apos;s XBRL format, from its year-end statements</p>
          <p className="text-xs text-ps-hint mt-0.5">Companies Act 2013, Schedule III, Division I</p>
        </div>
        <button onClick={() => setShowCreate(true)}
          className="flex items-center gap-1.5 text-xs bg-gold text-brand-dark px-3 py-1.5 rounded-lg hover:bg-gold-hover">
          <Plus size={12} /> New Package
        </button>
      </div>

      <div className="flex items-center gap-2 bg-state-problem-surface border border-state-problem-border rounded-xl px-4 py-2.5">
        <AlertTriangle size={13} className="text-state-problem flex-shrink-0" />
        <p className="text-xs font-medium text-state-problem">
          CA REVIEW REQUIRED — DO NOT AUTO-FILE XBRL to MCA portal. Partner review mandatory.
        </p>
      </div>

      {clientId && clientId !== "_placeholder" && <XbrlFilingClass clientId={clientId} year={classYear} onYear={setClassYear} />}

      {showCreate && (
        <div className="bg-white border border-ps-border rounded-xl p-5 space-y-3 shadow-sm">
          <p className="text-xs font-semibold text-ps-body">New XBRL Package</p>
          <div>
            <label className="text-3xs text-ps-label mb-1 block">Financial Year</label>
            <YearPicker value={fy} onChange={setFy} size="sm" className="w-auto" />
          </div>
          <div className="flex gap-2 justify-end">
            <button onClick={() => setShowCreate(false)} className="text-xs px-3 py-1.5 border border-ps-border rounded">Cancel</button>
            <Button variant="plain" size="none" spinner={false} onClick={handleCreate} disabled={actionInFlight}
              className="text-xs px-3 py-1.5 bg-gold text-brand-dark rounded disabled:opacity-50 flex items-center gap-1">
              {creating && <Loader2 size={10} className="animate-spin" />} Create
            </Button>
          </div>
        </div>
      )}

      {actionError && <p role="alert" className="text-xs text-state-problem bg-state-problem-surface rounded px-3 py-2 mb-3">{actionError}</p>}
      {loading ? (
        <ListSkeleton rows={2} />
      ) : loadError ? (
        <div className="bg-white rounded-xl border border-state-problem-border px-5 py-12 text-center space-y-2">
          <p className="text-sm text-state-problem font-medium">{loadError}</p>
          <button onClick={load} className="text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body">Retry</button>
        </div>
      ) : packages.length === 0 ? (
        <div className="bg-white rounded-xl border border-ps-border shadow-sm">
          <EmptyState
            icon={<Code size={28} />}
            title="No XBRL packages yet"
            description="A package is one financial year's XBRL filing set. It is prepared here; filing it on the MCA portal is yours to do."
            action={
              <EmptyStateActions>
                <EmptyStateAction requires={["year_end", "write"]} icon={<Plus size={14} />} label="New Package"
                  onClick={() => setShowCreate(true)} />
              </EmptyStateActions>
            }
          />
        </div>
      ) : (
        <div className="space-y-2">
          {packages.map(pkg => (
            <button key={pkg.id}
              onClick={() => open(pkg.id)}
              disabled={actionInFlight}
              className={`w-full bg-white rounded-xl border px-4 py-3 flex items-center gap-3 hover:bg-ps-bg text-left ${
                selected?.id === pkg.id ? "border-brand-light" : "border-ps-border"
              }`}>
              <Code size={16} className="text-brand flex-shrink-0" />
              <div className="flex-1 min-w-0">
                <p className="text-xs font-semibold text-ps-ink">FY {pkg.financial_year} </p>
                <p className="text-3xs text-ps-hint">Prepared {formatDate(pkg.created_at)}</p>
                {pkg.taxonomy_notice && <p className="text-3xs text-ps-hint">{pkg.taxonomy_notice}</p>}
              </div>
              <span className={`text-3xs font-medium px-2 py-0.5 rounded-full flex-shrink-0 ${STATUS_COLOR[pkg.status]}`}>
                {STATUS_LABEL[pkg.status] ?? pkg.status.replace(/_/g, " ")}
              </span>
            </button>
          ))}
        </div>
      )}

      {selected && (
        <div className="bg-white border border-ps-border rounded-xl p-5 space-y-4 shadow-sm">
          <div className="flex items-center justify-between">
            <p className="text-xs font-semibold text-ps-body">FY {selected.financial_year} Package</p>
            <button onClick={() => setSelected(null)} className="text-3xs text-ps-hint">Close</button>
          </div>

          {selected.validation_errors.length > 0 && (
            <div className="space-y-1">
              <p className="text-3xs font-semibold text-state-problem">{PRODUCT_NAME} check errors</p>
              {selected.validation_errors.map((e, i) => (
                <div key={i} className="flex items-start gap-1.5">
                  <XCircle size={10} className="text-state-problem mt-0.5 flex-shrink-0" />
                  <p className="text-3xs text-state-problem">{e}</p>
                </div>
              ))}
            </div>
          )}

          {selected.missing_tags.length > 0 && (
            <div className="space-y-1">
              <p className="text-3xs font-semibold text-state-attention">Still needed ({selected.missing_tags.length})</p>
              {selected.missing_tags.map((t, i) => (
                <div key={i} className="flex items-start gap-1.5">
                  <AlertTriangle size={10} className="text-state-attention mt-0.5 flex-shrink-0" />
                  <p className="text-3xs text-state-attention">{t}</p>
                </div>
              ))}
            </div>
          )}

          {selected.status === "validated" && selected.validation_errors.length === 0 && (
            <div className="flex items-start gap-2 bg-state-ready-surface border border-state-ready-border rounded-lg p-3">
              <CheckCircle size={14} className="text-state-ready mt-0.5 flex-shrink-0" />
              <div className="space-y-1">
                <p className="text-xs text-state-ready">Passed {PRODUCT_NAME}&apos;s completeness check — ready for review</p>
                <p className="text-3xs text-state-ready">{PRACTICESYNC_CHECK_ONLY}</p>
              </div>
            </div>
          )}

          <XbrlPackageWork pkg={selected} busy={actionInFlight} setBusy={setWorking}
            onChanged={(p) => { setSelected(objectOrNull<XbrlPackage>(p)); load(); }} />
        </div>
      )}
    </div>
  );
}
