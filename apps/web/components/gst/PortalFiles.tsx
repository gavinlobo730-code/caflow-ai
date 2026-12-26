"use client";

/**
 * WHAT CAME BACK WHEN A PORTAL'S UPLOAD FILE WAS ASKED FOR: the e-invoice portal's (POST-B-115) and the e-way bill portal's two (POST-B-116). Each file is
 * saved as the server wrote it, and each document left out is named with the server's own reasons. Nothing here builds or changes a file.
 */
import { Download } from "lucide-react";
import { Button } from "@/components/ui/button";
import { triggerDownload } from "@/lib/data/gst";

export type PortalFile = { name: string; gstin: string; documents: number; content: string };

export const count = (n: number, one: string, many: string) => (n === 1 ? `1 ${one}` : `${n} ${many}`);

export function PortalFiles<D extends { id: string; ready: boolean; problems: string[] }>({ made, one, many, name }: {
  made: { files: PortalFile[]; documents: D[]; not_proven: string }; one: string; many: string;
  /** How a document that was left out is named: its number, its date and its party. */
  name: (d: D) => React.ReactNode;
}) {
  const left = made.documents.filter((d) => !d.ready);
  return (
    <div className="space-y-3" role="status">
      {made.files.map((f) => (
        <div key={f.name} className="flex flex-wrap items-center gap-2 text-xs text-ps-body">
          <Button variant="plain" size="none" onClick={() => triggerDownload(f.content, f.name, "application/json")}
            className="inline-flex items-center gap-1.5 rounded-lg border border-ps-border px-3 py-1.5 text-xs text-ps-body hover:bg-ps-bg">
            <Download size={12} /> Download
          </Button>
          <span className="min-w-0 break-all">{f.name} · {count(f.documents, one, many)} under {f.gstin}</span>
        </div>
      ))}
      {left.length > 0 && (
        <div className="space-y-1">
          <p className="text-xs font-medium text-state-attention">
            {count(left.length, `${one} was`, `${many} were`)} left out. Correct what is listed and make the file again.
          </p>
          <ul className="space-y-1 text-xs text-ps-body">
            {left.map((d) => (
              <li key={d.id}>
                {name(d)}
                <ul className="list-disc pl-4 text-ps-label">{d.problems.map((p) => <li key={p}>{p}</li>)}</ul>
              </li>
            ))}
          </ul>
        </div>
      )}
      {made.files.length > 0 && <p className="text-xs text-ps-hint">{made.not_proven}</p>}
    </div>
  );
}
