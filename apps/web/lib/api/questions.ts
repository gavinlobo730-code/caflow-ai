/** Questions a practice sends its clients (POST-A-207): the lists, what was sent and answered, and the client's own page. Every rule is the server's. */
import { getSupabaseClient } from "@/lib/supabase/client";
import type { Answers, Question } from "@/lib/questions/answers";
import { jsonPlain } from "./failureSentence";
import { BASE_URL, errorMessage, request, type ApiResp } from "./index";
import { fetchUpload, type UploadProgress } from "./uploadWithProgress";
import type { Answer, Body } from "@/lib/api/contract";

export interface QuestionList { key: string | null; id: string | null; name: string; purpose: QuestionListInput["purpose"]; about: string | null; questions: Question[]; own: boolean }
export interface QuestionLists { lists: QuestionList[]; kinds: { key: string; label: string }[]; purposes: { key: QuestionListInput["purpose"]; label: string }[]; max_questions: number }
export interface QuestionListInput { name: string; purpose: Answer<"POST /api/questionnaires/lists", "purpose">; about: string | null; questions: Question[] }

export interface AnswerLine { key: string; section: string | null; words: string; answer: string; answered: boolean; files: string[]; /** What it was in the version before, where it changed. */ was?: string }
export interface WorkPiece { key: string; words: string; done: boolean; done_by: string | null; done_at: string | null; changed_since: boolean }
export interface SentQuestions {
  id: string; client_id: string; title: string; purpose: string; period: string | null; about: string | null; due_date: string | null; assigned_to: string | null;
  asked_again: string | null; closed_at: string | null; created_at: string; draft_saved_at: string | null; state: string;
  lines: AnswerLine[]; work: WorkPiece[]; versions: { version: number; sent_at: string; sent_by: string | null }[];
}
export interface AnsweredVersion { version: number; sent_at: string; sent_by: string | null; lines: AnswerLine[] }
export interface ClientNotice { contacts: number; emailed: number; reason: string | null }

export interface MyQuestions {
  id: string; title: string; period: string | null; about: string | null; due_date: string | null; asked_again: string | null; questions: Question[];
  draft_saved_at: string | null; closed: boolean; answers: Answers; unsent: boolean; sent_at: string | null; times_sent: number;
  files: { id: string; file_name: string; question: string }[];
}
export interface MyQuestionsPage { questionnaires: MyQuestions[]; upload: { accepted: string[]; max_bytes: number; sentence: string } }

const send = (path: string, method: "POST" | "PUT", body: unknown) => request<ApiResp<Record<string, unknown>>>(path, { method, body: JSON.stringify(body) });
const asClient = (clientId?: string): Record<string, string> => (clientId ? { "X-Portal-Client-Id": clientId } : {});

export const questionsApi = {
  lists: () => request<ApiResp<QuestionLists>>(`/api/questionnaires/lists`),
  writeList: (body: QuestionListInput, listId?: string) => listId
    ? send(`/api/questionnaires/lists/${listId}`, "PUT", body satisfies Body<"PUT /api/questionnaires/lists/{list_id}">)
    : send(`/api/questionnaires/lists`, "POST", body satisfies Body<"POST /api/questionnaires/lists">),
  archiveList: (listId: string) => request<ApiResp<Record<string, unknown>>>(`/api/questionnaires/lists/${listId}/archive`, { method: "POST" }),
  ofClient: (clientId: string, purpose?: string) => request<ApiResp<{ questionnaires: SentQuestions[] }>>(`/api/questionnaires?${new URLSearchParams({ client_id: clientId, ...(purpose ? { purpose } : {}) })}`),
  send: (body: { client_id: string; list_key?: string; list_id?: string; title: string; period: string | null; due_date: string | null; assigned_to: string | null }) =>
    request<ApiResp<{ id: string; client_notice: ClientNotice }>>("/api/questionnaires", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/questionnaires">) }),
  askAgain: (id: string, words: string | null) => request<ApiResp<{ client_notice: ClientNotice }>>(`/api/questionnaires/${id}/ask-again`, { method: "POST", body: JSON.stringify({ words } satisfies Body<"POST /api/questionnaires/{questionnaire_id}/ask-again">) }),
  close: (id: string) => request<ApiResp<Record<string, unknown>>>(`/api/questionnaires/${id}/close`, { method: "POST" }),
  tick: (id: string, key: string, done: boolean) => send(`/api/questionnaires/${id}/work/${encodeURIComponent(key)}`, "POST", { done } satisfies Body<"POST /api/questionnaires/{questionnaire_id}/work/{key}">),
  version: (id: string, version: number) => request<ApiResp<AnsweredVersion>>(`/api/questionnaires/${id}/versions/${version}`),
};

/** The client's own page, on their portal sign-in. */
export const myQuestionsApi = {
  all: (clientId?: string) => request<ApiResp<MyQuestionsPage>>("/api/portal/self/questions", { headers: asClient(clientId) }),
  save: (id: string, answers: Answers, clientId?: string) =>
    request<ApiResp<{ saved_at: string; answers: Answers }>>(`/api/portal/self/questions/${id}/draft`, { method: "PUT", body: JSON.stringify({ answers } satisfies Body<"PUT /api/portal/self/questions/{questionnaire_id}/draft">), headers: asClient(clientId) }),
  sendAnswers: (id: string, answers: Answers, clientId?: string) =>
    request<ApiResp<{ version: number; sent_at: string; unchanged: boolean }>>(`/api/portal/self/questions/${id}/send`, { method: "POST", body: JSON.stringify({ answers } satisfies Body<"POST /api/portal/self/questions/{questionnaire_id}/send">), headers: asClient(clientId) }),
  file: async (id: string, question: string, file: File, clientId?: string, onProgress?: (p: UploadProgress) => void) => {
    const { data: { session } } = await getSupabaseClient().auth.getSession();
    const form = new FormData();
    form.append("file", file);
    const res = await fetchUpload(`${BASE_URL}/api/portal/self/questions/${id}/files/${encodeURIComponent(question)}`,
      { headers: { ...(session?.access_token ? { Authorization: `Bearer ${session.access_token}` } : {}), ...asClient(clientId) }, body: form }, "write", onProgress);
    if (!res.ok) throw new Error(await errorMessage(res));
    return jsonPlain<ApiResp<{ id: string; file_name: string; question: string }>>(res, "write");
  },
};
