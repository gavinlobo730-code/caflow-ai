import { Callout } from "@/components/ui/callout";

/** What a report leaves out because part of its time is entries brought in from the client's old books and not documents here (POST-A-945). The sentence is the
 *  server's; nothing is drawn where it sent none. */
export function OldBooksNote({ note, className }: { note: unknown; className?: string }) {
  return typeof note === "string" && note ? <Callout tone="attention" className={className}>{note}</Callout> : null;
}
