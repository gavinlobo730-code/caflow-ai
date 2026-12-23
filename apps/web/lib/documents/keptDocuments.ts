import { readField } from "../drafts/unsentDraft.ts";

/** A document kept with a record: a link somebody gave, or a file in the practice's document store named by its id (`domain/attachments.py`). A
 *  stored file's own link is signed and expires within the hour, so it is asked for when somebody opens it and is never what is kept. */
export interface KeptDocument { name: string; url?: string | null; document_id?: string | null }

/** One kept document read back out of a stored draft, or null where it is neither a link nor a stored file with a name. */
export function keptDocumentOf(raw: unknown): KeptDocument | null {
  const r = readField.record(raw);
  const name = readField.string(r?.name, 255);
  const id = readField.string(r?.document_id, 100);
  const url = readField.string(r?.url, 2_048);
  if (!name) return null;
  if (id) return { name, document_id: id };
  // Only a web address a person could have typed: anything else is not one these forms accept, and a restored one would be opened on a click.
  return url && /^https?:\/\//i.test(url) ? { name, url } : null;
}

/** What the save sends: the name with the link or the id, and nothing else a reading may have carried. */
export function documentsToSend(kept: readonly KeptDocument[]): KeptDocument[] {
  return kept.map((d) => (d.document_id ? { name: d.name, document_id: d.document_id } : { name: d.name, url: d.url }));
}
