"use client";

/**
 * The workflow builder (POST-A-200): a Partner names a workflow, chooses what starts it and lists its steps.
 *
 * WHAT IT OFFERS IS WHAT RUNS. The triggers, the step kinds and the returns a deadline workflow can be limited to are the
 * server's answer (`GET /api/workflows/builder-options`), so this screen never offers a trigger nothing fires or a step the
 * engine would skip. It holds no rule of its own: the server checks every save (a wait's hours, a name) and answers in words.
 */
import { useEffect, useMemo, useState } from "react";
import { ArrowDown, ArrowUp, Plus, Trash2 } from "lucide-react";
import { api } from "@/lib/api";
import { Modal } from "@/components/ui/modal";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { ClientLookup } from "@/components/lookups/ClientLookup";
import { getClients } from "@/lib/data/clients";
import type { Client } from "@/lib/types";
import { PRODUCT_NAME } from "../../lib/brand.ts";

export interface BuilderChoice { key: string; label: string }
export interface StarterState {
  starter_key: string;
  name: string;
  description: string;
  installed: boolean;
  template_id: string | null;
  archived: boolean;
}
export interface BuilderOptions {
  triggers: BuilderChoice[];
  step_kinds: BuilderChoice[];
  deadline_kinds: BuilderChoice[];
  starter_days_before: number;
  starters: StarterState[];
}

/** One step as the builder edits it. `kind` is a step kind's key from the server. */
interface DraftStep {
  kind: string;
  title: string;
  description: string;
  hours: string;
  priority: string;
  dueOnDeadline: boolean;
  approverRole: string;
  waitHours: string;
}

export interface EditableTemplate {
  id: string;
  name: string;
  description?: string | null;
  category?: string;
  trigger_type: string;
  trigger_config?: Record<string, unknown> | null;
  conditions?: { rules?: Array<{ field?: string; value?: string }> } | null;
  is_active?: boolean;
  steps?: Array<{ step_type: string; name: string; config?: { action_type?: string; params?: Record<string, unknown>;
    approver_role?: string; title?: string; due_hours?: number; delay_hours?: number } }>;
}

const CATEGORIES: BuilderChoice[] = [
  { key: "general", label: "General" }, { key: "gst", label: "GST" }, { key: "tds", label: "TDS" },
  { key: "income_tax", label: "Income tax" }, { key: "mca", label: "MCA" }, { key: "payroll", label: "Payroll" },
  { key: "accounting", label: "Accounting" }, { key: "onboarding", label: "Onboarding" }, { key: "compliance", label: "Compliance" },
];

const PRIORITIES: BuilderChoice[] = [
  { key: "low", label: "Low" }, { key: "medium", label: "Medium" }, { key: "high", label: "High" }, { key: "critical", label: "Critical" },
];

const BOX = "w-full rounded-lg border border-ps-border bg-white px-3 py-2 text-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-brand";

function blankStep(kind: string): DraftStep {
  return { kind, title: "", description: "", hours: "", priority: "medium", dueOnDeadline: false, approverRole: "Partner", waitHours: "24" };
}

function stepFromSaved(step: NonNullable<EditableTemplate["steps"]>[number]): DraftStep | null {
  const config = step.config ?? {};
  const params = config.params ?? {};
  if (step.step_type === "action" && (config.action_type === "create_task" || config.action_type === "send_notification")) {
    return {
      ...blankStep(config.action_type),
      title: String(params.title ?? step.name ?? ""),
      description: String(params.description ?? params.message ?? ""),
      hours: params.estimated_hours != null ? String(params.estimated_hours) : "",
      priority: String(params.priority ?? "medium"),
      dueOnDeadline: Boolean(params.due_on_the_deadline),
    };
  }
  if (step.step_type === "approval") {
    return { ...blankStep("approval"), title: String(config.title ?? step.name ?? ""), description: "",
      approverRole: config.approver_role === "Manager" ? "Manager" : "Partner",
      waitHours: config.due_hours != null ? String(config.due_hours) : "48" };
  }
  if (step.step_type === "delay") {
    return { ...blankStep("delay"), title: step.name ?? "Wait", waitHours: config.delay_hours != null ? String(config.delay_hours) : "24" };
  }
  return null;
}

/** A whole number typed in a box, or null when the box cannot be read as one. */
function wholeNumber(text: string): number | null {
  const t = text.trim();
  return /^\d+$/.test(t) ? Number(t) : null;
}

/** A number of hours typed in a box (decimals allowed), or null when it cannot be read. */
function hoursNumber(text: string): number | null {
  const t = text.trim();
  return /^\d+(\.\d+)?$/.test(t) ? Number(t) : null;
}

