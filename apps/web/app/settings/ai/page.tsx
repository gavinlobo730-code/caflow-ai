"use client";

/**
 * Is the AI answering? — the screen that ends "nobody can say" (ai-06) — and, below the
 * providers, what the firm's AI use came to and the allowance it is held to
 * (`components/settings/AiUsagePanel`, ai-17).
 *
 * WHAT WAS WRONG
 *   The Groq default was changed on 29-09-2026 after a live `model_not_found`, to
 *   a name nobody had called, and no successful live call was recorded anywhere.
 *   The assistant, the invoice reader and the copilot all depend on it, and the
 *   first person to find out whether it worked would have been a CA in front of a
 *   client. This page says what each provider has been SEEN to do, in words, and
 *   has one button that asks.
 *
 * WHAT IT DOES NOT DO — and says
 *   It does not decide anything. Every word, label and tone is the server's
 *   (`/api/ai-status`), including the sentence for a failure; the browser holds no
 *   vocabulary of statuses. The one thing it is careful about is the difference
 *   between three states that look alike: UNVERIFIED (nobody has asked since the
 *   server started — NOT a fault), FAILING (the last attempt did not answer) and
 *   a history that could not be READ (which is not an empty history). An unknown
 *   status word is drawn as unverified, never as ok.
 *
 * A CHECK COSTS A REQUEST. "Check now" makes ONE small real call to ONE provider
 * (a failing provider can spend the gateway's forty seconds and `lib/api` gives up
 * at forty-five), so the two providers are asked one after the other and each
 * answer is shown as it arrives. Nothing about any client is sent.
 *
 * Partner only: it reports what the deployment is configured with and spends the
 * firm's AI allowance.
 */
import { useCallback, useEffect, useState } from "react";
import { Cpu, Loader2, RefreshCw } from "lucide-react";
import { Callout } from "@/components/ui/callout";
import { PageHeader } from "@/components/ui/page-header";
import { TableSkeleton } from "@/components/ui/skeleton";
import { AiBooksSwitch } from "@/components/settings/AiBooksSwitch";
import { AiUsagePanel } from "@/components/settings/AiUsagePanel";
import { TechnicalDetails } from "@/components/ai/TechnicalDetails";
import {
  api,
  type AiProbeAnswer,
  type AiProbeResult,
  type AiProviderName,
  type AiProviderState,
  type AiStatus,
} from "@/lib/api/index";
import { arrayOrEmpty, objectOrNull, objectWithLists } from "@/lib/api/shape";
import { formatIstLabelled } from "@/lib/dates/formatIst";
import { Button } from "@/components/ui/button";
import { AI_NAME } from "@/lib/brand";

const CHIP: Record<string, string> = {
  ready: "bg-state-ready-surface text-state-ready",
  problem: "bg-state-problem-surface text-state-problem",
  attention: "bg-state-attention-surface text-state-attention",
  neutral: "bg-ps-bg text-ps-label",
};

function asStatus(data: unknown): AiStatus | null {
  return objectWithLists<AiStatus>(data, "providers", "not_covered");
}

function Fact({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid grid-cols-1 gap-0.5 py-2 sm:grid-cols-[14rem_1fr] sm:gap-3">
      <dt className="text-xs text-ps-label">{label}</dt>
      <dd className="text-sm text-ps-body">{children}</dd>
    </div>
  );
}

function when(at: string | null | undefined): string {
  return formatIstLabelled(at, "never");
}

type Seen = { model?: string | null; at?: string | null; latency_ms?: number | null;
              total_tokens?: number | null } | null | undefined;

/** When, how long and how much. The model code is not here: it is under Technical details (`modelOf`). */
function seen(s: Seen): React.ReactNode {
  if (!s) return <span className="text-ps-label">none</span>;
  return (
    <>
      {when(s.at)}
      {s.latency_ms != null ? <span className="text-ps-label"> · {s.latency_ms} ms</span> : null}
      {/* The size of the exchange in tokens is under Technical details (POST-A-644): a CA reads that it answered and how fast. */}
    </>
  );
}

