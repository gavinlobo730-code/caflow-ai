"use client";

import React, { useEffect, useState, useRef, useCallback } from "react";
import {
  Send, Plus, Sparkles, ThumbsUp, ThumbsDown,
  Users, Shield, Zap,
  MessageSquare, Clock, Trash2, Pencil, Check, X,
} from "lucide-react";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import Link from "next/link";
import { api } from "@/lib/api";
import { BORDER, BRAND, BRAND_SURFACE } from "@/lib/design/tokens";
import { formatDate } from "@/lib/dates/format";
import { PageHeader } from "@/components/ui/page-header";
import { ReplyText } from "@/components/ai/ReplyText";
import { Button } from "@/components/ui/button";
import { AiDisclosure } from "@/components/ai/AiDisclosure";
import { arrayOrEmpty, objectOrNull } from "@/lib/api/shape";
import { MyTasksPanel, ProposedTaskChangeCard, type MyTask, type ProposedTaskChange } from "@/components/ai/MyTasks";
import { failureSentence } from "@/lib/api/failureSentence";

// ── Types ─────────────────────────────────────────────────────────────────────

interface Conversation {
  id: string;
  title: string;
  context_type: string;
  context_id?: string | null;
  message_count: number;
  last_message_at?: string;
  is_archived: boolean;
  created_at: string;
}

interface Message {
  id: string;
  conversation_id: string;
  role: "user" | "assistant";
  content: string;
  feedback_rating?: number;
  created_at: string;
  /** What the server kept beside a reply (POST-A-646): the screens behind a firm-wide answer's figures, or, for a question
   *  about one client, the clients it named, which this screen offers to ask inside. */
  metadata?: {
    links?: { label: string; href: string }[];
    ask_inside_client?: { id: string; client_name: string }[];
    /** A change to one of the person's tasks the AI proposed, applied only by Confirm (POST-A-677), or why one was dropped. */
    proposed_update?: ProposedTaskChange | null;
    proposal_note?: string | null;
  };
}

type ClientChoice = { id: string; client_name?: string };

/** A question about one client is asked inside that client (POST-A-646): a picker of the clients this person may open (the
 *  server's list, already narrowed to them), starting at the one the question named, and a link into its assistant. */
function AskInsideClient({ named, clients }: { named: { id: string; client_name: string }[]; clients: ClientChoice[] }) {
  const choices = clients.length ? clients : named;
  const [chosen, setChosen] = useState<string>(named[0]?.id ?? choices[0]?.id ?? "");
  if (!choices.length) return null;
  return (
    <div className="mt-2 flex flex-wrap items-center gap-2 px-1">
      <label htmlFor={`ask-inside-${named[0]?.id ?? "client"}`} className="text-2xs text-ps-label">Ask inside</label>
      <select id={`ask-inside-${named[0]?.id ?? "client"}`} value={chosen} onChange={(e) => setChosen(e.target.value)}
        className="text-xs border border-ps-border rounded px-2 py-1 bg-white text-ps-ink">
        {choices.map((c) => <option key={c.id} value={c.id}>{c.client_name ?? c.id}</option>)}
      </select>
      {/* The AI inside that client's workspace, which reads that client only (POST-A-677). */}
      <Link href={`/clients/${encodeURIComponent(chosen)}/ai-insights/`}
        className="text-2xs font-medium text-brand underline underline-offset-2">Open its AI</Link>
    </div>
  );
}

// ── Constants ─────────────────────────────────────────────────────────────────

const CONTEXT_ICONS: Record<string, React.JSX.Element> = {
  global: <Sparkles size={14} />,
  client: <Users size={14} />,
  compliance: <Shield size={14} />,
  workflow: <Zap size={14} />,
};

/**
 * The contexts a conversation may be opened in — the ones the server attaches
 * firm data for (`models/ai_copilot.CONTEXTS_WITH_DATA`, asserted equal to what
 * `_build_context` injects by `tests/test_ai_surfaces_are_not_fake_or_dead.py`).
 * "Executive" and "Relationships" were offered here and injected NOTHING, so a
 * CA who picked one was answered by a model that had been told nothing about
 * their firm and could not say so (ai-10). `client` is not offered: it needs a
 * client id, and this page has no client picker.
 */
const CONTEXT_CHOICES: ReadonlyArray<{ value: string; label: string }> = [
  { value: "global", label: "Global" },
  { value: "compliance", label: "Compliance" },
  { value: "workflow", label: "Workflows" },
];

