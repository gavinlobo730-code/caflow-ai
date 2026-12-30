/**
 * The steps of a workflow as the builder edits them, and as they are saved (POST-A-200, POST-A-204).
 *
 * A check goes to a LATER STEP where it is not true. The server names that step by its place in the list; the builder names it by the step itself (`uid`), so moving
 * or removing a step never sends a check somewhere nobody chose. The rules of a save (what a check may ask, which words an e-mail may leave to be filled in) are the
 * server's, which answers a refusal in words; this module only reads boxes and says which one it could not.
 *
 * Pure: no React and no request.
 */
import type { Answer } from "../api/contract.ts";

/** One step as the builder edits it. `kind` is a step kind's key from the server. */
export interface DraftStep {
  uid: string;
  kind: string;
  title: string;
  /** What to do, the notification's or the mail's words, or what the document is for. */
  description: string;
  hours: string;
  priority: string;
  dueOnDeadline: boolean;
  /** Days the client is given to send a document. Empty: no day. */
  dueInDays: string;
  approverRole: string;
  waitHours: string;
  /** What an AI step works on: how a document is read, what is summed up, or what a message is for (POST-A-051). */
  aiAbout: string;
  /** What a check asks, and the step it goes to where that is not true ("" ends the run there). */
  check: string;
  otherwise: string;
}

export interface SavedStep {
  step_type: string;
  name: string;
  config?: { action_type?: string; params?: Record<string, unknown>; approver_role?: string; title?: string; due_hours?: number; delay_hours?: number;
    check?: string; otherwise?: number | null };
}

let count = 0;
const nextUid = () => `s${++count}`;

export function blankStep(kind: string): DraftStep {
  return { uid: nextUid(), kind, title: "", description: "", hours: "", priority: "medium", dueOnDeadline: false, dueInDays: "", approverRole: "Partner", waitHours: "24", aiAbout: "",
    check: "", otherwise: "" };
}

/** A whole number typed in a box, or null when the box cannot be read as one. */
export function wholeNumber(text: string): number | null {
  const t = text.trim();
  return /^\d+$/.test(t) ? Number(t) : null;
}

/** A number of hours typed in a box (decimals allowed), or null when it cannot be read. */
function hoursNumber(text: string): number | null {
  const t = text.trim();
  return /^\d+(\.\d+)?$/.test(t) ? Number(t) : null;
}

const ACTIONS = new Set(["create_task", "send_notification", "request_document", "email_client"]);

/** Each AI step: the parameter that says what it works on, what it is called on the approvals list, and whether it takes the firm's own words. */
const AI: Record<string, { param: string; name: (s: DraftStep) => string; missing: string }> = {
  ai_read_document: { param: "read_as", name: (s) => (s.aiAbout === "notice" ? "The notice, as the AI read it" : "The bill, as the AI read it"), missing: "say what to read the document as." },
  ai_summary: { param: "of", name: (s) => (s.aiAbout === "messages" ? "The client's messages, summed up" : "The document, summed up"), missing: "say what to sum up." },
  ai_client_message: { param: "purpose", name: (s) => (s.aiAbout === "document_request" ? `Ask the client for: ${s.title.trim()}` : "A message to the client"), missing: "say what the message is for." },
};
export const isAiStep = (kind: string): boolean => kind in AI;

const text = (v: unknown): string => (v === undefined || v === null ? "" : String(v));

function stepFromSaved(step: SavedStep): DraftStep | null {
  const config = step.config ?? {}, params = config.params ?? {}, blank = blankStep("");
  if (step.step_type === "action" && config.action_type && isAiStep(config.action_type)) {
    return { ...blank, kind: config.action_type, aiAbout: text(params[AI[config.action_type].param]), title: text(params.title), description: text(params.about),
      approverRole: params.approver_role === "Manager" ? "Manager" : "Partner", dueInDays: text(params.due_in_days) };
  }
  if (step.step_type === "action" && config.action_type && ACTIONS.has(config.action_type)) {
    return { ...blank, kind: config.action_type, title: text(params.title ?? params.subject ?? step.name), description: text(params.description ?? params.message),
      hours: text(params.estimated_hours), priority: text(params.priority ?? "medium"), dueOnDeadline: Boolean(params.due_on_the_deadline), dueInDays: text(params.due_in_days) };
  }
  if (step.step_type === "approval") {
    return { ...blank, kind: "approval", title: text(config.title ?? step.name), approverRole: config.approver_role === "Manager" ? "Manager" : "Partner", waitHours: text(config.due_hours ?? 48) };
  }
  if (step.step_type === "delay") return { ...blank, kind: "delay", title: step.name ?? "Wait", waitHours: text(config.delay_hours ?? 24) };
  if (step.step_type === "condition" && config.check) return { ...blank, kind: "check", check: config.check };
  return null;
}

/** The saved steps as drafts, and how many of them the builder has no box for. */
export function stepsFromSaved(saved: readonly SavedStep[]): { steps: DraftStep[]; unreadable: number } {
  const read = saved.map(stepFromSaved);
  for (const [i, step] of read.entries()) {
    const to = saved[i].config?.otherwise;
    if (step?.kind === "check" && typeof to === "number") step.otherwise = read[to]?.uid ?? "";
  }
  const steps = read.filter((s): s is DraftStep => s !== null);
  return { steps, unreadable: read.length - steps.length };
}

