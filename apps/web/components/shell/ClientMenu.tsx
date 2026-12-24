"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { ArrowLeft, RotateCcw } from "lucide-react";
import { cn } from "@/lib/utils";
import { useClientNav, CLIENT_SECTIONS } from "@/lib/workspace/ClientNavContext";
import { getLatestHealthScore } from "@/lib/services/health-score-compute";
import { HealthBadge } from "@/components/HealthBadge";
import { ClientSwitcher } from "@/components/ClientSwitcher";
import { ClientModuleGrid } from "@/components/client/ClientModuleGrid";
import { PracticeModuleGrid } from "@/components/client/PracticeModuleGrid";
import { practiceSectionAt } from "@/lib/workspace/practiceWorkspace";
import { usePracticeClient, type PracticeLookup } from "@/lib/workspace/usePracticeClient";
import { useAuth, usePermissions } from "@/lib/auth/AuthContext";
import { isPartnerOnlyAllowed } from "@/lib/auth/permissions";
import { restoreClient } from "@/lib/data/clients";
import { Button } from "@/components/ui/button";

/**
 * WHAT THE SIDE MENU HOLDS INSIDE A CLIENT AND IN MY PRACTICE (POST-A-679).
 *
 * It is what the white bar inside a client used to carry, moved into the navy side menu when the owner chose the new look
 * (10-12-2026): the way OUT first, then the client's card (its name, which is the switcher, the entity type, the GSTIN, the
 * health badge, and Archived with Restore), then the client's sections as a list. The sections are `ClientModuleGrid`'s, the
 * same component that draws the front door at `/clients/{id}`, so the door and the menu cannot offer different sections.
 *
 * THE WAY OUT IS FIRST. The owner's decision of 25-09 gave a client's workspace an exit button, and a CA must never have to
 * hunt for it: "All clients" leads to the client list, and in My practice "Dashboard" leads home, because the practice is not
 * one of the firm's clients. The bar at the top is the firm's own in both, so every firm area is one click away as well.
 *
 * THE CARD IS WHITE ON THE NAVY on purpose: the switcher, the health badge and the chips are drawn for a white surface, and a
 * card keeps every one of them at the contrast it was checked at rather than restyling each for navy.
 *
 * MY PRACTICE WEARS THIS TOO (POST-A-532). `practicePath` is true on a fixed `/practice/…` address, where nothing in the address
 * names a client, and the open client's own row says so (`is_internal`) inside `/clients/<id>/…`. Either way the card reads
 * "My practice", offers no switcher and no health badge (it is left out of both, guardrail G2), and the list is
 * `PracticeModuleGrid`'s: the firm's own books and the screens about running the practice.
 *
 * THE LOOKUP IS NOT THIS COMPONENT'S. `ClientNavProvider` resolves the client once; `ClientResolutionGate` and this read the
 * same answer, so the card knows what the screen under it knows: three states, three sentences (a client that does not exist
 * is not a connection problem).
 */
