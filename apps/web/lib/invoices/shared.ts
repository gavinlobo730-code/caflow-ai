/**
 * Shared Sales-Invoice primitives for client components. Re-exports the pure domain
 * layer (types, computeGst, state master, badges — see ./gst) and adds the
 * browser-only pieces: the money formatter and the Supabase-authed REST client.
 *
 * Split from ./gst in Batch 3 so the pure layer stays unit-testable under node
 * (no @/ aliases or browser deps), while components keep one import surface here.
 */
import { getSupabaseClient } from "@/lib/supabase/client";
import { formatPaise } from "@/lib/services/formatting";
import { errorMessage } from "@/lib/api";
import { doingOf, fetchBounded, fetchPlain, jsonPlain, REQUEST_BOUND_MS } from "@/lib/api/failureSentence";
import { SAVE_KEY_HEADER } from "@/lib/api/saveKey";

export * from "./gst";

const API = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
export { API };

// ── Money formatter (paise → ₹) ──────────────────────────────────────────────
export function fmt(paise: number): string {
  return paise === 0 ? "—" : formatPaise(paise);
}

// A bulk action can loop hundreds of these calls with a single token fetched
// once at the start — refresh once and retry on 401 rather than surfacing a
// raw "Token expired" mid-batch (see purchases/page.tsx's handleBulkReceive,
// which hit exactly this on a 754-row selection). Safe to retry: a 401 means
// auth rejected the request before any handler ran, so nothing was processed.
async function refreshedAuthToken(): Promise<string | null> {
  const supabase = getSupabaseClient();
  const { data } = await supabase.auth.refreshSession();
  return data.session?.access_token ?? null;
}

/** The bound for a write a dialog holds Close and Cancel over: `lib/api`'s 45 seconds (POST-A-395). A held dialog is safe only over a request that
 *  ends, so its write passes `{ timeoutMs: HELD_DIALOG_MS }`; an answer that does not come in time throws the "it is not known whether it went through"
 *  sentence, like a dropped connection. There is NO default bound: a bulk import may take longer, and that is each caller's decision. */
export const HELD_DIALOG_MS = REQUEST_BOUND_MS;

// ── REST client (Supabase-authed calls to the FastAPI backend) ───────────────
export async function apiCall(
  endpoint: string,
  method: "POST" | "PUT" | "PATCH" | "DELETE",
  body?: unknown,
  token?: string,
  options: { timeoutMs?: number; saveKey?: string } = {},
): Promise<{ success: boolean; data: unknown; error: string | null }> {
  // A connection that drops, or a gateway's page that arrives with a 200, throws the product's sentence (what the request was decides it: POST-A-410, POST-A-406).
  const doing = doingOf(method);
  const doFetch = (t?: string) => fetchPlain(`${API}${endpoint}`, {
    ...(options.timeoutMs ? { signal: AbortSignal.timeout(options.timeoutMs) } : {}),
    method,
    headers: {
      "Content-Type": "application/json",
      ...(t ? { Authorization: `Bearer ${t}` } : {}),
      // A money-document create sends its editor's key, so a second press after a lost answer makes no second document (POST-B-279).
      ...(options.saveKey ? { [SAVE_KEY_HEADER]: options.saveKey } : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
  }, doing);
  let res = await doFetch(token);
  if (res.status === 401) {
    const newToken = await refreshedAuthToken();
    if (newToken && newToken !== token) res = await doFetch(newToken);
  }
  if (!res.ok) {
    return { success: false, data: null, error: await refusalSentence(res) };
  }
  return jsonPlain<{ success: boolean; data: unknown; error: string | null }>(res, doing);
}

/**
 * The sentence a CA is shown for a non-OK response, never the body itself.
 *
 * `apiGet` used to hand back the raw body as `error`, so a 500 reached the
 * screen as `{"success":false,"data":null,"error":"Internal server error"}` —
 * the Cash Book rendered exactly that. One reader for both helpers here: the
 * sentence is pulled out by lib/api's `errorMessage` (FastAPI's `detail` as a
 * string, a validation array or `{message, problems}`, else the envelope's
 * `error`), which is the one parser every `request()` caller already gets.
 *
 * Where it finds no sentence it falls back to the raw body, prefixed
 * `API error <status>` — an HTML page from the proxy, or an envelope whose
 * `error` is null. That prefix is the signal it found nothing, and a plain
 * sentence is shown instead: a status code is worth keeping, a page of markup
 * or JSON is not.
 */
async function refusalSentence(res: Response): Promise<string> {
  const message = await errorMessage(res);
  if (message.startsWith(`API error ${res.status}`)) {
    // a 5xx is worth another try, and so are a 408 (the request took too long) and a 429 (too many requests, as a gateway's own plain-text page says it); any other 4xx will be
    // refused again, and "try again in a moment" is no advice for it
    return res.status >= 500 || res.status === 408 || res.status === 429
      ? `The server could not complete this request (HTTP ${res.status}). Please try again in a moment.`
      : `The server did not accept this request (HTTP ${res.status}).`;
  }
  return message;
}

export async function getAuthToken(): Promise<string> {
  const supabase = getSupabaseClient();
  const { data: { session } } = await supabase.auth.getSession();
  return session?.access_token ?? "";
}

/** `T` is what the route says it answers: `apiGet<Data<"GET /api/…">>`. */
export async function apiGet<T = unknown>(
  endpoint: string,
  token?: string
): Promise<{ success: true; data: T; error: string | null } | { success: false; data: null; error: string | null }> {
  // A read: bounded at lib/api's 45 seconds, as every `request()` read is (POST-A-470).
  const doFetch = (t?: string) => fetchBounded(`${API}${endpoint}`, {
    method: "GET",
    headers: {
      "Content-Type": "application/json",
      ...(t ? { Authorization: `Bearer ${t}` } : {}),
    },
  }, "read");
  let res = await doFetch(token);
  if (res.status === 401) {
    const newToken = await refreshedAuthToken();
    if (newToken && newToken !== token) res = await doFetch(newToken);
  }
  if (!res.ok) {
    return { success: false, data: null, error: await refusalSentence(res) };
  }
  return jsonPlain<{ success: true; data: T; error: string | null }>(res, "read");
}
