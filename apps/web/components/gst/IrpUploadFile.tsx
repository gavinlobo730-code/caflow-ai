"use client";

/**
 * THE FILE THE E-INVOICE PORTAL TAKES FOR MANY DOCUMENTS AT ONCE (POST-B-115). The CA ticks documents on the list of those that need an IRN and
 * asks for the file; the server writes it in the portal's own shape and names every ticked document it left out, with what to correct.
 *
 * NOTHING HERE DECIDES WHAT CAN GO IN. Which documents are ready, what is wrong with the others and the words for it are the server's, and so is the
 * file: it is saved as it came.
 *
 * PREPARE-ONLY: the CA uploads the file on the portal, which gives the IRNs. Nothing is sent from here and no IRN is recorded by making a file; the
 * portal's answer is brought back with "IRNs from a file" on this screen. # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
 */
import { useEffect, useState } from "react";
import { Download } from "lucide-react";
import { api, type IrpUploadDocument, type IrpUploadFiles } from "@/lib/api";
import { objectWithLists } from "@/lib/api/shape";
import { usePermissions } from "@/lib/auth/AuthContext";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { triggerDownload } from "@/lib/data/gst";
import { formatDate } from "@/lib/dates/format";

const KIND = { invoice: "Invoice", credit_note: "Credit note", debit_note: "Debit note", self_invoice: "Self-invoice" } as const;

const count = (n: number, one: string, many: string) => (n === 1 ? `1 ${one}` : `${n} ${many}`);

export function IrpUploadFile({ clientId, ticked }: { clientId: string; ticked: IrpUploadDocument[] }) {
  const { can, resolved } = usePermissions();
  const [made, setMade] = useState<IrpUploadFiles | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // An answer is about the documents it was asked for: ticking another makes it stale, so it goes.
  const asked = ticked.map((t) => `${t.kind}:${t.id}`).sort().join(",");
  useEffect(() => { setMade(null); setError(null); }, [asked]);

  if (!can("gst", "compute")) {
    return resolved
      ? <p className="border-t border-ps-border px-5 py-3 text-xs text-ps-label">Making the portal&apos;s upload file needs permission to compute GST returns, so it is not offered to you.</p>
      : null;
  }

  async function make() {
    setBusy(true);
    setError(null);
    try {
      const res = await api.einvoice.uploadFile(clientId, ticked);
      const got = res.success ? objectWithLists<IrpUploadFiles>(res.data, "documents", "files") : null;
      if (!got) throw new Error(res.error ?? "The file could not be made.");
      setMade(got);
    } catch (e) {
      setMade(null);
      setError(e instanceof Error ? e.message : "The file could not be made.");
    } finally {
      setBusy(false);
    }
  }

  const left = made ? made.documents.filter((d) => !d.ready) : [];
  return (
    <div className="space-y-3 border-t border-ps-border px-5 py-3">
      <div className="flex flex-wrap items-center gap-3">
        <Button variant="plain" size="none" disabled={busy || ticked.length === 0} onClick={make}
          className="rounded-lg bg-gold px-3 py-1.5 text-xs font-medium text-brand-dark hover:bg-gold-hover disabled:opacity-40">
          {busy ? "Making the file…" : "Make the upload file"}
        </Button>
        <p className="min-w-0 flex-1 text-xs text-ps-label">
          {ticked.length === 0
            ? "Tick the documents to put in the e-invoice portal's upload file."
            : `${count(ticked.length, "document", "documents")} ticked. You upload the file on the e-invoice portal yourself, and the portal gives the IRNs.`}
        </p>
      </div>
      {error && <Callout tone="problem">{error}</Callout>}
      {made && (
        <div className="space-y-3" role="status">
          {made.files.map((f) => (
            <div key={f.name} className="flex flex-wrap items-center gap-2 text-xs text-ps-body">
              <Button variant="plain" size="none" onClick={() => triggerDownload(f.content, f.name, "application/json")}
                className="inline-flex items-center gap-1.5 rounded-lg border border-ps-border px-3 py-1.5 text-xs text-ps-body hover:bg-ps-bg">
                <Download size={12} /> Download
              </Button>
              <span className="min-w-0 break-all">{f.name} · {count(f.documents, "document", "documents")} under {f.gstin}</span>
            </div>
          ))}
          {left.length > 0 && (
            <div className="space-y-1">
              <p className="text-xs font-medium text-state-attention">
                {count(left.length, "document was", "documents were")} left out. Correct what is listed and make the file again.
              </p>
              <ul className="space-y-1 text-xs text-ps-body">
                {left.map((d) => (
                  <li key={`${d.kind}:${d.id}`}>
                    <span className="font-medium">{KIND[d.kind] ?? "Document"} {d.number || "with no number"}</span>
                    {d.date ? ` · ${formatDate(d.date)}` : ""}{d.party ? ` · ${d.party}` : ""}
                    <ul className="list-disc pl-4 text-ps-label">{d.problems.map((p) => <li key={p}>{p}</li>)}</ul>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {made.files.length > 0 && <p className="text-xs text-ps-hint">{made.not_proven}</p>}
        </div>
      )}
    </div>
  );
}
