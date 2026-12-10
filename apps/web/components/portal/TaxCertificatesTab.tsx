"use client";

/**
 * The employee's own salary TDS certificates, as TRACES issued them (POST-B-147).
 *
 * The employer's CA downloads each certificate from TRACES and uploads it; it appears here once a member of the firm has looked
 * at it and shown it. Nothing here makes or changes a certificate. NO IDS ARE SENT for who is asking: the server resolves the
 * employee from the session and lists only their own shown certificates, so a colleague's cannot be asked for.
 */
import { useCallback, useEffect, useState } from "react";
import { FileCheck2 } from "lucide-react";
import { api, type EmployeeTaxCertificate } from "@/lib/api";
import { arrayOrEmpty } from "@/lib/api/shape";
import { formatDate } from "@/lib/dates/format";
import { Button } from "@/components/ui/button";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { EmptyState } from "@/components/ui/states";

export function TaxCertificatesTab({ onToast }: { onToast: (m: string) => void }) {
  const [rows, setRows] = useState<EmployeeTaxCertificate[] | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  // A list that could not be read is not an empty one: it says so, and never "no certificate shared yet".
  const [failed, setFailed] = useState("");

  const load = useCallback(async () => {
    setFailed("");
    try {
      const res = await api.portalSelf.employeeTaxCertificates();
      if (!res?.success) throw new Error(res?.error ?? "Your certificates did not load.");
      setRows(arrayOrEmpty<EmployeeTaxCertificate>(res.data?.rows));
    } catch (e) {
      setRows(null);
      setFailed(e instanceof Error ? e.message : "Your certificates did not load.");
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  async function download(c: EmployeeTaxCertificate) {
    if (busy) return;
    setBusy(c.id);
    try { await api.portalSelf.employeeTaxCertificatePdf(c.id, c.file_name || `form-${c.form}-${c.financial_year}.pdf`); }
    catch (e) { onToast(e instanceof Error ? e.message : "The certificate did not download."); }
    finally { setBusy(null); }
  }

  return (
    <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
      <div className="px-5 py-4 border-b border-ps-border">
        <h2 className="text-sm font-semibold text-ps-ink flex items-center gap-2">
          <FileCheck2 size={15} className="text-ps-label" />
          Your TDS certificates
        </h2>
        <p className="text-2xs text-ps-hint mt-0.5">
          The certificate of tax deducted from your salary, as issued through TRACES, once your employer has shared it here.
        </p>
      </div>
      {failed ? (
        <div className="px-5 py-4">
          <p role="alert" className="text-sm text-state-problem">{failed}</p>
          <Button type="button" size="sm" variant="outline" className="mt-2" onClick={() => load()}>Try again</Button>
        </div>
      ) : rows === null ? (
        <LoadingRegion label="Loading your certificates" noticeClassName="justify-center text-center px-5">
          <SkeletonText lines={2} className="p-5" />
        </LoadingRegion>
      ) : rows.length === 0 ? (
        <EmptyState title="No certificate shared yet"
          description="Your employer shares each year's certificate here after it is issued. Ask them if you need it sooner." />
      ) : (
        <ul className="divide-y divide-ps-border">
          {rows.map((c) => (
            <li key={c.id} className="px-5 py-3 flex items-center justify-between gap-3">
              <div className="min-w-0">
                <p className="text-sm font-medium text-ps-ink">Form {c.form} · financial year {c.financial_year}</p>
                <p className="text-2xs text-ps-hint">Shared {formatDate(c.shown_at)}</p>
              </div>
              <Button type="button" size="sm" variant="outline" disabled={busy !== null} onClick={() => download(c)}>
                {busy === c.id ? "Downloading…" : "Download"}
              </Button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
