"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { ClientModuleGrid } from "@/components/client/ClientModuleGrid";
import { PracticeModuleGrid } from "@/components/client/PracticeModuleGrid";
import { useClientNav } from "@/lib/workspace/ClientNavContext";
import { StuckLoadingNotice } from "@/components/ui/stuck-loading-notice";

/**
 * The client workspace's FRONT DOOR.
 *
 * It used to be a spinner and a `router.replace` to `/overview/` — so there
 * was no front door at all, only a corridor you were pushed down. Arriving at
 * a client meant landing on the contact card, the health card, a task list and
 * a compliance list, with the module grid at line 133 of that page, below the
 * fold, where nobody scrolled to it. Overview is unchanged and is still one
 * click away; what changed is that it is no longer the only thing a client
 * workspace can open on.
 *
 * It is here rather than at a new path because, when it was built, the redirect
 * file's 100-rule budget (decision D10) had no room for a `/clients/:id/modules/`
 * and `/clients/:id` already had a rule. The file and the budget went on
 * 19-12-2026 (POST-A-652): the Pages Functions now pick every client page in
 * code, with no cap.
 *
 * THE `_placeholder` BRANCH STAYS EXACTLY AS IT WAS. `output: export`
 * pre-renders this route once under that id and the Pages Function answers every
 * real client with it; the literal string in the address bar means no client was
 * resolved, so the list is the honest destination. The smoke walk pins that
 * bounce as correct (`EXPECTED_LANDINGS["/clients/_placeholder"]`), and it
 * feeds every :id the placeholder, so removing this would fail the walk as
 * well as stranding the visitor.
 */
export default function ClientRootPage() {
  const router = useRouter();
  const { client } = useClientNav();
  const [clientId, setClientId] = useState<string | null>(null);

  useEffect(() => {
    const m = window.location.pathname.match(/^\/clients\/([^/]+)/);
    const id = m ? decodeURIComponent(m[1]) : null;
    if (!id || id === "_placeholder") {
      router.replace("/clients");
      return;
    }
    setClientId(id);
  }, [router]);

  if (!clientId) {
    return (
      <div className="flex items-center justify-center h-full">
        <div className="flex flex-col items-center gap-3">
          <div className="w-6 h-6 border-2 border-brand border-t-transparent rounded-full animate-spin" />
          <p className="text-sm text-ps-label">Loading workspace…</p>
          {/* After eight seconds it says so and offers Reload (POST-A-491): this page once sat here with no end. */}
          <StuckLoadingNotice />
        </div>
      </div>
    );
  }

  // The firm's own practice opens on its own grid: its books, and the screens about running it (POST-A-532).
  if (client?.is_internal === true && client.id === clientId) {
    return <PracticeModuleGrid practice={{ state: "ready", practiceId: clientId }} />;
  }
  return <ClientModuleGrid clientId={clientId} />;
}
