/**
 * Weeks of time, as the screens read them (POST-B-325): the member's own week, and the approver's list of everybody's.
 *
 * NOTHING IS WORKED OUT HERE. Which days a week is, what was recorded in it, where it stands and what a person may do about it are the server's
 * (`apps/api/services/timesheet_service.py`); each reader returns null for an answer that is not the thing, which the screen says as "could not be read".
 *
 * Pure: no React and no request.
 */
import { arrayOrEmpty, objectOrNull } from "../api/shape.ts";
import { fromLocalISO, toLocalISO } from "../dateMath.ts";

const text = (v: unknown): string | null => (typeof v === "string" && v.trim() ? v : null);
const whole = (v: unknown): number | null => (typeof v === "number" && Number.isInteger(v) ? v : null);

export type WeekStatus = "open" | "submitted" | "approved" | "returned";
const STATUSES: readonly string[] = ["open", "submitted", "approved", "returned"];
const statusOf = (v: unknown): WeekStatus | null => (typeof v === "string" && STATUSES.includes(v) ? (v as WeekStatus) : null);

/** The colour a status is drawn in; the words are the server's. */
export const STATUS_TONE: Readonly<Record<WeekStatus, "neutral" | "attention" | "ready" | "problem">> = {
  open: "neutral", submitted: "attention", approved: "ready", returned: "problem",
};

export interface MyWeek {
  weekStart: string;
  weekEnd: string;
  status: WeekStatus;
  statusWords: string;
  note: string | null;
  decidedByName: string | null;
  decidedAt: string | null;
  submittedAt: string | null;
  minutes: number;
  billableMinutes: number;
  entries: number;
  running: number;
  days: { day: string; minutes: number; billableMinutes: number }[];
  canSubmit: boolean;
  /** Why it cannot be sent, in the server's words, or null when it can. */
  whyNot: string | null;
  canTakeBack: boolean;
}

export function readMyWeek(data: unknown): MyWeek | null {
  const o = objectOrNull<Record<string, unknown>>(data);
  const weekStart = text(o?.week_start), weekEnd = text(o?.week_end), status = statusOf(o?.status), statusWords = text(o?.status_words);
  const minutes = whole(o?.minutes), billableMinutes = whole(o?.billable_minutes), entries = whole(o?.entries);
  if (!o || !weekStart || !weekEnd || !status || !statusWords || minutes === null || billableMinutes === null || entries === null || !Array.isArray(o.days)) return null;
  const days: MyWeek["days"] = [];
  for (const raw of arrayOrEmpty<unknown>(o.days)) {
    const d = objectOrNull<Record<string, unknown>>(raw);
    const day = text(d?.day), m = whole(d?.minutes), b = whole(d?.billable_minutes);
    if (!day || m === null || b === null) return null;
    days.push({ day, minutes: m, billableMinutes: b });
  }
  return {
    weekStart, weekEnd, status, statusWords, note: text(o.note), decidedByName: text(o.decided_by_name), decidedAt: text(o.decided_at), submittedAt: text(o.submitted_at),
    minutes, billableMinutes, entries, running: whole(o.running) ?? 0, days, canSubmit: o.can_submit === true, whyNot: text(o.why_not), canTakeBack: o.can_take_back === true,
  };
}

export interface TeamMemberWeek {
  userId: string;
  name: string;
  status: WeekStatus;
  statusWords: string;
  submittedAt: string | null;
  decidedByName: string | null;
  note: string | null;
  /** Null when the week has time for a client this person is not assigned to: they are told there is some, not how much. */
  minutes: number | null;
  billableMinutes: number | null;
  unpriced: number | null;
  canApprove: boolean;
  canSendBack: boolean;
  whyNot: string | null;
}
export interface TeamWeek {
  weekStart: string;
  weekEnd: string;
  members: TeamMemberWeek[];
  waiting: { weekStart: string; count: number }[];
  waitingMore: boolean;
}

/** The weeks other than the one on the screen in which somebody waits. */
export function waitingElsewhere(team: TeamWeek | null): TeamWeek["waiting"] {
  return arrayOrEmpty<TeamWeek["waiting"][number]>(team?.waiting).filter((w) => w.weekStart !== team?.weekStart);
}

export function readTeamWeek(data: unknown): TeamWeek | null {
  const o = objectOrNull<Record<string, unknown>>(data);
  const weekStart = text(o?.week_start), weekEnd = text(o?.week_end);
  if (!o || !weekStart || !weekEnd || !Array.isArray(o.members)) return null;
  const members: TeamMemberWeek[] = [];
  for (const raw of arrayOrEmpty<unknown>(o.members)) {
    const m = objectOrNull<Record<string, unknown>>(raw);
    const userId = text(m?.user_id), name = text(m?.name), status = statusOf(m?.status), statusWords = text(m?.status_words);
    if (!m || !userId || !name || !status || !statusWords) return null;   // a short list would leave somebody's week undecided without a word
    members.push({
      userId, name, status, statusWords, submittedAt: text(m.submitted_at), decidedByName: text(m.decided_by_name), note: text(m.note),
      minutes: whole(m.minutes), billableMinutes: whole(m.billable_minutes), unpriced: whole(m.unpriced),
      canApprove: m.can_approve === true, canSendBack: m.can_send_back === true, whyNot: text(m.why_not),
    });
  }
  const waiting: TeamWeek["waiting"] = [];
  for (const raw of arrayOrEmpty<unknown>(o.waiting)) {
    const w = objectOrNull<Record<string, unknown>>(raw);
    const start = text(w?.week_start), count = whole(w?.count);
    if (start && count) waiting.push({ weekStart: start, count });
  }
  return { weekStart, weekEnd, members, waiting, waitingMore: o.waiting_more === true };
}

/** The Monday a number of weeks from this one, for the buttons beside the week's name. Days are counted, never milliseconds. */
export function weekFrom(weekStart: string, weeks: number): string {
  const day = fromLocalISO(weekStart);
  if (!day) return weekStart;
  day.setDate(day.getDate() + weeks * 7);
  return toLocalISO(day);
}