function modelOf(s: Seen): React.ReactNode {
  return s?.model ? <span className="font-mono">{s.model}</span> : <span className="text-ps-label">none recorded</span>;
}

function ProviderCard({
  p, busy, result, onCheck,
}: {
  p: AiProviderState;
  busy: boolean;
  result: AiProbeResult | null;
  onCheck: () => void;
}) {
  const chip = CHIP[p.status_tone] ?? CHIP.attention;
  const fallbacks = arrayOrEmpty<string>(p.fallback_models);
  const attempt = p.this_process?.last_attempt ?? null;
  const firm = p.this_firm;
  return (
    <section aria-label={`${p.label} status`}
             className="overflow-hidden rounded-xl border border-ps-border bg-white shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-ps-border px-5 py-4">
        <div className="flex items-center gap-2.5">
          <h2 className="text-sm font-semibold text-ps-ink">{p.label}</h2>
          <span className={"rounded-full px-2 py-0.5 text-xs font-medium " + chip}>{p.status_label}</span>
        </div>
        <button type="button" onClick={onCheck} disabled={busy || !p.configured}
                className="inline-flex items-center gap-1.5 rounded-lg bg-gold px-3 py-1.5 text-xs font-medium text-brand-dark hover:bg-gold-hover disabled:opacity-50">
          {busy ? <Loader2 size={13} className="animate-spin" aria-hidden /> : <RefreshCw size={13} aria-hidden />}
          {busy ? "Asking…" : "Check now"}
        </button>
      </div>

      <div className="px-5 py-2">
        {result && (
          <div className="py-2">
            <Callout tone={result.tone ?? "attention"}>
              {result.state === "ok" ? (
                <>
                  {p.label} answered in {result.latency_ms ?? "—"} ms.
                  {result.answered_by && result.answered_by !== result.model
                    ? <> The model it is set to use did not answer; a fallback model did (both are named under Technical details).</>
                    : null}
                </>
              ) : (
                result.sentence ?? "The check did not complete."
              )}
            </Callout>
          </div>
        )}
        <dl className="divide-y divide-ps-border">
          <Fact label="Last answer this server saw">{seen(p.this_process?.last_success)}</Fact>
          <Fact label="Last attempt this server saw">
            {seen(attempt)}
            {attempt && attempt.outcome !== "ok" && attempt.outcome !== "truncated"
              ? <span className="text-state-problem"> · {attempt.outcome}</span> : null}
          </Fact>
          {firm ? (
            <>
              <Fact label="Last answered for this firm">{seen(firm.last_answered)}</Fact>
              <Fact label="Last attempt for this firm">{seen(firm.last_attempt)}</Fact>
            </>
          ) : (
            <Fact label="This firm&apos;s history">
              <span className="text-ps-label">{p.this_firm_unread ?? "Not read."}</span>
            </Fact>
          )}
        </dl>
        <TechnicalDetails>
          <dl className="divide-y divide-ps-border">
            <Fact label="Model asked for"><span className="font-mono">{p.model}</span></Fact>
            <Fact label="Fallback models">
              {fallbacks.length > 0
                ? <span className="font-mono">{fallbacks.join(", ")}</span>
                : <span className="text-ps-label">none configured — if this model is retired, nothing else is tried</span>}
            </Fact>
            {result?.state === "ok" && result.answered_by ? (
              <Fact label="Answered the last check">
                <span className="font-mono">{result.answered_by}</span>
                {result.answered_by !== result.model
                  ? <span className="text-ps-label"> (asked for <span className="font-mono">{result.model}</span>)</span> : null}
              </Fact>
            ) : null}
            {result?.state === "ok" && result.total_tokens != null ? (
              <Fact label="Size of the last check">{result.total_tokens} tokens</Fact>
            ) : null}
            <Fact label="Model of the last answer this server saw">{modelOf(p.this_process?.last_success)}</Fact>
            <Fact label="Model of the last attempt this server saw">{modelOf(attempt)}</Fact>
            {firm ? (
              <>
                <Fact label="Model of the last answer for this firm">{modelOf(firm.last_answered)}</Fact>
                <Fact label="Model of the last attempt for this firm">{modelOf(firm.last_attempt)}</Fact>
              </>
            ) : null}
          </dl>
        </TechnicalDetails>
      </div>
    </section>
  );
}

