/**
 * The clients a Partner has made read-only for the signed-in person (POST-B-345): served on GET /api/identity/permissions as
 * `read_only_clients`. A read-only member reads the client and changes nothing in it; the server refuses every change in words, and
 * this is only so a client's own pages can say so first instead of offering a button that will be refused.
 *
 * Read at most once a minute per tab: a Partner's change reaches an open tab within a minute, and a page that opens ten client
 * sections does not ask ten times. A failed read is "not known" (null), never "none read-only": the banner then says nothing and the
 * server's refusal still stands.
 */
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { arrayOrEmpty } from "@/lib/api/shape";

const FRESH_FOR_MS = 60_000;
let cached: { at: number; ids: Promise<Set<string> | null> } | null = null;

export function readOnlyClientIds(now: number = Date.now()): Promise<Set<string> | null> {
  if (cached && now - cached.at < FRESH_FOR_MS) return cached.ids;
  const ids = api.identity.myPermissions()
    .then((res) => (res?.success ? new Set(arrayOrEmpty<string>(res.data?.read_only_clients)) : null))
    .catch(() => {
      // Not read: "not known", so the banner says nothing. The server's refusal of a change still stands, in its own words.
      return null;
    });
  cached = { at: now, ids };
  return ids;
}

/** Whether this client is read-only for the person: true, false, or null while not known. */
export function useReadOnlyClient(clientId: string | null | undefined): boolean | null {
  const [readOnly, setReadOnly] = useState<boolean | null>(null);
  useEffect(() => {
    let live = true;
    if (!clientId) { setReadOnly(null); return; }
    readOnlyClientIds().then((ids) => { if (live) setReadOnly(ids === null ? null : ids.has(clientId)); });
    return () => { live = false; };
  }, [clientId]);
  return readOnly;
}
