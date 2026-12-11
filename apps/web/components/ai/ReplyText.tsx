import { Fragment } from "react";
import { readReply, type Segment } from "@/lib/ai/replyText";

/** An AI reply drawn as text (POST-A-677): headings, bullets, numbered lines and bold words, with no `**` left showing and
 *  nothing handed to the page as HTML. */
export function ReplyText({ text }: { text: string }) {
  const blocks = readReply(text);
  const words = (segs: Segment[]) =>
    segs.map((s, i) => (s.bold ? <strong key={i} className="font-semibold">{s.text}</strong> : <Fragment key={i}>{s.text}</Fragment>));
  return (
    <div className="space-y-1">
      {blocks.map((b, i) => {
        switch (b.kind) {
          case "blank": return <div key={i} className="h-1" aria-hidden />;
          case "heading": return <p key={i} className="mt-2 font-semibold">{words(b.segments)}</p>;
          case "bullet": return <p key={i} className="flex gap-2 pl-1"><span aria-hidden>•</span><span>{words(b.segments)}</span></p>;
          case "numbered": return <p key={i} className="flex gap-2 pl-1"><span className="tabular-nums">{b.number}.</span><span>{words(b.segments)}</span></p>;
          default: return <p key={i}>{words(b.segments)}</p>;
        }
      })}
    </div>
  );
}
