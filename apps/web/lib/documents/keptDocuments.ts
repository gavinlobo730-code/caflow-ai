/** A document kept with a record: a link somebody gave, or a file in the practice's document store named by its id (`domain/attachments.py`). A
 *  stored file's own link is signed and expires within the hour, so it is asked for when somebody opens it and is never what is kept. */
export interface KeptDocument { name: string; url?: string | null; document_id?: string | null }

/** What the save sends: the name with the link or the id, and nothing else a reading may have carried. */
export function documentsToSend(kept: readonly KeptDocument[]): KeptDocument[] {
  return kept.map((d) => (d.document_id ? { name: d.name, document_id: d.document_id } : { name: d.name, url: d.url }));
}
