"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Send, Plus, Pencil, Trash2, Check, X, Sparkles } from "lucide-react";
import { api } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { AiDisclosure } from "@/components/ai/AiDisclosure";
import { ReplyText } from "@/components/ai/ReplyText";
import { formatPaise } from "@/lib/services/formatting";
import { fyRangeFor } from "@/lib/dates/periods";
import { todayIstISO } from "@/lib/dates/format";
import { getCurrentFinancialYear } from "@/lib/workspace/ClientNavContext";
import { arrayOrEmpty } from "@/lib/api/shape";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";

const USER_BUBBLE = "bg-brand text-white";
const AI_BUBBLE = "border border-ps-border bg-ps-bg text-ps-ink";

/**
 * The AI inside a client's workspace (POST-A-677, the owner's design of 7-12-2026, IST). It reads this client's data only:
 * the outstanding work and the books' own totals for the year to date, which the server puts in the prompt. Its chats are
 * kept on the server, the person's own, named from their first question, with Rename and Delete; they survive a new chat,
 * another computer and a private window. The key figures beside the chat are the statements' own totals, read from the
 * server; nothing is added up here.
 */

interface Conv { id: string; title: string; last_message_at?: string | null }
interface Turn { role: "user" | "assistant"; content: string }
interface Figures { revenue: number | null; net: number | null; assets: number | null; failed: boolean }

const failure = (e: unknown, fallback: string) => (e instanceof Error && e.message ? e.message : fallback);

