"use client";

import { formatPaise } from "@/lib/money/format";
import { formatMonthYear } from "@/lib/dates/format";
import { days, whyNotYet, type DisposalPreview, type MonthOfSale } from "@/lib/fixedAssets/disposal";

/** Whether the day of the sale is one of the days charged: both figures as the server worked them out, and the CA's choice between them. */
function TheDayOfTheSale({ month, chosen, onChoose }: { month: MonthOfSale; chosen: boolean | null; onChoose: (counted: boolean) => void }) {
  return (
    <fieldset className="space-y-1.5">
      <legend className="text-xs font-medium text-ps-ink">Is the day of the sale counted for depreciation?</legend>
      {(month.readings ?? []).map((r) => (
        <label key={String(r.day_counted)} className="flex items-start gap-2 text-xs text-ps-body">
          <input type="radio" name="the-day-of-the-sale" className="mt-0.5" checked={chosen === r.day_counted} onChange={() => onChoose(r.day_counted)} />
          <span>
            {r.day_counted ? "Yes" : "No"}: {days(r.days)} of {formatMonthYear(month.month)}, <span className="font-mono">{formatPaise(r.depreciation_paise)}</span>
          </span>
        </label>
      ))}
      <p className="text-2xs text-ps-hint">{month.note} The words do not say whether that day is one of them, so the choice is yours and is kept with the disposal.</p>
    </fieldset>
  );
}

function Row({ label, value, tone = "text-ps-ink" }: { label: string; value: string; tone?: string }) {
  return (
    <div className="flex justify-between gap-3">
      <span className="text-ps-label">{label}</span>
      <span className={`font-mono whitespace-nowrap ${tone}`}>{value}</span>
    </div>
  );
}

/** What this disposal comes to, off the server's own answer. What it cannot know yet reads "Not known yet", with the reason under it. */
export function DisposalFigures({ preview, failed, proceedsPaise, dayCounted, onChoose }: {
  preview: DisposalPreview | null;
  failed: boolean;
  proceedsPaise: number | null;
  dayCounted: boolean | null;
  onChoose: (counted: boolean) => void;
}) {
  const month = preview?.month_of_sale ?? null;
  const reading = (month?.readings ?? []).find((r) => !month?.choice_needed || r.day_counted === dayCounted) ?? null;
  const known = (v: number | null | undefined) => (typeof v === "number" ? formatPaise(v) : "Not known yet");
  // The server sends both readings with what each comes to, so choosing one shows its figures at once.
  const gain = proceedsPaise === null ? null : reading?.gain_loss_paise ?? preview?.gain_loss_paise ?? null;
  const why = whyNotYet(preview, dayCounted);
  return (
    <div className="space-y-3" data-testid="disposal-figures">
      {month?.choice_needed && <TheDayOfTheSale month={month} chosen={dayCounted} onChoose={onChoose} />}
      <div className="bg-ps-bg rounded-lg px-4 py-3 text-xs space-y-1">
        {reading && reading.adjustment_paise !== 0 && (
          <Row label={reading.adjustment_paise > 0 ? `Depreciation for ${days(reading.days)} to the sale` : "Depreciation charged after the sale, taken back"}
               value={formatPaise(Math.abs(reading.adjustment_paise))} />
        )}
        <Row label="WDV at disposal" value={known(reading?.wdv_at_disposal ?? preview?.wdv_at_disposal)} />
        <Row label="Sale proceeds (incl. GST)" value={proceedsPaise === null ? "—" : formatPaise(proceedsPaise)} />
        {(preview?.tax_charged_paise ?? 0) > 0 && <Row label="Output tax on the transaction value (s.15)" value={`−${formatPaise(preview!.tax_charged_paise)}`} />}
        <div className="border-t border-ps-border pt-1 mt-1 font-semibold">
          <Row label="Profit or loss on disposal" value={known(gain)} tone={gain === null ? "text-ps-label" : gain >= 0 ? "text-state-ready" : "text-state-problem"} />
        </div>
      </div>
      {failed && <p role="alert" className="text-2xs text-state-problem">These figures could not be worked out. Change the date or the proceeds to try again.</p>}
      {why && <p className="text-2xs text-state-attention">{why}</p>}
    </div>
  );
}
