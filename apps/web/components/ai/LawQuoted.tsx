"use client";

import { useState } from "react";
import { Button } from "@/components/ui/button";
import { arrayOrEmpty, objectOrNull } from "@/lib/api/shape";

/** One passage of the stored law, as the server took it from its own store (`domain/law/quotation.as_dict`). */
interface Quotation { title: string; where: string; heading: string; dated: string; note: string; text: string; table: boolean }

/** A passage longer than this is folded until it is asked for. */
const FOLDED = 420;

/**
 * The law's own words under a reply (POST-C-025), or the sentence that says none stands behind it. The server cut each passage from a
 * text the product keeps and says which provision it is and how the copy is dated; the model only chose which ones its answer rests on.
 * A question that is not one of law has nothing here.
 */
export function LawQuoted({ law }: { law: unknown }) {
  const held = objectOrNull<{ quotations?: unknown; note?: unknown }>(law);
  if (!held || typeof held.note !== "string") return null;
  const quotations = arrayOrEmpty<Quotation>(held.quotations);
  return (
    <div className="mt-3 rounded-lg border border-ps-border bg-white px-3 py-2 text-xs" data-law-quoted={quotations.length}>
      {quotations.length > 0 && <p className="font-semibold text-ps-body">The law&apos;s own words</p>}
      {quotations.map((q, i) => <Passage key={`${q.title}-${q.where}-${i}`} q={q} />)}
      <p className={`text-3xs text-ps-label ${quotations.length > 0 ? "mt-2 border-t border-ps-border pt-2" : ""}`}>{held.note}</p>
    </div>
  );
}

function Passage({ q }: { q: Quotation }) {
  const long = q.text.length > FOLDED;
  const [open, setOpen] = useState(false);
  const name = q.where ? `${q.where}, ${q.title}` : q.title;
  return (
    <figure className="mt-2">
      <figcaption>
        <span className="block font-medium text-ps-ink">{name}</span>
        <span className="block text-3xs text-ps-label">{[q.heading, q.dated].filter(Boolean).join(" · ")}</span>
        {q.note && <span className="block text-3xs text-state-attention">{q.note}</span>}
      </figcaption>
      {q.table
        ? <pre className={`mt-1 overflow-auto border-l-2 border-ps-border pl-3 font-mono text-3xs leading-snug text-ps-body ${long && !open ? "max-h-40" : ""}`} tabIndex={0} aria-label={`Table in ${name}`}>{q.text}</pre>
        : <blockquote className={`mt-1 whitespace-pre-line border-l-2 border-ps-border pl-3 leading-relaxed text-ps-body [overflow-wrap:anywhere] ${long && !open ? "line-clamp-5" : ""}`}>{q.text}</blockquote>}
      {long && (
        <Button variant="link" size="none" className="mt-1 text-3xs" aria-expanded={open} onClick={() => setOpen((v) => !v)}
          aria-label={open ? `Show less of ${name}` : `Show the whole passage of ${name}`}>
          {open ? "Show less" : "Show the whole passage"}
        </Button>
      )}
    </figure>
  );
}
