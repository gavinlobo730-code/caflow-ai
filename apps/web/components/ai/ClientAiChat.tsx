"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { Pencil, Trash2, Check, X } from "lucide-react";
import { usePermissions } from "@/lib/auth/AuthContext";
import { api } from "@/lib/api";
import { PLACEHOLDER_CLIENT_ID } from "@/lib/workspace/clientGate";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { AiDisclosure } from "@/components/ai/AiDisclosure";
import { ReplyText } from "@/components/ai/ReplyText";
import { LawQuoted } from "@/components/ai/LawQuoted";
import { DraftCard } from "@/components/ai/DraftCard";
import { AiAvatar, AiTyping, BUBBLE_AI, BUBBLE_USER, ChatComposer, ChatEmpty, NewChatButton } from "@/components/ai/ChatLook";
import { formatPaise } from "@/lib/services/formatting";
import { fyRangeFor } from "@/lib/dates/periods";
import { todayIstISO } from "@/lib/dates/format";
import { getCurrentFinancialYear } from "@/lib/workspace/ClientNavContext";
import { arrayOrEmpty } from "@/lib/api/shape";
import { factScreen, recordHref, type FactRecord } from "@/lib/ai/factLinks";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";

/**
 * The AI inside a client's workspace (POST-A-677, the owner's design of 7-12-2026, IST). It reads this client's data only:
 * the outstanding work and the books' own totals for the year to date, which the server puts in the prompt. Its chats are
 * kept on the server, the person's own, named from their first question, with Rename and Delete; they survive a new chat,
 * another computer and a private window. The key figures beside the chat are the statements' own totals, read from the
 * server; nothing is added up here. It wears the general AI's look (`ChatLook`), so the two read as one product.
 */

interface Conv { id: string; title: string; last_message_at?: string | null }
/** What the server read from the books for a question (POST-B-082): shown under the reply, so the person sees what it was given. */
interface FactLine { label: string; amount_paise: number | null; note?: string | null; record?: FactRecord | null }
interface Fact { key: string; title: string; lines: FactLine[]; unread?: string | null }
interface Turn { role: "user" | "assistant"; content: string; facts?: Fact[]; withheld?: boolean; law?: unknown; draft?: unknown; metadata?: { law?: unknown } | null }
interface Figures { revenue: number | null; net: number | null; assets: number | null; failed: boolean }

const failure = (e: unknown, fallback: string) => (e instanceof Error && e.message ? e.message : fallback);

