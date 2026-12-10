"use client";

import { Button } from "@/components/ui/button";
import { useState, useEffect } from "react";
import { Copy, CheckCircle, XCircle, Search } from "lucide-react";
import { Card, CardContent } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { getSupabaseClient } from "@/lib/supabase/client";
import { PageHeader } from "@/components/ui/page-header";
import { doingOf, fetchBounded, jsonPlain, type UntypedJson } from "@/lib/api/failureSentence";
import { errorMessage } from "@/lib/api";
import { SectionPlaceholder } from "@/components/ui/page-frame";

const API = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

async function apiFetch(path: string, opts?: RequestInit) {
  const { data: { session } } = await getSupabaseClient().auth.getSession();
  const token = session?.access_token ?? "";
  const doing = doingOf(opts?.method);
  const res = await fetchBounded(`${API}${path}`, {
    ...opts,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(opts?.headers ?? {}),
    },
  }, doing);
  // A failed status is read by lib/api's `errorMessage`, the one reader of a refusal: FastAPI's `{detail}` carries no `error`, so the
  // server's sentence was lost and the screen said its own fallback or nothing (POST-A-650).
  if (!res.ok) return { success: false, data: null, error: await errorMessage(res) };
  return jsonPlain<UntypedJson>(res, doing);
}

interface CrossClientMatch {
  id: string;
  entity_id: string;
  client_a_id: string;
  client_b_id: string;
  match_type: string;
  confidence_score: number;
  is_confirmed: boolean | null;
  notes: string | null;
  entity?: { full_name: string; entity_type: string };
  created_at: string;
}

interface ApiResponse<T> {
  success: boolean;
  data: T;
  error: string | null;
}