export function WorkflowBuilderDialog({
  options, template, onClose, onSaved,
}: {
  options: BuilderOptions;
  template: EditableTemplate | null;
  onClose: () => void;
  onSaved: () => void;
}) {
  const kindLabel = useMemo(() => Object.fromEntries(options.step_kinds.map((k) => [k.key, k.label])), [options.step_kinds]);
  const savedSteps = (template?.steps ?? []).map(stepFromSaved);
  const unreadable = savedSteps.filter((s) => s === null).length;
  const [name, setName] = useState(template?.name ?? "");
  const [description, setDescription] = useState(template?.description ?? "");
  const [category, setCategory] = useState(template?.category ?? "general");
  const offered = options.triggers.some((t) => t.key === template?.trigger_type);
  const [trigger, setTrigger] = useState(offered && template ? template.trigger_type : (options.triggers[0]?.key ?? "manual"));
  const savedDays = template?.trigger_config && typeof template.trigger_config.days_before === "number"
    ? String(template.trigger_config.days_before) : String(options.starter_days_before);
  const [daysBefore, setDaysBefore] = useState(savedDays);
  const savedKind = (template?.conditions?.rules ?? []).find((r) => r.field === "obligation_type")?.value ?? "";
  const [deadlineKind, setDeadlineKind] = useState(savedKind);
  const [switchOn, setSwitchOn] = useState(Boolean(template?.is_active));
  const [steps, setSteps] = useState<DraftStep[]>(savedSteps.filter((s): s is DraftStep => s !== null));
  const [error, setError] = useState<string | null>(null);

  const update = (i: number, patch: Partial<DraftStep>) =>
    setSteps((prev) => prev.map((s, j) => (j === i ? { ...s, ...patch } : s)));
  const move = (i: number, by: number) =>
    setSteps((prev) => {
      const next = [...prev];
      const [one] = next.splice(i, 1);
      next.splice(i + by, 0, one);
      return next;
    });

  const buildSteps = (): { steps: unknown[] } | { problem: string } => {
    const out: unknown[] = [];
    for (const [i, s] of steps.entries()) {
      const where = `Step ${i + 1}`;
      if (s.kind === "create_task" || s.kind === "send_notification") {
        if (!s.title.trim()) return { problem: `${where} needs a title.` };
        const params: Record<string, unknown> = { title: s.title.trim() };
        if (s.kind === "create_task") {
          if (s.description.trim()) params.description = s.description.trim();
          if (s.hours.trim()) {
            const h = hoursNumber(s.hours);
            if (h === null) return { problem: `${where}: the hours box cannot be read as a number.` };
            params.estimated_hours = h;
          }
          params.priority = s.priority;
          if (trigger === "compliance_deadline" && s.dueOnDeadline) params.due_on_the_deadline = true;
        } else {
          params.message = s.description.trim();
        }
        out.push({ step_order: i, step_type: "action", name: s.title.trim(), config: { action_type: s.kind, params } });
      } else if (s.kind === "approval") {
        if (!s.title.trim()) return { problem: `${where} needs a title.` };
        const due = wholeNumber(s.waitHours);
        if (due === null) return { problem: `${where}: the hours to answer cannot be read as a whole number.` };
        out.push({ step_order: i, step_type: "approval", name: s.title.trim(),
          config: { approver_role: s.approverRole, title: s.title.trim(), due_hours: due } });
      } else if (s.kind === "delay") {
        const h = wholeNumber(s.waitHours);
        if (h === null) return { problem: `${where}: the hours to wait cannot be read as a whole number.` };
        out.push({ step_order: i, step_type: "delay", name: `Wait ${h} hours`, config: { delay_hours: h } });
      }
    }
    return { steps: out };
  };

  const save = async () => {
    setError(null);
    if (!name.trim()) { setError("Give the workflow a name."); return; }
    if (steps.length === 0) { setError("Add at least one step."); return; }
    const built = buildSteps();
    if ("problem" in built) { setError(built.problem); return; }
    let triggerConfig: Record<string, unknown> = {};
    let conditions: Record<string, unknown> = {};
    if (trigger === "compliance_deadline") {
      const days = wholeNumber(daysBefore);
      if (days === null) { setError("The days before the deadline cannot be read as a whole number."); return; }
      triggerConfig = { days_before: days };
      if (deadlineKind) {
        conditions = { logic: "AND", groups: [], rules: [{ field: "obligation_type", operator: "equals", value: deadlineKind, value_type: "string" }] };
      }
    }
    const body = { name: name.trim(), description: description.trim() || null, category, trigger_type: trigger,
      trigger_config: triggerConfig, conditions, steps: built.steps, is_active: trigger === "manual" ? false : switchOn };
    try {
      const res = template
        ? await api.workflowEngine.updateTemplate(template.id, body)
        : await api.workflowEngine.createTemplate(body);
      const answer = res as { success?: boolean; error?: string | null } | null;
      if (answer && answer.success === false) throw new Error(answer.error || "The workflow could not be saved.");
      onSaved();
    } catch (e) {
      setError(e instanceof Error ? e.message : "The workflow could not be saved. Please try again.");
    }
  };

  return (
    <Modal
      title={template ? "Edit workflow" : "New workflow"}
      onClose={onClose}
      maxWidthClass="max-w-2xl"
      footer={
        <div className="flex flex-wrap items-center justify-end gap-2">
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          <Button onClick={() => save()}>{template ? "Save changes" : "Save workflow"}</Button>
        </div>
      }
    >
      <div className="grid gap-4">
        {unreadable > 0 && (
          <p className="rounded-lg border border-state-attention-border bg-state-attention-surface px-3 py-2 text-xs text-state-attention">
            {unreadable === 1 ? "One step" : `${unreadable} steps`} of this workflow cannot be edited here (a kind of step the builder
            does not offer) and would be removed by saving. Cancel to keep it as it is.
          </p>
        )}
        <Field label="Name" required>
          <input className={BOX} value={name} onChange={(e) => setName(e.target.value)} maxLength={200} />
        </Field>
        <Field label="What it is for" hint="Optional. Shown under the name in the list.">
          <textarea className={BOX} rows={2} value={description} onChange={(e) => setDescription(e.target.value)} />
        </Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Area">
            <select className={BOX} value={category} onChange={(e) => setCategory(e.target.value)}>
              {CATEGORIES.map((c) => <option key={c.key} value={c.key}>{c.label}</option>)}
            </select>
          </Field>
          <Field label="What starts it">
            <select className={BOX} value={trigger} onChange={(e) => setTrigger(e.target.value)}>
              {options.triggers.map((t) => <option key={t.key} value={t.key}>{t.label}</option>)}
            </select>
          </Field>
        </div>
        {template && !offered && (
          <p className="text-xs text-state-attention">
            This workflow was saved with a trigger nothing in {PRODUCT_NAME} fires, so it has never started by itself. Choose one of
            the triggers above to save it.
          </p>
        )}
        {trigger === "compliance_deadline" && (
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Days before the deadline" hint="It starts once for each deadline, on the night it comes this close.">
              <input className={BOX} inputMode="numeric" value={daysBefore} onChange={(e) => setDaysBefore(e.target.value)} />
            </Field>
            <Field label="Only for this return">
              <select className={BOX} value={deadlineKind} onChange={(e) => setDeadlineKind(e.target.value)}>
                <option value="">Any deadline</option>
                {options.deadline_kinds.map((k) => <option key={k.key} value={k.key}>{k.label}</option>)}
              </select>
            </Field>
          </div>
        )}
        {trigger === "manual" ? (
          <p className="text-xs text-ps-hint">A person starts this one for a client with Run, so there is nothing to switch on.</p>
        ) : (
          <label className="flex items-center gap-2 text-sm text-ps-body">
            <input type="checkbox" checked={switchOn} onChange={(e) => setSwitchOn(e.target.checked)} />
            Switch it on now (otherwise it is saved paused: it does not start by itself, and Run still starts it for a client)
          </label>
        )}

        <div className="grid gap-3">
          <p className="text-sm font-semibold text-ps-body">Steps, in order</p>
          {steps.length === 0 && <p className="text-xs text-ps-hint">Add the first step below.</p>}
          {steps.map((s, i) => (
            <div key={i} className="grid gap-3 rounded-xl border border-ps-border bg-ps-bg p-3" data-workflow-step="">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-xs font-semibold text-ps-label">{i + 1}. {kindLabel[s.kind] ?? s.kind}</span>
                <div className="flex items-center gap-1">
                  <Button variant="ghost" size="sm" aria-label={`Move step ${i + 1} up`} disabled={i === 0} onClick={() => move(i, -1)}>
                    <ArrowUp size={14} />
                  </Button>
                  <Button variant="ghost" size="sm" aria-label={`Move step ${i + 1} down`} disabled={i === steps.length - 1} onClick={() => move(i, 1)}>
                    <ArrowDown size={14} />
                  </Button>
                  <Button variant="ghost" size="sm" aria-label={`Remove step ${i + 1}`} onClick={() => setSteps((prev) => prev.filter((_, j) => j !== i))}>
                    <Trash2 size={14} />
                  </Button>
                </div>
              </div>
              {s.kind !== "delay" && (
                <Field label="Title" required>
                  <input className={BOX} value={s.title} onChange={(e) => update(i, { title: e.target.value })} maxLength={200} />
                </Field>
              )}
              {(s.kind === "create_task" || s.kind === "send_notification") && (
                <Field label={s.kind === "create_task" ? "What to do" : "Message"}>
                  <textarea className={BOX} rows={2} value={s.description} onChange={(e) => update(i, { description: e.target.value })} />
                </Field>
              )}
              {s.kind === "create_task" && (
                <div className="grid gap-3 sm:grid-cols-2">
                  <Field label="Hours it takes" hint="Optional.">
                    <input className={BOX} inputMode="decimal" value={s.hours} onChange={(e) => update(i, { hours: e.target.value })} />
                  </Field>
                  <Field label="Priority">
                    <select className={BOX} value={s.priority} onChange={(e) => update(i, { priority: e.target.value })}>
                      {PRIORITIES.map((p) => <option key={p.key} value={p.key}>{p.label}</option>)}
                    </select>
                  </Field>
                  {trigger === "compliance_deadline" && (
                    <label className="flex items-center gap-2 text-sm text-ps-body sm:col-span-2">
                      <input type="checkbox" checked={s.dueOnDeadline} onChange={(e) => update(i, { dueOnDeadline: e.target.checked })} />
                      The task falls due on the deadline that started the workflow
                    </label>
                  )}
                </div>
              )}
              {s.kind === "send_notification" && (
                <p className="text-xs text-ps-hint">The notification goes to the firm&apos;s notifications list; it is not sent to the client.</p>
              )}
              {s.kind === "approval" && (
                <div className="grid gap-3 sm:grid-cols-2">
                  <Field label="Who approves">
                    <select className={BOX} value={s.approverRole} onChange={(e) => update(i, { approverRole: e.target.value })}>
                      <option value="Partner">A Partner</option>
                      <option value="Manager">A Manager</option>
                    </select>
                  </Field>
                  <Field label="Hours to answer">
                    <input className={BOX} inputMode="numeric" value={s.waitHours} onChange={(e) => update(i, { waitHours: e.target.value })} />
                  </Field>
                </div>
              )}
              {s.kind === "delay" && (
                <Field label="Hours to wait" hint="The run stops here and goes on once this many hours have passed.">
                  <input className={BOX} inputMode="numeric" value={s.waitHours} onChange={(e) => update(i, { waitHours: e.target.value })} />
                </Field>
              )}
            </div>
          ))}
          <div className="flex flex-wrap gap-2">
            {options.step_kinds.map((k) => (
              <Button key={k.key} variant="outline" size="sm" onClick={() => setSteps((prev) => [...prev, blankStep(k.key)])}>
                <Plus size={12} /> {k.label}
              </Button>
            ))}
          </div>
        </div>
        {error && <p role="alert" className="text-sm text-state-problem">{error}</p>}
      </div>
    </Modal>
  );
}

