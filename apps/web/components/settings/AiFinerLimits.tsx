"use client";

/**
 * A monthly AI limit for one person or one feature, on `/settings/ai` (POST-B-086).
 *
 * The rows are the server's: every active member and every named feature, with what each has used this month and the limit it is held to, if any.
 * A limit here is asked beside the firm's own and whichever is spent first refuses, so it can only be the tighter one. An empty box is no limit, and
 * clearing both boxes takes the limit away. A name with no figure against it has used nothing this month; the server says so, not this screen.
 */
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Input } from "@/components/ui/field";
import { api, type AiFinerLine } from "@/lib/api/index";
import { failureSentence } from "@/lib/api/failureSentence";
import { NOT_A_LIMIT, count, parseLimit } from "./aiLimitText";

type Kind = "member" | "feature";

/** "1,200 of 5,000 tokens · 3 pages": what was used, and of how much where a limit is set. */
function used(line: AiFinerLine): string {
  const part = (p: AiFinerLine["tokens"], unit: string) => p.limit != null ? `${count(p.used)} of ${count(p.limit)} ${unit}` : `${count(p.used)} ${unit}`;
  return `${part(line.tokens, "tokens")} · ${part(line.pages, "pages")}`;
}

export function AiFinerLimits({ kind, title, lines, onSaved }: { kind: Kind; title: string; lines: AiFinerLine[]; onSaved: (answer: unknown) => void }) {
  const [open, setOpen] = useState<string | null>(null);
  const [tokenText, setTokenText] = useState("");
  const [pageText, setPageText] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function start(line: AiFinerLine) {
    setOpen(line.key);
    setError(null);
    setTokenText(line.limits.monthly_tokens != null ? String(line.limits.monthly_tokens) : "");
    setPageText(line.limits.monthly_pages != null ? String(line.limits.monthly_pages) : "");
  }

  async function save(line: AiFinerLine) {
    if (saving) return;
    const tokens = parseLimit(tokenText);
    const pages = parseLimit(pageText);
    if (!tokens.ok || !pages.ok) { setError(NOT_A_LIMIT); return; }
    setSaving(true);
    setError(null);
    try {
      const res = await api.aiStatus.setLimit(kind === "member" ? { member_id: line.key } : { feature: line.key }, tokens.value, pages.value);
      if (!res.success) { setError(res.error || "The limit could not be saved."); return; }
      setOpen(null);
      onSaved(res.data);
    } catch (e) {
      setError(failureSentence(e, "The limit could not be saved."));
    } finally {
      setSaving(false);
    }
  }

  return (
    <details className="rounded-xl border border-ps-border bg-white shadow-sm">
      <summary className="cursor-pointer px-4 py-3 text-sm font-medium text-ps-ink">
        {title}{lines.some((l) => l.reached) ? <span className="text-state-problem"> · a limit is reached</span> : null}
      </summary>
      <ul className="divide-y divide-ps-border border-t border-ps-border">
        {lines.map((line) => (
          <li key={line.key} className="px-4 py-3">
            <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
              <div className="min-w-0">
                <div className="text-sm text-ps-ink">{line.label}</div>
                <div className="text-xs tabular-nums text-ps-label">
                  {used(line)}{line.reached ? <span className="text-state-problem"> · reached</span> : null}
                </div>
              </div>
              {open === line.key ? null : (
                <Button variant="secondary" size="sm" disabled={saving} onClick={() => start(line)}
                        aria-label={`${line.limits.monthly_tokens != null || line.limits.monthly_pages != null ? "Change" : "Set"} the limit for ${line.label}`}>
                  {line.limits.monthly_tokens != null || line.limits.monthly_pages != null ? "Change limit" : "Set a limit"}
                </Button>
              )}
            </div>
            {open === line.key && (
              <div className="mt-3 space-y-3">
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <label className="block text-xs font-medium text-ps-label">
                    Monthly token limit
                    <Input inputMode="numeric" autoComplete="off" value={tokenText} onChange={(e) => setTokenText(e.target.value)}
                           placeholder="No limit" className="mt-1" />
                  </label>
                  <label className="block text-xs font-medium text-ps-label">
                    Monthly page limit
                    <Input inputMode="numeric" autoComplete="off" value={pageText} onChange={(e) => setPageText(e.target.value)}
                           placeholder="No limit" className="mt-1" />
                  </label>
                </div>
                {error && <Callout tone="problem">{error}</Callout>}
                <div className="flex flex-wrap gap-2">
                  <Button size="sm" disabled={saving} onClick={() => save(line)}>{saving ? "Saving…" : "Save limit"}</Button>
                  <Button variant="secondary" size="sm" disabled={saving} onClick={() => setOpen(null)}>Cancel</Button>
                </div>
              </div>
            )}
          </li>
        ))}
      </ul>
    </details>
  );
}
