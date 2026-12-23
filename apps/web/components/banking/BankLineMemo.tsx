"use client";

/**
 * The CA's own words on one bank line (POST-B-229).
 *
 * The bank's narration is the bank's and stays as it came. This is a note beside it, and with the tick it becomes the voucher's narration when
 * the line is passed. On a line already in the books the voucher keeps its narration, so there is no tick, and the server's sentence says so.
 */
import { useState } from "react";
import { api } from "@/lib/api";
import { failureSentence } from "@/lib/api/failureSentence";
import { Button } from "@/components/ui/button";

export interface MemoAnswer { memo: string | null; memo_is_narration: boolean; note: string | null }

export function BankLineMemo({ txnId, memo, isNarration, posted, onSaved }: {
  txnId: string;
  memo: string | null;
  isNarration: boolean;
  /** In the books: the note can still change and the voucher cannot. */
  posted: boolean;
  onSaved: (answer: MemoAnswer) => void;
}) {
  const [text, setText] = useState(memo ?? "");
  const [tick, setTick] = useState(isNarration);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const changed = text.trim() !== (memo ?? "") || (!posted && tick !== isNarration);

  async function save() {
    setSaving(true);
    setError(null);
    try {
      const res = await api.banking.setMemo(txnId, { memo: text.trim() || null, use_as_narration: tick });
      if (!res.success || !res.data) throw new Error(res.error || "The memo was not saved.");
      setText(res.data.memo ?? "");
      setTick(res.data.memo_is_narration);
      setNote(res.data.note);
      onSaved(res.data);
    } catch (e) {
      setError(failureSentence(e, "The memo was not saved."));
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="space-y-1.5">
      <label className="block text-2xs font-medium text-ps-label">
        Your memo
        <textarea value={text} rows={2} maxLength={500} disabled={saving} onChange={(e) => setText(e.target.value)}
          placeholder="What this was for, in your own words"
          className="mt-1 block w-full rounded-lg border border-ps-border px-2 py-1.5 text-xs font-normal text-ps-body" />
      </label>
      <div className="flex flex-wrap items-center gap-3">
        {!posted && (
          <label className="flex items-center gap-1.5 text-xs text-ps-label">
            <input type="checkbox" checked={tick} disabled={saving} onChange={(e) => setTick(e.target.checked)}
              className="h-3.5 w-3.5 rounded border-ps-disabled" />
            Use it as the voucher&apos;s narration
          </label>
        )}
        {changed && (
          <Button variant="plain" size="none" onClick={save} disabled={saving}
            className="rounded-lg border border-ps-disabled bg-white px-2.5 py-1 text-2xs font-medium text-ps-body hover:bg-ps-muted disabled:opacity-50">
            {saving ? "Saving…" : "Save memo"}
          </Button>
        )}
      </div>
      {note && <p className="text-3xs text-ps-hint">{note}</p>}
      {error && <p role="alert" className="text-2xs text-state-problem">{error}</p>}
    </section>
  );
}