/** Start one workflow for one client, by hand. */
export function RunForClientDialog({ template, onClose, onStarted }: {
  template: { id: string; name: string };
  onClose: () => void;
  onStarted: (message: string) => void;
}) {
  const [clients, setClients] = useState<Client[]>([]);
  const [clientId, setClientId] = useState("");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    getClients().then(setClients).catch((e) => setError(e instanceof Error ? e.message : "The clients could not be read."));
  }, []);

  const run = async () => {
    setError(null);
    if (!clientId) { setError("Choose the client to run it for."); return; }
    try {
      const res = await api.workflowEngine.triggerTemplate(template.id, { client_id: clientId }) as {
        success?: boolean; error?: string | null;
        data?: { instances_started?: number; instances?: Array<{ status?: string; message?: string }> };
      };
      if (res?.success === false) throw new Error(res.error || "The workflow could not be started.");
      const started = res?.data?.instances_started ?? 0;
      const first = res?.data?.instances?.[0];
      if (started > 0) onStarted(`${template.name} started for the client.`);
      else setError(first?.message || (first?.status === "duplicate_skipped"
        ? "This workflow is already running, or has run, for this client with the same details."
        : "The workflow did not start."));
    } catch (e) {
      setError(e instanceof Error ? e.message : "The workflow could not be started. Please try again.");
    }
  };

  return (
    <Modal
      title={`Run ${template.name}`}
      onClose={onClose}
      maxWidthClass="max-w-md"
      footer={
        <div className="flex flex-wrap items-center justify-end gap-2">
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          <Button onClick={() => run()}>Run it</Button>
        </div>
      }
    >
      <div className="grid gap-3">
        <Field label="For which client" required>
          <ClientLookup clients={clients} value={clientId} onChange={setClientId} ariaLabel="For which client" />
        </Field>
        {error && <p role="alert" className="text-sm text-state-problem">{error}</p>}
      </div>
    </Modal>
  );
}