export function ClientMenu({ practicePath = false, onNavigate }: { practicePath?: boolean; onNavigate?: () => void }) {
  const { clientId, client, resolution, reloadClient } = useClientNav();
  const inPractice = practicePath || client?.is_internal === true;
  // On a fixed address the practice's client id is the server's to give; inside its workspace the address already has it.
  // Asked only once the person is known to be a Partner: the route is a Partner's, and until the role was read a Manager on the benchmark had it refused.
  const { userRole } = useAuth();
  const lookedUp = usePracticeClient(practicePath && isPartnerOnlyAllowed(userRole));
  const practice: PracticeLookup = client?.is_internal === true ? { state: "ready", practiceId: clientId } : lookedUp;
  const { can } = usePermissions();
  const pathname = usePathname();
  const nameless =
    resolution === "absent" ? "No such client"
    : resolution === "unavailable" ? "Couldn't load client"
    : null;
  // `grade` is the SERVER's band, carried so the badge says the same word as the Health page it links to.
  const [health, setHealth] = useState<{ overall_score: number; grade: string | null; trend: "improving" | "stable" | "declining" | null } | null>(null);
  // An archived client's workspace opens exactly like an active one, so the card says so and offers the way back
  // (sweep-clients-admin-05): POST /api/clients/{id}/restore, `client` write, the guard the endpoint's rbac() applies.
  const isArchived = client?.status === "archived";
  const [restoring, setRestoring] = useState(false);
  const [restoreError, setRestoreError] = useState<string | null>(null);
  useEffect(() => { setRestoreError(null); }, [clientId]);

  async function handleRestore() {
    setRestoring(true);
    setRestoreError(null);
    try {
      await restoreClient(clientId);
      // Re-resolve rather than patching the row locally: the card and the resolution gate read one answer.
      reloadClient();
    } catch (e) {
      setRestoreError(e instanceof Error ? e.message : "Restore failed");
    } finally {
      setRestoring(false);
    }
  }

  // The SECTION segment of the address is static under the static export's rewrite (see ClientNavContext), so position 3 is
  // safe. Not `getSectionForPathname`, which defaults to "overview": on the front door no section is open.
  const seg = pathname.split("/")[3] ?? "";
  const activeSection = CLIENT_SECTIONS.find((s) => s.id === seg)?.id ?? null;
  const practiceScreen = practicePath ? practiceSectionAt(pathname) : null;

  useEffect(() => {
    // The health score is still the card's own: nothing else reads it, and it is a heavier call no screen should wait on.
    // clientId is empty on the first render after a route change and is the literal "_placeholder" on the static shell;
    // either sent to PostgREST is SQLSTATE 22P02. Asked once the client's own row has been read, and never for the practice:
    // it is left out of client health scoring (guardrail G2).
    setHealth(null);
    if (!clientId || clientId === "_placeholder" || !client || client.id !== clientId || inPractice) return;
    getLatestHealthScore(clientId)
      .then((h) => { if (h) setHealth({ overall_score: h.overall_score, grade: h.grade ?? null, trend: h.trend }); })
      .catch((e) => console.error("ClientMenu: failed to load health score", e));
  }, [clientId, client, inPractice]);

  return (
    <div className="flex flex-col pb-2" data-client-menu>
      <div className="px-3 pt-3">
        {inPractice ? (
          <Link href="/" onClick={onNavigate} title="Leave My practice"
            className="inline-flex items-center gap-1.5 rounded-lg px-2 py-1.5 text-xs font-medium text-white/80 transition-colors hover:bg-white/10 hover:text-white">
            <ArrowLeft size={14} />
            Dashboard
          </Link>
        ) : (
          <Link href="/clients" onClick={onNavigate} title="Exit client workspace"
            className="inline-flex items-center gap-1.5 rounded-lg px-2 py-1.5 text-xs font-medium text-white/80 transition-colors hover:bg-white/10 hover:text-white">
            <ArrowLeft size={14} />
            All clients
          </Link>
        )}
      </div>

      <div className="mx-3 mt-2 rounded-lg bg-white p-3 text-ps-ink" data-client-card>
        <div className="min-w-0">
          {inPractice ? (
            // Not a switcher: the practice is not one of the firm's clients, and there is only one of it.
            <p className="text-sm font-semibold text-ps-ink" data-my-practice>
              My practice
              {client?.client_name ? <span className="block truncate text-2xs font-normal text-ps-label">{client.client_name}</span> : null}
            </p>
          ) : client ? (
            <ClientSwitcher clientId={clientId} clientName={client.client_name} className="min-w-0 max-w-full" />
          ) : (
            <p className={cn("text-sm font-semibold", nameless ? "text-state-problem" : "text-ps-hint")}>{nameless ?? "Loading…"}</p>
          )}
        </div>
        {(client?.entity_type || isArchived || health) && (
          <div className="mt-2 flex flex-wrap items-center gap-1.5">
            {client?.entity_type && (
              <span className="rounded bg-ps-muted px-1.5 py-0.5 text-3xs font-medium text-ps-label">{client.entity_type}</span>
            )}
            {isArchived && (
              <span className="rounded bg-state-attention-surface px-1.5 py-0.5 text-3xs font-semibold text-state-attention"
                    title="Archived clients are hidden from the active list. All data and history are kept.">
                Archived
              </span>
            )}
            {health && (
              <HealthBadge score={health.overall_score} size="sm" showLabel trend={health.trend}
                           grade={health.grade} href={`/clients/${clientId}/health/`} />
            )}
          </div>
        )}
        {client?.gstin && <p className="mt-1.5 truncate font-mono text-3xs text-ps-hint">{client.gstin}</p>}
        {isArchived && can("client", "write") && (
          <Button variant="plain" size="none"
            onClick={handleRestore}
            disabled={restoring}
            title={restoreError ?? "Restore this client to the active list"}
            className={cn(
              "mt-2 flex h-7 items-center gap-1 rounded-lg border px-2 text-3xs font-medium transition-colors disabled:opacity-50",
              restoreError
                ? "border-state-problem-border text-state-problem"
                : "border-ps-border text-ps-label hover:border-brand hover:bg-ps-bg hover:text-ps-ink",
            )}
          >
            <RotateCcw size={12} />
            {restoring ? "Restoring…" : restoreError ? "Restore failed — retry" : "Restore"}
          </Button>
        )}
      </div>

      {inPractice ? (
        <PracticeModuleGrid
          practice={practice}
          variant="menu"
          activeId={practiceScreen ? `practice:${practiceScreen.id}` : activeSection}
          onNavigate={onNavigate}
        />
      ) : (
        <ClientModuleGrid clientId={clientId} variant="menu" activeSection={activeSection} onNavigate={onNavigate} />
      )}
    </div>
  );
}

/**
 * WHICH CLIENT'S BOOKS ARE OPEN, ON A PHONE AND A TABLET (POST-A-679, 10-12-2026).
 *
 * Below the laptop width the side menu folds into the drawer the bar's Menu button opens, and with it went the only place
 * the client's name was drawn. A CA entering an invoice must see whose books it goes into without opening anything, so
 * this line sits under the bar wherever the side menu is not drawn, and is hidden where it is (`lg:hidden`), so the laptop
 * is unchanged. It is words only, never a second way to open the menu: the bar has the one Menu button
 * (`scripts/one-mobile-menu-button.test.ts`). The three nameless states say what the card says.
 */
export function ClientNameLine({ practicePath = false }: { practicePath?: boolean }) {
  const { client, resolution } = useClientNav();
  const inPractice = practicePath || client?.is_internal === true;
  const nameless =
    resolution === "absent" ? "No such client"
    : resolution === "unavailable" ? "Couldn't load client"
    : null;
  const name = inPractice ? "My practice" : client?.client_name ?? nameless ?? "Loading…";
  return (
    <div className="flex min-w-0 items-center gap-2 border-b border-ps-border bg-white px-4 py-1.5 lg:hidden print:hidden" data-client-name-line>
      <span className={cn("min-w-0 truncate text-sm font-semibold", !inPractice && !client?.client_name && nameless ? "text-state-problem" : "text-ps-ink")}>{name}</span>
      {!inPractice && client?.entity_type && <span className="shrink-0 rounded bg-ps-muted px-1.5 py-0.5 text-3xs font-medium text-ps-label">{client.entity_type}</span>}
      {!inPractice && client?.status === "archived" && <span className="shrink-0 rounded bg-state-attention-surface px-1.5 py-0.5 text-3xs font-medium text-state-attention">Archived</span>}
    </div>
  );
}
