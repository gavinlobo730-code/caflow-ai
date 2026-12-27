/** The folders a list of documents is filed in (POST-A-203). A folder is a label within one client, so the same name in two clients is two folders. */
type Filed = { client_id?: string | null; folder?: string | null };

/** Every folder name in the list, once, in order. */
export function foldersInUse(docs: Filed[]): string[] {
  return Array.from(new Set(docs.map((d) => d.folder).filter((f): f is string => Boolean(f)))).sort((a, b) => a.localeCompare(b));
}

/** The folder names each client already has. */
export function foldersByClient(docs: Filed[]): Record<string, string[]> {
  const by: Record<string, Filed[]> = {};
  for (const d of docs) if (d.client_id) (by[d.client_id] ??= []).push(d);
  return Object.fromEntries(Object.entries(by).map(([client, mine]) => [client, foldersInUse(mine)]));
}
