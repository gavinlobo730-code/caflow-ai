"use client";

/** The week a timesheet screen is showing, with a button either side. The week is the server's: it names the Monday and the Sunday. */
import { ChevronLeft, ChevronRight } from "lucide-react";
import { Button } from "@/components/ui/button";
import { formatDate } from "@/lib/dates/format";
import { weekFrom } from "@/lib/time/timesheets";

export function WeekPicker({ weekStart, weekEnd, disabled, onPick }: { weekStart: string; weekEnd: string; disabled: boolean; onPick: (week: string) => void }) {
  return (
    <div className="flex items-center gap-2" data-week={weekStart}>
      <Button variant="outline" size="sm" aria-label="The week before" disabled={disabled} onClick={() => onPick(weekFrom(weekStart, -1))}><ChevronLeft size={14} /></Button>
      <p className="text-sm font-semibold text-ps-ink">{formatDate(weekStart)} to {formatDate(weekEnd)}</p>
      <Button variant="outline" size="sm" aria-label="The week after" disabled={disabled} onClick={() => onPick(weekFrom(weekStart, 1))}><ChevronRight size={14} /></Button>
    </div>
  );
}
