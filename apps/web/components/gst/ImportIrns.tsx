"use client";

/**
 * MANY IRNs FROM ONE FILE (POST-B-117, the owner's decision of 5 December 2026). A practice that obtains IRNs in another tool brings them in
 * from that tool's file instead of typing each one. The server works out the IRN every document of this client would carry and matches the
 * file's against them, so an IRN can only land on its own document. The first answer is a preview and stores nothing; the CA then records
 * the ones that are ready.
 *
 * No layout is claimed to be known. For a CSV or Excel file the IRNs are found by what they are, and a column the server could not name
 * (the acknowledgement number or date) is asked for here with the file's own headings.
 *
 * PREPARE-ONLY: nothing here generates an IRN or reaches a portal. # CA REVIEW REQUIRED — recorded, not submitted.
 */
import { useRef, useState } from "react";
import Link from "next/link";
import { Upload } from "lucide-react";
import { api, type ImportedIrnRow, type IrnImportPreview } from "@/lib/api";
import { objectWithLists } from "@/lib/api/shape";
import { usePermissions } from "@/lib/auth/AuthContext";
import { Button } from "@/components/ui/button";
import { UploadProgress } from "@/components/ui/upload-progress";
import type { UploadProgress as BytesSent } from "@/lib/api/uploadWithProgress";
import { Callout } from "@/components/ui/callout";
import { Select } from "@/components/ui/field";
import { formatPaise } from "@/lib/money/format";
import { formatDate } from "@/lib/dates/format";
import { columnsToAsk, importSummary, STATE_WORD, stateTone } from "@/lib/einvoice/irnImport";

const TONE = { ready: "text-state-ready", attention: "text-state-attention", neutral: "text-ps-label" } as const;
const KIND = { invoice: "Invoice", credit_note: "Credit note", debit_note: "Debit note" } as const;