export function ClientAiChat({ clientId }: { clientId: string }) {
  const [convs, setConvs] = useState<Conv[] | null>(null);
  const [listError, setListError] = useState<string | null>(null);
  const [active, setActive] = useState<string | null>(null);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [renaming, setRenaming] = useState<{ id: string; title: string } | null>(null);
  const [figures, setFigures] = useState<Figures | null>(null);
  const endRef = useRef<HTMLDivElement>(null);
  const fy = getCurrentFinancialYear();

  const loadList = useCallback(async () => {
    try {
      const res = (await api.copilotV2.listConversations({ context_id: clientId, limit: "50" })) as { data?: { conversations?: Conv[] } };
      setConvs(Array.isArray(res.data?.conversations) ? res.data!.conversations! : []);
      setListError(null);
    } catch (e) {
      setListError(failure(e, "Your chats about this client could not be read."));
    }
  }, [clientId]);

  useEffect(() => { setActive(null); setTurns([]); loadList(); }, [clientId, loadList]);

  useEffect(() => {
    let live = true;
    const { start } = fyRangeFor(fy);
    const end = todayIstISO();
    Promise.allSettled([
      api.accounting.profitLoss({ basis: "accrual", start_date: start, end_date: end, client_id: clientId }),
      api.accounting.balanceSheet({ basis: "accrual", as_of_date: end, client_id: clientId }),
    ]).then(([pl, bs]) => {
      if (!live) return;
      const plData = pl.status === "fulfilled" ? (pl.value as { success?: boolean; data?: { revenue?: { total_paise?: number }; net_profit_paise?: number } }) : null;
      const bsData = bs.status === "fulfilled" ? (bs.value as { success?: boolean; data?: { total_assets_paise?: number } }) : null;
      const plOk = !!plData?.success && !!plData.data;
      const bsOk = !!bsData?.success && !!bsData.data;
      setFigures({
        revenue: plOk ? plData!.data!.revenue?.total_paise ?? null : null,
        net: plOk ? plData!.data!.net_profit_paise ?? null : null,
        assets: bsOk ? bsData!.data!.total_assets_paise ?? null : null,
        failed: !plOk || !bsOk,
      });
    });
    return () => { live = false; };
  }, [clientId, fy]);

  useEffect(() => { endRef.current?.scrollIntoView({ block: "end" }); }, [turns, sending]);

  const open = async (id: string) => {
    setActive(id); setError(null);
    try {
      const res = (await api.copilotV2.getConversation(id)) as { data?: { messages?: unknown } };
      setTurns(arrayOrEmpty<Turn>(res.data?.messages).filter((m) => m.role === "user" || m.role === "assistant"));
    } catch (e) {
      setError(failure(e, "This chat could not be opened."));
    }
  };

  const startNew = () => { setActive(null); setTurns([]); setError(null); };

  const send = async () => {
    const question = input.trim();
    if (!question || sending) return;
    setSending(true); setError(null);
    setTurns((t) => [...t, { role: "user", content: question }]);
    setInput("");
    try {
      const res = (await api.assistant.ask({ question, client_id: clientId, ...(active ? { conversation_id: active } : {}) })) as
        { success?: boolean; data?: { answer?: string; conversation_id?: string } | null; error?: string | null };
      const answer = res.success && typeof res.data?.answer === "string" ? res.data.answer : "";
      if (!answer) throw new Error(res.error || "The AI did not answer.");
      const reply: Turn = { role: "assistant", content: answer };
      setTurns((t) => [...t, reply]);
      const kept = res.data?.conversation_id;
      if (kept && kept !== active) setActive(kept);
      loadList();
    } catch (e) {
      setTurns((t) => t.slice(0, -1));
      setInput(question);
      setError(`Not answered: ${failure(e, "the request failed.")}`);
    } finally {
      setSending(false);
    }
  };

  const rename = async () => {
    if (!renaming) return;
    const title = renaming.title.trim();
    if (!title) { setRenaming(null); return; }
    setBusy(true);
    try {
      await api.copilotV2.renameConversation(renaming.id, title);
      setRenaming(null);
      loadList();
    } catch (e) {
      setError(`The chat was not renamed: ${failure(e, "the request failed.")}`);
    } finally { setBusy(false); }
  };

  const remove = async (c: Conv) => {
    if (!(await confirmDialog({ title: "Delete this chat?", message: `"${c.title}" and every message in it are deleted. This cannot be undone.`, danger: true }))) return;
    setBusy(true);
    try {
      await api.copilotV2.deleteConversation(c.id);
      if (active === c.id) startNew();
      loadList();
    } catch (e) {
      setError(`The chat was not deleted: ${failure(e, "the request failed.")}`);
    } finally { setBusy(false); }
  };

  const figure = (paise: number | null) => (paise === null ? "—" : formatPaise(paise));

  return (
    <div className="flex flex-col gap-4 lg:flex-row lg:items-start">
      <aside aria-label="Your chats about this client" className="rounded-xl border border-ps-border bg-white p-3 shadow-sm lg:w-60 lg:shrink-0">
        <Button type="button" onClick={startNew} disabled={sending} className="w-full justify-center gap-1.5 text-xs"><Plus size={13} /> New chat</Button>
        <div className="mt-3 space-y-1 max-lg:max-h-48 max-lg:overflow-y-auto">
          {listError ? <p className="px-1 text-xs text-state-problem">{listError}</p>
            : convs === null ? <LoadingRegion label="Reading your chats"><SkeletonText lines={3} /></LoadingRegion>
            : convs.length === 0 ? <p className="px-1 text-xs text-ps-hint">Your chats about this client appear here. Ask a question to start one.</p>
            : convs.map((c) => renaming?.id === c.id ? (
              <form key={c.id} className="flex items-center gap-1" onSubmit={(e) => { e.preventDefault(); rename(); }}>
                <input autoFocus value={renaming.title} maxLength={120} aria-label="Name of this chat"
                  onChange={(e) => setRenaming({ id: c.id, title: e.target.value })}
                  onKeyDown={(e) => { if (e.key === "Escape") setRenaming(null); }}
                  className="min-w-0 flex-1 rounded border border-ps-border px-2 py-1 text-xs focus:outline-none focus:ring-2 focus:ring-brand" />
                <Button type="submit" variant="plain" size="none" disabled={busy} aria-label="Keep this name" className="p-1 text-ps-label"><Check size={13} /></Button>
                <Button type="button" variant="plain" size="none" onClick={() => setRenaming(null)} aria-label="Leave the name as it was" className="p-1 text-ps-label"><X size={13} /></Button>
              </form>
            ) : (
              <div key={c.id} className="group relative">
                <button type="button" onClick={() => open(c.id)} disabled={sending}
                  className={`w-full rounded-lg px-2.5 py-2 pr-14 text-left text-xs ${active === c.id ? "bg-brand-surface text-brand" : "text-ps-body hover:bg-ps-bg"}`}>
                  <span className="line-clamp-2">{c.title}</span>
                </button>
                <Button variant="plain" size="none" disabled={busy} onClick={() => setRenaming({ id: c.id, title: c.title })}
                  aria-label={`Rename the chat "${c.title}"`} title="Rename this chat"
                  className="absolute right-7 top-1.5 p-1 text-ps-hint opacity-0 group-hover:opacity-100 focus:opacity-100 hover:text-ps-ink [@media(pointer:coarse)]:opacity-100"><Pencil size={12} /></Button>
                <Button variant="plain" size="none" disabled={busy} onClick={() => remove(c)}
                  aria-label={`Delete the chat "${c.title}"`} title="Delete this chat"
                  className="absolute right-1 top-1.5 p-1 text-ps-hint opacity-0 group-hover:opacity-100 focus:opacity-100 hover:text-state-problem [@media(pointer:coarse)]:opacity-100"><Trash2 size={12} /></Button>
              </div>
            ))}
        </div>
      </aside>

      <section aria-label="Chat" className="min-w-0 flex-1 rounded-xl border border-ps-border bg-white shadow-sm">
        <div className="max-h-[60vh] min-h-[16rem] space-y-3 overflow-y-auto p-4">
          {turns.length === 0 && !sending && (
            <div className="py-8 text-center text-ps-hint">
              <Sparkles size={20} className="mx-auto mb-2 text-brand" aria-hidden />
              <p className="text-sm font-medium text-ps-ink">Ask about this client</p>
              <p className="mt-1 text-xs">For example: what is the profit this year, what is still to be filed, who owes the most.</p>
            </div>
          )}
          {turns.map((t, i) => (
            <div key={i} className={`flex ${t.role === "user" ? "justify-end" : "justify-start"}`}>
              <div className={`max-w-[85%] rounded-xl px-3.5 py-2.5 text-sm leading-relaxed ${t.role === "user" ? USER_BUBBLE : AI_BUBBLE}`}>
                {t.role === "assistant" ? <ReplyText text={t.content} /> : <span className="whitespace-pre-wrap">{t.content}</span>}
              </div>
            </div>
          ))}
          {sending && <p className="text-xs text-ps-hint" role="status">PracticeSync AI is answering…</p>}
          <div ref={endRef} />
        </div>
        <div className="border-t border-ps-border p-3">
          {error && <Callout tone="problem" className="mb-2">{error}</Callout>}
          <AiDisclosure surface="assistant" className="mb-2" />
          <p className="mb-2 text-3xs text-ps-hint">
            Sent with your question: this client&apos;s outstanding work in each module and the books&apos; totals for the year to
            date. No client name, document, ledger line, employee record, GSTIN or PAN is sent.
          </p>
          <form className="flex items-end gap-2" onSubmit={(e) => { e.preventDefault(); send(); }}>
            <textarea aria-label="Your question about this client" value={input} rows={2} maxLength={4000}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } }}
              className="min-w-0 flex-1 resize-none rounded-lg border border-ps-border px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-brand" />
            <Button type="submit" disabled={sending || !input.trim()} aria-label="Ask" className="gap-1.5"><Send size={14} /> Ask</Button>
          </form>
        </div>
      </section>

      <aside aria-label="Key figures" className="rounded-xl border border-ps-border bg-white p-4 shadow-sm lg:w-56 lg:shrink-0">
        <p className="text-xs font-semibold text-ps-ink">Key figures</p>
        <p className="mt-0.5 text-3xs text-ps-hint">FY {fy} to date, from the books. The AI is given these same totals.</p>
        {figures === null ? <LoadingRegion label="Reading the books" className="mt-3"><SkeletonText lines={3} /></LoadingRegion> : (
          <dl className="mt-3 space-y-2 text-xs">
            <div><dt className="text-ps-label">Revenue</dt><dd className="font-mono text-sm text-ps-ink">{figure(figures.revenue)}</dd></div>
            <div><dt className="text-ps-label">{figures.net !== null && figures.net < 0 ? "Net loss" : "Net profit"}</dt>
              <dd className="font-mono text-sm text-ps-ink">{figure(figures.net === null ? null : Math.abs(figures.net))}</dd></div>
            <div><dt className="text-ps-label">Total assets</dt><dd className="font-mono text-sm text-ps-ink">{figure(figures.assets)}</dd></div>
            {figures.failed && <p className="text-3xs text-state-attention">A statement could not be read just now; a dash is not a nil.</p>}
          </dl>
        )}
      </aside>
    </div>
  );
}
