import { Callout } from "@/components/ui/callout";

/** What the tax on a sale depends on and nobody has said, in the server's own sentences. There is no gain, rate or tax beside it until it is answered. */
export function GainQuestions({ questions, heldFor }: { questions: readonly string[]; heldFor?: number | null }) {
  if (questions.length === 0) return null;
  return (
    <Callout tone="attention" title="Answer this first. The tax on this sale depends on it, so no figure is shown.">
      <ul className="space-y-1.5">{questions.map(q => <li key={q}>{q}</li>)}</ul>
      {heldFor != null && <p className="mt-1.5">Held for {heldFor} months.</p>}
    </Callout>
  );
}
