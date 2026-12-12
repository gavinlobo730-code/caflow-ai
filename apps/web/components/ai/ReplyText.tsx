import { Fragment } from "react";
import { readReply, type Segment } from "@/lib/ai/replyText";

/** An AI reply drawn as text (POST-A-677): headings, bullets, numbered lines, bold words and tables, with no `**` or pipes left
 *  showing and nothing handed to the page as HTML. A table scrolls in its own box on a narrow screen. */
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
          case "table": return (
            <div key={i} className="my-2 overflow-x-auto">
              <table className="min-w-full border-collapse text-xs">
                <thead className="bg-ps-bg">
                  <tr>{b.head.map((c, k) => <th key={k} scope="col" className="border-b border-ps-border px-2 py-1.5 text-left font-semibold text-ps-label">{words(c)}</th>)}</tr>
                </thead>
                <tbody>
                  {b.rows.map((r, k) => (
                    <tr key={k} className="border-b border-ps-border last:border-0">
                      {r.map((c, m) => <td key={m} className="px-2 py-1.5 align-top">{words(c)}</td>)}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          );
          default: return <p key={i}>{words(b.segments)}</p>;
        }
      })}
    </div>
  );
}
