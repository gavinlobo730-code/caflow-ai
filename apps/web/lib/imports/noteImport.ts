/**
 * A credit or debit note import whose rates include GST (POST-A-587 (2)). The note's own create route works each line's rate
 * back on the server when asked (`?rates_include_gst=true`) and answers with a sentence for every line no rate reaches
 * exactly (`import_notes`); this builds the address and reads those sentences, and works nothing out.
 */
export function noteCreatePath(base: string, ratesIncludeGst: boolean): string {
  return ratesIncludeGst ? `${base}?rates_include_gst=true` : base;
}

/** The work-back sentences in a note create's answer, or none. A sentence that is not text is not shown. */
export function importNotesOf(data: unknown): string[] {
  if (!data || typeof data !== "object") return [];
  const notes = (data as { import_notes?: unknown }).import_notes;
  return Array.isArray(notes) ? notes.filter((n): n is string => typeof n === "string" && n.trim() !== "") : [];
}
