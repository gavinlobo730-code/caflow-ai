"use client";

/**
 * What the GST rate list says of the rates on a screen (POST-B-107): under a document's lines, and beside the rate of an item or a library code.
 * Nothing is blocked and no rate changes by itself: "Use 5%" is the only thing that puts one in, and a document's saved rate is never touched.
 */
import { useEffect, useMemo, useState } from "react";
import { api } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { CessInForceNotice } from "@/components/invoices/CessInForceNotice";
import type { CessTypedLine } from "@/lib/gst/cessInForce";
import { askedOf, offered, rateQuestion, ratesSaid, saidOf, type RateSaid, type RatedLine } from "@/lib/gst/rateList";

/** Asks once the lines have been still for half a second. An answer that could not be fetched is silence: this is advice. */
function useRatesSaid(on: string, lines: readonly RatedLine[], bare = false): RateSaid[] {
  const question = rateQuestion(on, lines.map((l) => askedOf(l, bare)));
  const [answer, setAnswer] = useState<{ question: string; said: RateSaid[] } | null>(null);
  useEffect(() => {
    if (!question) return;
    let live = true;
    const timer = setTimeout(() => {
      api.hsn.rateList(question)
        .then((res) => { if (live) setAnswer({ question, said: res.success ? ratesSaid(res.data) : [] }); })
        .catch(() => { /* advice that could not be fetched is not shown; the saved document asks again */ });
    }, 500);
    return () => { live = false; clearTimeout(timer); };
  }, [question]);
  return answer && answer.question === question ? answer.said : [];
}

function UseRate({ percents, onUse }: { percents: number[]; onUse: (percent: number) => void }) {
  return <>{percents.map((p) => <Button key={p} type="button" variant="link" size="none" spinner={false} className="mr-3 text-xs" onClick={() => onUse(p)}>Use {p}%</Button>)}</>;
}

/** Under the lines of an invoice or a bill. `onUse` is given while the document can still be changed. */
export function RateListNotes({ on, lines, onUse }: { on: string; lines: readonly RatedLine[]; onUse?: (line: number, percent: number) => void }) {
  const said = useRatesSaid(on, lines);
  const found = useMemo(() => lines.flatMap((line, i) => {
    const s = saidOf(line, said);
    return s && (s.warning || s.note) ? [{ line: i, said: s }] : [];
  }), [lines, said]);
  if (found.length === 0) return null;
  return (
    <div className="mt-2" data-rate-list>
      <Callout tone={found.some((f) => f.said.warning) ? "attention" : "note"} title="Is this GST rate still the one in force?">
        <ul className="space-y-2">
          {found.map((f) => (
            <li key={f.line}>
              <span className="font-medium">Line {f.line + 1}.</span> {f.said.warning ?? f.said.note}
              {onUse && <span className="block"><UseRate percents={offered(f.said).map((o) => o.percent).filter((p) => p * 100 !== f.said.rate_bps)} onUse={(p) => onUse(f.line, p)} /></span>}
            </li>
          ))}
        </ul>
      </Callout>
    </div>
  );
}

/** Beside the rate of one item or library code: the rates its code can carry, whatever rate it has now. */
export function RateListHint({ on, line, onUse }: { on: string; line: RatedLine; onUse: (percent: number) => void }) {
  const lines = useMemo(() => [line], [line]);
  const s = saidOf(line, useRatesSaid(on, lines, true), true);
  if (!s || (s.rates ?? []).length === 0) return null;
  return (
    <div data-rate-list>
      <Callout tone={s.warning ? "attention" : "note"} title={s.warning ? "Is this GST rate still the one in force?" : "What the GST rate list gives this code"}>
        {(s.warning ?? s.note) && <p>{s.warning ?? s.note}</p>}
        <ul className="mt-1 space-y-1">
          {offered(s).map((o) => <li key={o.percent}><span className="font-medium">{o.percent}%</span> for {o.words}</li>)}
        </ul>
        <UseRate percents={offered(s).map((o) => o.percent).filter((p) => p * 100 !== s.rate_bps)} onUse={onUse} />
      </Callout>
    </div>
  );
}

/** The two questions a document's tax rates raise on their own day: a cess that ended (POST-A-764) and a rate the notification does not give. */
export function LineRateNotices({ on, lines, side, onUse }: {
  on: string; lines: readonly (CessTypedLine & RatedLine)[]; side: "sale" | "purchase"; onUse: (line: number, percent: number) => void;
}) {
  return <><CessInForceNotice on={on} lines={lines} side={side} /><RateListNotes on={on} lines={lines} onUse={onUse} /></>;
}
