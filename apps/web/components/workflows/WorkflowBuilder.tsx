"use client";

/**
 * The workflow builder (POST-A-200): a Partner names a workflow, chooses what starts it and lists its steps.
 *
 * WHAT IT OFFERS IS WHAT RUNS. The triggers, the step kinds and the returns a deadline workflow can be limited to are the
 * server's answer (`GET /api/workflows/builder-options`), so this screen never offers a trigger nothing fires or a step the
 * engine would skip. It holds no rule of its own: the server checks every save (a wait's hours, a name) and answers in words.
 */
import { useEffect, useMemo, useState } from "react";
import { ArrowDown, ArrowUp, Plus, Trash2, X } from "lucide-react";
import { api } from "@/lib/api";
import { Modal } from "@/components/ui/modal";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { ClientLookup } from "@/components/lookups/ClientLookup";
import { getClients } from "@/lib/data/clients";
import type { Client } from "@/lib/types";
import { AiStepFields, wordsOfEarlierSteps, type AiChoices } from "@/components/workflows/AiStepFields";
import { AiDisclosure } from "@/components/ai/AiDisclosure";
import { blankStep, isAiStep, daysFromSaved, daysToSave, laterSteps, stepsFromSaved, stepsToSave, wholeNumber, type Days, type DraftStep, type SavedStep } from "@/lib/workflows/builderSteps";
import { failureSentence } from "@/lib/api/failureSentence";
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
  /** What a check may ask, and the triggers it can be asked under (null: any). */
  checks?: { key: string; label: string; triggers: string[] | null }[];
  every?: BuilderChoice[];
  /** The words an e-mail to a client may leave for the run to fill in. */
  filled_in?: { word: string; deadline_only: boolean }[];
  may_choose_all_clients?: boolean;
  /** What the steps the AI does may work on. */
  ai?: AiChoices;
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
  steps?: SavedStep[];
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

const WEEKDAYS: BuilderChoice[] = [
  { key: "mon", label: "Monday" }, { key: "tue", label: "Tuesday" }, { key: "wed", label: "Wednesday" }, { key: "thu", label: "Thursday" },
  { key: "fri", label: "Friday" }, { key: "sat", label: "Saturday" }, { key: "sun", label: "Sunday" },
];

/** What the box under a step's title holds, by the kind of step. */
const WORDS: Record<string, string> = { create_task: "What to do", send_notification: "Message", request_document: "What it is for", email_client: "Message" };

const upTo = (from: number, to: number) => Array.from({ length: to - from + 1 }, (_, i) => String(from + i));

