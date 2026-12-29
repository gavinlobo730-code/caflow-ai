"use client";

/**
 * The boxes of a step the AI does (POST-A-051): what it works on, the firm's own words for a message, and who approves. What may be chosen is the server's list
 * (`GET /api/workflows/builder-options`), so nothing is offered that a run could not do.
 */
import { Field } from "@/components/ui/field";
import type { DraftStep } from "@/lib/workflows/builderSteps";

interface Choice { key: string; label: string }
export interface AiChoices {
  read_as: Choice[];
  summary_of: Choice[];
  purposes: Choice[];
  /** The triggers that hand the run a document. */
  document_triggers: string[];
  /** The words a later task or notification may leave to be filled in, and the AI step each comes from. */
  words: { word: string; made_by: string }[];
}

const BOX = "w-full rounded-lg border border-ps-border bg-white px-3 py-2 text-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-brand";
const ASKS: Record<string, string> = { ai_read_document: "Read it as", ai_summary: "Sum up", ai_client_message: "What the message is for" };

/** The hint under a later task's or notification's words where an earlier AI step's words can go in them. */
export function wordsOfEarlierSteps(ai: AiChoices | undefined, earlier: readonly DraftStep[], kind: string): string | undefined {
  if (kind !== "create_task" && kind !== "send_notification") return undefined;
  const words = (ai?.words ?? []).filter((w) => earlier.some((s) => s.kind === w.made_by)).map((w) => w.word);
  return words.length ? `${words.join(" and ")} is filled in with what was approved.` : undefined;
}

export function AiStepFields({ step, choices, trigger, words, onChange }: {
  step: DraftStep; choices: AiChoices | undefined; trigger: string; words: string; onChange: (patch: Partial<DraftStep>) => void;
}) {
  const hasDocument = (choices?.document_triggers ?? []).includes(trigger);
  const offered = step.kind === "ai_read_document" ? choices?.read_as : step.kind === "ai_summary" ? choices?.summary_of : choices?.purposes;
  const needsDocument = step.kind === "ai_read_document" || step.aiAbout === "document";
  return (
    <div className="grid gap-3">
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label={ASKS[step.kind]} required>
          <select className={BOX} value={step.aiAbout} onChange={(e) => onChange({ aiAbout: e.target.value })}>
            <option value="">Choose</option>
            {(offered ?? []).map((c) => <option key={c.key} value={c.key}>{c.label}</option>)}
          </select>
        </Field>
        <Field label="Who approves what the AI prepared">
          <select className={BOX} value={step.approverRole} onChange={(e) => onChange({ approverRole: e.target.value })}>
            <option value="Partner">A Partner</option>
            <option value="Manager">A Manager or a Partner</option>
          </select>
        </Field>
      </div>
      {needsDocument && !hasDocument && (
        <p className="text-xs text-state-attention">This works only in a workflow a document starts. Choose that under What starts it.</p>
      )}
      {step.kind === "ai_client_message" && step.aiAbout === "document_request" && (
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Which document" required>
            <input className={BOX} value={step.title} maxLength={200} onChange={(e) => onChange({ title: e.target.value })} />
          </Field>
          <Field label="Days to send it in" hint="Optional.">
            <input className={BOX} inputMode="numeric" value={step.dueInDays} onChange={(e) => onChange({ dueInDays: e.target.value })} />
          </Field>
        </div>
      )}
      {step.kind === "ai_client_message" && (
        <Field label="What it should say, in your own words" required hint={`The run fills in ${words}.`}>
          <textarea className={BOX} rows={2} maxLength={1000} value={step.description} onChange={(e) => onChange({ description: e.target.value })} />
        </Field>
      )}
      <p className="text-xs text-ps-hint">
        {step.kind === "ai_client_message"
          ? "The AI writes the message a minute or two after the run reaches this step. Nothing is sent until it is approved on the Approvals page, where the words can be changed."
          : "It happens a minute or two after the run reaches this step. The steps after it wait until what the AI prepared is approved on the Approvals page."}
      </p>
    </div>
  );
}
