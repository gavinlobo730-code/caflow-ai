/**
 * What a save will do, asked of the server while the form is being filled (POST-A-957).
 *
 * One request 400ms after the last edit. The answer is the server's own working or its refusal in words, and one that arrives after another edit is
 * dropped: every edit makes the answer on its way an answer to another question.
 */
import { useEffect, useRef, useState } from "react";
import { apiCall, getAuthToken } from "@/lib/invoices/shared";

export interface Preview<T> { data: T | null; loading: boolean; error: string | null }

const DEBOUNCE_MS = 400;

/** `body` is what the save would send, or null while the form is not ready to be asked about. */
export function useServerPreview<T>(path: string, body: Record<string, unknown> | null, failed: string): Preview<T> {
  const [state, setState] = useState<Preview<T>>({ data: null, loading: false, error: null });
  const seq = useRef(0);
  const key = body === null ? "" : JSON.stringify(body);

  useEffect(() => {
    const mine = ++seq.current;
    if (!key) { setState({ data: null, loading: false, error: null }); return; }
    setState((s) => ({ ...s, loading: true, error: null }));
    const timer = setTimeout(async () => {
      let next: Preview<T>;
      try {
        const res = await apiCall(path, "POST", JSON.parse(key), await getAuthToken());
        next = res.success ? { data: (res.data as T | null) ?? null, loading: false, error: null } : { data: null, loading: false, error: res.error ?? failed };
      } catch (e) {
        // A refusal is the useful answer: the save would refuse in the same words.
        next = { data: null, loading: false, error: e instanceof Error ? e.message : failed };
      }
      if (mine === seq.current) setState(next);
    }, DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [path, key, failed]);

  return state;
}