/** The later steps a check at this place may go to. */
export function laterSteps(steps: readonly DraftStep[], at: number): { uid: string; place: number; step: DraftStep }[] {
  return steps.map((step, i) => ({ uid: step.uid, place: i + 1, step })).slice(at + 1);
}

type StepType = Answer<"POST /api/workflows/templates", "steps">[number]["step_type"];
type MadeStep = { name: string; type: StepType; config: Record<string, unknown> };

/** An AI step's config, or the sentence that says what is missing. */
function aiConfigOf(s: DraftStep, where: string): MadeStep | string {
  const kind = AI[s.kind], params: Record<string, unknown> = { [kind.param]: s.aiAbout, approver_role: s.approverRole };
  if (!s.aiAbout) return `${where}: ${kind.missing}`;
  if (s.kind === "ai_client_message") {
    if (!s.description.trim()) return `${where}: tell the AI what the message should say.`;
    params.about = s.description.trim();
    if (s.aiAbout === "document_request") {
      if (!s.title.trim()) return `${where}: say which document to ask for.`;
      params.title = s.title.trim();
      if (s.dueInDays.trim()) {
        const days = wholeNumber(s.dueInDays);
        if (days === null) return `${where}: the days to send it in cannot be read as a whole number.`;
        params.due_in_days = days;
      }
    }
  }
  return { name: kind.name(s).slice(0, 200), type: "action", config: { action_type: s.kind, params } };
}

/** One step's config as the server stores it, or the sentence that says which box cannot be read. */
function configOf(s: DraftStep, at: number, all: readonly DraftStep[], trigger: string): MadeStep | string {
  const where = `Step ${at + 1}`, title = s.title.trim(), said = s.description.trim();
  if (isAiStep(s.kind)) return aiConfigOf(s, where);
  if (s.kind === "delay") {
    const h = wholeNumber(s.waitHours);
    return h === null ? `${where}: the hours to wait cannot be read as a whole number.` : { name: `Wait ${h} hours`, type: "delay", config: { delay_hours: h } };
  }
  if (s.kind === "check") {
    if (!s.check) return `${where}: choose what to check.`;
    const to = all.findIndex((x) => x.uid === s.otherwise);
    if (s.otherwise && to <= at) return `${where}: choose a later step for when it is not true.`;
    return { name: "Check", type: "condition", config: { check: s.check, otherwise: s.otherwise ? to : null } };
  }
  if (!title) return `${where} needs a ${s.kind === "email_client" ? "subject" : "title"}.`;
  if (s.kind === "approval") {
    const due = wholeNumber(s.waitHours);
    return due === null ? `${where}: the hours to answer cannot be read as a whole number.`
      : { name: title, type: "approval", config: { approver_role: s.approverRole, title, due_hours: due } };
  }
  const params: Record<string, unknown> = s.kind === "email_client" ? { subject: title, message: said } : { title };
  if (s.kind === "send_notification") params.message = said;
  if ((s.kind === "create_task" || s.kind === "request_document") && said) params.description = said;
  if (s.kind === "create_task") {
    if (s.hours.trim()) {
      const h = hoursNumber(s.hours);
      if (h === null) return `${where}: the hours box cannot be read as a number.`;
      params.estimated_hours = h;
    }
    params.priority = s.priority;
    if (trigger === "compliance_deadline" && s.dueOnDeadline) params.due_on_the_deadline = true;
  }
  if (s.kind === "request_document" && s.dueInDays.trim()) {
    const days = wholeNumber(s.dueInDays);
    if (days === null) return `${where}: the days to send it in cannot be read as a whole number.`;
    params.due_in_days = days;
  }
  return { name: title, type: "action", config: { action_type: s.kind, params } };
}

/** The steps as a save sends them, or the sentence that says which one is not finished. */
export function stepsToSave(steps: readonly DraftStep[], trigger: string): { steps: { step_order: number; step_type: StepType; name: string; config: Record<string, unknown> }[] } | { problem: string } {
  const out = [];
  for (const [i, s] of steps.entries()) {
    const made = configOf(s, i, steps, trigger);
    if (typeof made === "string") return { problem: made };
    out.push({ step_order: i, step_type: made.type, name: made.name, config: made.config });
  }
  return { steps: out };
}

/** The days and the clients of a workflow that runs by itself on days. */
export interface Days { every: string; day: string; weekday: string; hour: string; allClients: boolean; clients: string[] }

export function daysFromSaved(config: Record<string, unknown> | null | undefined, mayChooseAll: boolean): Days {
  const c = config ?? {};
  return { every: text(c.every) || "month", day: text(c.day) || "1", weekday: text(c.weekday) || "mon", hour: text(c.hour) || "9",
    allClients: c.clients === undefined ? mayChooseAll : c.clients === "all", clients: Array.isArray(c.clients) ? c.clients.map(String) : [] };
}

export function daysToSave(d: Days): Record<string, unknown> {
  return { every: d.every, hour: Number(d.hour), ...(d.every === "month" ? { day: Number(d.day) } : {}), ...(d.every === "week" ? { weekday: d.weekday } : {}),
    clients: d.allClients ? "all" : d.clients };
}
