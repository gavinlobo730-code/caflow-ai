import { formatWhole } from "@/lib/money/format";
import { getSupabaseClient } from "@/lib/supabase/client";
import type { TeamWorkload, ApiResponse } from "@/lib/types";
import { doingOf, fetchBounded, jsonPlain, type UntypedJson } from "@/lib/api/failureSentence";
import { errorMessage } from "@/lib/api";

const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

async function apiFetch<T>(path: string, init?: RequestInit): Promise<ApiResponse<T>> {
  const { data: { session } } = await getSupabaseClient().auth.getSession();
  const doing = doingOf(init?.method);
  const res = await fetchBounded(`${API}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(session?.access_token ? { Authorization: `Bearer ${session.access_token}` } : {}),
      ...(init?.headers ?? {}),
    },
  }, doing);
  // A failed status is read by lib/api's `errorMessage`, the one reader of a refusal: FastAPI's `{detail}` carries no `error`, so the
  // server's sentence was lost and the screen said its own fallback or nothing (POST-A-650).
  // `data` is null on a refusal, as the house envelope has it; the type says `T` because every caller asks `success` first.
  if (!res.ok) return { success: false, data: null as unknown as T, error: await errorMessage(res) };
  return jsonPlain<UntypedJson>(res, doing);
}

export async function getTeamWorkload(): Promise<TeamWorkload> {
  const resp = await apiFetch<TeamWorkload>("/api/workload");
  if (!resp.success) throw new Error(resp.error ?? "Failed to load workload");
  return resp.data;
}

/**
 * A whole-rupee figure, for a dashboard tile where the paise are noise.
 *
 * DELEGATES to `lib/money/format.formatWhole`, which differs from this body in
 * one way that matters: it does not ROUND. This one did, so ₹1,23,456.50 came
 * out ₹1,23,457 — a second implementation of a rounding rule, disagreeing with
 * CGST §170 (half rounded up, `domain/gst/money.py`) at exactly the value it is
 * most often asked about. A figure carrying paise now renders WITH them, so
 * the row stands out instead of quietly differing from what will be filed.
 */
export function formatRupees(paise: number | string | null | undefined): string {
  return formatWhole(paise);
}

export function formatHours(minutes: number): string {
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  if (h === 0) return `${m}m`;
  return m > 0 ? `${h}h ${m}m` : `${h}h`;
}
