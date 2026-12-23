"use client";

/**
 * LossSetOffWorking — where each loss went in a computation: the year's own first, then the ones brought forward (IT-10; POST-A-074).
 *
 * Every figure, section and reason is the server's. A loss that found no home is SHOWN with nothing set off and its reason: a zero beside
 * "set off" and a loss missing from the list are opposite statements, and a CA needs the first.
 */
import { formatWhole } from "@/lib/money/format";
import { lossLabel, type LossTypeRule } from "@/components/tax/RecordLossForm";

/** A loss of the year itself (IT Act s.71). */
export interface CurrentYearSetOff {
  set_off_paise: number;
  lines: { head: string; section: string; loss_paise: number; against: { head: string; amount_paise: number }[]; left_paise: number }[];
}

export interface BroughtForwardSetOff {
  set_off_paise: number;
  lines: {
    loss_type: string;
    section: string;
    offered_paise: number;
    set_off_paise: number;
    carried_forward_paise: number;
    against: string[];
    reasons: string[];
    /** The record this figure came from, when it came from one (POST-A-073). */
    loss_id?: string | null;
  }[];
  /** A loss whose offered figure the SERVER took from its record and not from the figure this screen sent, with the server's own sentence.
   *  Empty when every figure was as sent. */
  offered_from_record?: { loss_id: string; sent_paise: number; offered_paise: number; note: string }[];
}

export function LossSetOffWorking({ currentYear, broughtForward, lossTypes }: {
  currentYear?: CurrentYearSetOff;
  broughtForward?: BroughtForwardSetOff;
  lossTypes: LossTypeRule[];
}) {
  const year = currentYear?.lines ?? [];
  const earlier = broughtForward?.lines ?? [];
  return (
    <>
      {currentYear && year.length > 0 && (
        <div className="mt-3 border-t border-ps-border pt-2 space-y-1.5" data-testid="current-year-losses">
          <p className="text-3xs font-semibold text-ps-body">This year&apos;s losses — {formatWhole(currentYear.set_off_paise)} set off against other heads</p>
          {year.map((ln) => (
            <p key={ln.head} className={`text-3xs ${ln.against.length ? "text-ps-ink" : "text-ps-hint"}`}>
              <span className="font-mono">{ln.section}</span> {ln.head}, loss of {formatWhole(ln.loss_paise)}:{" "}
              {ln.against.length ? ln.against.map((a) => `${formatWhole(a.amount_paise)} against ${a.head}`).join(", ") : "nothing set off"}
              {ln.left_paise > 0 ? `; ${formatWhole(ln.left_paise)} left` : ""}
            </p>
          ))}
        </div>
      )}
      {broughtForward && earlier.length > 0 && (
        <div className="mt-3 border-t border-ps-border pt-2 space-y-1.5">
          <p className="text-3xs font-semibold text-ps-body">Brought-forward losses — {formatWhole(broughtForward.set_off_paise)} set off</p>
          {(broughtForward.offered_from_record ?? []).map((n) => <p key={n.loss_id} className="text-3xs text-ps-label">{n.note}</p>)}
          {earlier.map((ln, i) => (
            <div key={i} className="text-3xs">
              <p className={ln.set_off_paise > 0 ? "text-ps-ink" : "text-ps-hint"}>
                <span className="font-mono">{ln.section}</span> {lossLabel(lossTypes, ln.loss_type)} — {formatWhole(ln.set_off_paise)} set off
                {ln.against.length ? ` against ${ln.against.join(", ").replace(/_/g, " ")}` : ""}
                {ln.carried_forward_paise > 0 ? `, ${formatWhole(ln.carried_forward_paise)} carried forward` : ""}
              </p>
              {ln.reasons.map((r, j) => <p key={j} className="text-3xs text-ps-hint pl-3">{r}</p>)}
            </div>
          ))}
        </div>
      )}
    </>
  );
}

/** How much of a loss from the business head goes against each capital gain. The Act says it "may", and each gain bears a rate of its own, so
 *  the CA says it and nothing here proposes a figure. Empty is nothing. */
export type GainsChoice = { stcg: string; ltcg: string; ltcg_other: string };
export const NO_GAINS_CHOICE: GainsChoice = { stcg: "", ltcg: "", ltcg_other: "" };
export const GAINS_BOXES: { key: keyof GainsChoice; label: string }[] = [
  { key: "stcg", label: "Against short-term gains (₹)" },
  { key: "ltcg", label: "Against LTCG on listed equity (₹)" },
  { key: "ltcg_other", label: "Against other LTCG (₹)" },
];

export function LossesAgainstGains({ value, onChange }: { value: GainsChoice; onChange: (next: GainsChoice) => void }) {
  return (
    <fieldset className="rounded-lg border border-ps-border bg-ps-bg p-3 space-y-2" data-testid="losses-against-gains">
      <legend className="text-3xs font-semibold text-ps-body px-1">Losses against capital gains</legend>
      <p className="text-3xs text-ps-label">
        This year&apos;s loss, or depreciation brought forward, may also be set against a capital gain. The gains are taxed at rates of their own, so
        you choose how much goes against which. Left empty, none does.
      </p>
      <div className="grid grid-cols-3 gap-2 max-sm:grid-cols-1">
        {GAINS_BOXES.map(({ key, label }) => (
          <label key={key} className="text-3xs text-ps-label">
            {label}
            <input inputMode="decimal" placeholder="0" value={value[key]} onChange={(e) => onChange({ ...value, [key]: e.target.value })}
              className="mt-1 w-full text-xs px-3 py-1.5 border border-ps-border rounded-lg bg-white" />
          </label>
        ))}
      </div>
    </fieldset>
  );
}
