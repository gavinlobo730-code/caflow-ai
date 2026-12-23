/**
 * The one sentence said when a file just stored is already among the client's documents (POST-B-329).
 *
 * The server compares the bytes, not the name, and stores the file either way: a CA may want the second copy (the same letter filed in two
 * folders), so this tells and never refuses. A document stored before the server began keeping a fingerprint cannot be compared, so silence is not
 * "this is the only copy" and no screen says it is.
 */
import { formatDate } from "../dates/format.ts";

export interface SameFile {
  id: string;
  file_name: string | null;
  description: string | null;
  created_at: string | null;
}

export function sameFileNotice(same: SameFile[] | null | undefined): { title: string; description: string } | null {
  if (!Array.isArray(same) || same.length === 0) return null;
  const [first] = same;
  const name = first.description || first.file_name || "another document";
  const on = first.created_at ? `, stored on ${formatDate(first.created_at)}` : "";
  return {
    title: "This client already has the same file",
    description: same.length > 1
      ? `It is the same as “${name}”${on}, and ${same.length - 1} more. All of them are kept.`
      : `It is the same as “${name}”${on}. Both are kept.`,
  };
}