export function ImportIrns({ clientId, onRecorded }: { clientId: string; onRecorded: () => void }) {
  const { can, resolved } = usePermissions();
  const input = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<IrnImportPreview | null>(null);
  const [ackColumn, setAckColumn] = useState("");
  const [dateColumn, setDateColumn] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<number | null>(null);
  const [sent, setSent] = useState<BytesSent | null>(null);

  if (!can("gst", "approve")) {
    return resolved
      ? <p className="text-xs text-ps-label">Recording IRNs from a file needs permission to approve GST returns, so it is not shown to you.</p>
      : null;
  }

  async function read(chosen: File, ack: string, day: string) {
    setBusy(true);
    setError(null);
    setDone(null);
    try {
      const form = new FormData();
      form.append("client_id", clientId);
      form.append("file", chosen);
      if (ack) form.append("ack_number_column", ack);
      if (day) form.append("ack_date_column", day);
      const res = await api.einvoice.previewImport(form, setSent);
      const got = res.success ? objectWithLists<IrnImportPreview>(res.data, "rows", "headings") : null;
      if (!got) throw new Error(res.error ?? "The file could not be read.");
      setPreview(got);
    } catch (e) {
      setPreview(null);
      setError(e instanceof Error ? e.message : "The file could not be read.");
    } finally {
      setSent(null);
      setBusy(false);
    }
  }

  async function record() {
    if (!preview) return;
    const ready = preview.rows.filter((r) => r.state === "ready");
    setBusy(true);
    setError(null);
    try {
      const res = await api.einvoice.importIrns(clientId, ready.map(({ irn, ack_number, ack_date, qr_data }) => ({ irn, ack_number, ack_date, qr_data })));
      const got = res.success ? objectWithLists<{ rows: ImportedIrnRow[]; recorded: number }>(res.data, "rows") : null;
      if (!got) throw new Error(res.error ?? "The IRNs could not be recorded.");
      const after = new Map(got.rows.map((r) => [r.irn, r]));
      setPreview({ ...preview, ready: 0, rows: preview.rows.map((r) => (r.state === "ready" ? { ...r, ...after.get(r.irn), where: r.where } : r)) });
      setDone(got.recorded);
      onRecorded();
    } catch (e) {
      setError(e instanceof Error ? e.message : "The IRNs could not be recorded.");
    } finally {
      setBusy(false);
    }
  }

  const ask = columnsToAsk(preview);
  return (
    <section aria-label="IRNs from a file" className="space-y-3 rounded-xl border border-ps-border bg-white p-4 shadow-sm">
      <div>
        <h3 className="text-sm font-semibold text-ps-ink">IRNs from a file</h3>
        <p className="mt-0.5 text-xs text-ps-label">
          For IRNs obtained in another tool. Each one is matched to the invoice or note it was made for, and you see the result before
          anything is recorded. JSON, CSV or Excel.
        </p>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <input ref={input} type="file" accept=".json,.csv,.xlsx" className="sr-only" tabIndex={-1} aria-label="File of IRNs"
          onChange={(e) => {
            const chosen = e.target.files?.[0];
            e.target.value = "";
            if (!chosen) return;
            setFile(chosen); setAckColumn(""); setDateColumn("");
            void read(chosen, "", "");
          }} />
        <Button variant="plain" size="none" disabled={busy} onClick={() => input.current?.click()}
          className="inline-flex items-center gap-1.5 rounded-lg border border-ps-border px-3 py-1.5 text-xs text-ps-body hover:bg-ps-bg disabled:opacity-50">
          <Upload size={12} /> {file ? "Choose another file" : "Choose a file"}
        </Button>
        {file && <span className="min-w-0 break-all text-xs text-ps-label">{file.name}</span>}
      </div>
      <UploadProgress progress={sent} />
      {error && <Callout tone="problem">{error}</Callout>}
      {done !== null && <Callout tone="note">{done === 1 ? "1 IRN was recorded." : `${done} IRNs were recorded.`}</Callout>}

      {preview && file && ask.length > 0 && (
        <div className="space-y-2 rounded border border-state-attention-border bg-state-attention-surface p-3">
          <p className="text-xs text-state-attention">
            Which column of this file holds {ask.map((a) => a.what).join(", and which ")}? It could not be told from the headings.
          </p>
          <div className="flex flex-wrap items-end gap-3">
            {ask.map((a) => (
              <label key={a.key} className="block text-xs text-ps-body"><span className="mb-1 block font-medium">{a.label}</span>
                <Select value={a.key === "ack_number" ? ackColumn : dateColumn} size="sm" className="w-auto"
                  onChange={(e) => (a.key === "ack_number" ? setAckColumn : setDateColumn)(e.target.value)}>
                  <option value="">Choose a column</option>
                  {preview.headings.map((h, i) => <option key={i} value={String(i)}>{h}</option>)}
                </Select>
              </label>
            ))}
            <Button variant="plain" size="none" disabled={busy || ask.some((a) => !(a.key === "ack_number" ? ackColumn : dateColumn))}
              onClick={() => read(file, ackColumn, dateColumn)}
              className="rounded-lg border border-ps-border bg-white px-3 py-1.5 text-xs text-ps-body disabled:opacity-50">Read the file again</Button>
          </div>
        </div>
      )}

      {preview && (
        <>
          <p className="text-xs text-ps-body">{importSummary(preview.rows)}</p>
          <div className="max-h-96 overflow-auto rounded border border-ps-border">
            <table className="w-full text-xs">
              <thead className="sticky top-0 bg-ps-bg text-left text-ps-label">
                <tr>
                  <th className="px-3 py-2 font-medium">Document</th>
                  <th className="px-3 py-2 font-medium max-sm:hidden">IRN</th>
                  <th className="px-3 py-2 font-medium max-sm:hidden">Acknowledgement</th>
                  <th className="px-3 py-2 font-medium">What happens</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-ps-border">
                {preview.rows.map((r) => (
                  <tr key={`${r.where}-${r.irn}`} className="align-top">
                    <td className="px-3 py-2 text-ps-body">
                      {r.document ? (
                        <>
                          {r.document.number}
                          <span className="block text-2xs text-ps-label">{KIND[r.document.kind]} · {formatDate(r.document.date)} · {formatPaise(r.document.total_paise)}</span>
                        </>
                      ) : <span className="text-ps-label">Not found ({r.where})</span>}
                      <span className="block font-mono text-2xs text-ps-hint sm:hidden">{r.irn.slice(0, 16)}…</span>
                    </td>
                    <td className="px-3 py-2 font-mono text-2xs text-ps-label max-sm:hidden" title={r.irn}>{r.irn.slice(0, 16)}…</td>
                    <td className="px-3 py-2 text-ps-label max-sm:hidden">{r.ack_number || "—"}{r.ack_date ? <span className="block text-2xs">{formatDate(r.ack_date)}</span> : null}</td>
                    <td className="px-3 py-2">
                      <span className={`font-medium ${TONE[stateTone(r.state)]}`}>{STATE_WORD[r.state] ?? r.state}</span>
                      <span className="block text-2xs text-ps-label">{r.sentence}</span>
                      {r.note && <span className="block text-2xs text-state-attention">{r.note}</span>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {preview.ready > 0 && (
            <Button variant="plain" size="none" disabled={busy} onClick={record}
              className="rounded-lg bg-gold px-3 py-1.5 text-xs font-medium text-brand-dark hover:bg-gold-hover disabled:opacity-40">
              Record {preview.ready === 1 ? "this IRN" : `these ${preview.ready} IRNs`}
            </Button>
          )}
          <p className="text-2xs text-ps-hint">
            An IRN is worked out from the GSTIN, the financial year, the document type and the number, which is how each is matched. The digital
            signature in the file is not checked here. A self-invoice&apos;s IRN is recorded on the self-invoice, in{" "}
            <Link href={`/clients/${clientId}/purchases`} className="text-brand hover:underline">Purchases</Link>.
          </p>
        </>
      )}
    </section>
  );
}