export default function CrossClientMatchesPage() {
  const [matches, setMatches] = useState<CrossClientMatch[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [filter, setFilter] = useState<"all" | "pending" | "confirmed" | "rejected">("all");
  const [updating, setUpdating] = useState<string | null>(null);
  // Distinguishes a genuinely no-op click from a failed confirm/reject —
  // previously the buttons appeared to do nothing at all on failure.
  const [actionError, setActionError] = useState<{ id: string; message: string } | null>(null);

  useEffect(() => {
    loadMatches();
  }, []);

  async function loadMatches() {
    setLoading(true);
    setError(null);
    try {
      const res: ApiResponse<CrossClientMatch[]> = await apiFetch("/api/relationships/cross-client-matches");
      if (res.success) {
        setMatches(res.data ?? []);
      } else {
        setError(res.error ?? "Failed to load cross-client matches");
      }
    } catch {
      setError("Network error — could not reach server");
    } finally {
      setLoading(false);
    }
  }

  async function handleReview(id: string, confirmed: boolean) {
    setUpdating(id);
    setActionError(null);
    try {
      const res: ApiResponse<CrossClientMatch> = await apiFetch(
        `/api/relationships/cross-client-matches/${id}/review`,
        {
          method: "POST",
          body: JSON.stringify({ is_confirmed: confirmed }),
        }
      );
      if (!res.success) throw new Error(res.error ?? "Action failed");
      setMatches((prev) =>
        prev.map((m) => (m.id === id ? { ...m, is_confirmed: confirmed } : m))
      );
    } catch (e) {
      // The buttons must not appear to do nothing on failure.
      setActionError({ id, message: e instanceof Error ? e.message : "Action failed. Please retry." });
    } finally {
      setUpdating(null);
    }
  }

  const filtered = matches.filter((m) => {
    const name = m.entity?.full_name?.toLowerCase() ?? "";
    const matchesSearch = name.includes(search.toLowerCase());
    const matchesFilter =
      filter === "all" ||
      (filter === "pending" && m.is_confirmed === null) ||
      (filter === "confirmed" && m.is_confirmed === true) ||
      (filter === "rejected" && m.is_confirmed === false);
    return matchesSearch && matchesFilter;
  });

  const statusBadge = (m: CrossClientMatch) => {
    if (m.is_confirmed === null)
      return <Badge className="bg-state-attention-surface text-state-attention">Pending</Badge>;
    if (m.is_confirmed)
      return <Badge className="bg-state-ready-surface text-state-ready">Confirmed</Badge>;
    return <Badge className="bg-state-problem-surface text-state-problem">Rejected</Badge>;
  };

  return (
    <div className="p-4 sm:p-6 space-y-6 bg-ps-bg min-h-full">
      <PageHeader
        icon={<Copy className="w-6 h-6 text-brand" />}
        title="Cross-Client Matches"
        subtitle="Entities appearing across multiple clients — confirm or reject each match."
      />

      <div className="flex flex-col sm:flex-row gap-3">
        <div className="relative flex-1">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-ps-hint" />
          <input aria-label="Search entity name"
            className="w-full bg-white border border-ps-border-strong rounded-lg pl-9 pr-4 py-2 text-sm text-ps-ink placeholder:text-ps-hint focus:outline-none focus:border-brand"
            placeholder="Search entity name…"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </div>
        <div className="flex gap-2">
          {(["all", "pending", "confirmed", "rejected"] as const).map((f) => (
            <button
              key={f}
              onClick={() => setFilter(f)}
              className={`px-3 py-2 rounded-lg text-xs font-medium capitalize transition-colors ${
                filter === f
                  ? "bg-brand text-white"
                  : "bg-white border border-ps-border text-ps-hint hover:text-brand"
              }`}
            >
              {f}
            </button>
          ))}
        </div>
      </div>

      {loading && (
        <SectionPlaceholder label="Loading the cross-client view" shape="list" rows={5} />
      )}

      {error && (
        <Card role="alert" className="bg-state-problem-surface border-state-problem-border">
          <CardContent className="p-4 text-sm text-state-problem">{error}</CardContent>
        </Card>
      )}

      {!loading && !error && filtered.length === 0 && (
        <div className="text-center py-16 text-ps-hint text-sm">
          No cross-client matches found.
        </div>
      )}

      {!loading && !error && filtered.length > 0 && (
        <div className="space-y-3">
          {filtered.map((m) => (
            <Card key={m.id} className="bg-white border-ps-border shadow-sm">
              <CardContent className="p-4">
                <div className="flex items-start justify-between gap-4">
                  <div className="flex-1 min-w-0">
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className="text-ps-ink font-medium truncate">
                        {m.entity?.full_name ?? m.entity_id}
                      </span>
                      {statusBadge(m)}
                      <Badge className="bg-ps-muted text-ps-label capitalize">
                        {m.match_type?.replace(/_/g, " ")}
                      </Badge>
                    </div>
                    <p className="text-xs text-ps-hint mt-1">
                      Confidence: {Math.round((m.confidence_score ?? 0) * 100)}%
                    </p>
                    {m.notes && (
                      <p className="text-xs text-ps-hint mt-1">{m.notes}</p>
                    )}
                    {actionError?.id === m.id && (
                      <p className="text-xs text-state-problem mt-1">{actionError.message}</p>
                    )}
                  </div>

                  {m.is_confirmed === null && (
                    <div className="flex gap-2 shrink-0">
                      <Button variant="plain" size="none" spinner={false}
                        disabled={updating === m.id}
                        onClick={() => handleReview(m.id, true)}
                        className="flex items-center gap-1 px-3 py-1.5 rounded-lg bg-state-ready-surface text-state-ready hover:bg-state-ready-hover text-xs font-medium transition-colors disabled:opacity-50 border border-state-ready-border"
                      >
                        <CheckCircle className="w-3.5 h-3.5" />
                        Confirm
                      </Button>
                      <Button variant="plain" size="none" spinner={false}
                        disabled={updating === m.id}
                        onClick={() => handleReview(m.id, false)}
                        className="flex items-center gap-1 px-3 py-1.5 rounded-lg bg-state-problem-surface text-state-problem hover:bg-state-problem-hover text-xs font-medium transition-colors disabled:opacity-50 border border-state-problem-border"
                      >
                        <XCircle className="w-3.5 h-3.5" />
                        Reject
                      </Button>
                    </div>
                  )}
                </div>
              </CardContent>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