// How long ago, then the date once it is more than a day old. The date half is
// the one shared format, so an old message reads like every other date.
function relativeAge(s: string) {
  const d = new Date(s);
  const diffMs = Date.now() - d.getTime();                  // an instant against an instant: no calendar is read
  const diffMins = Math.floor(diffMs / 60000);
  if (diffMins < 1) return "just now";
  if (diffMins < 60) return `${diffMins}m ago`;
  if (diffMins < 1440) return `${Math.floor(diffMins / 60)}h ago`;
  return formatDate(s);
}

// ── Message bubble ────────────────────────────────────────────────────────────

function MessageBubble({ msg, onRate, clients, onTasksChanged }: {
  msg: Message; onRate: (id: string, rating: number) => void; clients: ClientChoice[]; onTasksChanged: () => void;
}) {
  const isUser = msg.role === "user";
  return (
    <div className={`flex ${isUser ? "justify-end" : "justify-start"} mb-4`}>
      {!isUser && (
        <div className="w-7 h-7 rounded-full flex items-center justify-center flex-shrink-0 mr-2 mt-1"
          style={{ backgroundColor: BRAND }}>
          <Sparkles size={13} className="text-white" />
        </div>
      )}
      <div className={`max-w-[85%] ${isUser ? "order-first" : ""}`}>
        <div className={`rounded-2xl px-4 py-3 text-sm leading-relaxed ${
          isUser
            ? "bg-brand text-white rounded-tr-sm"
            : "bg-white border border-ps-border text-ps-ink rounded-tl-sm shadow-sm"
        }`}>
          {/* A reply's light markdown is drawn, so its bold marks never show as typed (POST-A-677). */}
          {isUser ? <span className="whitespace-pre-wrap">{msg.content}</span> : <ReplyText text={msg.content} />}
        </div>
        {!isUser && msg.metadata?.proposed_update && (
          <ProposedTaskChangeCard change={msg.metadata.proposed_update} onApplied={onTasksChanged} />
        )}
        {!isUser && msg.metadata?.proposal_note && (
          <p className="mt-1.5 px-1 text-3xs text-ps-label">{msg.metadata.proposal_note}</p>
        )}
        {!isUser && (msg.metadata?.ask_inside_client?.length ?? 0) > 0 && (
          <AskInsideClient named={msg.metadata!.ask_inside_client!} clients={clients} />
        )}
        {!isUser && (msg.metadata?.links?.length ?? 0) > 0 && (
          <div className="mt-1.5 flex flex-wrap items-center gap-1.5 px-1">
            <span className="text-3xs text-ps-hint">Where these figures are:</span>
            {msg.metadata!.links!.map((l) => (
              <Link key={l.href} href={l.href} className="text-3xs font-medium text-brand underline underline-offset-2">{l.label}</Link>
            ))}
          </div>
        )}
        {!isUser && (
          <div className="flex items-center gap-2 mt-1.5 px-1">
            <span className="text-3xs text-ps-hint">{relativeAge(msg.created_at)}</span>
            <div className="flex gap-1 ml-auto">
              <button
                onClick={() => onRate(msg.id, 5)}
                className={`p-1 rounded hover:bg-state-ready-hover transition-colors ${msg.feedback_rating === 5 ? "text-state-ready" : "text-ps-disabled hover:text-state-ready"}`}
              >
                <ThumbsUp size={11} />
              </button>
              <button
                onClick={() => onRate(msg.id, 1)}
                className={`p-1 rounded hover:bg-state-problem-hover transition-colors ${msg.feedback_rating === 1 ? "text-state-problem" : "text-ps-disabled hover:text-state-problem"}`}
              >
                <ThumbsDown size={11} />
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

// ── Page ──────────────────────────────────────────────────────────────────────

export default function CopilotPage() {
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [activeConv, setActiveConv] = useState<string | null>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  // The clients this person may open, for the "ask inside the client" picker (POST-A-646). A failed list offers only the
  // clients the question named.
  const [clients, setClients] = useState<ClientChoice[]>([]);
  useEffect(() => {
    let live = true;
    api.clients.list().then((res) => {
      const rows = (res as { data?: { clients?: unknown } } | null)?.data?.clients;
      if (live) setClients(Array.isArray(rows) ? (rows as ClientChoice[]) : []);
    }).catch(() => { if (live) setClients([]); });
    return () => { live = false; };
  }, []);
  // The person's own open tasks, numbered as the AI is given them (POST-A-677). null while reading; a read that failed says so.
  const [myTasks, setMyTasks] = useState<MyTask[] | null>(null);
  const [myTasksLeftOut, setMyTasksLeftOut] = useState(0);
  const [myTasksError, setMyTasksError] = useState<string | null>(null);
  const loadMyTasks = useCallback(async () => {
    try {
      const res = (await api.copilotV2.myTasks()) as { data?: { tasks?: unknown; left_out?: number } };
      setMyTasks(arrayOrEmpty<MyTask>(res?.data?.tasks));
      setMyTasksLeftOut(Number(res?.data?.left_out) || 0);
      setMyTasksError(null);
    } catch (e) {
      setMyTasks(null);
      setMyTasksError(failureSentence(e, "Your tasks could not be read.", "read"));
    }
  }, []);
  useEffect(() => {
    void loadMyTasks();
    // The AI Assistant page kept its conversation in this browser for 24 hours (`ps-ai-assistant-history-v1`). That page is
    // gone and the general AI keeps its chats on the server (POST-A-677), so what it left behind is removed, not migrated.
    try { window.localStorage.removeItem("ps-ai-assistant-history-v1"); } catch { /* a browser that refuses storage kept nothing */ }
  }, [loadMyTasks]);
  const [suggestions, setSuggestions] = useState<string[]>([]);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [contextType, setContextType] = useState("global");
  const messagesEndRef = useRef<HTMLDivElement>(null);
  // Distinguish "fetch failed" from "genuinely none yet" — a masked failure
  // here used to render as "No conversations yet" / "All insights have been
  // actioned", the worst version of this bug class (an active false-positive
  // congratulatory message, not just an empty list).
  const [conversationsError, setConversationsError] = useState<string | null>(null);
  const [chatError, setChatError] = useState<string | null>(null);
  // This row's request is in flight. These handlers had no loading state at
  // all, so the button was never disabled and a second click sent it again.
  const [rowBusy, setRowBusy] = useState(false);
  // One action at a time: every button that starts work waits for whichever
  // is already running. Guarding each on its own flag alone let two fire at
  // once, and the second could act on what the first was still changing.
  const actionInFlight = rowBusy || sending;

  const scrollToBottom = () => messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });

  const loadConversations = useCallback(async () => {
    try {
      const res = (await api.copilotV2.listConversations()) as { data: { conversations: Conversation[] } };
      setConversations(res.data?.conversations || []);
      setConversationsError(null);
    } catch (e) {
      setConversations([]);
      setConversationsError(e instanceof Error ? e.message : "Couldn't load conversations.");
    }
  }, []);

  const loadSuggestions = useCallback(async () => {
    try {
      const res = (await api.copilotV2.suggestions(contextType)) as { data: { suggestions: string[] } };
      setSuggestions(res.data?.suggestions || []);
    } catch { /* the starter suggestions simply do not appear; the conversation does not depend on them */ }
  }, [contextType]);

  useEffect(() => {
    loadConversations();
    loadSuggestions();
  }, [loadConversations, loadSuggestions]);

  useEffect(() => { scrollToBottom(); }, [messages]);

  const openConversation = async (convId: string) => {
    setRowBusy(true);
    try {
    setActiveConv(convId);
    try {
      const res = (await api.copilotV2.getConversation(convId)) as { data: Conversation & { messages: Message[] } };
      setMessages(res.data?.messages || []);
      setChatError(null);
    } catch (e) {
      setChatError(e instanceof Error ? e.message : "Couldn't open conversation.");
    }
  } finally { setRowBusy(false); }
  };

  const newConversation = async () => {
    setRowBusy(true);
    try {
    try {
      const res = (await api.copilotV2.createConversation({ context_type: contextType })) as { data: Conversation };
      const conv = res.data;
      setConversations((prev: Conversation[]) => [conv, ...prev]);
      setActiveConv(conv.id);
      setMessages([]);
      setChatError(null);
    } catch (e) {
      setChatError(e instanceof Error ? e.message : "Couldn't start a new conversation.");
    }
  } finally { setRowBusy(false); }
  };

  const sendMessage = async (content?: string) => {
    const text = content || input.trim();
    if (!text || sending) return;

    let convId = activeConv;
    if (!convId) {
      let created: Conversation | null = null;
      try {
        const res = (await api.copilotV2.createConversation({ context_type: contextType })) as { data?: unknown };
        created = objectOrNull<Conversation>(res?.data);
      } catch { /* said below, once, with the same words as an unreadable answer */ }
      if (!created?.id) {
        setChatError("Couldn't start a conversation. Please try again.");
        return;
      }
      convId = created.id;
      setConversations((prev: Conversation[]) => [created as Conversation, ...prev]);
      setActiveConv(convId);
    }

    const optimistic: Message = {
      id: `opt-${Date.now()}`,
      conversation_id: convId!,
      role: "user",
      content: text,
      created_at: new Date().toISOString(),
    };
    setMessages((prev: Message[]) => [...prev, optimistic]);
    setInput("");
    setSending(true);

    try {
      const res = (await api.copilotV2.sendMessage(convId!, { content: text, context_type: contextType })) as { data: { message: Message; suggested_questions: string[]; my_tasks?: unknown } };
      const { message: assistantMsg, suggested_questions } = res.data;
      // The list the AI was just given, so the T numbers on screen are the ones the reply used.
      if (Array.isArray(res.data.my_tasks)) setMyTasks(arrayOrEmpty<MyTask>(res.data.my_tasks));
      setMessages((prev: Message[]) => [...prev.filter((m: Message) => m.id !== optimistic.id), optimistic, assistantMsg]);
      if (suggested_questions?.length) setSuggestions(suggested_questions);
      setChatError(null);
      loadConversations();
    } catch (e) {
      setMessages((prev: Message[]) => prev.filter((m: Message) => m.id !== optimistic.id));
      setInput(text);
      setChatError(e instanceof Error ? e.message : "Couldn't send message.");
    } finally {
      setSending(false);
    }
  };

  // DELETING A CONVERSATION (POST-A-645): the person's own, with its messages, after a confirmation. The server records who and
  // when in the audit log, never the words; a refusal is said in the chat panel, and the list is read again either way.
  const deleteConversation = async (conv: Conversation) => {
    if (!(await confirmDialog({
      title: "Delete this conversation?",
      message: `"${conv.title}" and every message in it are deleted. This cannot be undone.`,
      danger: true,
    }))) return;
    setRowBusy(true);
    try {
      await api.copilotV2.deleteConversation(conv.id);
      setChatError(null);
      if (activeConv === conv.id) {
        setActiveConv(null);
        setMessages([]);
      }
    } catch (e) {
      setChatError(`The conversation was not deleted: ${failureSentence(e, "the request failed.", "write")}`);
    } finally {
      setRowBusy(false);
    }
    loadConversations();
  };

  // RENAMING A CONVERSATION (POST-A-677): a chat is named from its first question, and its owner may call it something
  // else. The name is edited in place in the list; Enter keeps it, Escape leaves it as it was, and a refusal is said in
  // the chat panel like a failed delete.
  const [renaming, setRenaming] = useState<{ id: string; title: string } | null>(null);
  const renameConversation = async () => {
    if (!renaming) return;
    const title = renaming.title.trim();
    const conv = conversations.find((c) => c.id === renaming.id);
    if (!title || title === conv?.title) { setRenaming(null); return; }
    setRowBusy(true);
    try {
      await api.copilotV2.renameConversation(renaming.id, title);
      setChatError(null);
      setRenaming(null);
    } catch (e) {
      setChatError(`The conversation was not renamed: ${failureSentence(e, "the request failed.", "write")}`);
    } finally {
      setRowBusy(false);
    }
    loadConversations();
  };

  const rateMessage = async (messageId: string, rating: number) => {
    // The mark is shown at once and taken back if the server did not keep it: a thumb that stays lit for a rating nobody stored
    // tells the person it was recorded (POST-A-515 (d); the catch here used to be empty).
    const before = messages.find((m: Message) => m.id === messageId)?.feedback_rating;
    setMessages((prev: Message[]) => prev.map((m: Message) => m.id === messageId ? { ...m, feedback_rating: rating } : m));
    try {
      await api.copilotV2.rateMessage(messageId, { rating });
      setChatError(null);
    } catch (e) {
      setMessages((prev: Message[]) => prev.map((m: Message) => m.id === messageId ? { ...m, feedback_rating: before } : m));
      setChatError(`Your rating was not saved: ${failureSentence(e, "the request failed.", "write")}`);
    }
  };

  return (
    // The page fills the shell's scrolling region and scrolls inside itself on a laptop: as tall as the window, it was taller
    // than the region by the top bar, so the region scrolled and the page's own heading slid out of view. On a phone it takes
    // its natural height and the region scrolls, as every other page does.
    <div className="h-full flex flex-col bg-ps-bg max-sm:h-auto">
      {/* Header */}
      <div className="bg-white border-b border-ps-border px-4 sm:px-6 py-4 flex-shrink-0 max-sm:px-4">
        <PageHeader
          icon={
            <div className="w-8 h-8 rounded-lg flex items-center justify-center" style={{ backgroundColor: BRAND }}>
              <Sparkles size={16} className="text-white" />
            </div>
          }
          title="PracticeSync AI"
          subtitle="Tax law, your firm's counts and your own tasks. Each client has its own AI inside its workspace."
          actions={
            <>
              {/* Context type selector */}
              <select
                aria-label="Context for the question"
                value={contextType}
                onChange={(e: React.ChangeEvent<HTMLSelectElement>) => setContextType(e.target.value)}
                className="text-xs px-3 py-1.5 border border-ps-border rounded-lg bg-white text-ps-label"
              >
                {CONTEXT_CHOICES.map((c) => (
                  <option key={c.value} value={c.value}>{c.label}</option>
                ))}
              </select>
            </>
          }
        />
      </div>

      {/* On a phone the conversation list sits above the chat, a few rows tall and scrolling within itself: beside it the
          chat was left about a hundred pixels wide (POST-B-280). */}
      <div className="flex flex-1 overflow-hidden max-sm:flex-col">

        {/* Sidebar — conversation history */}
        <div className="w-64 bg-white border-r border-ps-border flex flex-col flex-shrink-0 max-sm:w-full max-sm:max-h-40 max-sm:border-r-0 max-sm:border-b">
          <div className="p-3 border-b border-ps-border">
            <Button variant="plain" size="none" disabled={actionInFlight}
              onClick={newConversation}
              className="w-full flex items-center gap-2 px-3 py-2 text-sm font-medium rounded-lg text-white transition-colors"
              style={{ backgroundColor: BRAND }}
            >
              <Plus size={14} />
              New Conversation
            </Button>
          </div>
          <div className="flex-1 overflow-y-auto p-2 space-y-1">
            {conversationsError ? (
              <div className="text-center py-6 space-y-2">
                <p className="text-xs text-state-problem font-medium px-2">{conversationsError}</p>
                <button onClick={loadConversations} className="text-2xs px-2.5 py-1 border border-ps-border rounded hover:bg-ps-bg text-ps-body">Retry</button>
              </div>
            ) : conversations.length === 0 ? (
              <p className="text-xs text-ps-hint text-center py-6">No conversations yet</p>
            ) : (
              conversations.map((conv: Conversation) => conv.context_type === "client" && conv.context_id ? (
                // A chat about one client belongs to that client's own AI (POST-A-677), which reads its books and keeps the
                // chat; it opens there rather than being answered here with less.
                <Link key={conv.id} href={`/clients/${encodeURIComponent(conv.context_id)}/ai-insights/`}
                  className="block w-full rounded-lg px-3 py-2.5 text-left text-ps-body hover:bg-ps-bg">
                  <div className="flex items-start gap-2">
                    <span className="mt-0.5 flex-shrink-0 text-ps-hint">{CONTEXT_ICONS.client}</span>
                    <div className="min-w-0 flex-1">
                      <p className="text-xs font-medium line-clamp-2">{conv.title}</p>
                      <p className="mt-0.5 text-3xs text-ps-hint">Opens in the client&apos;s AI</p>
                    </div>
                  </div>
                </Link>
              ) : renaming?.id === conv.id ? (
                <form key={conv.id} className="flex items-center gap-1 px-2 py-2"
                  onSubmit={(e) => { e.preventDefault(); renameConversation(); }}>
                  <input autoFocus value={renaming.title} maxLength={120} aria-label="Name of this conversation"
                    onChange={(e) => setRenaming({ id: conv.id, title: e.target.value })}
                    onKeyDown={(e) => { if (e.key === "Escape") setRenaming(null); }}
                    className="min-w-0 flex-1 rounded border border-ps-border px-2 py-1 text-xs focus:outline-none focus:ring-2 focus:ring-brand" />
                  <Button type="submit" variant="plain" size="none" disabled={actionInFlight} aria-label="Keep this name" title="Keep this name"
                    className="p-1 rounded text-ps-label hover:bg-ps-bg"><Check size={13} /></Button>
                  <Button type="button" variant="plain" size="none" onClick={() => setRenaming(null)} aria-label="Leave the name as it was" title="Leave the name as it was"
                    className="p-1 rounded text-ps-label hover:bg-ps-bg"><X size={13} /></Button>
                </form>
              ) : (
                <div key={conv.id} className="group relative">
                <button disabled={actionInFlight}
                  onClick={() => openConversation(conv.id)}
                  className={`w-full text-left px-3 py-2.5 pr-14 rounded-lg transition-colors ${
                    activeConv === conv.id
                      ? "bg-brand-surface text-brand"
                      : "hover:bg-ps-bg text-ps-body"
                  }`}
                >
                  <div className="flex items-start gap-2">
                    <span className="mt-0.5 text-ps-hint flex-shrink-0">
                      {CONTEXT_ICONS[conv.context_type] || <MessageSquare size={14} />}
                    </span>
                    <div className="min-w-0 flex-1">
                      <p className="text-xs font-medium line-clamp-2">{conv.title}</p>
                      <div className="flex items-center gap-1 mt-0.5">
                        <Clock size={9} className="text-ps-disabled" />
                        <span className="text-3xs text-ps-disabled">
                          {conv.last_message_at ? relativeAge(conv.last_message_at) : "new"}
                        </span>
                      </div>
                    </div>
                  </div>
                </button>
                <Button variant="plain" size="none" disabled={actionInFlight}
                  onClick={() => setRenaming({ id: conv.id, title: conv.title })}
                  aria-label={`Rename the conversation "${conv.title}"`}
                  title="Rename this conversation"
                  className="absolute right-7 top-2 p-1 rounded text-ps-hint opacity-0 group-hover:opacity-100 focus:opacity-100 hover:text-ps-ink hover:bg-ps-bg [@media(pointer:coarse)]:opacity-100"
                >
                  <Pencil size={12} />
                </Button>
                <Button variant="plain" size="none" disabled={actionInFlight}
                  onClick={() => deleteConversation(conv)}
                  aria-label={`Delete the conversation "${conv.title}"`}
                  title="Delete this conversation"
                  className="absolute right-1.5 top-2 p-1 rounded text-ps-hint opacity-0 group-hover:opacity-100 focus:opacity-100 hover:text-state-problem hover:bg-state-problem-hover [@media(pointer:coarse)]:opacity-100"
                >
                  <Trash2 size={12} />
                </Button>
                </div>
              ))
            )}
          </div>
        </div>

        {/* Main content */}
        <div className="flex-1 flex flex-col overflow-hidden max-sm:min-h-0">

          {/* The Insights tab that stood beside the chat was removed: it listed
              `ai_recommendations`, which nothing ever generated, so it was empty for
              every firm and said "All insights have been actioned" (ai-10). */}
          <>
              <MyTasksPanel tasks={myTasks} leftOut={myTasksLeftOut} error={myTasksError} />
              {/* Messages area */}
              <div className="flex-1 overflow-y-auto px-4 sm:px-6 py-4 max-sm:px-4">
                {messages.length === 0 ? (
                  <div className="flex flex-col items-center justify-center h-full text-center">
                    <div className="w-16 h-16 rounded-2xl flex items-center justify-center mb-4"
                      style={{ backgroundColor: BRAND_SURFACE }}>
                      <Sparkles size={28} style={{ color: BRAND }} />
                    </div>
                    <h2 className="text-lg font-semibold text-brand mb-1">Ask PracticeSync AI</h2>
                    <p className="text-sm text-ps-label mb-6 max-w-sm">
                      Ask about GST, TDS, income tax and company law, your firm&apos;s counts, or your own tasks. It reads no
                      client&apos;s figures: a question about one client is answered inside that client.
                    </p>
                    <div className="grid grid-cols-2 gap-2 max-w-lg">
                      {suggestions.slice(0, 6).map((q: string, i: number) => (
                        <Button variant="plain" size="none" disabled={actionInFlight}
                          key={i}
                          onClick={() => sendMessage(q)}
                          className="text-left text-xs px-3 py-2.5 rounded-xl border border-ps-border bg-white hover:border-brand-light hover:bg-brand-surface text-ps-label transition-colors"
                        >
                          {q}
                        </Button>
                      ))}
                    </div>
                  </div>
                ) : (
                  <div className="max-w-3xl mx-auto">
                    {messages.map((msg: Message) => (
                      <MessageBubble key={msg.id} msg={msg} clients={clients} onTasksChanged={() => { void loadMyTasks(); }}
                        onRate={(id, rating) => { void rateMessage(id, rating); }} />
                    ))}
                    {sending && (
                      <div className="flex justify-start mb-4">
                        <div className="w-7 h-7 rounded-full flex items-center justify-center mr-2 flex-shrink-0"
                          style={{ backgroundColor: BRAND }}>
                          <Sparkles size={13} className="text-white" />
                        </div>
                        <div className="bg-white border border-ps-border rounded-2xl rounded-tl-sm px-4 py-3">
                          <div className="flex gap-1">
                            {[0,1,2].map(i => (
                              <div key={i} className="w-2 h-2 rounded-full bg-brand-light animate-bounce"
                                style={{ animationDelay: `${i * 150}ms` }} />
                            ))}
                          </div>
                        </div>
                      </div>
                    )}
                    <div ref={messagesEndRef} />
                  </div>
                )}
              </div>

              {/* Suggested questions (contextual) */}
              {messages.length > 0 && suggestions.length > 0 && (
                <div className="px-4 sm:px-6 py-2 border-t border-ps-border bg-white">
                  <div className="flex gap-2 overflow-x-auto pb-1 max-w-3xl mx-auto">
                    {suggestions.slice(0,4).map((q: string, i: number) => (
                      <Button variant="plain" size="none" disabled={actionInFlight}
                        key={i}
                        onClick={() => sendMessage(q)}
                        className="flex-shrink-0 text-xs px-3 py-1.5 rounded-lg border border-ps-border bg-ps-bg hover:bg-brand-surface hover:border-brand-light text-ps-label transition-colors whitespace-nowrap"
                      >
                        {q}
                      </Button>
                    ))}
                  </div>
                </div>
              )}

              {/* Input */}
              <div className="px-4 sm:px-6 py-4 border-t border-ps-border bg-white flex-shrink-0 max-sm:px-4">
                {chatError && (
                  <div role="alert" className="max-w-3xl mx-auto mb-2 flex items-center justify-between gap-3 bg-state-problem-surface border border-state-problem-border rounded-lg px-3 py-2">
                    <p className="text-xs text-state-problem">{chatError}</p>
                    <button onClick={() => setChatError(null)} className="text-state-problem hover:text-ps-ink shrink-0">✕</button>
                  </div>
                )}
                <AiDisclosure surface="copilot" className="max-w-3xl mx-auto mb-2" />
                <div className="max-w-3xl mx-auto flex items-end gap-3">
                  <div className="flex-1 relative">
                    <textarea aria-label="Your question for PracticeSync AI"
                      value={input}
                      onChange={(e: React.ChangeEvent<HTMLTextAreaElement>) => setInput(e.target.value)}
                      onKeyDown={(e: React.KeyboardEvent<HTMLTextAreaElement>) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); sendMessage(); } }}
                      placeholder="Ask about tax or your tasks…"
                      rows={1}
                      className="w-full px-4 py-3 text-sm border border-ps-border rounded-xl resize-none focus:outline-none focus:ring-2 focus:ring-brand/20 focus:border-brand-light leading-relaxed"
                      style={{ minHeight: "48px", maxHeight: "140px" }}
                    />
                  </div>
                  <Button variant="plain" size="none"
                    aria-label="Send"
                    onClick={() => sendMessage()}
                    disabled={actionInFlight || !input.trim()}
                    className="flex-shrink-0 w-11 h-11 rounded-xl flex items-center justify-center disabled:opacity-40 transition-all"
                    style={{ backgroundColor: input.trim() ? BRAND : BORDER }}
                  >
                    <Send size={15} className={input.trim() ? "text-white" : "text-ps-hint"} />
                  </Button>
                </div>
                <p className="text-center text-3xs text-ps-disabled mt-2">
                  AI responses are advisory — always verify with source documents. Never auto-submit to government portals.
                </p>
              </div>
          </>
        </div>
      </div>
    </div>
  );
}
