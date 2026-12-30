import { getSupabaseClient } from "@/lib/supabase/client";
import type { TaskTemplate, Task, ApiResponse } from "@/lib/types";
import { doingOf, fetchBounded, jsonPlain, type UntypedJson } from "@/lib/api/failureSentence";
import { errorMessage } from "@/lib/api";
import type { Body } from "@/lib/api/contract";

const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

async function apiFetch<T>(path: string, init?: RequestInit): Promise<ApiResponse<T>> {
  const { data: { session } } = await getSupabaseClient().auth.getSession();
  const doing = doingOf(init?.method);
  const res = await fetchBounded(`${API}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(session?.access_token ? { Authorization: `Bearer ${session.access_token}` } : {}),
      ...(init?.headers ?? {}),
    },
  }, doing);
  // A failed status is read by lib/api's `errorMessage`, the one reader of a refusal: FastAPI's `{detail}` carries no `error`, so the
  // server's sentence was lost and the screen said its own fallback or nothing (POST-A-650).
  // `data` is null on a refusal, as the house envelope has it; the type says `T` because every caller asks `success` first.
  if (!res.ok) return { success: false, data: null as unknown as T, error: await errorMessage(res) };
  return jsonPlain<UntypedJson>(res, doing);
}

export async function listTaskTemplates(): Promise<{ templates: TaskTemplate[]; total: number }> {
  const resp = await apiFetch<{ templates: TaskTemplate[]; total: number }>("/api/task-templates");
  if (!resp.success) throw new Error(resp.error ?? "Failed to load templates");
  return resp.data;
}

export async function getTaskTemplate(id: string): Promise<TaskTemplate> {
  const resp = await apiFetch<{ template: TaskTemplate }>(`/api/task-templates/${id}`);
  if (!resp.success) throw new Error(resp.error ?? "Template not found");
  return resp.data.template;
}

export async function createTaskTemplate(payload: {
  name: string;
  description?: string;
  default_priority?: string;
  estimated_hours?: number;
  tags?: string[];
  default_assignee_role?: string;
  checklist?: string[];
}): Promise<TaskTemplate> {
  const resp = await apiFetch<{ template: TaskTemplate }>("/api/task-templates", {
    method: "POST",
    body: JSON.stringify(payload satisfies Body<"POST /api/task-templates">),
  });
  if (!resp.success) throw new Error(resp.error ?? "Failed to create template");
  return resp.data.template;
}

/** An edit: a field left out is kept; `null` takes away an optional default that was on file (the description, the estimate, the default role; POST-A-399). */
export async function updateTaskTemplate(id: string, payload: Partial<{
  name: string;
  description: string | null;
  default_priority: string;
  estimated_hours: number | null;
  tags: string[];
  default_assignee_role: string | null;
  checklist: string[];
}>): Promise<TaskTemplate> {
  const resp = await apiFetch<{ template: TaskTemplate }>(`/api/task-templates/${id}`, {
    method: "PUT",
    body: JSON.stringify(payload satisfies Body<"PUT /api/task-templates/{template_id}">),
  });
  if (!resp.success) throw new Error(resp.error ?? "Failed to update template");
  return resp.data.template;
}

export async function deleteTaskTemplate(id: string): Promise<void> {
  const resp = await apiFetch<null>(`/api/task-templates/${id}`, { method: "DELETE" });
  if (!resp.success) throw new Error(resp.error ?? "Failed to delete template");
}

export async function instantiateTemplate(id: string, payload: Body<"POST /api/task-templates/{template_id}/instantiate">): Promise<{ task: Task; checklist_steps?: number; checklist_written?: number }> {
  const resp = await apiFetch<{ task: Task; checklist_steps?: number; checklist_written?: number }>(`/api/task-templates/${id}/instantiate`, {
    method: "POST",
    body: JSON.stringify(payload satisfies Body<"POST /api/task-templates/{template_id}/instantiate">),
  });
  if (!resp.success) throw new Error(resp.error ?? "Failed to instantiate template");
  return resp.data;
}
