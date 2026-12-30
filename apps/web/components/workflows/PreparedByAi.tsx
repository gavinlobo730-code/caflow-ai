"use client";

/**
 * What the AI prepared for an approval, for a person to read before they answer (POST-A-051). A message can be changed here, and what is sent is what this shows.
 */
import { Field } from "@/components/ui/field";

export interface Prepared {
  kind: "message" | "reading" | "summary";
  subject?: string;
  message?: string;
  purpose?: string;
  asked_for?: string | null;
  written_from?: string;
  /** Each a label and what was read, null where the document does not say. */
  fields?: [string, string | null][];
  text?: string;
  document?: { id?: string; file_name?: string | null };
  messages?: number;
  /** What the person should look at: figures and addresses nobody gave the AI, or a part of a document it did not read. */
  check?: string[];
  changed?: boolean;
}
export interface Words { subject: string; message: string }

const BOX = "w-full rounded-lg border border-ps-border bg-white px-3 py-2 text-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-brand";

function lookAt(p: Prepared): string | null {
  const check = p.check ?? [];
  if (!check.length) return null;
  if (p.kind === "reading") return check.join(" ");
  const given = p.kind === "message" ? "nobody gave them to the AI" : "they were not found in what it read";
  return `Check ${check.join(", ")}: ${check.length === 1 ? given.replace("them", "it").replace("they were", "it was") : given}.`;
}

export function PreparedByAi({ prepared, goesTo, words, onWords }: {
  prepared: Prepared;
  goesTo?: { emails: string[]; why_nobody: string | null } | null;
  /** The message as it stands in the boxes, and what to do as it is changed. Absent where the approval has been answered. */
  words?: Words;
  onWords?: (w: Words) => void;
}) {
  const look = lookAt(prepared);
  const editing = words !== undefined && onWords !== undefined;
  return (
    <div className="mt-3 grid gap-3 rounded-lg border border-ps-border bg-ps-bg p-3 text-sm text-ps-body" data-prepared-by-ai={prepared.kind}>
      <p className="text-xs text-ps-label">
        {prepared.kind === "message" ? "The AI drafted this message." : prepared.kind === "summary" ? "The AI wrote this summary." : "The AI read this from the document."}
        {prepared.document?.file_name ? ` Document: ${prepared.document.file_name}.` : ""}
        {prepared.messages ? ` From the last ${prepared.messages} messages.` : ""}
        {prepared.changed ? " It was changed before it was approved." : ""}
      </p>
      {prepared.kind === "message" && (editing ? (
        <>
          {prepared.purpose === "document_request"
            ? <p>Asks for: <strong>{prepared.asked_for}</strong></p>
            : <Field label="Subject" required><input className={BOX} maxLength={200} value={words.subject} onChange={(e) => onWords({ ...words, subject: e.target.value })} /></Field>}
          <Field label="Message" required><textarea className={BOX} rows={5} maxLength={3000} value={words.message} onChange={(e) => onWords({ ...words, message: e.target.value })} /></Field>
          {goesTo && <p className="text-xs text-ps-label">{goesTo.why_nobody ?? `Approving it sends it to ${goesTo.emails.join(", ")}.`}</p>}
        </>
      ) : (
        <>
          {prepared.purpose === "document_request" ? <p>Asks for: <strong>{prepared.asked_for}</strong></p> : <p className="font-medium">{prepared.subject}</p>}
          <p className="whitespace-pre-line">{prepared.message}</p>
        </>
      ))}
      {prepared.kind === "summary" && <p className="whitespace-pre-line">{prepared.text}</p>}
      {prepared.kind === "reading" && (
        <dl className="grid gap-x-4 gap-y-1 sm:grid-cols-[max-content_1fr]">
          {(prepared.fields ?? []).map(([label, value]) => (
            <div key={label} className="contents">
              <dt className="text-xs text-ps-label">{label}</dt>
              <dd className={value ? "" : "text-ps-hint"}>{value ?? "Not read"}</dd>
            </div>
          ))}
        </dl>
      )}
      {look && <p className="text-xs text-state-attention">{look}</p>}
    </div>
  );
}
