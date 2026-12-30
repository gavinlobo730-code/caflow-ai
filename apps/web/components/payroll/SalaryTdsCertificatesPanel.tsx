"use client";

/**
 * The salary TDS certificates as TRACES issued them, uploaded here and shown to each employee in the portal (POST-B-147).
 *
 * WHAT THIS DOES NOT DO: make a certificate. PracticeSync makes no Form 16 (or Form 130) of its own; the CA downloads the
 * certificates from TRACES and uploads the PDFs. The server matches each file by the PAN in its name, keeps a file it cannot
 * match for a person to assign, and holds every certificate until a member shows it, because a certificate matched to the wrong
 * person is another person's tax record. Which form a year's certificate is (16 or 130) is the server's answer, from the TDS
 * vocabulary that knows the 2026 fork.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { api, type SalaryTaxCertificate, type SalaryTaxCertificateList } from "@/lib/api";
import { arrayOrEmpty, objectOrNull } from "@/lib/api/shape";
import { formatDate } from "@/lib/dates/format";
import { financialYearOfMonth } from "@/lib/dates/periods";
import { YearPicker } from "@/components/ui/year-picker";
import { Button } from "@/components/ui/button";
import { Select } from "@/components/ui/field";
import { LoadingRegion, Skeleton } from "@/components/ui/skeleton";
import { EmptyState } from "@/components/ui/states";
import { usePermissions } from "@/lib/auth/AuthContext";
import { PRODUCT_NAME } from "../../lib/brand.ts";
import { ListSearch, NoMatchRow, SortTh } from "@/components/ui/list-tools";
import { useList } from "@/lib/table/useList";

interface EmployeeChoice { id: string; name: string }

const STATUS_LABEL: Record<SalaryTaxCertificate["status"], string> = {
  held: "Held: not shown yet",
  shown: "Shown in the portal",
  withdrawn: "Withdrawn",
};

export function SalaryTdsCertificatesPanel({ clientId, month }: { clientId: string; month?: string }) {
  const [fy, setFy] = useState(() => financialYearOfMonth(month));
  const [list, setList] = useState<SalaryTaxCertificateList | null>(null);
  const [employees, setEmployees] = useState<EmployeeChoice[]>([]);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [refused, setRefused] = useState<{ file_name: string; reason: string }[]>([]);
  const [whyNot, setWhyNot] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  // Each write is offered to whoever its route lets do it (routers/salary_tds_certificates.py): uploading, assigning and
  // deleting ask payroll write, showing and withdrawing ask payroll finalize. Inside Reports (ReadOnlyView) neither is.
  const { can } = usePermissions();
  const mayWrite = can("payroll", "write");
  const mayShow = can("payroll", "finalize");
  const fileInput = useRef<HTMLInputElement>(null);
  const ticket = useRef(0);

  useEffect(() => { setFy(financialYearOfMonth(month)); }, [month]);

  const load = useCallback(async () => {
    const mine = ++ticket.current;
    setError("");
    try {
      const res = await api.payroll.taxCertificates.list(clientId, fy);
      if (mine !== ticket.current) return;
      if (!res?.success) throw new Error(res?.error ?? "The certificates did not load.");
      const data = objectOrNull<SalaryTaxCertificateList>(res.data);
      setList(data ? { ...data, rows: arrayOrEmpty<SalaryTaxCertificate>(data.rows) } : null);
    } catch (e) {
      if (mine !== ticket.current) return;
      setList(null);
      setError(e instanceof Error ? e.message : "The certificates did not load.");
    }
  }, [clientId, fy]);

  useEffect(() => { setList(null); load(); }, [load]);

  useEffect(() => {
    let live = true;
    api.payroll.listEmployees(clientId, true)
      .then((res) => {
        if (!live) return;
        const rows = arrayOrEmpty<{ id: string; name: string }>((res as { data?: unknown })?.data);
        setEmployees(rows.map((e) => ({ id: e.id, name: e.name })).sort((a, b) => a.name.localeCompare(b.name)));
      })
      .catch(() => { if (live) setEmployees([]); });
    return () => { live = false; };
  }, [clientId]);

  async function act(run: () => Promise<string>) {
    if (busy) return;
    setBusy(true); setError(""); setNotice("");
    try { setNotice(await run()); await load(); }
    catch (e) { setError(e instanceof Error ? e.message : "That did not go through."); }
    finally { setBusy(false); }
  }

  async function upload(files: FileList | null) {
    if (!files || files.length === 0) return;
    const form = new FormData();
    form.set("client_id", clientId);
    form.set("financial_year", fy);
    Array.from(files).forEach((f) => form.append("files", f));
    await act(async () => {
      const res = await api.payroll.taxCertificates.upload(form);
      if (!res?.success || !res.data) throw new Error(res?.error ?? "The certificates were not uploaded.");
      const d = res.data;
      setRefused(arrayOrEmpty(d.refused));
      setWhyNot(Object.fromEntries(arrayOrEmpty<SalaryTaxCertificate>(d.rows)
        .filter((r) => r.why_not_matched).map((r) => [r.id, r.why_not_matched as string])));
      return `${d.kept} kept: ${d.matched} matched to an employee, ${d.not_matched} to assign. Nothing is shown to an employee until you show it.`;
    });
    if (fileInput.current) fileInput.current.value = "";
  }

  const rows = list?.rows ?? [];
  const showable = rows.filter((r) => r.status === "held" && r.employee_id);

  const shown = useList(rows, {
    file: (r) => r.file_name,
    employee: (r) => r.employee_name ?? "Not matched",
    state: (r) => STATUS_LABEL[r.status],
  });
  return (
    <div className="bg-white rounded-xl border border-ps-border p-4 shadow-sm">
      <div className="flex items-start justify-between gap-3 flex-wrap">
        <div className="min-w-0">
          <p className="text-xs font-semibold text-ps-ink">
            Salary TDS certificates from TRACES{list?.form ? ` (Form ${list.form})` : ""}
          </p>
          <p className="text-3xs text-ps-hint mt-1 max-w-[70ch]">
            {PRODUCT_NAME} does not make these certificates. Download them from TRACES, unzip the download, and upload the PDF
            files here. A file whose name carries an employee&apos;s PAN is matched to them; any other file is kept for you to
            assign. Nothing is shown to an employee in the portal until you show it.
          </p>
        </div>
        <div className="flex items-center gap-2 shrink-0 max-sm:flex-wrap max-sm:shrink">
          <YearPicker value={fy} onChange={setFy} anchorMonth={month} size="sm" className="w-auto" />
          <input ref={fileInput} type="file" accept="application/pdf,.pdf" multiple className="sr-only"
            aria-label="Choose the certificate PDF files" onChange={(e) => upload(e.target.files)} />
          {mayWrite && (
          <Button type="button" size="sm" variant="outline" disabled={busy}
            onClick={() => fileInput.current?.click()}>Upload certificates</Button>
          )}
          {mayShow && (
          <Button type="button" size="sm" disabled={busy || showable.length === 0}
            onClick={() => act(async () => {
              const res = await api.payroll.taxCertificates.show(showable.map((r) => r.id));
              if (!res?.success || !res.data) throw new Error(res?.error ?? "The certificates were not shown.");
              const notShown = arrayOrEmpty<{ id: string; reason: string }>(res.data.not_shown);
              // POST-A-623: each one shown says whether its row in the TDS certificate register was marked issued.
              const register = arrayOrEmpty<{ id: string; register: string; why: string | null }>(res.data.register);
              const marked = register.filter((r) => r.register === "marked").length;
              const unmarked = register.filter((r) => r.register !== "marked");
              const registerNote = register.length === 0 ? ""
                : ` ${marked} marked issued in the TDS certificate register${unmarked.length && unmarked[0].why ? `; ${unmarked.length} not: ${unmarked[0].why}` : "."}`;
              return `${arrayOrEmpty(res.data.shown).length} shown in the portal${notShown.length ? `; ${notShown.length} not shown: ${notShown[0].reason}` : "."}${registerNote}`;
            })}>
            Show {showable.length || ""} matched in the portal
          </Button>
          )}
        </div>
      </div>

      {notice && <p role="status" className="mt-3 text-xs text-state-ready">{notice}</p>}
      {error && <p role="alert" className="mt-3 text-xs text-state-problem">{error}</p>}
      {refused.length > 0 && (
        <ul className="mt-2 text-xs text-state-problem list-disc pl-5">
          {refused.map((r, i) => <li key={`${r.file_name}-${i}`}>{r.file_name}: {r.reason}</li>)}
        </ul>
      )}

      {list === null && !error ? (
        <LoadingRegion label="Loading the certificates" noticeClassName="mt-3">
          <Skeleton className="mt-3 h-16 w-full" />
        </LoadingRegion>
      ) : rows.length === 0 && !error ? (
        <EmptyState title={`No certificate uploaded for ${fy}`}
          description="Upload the PDF files you downloaded from TRACES for this year; each employee sees theirs once you show it." />
      ) : rows.length > 0 ? (
        <div className="mt-3 overflow-x-auto">
          <ListSearch list={shown} label="Search the salary certificates" of={clientId} className="px-0 pt-0" />
          <table className="w-full text-xs">
            <thead>
              <tr className="text-left text-ps-label border-b border-ps-border bg-ps-bg">
                <SortTh list={shown} by="file" className="py-1.5 pr-3 font-medium">File</SortTh>
                <SortTh list={shown} by="employee" className="py-1.5 pr-3 font-medium">Employee</SortTh>
                <SortTh list={shown} by="state" className="py-1.5 pr-3 font-medium">State</SortTh>
                <th className="py-1.5 font-medium sr-only">Actions</th>
              </tr>
            </thead>
            <tbody>
              {shown.rows.map((r) => (
                <tr key={r.id} className="border-b border-ps-border/60 align-top">
                  <td className="py-1.5 pr-3 text-ps-body break-all">{r.file_name}</td>
                  <td className="py-1.5 pr-3">
                    {r.status === "held" && mayWrite ? (
                      <Select aria-label={`Employee for ${r.file_name}`} value={r.employee_id ?? ""} disabled={busy}
                        size="sm" className="text-ps-body pl-1.5 py-1 w-auto"
                        onChange={(e) => act(async () => {
                          const res = await api.payroll.taxCertificates.assign(r.id, e.target.value || null);
                          if (!res?.success) throw new Error(res?.error ?? "The certificate was not assigned.");
                          return e.target.value ? "Assigned. Show it when you are ready." : "Unassigned.";
                        })}>
                        <option value="">Not matched: choose the employee</option>
                        {employees.map((e) => <option key={e.id} value={e.id}>{e.name}</option>)}
                      </Select>
                    ) : (
                      <span className="text-ps-body">{r.employee_name ?? "Not matched"}</span>
                    )}
                    {r.status === "held" && !r.employee_id && whyNot[r.id] && (
                      <p className="text-3xs text-ps-hint mt-0.5">{whyNot[r.id]}</p>
                    )}
                    {r.employee_id && r.employee_in_portal === false && (
                      <p className="text-3xs text-ps-hint mt-0.5">Not invited to the portal yet: they see it once they sign in.</p>
                    )}
                  </td>
                  <td className="py-1.5 pr-3 text-ps-body">
                    {STATUS_LABEL[r.status]}
                    {r.status === "shown" && r.shown_at ? ` since ${formatDate(r.shown_at)}` : ""}
                    {r.status === "withdrawn" && r.withdrawn_at ? ` on ${formatDate(r.withdrawn_at)}` : ""}
                  </td>
                  <td className="py-1.5">
                    <div className="flex gap-1.5 justify-end flex-wrap">
                      <Button type="button" size="sm" variant="ghost" disabled={busy}
                        onClick={() => act(async () => {
                          const res = await api.payroll.taxCertificates.downloadUrl(r.id);
                          if (!res?.success) throw new Error(res?.error ?? "The certificate did not open.");
                          const url = res.data?.download_url;
                          if (!url) throw new Error("The certificate's file could not be opened here.");
                          window.open(url, "_blank", "noopener,noreferrer");
                          return "";
                        })}>Open</Button>
                      {r.status === "shown" && mayShow && (
                        <Button type="button" size="sm" variant="outline" disabled={busy}
                          onClick={() => act(async () => {
                            const res = await api.payroll.taxCertificates.withdraw(r.id);
                            if (!res?.success) throw new Error(res?.error ?? "The certificate was not withdrawn.");
                            return "Withdrawn: the employee no longer sees it.";
                          })}>Withdraw</Button>
                      )}
                      {r.status === "held" && mayWrite && (
                        <Button type="button" size="sm" variant="ghost" disabled={busy}
                          onClick={() => act(async () => {
                            const res = await api.payroll.taxCertificates.remove(r.id);
                            if (!res?.success) throw new Error(res?.error ?? "The certificate was not deleted.");
                            return "Deleted, with its file.";
                          })}>Delete</Button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}

              <NoMatchRow list={shown} span={4} />
            </tbody>
          </table>
          {list && list.total > list.returned && (
            <p className="mt-2 text-3xs text-ps-hint">Showing {list.returned} of {list.total} certificates for {fy}.</p>
          )}
        </div>
      ) : null}
    </div>
  );
}