export default function AiStatusPage() {
  const [status, setStatus] = useState<AiStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<Record<string, boolean>>({});
  const [results, setResults] = useState<Record<string, AiProbeResult | null>>({});

  const load = useCallback(async () => {
    try {
      const res = await api.aiStatus.get();
      if (!res.success) { setError(res.error || "Could not read the AI status."); return; }
      const next = asStatus(res.data);
      if (!next) { setError("The server answered with something unreadable."); return; }
      setError(null);
      setStatus(next);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not read the AI status.");
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  async function check(provider: AiProviderName) {
    setBusy((b) => ({ ...b, [provider]: true }));
    setResults((r) => ({ ...r, [provider]: null }));
    try {
      const res = await api.aiStatus.probe(provider);
      if (!res.success) {
        setError(res.error || "The check could not be run.");
        return;
      }
      const answer = objectOrNull<AiProbeAnswer>(res.data);
      const result = objectOrNull<AiProbeResult>(answer?.result);
      if (!answer || !result) { setError("The server answered with something unreadable."); return; }
      setError(null);
      setResults((r) => ({ ...r, [provider]: result }));
      const next = asStatus(answer.status);
      if (next) setStatus(next);
    } catch (e) {
      // A 429 arrives as a thrown refusal carrying the server's own sentence.
      setError(e instanceof Error ? e.message : "The check could not be run.");
    } finally {
      setBusy((b) => ({ ...b, [provider]: false }));
    }
  }

  async function checkBoth() {
    // One at a time: each can take as long as the gateway's whole budget.
    for (const p of arrayOrEmpty<AiProviderState>(status?.providers)) {
      if (p.configured) await check(p.provider);
    }
  }

  const providers = arrayOrEmpty<AiProviderState>(status?.providers);
  const anyBusy = Object.values(busy).some(Boolean);

  return (
    <>
      <div className="mx-auto max-w-ps-data space-y-4 p-4 sm:p-6">
        <PageHeader
          back={{ href: "/settings", label: "Settings" }}
          icon={<Cpu size={17} className="text-brand" />}
          title={`${AI_NAME} status`}
          subtitle={
            <>
              {AI_NAME} — the assistant, the copilot and the invoice and notice readers — runs on
              the two outside providers named below, outside India. This says whether each is answering.
              &quot;Check now&quot; sends one short fixed request — nothing about any client — and tells
              you in words if it did not answer. The exact models are under Technical details.
            </>
          }
          actions={providers.some((p) => p.configured) && (
            <Button variant="plain" size="none" type="button" onClick={checkBoth} disabled={anyBusy}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-ps-border px-3 py-1.5 text-xs font-medium text-ps-body hover:bg-ps-bg disabled:opacity-50">
              {anyBusy ? <Loader2 size={13} className="animate-spin" aria-hidden /> : <RefreshCw size={13} aria-hidden />}
              Check every provider
            </Button>
          )}
        />

        {error && <Callout tone="problem">{error}</Callout>}

        {!status && !error && <TableSkeleton cols={2} rows={5} />}

        {status && (
          <>
            <div className="space-y-4">
              {providers.map((p) => (
                <ProviderCard key={p.provider} p={p} busy={!!busy[p.provider]}
                              result={results[p.provider] ?? null}
                              onCheck={() => void check(p.provider)} />
              ))}
            </div>
            {arrayOrEmpty<string>(status.not_covered).length > 0 && (
              <Callout tone="note" title="What this does not tell you">
                <ul className="space-y-1.5">
                  {arrayOrEmpty<string>(status.not_covered).map((s, i) => <li key={i}>{s}</li>)}
                </ul>
              </Callout>
            )}
          </>
        )}

        <AiBooksSwitch />
        <AiUsagePanel />
      </div>
    </>
  );
}
