"use client";

import { useState, useEffect } from "react";
import { Copy, Search } from "lucide-react";
import { Card, CardContent } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { PageHeader } from "@/components/ui/page-header";
import { SectionPlaceholder } from "@/components/ui/page-frame";
import { api, type CrossClientMatch } from "@/lib/api";
import { arrayOrEmpty } from "@/lib/api/shape";
import { failureSentence } from "@/lib/api/failureSentence";
import { MatchReview, MatchStatus, clientsOf, personOf, sharedWords } from "@/components/relationships/crossClientMatch";

const FILTERS = ["all", "pending", "confirmed", "rejected"] as const;

export default function CrossClientMatchesPage() {
  const [matches, setMatches] = useState<CrossClientMatch[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [filter, setFilter] = useState<(typeof FILTERS)[number]>("all");
  const [updating, setUpdating] = useState<string | null>(null);
  const [actionError, setActionError] = useState<{ id: string; message: string } | null>(null);

  async function loadMatches() {
    setLoading(true);
    setError(null);
    try {
      const res = await api.relatedParties.crossClientMatches();
      if (!res?.success) throw new Error(res?.error ?? "The matches could not be read.");
      setMatches(arrayOrEmpty<CrossClientMatch>(res.data));
    } catch (e) {
      setError(failureSentence(e, "The matches could not be read.", "read"));
    } finally {
      setLoading(false);
    }
  }
  useEffect(() => { loadMatches(); }, []);

  async function review(id: string, confirmed: boolean) {
    setUpdating(id);
    setActionError(null);
    try {
      const res = await api.relatedParties.reviewCrossClientMatch(id, confirmed);
      if (!res?.success) throw new Error(res?.error ?? "Your answer was not saved.");
      setMatches((prev) => prev.map((m) => (m.id === id ? { ...m, status: confirmed ? "confirmed" : "rejected" } : m)));
    } catch (e) {
      setActionError({ id, message: failureSentence(e, "Your answer was not saved.") });
    } finally {
      setUpdating(null);
    }
  }

  const words = search.trim().toLowerCase();
  const shown = matches.filter((m) => (filter === "all" || m.status === filter)
    && (!words || [m.entity_name, m.client_a_name, m.client_b_name, m.match_value].some((v) => (v ?? "").toLowerCase().includes(words))));

  return (
    <div className="p-4 sm:p-6 space-y-6 bg-ps-bg min-h-full">
      <PageHeader
        icon={<Copy className="w-6 h-6 text-brand" />}
        title="Cross-Client Matches"
        subtitle="People and companies recorded at more than one client. Confirm that it is the same one, or reject the match."
      />

      <div className="flex flex-col sm:flex-row gap-3">
        <div className="relative flex-1">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-ps-hint" />
          <input aria-label="Search a person or a client"
            className="w-full bg-white border border-ps-border-strong rounded-lg pl-9 pr-4 py-2 text-sm text-ps-ink placeholder:text-ps-hint focus:outline-none focus:border-brand"
            placeholder="Search a person or a client…"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </div>
        <div className="flex flex-wrap gap-2">
          {FILTERS.map((f) => (
            <button
              key={f}
              onClick={() => setFilter(f)}
              aria-pressed={filter === f}
              className={`px-3 py-2 rounded-lg text-xs font-medium capitalize transition-colors ${
                filter === f ? "bg-brand text-white" : "bg-white border border-ps-border text-ps-hint hover:text-brand"
              }`}
            >
              {f}
            </button>
          ))}
        </div>
      </div>

      {loading && <SectionPlaceholder label="Loading the cross-client view" shape="list" rows={5} />}

      {error && (
        <Card role="alert" className="bg-state-problem-surface border-state-problem-border">
          <CardContent className="p-4 text-sm text-state-problem flex flex-wrap items-center gap-3">
            {error}
            <Button variant="outline" size="sm" onClick={loadMatches}>Try again</Button>
          </CardContent>
        </Card>
      )}

      {!loading && !error && shown.length === 0 && (
        <div className="text-center py-16 text-ps-hint text-sm">
          {matches.length === 0
            ? "Nobody is recorded at more than one client with the same PAN. The Relationships page has a button that looks again."
            : "Nothing here answers this search and filter."}
        </div>
      )}

      {!loading && !error && shown.length > 0 && (
        <div className="space-y-3">
          {shown.map((m) => (
            <Card key={m.id} className="bg-white border-ps-border shadow-sm">
              <CardContent className="p-4">
                <div className="flex items-start justify-between gap-4 max-sm:flex-col">
                  <div className="flex-1 min-w-0">
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className="text-ps-ink font-medium">{personOf(m)}</span>
                      <MatchStatus status={m.status} />
                      <Badge className="bg-ps-muted text-ps-label">{sharedWords(m)} <span className="ml-1 font-mono">{m.match_value}</span></Badge>
                    </div>
                    <p className="text-xs text-ps-label mt-1">At {clientsOf(m)}</p>
                    {m.notes && <p className="text-xs text-ps-hint mt-1">{m.notes}</p>}
                    {actionError?.id === m.id && <p role="alert" className="text-xs text-state-problem mt-1">{actionError.message}</p>}
                  </div>
                  <MatchReview match={m} busy={updating === m.id} onReview={review} />
                </div>
              </CardContent>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