export function ClientAiChat({ clientId, initialQuestion }: {
  clientId: string;
  /** A question handed over from the general AI (`?q=`): typed into the box for the person to read and send, never sent for them. */
  initialQuestion?: string;
}) {
  const [convs, setConvs] = useState<Conv[] | null>(null);
  const [listError, setListError] = useState<string | null>(null);
  const [active, setActive] = useState<string | null>(null);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [input, setInput] = useState(() => (initialQuestion ?? "").slice(0, 4000));
  const [sending, setSending] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [renaming, setRenaming] = useState<{ id: string; title: string } | null>(null);
  const [figures, setFigures] = useState<Figures | null>(null);
  const endRef = useRef<HTMLDivElement>(null);
  const fy = getCurrentFinancialYear();

  // Nothing is asked of the server about a client the page does not know yet ("" before the address is read, or the
  // build placeholder): three alerts of 12-12-2026, IST, were this chat asking for client "" (SQLSTATE 22P02).
  const known = !!clientId && clientId !== PLACEHOLDER_CLIENT_ID;
  // The statements refuse a person whose access does not take in the books, and the AI is not given their totals either (POST-A-447).
  const { can, resolved } = usePermissions();
  const booksWithheld = resolved && !can("accounting", "read");
  // The firm's own switch, in the server's words where it is off (POST-B-082). Not read yet is null, and then nothing is claimed about it.
  const [firmSwitch, setFirmSwitch] = useState<{ on: boolean; why: string | null } | null>(null);
  useEffect(() => {
    let live = true;
    api.aiStatus.readsTheBooks().then((r) => { if (live && r.data) setFirmSwitch({ on: r.data.reads_books !== false, why: r.data.why_not ?? null }); }).catch(() => {
      // Quiet: with no answer the chat says nothing about the switch, which is true, and the server applies the firm's setting to every question.
    });
    return () => { live = false; };
  }, []);
  const switchedOff = firmSwitch?.on === false;
  const forClient = useRef(clientId);
  forClient.current = clientId;

  const loadList = useCallback(async () => {
    if (!known) return;
    const asked = clientId;
    try {
      const res = (await api.copilotV2.listConversations({ context_id: asked, limit: "50" })) as { data?: { conversations?: Conv[] } };
      if (forClient.current !== asked) return;
      setConvs(Array.isArray(res.data?.conversations) ? res.data!.conversations! : []);
      setListError(null);
    } catch (e) {
      if (forClient.current !== asked) return;
      setListError(failure(e, "Your chats about this client could not be read."));
    }
  }, [clientId, known]);

  useEffect(() => { setActive(null); setTurns([]); loadList(); }, [clientId, loadList]);

  useEffect(() => {
    if (!known || !resolved || booksWithheld) return;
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
  }, [clientId, known, fy, resolved, booksWithheld]);

  useEffect(() => { endRef.current?.scrollIntoView({ block: "end" }); }, [turns, sending]);

  const open = async (id: string) => {
    setActive(id); setError(null);
    try {
      const res = (await api.copilotV2.getConversation(id)) as { data?: { messages?: unknown } };
      setTurns(arrayOrEmpty<Turn>(res.data?.messages).filter((m) => m.role === "user" || m.role === "assistant").map((m) => ({ ...m, law: m.metadata?.law })));
    } catch (e) {
      setError(failure(e, "This chat could not be opened."));
    }
  };

  const startNew = () => { setActive(null); setTurns([]); setError(null); };

  const send = async () => {
    const question = input.trim();
    if (!question || sending || !known) return;
    setSending(true); setError(null);
    setTurns((t) => [...t, { role: "user", content: question }]);
    setInput("");
    try {
      const res = (await api.assistant.ask({ question, client_id: clientId, ...(active ? { conversation_id: active } : {}) })) as
        { success?: boolean; data?: { answer?: string; conversation_id?: string; facts?: Fact[]; withheld?: boolean; law?: unknown; draft?: unknown } | null; error?: string | null };
      const answer = res.success && typeof res.data?.answer === "string" ? res.data.answer : "";
      if (!answer) throw new Error(res.error || "The AI did not answer.");
      const reply: Turn = { role: "assistant", content: answer, facts: arrayOrEmpty<Fact>(res.data?.facts), withheld: Boolean(res.data?.withheld), law: res.data?.law, draft: res.data?.draft };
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
        <NewChatButton onClick={startNew} disabled={sending} label="New Conversation" />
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
        <div className="max-h-[60vh] min-h-[16rem] overflow-y-auto px-4 py-4">
          {turns.length === 0 && !sending && (
            <ChatEmpty title="Ask about this client"
              text="For example: what is the profit this year, what is still to be filed, who owes the most. Or ask for something to be prepared: invoice Acme Traders 50,000 for March retainer plus GST, remind Acme Traders to pay, or remind me to call the bank on Friday." />
          )}
          {turns.map((t, i) => (
            <div key={i} className={`mb-4 flex ${t.role === "user" ? "justify-end" : "justify-start"}`}>
              {t.role === "assistant" && <AiAvatar />}
              <div className={`max-w-[85%] ${t.role === "user" ? BUBBLE_USER : BUBBLE_AI}`}>
                {t.role === "assistant" ? <ReplyText text={t.content} /> : <span className="whitespace-pre-wrap">{t.content}</span>}
                {t.role === "assistant" && (t.facts ?? []).length > 0 && <BooksRead clientId={clientId} facts={t.facts ?? []} withheld={Boolean(t.withheld)} />}
                {t.role === "assistant" && <LawQuoted law={t.law} />}
                {t.role === "assistant" && t.draft ? <DraftCard clientId={clientId} draft={t.draft} /> : null}
              </div>
            </div>
          ))}
          {sending && <AiTyping />}
          <div ref={endRef} />
        </div>
        <div className="border-t border-ps-border p-3">
          {error && <Callout tone="problem" className="mb-2">{error}</Callout>}
          <ChatComposer value={input} onChange={setInput} onSend={send} disabled={sending}
            label="Your question about this client" placeholder="Ask about this client…" />
          <AiDisclosure surface="assistant" compact className="mt-2" details={
            <>Sent with your question: this client&apos;s outstanding work in each module{booksWithheld || switchedOff ? "" : " and the books' totals for the year to date"}. {switchedOff ? firmSwitch?.why : <>Where the firm&apos;s AI reads the books (switched on for the demo firm only until the privacy reading is in), the
            figures read for a question go too: GST, receivable, payable and TDS amounts, the largest open invoices and bills by
            number, and overdue returns, all listed under the reply.</>} For a question of law, the passages of the law texts kept in the product that bear on it go too. Asked to prepare an invoice, a
            reminder or a task, the AI is sent your sentence alone, as you typed it. Apart from what you type, no client or party name, document file, ledger line, employee
            record, GSTIN or PAN is sent.</>} />
        </div>
      </section>

      <aside aria-label="Key figures" className="rounded-xl border border-ps-border bg-white p-4 shadow-sm lg:w-56 lg:shrink-0">
        <p className="text-xs font-semibold text-ps-ink">Key figures</p>
        <p className="mt-0.5 text-3xs text-ps-hint">{booksWithheld
          ? "The books are not part of your access, so their totals are not shown here and the AI is not given them. A Partner decides who may see them."
          : `FY ${fy} to date, from the books.${firmSwitch === null ? "" : switchedOff ? " The AI is not given them: your firm has turned that off." : " The AI is given these same totals."}`}</p>
        {booksWithheld ? null : figures === null ? <LoadingRegion label="Reading the books" className="mt-3"><SkeletonText lines={3} /></LoadingRegion> : (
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

/** The screen a lookup's figures are on. One that was not read has nothing to open. */
function screenOf(clientId: string, fact: Fact) {
  const at = fact.unread ? null : factScreen(clientId, fact.key);
  return at && <Link href={at.href} className="shrink-0 font-normal text-link hover:underline">{at.label}</Link>;
}

/** The figures the server read from the books for this question (POST-B-082), as it read them. */
function BooksRead({ clientId, facts, withheld }: { clientId: string; facts: Fact[]; withheld: boolean }) {
  return (
    <div className={`mt-3 rounded-lg border px-3 py-2 text-xs ${withheld ? "border-state-attention-border bg-state-attention-surface" : "border-ps-border bg-white"}`}
      data-books-read="">
      <p className="font-semibold text-ps-body">Read from the books for this question</p>
      {facts.map((f) => (
        <div key={f.key} className="mt-2">
          <p className="flex flex-wrap items-baseline justify-between gap-x-3 font-medium text-ps-label">
            <span className="min-w-0">{f.title}</span>
            {screenOf(clientId, f)}
          </p>
          {f.unread && <p className="text-ps-hint">{f.unread}</p>}
          <ul className="mt-1 space-y-0.5">
            {(f.lines ?? []).map((l, i) => (
              <li key={i} className="flex flex-wrap justify-between gap-x-3 text-ps-body">
                <span className="min-w-0">{recordHref(clientId, l.record)
                  ? <Link href={recordHref(clientId, l.record) ?? ""} className="text-link hover:underline">{l.label}</Link> : l.label}{l.note && l.note !== "none" ? ` (${l.note})` : ""}</span>
                {l.amount_paise !== null && <span className="tabular-nums">{formatPaise(l.amount_paise)}</span>}
              </li>
            ))}
          </ul>
        </div>
      ))}
    </div>
  );
}