export function WorkflowBuilderDialog({
  options, template, onClose, onSaved,
}: {
  options: BuilderOptions;
  template: EditableTemplate | null;
  onClose: () => void;
  onSaved: () => void;
}) {
  const kindLabel = useMemo(() => Object.fromEntries(options.step_kinds.map((k) => [k.key, k.label])), [options.step_kinds]);
  const [{ steps: savedSteps, unreadable }] = useState(() => stepsFromSaved(template?.steps ?? []));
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
  const [steps, setSteps] = useState<DraftStep[]>(savedSteps);
  const savedType = (template?.conditions?.rules ?? []).find((r) => r.field === "doc_type")?.value ?? "";
  const [docType, setDocType] = useState(savedType);
  const [docTypes, setDocTypes] = useState<string[]>([]);
  const mayChooseAll = options.may_choose_all_clients !== false;
  const [days, setDays] = useState<Days>(() => daysFromSaved(template?.trigger_config, mayChooseAll));
  const [clients, setClients] = useState<Client[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (trigger !== "document_uploaded") return;
    api.clientDocuments.types().then((r) => { if (r.success) setDocTypes([...(r.data?.built_in ?? []), ...(r.data?.firm_types ?? []).map((t) => t.name)]); })
      .catch((e) => setError(failureSentence(e, "The document types could not be read.", "read")));
  }, [trigger]);
  useEffect(() => {
    if (trigger !== "scheduled") return;
    getClients().then(setClients).catch((e) => setError(failureSentence(e, "The clients could not be read.", "read")));
  }, [trigger]);

  const update = (i: number, patch: Partial<DraftStep>) =>
    setSteps((prev) => prev.map((s, j) => (j === i ? { ...s, ...patch } : s)));
  const move = (i: number, by: number) =>
    setSteps((prev) => {
      const next = [...prev];
      const [one] = next.splice(i, 1);
      next.splice(i + by, 0, one);
      return next;
    });

  const save = async () => {
    setError(null);
    if (!name.trim()) { setError("Give the workflow a name."); return; }
    if (steps.length === 0) { setError("Add at least one step."); return; }
    const built = stepsToSave(steps, trigger);
    if ("problem" in built) { setError(built.problem); return; }
    let triggerConfig: Record<string, unknown> = {};
    let conditions: Record<string, unknown> = {};
    if (trigger === "compliance_deadline") {
      const days = wholeNumber(daysBefore);
      if (days === null) { setError("The days before the deadline cannot be read as a whole number."); return; }
      triggerConfig = { days_before: days };
    }
    const only = trigger === "compliance_deadline" && deadlineKind ? { field: "obligation_type", value: deadlineKind }
      : trigger === "document_uploaded" && docType ? { field: "doc_type", value: docType } : null;
    if (only) conditions = { logic: "AND", groups: [], rules: [{ ...only, operator: "equals", value_type: "string" }] };
    if (trigger === "scheduled") triggerConfig = daysToSave(days);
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
      setError(failureSentence(e, "The workflow could not be saved. Please try again.", "write"));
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
        {trigger === "document_uploaded" && (
          <Field label="Only for this type of document">
            <select className={BOX} value={docType} onChange={(e) => setDocType(e.target.value)}>
              <option value="">Any document</option>
              {[...new Set([...docTypes, ...(docType ? [docType] : [])])].map((t) => <option key={t} value={t}>{t}</option>)}
            </select>
          </Field>
        )}
        {trigger === "scheduled" && (
          <DaysAndClients days={days} onChange={(patch) => setDays((d) => ({ ...d, ...patch }))} every={options.every ?? []} mayChooseAll={mayChooseAll} clients={clients} />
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
            <div key={s.uid} className="grid gap-3 rounded-xl border border-ps-border bg-ps-bg p-3" data-workflow-step="">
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
              {isAiStep(s.kind) && <AiStepFields step={s} choices={options.ai} trigger={trigger} words={wordsFor(options, trigger)} onChange={(patch) => update(i, patch)} />}
              {s.kind !== "delay" && s.kind !== "check" && !isAiStep(s.kind) && (
                <Field label={s.kind === "request_document" ? "Which document" : s.kind === "email_client" ? "Subject" : "Title"} required>
                  <input className={BOX} value={s.title} onChange={(e) => update(i, { title: e.target.value })} maxLength={200} />
                </Field>
              )}
              {WORDS[s.kind] && (
                <Field label={WORDS[s.kind]} required={s.kind === "email_client"} hint={s.kind === "email_client" ? `The run fills in ${wordsFor(options, trigger)}.` : wordsOfEarlierSteps(options.ai, steps.slice(0, i), s.kind)}>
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
              {s.kind === "request_document" && (
                <Field label="Days to send it in" hint="Optional. The client's portal contacts are told, where the practice's mail is switched on.">
                  <input className={BOX} inputMode="numeric" value={s.dueInDays} onChange={(e) => update(i, { dueInDays: e.target.value })} />
                </Field>
              )}
              {s.kind === "email_client" && (
                <p className="text-xs text-ps-hint">It goes to the client&apos;s portal contacts in the practice&apos;s name, by itself, for every client this workflow runs for.</p>
              )}
              {s.kind === "check" && (
                <div className="grid gap-3 sm:grid-cols-2">
                  <Field label="Go on only if" required>
                    <select className={BOX} value={s.check} onChange={(e) => update(i, { check: e.target.value })}>
                      <option value="">Choose</option>
                      {(options.checks ?? []).filter((c) => !c.triggers || c.triggers.includes(trigger) || c.key === s.check).map((c) => <option key={c.key} value={c.key}>{c.label}</option>)}
                    </select>
                  </Field>
                  <Field label="If not">
                    <select className={BOX} value={s.otherwise} onChange={(e) => update(i, { otherwise: e.target.value })}>
                      <option value="">Finish here</option>
                      {laterSteps(steps, i).map((l) => <option key={l.uid} value={l.uid}>Go to step {l.place}: {l.step.title.trim() || kindLabel[l.step.kind]}</option>)}
                    </select>
                  </Field>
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
        {steps.some((s) => isAiStep(s.kind)) && <AiDisclosure surface="workflow" />}
        {error && <p role="alert" className="text-sm text-state-problem">{error}</p>}
      </div>
    </Modal>
  );
}

/** The words an e-mail may leave for the run, as a list a person reads. */
function wordsFor(options: BuilderOptions, trigger: string): string {
  const words = (options.filled_in ?? []).filter((w) => !w.deadline_only || trigger === "compliance_deadline").map((w) => w.word);
  return words.length > 1 ? `${words.slice(0, -1).join(", ")} and ${words[words.length - 1]}` : words.join("");
}

/** The days a workflow runs by itself, and for whom. */
function DaysAndClients({ days, onChange, every, mayChooseAll, clients }: {
  days: Days; onChange: (patch: Partial<Days>) => void; every: BuilderChoice[]; mayChooseAll: boolean; clients: Client[];
}) {
  const nameOf = (id: string) => clients.find((c) => c.id === id)?.client_name ?? "A client no longer on the list";
  return (
    <div className="grid gap-4">
      <div className="grid gap-4 sm:grid-cols-3">
        <Field label="How often">
          <select className={BOX} value={days.every} onChange={(e) => onChange({ every: e.target.value })}>{every.map((c) => <option key={c.key} value={c.key}>{c.label}</option>)}</select>
        </Field>
        {days.every === "month" && (
          <Field label="Day of the month"><select className={BOX} value={days.day} onChange={(e) => onChange({ day: e.target.value })}>{upTo(1, 28).map((d) => <option key={d}>{d}</option>)}</select></Field>
        )}
        {days.every === "week" && (
          <Field label="Day of the week"><select className={BOX} value={days.weekday} onChange={(e) => onChange({ weekday: e.target.value })}>{WEEKDAYS.map((d) => <option key={d.key} value={d.key}>{d.label}</option>)}</select></Field>
        )}
        <Field label="At"><select className={BOX} value={days.hour} onChange={(e) => onChange({ hour: e.target.value })}>{upTo(0, 23).map((h) => <option key={h} value={h}>{`${h.padStart(2, "0")}:00`}</option>)}</select></Field>
      </div>
      <fieldset className="grid gap-2">
        <legend className="mb-1 text-xs font-medium text-ps-label">For which clients</legend>
        {mayChooseAll && (
          <label className="flex items-center gap-2 text-sm text-ps-body">
            <input type="radio" name="workflow-clients" checked={days.allClients} onChange={() => onChange({ allClients: true })} /> Every client, those added later too
          </label>
        )}
        <label className="flex items-center gap-2 text-sm text-ps-body">
          <input type="radio" name="workflow-clients" checked={!days.allClients} onChange={() => onChange({ allClients: false })} /> Only these
        </label>
        {!days.allClients && (
          <div className="grid gap-2 pl-6">
            {days.clients.length > 0 && (
              <ul className="flex flex-wrap gap-2">
                {days.clients.map((id) => (
                  <li key={id} className="flex items-center gap-1 rounded-full border border-ps-border bg-white px-2.5 py-1 text-xs text-ps-body">
                    {nameOf(id)}
                    <button type="button" aria-label={`Take out ${nameOf(id)}`} className="text-ps-label hover:text-ps-ink" onClick={() => onChange({ clients: days.clients.filter((c) => c !== id) })}><X size={12} /></button>
                  </li>
                ))}
              </ul>
            )}
            <ClientLookup clients={clients.filter((c) => !days.clients.includes(c.id))} value="" onChange={(id) => { if (id) onChange({ clients: [...days.clients, id] }); }} ariaLabel="Add a client" placeholder="Add a client…" />
          </div>
        )}
      </fieldset>
    </div>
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
