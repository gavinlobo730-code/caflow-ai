import * as React from "react";
import { cn } from "@/lib/utils";

/**
 * A figure tile, as design E1d draws one (POST-A-679, the owner's choice of 10-12-2026, IST): a white card, the label in the
 * label grey above the figure, the figure in dark ink, and a short bar under it in the colour of what the figure means.
 *
 * WHY THE COLOUR IS ON THE BAR AND NOT ON THE FIGURE. A tile used to tint its whole card (an amber card for "Outstanding", a blue
 * one for "Issued", a green one for "Paid") and colour the figure to match, so three tiles side by side were three colours of
 * card and three colours of number. The new look keeps every figure in the one ink, where it reads best, and lets a 4-pixel bar
 * say which kind of figure it is. The bar is decoration for the eye only (`aria-hidden`): the label already says what the
 * figure is, and the colour never carries a meaning the words do not.
 *
 * A tile with no `tone` has no bar: a count or a total that is neither owed, settled nor late is not given a colour to have one.
 */
export type FigureTone = "attention" | "working" | "ready" | "problem";

const BAR: Record<FigureTone, string> = {
  attention: "bg-state-attention",
  working: "bg-state-working",
  ready: "bg-state-ready",
  problem: "bg-state-problem",
};

export function FigureTile({
  label,
  value,
  tone,
  className,
}: {
  label: React.ReactNode;
  value: React.ReactNode;
  tone?: FigureTone;
  className?: string;
}) {
  return (
    <div className={cn("rounded-xl border border-ps-border bg-white p-4 shadow-sm", className)}>
      <p className="text-xs text-ps-label">{label}</p>
      <p className="mt-1 text-lg font-bold tabular-nums text-ps-ink sm:text-xl">{value}</p>
      {tone && <span aria-hidden="true" data-tone={tone} className={cn("mt-2 block h-1 w-9 rounded-full", BAR[tone])} />}
    </div>
  );
}
