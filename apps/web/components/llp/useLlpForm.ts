"use client";

/** One year of one form: read when the year changes, and saved whole, the server answering with the form as it then stands (POST-A-614). */
import { useCallback, useEffect, useRef, useState } from "react";
import { LLP, readLlp } from "@/lib/llp/llpAnnual";

export function useLlpForm<T>(clientId: string, path: "form-8" | "form-11", year: string, shape: (data: unknown) => T | null) {
  const [form, setForm] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const latest = useRef(0);
  const shaped = useRef(shape);
  shaped.current = shape;
  const at = LLP[path](clientId, year);

  const load = useCallback(async () => {
    const mine = ++latest.current;
    setForm(null); setError(null);
    try {
      const got = shaped.current(await readLlp(at));
      if (mine !== latest.current) return;
      if (got) setForm(got); else setError("The form came back in a shape this screen cannot read.");
    } catch (e) { if (mine === latest.current) setError(e instanceof Error ? e.message : "The form could not be read."); }
  }, [at]);
  useEffect(() => { load(); }, [load]);

  /** Sends what `send` sends, which each panel writes out so that it is held to its own form. Null when it was saved, else the sentence to show. */
  const save = useCallback(async (send: () => Promise<unknown>): Promise<string | null> => {
    const mine = ++latest.current;
    setSaving(true);
    try {
      const got = shaped.current(await send());
      if (got && mine === latest.current) setForm(got);
      return null;
    } catch (e) { return e instanceof Error ? e.message : "That did not save."; }
    finally { setSaving(false); }
  }, []);

  return { form, error, saving, load, save };
}
