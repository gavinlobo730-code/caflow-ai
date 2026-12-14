"use client";

import type { ReactNode } from "react";
import { Plus, Send, Sparkles } from "lucide-react";
import { Button } from "@/components/ui/button";
import { AI_NAME } from "../../lib/brand.ts";

/**
 * The one look of a chat with PracticeSync AI, used by the general AI (the AI menu) and by the AI inside a client, so the two
 * read as one product (the owner's note of 12-12-2026, IST: the two layouts and colours did not match). A question is a navy
 * bubble on the right; an answer is a white card on the left beside the AI's mark; a new chat is the product's main button;
 * the box to type in is the same rounded box with a send button beside it.
 */

export const BUBBLE_USER = "min-w-0 rounded-2xl rounded-tr-sm bg-brand px-4 py-3 text-sm leading-relaxed text-white [overflow-wrap:anywhere]";
export const BUBBLE_AI = "min-w-0 rounded-2xl rounded-tl-sm border border-ps-border bg-white px-4 py-3 text-sm leading-relaxed text-ps-ink shadow-sm [overflow-wrap:anywhere]";

/** The AI's mark beside an answer. */
export function AiAvatar() {
  return (
    <div className="mr-2 mt-1 flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-brand" aria-hidden>
      <Sparkles size={13} className="text-white" />
    </div>
  );
}

/** The dots shown beside the AI's mark while an answer is being written. */
export function AiTyping() {
  return (
    <div className="mb-4 flex justify-start" role="status" aria-label={`${AI_NAME} is answering`}>
      <AiAvatar />
      <div className="rounded-2xl rounded-tl-sm border border-ps-border bg-white px-4 py-3">
        <div className="flex gap-1">
          {[0, 1, 2].map((i) => (
            <div key={i} className="h-2 w-2 animate-bounce rounded-full bg-brand-light" style={{ animationDelay: `${i * 150}ms` }} />
          ))}
        </div>
      </div>
    </div>
  );
}

/** A new chat: the product's main button. Both screens pass the same words, "New Conversation", the general AI's own, which
 *  the public site's drawing of that screen copies from that page (apps/marketing productWords). */
export function NewChatButton({ onClick, disabled, label }: { onClick: () => void; disabled?: boolean; label: string }) {
  return (
    <Button type="button" onClick={onClick} disabled={disabled} className="w-full justify-center gap-1.5 text-sm">
      <Plus size={14} /> {label}
    </Button>
  );
}

/** What an empty chat shows: the AI's mark in a tile, a heading and a line on what to ask; `children` holds suggestions. */
export function ChatEmpty({ title, text, children }: { title: string; text: string; children?: ReactNode }) {
  return (
    <div className="flex h-full flex-col items-center justify-center py-8 text-center">
      <div className="mb-4 flex h-14 w-14 items-center justify-center rounded-2xl bg-brand-surface" aria-hidden>
        <Sparkles size={24} className="text-brand" />
      </div>
      <h2 className="mb-1 text-base font-semibold text-brand">{title}</h2>
      <p className="mb-5 max-w-sm text-sm text-ps-label">{text}</p>
      {children}
    </div>
  );
}

/** The box a question is typed in, with its send button. Enter sends; Shift+Enter starts a new line. */
export function ChatComposer({ value, onChange, onSend, disabled, label, placeholder }: {
  value: string; onChange: (v: string) => void; onSend: () => void; disabled?: boolean; label: string; placeholder?: string;
}) {
  const ready = !disabled && value.trim().length > 0;
  return (
    <form className="flex items-end gap-3" onSubmit={(e) => { e.preventDefault(); if (ready) onSend(); }}>
      <textarea aria-label={label} value={value} rows={1} maxLength={4000} placeholder={placeholder}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); if (ready) onSend(); } }}
        className="min-h-[48px] max-h-[140px] min-w-0 flex-1 resize-none rounded-xl border border-ps-border px-4 py-3 text-sm leading-relaxed focus:border-brand-light focus:outline-none focus:ring-2 focus:ring-brand/20" />
      <Button type="submit" variant="plain" size="none" aria-label="Send" disabled={!ready}
        className={`flex h-11 w-11 shrink-0 items-center justify-center rounded-xl transition-colors disabled:opacity-40 ${ready ? "bg-brand" : "bg-ps-border"}`}>
        <Send size={15} className={ready ? "text-white" : "text-ps-hint"} />
      </Button>
    </form>
  );
}
