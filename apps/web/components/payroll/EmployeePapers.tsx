"use client";

/**
 * THE PAPERS KEPT WITH AN EMPLOYEE (POST-A-736): an appointment letter, a proof of identity or of address. They are stored for the payroll tier alone, not in the
 * client's documents, so this is the only screen that lists them. Each is saved when it is chosen, opened by a link the server makes for five minutes and
 * records, and deleted when it is taken off, because it is kept nowhere else.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { failureSentence } from "@/lib/api/failureSentence";
import type { UploadProgress as BytesSent } from "@/lib/api/uploadWithProgress";
import { usePermissions } from "@/lib/auth/AuthContext";
import { formatDate } from "@/lib/dates/format";
import { readEmployeePapers, type EmployeePaper, type EmployeePapers as Papers } from "@/lib/payroll/employeePapers";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { EmptyState } from "@/components/ui/states";
import { UploadProgress } from "@/components/ui/upload-progress";

const FIELD = "border border-ps-border rounded-lg px-2 py-1.5 text-xs outline-none focus:border-brand w-full mt-1";
const LABEL = "text-2xs text-ps-label block";
type Answer = { success: boolean; data?: unknown; error?: string | null };

function read(res: Answer): Papers {
  const papers = res.success ? readEmployeePapers(res.data) : null;
  if (!papers) throw new Error(res.error || "The papers could not be read.");
  return papers;
}

export function EmployeePapersSection({ employeeId }: { employeeId: string }) {
  const { can } = usePermissions();
  const mayWrite = can("payroll", "write");
  const [data, setData] = useState<Papers | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [kind, setKind] = useState("");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [sent, setSent] = useState<BytesSent | null>(null);
  const file = useRef<HTMLInputElement>(null);

  const load = useCallback(async (live: () => boolean) => {
    try {
      const answer = read(await api.payroll.employeePapers.list(employeeId));
      if (live()) setData(answer);
    } catch (e) {
      if (live()) setErr(failureSentence(e, "The papers kept with this employee could not be read.", "read"));
    }
  }, [employeeId]);
  useEffect(() => {
    let live = true;
    void load(() => live);
    return () => { live = false; };
  }, [load]);

  async function change(what: string, send: () => Promise<Answer>, failed: string) {
    if (busy) return;
    setBusy(what);
    setErr(null);
    try {
      setData(read(await send()));
      setName("");
    } catch (e) {
      setErr(failureSentence(e, failed));
    } finally {
      setBusy(null);
    }
  }

  async function add(chosen: File | undefined) {
    if (!chosen || !kind) return;
    const form = new FormData();
    form.set("file", chosen);
    form.set("kind", kind);
    form.set("name", name.trim());
    await change("add", () => api.payroll.employeePapers.add(employeeId, form, setSent), "The paper was not kept.");
    setSent(null);
    if (file.current) file.current.value = "";
  }

  async function open(p: EmployeePaper) {
    if (busy) return;
    setBusy(p.id);
    setErr(null);
    try {
      const res = await api.payroll.employeePapers.link(employeeId, p.id);
      if (!res.success || !res.data?.download_url) throw new Error(res.error || "The paper could not be opened.");
      window.open(res.data.download_url, "_blank", "noopener,noreferrer");
    } catch (e) {
      setErr(failureSentence(e, "The paper could not be opened.", "read"));
    } finally {
      setBusy(null);
    }
  }

  async function takeOff(p: EmployeePaper) {
    if (!(await confirmDialog({ title: `Delete ${p.name}?`, message: "It is kept nowhere else, so the file is deleted.", confirmLabel: "Delete", danger: true }))) return;
    await change(p.id, () => api.payroll.employeePapers.takeOff(employeeId, p.id), "The paper was not deleted.");
  }

  const papers = data?.papers ?? [];
  return (
    <div className="space-y-4">
      <p className="text-2xs text-ps-label">Only people with access to payroll can see these. They are not in the client&apos;s documents, and the employee portal does not show them.</p>
      {err ? <Callout tone="problem">{err}</Callout> : null}

      {mayWrite && data ? (
        <div className="rounded-xl border border-ps-border p-3">
          <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
            <label className={LABEL}>What it is
              <select value={kind} onChange={(e) => setKind(e.target.value)} className={FIELD}>
                <option value="">Choose…</option>
                {data.kinds.map((k) => <option key={k.key} value={k.key}>{k.words}</option>)}
              </select>
            </label>
            <label className={LABEL}>Name (optional)
              <input value={name} maxLength={255} placeholder="The file's own name if left empty" onChange={(e) => setName(e.target.value)} className={FIELD} />
            </label>
          </div>
          <label className={`${LABEL} mt-3`}>{busy === "add" ? "Storing…" : "Choose the file (a PDF, a photo or a Word document, up to 10 MB)"}
            <input ref={file} type="file" accept=".pdf,.png,.jpg,.jpeg,.webp,.heic,.docx" disabled={!kind || busy !== null}
              onChange={(e) => { void add(e.target.files?.[0]); }} className="mt-1 block w-full text-xs disabled:opacity-40" />
          </label>
          {sent && <UploadProgress progress={sent} what="the paper" />}
        </div>
      ) : null}

      {!data && !err ? <LoadingRegion label="Loading the papers"><SkeletonText lines={2} /></LoadingRegion> : null}
      {data && papers.length === 0 ? <EmptyState className="py-4" title="No papers kept" description="An appointment letter, a proof of identity or a proof of address can be kept here." /> : null}
      {papers.map((p) => (
        <div key={p.id} data-paper={p.id} className="flex flex-wrap items-center gap-3 rounded-xl border border-ps-border p-3 text-xs text-ps-body">
          <div className="min-w-0 flex-1">
            <p className="font-medium text-ps-ink truncate">{p.name}</p>
            <p className="text-2xs text-ps-label mt-0.5">{p.kindWords}{p.addedAt ? `, added ${formatDate(p.addedAt)}` : ""}</p>
          </div>
          <Button variant="outline" size="sm" disabled={busy !== null} aria-label={`Open ${p.name}`} onClick={() => open(p)}>Open</Button>
          {mayWrite ? <Button variant="outline" size="sm" disabled={busy !== null} aria-label={`Delete ${p.name}`} onClick={() => takeOff(p)}>{busy === p.id ? "…" : "Delete"}</Button> : null}
        </div>
      ))}
    </div>
  );
}
